"""Pruebas de validación y caché del catálogo (con catálogos temporales)."""
import os

import pytest

from backend.app.ingesta.catalogo import COLUMNAS_REQUERIDAS, CatalogoInvalido, catalogo_por_id, validar_catalogo

ENCABEZADO = ",".join(COLUMNAS_REQUERIDAS)


def _fila(id_):
    return {c: (id_ if c == "id" else "x") for c in COLUMNAS_REQUERIDAS}


def test_catalogo_correcto_no_lanza():
    validar_catalogo([_fila("a"), _fila("b")])


def test_columnas_faltantes():
    fila = _fila("a")
    del fila["licencia"]
    with pytest.raises(CatalogoInvalido, match="licencia"):
        validar_catalogo([fila])


def test_id_vacio():
    with pytest.raises(CatalogoInvalido, match="vacío"):
        validar_catalogo([_fila("a"), _fila("")])


def test_id_duplicado_lista_cuales():
    with pytest.raises(CatalogoInvalido, match="dup"):
        validar_catalogo([_fila("a"), _fila("b"), _fila("a")])


def test_cache_ve_un_catalogo_corregido(tmp_path):
    ruta = tmp_path / "catalogo.csv"
    ruta.write_text("archivo,materia\nx.pdf,fisica\n", encoding="utf-8-sig")
    with pytest.raises(CatalogoInvalido):
        catalogo_por_id(str(ruta))
    ruta.write_text(f"{ENCABEZADO}\na,a.pdf,fisica,t,T,libro,2020,CC\n", encoding="utf-8-sig")
    stat = ruta.stat()
    os.utime(ruta, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))  # mtime distinto garantizado
    assert list(catalogo_por_id(str(ruta))) == ["a"]
    ruta.write_text(f"{ENCABEZADO}\nb,b.pdf,fisica,t,T,libro,2020,CC\n", encoding="utf-8-sig")
    os.utime(ruta, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
    assert list(catalogo_por_id(str(ruta))) == ["b"]
