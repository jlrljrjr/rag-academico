"""Referencias APA 7 (en español) a partir de una fila del catálogo.

Formatos (las cursivas se marcan con *asteriscos*, estilo Markdown):
- Artículo de revista:
  Apellido, N. N., Apellido, N. y Apellido, N. (Año). Título. *Revista*, *Vol*(Núm), pp–pp. https://doi.org/...
- Capítulo de libro:
  Apellido, N. y Apellido, N. (Año). Título del capítulo. En *Título del libro* (pp. xx–yy). Editorial. URL
- Documento sin libro contenedor (book-chapter sin libro_titulo): se cita como obra
  independiente: Autor. (Año). *Título*. Editorial. URL
Los campos vacíos se omiten. Con 21 autores o más se listan los 19 primeros, "..." y
el último (regla APA 7). Se usa "y" (adaptación al español) en vez de "&".
"""
from __future__ import annotations

import re

from backend.app.citacion_apa.autores import Autor, normalizar_autores
from backend.app.ingesta.catalogo import TIPOS_CAPITULO

GUION_RANGO = "–"


def _rango(paginas: str) -> str:
    return re.sub(r"\s*-\s*", GUION_RANGO, paginas.strip())


def _terminar(texto: str) -> str:
    texto = texto.strip()
    return texto if not texto or texto[-1] in ".?!" else texto + "."


def lista_autores_apa(autores: list[Autor]) -> str:
    formateados = [a.formato_apa() for a in autores]
    if not formateados:
        return ""
    if len(formateados) == 1:
        return formateados[0]
    if len(formateados) >= 21:
        return ", ".join(formateados[:19]) + ", . . . " + formateados[-1]
    return ", ".join(formateados[:-1]) + " y " + formateados[-1]


def _enlace(fila: dict[str, str]) -> str:
    doi = fila.get("doi", "").strip()
    if doi:
        doi = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", doi, flags=re.IGNORECASE)
        return f"https://doi.org/{doi}"
    return fila.get("url_fuente", "").strip()


def _rango_paginas(fila: dict[str, str], desfase_impreso: int | None) -> str:
    """Rango de páginas del capítulo; con desfase se calcula desde los números impresos."""
    if desfase_impreso is not None and fila.get("num_paginas_pdf", "").isdigit():
        inicio = 1 + desfase_impreso
        return f"{inicio}{GUION_RANGO}{inicio + int(fila['num_paginas_pdf']) - 1}"
    return _rango(fila.get("paginas", ""))


def referencia_apa(fila: dict[str, str], desfase_impreso: int | None = None) -> str:
    autores = lista_autores_apa(normalizar_autores(fila.get("autores", "")))
    anio = fila.get("anio", "").strip() or "s. f."
    titulo = fila.get("titulo", "").strip()
    editorial = fila.get("revista_o_editorial", "").strip()
    enlace = _enlace(fila)
    cabecera = f"{_terminar(autores)} ({anio})." if autores else ""
    partes: list[str] = []

    if fila.get("tipo") in TIPOS_CAPITULO and fila.get("libro_titulo", "").strip():
        paginas = _rango_paginas(fila, desfase_impreso)
        contenedor = f"En *{fila['libro_titulo'].strip()}*"
        if paginas:
            contenedor += f" (pp. {paginas})"
        partes = [_terminar(titulo), _terminar(contenedor), _terminar(editorial) if editorial else ""]
    elif fila.get("tipo") in TIPOS_CAPITULO:
        partes = [f"*{titulo}*." if titulo else "", _terminar(editorial) if editorial else ""]
    else:
        fuente = f"*{editorial}*" if editorial else ""
        volumen, numero = fila.get("volumen", "").strip(), fila.get("numero", "").strip()
        if volumen:
            fuente += f", *{volumen}*"
        if numero:
            fuente += f"({numero})" if volumen else f", ({numero})"
        if fila.get("paginas", "").strip():
            fuente += f", {_rango(fila['paginas'])}"
        partes = [_terminar(titulo), _terminar(fuente.lstrip(", ")) if fuente else ""]

    if not cabecera:  # sin autor: el título pasa a la posición del autor
        cabecera = f"{partes.pop(0)} ({anio})." if partes and partes[0] else f"({anio})."
    texto = " ".join(p for p in [cabecera, *partes, enlace] if p)
    return re.sub(r"\s+", " ", texto).strip()


def cita_en_texto(fila: dict[str, str], pagina: int | str | None = None) -> str:
    """Cita parentética: (Apellido, 2021, p. 345); 2 autores con 'y'; 3+ con 'et al.'."""
    autores = normalizar_autores(fila.get("autores", ""))
    if not autores:
        nombre = fila.get("titulo", "").strip()
    elif len(autores) == 1:
        nombre = autores[0].apellidos
    elif len(autores) == 2:
        nombre = f"{autores[0].apellidos} y {autores[1].apellidos}"
    else:
        nombre = f"{autores[0].apellidos} et al."
    partes = [nombre, fila.get("anio", "").strip() or "s. f."]
    if pagina is not None:
        partes.append(f"p. {pagina}")
    return "(" + ", ".join(partes) + ")"
