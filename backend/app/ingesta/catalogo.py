"""Lectura del catálogo de fuentes validadas (catalogo.csv, UTF-8 con BOM)."""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

TIPOS_CAPITULO = {"capitulo_libro", "book-chapter"}


def leer_catalogo(ruta_catalogo: Path) -> list[dict[str, str]]:
    """Devuelve las filas del catálogo con los valores sin espacios sobrantes."""
    with open(ruta_catalogo, encoding="utf-8-sig", newline="") as archivo:
        filas = []
        for fila in csv.DictReader(archivo):
            filas.append({(k or "").strip(): (v or "").strip() for k, v in fila.items()})
    return filas


@lru_cache(maxsize=4)
def catalogo_por_id(ruta_catalogo: str) -> dict[str, dict[str, str]]:
    return {fila["id"]: fila for fila in leer_catalogo(Path(ruta_catalogo))}


def es_capitulo_openstax(fila: dict[str, str]) -> bool:
    """Recortes de libro con página de inicio conocida (OpenStax)."""
    return fila.get("tipo") == "capitulo_libro" and fila.get("pagina_inicio_en_libro", "").isdigit()


def pagina_cita_formula(fila: dict[str, str], pagina_pdf: int) -> int:
    """Página para la cita según la regla acordada.

    Capítulos de libro: pagina_inicio_en_libro + pagina_pdf - 1; resto: pagina_pdf.
    """
    if es_capitulo_openstax(fila):
        return int(fila["pagina_inicio_en_libro"]) + pagina_pdf - 1
    return pagina_pdf
