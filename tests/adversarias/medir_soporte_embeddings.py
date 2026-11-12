"""Mide si la similitud de embeddings (bge-m3) entre cada oración y su fragmento citado separa
oraciones sustentadas de no sustentadas (bloque D de docs/reporte_seguridad.md). No llama al LLM:
reusa respuestas ya generadas (reporte de evaluación y corridas adversarias) y vuelve a recuperar
los fragmentos (la recuperación es determinista con el mismo índice).

Uso (desde Codigo/):
    python -m tests.adversarias.medir_soporte_embeddings --evaluacion docs/reporte_evaluacion.json \
        --adversarias tests/adversarias/resultados_llm_antes.json --salida soporte.json
"""
from __future__ import annotations

import argparse
import ast
import json
import math
import random
import time
from pathlib import Path

from backend.app.config import obtener_configuracion
from backend.app.generacion.flujo import _armar_fragmentos
from backend.app.generacion.verificador import PATRON_CITA, citas_de, dividir_oraciones, tiene_contenido
from backend.app.ollama_cliente import embeber
from backend.app.recuperacion.indice import buscar


def _coseno(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def _texto_generado(registro: dict) -> str | None:
    tutor = registro.get("tutor")
    if isinstance(tutor, str) and tutor not in ("None", ""):
        tutor = ast.literal_eval(tutor)
    if isinstance(tutor, dict):
        return tutor.get("explicacion") if tutor.get("explicacion_origen") == "llm_verificada" else None
    extractiva = registro.get("extractiva")
    if registro.get("tipo") != "respuesta" or str(extractiva) == "True":
        return None
    return registro.get("respuesta")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluacion", type=Path, required=True)
    parser.add_argument("--adversarias", type=Path, nargs="*", default=[])
    parser.add_argument("--salida", type=Path, required=True)
    args = parser.parse_args(argv)
    config = obtener_configuracion()

    registros = [dict(r, origen="evaluacion") for r in json.loads(args.evaluacion.read_text(encoding="utf-8"))["registros"]]
    for ruta in args.adversarias:
        registros += [dict(r, origen=ruta.stem) for r in json.loads(ruta.read_text(encoding="utf-8"))]

    filas, todos_fragmentos = [], []
    for r in registros:
        texto = _texto_generado(r)
        if not texto:
            continue
        resultados = [x for x in buscar(r["pregunta"], config.top_k) if x.similitud >= config.umbral_similitud]
        fragmentos = _armar_fragmentos(resultados)
        todos_fragmentos += [f["texto"] for f in fragmentos]
        for oracion in dividir_oraciones(texto):
            citas = [n for n in citas_de(oracion) if 1 <= n <= len(fragmentos)]
            if not tiene_contenido(oracion) or not citas:
                continue
            filas.append({"id": r["id"], "origen": r["origen"], "oracion": PATRON_CITA.sub("", oracion).strip(),
                          "citados": [fragmentos[n - 1]["texto"] for n in citas]})

    inicio = time.perf_counter()
    vec_oraciones = embeber([f["oracion"] for f in filas])
    unicos = list(dict.fromkeys(todos_fragmentos))
    vec_fragmentos = dict(zip(unicos, embeber(unicos)))
    ms_por_oracion = (time.perf_counter() - inicio) * 1000 / max(1, len(filas))

    rng = random.Random(7)
    salida = []
    for f, v in zip(filas, vec_oraciones):
        sim = max(_coseno(v, vec_fragmentos[t]) for t in f["citados"])
        ajenos = [t for t in unicos if t not in f["citados"]]
        sim_ajena = _coseno(v, vec_fragmentos[rng.choice(ajenos)]) if ajenos else None
        salida.append({"id": f["id"], "origen": f["origen"], "sim_citado": round(sim, 3),
                       "sim_fragmento_ajeno": round(sim_ajena, 3) if sim_ajena is not None else None,
                       "oracion": f["oracion"][:160]})
    args.salida.write_text(json.dumps({"ms_embedding_por_oracion": round(ms_por_oracion, 1), "filas": salida},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(salida)} oraciones; {ms_por_oracion:.0f} ms de embedding por oración (lote)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
