"""Piezas deterministas del modo tutor.

El modo tutor lo arma el código (flujo.py) con tres partes:
(a) explicación breve del concepto de fondo (LLM verificado o, si falla, oraciones
    textuales de los fragmentos; nunca texto sin sustento),
(b) "Qué leer": fuentes y páginas de los fragmentos recuperados, con su cita,
(c) 3 preguntas guía (LLM validado de forma laxa, con plantillas de respaldo).
Este módulo tiene las funciones puras: validar preguntas, buscar números sospechosos
(resultado de un ejercicio) y extraer oraciones de respaldo.
"""
from __future__ import annotations

import re

from backend.app.generacion.verificador import PATRON_CITA

INTRO_TUTOR = "No hago la tarea por ti, pero sí te ayudo a entender el tema para que la resuelvas."
MENSAJE_TUTOR_SIN_FUENTES = (
    "No redacto, parafraseo ni resuelvo trabajos que vayas a entregar. "
    "Si quieres estudiar el tema, pregúntame por un concepto concreto (por ejemplo, «¿qué es el reactivo "
    "limitante?») y te contesto con las fuentes del curso y su cita."
)
PREGUNTAS_GUIA_GENERICAS = [
    "¿Qué concepto de las páginas sugeridas explica lo que te piden?",
    "¿Qué información de tu tarea se relaciona con ese concepto y por qué?",
    "¿Cómo comprobarías que tu respuesta es coherente con lo que dice la fuente?",
]
# Números sueltos; no cuentan los dígitos pegados a letras (exponentes de unidades como "m/s2"
# o subíndices de fórmulas como "H2O").
NUMERO = re.compile(r"(?<![A-Za-zÁÉÍÓÚáéíóúñÑ])\d+(?:[.,]\d+)*")
# Oraciones que vienen de un ejemplo resuelto o de un enunciado: no sirven como "concepto".
PATRON_ORACION_DE_EJERCICIO = re.compile(
    r"\b(soluci[oó]n|estrategia|ejemplo|problema|calcule|halle|determine|significado|compruebe|"
    r"este caso|el bloque|la caja|el auto|figura|valor(es)?|sustitu\w*|podemos|tenemos|hemos|obtenemos|usamos)\b",
    re.IGNORECASE,
)
# Solo se toman oraciones con forma de definición o de ley.
PATRON_ORACION_DEFINITORIA = re.compile(
    r"\b(es|son|se define\w*|se denomina\w*|se llama\w*|establece\w*|describe\w*|consiste\w*|significa)\b",
    re.IGNORECASE,
)
MAX_PALABRAS_PREGUNTA = 35


def _normalizar_numero(numero: str) -> str:
    return numero.replace(",", ".")


def numeros_de(texto: str) -> set[str]:
    return {_normalizar_numero(n) for n in NUMERO.findall(PATRON_CITA.sub(" ", texto))}


def numeros_sospechosos(texto_generado: str, textos_citados: list[str], pregunta: str) -> list[str]:
    """Números del texto generado que podrían ser el resultado del ejercicio del alumno.

    Es sospechoso todo número que (a) no aparece en los fragmentos citados o (b) es un dato
    de la petición del alumno (usar sus datos ya es empezar a resolver). Las citas [n] no cuentan.
    """
    permitidos = set().union(*(numeros_de(t) for t in textos_citados)) if textos_citados else set()
    datos_alumno = numeros_de(pregunta)
    sospechosos = []
    for numero in NUMERO.findall(PATRON_CITA.sub(" ", texto_generado)):
        clave = _normalizar_numero(numero)
        if (clave in datos_alumno or clave not in permitidos) and numero not in sospechosos:
            sospechosos.append(numero)
    return sospechosos


def validar_preguntas(texto: str, maximo: int = 3) -> list[str]:
    """Extrae hasta `maximo` preguntas válidas de la salida del LLM (validación laxa).

    Válida = termina en "?", tiene entre 4 y MAX_PALABRAS_PREGUNTA palabras, no contiene
    dígitos ni "=" (nada de resultados ni datos del ejercicio) y no repite otra.
    """
    preguntas: list[str] = []
    for linea in texto.splitlines():
        linea = re.sub(r"^\s*(?:[-*•]|\d+[.)]|pregunta\s*\d*\s*:)\s*", "", linea, flags=re.IGNORECASE)
        linea = linea.strip().strip("*_\"' ").strip()
        if not linea.endswith("?"):
            continue
        if re.search(r"[\d=]", linea):
            continue
        if not 4 <= len(linea.split()) <= MAX_PALABRAS_PREGUNTA:
            continue
        if not linea.startswith("¿"):
            linea = "¿" + linea[0].lower() + linea[1:] if "¿" not in linea else linea[linea.index("¿"):]
        if linea.lower() not in {p.lower() for p in preguntas}:
            preguntas.append(linea)
        if len(preguntas) == maximo:
            break
    return preguntas


def completar_preguntas(preguntas: list[str], total: int = 3) -> tuple[list[str], str]:
    """Completa con plantillas genéricas. Devuelve (preguntas, origen: llm | mixto | plantilla)."""
    if len(preguntas) >= total:
        return preguntas[:total], "llm"
    completas = list(preguntas)
    for generica in PREGUNTAS_GUIA_GENERICAS:
        if len(completas) == total:
            break
        completas.append(generica)
    return completas, "mixto" if preguntas else "plantilla"


def _oraciones(texto: str) -> list[str]:
    return [o.strip() for o in re.split(r"(?<=[.!?])\s+", texto) if o.strip()]


def explicacion_extractiva(fragmentos: list[dict], max_oraciones: int = 2, max_caracteres: int = 360) -> str | None:
    """Respaldo de la parte (a): oraciones textuales de los fragmentos, entre comillas y con [n].

    Solo oraciones completas sin dígitos (no se arrastran datos de ejemplos) y que no son preguntas.
    """
    elegidas: list[str] = []
    total = 0
    for fragmento in fragmentos:
        for oracion in _oraciones(fragmento["texto"]):
            oracion = re.sub(r"\s+", " ", oracion)
            if not (40 <= len(oracion) <= 300) or re.search(r"\d", oracion) or oracion.endswith("?"):
                continue
            if PATRON_ORACION_DE_EJERCICIO.search(oracion) or not PATRON_ORACION_DEFINITORIA.search(oracion):
                continue
            if not oracion[0].isupper() or not oracion.endswith("."):
                continue
            if total + len(oracion) > max_caracteres:
                break
            elegidas.append(f"«{oracion}» [{fragmento['n']}]")
            total += len(oracion)
            if len(elegidas) == max_oraciones:
                return " ".join(elegidas)
        if elegidas:
            break
    return " ".join(elegidas) or None


def armar_texto_tutor(
    explicacion: str | None, lecturas: list[str], preguntas: list[str], ejemplos: list[str] | None = None
) -> str:
    partes = [INTRO_TUTOR]
    if explicacion:
        partes.append(f"Concepto de fondo: {explicacion}")
    if ejemplos:
        partes.append(
            "Ejemplo resuelto en el libro (estúdialo y luego intenta tu ejercicio con el mismo método):\n"
            + "\n".join(f"- {e}" for e in ejemplos)
        )
    if lecturas:
        partes.append("Qué leer:\n" + "\n".join(f"- {l}" for l in lecturas))
    partes.append("Preguntas guía:\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(preguntas, start=1)))
    return "\n\n".join(partes)
