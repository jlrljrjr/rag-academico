"""CLI idempotente para (re)construir el índice vectorial.

Uso (desde Codigo/):
    python -m backend.app.recuperacion.indexar            # agrega/actualiza (upsert) y quita ids obsoletos
    python -m backend.app.recuperacion.indexar --reconstruir   # borra la colección y la vuelve a crear
    python -m backend.app.recuperacion.indexar --materias fisica,quimica

Es idempotente: los ids de fragmento son deterministas (id_fuente-página-índice) y se
usa upsert; los fragmentos que ya están indexados con el mismo texto no se vuelven a
embeber, y los ids que ya no existen en el JSONL se eliminan del índice.
"""
from __future__ import annotations

import argparse
import sys
import time

from backend.app.config import obtener_configuracion
from backend.app.ingesta.pipeline import cargar_fragmentos
from backend.app.ollama_cliente import embeber
from backend.app.recuperacion.indice import borrar_coleccion, metadatos_para_indice, obtener_coleccion


def indexar(materias: set[str] | None = None, reconstruir: bool = False) -> dict:
    config = obtener_configuracion()
    inicio = time.perf_counter()
    fragmentos = cargar_fragmentos(config.ruta_procesados)
    if materias:
        fragmentos = [f for f in fragmentos if f["materia"] in materias]
    if reconstruir:
        borrar_coleccion()
    coleccion = obtener_coleccion(crear=True)

    existentes = coleccion.get(include=["documents", "metadatas"])
    texto_existente = dict(zip(existentes["ids"], existentes["documents"]))
    metadatos_existentes = dict(zip(existentes["ids"], existentes["metadatas"]))
    materia_existente = {i: m.get("materia") for i, m in metadatos_existentes.items()}

    # Ids obsoletos (de las materias procesadas) que ya no están en el JSONL.
    ids_nuevos = {f["id"] for f in fragmentos}
    obsoletos = [
        i for i in texto_existente
        if i not in ids_nuevos and (not materias or materia_existente.get(i) in materias)
    ]
    if obsoletos:
        coleccion.delete(ids=obsoletos)

    pendientes = [f for f in fragmentos if texto_existente.get(f["id"]) != f["texto"]]

    # Mismo texto pero metadatos distintos (p. ej. cambió la página impresa detectada):
    # se actualizan solo los metadatos, sin volver a embeber.
    solo_metadatos = [
        f for f in fragmentos
        if texto_existente.get(f["id"]) == f["texto"] and metadatos_existentes.get(f["id"]) != metadatos_para_indice(f)
    ]
    for i in range(0, len(solo_metadatos), 500):
        grupo = solo_metadatos[i : i + 500]
        coleccion.update(ids=[f["id"] for f in grupo], metadatas=[metadatos_para_indice(f) for f in grupo])

    lote = config.embeddings_lote
    for i in range(0, len(pendientes), lote):
        grupo = pendientes[i : i + lote]
        vectores = embeber([f["texto"] for f in grupo], en_cpu=False)
        coleccion.upsert(
            ids=[f["id"] for f in grupo],
            embeddings=vectores,
            documents=[f["texto"] for f in grupo],
            metadatas=[metadatos_para_indice(f) for f in grupo],
        )
        hechos = min(i + lote, len(pendientes))
        if hechos % (lote * 10) == 0 or hechos == len(pendientes):
            print(f"  {hechos}/{len(pendientes)} fragmentos embebidos ({time.perf_counter() - inicio:.0f} s)", flush=True)

    return {
        "fragmentos_en_jsonl": len(fragmentos),
        "embebidos_ahora": len(pendientes),
        "metadatos_actualizados": len(solo_metadatos),
        "eliminados_obsoletos": len(obsoletos),
        "total_en_indice": coleccion.count(),
        "segundos": round(time.perf_counter() - inicio, 1),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Construye o actualiza el índice vectorial.")
    parser.add_argument("--materias", help="Lista separada por comas (por defecto, todas).")
    parser.add_argument("--reconstruir", action="store_true", help="Borra la colección antes de indexar.")
    args = parser.parse_args(argv)
    materias = {m.strip() for m in args.materias.split(",")} if args.materias else None
    resumen = indexar(materias, args.reconstruir)
    print("Índice listo:", resumen)
    return 0


if __name__ == "__main__":
    sys.exit(main())
