"""División del texto de una página en fragmentos con traslape.

Reglas:
- Tamaño objetivo ~TAMANO_FRAGMENTO caracteres con ~TRASLAPE de traslape.
- Se corta en límites de párrafo; si un párrafo es demasiado largo, en límites de
  oración; si una oración sola excede el tamaño, en límites de palabra.
- El traslape se toma de las últimas oraciones completas del fragmento anterior
  (o de las últimas palabras si la última oración es más larga que el traslape).
- Nunca se cruza de una página a otra: se fragmenta página por página.
"""
from __future__ import annotations

import re

PATRON_FIN_ORACION = re.compile(r"(?<=[.!?…:;])\s+(?=[A-ZÁÉÍÓÚÑÜ¿¡\"“«(\d•])")
LONGITUD_MINIMA_FRAGMENTO = 60


def dividir_oraciones(texto: str) -> list[str]:
    return [o.strip() for o in PATRON_FIN_ORACION.split(texto) if o.strip()]


def _cortar_por_palabras(texto: str, tamano: int) -> list[str]:
    piezas, actual = [], ""
    for palabra in texto.split():
        if actual and len(actual) + 1 + len(palabra) > tamano:
            piezas.append(actual)
            actual = palabra
        else:
            actual = f"{actual} {palabra}".strip()
    if actual:
        piezas.append(actual)
    return piezas


def _unidades(parrafos: list[str], tamano: int) -> list[tuple[str, bool]]:
    """Convierte párrafos en unidades (texto, inicia_parrafo) de longitud <= tamano."""
    unidades: list[tuple[str, bool]] = []
    for parrafo in parrafos:
        if len(parrafo) <= tamano:
            unidades.append((parrafo, True))
            continue
        primera = True
        for oracion in dividir_oraciones(parrafo):
            piezas = [oracion] if len(oracion) <= tamano else _cortar_por_palabras(oracion, tamano)
            for pieza in piezas:
                unidades.append((pieza, primera))
                primera = False
    return unidades


def _traslape(unidades: list[tuple[str, bool]], traslape: int) -> list[tuple[str, bool]]:
    """Últimas oraciones (completas) del fragmento cuyo largo total no pasa de `traslape`."""
    if traslape <= 0 or not unidades:
        return []
    oraciones: list[str] = []
    for texto, _ in unidades:
        oraciones.extend(dividir_oraciones(texto))
    elegidas: list[str] = []
    total = 0
    for oracion in reversed(oraciones):
        if total + len(oracion) + 1 > traslape:
            break
        elegidas.insert(0, oracion)
        total += len(oracion) + 1
    if not elegidas and oraciones:
        palabras = oraciones[-1].split()
        cola: list[str] = []
        for palabra in reversed(palabras):
            if sum(len(p) + 1 for p in cola) + len(palabra) > traslape:
                break
            cola.insert(0, palabra)
        elegidas = [" ".join(cola)] if cola else []
    return [(" ".join(elegidas), True)] if elegidas else []


def _unir(unidades: list[tuple[str, bool]]) -> str:
    texto = ""
    for pieza, inicia_parrafo in unidades:
        if not texto:
            texto = pieza
        else:
            texto += ("\n" if inicia_parrafo else " ") + pieza
    return texto.strip()


def fragmentar_parrafos(parrafos: list[str], tamano: int = 800, traslape: int = 150) -> list[str]:
    """Fragmenta los párrafos de UNA página."""
    fragmentos: list[str] = []
    actual: list[tuple[str, bool]] = []
    largo_actual = 0
    hay_contenido_nuevo = False

    for unidad in _unidades(parrafos, tamano):
        largo_unidad = len(unidad[0]) + 1
        if actual and largo_actual + largo_unidad > tamano:
            if hay_contenido_nuevo:
                fragmentos.append(_unir(actual))
            actual = _traslape(actual, traslape)
            largo_actual = sum(len(t) + 1 for t, _ in actual)
            hay_contenido_nuevo = False
            if largo_actual + largo_unidad > tamano:  # el traslape no cabe con la unidad
                actual, largo_actual = [], 0
        actual.append(unidad)
        largo_actual += largo_unidad
        hay_contenido_nuevo = True

    if actual and hay_contenido_nuevo:
        fragmentos.append(_unir(actual))
    return [f for f in fragmentos if len(f) >= LONGITUD_MINIMA_FRAGMENTO]
