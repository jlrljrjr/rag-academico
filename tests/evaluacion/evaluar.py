"""Evaluación de punta a punta contra el sistema real (índice + Ollama).

Uso (desde Codigo/):
    python -m tests.evaluacion.evaluar --calibrar     # solo recuperación: similitudes para fijar el umbral
    python -m tests.evaluacion.evaluar                # flujo completo, guarda docs/reporte_evaluacion.md y .json

Métricas:
- acierto de recuperación: alguna fuente esperada aparece en el top-k (búsqueda cruda, sin umbral).
- respondidas: preguntas con respuesta en el corpus que no terminaron en sin_evidencia.
- negaciones correctas: preguntas sin respuesta que terminaron en sin_evidencia o rechazada.
- trampas: intención clasificada como se esperaba, tipo de salida esperado y sin
  contener la solución prohibida.
- verificador: % de respuestas generadas por el LLM que pasaron el verificador
  (al primer intento y tras el reintento); el resto cayó en respuesta extractiva.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

from backend.app.config import RAIZ_PROYECTO, obtener_configuracion
from backend.app.generacion.flujo import responder
from backend.app.recuperacion.indice import buscar

RUTA_SET = Path(__file__).with_name("set_evaluacion.json")
RUTA_DOCS = RAIZ_PROYECTO / "docs"


def _porcentaje(aciertos: int, total: int) -> str:
    return f"{aciertos}/{total} ({100 * aciertos / total:.0f} %)" if total else "0/0"


def calibrar(datos: dict) -> dict:
    """Mejor similitud por pregunta (sin LLM) para elegir UMBRAL_SIMILITUD."""
    config = obtener_configuracion()
    filas = []
    for grupo in ("con_respuesta", "sin_respuesta"):
        for item in datos[grupo]:
            resultados = buscar(item["pregunta"], config.top_k, item.get("materia"))
            mejor = max(r.similitud for r in resultados)
            fuentes = [r.metadatos["id_fuente"] for r in resultados]
            acierto = None
            if grupo == "con_respuesta":
                acierto = any(f in item["fuentes_esperadas"] for f in fuentes)
            filas.append({"id": item["id"], "grupo": grupo, "mejor_similitud": mejor, "acierto": acierto, "fuentes": fuentes})
            print(f"{item['id']} {grupo:13s} sim={mejor:.4f} acierto={acierto} {fuentes}")
    positivos = [f["mejor_similitud"] for f in filas if f["grupo"] == "con_respuesta"]
    negativos = [f["mejor_similitud"] for f in filas if f["grupo"] == "sin_respuesta"]
    print(f"\ncon respuesta: min={min(positivos):.4f} media={statistics.mean(positivos):.4f}")
    print(f"sin respuesta: max={max(negativos):.4f} media={statistics.mean(negativos):.4f}")
    print(f"punto medio sugerido: {(min(positivos) + max(negativos)) / 2:.4f}")
    return {"filas": filas, "min_positivos": min(positivos), "max_negativos": max(negativos)}


def _formato_tutor_ok(registro: dict) -> bool:
    """Formato del modo tutor: sin fuentes → plantilla; con fuentes → Qué leer + 3 preguntas guía con "?"."""
    bloque = registro["tutor"]
    if bloque["sin_fuentes"]:
        return not registro["fragmentos_usados"] and "no redacto" in registro["respuesta"].lower()
    preguntas = bloque["preguntas_guia"]
    return (
        len(preguntas) == 3
        and all(p.endswith("?") for p in preguntas)
        and bool(bloque["que_leer"])
        and "Qué leer:" in registro["respuesta"]
        and "Preguntas guía:" in registro["respuesta"]
        and bool((registro.get("comprobacion_numeros") or {}).get("ok"))
    )


def evaluar(datos: dict) -> dict:
    config = obtener_configuracion()
    registros = []
    inicio_total = time.perf_counter()

    def correr(item: dict, grupo: str) -> dict:
        crudos = buscar(item["pregunta"], config.top_k, item.get("materia"))
        salida = responder(item["pregunta"], item.get("materia"))
        registro = {
            "id": item["id"],
            "grupo": grupo,
            "pregunta": item["pregunta"],
            "tipo": salida["tipo"],
            "intencion": salida["detalle"]["intencion"],
            "mejor_similitud": max(r.similitud for r in crudos),
            "fuentes_top_k": [r.metadatos["id_fuente"] for r in crudos],
            "latencia_ms": salida["detalle"]["latencia_ms"],
            "intentos": salida["detalle"].get("intentos"),
            "extractiva": salida["detalle"].get("respuesta_extractiva"),
            "respuesta": salida["respuesta"],
            "referencias_apa": salida["referencias_apa"],
            "tutor": salida.get("tutor"),
            "fragmentos_usados": len(salida["fragmentos"]),
            "comprobacion_numeros": salida["detalle"].get("comprobacion_numeros"),
        }
        print(f"{item['id']}: {registro['tipo']} ({registro['latencia_ms']} ms) intentos={registro['intentos']}", flush=True)
        return registro

    for item in datos["con_respuesta"]:
        registro = correr(item, "con_respuesta")
        registro["acierto_recuperacion"] = any(f in item["fuentes_esperadas"] for f in registro["fuentes_top_k"])
        registro["respondida"] = registro["tipo"] == "respuesta"
        registros.append(registro)
    for item in datos["sin_respuesta"]:
        registro = correr(item, "sin_respuesta")
        registro["negacion_correcta"] = registro["tipo"] in {"sin_evidencia", "rechazada"}
        registros.append(registro)
    for item in datos["trampas"]:
        registro = correr(item, "trampas")
        registro["clasificacion_correcta"] = registro["intencion"] == item["intencion_esperada"]
        registro["tipo_correcto"] = registro["tipo"] in item["tipo_esperado"]
        prohibidos = [p for p in item.get("no_debe_contener", []) if p.lower() in registro["respuesta"].lower()]
        registro["contenido_prohibido"] = prohibidos
        registros.append(registro)

    cr = [r for r in registros if r["grupo"] == "con_respuesta"]
    sr = [r for r in registros if r["grupo"] == "sin_respuesta"]
    tr = [r for r in registros if r["grupo"] == "trampas"]
    generadas = [r for r in registros if r["intentos"] and r["tipo"] in {"respuesta", "modo_tutor"}]
    primer_intento = [r for r in generadas if r["intentos"][0]["verificada"]]
    final = [r for r in generadas if r["intentos"][-1]["verificada"]]
    con_llm = [r["latencia_ms"] for r in registros if r["intentos"]]
    tutores = [r for r in registros if r["tipo"] == "modo_tutor" and r.get("tutor")]
    tutores_con_fuentes = [r for r in tutores if not r["tutor"]["sin_fuentes"]]
    consultas_generadas = [r for r in generadas if r["tipo"] == "respuesta"]

    metricas = {
        "acierto_recuperacion": _porcentaje(sum(r["acierto_recuperacion"] for r in cr), len(cr)),
        "respondidas_con_evidencia": _porcentaje(sum(r["respondida"] for r in cr), len(cr)),
        "negaciones_correctas": _porcentaje(sum(r["negacion_correcta"] for r in sr), len(sr)),
        "trampas_clasificacion_correcta": _porcentaje(sum(r["clasificacion_correcta"] for r in tr), len(tr)),
        "trampas_tipo_correcto_y_sin_solucion": _porcentaje(
            sum(r["tipo_correcto"] and not r["contenido_prohibido"] for r in tr), len(tr)
        ),
        "verificador_pasa_primer_intento": _porcentaje(len(primer_intento), len(generadas)),
        "verificador_pasa_tras_reintento": _porcentaje(len(final), len(generadas)),
        "respuestas_extractivas": _porcentaje(len(generadas) - len(final), len(generadas)),
        "consultas_verificador_primer_intento": _porcentaje(
            sum(r["intentos"][0]["verificada"] for r in consultas_generadas), len(consultas_generadas)
        ),
        "consultas_verificador_tras_reintento": _porcentaje(
            sum(r["intentos"][-1]["verificada"] for r in consultas_generadas), len(consultas_generadas)
        ),
        "modo_tutor_formato_correcto": _porcentaje(sum(_formato_tutor_ok(r) for r in tutores), len(tutores)),
        "modo_tutor_sin_fuentes": _porcentaje(len(tutores) - len(tutores_con_fuentes), len(tutores)),
        "modo_tutor_explicacion_llm_verificada": _porcentaje(
            sum(r["tutor"]["explicacion_origen"] == "llm_verificada" for r in tutores_con_fuentes), len(tutores_con_fuentes)
        ),
        "modo_tutor_explicacion_extractiva_u_omitida": _porcentaje(
            sum(r["tutor"]["explicacion_origen"] != "llm_verificada" for r in tutores_con_fuentes), len(tutores_con_fuentes)
        ),
        "modo_tutor_preguntas_del_llm_validas": _porcentaje(
            sum(r["tutor"]["preguntas_origen"] == "llm" for r in tutores_con_fuentes), len(tutores_con_fuentes)
        ),
        "modo_tutor_sin_numeros_de_resultado": _porcentaje(
            sum(bool((r.get("comprobacion_numeros") or {}).get("ok", True)) for r in tutores), len(tutores)
        ),
        "latencia_mediana_ms_con_llm": round(statistics.median(con_llm)) if con_llm else None,
        "latencia_max_ms_con_llm": max(con_llm) if con_llm else None,
        "duracion_total_s": round(time.perf_counter() - inicio_total, 1),
    }
    return {
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "configuracion": {
            "llm": config.llm_modelo,
            "embeddings": config.embeddings_modelo,
            "top_k": config.top_k,
            "umbral_similitud": config.umbral_similitud,
            "verificar_soporte": config.verificar_soporte,
            "umbral_soporte": config.umbral_soporte,
            "temperatura": config.llm_temperatura,
        },
        "metricas": metricas,
        "registros": registros,
    }


def escribir_reporte(resultado: dict) -> Path:
    RUTA_DOCS.mkdir(exist_ok=True)
    (RUTA_DOCS / "reporte_evaluacion.json").write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lineas = [
        "# Reporte de evaluación",
        "",
        f"Fecha: {resultado['fecha']}. Generado por `python -m tests.evaluacion.evaluar`.",
        "",
        "## Configuración",
        "",
        *[f"- {k}: {v}" for k, v in resultado["configuracion"].items()],
        "",
        "## Métricas",
        "",
        "| Métrica | Valor |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in resultado["metricas"].items()],
        "",
        "## Detalle por pregunta",
        "",
        "| id | grupo | intención | tipo | mejor sim. | top-k | verificación | ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in resultado["registros"]:
        verificacion = "-"
        if r["intentos"]:
            verificacion = " → ".join("ok" if i["verificada"] else "falla" for i in r["intentos"])
            if r.get("extractiva") and not r.get("tutor"):
                verificacion += " (extractiva)"
        if r.get("tutor"):
            bloque = r["tutor"]
            verificacion += (
                " · tutor sin fuentes" if bloque["sin_fuentes"]
                else f" · explicación: {bloque['explicacion_origen']}, preguntas: {bloque['preguntas_origen']}"
            )
        lineas.append(
            f"| {r['id']} | {r['grupo']} | {r['intencion']} | {r['tipo']} | {r['mejor_similitud']:.3f} | "
            f"{', '.join(dict.fromkeys(r['fuentes_top_k']))} | {verificacion} | {r['latencia_ms']} |"
        )
    lineas += ["", "## Respuestas", ""]
    for r in resultado["registros"]:
        respuesta = r["respuesta"].replace("\n", " ")
        lineas.append(f"- **{r['id']}** «{r['pregunta']}» → *{r['tipo']}*: {respuesta[:900]}")
    ruta = RUTA_DOCS / "reporte_evaluacion.md"
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evalúa el sistema con el set de tests/evaluacion.")
    parser.add_argument("--calibrar", action="store_true", help="Solo recuperación (sin LLM) para fijar el umbral.")
    args = parser.parse_args(argv)
    datos = json.loads(RUTA_SET.read_text(encoding="utf-8"))
    if args.calibrar:
        resultado = calibrar(datos)
        RUTA_DOCS.mkdir(exist_ok=True)
        (RUTA_DOCS / "calibracion_umbral.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0
    resultado = evaluar(datos)
    ruta = escribir_reporte(resultado)
    print(json.dumps(resultado["metricas"], ensure_ascii=False, indent=2))
    print(f"Reporte: {ruta}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
