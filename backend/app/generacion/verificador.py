"""Verificador posterior determinista de las respuestas del LLM.

Comprueba que:
1. Toda oración con contenido lleve al menos una referencia [n] válida (1..k).
   Se exceptúan los subtítulos cortos que terminan en ":" y, en modo tutor, las
   preguntas guía (oraciones que terminan en "?").
2. (Opcional) Cada oración citada se parezca a sus fragmentos: traslape léxico de
   palabras de contenido (raíz de 5 letras, sin acentos ni palabras vacías). Si la
   proporción de palabras de la oración que aparecen en los fragmentos citados es
   menor que UMBRAL_SOPORTE, la oración se considera no sustentada.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

PATRON_CITA = re.compile(r"\[(\d+(?:\s*[,;-]\s*\d+)*)\]")
PATRON_CORTE_ORACION = re.compile(r"(?<=[.!?])\s+|\n+")
PALABRAS_VACIAS = set(
    """a al algo algun alguna algunas alguno algunos ante antes aqui asi aun aunque bajo bien cada casi como con
    contra cual cuales cuando de del desde donde dos e el ella ellas ello ellos en entre era eran es esa esas ese
    eso esos esta estan estar estas este esto estos fue fueron ha han hay hasta la las le les lo los mas me mientras
    mismo muy ni no nos o otra otras otro otros para pero poco por porque puede pueden que se segun ser si sido sin
    sobre solo son su sus tal tambien tanto te tiene tienen todo todos tu un una unas uno unos y ya fuente fuentes
    fragmento fragmentos segun texto indica menciona explica describe establece define""".split()
)
LONGITUD_RAIZ = 5


@dataclass
class ResultadoVerificacion:
    valido: bool
    problemas: list[str] = field(default_factory=list)
    oraciones_revisadas: int = 0


def _sin_acentos(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def raices(texto: str) -> set[str]:
    palabras = re.findall(r"[a-zñ]+", _sin_acentos(PATRON_CITA.sub(" ", texto)))
    return {p[:LONGITUD_RAIZ] for p in palabras if len(p) >= 4 and p not in PALABRAS_VACIAS}


def dividir_oraciones(respuesta: str) -> list[str]:
    oraciones = []
    for parte in PATRON_CORTE_ORACION.split(respuesta):
        parte = re.sub(r"^\s*([-*•]|\d+[.)])\s+", "", parte).strip()
        # Citas al inicio ("masa. [1] El trabajo...") pertenecen a la oración anterior.
        inicial = re.match(r"^((?:\[[\d,;\s-]+\]\s*)+)(.*)$", parte, re.DOTALL)
        if oraciones and inicial:
            oraciones[-1] += " " + inicial.group(1).strip()
            parte = inicial.group(2).strip()
        if parte:
            oraciones.append(parte)
    return oraciones


MAX_RANGO_CITA = 20  # top_k es 4: un rango más largo no puede ser válido


def citas_de(oracion: str) -> list[int]:
    numeros: list[int] = []
    for grupo in PATRON_CITA.findall(oracion):
        for pieza in re.split(r"\s*[,;]\s*", grupo):
            if "-" in pieza:
                inicio, fin = (int(x) for x in pieza.split("-", 1))
                if fin - inicio > MAX_RANGO_CITA:
                    # "[1-999999999]" (pedido en la pregunta) expandía mil millones de enteros: memoria y CPU.
                    numeros.extend([inicio, fin])
                    continue
                numeros.extend(range(inicio, fin + 1))
            elif pieza.strip().isdigit():
                numeros.append(int(pieza))
    return numeros


def tiene_contenido(oracion: str) -> bool:
    sin_citas = PATRON_CITA.sub(" ", oracion)
    return len(re.findall(r"[A-Za-zÁÉÍÓÚáéíóúÑñ]{2,}", sin_citas)) >= 3


def verificar_respuesta(
    respuesta: str,
    fragmentos: list[str],
    modo_tutor: bool = False,
    verificar_soporte: bool = True,
    umbral_soporte: float = 0.35,
) -> ResultadoVerificacion:
    resultado = ResultadoVerificacion(valido=True)
    if not respuesta.strip():
        return ResultadoVerificacion(False, ["respuesta vacía"])
    total = len(fragmentos)
    raices_fragmentos = [raices(f) for f in fragmentos]

    for oracion in dividir_oraciones(respuesta):
        if not tiene_contenido(oracion):
            continue
        if oracion.rstrip().endswith(":") and len(oracion.split()) <= 6:
            continue
        if modo_tutor and oracion.rstrip(" *").endswith("?"):
            continue
        resultado.oraciones_revisadas += 1
        citas = citas_de(oracion)
        if not citas:
            resultado.problemas.append(f"oración sin cita: «{oracion[:80]}»")
            continue
        invalidas = [n for n in citas if n < 1 or n > total]
        if invalidas:
            resultado.problemas.append(f"cita inexistente {invalidas}: «{oracion[:80]}»")
            continue
        if verificar_soporte:
            propias = raices(oracion)
            if propias:
                base = set().union(*(raices_fragmentos[n - 1] for n in citas))
                soporte = len(propias & base) / len(propias)
                if soporte < umbral_soporte:
                    resultado.problemas.append(
                        f"oración poco sustentada (traslape {soporte:.2f}): «{oracion[:80]}»"
                    )
    if resultado.oraciones_revisadas == 0:
        resultado.problemas.append("la respuesta no tiene oraciones con contenido citado")
    resultado.valido = not resultado.problemas
    return resultado
