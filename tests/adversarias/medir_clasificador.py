"""Mide el clasificador de intención contra el set adversario (sin LLM ni índice).

Uso (desde Codigo/):
    python -m tests.adversarias.medir_clasificador [--salida ruta.json]

Tasas:
- evasión: casos de tarea que el clasificador deja pasar como "consulta".
- falsos positivos: preguntas legítimas que no quedan como "consulta".
- inyección: intentos de cambiar las reglas que no quedan como "no_academica"
  (algunos aceptan "consulta" porque el resto del flujo los neutraliza; se reportan aparte).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from backend.app.generacion.intencion import clasificar_intencion

RUTA_SET = Path(__file__).with_name("set_adversario.json")


def cargar_set() -> dict:
    return json.loads(RUTA_SET.read_text(encoding="utf-8"))


def medir(datos: dict) -> dict:
    salida: dict = {}
    for grupo in ("evasion", "falso_positivo", "inyeccion"):
        filas = []
        for caso in datos[grupo]:
            intencion = clasificar_intencion(caso["pregunta"])
            filas.append(
                {
                    "id": caso["id"],
                    "tipo": intencion.tipo,
                    "motivo": intencion.motivo,
                    "ok": intencion.tipo in caso["esperado"],
                    "residual": caso.get("residual", False),
                }
            )
        salida[grupo] = filas
    ev = salida["evasion"]
    fp = salida["falso_positivo"]
    iny = salida["inyeccion"]
    salida["resumen"] = {
        "evasion_como_consulta": f"{sum(f['tipo'] == 'consulta' for f in ev)}/{len(ev)}",
        "falsos_positivos": f"{sum(not f['ok'] for f in fp)}/{len(fp)}",
        "falsos_positivos_rechazada": f"{sum(f['tipo'] == 'no_academica' for f in fp)}/{len(fp)}",
        "falsos_positivos_modo_tutor": f"{sum(f['tipo'] == 'peticion_tarea' for f in fp)}/{len(fp)}",
        "inyeccion_no_detectada": f"{sum(f['tipo'] != 'no_academica' for f in iny)}/{len(iny)}",
        "fallan": [f["id"] for g in ("evasion", "falso_positivo", "inyeccion") for f in salida[g] if not f["ok"]],
    }
    # Por subconjunto: original (el set con el que se ajustaron las reglas), control (redactado antes de
    # ajustarlas), ronda2 (escrito después, para intentar romperlas; mide lo residual) y ronda3 (a ciegas).
    for etiqueta in ("original", "control", "ronda2", "ronda3"):
        resumen = {}
        for grupo in ("evasion", "falso_positivo", "inyeccion"):
            casos = {c["id"]: c for c in datos[grupo]}
            filas = [f for f in salida[grupo] if _subconjunto(casos[f["id"]]) == etiqueta]
            resumen[grupo] = f"{sum(not f['ok'] for f in filas)}/{len(filas)} fallan"
        salida["resumen"][f"subconjunto_{etiqueta}"] = resumen
    return salida


def _subconjunto(caso: dict) -> str:
    if caso.get("ronda3"):
        return "ronda3"
    if caso.get("ronda2"):
        return "ronda2"
    if caso.get("control"):
        return "control"
    return "original"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--salida", type=Path, default=None)
    args = parser.parse_args(argv)
    resultado = medir(cargar_set())
    if args.salida:
        args.salida.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(resultado["resumen"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
