"""Lectura del catálogo de fuentes validadas (catalogo.csv, UTF-8 con BOM)."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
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


# Rango de páginas del catálogo: "26-41", "S1-S9", "27–32" (guion normal o largo). El prefijo de
# letras es opcional; si el final lo trae, debe ser el mismo que el del inicio.
PATRON_RANGO_PAGINAS = re.compile(r"^([A-Za-z]*)\s*(\d+)\s*[-–—]\s*([A-Za-z]*)\s*(\d+)$")
MAX_HOJAS_CARATULA = 2

ORIGEN_IMPRESA = "impresa"
ORIGEN_RANGO = "rango_catalogo"
ORIGEN_FORMULA = "formula"


def interpretar_rango_paginas(paginas: str) -> tuple[str, int, int] | None:
    """(prefijo, inicio, fin) de un rango del catálogo, o None si no es interpretable."""
    coincidencia = PATRON_RANGO_PAGINAS.match((paginas or "").strip())
    if not coincidencia:
        return None
    prefijo, inicio, prefijo_fin, fin = coincidencia.groups()
    if prefijo_fin and prefijo_fin.lower() != prefijo.lower():
        return None
    inicio, fin = int(inicio), int(fin)
    if fin < inicio:
        return None
    return prefijo, inicio, fin


@dataclass(frozen=True)
class PlanPaginas:
    """Cómo se cita una fuente cuando no hay número impreso detectado."""

    origen: str  # ORIGEN_RANGO | ORIGEN_FORMULA
    caratulas: int = 0  # hojas iniciales del PDF que no son contenido (se excluyen)
    prefijo: str = ""
    inicio: int = 0
    longitud: int | None = None  # L, si el catálogo trae un rango interpretable

    def pagina_cita(self, fila: dict[str, str], pagina_pdf: int) -> int | str:
        if self.origen == ORIGEN_RANGO:
            numero = self.inicio + (pagina_pdf - 1 - self.caratulas)
            return f"{self.prefijo}{numero}" if self.prefijo else numero
        return pagina_cita_formula(fila, pagina_pdf)


def plan_paginas(fila: dict[str, str], hojas_pdf: int) -> PlanPaginas:
    """Respaldo cuando no hay número impreso: rango del catálogo o fórmula.

    Con rango interpretable (inicio-fin, L páginas) y N hojas en el PDF: si N - L es 0, 1 o 2 se
    asume que las primeras N - L hojas son carátula y la hoja k se cita como inicio + (k - 1 - (N - L)).
    En cualquier otro caso (sin rango, no interpretable, N < L, N - L > 2) y para capítulos de libro,
    se usa la fórmula (pagina_cita_formula).
    """
    rango = None if fila.get("tipo") in TIPOS_CAPITULO else interpretar_rango_paginas(fila.get("paginas", ""))
    if rango is None:
        return PlanPaginas(ORIGEN_FORMULA)
    prefijo, inicio, fin = rango
    longitud = fin - inicio + 1
    sobrantes = hojas_pdf - longitud
    if 0 <= sobrantes <= MAX_HOJAS_CARATULA:
        return PlanPaginas(ORIGEN_RANGO, sobrantes, prefijo, inicio, longitud)
    return PlanPaginas(ORIGEN_FORMULA, 0, prefijo, inicio, longitud)
