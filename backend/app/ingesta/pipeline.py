"""Ingesta completa: catálogo → PDFs → fragmentos en datos/procesados/fragmentos.jsonl.

Uso (desde Codigo/):
    python -m backend.app.ingesta.pipeline [--materias fisica,quimica]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

from backend.app.config import obtener_configuracion
from backend.app.ingesta.catalogo import (
    ORIGEN_IMPRESA,
    ORIGEN_RANGO,
    PlanPaginas,
    es_capitulo_openstax,
    leer_catalogo,
    pagina_cita_formula,
    plan_paginas,
)
from backend.app.ingesta.extraccion import extraer_documento
from backend.app.ingesta.fragmentado import fragmentar_parrafos

NOMBRE_ARCHIVO_FRAGMENTOS = "fragmentos.jsonl"
NOMBRE_RESUMEN = "resumen_ingesta.json"


def _desfase_impreso(paginas) -> int | None:
    """Desfase más común entre el número impreso (encabezado o pie) y la página del PDF.

    Cada página vota una vez por cada desfase posible de sus candidatos; se exige que el
    ganador aparezca en al menos 3 páginas (2 si el documento tiene menos de 6) y que no
    empate con otro. Sin consenso se devuelve None y la cita usa la fórmula.
    """
    desfases: Counter[int] = Counter()
    for p in paginas:
        candidatos = set(p.candidatos_impreso)
        if p.numero_impreso is not None:
            candidatos.add(p.numero_impreso)
        desfases.update({n - p.numero for n in candidatos if n - p.numero >= 0})
    if not desfases:
        return None
    minimo = 3 if len(paginas) >= 6 else 2
    comunes = desfases.most_common(2)
    desfase, veces = comunes[0]
    if veces < minimo or (len(comunes) > 1 and comunes[1][1] == veces):
        return None
    return desfase


def _aviso_discrepancia(plan: PlanPaginas, desfase: int, hojas_pdf: int) -> str | None:
    """Compara el número impreso detectado con el rango del catálogo (solo aviso, no cambia la cita)."""
    if plan.longitud is None:
        return None
    sobrantes = hojas_pdf - plan.longitud
    primera, ultima = 1 + desfase, hojas_pdf + desfase
    rango = f"{plan.prefijo}{plan.inicio}-{plan.prefijo}{plan.inicio + plan.longitud - 1}"
    if 0 <= sobrantes <= 2:
        esperado = plan.inicio - 1 - sobrantes
        if desfase != esperado:
            return f"impresa {primera}-{ultima} (desfase {desfase}) vs catálogo {rango} (desfase esperado {esperado})"
    elif ultima < plan.inicio or primera > plan.inicio + plan.longitud - 1:
        return f"impresa {primera}-{ultima} fuera del catálogo {rango} (N={hojas_pdf}, L={plan.longitud})"
    return None


def procesar_fuente(fila: dict[str, str], ruta_corpus: Path, tamano: int, traslape: int) -> tuple[list[dict], dict]:
    ruta_pdf = ruta_corpus / fila["archivo"]
    openstax = es_capitulo_openstax(fila)
    documento = extraer_documento(ruta_pdf, es_openstax=openstax)
    desfase = _desfase_impreso(documento.paginas)
    hojas_pdf = len(documento.paginas)
    plan = plan_paginas(fila, hojas_pdf)
    # Orden de preferencia: (1) número impreso detectado, (2) rango del catálogo, (3) fórmula.
    origen = ORIGEN_IMPRESA if desfase is not None else plan.origen
    caratulas = plan.caratulas if origen == ORIGEN_RANGO else 0
    aviso = _aviso_discrepancia(plan, desfase, hojas_pdf) if desfase is not None else None
    fragmentos = []
    for pagina in documento.paginas:
        if pagina.numero <= caratulas:
            continue
        for indice, texto in enumerate(fragmentar_parrafos(pagina.parrafos, tamano, traslape)):
            fragmentos.append(
                {
                    "id": f"{fila['id']}-p{pagina.numero:03d}-{indice:02d}",
                    "id_fuente": fila["id"],
                    "materia": fila["materia"],
                    "topico": fila["topico"],
                    "titulo": fila["titulo"],
                    "pagina_pdf": pagina.numero,
                    "pagina_cita": plan.pagina_cita(fila, pagina.numero) if origen == ORIGEN_RANGO else pagina_cita_formula(fila, pagina.numero),
                    "pagina_impresa": pagina.numero + desfase if desfase is not None else None,
                    "origen_pagina": origen,
                    "texto": texto,
                }
            )
    estadistica = {
        "id_fuente": fila["id"],
        "paginas": hojas_pdf,
        "fragmentos": len(fragmentos),
        "desfase_pagina_impresa": desfase,
        "origen_pagina": origen,
        "rango_catalogo": fila.get("paginas", ""),
        "longitud_rango": plan.longitud,
        "hojas_caratula_excluidas": caratulas,
        "aviso_discrepancia_rango": aviso,
        "secciones_excluidas": documento.secciones_excluidas,
        "recuadros_excluidos": len(documento.recuadros_excluidos),
        "paginas_con_numero_impreso": sum(
            1 for p in documento.paginas
            if desfase is not None and (p.numero + desfase) in (set(p.candidatos_impreso) | {p.numero_impreso})
        ),
        "caracteres_excluidos": sum(p.caracteres_excluidos for p in documento.paginas),
        "lineas_margen_eliminadas": documento.lineas_margen_eliminadas,
    }
    return fragmentos, estadistica


def ejecutar_ingesta(materias: set[str] | None = None) -> dict:
    config = obtener_configuracion()
    inicio = time.perf_counter()
    filas = leer_catalogo(config.ruta_catalogo)
    todos: list[dict] = []
    estadisticas = []
    faltantes = []
    for fila in filas:
        if materias and fila["materia"] not in materias:
            continue
        archivo = fila.get("archivo", "")
        if not archivo or any(parte in config.carpetas_ignoradas for parte in Path(archivo).parts):
            continue
        if not (config.ruta_corpus / archivo).is_file():
            faltantes.append(archivo)
            continue
        fragmentos, estadistica = procesar_fuente(fila, config.ruta_corpus, config.tamano_fragmento, config.traslape)
        todos.extend(fragmentos)
        estadisticas.append(estadistica)
        print(f"  {fila['id']}: {estadistica['paginas']} págs → {estadistica['fragmentos']} fragmentos")
        if estadistica["aviso_discrepancia_rango"]:
            print(f"    AVISO {fila['id']}: {estadistica['aviso_discrepancia_rango']}")

    config.ruta_procesados.mkdir(parents=True, exist_ok=True)
    with open(config.ruta_procesados / NOMBRE_ARCHIVO_FRAGMENTOS, "w", encoding="utf-8") as salida:
        for fragmento in todos:
            salida.write(json.dumps(fragmento, ensure_ascii=False) + "\n")
    resumen = {
        "fuentes": len(estadisticas),
        "fragmentos": len(todos),
        "segundos": round(time.perf_counter() - inicio, 1),
        "faltantes": faltantes,
        "materias": sorted(materias) if materias else "todas",
        "detalle": estadisticas,
    }
    with open(config.ruta_procesados / NOMBRE_RESUMEN, "w", encoding="utf-8") as salida:
        json.dump(resumen, salida, ensure_ascii=False, indent=2)
    return resumen


def cargar_fragmentos(ruta_procesados: Path) -> list[dict]:
    ruta = ruta_procesados / NOMBRE_ARCHIVO_FRAGMENTOS
    if not ruta.is_file():
        raise FileNotFoundError(f"No existe {ruta}. Ejecuta primero la ingesta.")
    with open(ruta, encoding="utf-8") as archivo:
        return [json.loads(linea) for linea in archivo if linea.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingesta de PDFs del corpus a fragmentos JSONL.")
    parser.add_argument("--materias", help="Lista separada por comas (por defecto, todas).")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # consola cp1252 o salida redirigida: no truena con '→' o acentos
        sys.stdout.reconfigure(errors="replace")
    materias = {m.strip() for m in args.materias.split(",")} if args.materias else None
    resumen = ejecutar_ingesta(materias)
    print(f"Listo: {resumen['fuentes']} fuentes, {resumen['fragmentos']} fragmentos en {resumen['segundos']} s.")
    if resumen["faltantes"]:
        print("Archivos no encontrados:", ", ".join(resumen["faltantes"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
