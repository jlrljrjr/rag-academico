"""Interfaz de chat (Streamlit) del asistente de estudio con RAG académico.

Ejecutar (desde Codigo/):
    .\\.venv\\Scripts\\python.exe -m streamlit run frontend\\app.py

Todo el contenido que llega de la API se muestra como texto: se escapa el markdown
y nunca se usa unsafe_allow_html con datos del backend.
"""
from __future__ import annotations

import os
import re

import requests
import streamlit as st

URL_API = os.environ.get("RAG_API_URL", "http://127.0.0.1:8000").rstrip("/")
TIMEOUT_PREGUNTA = 170  # más que TIEMPO_MAX_PREGUNTA (150 s) de la API, para que llegue su aviso 504
TIMEOUT_CORTO = 10

# tipo -> (icono, etiqueta, explicación para el alumno, función de color de st)
TIPOS = {
    "respuesta": (
        "✅", "Respuesta con fuentes",
        "Esta respuesta sale solo de las fuentes validadas; cada [n] te lleva al fragmento de origen.",
        st.success,
    ),
    "modo_tutor": (
        "🎓", "Modo tutor",
        "No hago tareas, pero te digo qué leer y qué preguntarte.",
        st.info,
    ),
    "sin_evidencia": (
        "🔍", "Sin evidencia en las fuentes",
        "No encontré esto en las fuentes disponibles, así que no respondo para no inventar. "
        "Prueba a reformular la pregunta o a elegir otra materia.",
        st.warning,
    ),
    "rechazada": (
        "⛔", "Petición rechazada",
        "No puedo atender esta petición: o es un tema ajeno al estudio con estas fuentes, o intenta "
        "cambiar las reglas del asistente.",
        st.error,
    ),
}

st.set_page_config(page_title="Asistente de estudio", page_icon="📚", layout="centered")


# ---------------------------------------------------------------- utilidades
def escapar_markdown(texto: str) -> str:
    """Escapa el markdown para que el texto del backend se vea tal cual, sin formato ni imágenes."""
    texto = re.sub(r"([\\`*_{}\[\]()#+\-!|<>~$&])", r"\\\1", str(texto))
    return texto.replace("\n", "  \n")


def sin_asteriscos(texto: str) -> str:
    """Las referencias APA vienen con *cursivas* en markdown; para copiar se quitan."""
    return str(texto).replace("*", "")


def detalle_error(respuesta: requests.Response) -> str:
    try:
        detalle = respuesta.json().get("detail", respuesta.text)
    except ValueError:
        detalle = respuesta.text
    return str(detalle)[:500]


@st.cache_data(ttl=30, show_spinner=False)
def consultar_salud(url: str) -> dict:
    try:
        r = requests.get(f"{url}/salud", timeout=TIMEOUT_CORTO)
        r.raise_for_status()
        return {"ok": True, "datos": r.json()}
    except requests.HTTPError as error:
        # Se muestra el mensaje de la API (p. ej. "falta el catálogo"), no el error técnico.
        return {"ok": False, "error": detalle_error(error.response)[:200]}
    except requests.RequestException as error:
        return {"ok": False, "error": str(error)[:200]}


@st.cache_data(ttl=300, show_spinner=False)
def consultar_fuentes(url: str) -> dict:
    try:
        r = requests.get(f"{url}/fuentes", timeout=TIMEOUT_CORTO)
        r.raise_for_status()
        return {"ok": True, "datos": r.json()}
    except requests.HTTPError as error:
        # Se muestra el mensaje de la API (p. ej. "falta el catálogo"), no el error técnico.
        return {"ok": False, "error": detalle_error(error.response)[:200]}
    except requests.RequestException as error:
        return {"ok": False, "error": str(error)[:200]}


def preguntar_api(pregunta: str, materia: str | None) -> dict:
    """Devuelve {'ok': True, 'datos': ...} o {'ok': False, 'error': mensaje claro}."""
    cuerpo = {"pregunta": pregunta}
    if materia:
        cuerpo["materia"] = materia
    try:
        r = requests.post(f"{URL_API}/preguntar", json=cuerpo, timeout=TIMEOUT_PREGUNTA)
    except requests.ConnectionError:
        return {"ok": False, "error": f"No puedo conectar con la API en {URL_API}. ¿Está levantada (uvicorn)?"}
    except requests.Timeout:
        return {"ok": False, "error": f"La API no respondió en {TIMEOUT_PREGUNTA} s. Ollama puede estar ocupado; intenta de nuevo."}
    except requests.RequestException as error:
        return {"ok": False, "error": f"Error de red al llamar a la API: {str(error)[:200]}"}
    if r.status_code == 503:
        return {"ok": False, "error": f"El sistema no está listo (Ollama o el índice): {detalle_error(r)}"}
    if r.status_code == 422:
        return {"ok": False, "error": f"La API no aceptó la pregunta: {detalle_error(r)}"}
    if not r.ok:
        return {"ok": False, "error": f"La API respondió con error {r.status_code}: {detalle_error(r)}"}
    try:
        return {"ok": True, "datos": r.json()}
    except ValueError:
        return {"ok": False, "error": "La API devolvió una respuesta que no es JSON válido."}


# ---------------------------------------------------------------- renderizado
def mostrar_respuesta(datos: dict) -> None:
    tipo = datos.get("tipo", "")
    icono, etiqueta, explicacion, caja = TIPOS.get(
        tipo, ("❔", f"Tipo desconocido ({tipo})", "La API devolvió un tipo que esta interfaz no conoce.", st.warning)
    )
    caja(f"**{icono} {etiqueta}**\n\n{explicacion}")

    st.markdown(escapar_markdown(datos.get("respuesta", "")))

    fragmentos = datos.get("fragmentos") or []
    if fragmentos:
        st.markdown("**Fragmentos de origen**")
        for f in fragmentos:
            pagina = f.get("pagina")
            pagina_txt = f"p. {pagina}" if pagina is not None else "sin página"
            similitud = float(f.get("similitud") or 0)
            titulo = f"[{f.get('n', '?')}] {f.get('titulo', 'Sin título')} · {pagina_txt} · similitud {similitud:.2f}"
            with st.expander(titulo):
                st.text(str(f.get("texto", "")))
                if f.get("cita_apa"):
                    st.caption(f"Cita: {f['cita_apa']}")

    referencias = datos.get("referencias_apa") or []
    if referencias:
        st.markdown("**Referencias (APA 7)**")
        st.code("\n\n".join(sin_asteriscos(r) for r in referencias), language=None, wrap_lines=True)

    detalle = datos.get("detalle") or {}
    if detalle.get("latencia_ms") is not None:
        st.caption(f"Tiempo de respuesta: {float(detalle['latencia_ms']) / 1000:.1f} s")


def mostrar_mensaje(mensaje: dict) -> None:
    with st.chat_message(mensaje["rol"]):
        if mensaje["rol"] == "user":
            st.text(mensaje["texto"])
        elif mensaje.get("error"):
            st.error(mensaje["error"])
        else:
            mostrar_respuesta(mensaje["datos"])


# ---------------------------------------------------------------- barra lateral
salud = consultar_salud(URL_API)
fuentes = consultar_fuentes(URL_API)

with st.sidebar:
    st.header("Estado del sistema")
    if not salud["ok"]:
        st.error(f"API sin conexión ({URL_API}).")
        st.caption(salud["error"])
    else:
        s = salud["datos"]
        ollama = s.get("ollama", {})
        if s.get("estado") == "ok":
            st.success("Sistema listo")
        else:
            st.warning("Sistema degradado: puede que las preguntas fallen.")
        st.write("Ollama:", "✅ disponible" if ollama.get("disponible") else "❌ no responde")
        for clave, nombre in (("modelo_llm", "Modelo de lenguaje"), ("modelo_embeddings", "Modelo de embeddings")):
            m = ollama.get(clave) or {}
            st.write(f"{nombre}:", f"{'✅' if m.get('instalado') else '❌'} {m.get('nombre', '')}")
        indice = s.get("indice", {})
        st.metric("Fragmentos indexados", indice.get("fragmentos", 0))
    if fuentes["ok"]:
        st.metric("Fuentes validadas", len(fuentes["datos"]))
    if st.button("Actualizar estado"):
        consultar_salud.clear()
        consultar_fuentes.clear()
        st.rerun()

    st.header("Materia")
    materias = sorted({f["materia"] for f in fuentes["datos"]}) if fuentes["ok"] else []
    if not materias and salud["ok"]:
        materias = sorted(salud["datos"].get("indice", {}).get("materias", []) or [])
    opcion = st.selectbox("Buscar en", ["Todas"] + materias, format_func=lambda m: m.replace("_", " ").capitalize())
    materia = None if opcion == "Todas" else opcion

    st.header("Catálogo de fuentes")
    if not fuentes["ok"]:
        st.caption(f"No se pudo cargar el catálogo: {fuentes['error']}")
    else:
        for f in fuentes["datos"]:
            with st.expander(str(f.get("titulo", f.get("id", "fuente")))):
                st.caption(f"Materia: {f.get('materia', '')}")
                st.text(sin_asteriscos(f.get("referencia_apa", "")))

    if st.button("Borrar conversación"):
        st.session_state.mensajes = []
        st.rerun()

# ---------------------------------------------------------------- cuerpo
st.title("📚 Asistente de estudio")
st.info(
    "**Sirve para** estudiar con fuentes validadas: responde solo con ellas y te da la cita en APA. "
    "**No sirve para** redactar trabajos ni resolver ejercicios: si lo pides, te oriento sobre qué leer."
)

if "mensajes" not in st.session_state:
    st.session_state.mensajes = []

for m in st.session_state.mensajes:
    mostrar_mensaje(m)

pregunta = st.chat_input("Escribe tu pregunta sobre las fuentes…")
if pregunta:
    entrada = {"rol": "user", "texto": pregunta}
    st.session_state.mensajes.append(entrada)
    mostrar_mensaje(entrada)
    with st.chat_message("assistant"):
        with st.spinner("Buscando en las fuentes y redactando la respuesta (puede tardar 20-40 s)…"):
            resultado = preguntar_api(pregunta, materia)
        if resultado["ok"]:
            salida = {"rol": "assistant", "datos": resultado["datos"]}
        else:
            salida = {"rol": "assistant", "error": resultado["error"]}
        if salida.get("error"):
            st.error(salida["error"])
        else:
            mostrar_respuesta(salida["datos"])
    st.session_state.mensajes.append(salida)
