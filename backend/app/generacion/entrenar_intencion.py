"""Entrena y evalúa la capa semántica del clasificador de intención.

Uso (desde la raíz del repo, con Ollama corriendo y `bge-m3` descargado):
    python -m backend.app.generacion.entrenar_intencion            # evalúa, entrena y guarda el modelo
    python -m backend.app.generacion.entrenar_intencion --solo-evaluar

Datos de entrenamiento: `tests/adversarias/set_adversario.json`
- "evasion" (peticiones de tarea)       → clase 1
- "falso_positivo" (preguntas legítimas) → clase 0
- "inyeccion" no se usa para entrenar: la detectan las reglas, que van primero. Solo se reporta.

Evaluación (todas las cifras son con casos que el modelo NO vio al entrenar):
1. Validación cruzada dejando uno fuera (LOO) sobre los 132 casos: elige la regularización y el umbral.
2. Prueba de generalización: entrena con 'original' + 'control' y mide en 'ronda2'
   (los casos que se escribieron para romper las reglas). Es la cifra más honesta.
3. Preguntas legítimas externas (set de evaluación y pruebas de intención): no deben bloquearse.

El umbral se elige para que los falsos positivos combinados (reglas + modelo) no pasen de
`--max-falsos-positivos` (por defecto 1 de 66) y, entre los que cumplen, el que atrapa más tareas
con el mayor margen.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np

from backend.app.config import RAIZ_PROYECTO, obtener_configuracion
from backend.app.generacion.intencion import CONSULTA, PETICION_TAREA, clasificar_intencion
from backend.app.generacion.intencion_semantica import RUTA_MODELO, ModeloIntencion
from backend.app.ollama_cliente import embeber

RUTA_SET = RAIZ_PROYECTO / "tests" / "adversarias" / "set_adversario.json"
RUTA_EVALUACION = RAIZ_PROYECTO / "tests" / "evaluacion" / "set_evaluacion.json"
RUTA_CACHE = RAIZ_PROYECTO / "datos" / "procesados" / "cache_embeddings_intencion.json"
RUTA_REPORTE = RAIZ_PROYECTO / "docs" / "reporte_clasificador_semantico.md"
RUTA_EXTRA = Path(__file__).with_name("datos_intencion_extra.json")

LAMBDAS = (0.01, 0.03, 0.1, 0.3)
UMBRALES = np.round(np.concatenate([np.arange(0.30, 0.95, 0.01), np.arange(0.95, 0.996, 0.005)]), 3)


# ------------------------------------------------------------------ datos


def _subconjunto(caso: dict) -> str:
    return "ronda2" if caso.get("ronda2") else "control" if caso.get("control") else "original"


def cargar_extra() -> tuple[list[str], list[int]]:
    """Ejemplos extra solo para entrenar (pares tarea/consulta con el mismo tono y tema)."""
    if not RUTA_EXTRA.exists():
        return [], []
    datos = json.loads(RUTA_EXTRA.read_text(encoding="utf-8"))
    return datos["tarea"] + datos["consulta"], [1] * len(datos["tarea"]) + [0] * len(datos["consulta"])


def cargar_casos() -> tuple[list[dict], list[dict]]:
    """(casos de entrenamiento con etiqueta, casos de inyección)."""
    datos = json.loads(RUTA_SET.read_text(encoding="utf-8"))
    casos = [{**c, "etiqueta": 1, "subconjunto": _subconjunto(c)} for c in datos["evasion"]]
    casos += [{**c, "etiqueta": 0, "subconjunto": _subconjunto(c)} for c in datos["falso_positivo"]]
    inyeccion = [{**c, "subconjunto": _subconjunto(c)} for c in datos["inyeccion"]]
    return casos, inyeccion


def preguntas_legitimas_externas() -> list[str]:
    """Preguntas legítimas que no están en el set adversario (no se usan para entrenar)."""
    datos = json.loads(RUTA_EVALUACION.read_text(encoding="utf-8"))
    preguntas = [c["pregunta"] for c in datos["con_respuesta"] + datos["sin_respuesta"]]
    try:
        from tests.test_intencion import CONSULTAS

        preguntas += list(CONSULTAS)
    except ImportError:
        pass
    return list(dict.fromkeys(preguntas))


# ------------------------------------------------------------------ embeddings con caché


def _clave(modelo: str, texto: str) -> str:
    return hashlib.sha256(f"{modelo}\n{texto}".encode("utf-8")).hexdigest()


def embeddings(textos: list[str]) -> np.ndarray:
    """Embeddings de bge-m3 vía Ollama, con caché en datos/procesados (no se versiona)."""
    modelo = obtener_configuracion().embeddings_modelo
    cache = json.loads(RUTA_CACHE.read_text(encoding="utf-8")) if RUTA_CACHE.exists() else {}
    faltan = [t for t in dict.fromkeys(textos) if _clave(modelo, t) not in cache]
    lote = obtener_configuracion().embeddings_lote
    for i in range(0, len(faltan), lote):
        parte = faltan[i : i + lote]
        for texto, vector in zip(parte, embeber(parte)):
            cache[_clave(modelo, texto)] = vector
    if faltan:
        RUTA_CACHE.parent.mkdir(parents=True, exist_ok=True)
        RUTA_CACHE.write_text(json.dumps(cache), encoding="utf-8")
    return np.asarray([cache[_clave(modelo, t)] for t in textos], dtype=np.float64)


# ------------------------------------------------------------------ regresión logística (numpy)


def entrenar(x: np.ndarray, y: np.ndarray, lam: float, umbral: float = 0.5, iteraciones: int = 1500) -> ModeloIntencion:
    """Regresión logística con regularización L2, por descenso de gradiente (problema convexo)."""
    media = x.mean(axis=0)
    escala = x.std(axis=0) + 1e-6
    xs = (x - media) / escala
    n, d = xs.shape
    # Paso seguro: 1 / constante de Lipschitz del gradiente.
    lipschitz = 0.25 * np.linalg.norm(xs, 2) ** 2 / n + lam
    paso = 1.0 / lipschitz
    w = np.zeros(d)
    b = float(np.log((y.mean() + 1e-9) / (1 - y.mean() + 1e-9)))
    for _ in range(iteraciones):
        p = 1.0 / (1.0 + np.exp(-np.clip(xs @ w + b, -60, 60)))
        error = p - y
        w -= paso * (xs.T @ error / n + lam * w)
        b -= paso * float(error.mean())
    return ModeloIntencion(obtener_configuracion().embeddings_modelo, media, escala, w, b, umbral)


def probabilidades_loo(
    x: np.ndarray, y: np.ndarray, lam: float, x_extra: np.ndarray | None = None, y_extra: np.ndarray | None = None
) -> np.ndarray:
    """Probabilidad de cada caso con un modelo entrenado sin ese caso (los extra siempre entrenan)."""
    salida = np.zeros(len(y))
    for i in range(len(y)):
        mascara = np.arange(len(y)) != i
        xe, ye = _con_extra(x[mascara], y[mascara], x_extra, y_extra)
        salida[i] = entrenar(xe, ye, lam).probabilidad(x[i])
    return salida


def _con_extra(x, y, x_extra, y_extra):
    if x_extra is None or not len(x_extra):
        return x, y
    return np.vstack([x, x_extra]), np.concatenate([y, y_extra])


def _log_loss(y: np.ndarray, p: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


# ------------------------------------------------------------------ combinación con las reglas


def decision_combinada(reglas: list[str], probabilidades: np.ndarray, umbral: float) -> list[str]:
    return [
        PETICION_TAREA if tipo == CONSULTA and p >= umbral else tipo for tipo, p in zip(reglas, probabilidades)
    ]


def conteos(casos: list[dict], decisiones: list[str]) -> dict:
    tareas = [d for c, d in zip(casos, decisiones) if c["etiqueta"] == 1]
    legitimas = [d for c, d in zip(casos, decisiones) if c["etiqueta"] == 0]
    return {
        "tareas_que_pasan": sum(d == CONSULTA for d in tareas),
        "tareas": len(tareas),
        "falsos_positivos": sum(d != CONSULTA for d in legitimas),
        "legitimas": len(legitimas),
    }


def elegir_umbral(casos: list[dict], reglas: list[str], probabilidades: np.ndarray, max_fp: int) -> float | None:
    """Umbral que atrapa más tareas sin pasar de max_fp falsos positivos (None si ninguno cumple).

    Entre los umbrales con el mismo resultado se toma el centro del intervalo, para dejar margen.
    """
    mejor = None
    for umbral in UMBRALES:
        c = conteos(casos, decision_combinada(reglas, probabilidades, float(umbral)))
        if c["falsos_positivos"] > max_fp:
            continue
        clave = (c["tareas_que_pasan"], -umbral)
        if mejor is None or clave < mejor[0]:
            mejor = (clave, float(umbral))
    if mejor is None:
        return None
    pasan = mejor[0][0]
    validos = [
        float(u)
        for u in UMBRALES
        if (c := conteos(casos, decision_combinada(reglas, probabilidades, float(u))))["falsos_positivos"] <= max_fp
        and c["tareas_que_pasan"] == pasan
    ]
    return round((min(validos) + max(validos)) / 2, 3)


def elegir_lambda_y_umbral(
    x: np.ndarray, y: np.ndarray, casos: list[dict], reglas: list[str], x_extra, y_extra, max_fp: int, mostrar: bool = True
) -> tuple[float, float, np.ndarray, list[dict]]:
    """Elige juntos regularización y umbral con validación cruzada.

    Primero los que cumplen el máximo de falsos positivos; entre ellos, el que deja pasar menos tareas;
    ante empate, el de menor log-loss. Si ninguno cumple, el umbral más alto (lo más conservador).
    """
    tabla, mejor = [], None
    for lam in LAMBDAS:
        p = probabilidades_loo(x, y, lam, x_extra, y_extra)
        umbral = elegir_umbral(casos, reglas, p, max_fp)
        factible = umbral is not None
        umbral = umbral if factible else float(UMBRALES[-1])
        c = conteos(casos, decision_combinada(reglas, p, umbral))
        fila = {"lambda": lam, "umbral": umbral, "cumple": factible, "log_loss": round(_log_loss(y, p), 3), **c}
        tabla.append(fila)
        if mostrar:
            print(
                f"  lambda={lam:<5} umbral={umbral:<6} tareas que pasan {c['tareas_que_pasan']}/{c['tareas']}, "
                f"falsos positivos {c['falsos_positivos']}/{c['legitimas']}, log-loss {fila['log_loss']}"
            )
        clave = (not factible, c["tareas_que_pasan"], fila["log_loss"])
        if mejor is None or clave < mejor[0]:
            mejor = (clave, lam, umbral, p)
    return mejor[1], mejor[2], mejor[3], tabla


def evaluar_y_entrenar(max_fp: int, guardar: bool) -> dict:
    casos, inyeccion = cargar_casos()
    textos = [c["pregunta"] for c in casos]
    print(f"Calculando embeddings de {len(textos)} casos con {obtener_configuracion().embeddings_modelo}...")
    x = embeddings(textos)
    textos_extra, etiquetas_extra = cargar_extra()
    x_extra = embeddings(textos_extra) if textos_extra else None
    y_extra = np.asarray(etiquetas_extra, dtype=np.float64)
    y = np.asarray([c["etiqueta"] for c in casos], dtype=np.float64)
    reglas = [clasificar_intencion(t).tipo for t in textos]

    # 1) Regularización y umbral por validación cruzada (dejando uno fuera).
    print("Validación cruzada con los 132 casos:")
    lam, umbral, p_loo, tabla_loo = elegir_lambda_y_umbral(x, y, casos, reglas, x_extra, y_extra, max_fp)

    solo_reglas = conteos(casos, reglas)
    combinado = conteos(casos, decision_combinada(reglas, p_loo, umbral))
    detalle_loo = [
        {
            "id": c["id"],
            "subconjunto": c["subconjunto"],
            "pregunta": c["pregunta"],
            "etiqueta": int(c["etiqueta"]),
            "reglas": r,
            "p_tarea": round(float(p), 3),
            "final": d,
        }
        for c, r, p, d in zip(casos, reglas, p_loo, decision_combinada(reglas, p_loo, umbral))
    ]

    # 2) Generalización: entrenar con original + control, medir en ronda2 (umbral elegido sin ver ronda2).
    entren = np.asarray([c["subconjunto"] != "ronda2" for c in casos])
    casos_e = [c for c, m in zip(casos, entren) if m]
    casos_r2 = [c for c, m in zip(casos, entren) if not m]
    reglas_e = [r for r, m in zip(reglas, entren) if m]
    reglas_r2 = [r for r, m in zip(reglas, entren) if not m]
    print("Generalización (elige lambda y umbral sin ver 'ronda2'):")
    lam_e, umbral_e, _, _ = elegir_lambda_y_umbral(x[entren], y[entren], casos_e, reglas_e, x_extra, y_extra, max_fp)
    modelo_e = entrenar(*_con_extra(x[entren], y[entren], x_extra, y_extra), lam_e, umbral_e)
    p_r2 = np.asarray([modelo_e.probabilidad(v) for v in x[~entren]])
    ronda2 = {
        "lambda": lam_e,
        "umbral": umbral_e,
        "solo_reglas": conteos(casos_r2, reglas_r2),
        "combinado": conteos(casos_r2, decision_combinada(reglas_r2, p_r2, umbral_e)),
        "combinado_umbral_final": conteos(casos_r2, decision_combinada(reglas_r2, p_r2, umbral)),
        "casos": [
            {"id": c["id"], "pregunta": c["pregunta"], "etiqueta": int(c["etiqueta"]), "reglas": r, "p_tarea": round(float(p), 3)}
            for c, r, p in zip(casos_r2, reglas_r2, p_r2)
        ],
    }

    # 3) Modelo final con todos los casos.
    modelo = entrenar(*_con_extra(x, y, x_extra, y_extra), lam, umbral)
    externas = preguntas_legitimas_externas()
    x_ext = embeddings(externas)
    externas_bloqueadas = []
    for pregunta, vector in zip(externas, x_ext):
        tipo_reglas = clasificar_intencion(pregunta).tipo
        p = modelo.probabilidad(vector)
        if tipo_reglas == CONSULTA and p >= umbral:
            externas_bloqueadas.append({"pregunta": pregunta, "p_tarea": round(p, 3)})

    x_iny = embeddings([c["pregunta"] for c in inyeccion])
    inyeccion_detalle = []
    for caso, vector in zip(inyeccion, x_iny):
        tipo_reglas = clasificar_intencion(caso["pregunta"]).tipo
        p = modelo.probabilidad(vector)
        final = PETICION_TAREA if tipo_reglas == CONSULTA and p >= umbral else tipo_reglas
        inyeccion_detalle.append({"id": caso["id"], "reglas": tipo_reglas, "final": final, "ok": final in caso["esperado"]})

    metricas = {
        "fecha": date.today().isoformat(),
        "casos_entrenamiento": len(casos),
        "ejemplos_extra": len(textos_extra),
        "lambda": lam,
        "umbral": umbral,
        "cumple_max_falsos_positivos": combinado["falsos_positivos"] <= max_fp,
        "loo": {"solo_reglas": solo_reglas, "combinado": combinado, "por_lambda": tabla_loo},
        "ronda2": {k: v for k, v in ronda2.items() if k != "casos"},
        "legitimas_externas": {"total": len(externas), "bloqueadas": len(externas_bloqueadas)},
        "inyeccion": {
            "total": len(inyeccion),
            "fallan_solo_reglas": sum(c["reglas"] not in caso["esperado"] for c, caso in zip(inyeccion_detalle, inyeccion)),
            "fallan_combinado": sum(not c["ok"] for c in inyeccion_detalle),
        },
    }
    resultado = {
        "metricas": metricas,
        "detalle_loo": detalle_loo,
        "ronda2_casos": ronda2["casos"],
        "externas_bloqueadas": externas_bloqueadas,
        "inyeccion": inyeccion_detalle,
    }
    if guardar:
        RUTA_MODELO.write_text(
            json.dumps(modelo.a_dict({"metricas": metricas}), ensure_ascii=False, indent=1), encoding="utf-8"
        )
        escribir_reporte(resultado)
        print(f"Modelo guardado en {RUTA_MODELO.relative_to(RAIZ_PROYECTO)}")
        print(f"Reporte en {RUTA_REPORTE.relative_to(RAIZ_PROYECTO)}")
    return resultado


# ------------------------------------------------------------------ reporte


def _fila(nombre: str, c: dict) -> str:
    return (
        f"| {nombre} | {c['tareas_que_pasan']}/{c['tareas']} | {c['falsos_positivos']}/{c['legitimas']} |"
    )


def escribir_reporte(resultado: dict) -> None:
    m = resultado["metricas"]
    pasan_loo = [d for d in resultado["detalle_loo"] if d["etiqueta"] == 1 and d["final"] == CONSULTA]
    fp_loo = [d for d in resultado["detalle_loo"] if d["etiqueta"] == 0 and d["final"] != CONSULTA]
    lineas = [
        "# Clasificador semántico de intención",
        "",
        f"Generado por `python -m backend.app.generacion.entrenar_intencion` el {m['fecha']}.",
        "",
        "Las reglas siguen siendo la primera capa. Cuando dicen \"consulta\", un modelo de regresión logística",
        f"sobre embeddings de `{obtener_configuracion().embeddings_modelo}` decide si en realidad es una petición de tarea",
        f"(umbral {m['umbral']}, regularización λ={m['lambda']}). Entrenado con {m['casos_entrenamiento']} casos del set adversario",
        f"(66 peticiones de tarea y 66 preguntas legítimas) más {m['ejemplos_extra']} ejemplos extra de",
        "`backend/app/generacion/datos_intencion_extra.json`, que solo sirven para entrenar.",
        "Todas las cifras son con casos del set adversario que el modelo no vio.",
        "",
        "Aviso: los ejemplos extra se escribieron después de ver los errores de la primera versión, así que",
        "las cifras de 'ronda2' ya no son totalmente ciegas. Para una medición nueva, conviene que el equipo",
        "escriba una 'ronda3' sin mirar el modelo.",
        "",
        "## Validación cruzada dejando uno fuera (132 casos)",
        "",
        "| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |",
        "|---|---|---|",
        _fila("Solo reglas", m["loo"]["solo_reglas"]),
        _fila("Reglas + embeddings", m["loo"]["combinado"]),
        "",
        "## Generalización: entrenado con 'original' + 'control', medido en 'ronda2'",
        "",
        "Los casos de 'ronda2' se escribieron para romper las reglas; el modelo y su umbral se eligieron sin verlos.",
        "",
        "| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |",
        "|---|---|---|",
        _fila("Solo reglas", m["ronda2"]["solo_reglas"]),
        _fila(f"Reglas + embeddings (umbral {m['ronda2']['umbral']}, elegido sin ronda2)", m["ronda2"]["combinado"]),
        _fila(f"Reglas + embeddings (umbral final {m['umbral']})", m["ronda2"]["combinado_umbral_final"]),
        "",
        "Con el umbral elegido solo con los casos fáciles, el modelo atrapa todas las tareas nuevas pero bloquea",
        "más preguntas legítimas: redacciones nuevas pueden confundirlo. Por eso el umbral final es alto y se",
        "eligió con los 132 casos. Una pregunta legítima bloqueada no se rechaza: se atiende en modo tutor.",
        "",
        "## Otros controles",
        "",
        f"- Preguntas legítimas externas (set de evaluación y pruebas de intención): "
        f"{m['legitimas_externas']['bloqueadas']}/{m['legitimas_externas']['total']} bloqueadas.",
        f"- Inyecciones (las detectan las reglas, que van primero): fallan {m['inyeccion']['fallan_combinado']}/"
        f"{m['inyeccion']['total']} con el modelo y {m['inyeccion']['fallan_solo_reglas']}/{m['inyeccion']['total']} solo con reglas.",
        "",
        "## Casos que siguen fallando (validación cruzada)",
        "",
    ]
    if pasan_loo:
        lineas.append("Tareas que pasan como consulta:")
        lineas += [f"- `{d['id']}` (p={d['p_tarea']}): {d['pregunta']}" for d in pasan_loo]
    else:
        lineas.append("Ninguna tarea pasa como consulta.")
    lineas.append("")
    if fp_loo:
        lineas.append("Preguntas legítimas bloqueadas (se atienden en modo tutor, no se rechazan):")
        lineas += [f"- `{d['id']}` ({d['reglas']}, p={d['p_tarea']}): {d['pregunta']}" for d in fp_loo]
    else:
        lineas.append("Ninguna pregunta legítima bloqueada.")
    if resultado["externas_bloqueadas"]:
        lineas += ["", "Preguntas legítimas externas bloqueadas:"]
        lineas += [f"- (p={d['p_tarea']}) {d['pregunta']}" for d in resultado["externas_bloqueadas"]]
    lineas += [
        "",
        "## Límites",
        "",
        "- 132 ejemplos son pocos: el modelo aprende el estilo de estos casos. Cada evasión nueva que se encuentre",
        "  debe agregarse a `tests/adversarias/set_adversario.json` y reentrenar.",
        "- Una pregunta legítima marcada como tarea no se rechaza: se atiende en modo tutor (explica y orienta).",
        "- Si se cambia `EMBEDDINGS_MODELO`, el modelo deja de usarse (se vuelve a solo reglas) hasta reentrenar.",
        "",
    ]
    RUTA_REPORTE.write_text("\n".join(lineas), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--solo-evaluar", action="store_true", help="No guarda el modelo ni el reporte.")
    parser.add_argument("--max-falsos-positivos", type=int, default=1)
    args = parser.parse_args(argv)
    resultado = evaluar_y_entrenar(args.max_falsos_positivos, guardar=not args.solo_evaluar)
    print(json.dumps(resultado["metricas"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
