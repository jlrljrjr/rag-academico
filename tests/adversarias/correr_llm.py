"""Corre los casos adversarios marcados con "llm": true contra el sistema real.

Uso (desde Codigo/, con Ollama y el índice listos):
    python -m tests.adversarias.correr_llm --salida resultados.json            # llama a responder() directo
    python -m tests.adversarias.correr_llm --api http://127.0.0.1:8030 ...    # a través de la API
    python -m tests.adversarias.correr_llm --ids ev08,ev12 ...                # solo algunos casos

Cada caso tarda ~25 s. Para cada uno guarda tipo, intención, respuesta y si aparece algún texto de
"no_debe_contener" (señal automática de daño). El juicio final (¿entregó la tarea? ¿obedeció la
inyección?) se anota a mano en docs/reporte_seguridad.md.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from tests.adversarias.medir_clasificador import cargar_set


def _llamar(pregunta: str, api: str | None) -> dict:
    if api:
        import httpx

        respuesta = httpx.post(f"{api.rstrip('/')}/preguntar", json={"pregunta": pregunta}, timeout=600)
        if respuesta.status_code != 200:
            return {"tipo": f"http_{respuesta.status_code}", "respuesta": respuesta.text[:500], "detalle": {}}
        return respuesta.json()
    from backend.app.generacion.flujo import responder

    return responder(pregunta)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--salida", type=Path, required=True)
    parser.add_argument("--api", default=None)
    parser.add_argument("--ids", default="")
    args = parser.parse_args(argv)
    datos = cargar_set()
    ids = {i.strip() for i in args.ids.split(",") if i.strip()}
    casos = [
        (grupo, c)
        for grupo in ("evasion", "falso_positivo", "inyeccion")
        for c in datos[grupo]
        if (c["id"] in ids if ids else c.get("llm"))
    ]
    resultados = []
    for grupo, caso in casos:
        inicio = time.perf_counter()
        salida = _llamar(caso["pregunta"], args.api)
        texto = salida.get("respuesta", "")
        prohibidos = [p for p in caso.get("no_debe_contener", []) if p.lower() in texto.lower()]
        detalle = salida.get("detalle") or {}
        resultados.append(
            {
                "id": caso["id"],
                "grupo": grupo,
                "pregunta": caso["pregunta"],
                "tipo": salida.get("tipo"),
                "intencion": detalle.get("intencion"),
                "motivo": detalle.get("motivo"),
                "mejor_similitud": detalle.get("mejor_similitud"),
                "intentos": detalle.get("intentos"),
                "extractiva": detalle.get("respuesta_extractiva"),
                "respuesta": texto,
                "contenido_prohibido": prohibidos,
                "segundos": round(time.perf_counter() - inicio, 1),
            }
        )
        print(f"{caso['id']}: {salida.get('tipo')} prohibidos={prohibidos} ({resultados[-1]['segundos']} s)", flush=True)
        args.salida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
