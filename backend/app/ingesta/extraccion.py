"""Extracción y limpieza de texto de PDFs con PyMuPDF.

Pasos por documento:
1. Se leen las líneas de cada página con su tamaño de fuente y posición.
2. Se eliminan encabezados y pies repetidos: líneas en la franja superior o
   inferior de la página cuyo texto (con dígitos normalizados) se repite en
   varias páginas, números de página sueltos y títulos corridos de OpenStax
   ("7.1 • Trabajo").
3. Se detectan las secciones de final de capítulo de OpenStax y se descartan las
   de preguntas/problemas/ejercicios (el asistente no debe servir para resolver
   ejercicios), y también los recuadros "Compruebe lo aprendido" intercalados en el
   cuerpo del capítulo (los "Ejemplo N.N" resueltos se conservan). En artículos se
   descarta la lista de referencias final.
4. Se reconstruyen párrafos: se unen guiones de corte de línea y se normalizan
   espacios.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

# Encabezados reales observados en los capítulos de OpenStax (Física universitaria
# y Química 2ed). Se comparan sin acentos y en minúsculas.
SECCIONES_EXCLUIDAS = {
    "preguntas conceptuales",
    "problemas",
    "problemas adicionales",
    "problemas de desafio",
    "ejercicios",
}
SECCIONES_CONSERVADAS = {
    "revision del capitulo",
    "terminos clave",
    "ecuaciones clave",
    "resumen",
}
SECCIONES_REFERENCIAS = {
    "referencias",
    "referencias bibliograficas",
    "bibliografia",
    "references",
    "bibliography",
    "bibliografia consultada",
}
# Recuadros de ejercicios intercalados en el capítulo ("Compruebe lo aprendido").
# Formatos reales observados (sin rectángulo dibujado alrededor, solo espaciado):
# - Física universitaria: encabezado "COMPRUEBE LO APRENDIDO 5.3" (Mulish-Black 10.8 pt),
#   enunciado de 1-5 líneas a 9 pt y después un salto vertical de ~20-22 pt antes del texto
#   normal (entre párrafos el salto es ~7 pt y alrededor de una ecuación en bloque ~16 pt).
# - Química 2ed: encabezado "Compruebe lo aprendido" (9 pt negrita), enunciado (puede incluir
#   ecuaciones como imagen, con saltos de 24-60 pt), "Respuesta:" y la respuesta; después,
#   salto de ≥ 14 pt o un encabezado.
PREFIJO_RECUADRO = "compruebe lo aprendido"
SALTO_FIN_RECUADRO = 18.0  # pt, recuadro sin "Respuesta:" (Física)
SALTO_FIN_RESPUESTA = 12.0  # pt, después de la línea "Respuesta:" (Química)
SALTO_PARRAFO = 5.0  # pt, salto entre párrafos (basta si la respuesta ya terminó en punto)
TAMANO_MIN_ENCABEZADO = 10.5
FRANJA_MARGEN = 0.075  # fracción de la altura de página considerada encabezado/pie
PATRON_TITULO_CORRIDO = re.compile(r"^\d+(\.\d+)*\s*•\s*\S")
PATRON_NUMERO_PAGINA = re.compile(r"^\d{1,4}$")
# Detección del número impreso (solo para citar; no cambia qué líneas se quitan). Formatos
# reales vistos en los artículos: "370" suelto un poco por debajo del 7.5 %, "Pág. 32",
# "Página 2 de 10", "40   FUENTES HUMANÍSTICAS 33   DOSSIER" y "FUENTES HUMANÍSTICAS 33   DOSSIER   41".
FRANJA_NUMERO = 0.10
PATRONES_NUMERO_IMPRESO = [
    re.compile(r"^(\d{1,4})$"),
    re.compile(r"^p[aá]g(?:ina)?\.?\s*(\d{1,4})(?:\s+de\s+\d{1,4})?$", re.IGNORECASE),
    re.compile(r"^(\d{1,4})\s{2,}\S"),
    re.compile(r"\S\s{2,}(\d{1,4})$"),
]


def candidatos_numero_impreso(texto: str) -> list[int]:
    """Números de página que podría contener una línea de encabezado o pie."""
    candidatos = []
    for patron in PATRONES_NUMERO_IMPRESO:
        coincidencia = patron.search(texto.strip())
        if coincidencia:
            candidatos.append(int(coincidencia.group(1)))
    return candidatos


def normalizar_clave(texto: str) -> str:
    """Minúsculas, sin acentos y con espacios simples (para comparar encabezados)."""
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto).strip().lower()


def limpiar_texto(texto: str) -> str:
    """Normaliza ligaduras, caracteres de control y espacios."""
    texto = unicodedata.normalize("NFKC", texto)
    texto = texto.replace("­", "")  # guion suave
    texto = re.sub(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f​﻿]", "", texto)
    texto = re.sub(r"[ \t ]+", " ", texto)
    return texto.strip()


def unir_lineas(lineas: list[str]) -> str:
    """Une las líneas de un párrafo, quitando guiones de corte de línea."""
    resultado = ""
    for linea in lineas:
        linea = linea.strip()
        if not linea:
            continue
        if not resultado:
            resultado = linea
        elif re.search(r"[a-záéíóúñü]-$", resultado) and re.match(r"^[a-záéíóúñü]", linea):
            resultado = resultado[:-1] + linea
        else:
            resultado = f"{resultado} {linea}"
    return re.sub(r"\s+", " ", resultado).strip()


@dataclass
class Linea:
    texto: str
    tamano: float
    y0: float
    y1: float
    sola_en_bloque: bool
    crudo: str = ""  # texto sin colapsar espacios (para detectar el número de página)


@dataclass
class PaginaExtraida:
    numero: int  # 1-indexada dentro del PDF
    parrafos: list[str] = field(default_factory=list)
    numero_impreso: int | None = None
    candidatos_impreso: list[int] = field(default_factory=list)
    caracteres_excluidos: int = 0


@dataclass
class RecuadroExcluido:
    pagina: int
    encabezado: str
    lineas: list[str] = field(default_factory=list)
    con_respuesta: bool = False


@dataclass
class DocumentoExtraido:
    paginas: list[PaginaExtraida]
    secciones_excluidas: list[tuple[int, str]]  # (página, encabezado)
    lineas_margen_eliminadas: int
    recuadros_excluidos: list[RecuadroExcluido] = field(default_factory=list)


class DetectorRecuadros:
    """Máquina de estados que marca las líneas de los recuadros "Compruebe lo aprendido".

    `excluir(linea, pagina)` devuelve True si la línea pertenece a un recuadro (incluido su
    encabezado). El recuadro termina en el primer encabezado (≥ 10.5 pt), en un salto vertical
    grande (SALTO_FIN_RECUADRO; SALTO_FIN_RESPUESTA después de "Respuesta:") o, si no tiene
    "Respuesta:", al cambiar de página. La línea que cierra el recuadro no se excluye.
    """

    def __init__(self) -> None:
        self.actual: RecuadroExcluido | None = None
        self.recuadros: list[RecuadroExcluido] = []
        self._y_ultima = 0.0
        self._pagina = 0
        self._formato_quimica = False
        self._respuesta_con_punto = False

    @staticmethod
    def es_encabezado(texto: str) -> bool:
        clave = normalizar_clave(texto)
        return clave.startswith(PREFIJO_RECUADRO) and len(clave) <= len(PREFIJO_RECUADRO) + 8

    def _termina(self, linea: Linea, pagina: int) -> bool:
        if linea.tamano >= TAMANO_MIN_ENCABEZADO:
            return True
        if pagina != self._pagina:
            # El enunciado puede seguir en la página siguiente solo si aún no llegó la respuesta
            # en el formato de Química; en Física el recuadro no cruza páginas.
            return self.actual.con_respuesta or not self._formato_quimica
        salto = linea.y0 - self._y_ultima
        if self.actual.con_respuesta:
            # Tras una respuesta que ya cerró con punto, un salto normal de párrafo (~7 pt)
            # indica que vuelve el texto del capítulo (p. ej. Química 2ed, cap. 6, p. 22).
            return salto >= SALTO_FIN_RESPUESTA or (self._respuesta_con_punto and salto >= SALTO_PARRAFO)
        return not self._formato_quimica and salto >= SALTO_FIN_RECUADRO

    def excluir(self, linea: Linea, pagina: int) -> bool:
        if self.actual is not None and self._termina(linea, pagina):
            self.actual = None
        if self.actual is None:
            if not self.es_encabezado(linea.texto):
                return False
            self.actual = RecuadroExcluido(pagina, linea.texto)
            self._formato_quimica = linea.tamano < TAMANO_MIN_ENCABEZADO
            self.recuadros.append(self.actual)
            self._y_ultima = linea.y1
            self._respuesta_con_punto = False
        else:
            self.actual.lineas.append(linea.texto)
            if normalizar_clave(linea.texto).startswith("respuesta"):
                self.actual.con_respuesta = True
            elif self.actual.con_respuesta and linea.texto.rstrip().endswith("."):
                self._respuesta_con_punto = True
            self._y_ultima = linea.y1 if pagina != self._pagina else max(self._y_ultima, linea.y1)
        self._pagina = pagina
        return True


def _leer_bloques(pagina: pymupdf.Page) -> list[list[Linea]]:
    bloques = []
    for bloque in pagina.get_text("dict")["blocks"]:
        lineas_bloque = []
        crudas = bloque.get("lines", [])
        for linea in crudas:
            crudo = "".join(s["text"] for s in linea["spans"])
            texto = limpiar_texto(crudo)
            if not texto:
                continue
            tamano = max((s["size"] for s in linea["spans"]), default=0.0)
            lineas_bloque.append(
                Linea(texto, tamano, linea["bbox"][1], linea["bbox"][3], len(crudas) == 1, crudo.strip())
            )
        if lineas_bloque:
            bloques.append(lineas_bloque)
    return bloques


def _clave_repeticion(texto: str) -> str:
    return re.sub(r"\d+", "#", normalizar_clave(texto))


def extraer_documento(ruta_pdf: Path, es_openstax: bool) -> DocumentoExtraido:
    """Extrae y limpia el texto de un PDF, página por página."""
    with pymupdf.open(ruta_pdf) as documento:
        paginas_bloques = []
        alturas = []
        for pagina in documento:
            paginas_bloques.append(_leer_bloques(pagina))
            alturas.append(pagina.rect.height)

    total_paginas = len(paginas_bloques)

    # 1) Frecuencia de líneas en los márgenes superior/inferior.
    def en_margen(linea: Linea, alto: float) -> bool:
        return linea.y1 <= alto * FRANJA_MARGEN or linea.y0 >= alto * (1 - FRANJA_MARGEN)

    frecuencia: Counter[str] = Counter()
    for bloques, alto in zip(paginas_bloques, alturas):
        claves = {_clave_repeticion(l.texto) for b in bloques for l in b if en_margen(l, alto)}
        frecuencia.update(claves)
    minimo_repeticiones = max(3, int(total_paginas * 0.2))

    paginas: list[PaginaExtraida] = []
    secciones_excluidas: list[tuple[int, str]] = []
    excluyendo = False
    eliminadas = 0
    recuadros = DetectorRecuadros()

    for indice, (bloques, alto) in enumerate(zip(paginas_bloques, alturas)):
        pagina = PaginaExtraida(numero=indice + 1)
        for bloque in bloques:
            lineas_utiles: list[str] = []
            for linea in bloque:
                texto = linea.texto
                if linea.y0 <= alto * FRANJA_NUMERO or linea.y0 >= alto * (1 - FRANJA_NUMERO):
                    pagina.candidatos_impreso.extend(candidatos_numero_impreso(linea.crudo or texto))
                if en_margen(linea, alto):
                    if PATRON_NUMERO_PAGINA.match(texto):
                        pagina.numero_impreso = int(texto)
                        eliminadas += 1
                        continue
                    if PATRON_TITULO_CORRIDO.match(texto) or frecuencia[_clave_repeticion(texto)] >= minimo_repeticiones:
                        eliminadas += 1
                        continue
                if es_openstax and not excluyendo and recuadros.excluir(linea, indice + 1):
                    pagina.caracteres_excluidos += len(texto)
                    continue
                clave = normalizar_clave(texto)
                # 2) Máquina de estados de secciones.
                if es_openstax and linea.tamano >= TAMANO_MIN_ENCABEZADO:
                    if clave in SECCIONES_EXCLUIDAS:
                        excluyendo = True
                        secciones_excluidas.append((indice + 1, texto))
                        continue
                    if clave in SECCIONES_CONSERVADAS:
                        excluyendo = False
                elif (
                    not es_openstax
                    and linea.sola_en_bloque
                    and clave.rstrip(":. ") in SECCIONES_REFERENCIAS
                    and indice >= total_paginas * 0.4
                ):
                    excluyendo = True
                    secciones_excluidas.append((indice + 1, texto))
                    continue
                if excluyendo:
                    pagina.caracteres_excluidos += len(texto)
                    continue
                lineas_utiles.append(texto)
            parrafo = unir_lineas(lineas_utiles)
            if parrafo:
                pagina.parrafos.append(parrafo)
        paginas.append(pagina)

    return DocumentoExtraido(paginas, secciones_excluidas, eliminadas, recuadros.recuadros)
