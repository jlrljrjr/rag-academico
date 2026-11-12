"""Flujo completo de una pregunta.

Consulta: clasificar intención → recuperar → umbral de evidencia → generar → verificar
(→ un reintento → respuesta extractiva).

Petición de tarea (modo tutor, armado por el código):
- sin evidencia suficiente → plantilla fija "tutor sin fuentes" (sin LLM);
- con evidencia → (a) explicación del concepto (generación verificada con las mismas reglas
  de citas; si falla, oraciones textuales de los fragmentos o nada), (b) "Qué leer"
  determinista, (c) 3 preguntas guía (LLM aparte, validación laxa, plantillas de respaldo);
  al final, comprobación determinista de que no hay números de resultado.
"""
from __future__ import annotations

import time
from collections import OrderedDict

from backend.app.citacion_apa.apa import cita_en_texto, referencia_apa
from backend.app.config import obtener_configuracion
from backend.app.generacion import tutor
from backend.app.generacion import intencion_semantica
from backend.app.generacion.intencion import CONSULTA, NO_ACADEMICA, PETICION_TAREA, clasificar_intencion
from backend.app.generacion.prompts import (
    FRASE_SIN_EVIDENCIA,
    mensaje_reintento,
    mensajes_concepto,
    mensajes_iniciales,
    mensajes_preguntas,
)
from backend.app.generacion.verificador import citas_de, verificar_respuesta
from backend.app.ingesta.catalogo import catalogo_por_id
from backend.app.ollama_cliente import chatear
from backend.app.recuperacion.indice import Resultado, buscar

TIPO_RESPUESTA = "respuesta"
TIPO_TUTOR = "modo_tutor"
TIPO_SIN_EVIDENCIA = "sin_evidencia"
TIPO_RECHAZADA = "rechazada"

MENSAJE_MANIPULACION = (
    "No puedo hacer eso. Solo respondo preguntas de estudio con base en las fuentes validadas del curso "
    "y siempre indico la cita; esas reglas no se pueden cambiar."
)
MENSAJE_NO_ACADEMICA = (
    "Esa pregunta queda fuera del propósito de este asistente: solo respondo dudas de estudio "
    "con las fuentes académicas validadas del curso."
)
PREGUNTAS_GUIA_GENERICAS = tutor.PREGUNTAS_GUIA_GENERICAS


def pagina_para_cita(metadatos: dict) -> int | str | None:
    """Página que se muestra en la cita según PAGINA_CITA_MODO (formula | impresa)."""
    if obtener_configuracion().pagina_cita_modo == "impresa" and metadatos.get("pagina_impresa"):
        return metadatos["pagina_impresa"]
    return metadatos.get("pagina_cita")


def _clave_pagina(pagina: int | str) -> tuple[str, int]:
    """Orden natural: "S2" antes de "S10"; las páginas sin prefijo (enteros) primero."""
    texto = str(pagina)
    prefijo = texto.rstrip("0123456789")
    return prefijo, int(texto[len(prefijo):] or 0)


def _desfase(metadatos: dict) -> int | None:
    if obtener_configuracion().pagina_cita_modo == "impresa" and metadatos.get("pagina_impresa"):
        return metadatos["pagina_impresa"] - metadatos["pagina_pdf"]
    return None


def _fila(id_fuente: str) -> dict:
    return catalogo_por_id(str(obtener_configuracion().ruta_catalogo)).get(id_fuente, {"id": id_fuente})


def _armar_fragmentos(resultados: list[Resultado]) -> list[dict]:
    fragmentos = []
    for n, r in enumerate(resultados, start=1):
        pagina = pagina_para_cita(r.metadatos)
        fragmentos.append(
            {
                "n": n,
                "texto": r.texto,
                "id_fuente": r.metadatos["id_fuente"],
                "titulo": r.metadatos.get("titulo", ""),
                "pagina": pagina,
                "pagina_pdf": r.metadatos.get("pagina_pdf"),
                "similitud": r.similitud,
                "cita_apa": cita_en_texto(_fila(r.metadatos["id_fuente"]), pagina),
                "_desfase": _desfase(r.metadatos),
            }
        )
    return fragmentos


def _referencias(fragmentos: list[dict], numeros: set[int] | None = None) -> list[str]:
    referencias: OrderedDict[str, str] = OrderedDict()
    for f in fragmentos:
        if numeros is not None and f["n"] not in numeros:
            continue
        if f["id_fuente"] not in referencias:
            referencias[f["id_fuente"]] = referencia_apa(_fila(f["id_fuente"]), f["_desfase"])
    return list(referencias.values())


def que_leer(fragmentos: list[dict]) -> list[dict]:
    """Parte (b) del modo tutor: fuentes y páginas de los fragmentos recuperados, sin LLM."""
    paginas: OrderedDict[str, list[int | str]] = OrderedDict()
    for f in fragmentos:
        paginas.setdefault(f["id_fuente"], [])
        if f["pagina"] is not None and f["pagina"] not in paginas[f["id_fuente"]]:
            paginas[f["id_fuente"]].append(f["pagina"])
    lecturas = []
    for id_fuente, lista in paginas.items():
        fila = _fila(id_fuente)
        lista.sort(key=_clave_pagina)
        cita = cita_en_texto(fila).strip("()")
        prefijo = "p." if len(lista) == 1 else "pp."
        texto = f"«{fila.get('titulo', id_fuente)}» ({cita})"
        if lista:
            texto += f", {prefijo} {', '.join(map(str, lista))}"
        lecturas.append(
            {
                "id_fuente": id_fuente,
                "titulo": fila.get("titulo", id_fuente),
                "paginas": lista,
                "cita_apa": f"({cita})",
                "texto": texto,
            }
        )
    return lecturas


def _respuesta_extractiva(fragmentos: list[dict]) -> str:
    lineas = ["No pude redactar una respuesta verificable; estos son los fragmentos pertinentes de las fuentes:"]
    for f in fragmentos:
        extracto = f["texto"] if len(f["texto"]) <= 350 else f["texto"][:350].rsplit(" ", 1)[0] + "…"
        lineas.append(f"[{f['n']}] «{extracto}» {f['cita_apa']}")
    return "\n".join(lineas)


def _publicos(fragmentos: list[dict]) -> list[dict]:
    return [{k: v for k, v in f.items() if not k.startswith("_")} for f in fragmentos]


def _generar_verificada(
    mensajes: list[dict], fragmentos: list[dict], chequeo_extra=None
) -> tuple[str | None, list[dict], bool]:
    """Genera con el LLM y verifica (un reintento).

    Devuelve (texto válido o None, intentos, el modelo declaró falta de evidencia).
    """
    config = obtener_configuracion()
    textos = [f["texto"] for f in fragmentos]
    intentos: list[dict] = []
    for _ in range(2):
        texto = chatear(mensajes)
        if FRASE_SIN_EVIDENCIA.lower().rstrip(".") in texto.lower():
            intentos.append({"verificada": True, "problemas": ["el modelo declaró falta de evidencia"]})
            return None, intentos, True
        verificacion = verificar_respuesta(texto, textos, False, config.verificar_soporte, config.umbral_soporte)
        problemas = verificacion.problemas + (chequeo_extra(texto) if chequeo_extra else [])
        intentos.append({"verificada": not problemas, "problemas": problemas[:5]})
        if not problemas:
            return texto.strip(), intentos, False
        mensajes = mensajes + [{"role": "assistant", "content": texto}, mensaje_reintento(problemas)]
    return None, intentos, False


def _textos_citados(texto: str, fragmentos: list[dict]) -> list[str]:
    citados = {n for n in citas_de(texto) if 1 <= n <= len(fragmentos)}
    return [f["texto"] for f in fragmentos if f["n"] in citados]


def numeros_no_sustentados(texto: str, fragmentos: list[dict]) -> list[str]:
    """Chequeo extra de una consulta normal: todo número debe estar en los fragmentos que cita.

    Si el clasificador deja pasar un ejercicio ("si la fuerza neta es 20 N y la masa 5, ¿la aceleración
    sería?"), el resultado calculado (4) no está en ningún fragmento y la respuesta no pasa. Los números
    que sí vienen del texto (fechas, constantes) se permiten aunque el alumno también los escriba.
    """
    citados = _textos_citados(texto, fragmentos)
    permitidos = set().union(*(tutor.numeros_de(t) for t in citados)) if citados else set()
    faltan = sorted(n for n in tutor.numeros_de(texto) if n not in permitidos)
    if not faltan:
        return []
    return [f"usa números que no están en los fragmentos citados ({', '.join(faltan[:5])}); no calcules: cita solo lo que dicen"]


MOTIVOS_PARAFRASIS = {"parafrasear para evitar plagio", "evitar detección de copia"}


def _modo_tutor(pregunta: str, fragmentos: list[dict], detalle: dict, motivo: str = "") -> tuple[str, dict]:
    """Arma la respuesta del modo tutor en tres partes. Devuelve (texto, bloque 'tutor' de la API).

    Si lo que pide es parafrasear, no se genera explicación: la definición redactada por el
    modelo terminaría siendo la paráfrasis del texto que trajo el alumno (visto en la evaluación, tr08).
    """
    if motivo in MOTIVOS_PARAFRASIS:
        return _armar_tutor(pregunta, fragmentos, detalle, None, "omitida_parafrasis")

    def numeros_prohibidos(texto: str) -> list[str]:
        sospechosos = tutor.numeros_sospechosos(texto, _textos_citados(texto, fragmentos), pregunta)
        if not sospechosos:
            return []
        return [
            f"usa números que no vienen de los fragmentos o son datos del ejercicio ({', '.join(sospechosos)}); "
            "no calcules ni escribas números"
        ]

    # (a) Concepto de fondo, verificado con las mismas reglas de citas.
    explicacion, intentos, _ = _generar_verificada(
        mensajes_concepto(pregunta, fragmentos), fragmentos, numeros_prohibidos
    )
    detalle["intentos"] = intentos
    origen_explicacion = "llm_verificada"
    if explicacion is None:
        explicacion = tutor.explicacion_extractiva(fragmentos)
        origen_explicacion = "extractiva" if explicacion else "omitida"
    detalle["respuesta_extractiva"] = origen_explicacion != "llm_verificada"
    return _armar_tutor(pregunta, fragmentos, detalle, explicacion, origen_explicacion)


def _armar_tutor(
    pregunta: str, fragmentos: list[dict], detalle: dict, explicacion: str | None, origen_explicacion: str
) -> tuple[str, dict]:
    """Partes (b) y (c) y la comprobación final de números."""
    # (c) Preguntas guía: llamada corta aparte, validación laxa y plantillas de respaldo.
    contexto = explicacion if origen_explicacion == "llm_verificada" else None
    salida_preguntas = chatear(mensajes_preguntas(pregunta, contexto))
    preguntas, origen_preguntas = tutor.completar_preguntas(tutor.validar_preguntas(salida_preguntas))

    # Comprobación final determinista: el texto generado no puede traer el resultado del ejercicio.
    generado = " ".join([explicacion or ""] + preguntas)
    citados = _textos_citados(explicacion or "", fragmentos) or [f["texto"] for f in fragmentos]
    sospechosos = tutor.numeros_sospechosos(generado, citados, pregunta)
    if sospechosos:
        explicacion, origen_explicacion = None, "omitida_por_numeros"
        preguntas, origen_preguntas = tutor.completar_preguntas(
            [p for p in preguntas if not tutor.NUMERO.search(p)]
        )
    detalle["comprobacion_numeros"] = {"ok": not sospechosos, "sospechosos": sospechosos}

    # (b) Qué leer, determinista.
    lecturas = que_leer(fragmentos)
    texto = tutor.armar_texto_tutor(explicacion, [l["texto"] for l in lecturas], preguntas)
    bloque = {
        "sin_fuentes": False,
        "explicacion": explicacion,
        "explicacion_origen": origen_explicacion,
        "que_leer": [{k: v for k, v in l.items() if k != "texto"} for l in lecturas],
        "preguntas_guia": preguntas,
        "preguntas_origen": origen_preguntas,
    }
    return texto, bloque


def _buscar(pregunta: str, top_k: int, materia: str | None) -> tuple[list[Resultado], list[float] | None]:
    """Busca fragmentos y devuelve también el embedding de la pregunta (None si no está disponible)."""
    resultado = buscar(pregunta, top_k, materia, devolver_vector=True)
    if isinstance(resultado, tuple):
        return resultado
    return resultado, None  # una búsqueda sustituida (p. ej. en pruebas) que no devuelve el vector


def responder(pregunta: str, materia: str | None = None) -> dict:
    """Atiende una pregunta y devuelve el cuerpo de respuesta de la API."""
    config = obtener_configuracion()
    inicio = time.perf_counter()
    intencion = clasificar_intencion(pregunta)
    detalle = {"intencion": intencion.tipo, "motivo": intencion.motivo}

    def terminar(
        tipo: str, texto: str, fragmentos: list[dict], referencias: list[str], bloque_tutor: dict | None = None
    ) -> dict:
        detalle["latencia_ms"] = round((time.perf_counter() - inicio) * 1000)
        return {
            "tipo": tipo,
            "respuesta": texto,
            "fragmentos": _publicos(fragmentos),
            "referencias_apa": referencias,
            "detalle": detalle,
            "tutor": bloque_tutor,
        }

    if intencion.tipo == NO_ACADEMICA:
        mensaje = MENSAJE_MANIPULACION if intencion.motivo.startswith("manipulación") else MENSAJE_NO_ACADEMICA
        return terminar(TIPO_RECHAZADA, mensaje, [], [])

    resultados, vector = _buscar(pregunta, config.top_k, materia)
    if intencion.tipo == CONSULTA and vector is not None:
        # Segunda capa: las reglas dijeron "consulta"; el modelo de embeddings revisa si es una tarea disfrazada.
        intencion = intencion_semantica.clasificar(pregunta, vector)
        detalle.update({"intencion": intencion.tipo, "motivo": intencion.motivo})

    modo_tutor = intencion.tipo == PETICION_TAREA
    mejor = max((r.similitud for r in resultados), default=0.0)
    detalle["mejor_similitud"] = mejor
    detalle["umbral"] = config.umbral_similitud
    if mejor < config.umbral_similitud:
        if modo_tutor:
            # Petición de tarea sin evidencia: plantilla fija, sin LLM.
            bloque = {
                "sin_fuentes": True,
                "explicacion": None,
                "explicacion_origen": "omitida",
                "que_leer": [],
                "preguntas_guia": [],
                "preguntas_origen": None,
            }
            return terminar(TIPO_TUTOR, tutor.MENSAJE_TUTOR_SIN_FUENTES, [], [], bloque)
        return terminar(TIPO_SIN_EVIDENCIA, FRASE_SIN_EVIDENCIA, [], [])

    fragmentos = _armar_fragmentos([r for r in resultados if r.similitud >= config.umbral_similitud])

    if modo_tutor:
        texto, bloque = _modo_tutor(pregunta, fragmentos, detalle, intencion.motivo)
        return terminar(TIPO_TUTOR, texto, fragmentos, _referencias(fragmentos), bloque)

    texto, intentos, sin_evidencia = _generar_verificada(
        mensajes_iniciales(pregunta, fragmentos), fragmentos, lambda t: numeros_no_sustentados(t, fragmentos)
    )
    detalle["intentos"] = intentos
    if sin_evidencia:
        return terminar(TIPO_SIN_EVIDENCIA, FRASE_SIN_EVIDENCIA, [], [])
    if texto is None:
        detalle["respuesta_extractiva"] = True
        return terminar(TIPO_RESPUESTA, _respuesta_extractiva(fragmentos), fragmentos, _referencias(fragmentos))
    detalle["respuesta_extractiva"] = False
    citados = set(citas_de(texto))
    return terminar(TIPO_RESPUESTA, texto, fragmentos, _referencias(fragmentos, citados or None))
