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
from backend.app.ingesta.catalogo import es_capitulo_openstax, leer_catalogo, pagina_cita_formula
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


def procesar_fuente(fila: dict[str, str], ruta_corpus: Path, tamano: int, traslape: int) -> tuple[list[dict], dict]:
    ruta_pdf = ruta_corpus / fila["archivo"]
    openstax = es_capitulo_openstax(fila)
    documento = extraer_documento(ruta_pdf, es_openstax=openstax)
    desfase = _desfase_impreso(documento.paginas)
    fragmentos = []
    for pagina in documento.paginas:
        for indice, texto in enumerate(fragmentar_parrafos(pagina.parrafos, tamano, traslape)):
            fragmentos.append(
                {
                    "id": f"{fila['id']}-p{pagina.numero:03d}-{indice:02d}",
                    "id_fuente": fila["id"],
                    "materia": fila["materia"],
                    "topico": fila["topico"],
                    "titulo": fila["titulo"],
                    "pagina_pdf": pagina.numero,
                    "pagina_cita": pagina_cita_formula(fila, pagina.numero),
                    "pagina_impresa": pagina.numero + desfase if desfase is not None else None,
                    "texto": texto,
                }
            )
    estadistica = {
        "id_fuente": fila["id"],
        "paginas": len(documento.paginas),
        "fragmentos": len(fragmentos),
        "desfase_pagina_impresa": desfase,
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
    materias = {m.strip() for m in args.materias.split(",")} if args.materias else None
    resumen = ejecutar_ingesta(materias)
    print(f"Listo: {resumen['fuentes']} fuentes, {resumen['fragmentos']} fragmentos en {resumen['segundos']} s.")
    if resumen["faltantes"]:
        print("Archivos no encontrados:", ", ".join(resumen["faltantes"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
