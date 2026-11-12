"""Normalización de nombres de autor del catálogo al formato APA 7 ("Apellido, N. N.").

El catálogo mezcla dos formatos separados por ";":
- "Apellido(s), Nombre(s)"  → se respeta la división que da la coma.
- "Nombre(s) Apellido(s)"   → hay que adivinar dónde empiezan los apellidos.

Regla usada para "Nombre(s) Apellido(s)" (documentada en docs/decisiones_tecnicas.md):
1. Las iniciales ("D.", "R", "Edw.") son siempre parte del nombre de pila.
2. Las partículas (de, del, de la, dos, da, van, von...) se pegan al apellido que les
   sigue; si quedan dentro del nombre de pila no generan inicial.
3. Si hay una inicial intermedia (estilo anglosajón: "Stephen D. Druger"), el apellido
   es solo la última palabra.
4. 2 palabras → nombre + apellido.
5. 3 palabras → 1 nombre + 2 apellidos (patrón hispano más común). Es AMBIGUO
   ("Jeimy Nathaly Parra" tiene 2 nombres + 1 apellido): esos casos se corrigen
   en config/autores_excepciones.csv, que tiene prioridad sobre la regla.
6. 4 o más palabras → los 2 últimos son apellidos y el resto, nombres.
No se inventan datos: si algo no encaja (p. ej. una afiliación institucional que se
coló en la columna de autores), se descarta y se avisa en el log.
"""
from __future__ import annotations

import csv
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from backend.app.config import RAIZ_PROYECTO

registro = logging.getLogger(__name__)

PARTICULAS = {"de", "del", "la", "las", "los", "y", "da", "das", "do", "dos", "van", "von", "der", "di", "le"}
SUFIJOS_GRADO = {"phd", "ph.d.", "dr", "dr.", "msc", "m.sc.", "md", "jr", "jr.", "sr", "sr.", "ii", "iii", "lic", "lic.", "ing", "ing."}
PALABRAS_INSTITUCION = re.compile(
    r"\b(departamento|universidad|facultad|instituto|escuela|unidad|centro|laboratorio|university|department)\b",
    re.IGNORECASE,
)
RUTA_EXCEPCIONES = RAIZ_PROYECTO / "config" / "autores_excepciones.csv"


@dataclass(frozen=True)
class Autor:
    apellidos: str
    nombres: str

    @property
    def iniciales(self) -> str:
        return iniciales(self.nombres)

    def formato_apa(self) -> str:
        ini = self.iniciales
        return f"{self.apellidos}, {ini}" if ini else self.apellidos


def _es_inicial(palabra: str) -> bool:
    return bool(re.fullmatch(r"[A-ZÁÉÍÓÚÑ]\.?|[A-Za-zÁÉÍÓÚÑáéíóúñ]{1,4}\.", palabra))


def iniciales(nombres: str) -> str:
    """'María Paz' → 'M. P.'; 'Jean-Paul' → 'J.-P.'; ignora partículas."""
    resultado = []
    for palabra in nombres.split():
        if palabra.lower() in PARTICULAS:
            continue
        partes = [p for p in palabra.split("-") if p]
        resultado.append("-".join(f"{p[0].upper()}." for p in partes))
    return " ".join(resultado)


@lru_cache(maxsize=1)
def _excepciones(ruta: str = str(RUTA_EXCEPCIONES)) -> dict[str, Autor]:
    ruta_archivo = Path(ruta)
    if not ruta_archivo.is_file():
        return {}
    with open(ruta_archivo, encoding="utf-8-sig", newline="") as archivo:
        return {
            fila["original"].strip(): Autor(fila["apellidos"].strip(), fila["nombres"].strip())
            for fila in csv.DictReader(archivo)
            if fila.get("original")
        }


def _apellidos_con_particulas(palabras: list[str], cantidad: int) -> tuple[list[str], list[str]]:
    """Toma `cantidad` palabras finales como apellidos, arrastrando partículas previas."""
    corte = len(palabras) - cantidad
    while corte > 1 and palabras[corte - 1].lower() in PARTICULAS:
        corte -= 1
    return palabras[:corte], palabras[corte:]


def normalizar_autor(texto: str) -> Autor | None:
    texto = re.sub(r"\s+", " ", texto).strip().strip(",")
    if not texto:
        return None
    excepciones = _excepciones()
    if texto in excepciones:
        return excepciones[texto]

    if "," in texto:
        partes = [p.strip() for p in texto.split(",") if p.strip()]
        partes = [p for p in partes if p.lower() not in SUFIJOS_GRADO]
        if len(partes) == 1:
            texto = partes[0]  # p. ej. "William R. Robinson, PhD"
        elif len(partes) == 2 and not PALABRAS_INSTITUCION.search(texto):
            return Autor(apellidos=partes[0], nombres=partes[1])
        else:
            registro.warning("Autor descartado (parece afiliación o formato desconocido): %s", texto)
            return None

    if PALABRAS_INSTITUCION.search(texto):
        registro.warning("Autor descartado (parece afiliación): %s", texto)
        return None

    palabras = texto.split()
    if len(palabras) == 1:
        return Autor(apellidos=palabras[0], nombres="")
    if any(_es_inicial(p) for p in palabras[1:-1]) or len(palabras) == 2:
        return Autor(apellidos=palabras[-1], nombres=" ".join(palabras[:-1]))
    significativas = [p for p in palabras if p.lower() not in PARTICULAS]
    cantidad = 2 if len(significativas) >= 3 else 1
    nombres, apellidos = _apellidos_con_particulas(palabras, cantidad)
    return Autor(apellidos=" ".join(apellidos), nombres=" ".join(nombres))


def normalizar_autores(campo: str) -> list[Autor]:
    autores = []
    for parte in campo.split(";"):
        autor = normalizar_autor(parte)
        if autor:
            autores.append(autor)
    return autores
