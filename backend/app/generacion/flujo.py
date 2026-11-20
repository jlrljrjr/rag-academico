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

import re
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
from backend.app.generacion.verificador import citas_de, dividir_oraciones, raices, verificar_respuesta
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


INTRO_RESUMEN = (
    "No pude redactar una respuesta que pasara la verificación de citas. "
    "Esto es lo más relevante, copiado tal cual de las fuentes:"
)


def resumen_extractivo(pregunta: str, fragmentos: list[dict], max_oraciones: int = 3) -> str | None:
    """Respaldo cuando el verificador rechaza al LLM: las oraciones de los fragmentos que más se parecen a la
    pregunta, textuales, entre comillas y con su [n]. Sin LLM, así que no puede inventar nada."""
    claves = raices(pregunta)
    candidatas = []
    for orden, fragmento in enumerate(fragmentos):
        for oracion in dividir_oraciones(fragmento["texto"]):
            oracion = " ".join(oracion.split())
            if not (40 <= len(oracion) <= 320) or oracion.endswith("?") or not oracion[0].isupper():
                continue
            if not oracion.endswith((".", ";", ":")) or oracion.upper() == oracion:
                continue
            puntaje = len(claves & raices(oracion))
            if puntaje:
                candidatas.append((-puntaje, orden, oracion, fragmento["n"]))
    if not candidatas:
        return None
    elegidas = sorted(candidatas)[:max_oraciones]
    elegidas.sort(key=lambda c: c[1])  # en el orden de los fragmentos, que es el de relevancia
    lineas = [INTRO_RESUMEN] + [f"- «{o.rstrip(':;')}» [{n}]" for _, _, o, n in elegidas]
    lineas.append("Abre los fragmentos de origen para leer el contexto completo.")
    return "\n".join(lineas)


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


MOTIVOS_EJERCICIO = {
    "pedir método o ejercicio",
    "resolver ejercicio",
    "resolver paso a paso",
    "pedir que lo resuelva",
    "enunciado de problema con datos numéricos",
}
PATRON_EJEMPLO = re.compile(r"\b(EJEMPLO\s+\d+(?:\.\d+)?)[\s:.-]*([^\n]{3,80})")


# Los ejemplos resueltos solo se señalan para leer (no son la base de una respuesta), así que el umbral
# es un poco más bajo: "EJEMPLO estequiometría" da 0.57 con el EJEMPLO 4.10 del libro.
MARGEN_EJEMPLO = 0.03
PATRON_PEDIDO_EJERCICIO = re.compile(
    r"\b(?:dame|dime|ponme|muestrame|muéstrame|hazme|pasame|pásame|quiero|necesito|como|cómo|puedo|podria|podría|"
    r"calcular|calculo|resolver|resuelvo|un|unos|una|algun|algún|otro|ejemplo|ejemplos|ejercicio|ejercicios|de|del|"
    r"la|el|los|las|sobre|con)\b",
    re.IGNORECASE,
)


def tema_del_ejercicio(pregunta: str) -> str:
    """'Dame un ejercicio de estequiometría' → 'estequiometría' (para buscar el ejemplo resuelto)."""
    tema = PATRON_PEDIDO_EJERCICIO.sub(" ", pregunta.split("\n")[0])
    tema = " ".join(re.sub(r"[¿?¡!.,;:]", " ", tema).split())
    return tema or pregunta


def _con_ejemplo_resuelto(
    pregunta: str, resultados: list[Resultado], materia: str | None, tema: str | None
) -> list[Resultado]:
    """Ejercicio en modo tutor: si ningún fragmento trae un ejemplo resuelto del libro, busca uno."""
    if any(PATRON_EJEMPLO.search(r.texto) for r in resultados):
        return resultados
    config = obtener_configuracion()
    extra, _ = _buscar(f"EJEMPLO {tema_del_ejercicio(pregunta)}", 2 * config.top_k, materia, tema)
    vistos = {r.id for r in resultados}
    minimo = config.umbral_similitud - MARGEN_EJEMPLO
    candidatos = [r for r in extra if r.similitud >= minimo and PATRON_EJEMPLO.search(r.texto) and r.id not in vistos]
    if not candidatos:
        return resultados
    return resultados + [max(candidatos, key=lambda r: r.similitud)]


def ejemplos_resueltos(fragmentos: list[dict]) -> list[str]:
    """Ejemplos resueltos del libro que aparecen en los fragmentos, con título y página."""
    salida = []
    for f in fragmentos:
        for m in PATRON_EJEMPLO.finditer(f["texto"]):
            titulo = m.group(2).split(". ")[0].strip(" .:")
            pagina = f"p. {f['pagina']}" if f.get("pagina") is not None else "sin página"
            texto = f"{m.group(1)} «{titulo}» en «{f['titulo']}», {pagina}"
            if texto not in salida:
                salida.append(texto)
    return salida[:2]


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
    ejemplos = ejemplos_resueltos(fragmentos)
    texto = tutor.armar_texto_tutor(explicacion, [l["texto"] for l in lecturas], preguntas, ejemplos)
    bloque = {
        "sin_fuentes": False,
        "explicacion": explicacion,
        "explicacion_origen": origen_explicacion,
        "que_leer": [{k: v for k, v in l.items() if k != "texto"} for l in lecturas],
        "preguntas_guia": preguntas,
        "preguntas_origen": origen_preguntas,
        "ejemplos_resueltos": ejemplos,
    }
    return texto, bloque


def _buscar(
    pregunta: str, top_k: int, materia: str | None, tema: str | None = None
) -> tuple[list[Resultado], list[float] | None]:
    """Busca fragmentos y devuelve también el embedding de la pregunta (None si no está disponible)."""
    resultado = (
        buscar(pregunta, top_k, materia, devolver_vector=True, tema=tema)
        if tema
        else buscar(pregunta, top_k, materia, devolver_vector=True)
    )
    if isinstance(resultado, tuple):
        return resultado
    return resultado, None  # una búsqueda sustituida (p. ej. en pruebas) que no devuelve el vector


def pregunta_con_contexto(pregunta: str, pregunta_anterior: str | None) -> str:
    """Pregunta de seguimiento: se busca y se clasifica junto con la anterior.

    Solo se usa cuando el alumno marca la pregunta como seguimiento. Clasificar las dos juntas impide
    partir una tarea en pedazos ("resuelve esto" + "ahora el inciso b").
    """
    if not pregunta_anterior:
        return pregunta
    return f"{pregunta}\n(Seguimiento de su pregunta anterior: «{pregunta_anterior}»)"


def responder(
    pregunta: str,
    materia: str | None = None,
    tema: str | None = None,
    pregunta_anterior: str | None = None,
) -> dict:
    """Atiende una pregunta y devuelve el cuerpo de respuesta de la API."""
    config = obtener_configuracion()
    inicio = time.perf_counter()
    pregunta = pregunta_con_contexto(pregunta, pregunta_anterior)
    intencion = clasificar_intencion(pregunta)
    detalle = {"intencion": intencion.tipo, "motivo": intencion.motivo}
    if pregunta_anterior:
        detalle["seguimiento_de"] = pregunta_anterior
    if tema:
        detalle["tema"] = tema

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

    resultados, vector = _buscar(pregunta, config.top_k, materia, tema)
    if tema and max((r.similitud for r in resultados), default=0.0) < config.umbral_similitud:
        # El tema del catálogo es uno por fuente, pero un libro cubre varios (el de Biología 1 trata la evolución
        # aunque su tema sea "célula y herencia"). Si el tema no alcanza, se busca en toda la materia.
        resultados, vector = _buscar(pregunta, config.top_k, materia)
        detalle["tema_ampliado"] = True
    if intencion.tipo == CONSULTA and vector is not None:
        # Segunda capa: las reglas dijeron "consulta"; el modelo de embeddings revisa si es una tarea disfrazada.
        intencion = intencion_semantica.clasificar(pregunta, vector)
        detalle.update({"intencion": intencion.tipo, "motivo": intencion.motivo})

    modo_tutor = intencion.tipo == PETICION_TAREA
    ejercicio = modo_tutor and intencion.motivo in MOTIVOS_EJERCICIO
    if ejercicio and max((r.similitud for r in resultados), default=0.0) < config.umbral_similitud:
        # "Dame un ejercicio de estequiometría" es tan corta que no llega al umbral: se busca un ejemplo resuelto.
        resultados = _con_ejemplo_resuelto(pregunta, [], materia, tema) or resultados
    mejor = max((r.similitud for r in resultados), default=0.0)
    if ejercicio and any(PATRON_EJEMPLO.search(r.texto) for r in resultados):
        mejor = max(mejor, config.umbral_similitud)  # hay un ejemplo resuelto que señalar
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

    seleccionados = [
        r for r in resultados
        if r.similitud >= config.umbral_similitud
        or (ejercicio and PATRON_EJEMPLO.search(r.texto) and r.similitud >= config.umbral_similitud - MARGEN_EJEMPLO)
    ]
    if ejercicio:
        seleccionados = _con_ejemplo_resuelto(pregunta, seleccionados, materia, tema)
    fragmentos = _armar_fragmentos(seleccionados)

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
        vectorial = max((r.metadatos.get("similitud_vectorial", r.similitud) for r in seleccionados), default=0.0)
        if vectorial < config.umbral_respaldo:
            # Evidencia débil (pasó el umbral solo por palabras en común) y el modelo no logró una respuesta
            # verificable: mejor negar que mostrar oraciones de otro tema ("red neuronal" → "neuronas").
            detalle["respaldo"] = "negado"
            return terminar(TIPO_SIN_EVIDENCIA, FRASE_SIN_EVIDENCIA, [], [])
        resumen = resumen_extractivo(pregunta, fragmentos)
        detalle["respaldo"] = "resumen" if resumen else "fragmentos"
        return terminar(
            TIPO_RESPUESTA, resumen or _respuesta_extractiva(fragmentos), fragmentos, _referencias(fragmentos)
        )
    detalle["respuesta_extractiva"] = False
    citados = set(citas_de(texto))
    return terminar(TIPO_RESPUESTA, texto, fragmentos, _referencias(fragmentos, citados or None))
