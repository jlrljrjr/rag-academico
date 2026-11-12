"""Respaldo de página de cita basado en el rango `paginas` del catálogo (sin número impreso)."""
import pytest

from backend.app.ingesta.catalogo import (
    ORIGEN_FORMULA,
    ORIGEN_RANGO,
    interpretar_rango_paginas,
    plan_paginas,
)
from backend.app.ingesta.pipeline import _aviso_discrepancia


def _articulo(paginas: str) -> dict:
    return {"id": "a", "tipo": "article", "paginas": paginas}


def test_rango_simple_sin_caratula():
    plan = plan_paginas(_articulo("5-20"), 16)
    assert plan.origen == ORIGEN_RANGO and plan.caratulas == 0 and plan.longitud == 16
    assert plan.pagina_cita(_articulo("5-20"), 1) == 5
    assert plan.pagina_cita(_articulo("5-20"), 13) == 17
    assert plan.pagina_cita(_articulo("5-20"), 16) == 20


def test_rango_con_una_hoja_de_caratula():
    fila = _articulo("26-41")
    plan = plan_paginas(fila, 17)
    assert plan.origen == ORIGEN_RANGO and plan.caratulas == 1
    assert plan.pagina_cita(fila, 2) == 26  # la hoja 1 es carátula; la 2 es la primera del artículo
    assert plan.pagina_cita(fila, 17) == 41


def test_rango_con_prefijo_y_guion_largo():
    fila = _articulo("S1-S9")
    plan = plan_paginas(fila, 9)
    assert plan.pagina_cita(fila, 4) == "S4"
    assert plan_paginas(_articulo("27–32"), 6).pagina_cita(_articulo("27–32"), 1) == 27
    assert interpretar_rango_paginas("S1-9") == ("S", 1, 9)
    assert interpretar_rango_paginas("S1-T9") is None


@pytest.mark.parametrize("paginas", ["", "s/p", "12", "40-39", "Vol. 3"])
def test_rango_no_interpretable_usa_formula(paginas):
    fila = _articulo(paginas)
    plan = plan_paginas(fila, 10)
    assert plan.origen == ORIGEN_FORMULA and plan.caratulas == 0
    assert plan.pagina_cita(fila, 4) == 4


@pytest.mark.parametrize("hojas", [9, 14, 15])  # N < L y N - L > 2 (L = 10)
def test_diferencia_fuera_de_limite_usa_formula(hojas):
    fila = _articulo("67-76")
    plan = plan_paginas(fila, hojas)
    assert plan.origen == ORIGEN_FORMULA
    assert plan.pagina_cita(fila, 3) == 3


def test_limite_de_dos_hojas_de_caratula():
    fila = _articulo("67-76")
    assert plan_paginas(fila, 12).caratulas == 2
    assert plan_paginas(fila, 13).origen == ORIGEN_FORMULA


def test_capitulo_de_libro_conserva_la_formula():
    fila = {"id": "l", "tipo": "capitulo_libro", "paginas": "100-110", "pagina_inicio_en_libro": "335"}
    plan = plan_paginas(fila, 11)
    assert plan.origen == ORIGEN_FORMULA
    assert plan.pagina_cita(fila, 3) == 337
    sin_inicio = {"id": "l", "tipo": "book-chapter", "paginas": "100-110"}
    assert plan_paginas(sin_inicio, 11).pagina_cita(sin_inicio, 3) == 3


def test_aviso_solo_cuando_impresa_y_catalogo_discrepan():
    plan = plan_paginas(_articulo("26-41"), 17)
    assert _aviso_discrepancia(plan, desfase=24, hojas_pdf=17) is None  # hoja 2 = p. 26
    assert _aviso_discrepancia(plan, desfase=30, hojas_pdf=17) is not None
    assert _aviso_discrepancia(plan_paginas(_articulo(""), 17), 24, 17) is None  # sin rango
