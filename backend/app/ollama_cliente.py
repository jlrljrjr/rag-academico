"""Cliente mínimo para la API HTTP de Ollama (embeddings y chat).

Endpoints verificados con Ollama 0.33:
- POST /api/embed  {model, input: [..]} → {embeddings: [[..]]}
- POST /api/chat   {model, messages, stream: false, options} → {message: {content}}
- GET  /api/tags   → {models: [{name, ..}]}
"""
from __future__ import annotations

import httpx

from backend.app.config import obtener_configuracion


class OllamaNoDisponible(RuntimeError):
    """Ollama no responde o el modelo pedido no está disponible."""


def _url(ruta: str) -> str:
    return f"{obtener_configuracion().ollama_url}{ruta}"


def _post(ruta: str, cuerpo: dict, timeout: float) -> dict:
    try:
        # Conexión corta (si Ollama no está, se sabe en 5 s); lectura hasta LLM_TIMEOUT.
        respuesta = httpx.post(_url(ruta), json=cuerpo, timeout=httpx.Timeout(timeout, connect=5.0))
    except httpx.HTTPError as error:
        raise OllamaNoDisponible(
            f"No se pudo conectar con Ollama en {obtener_configuracion().ollama_url} "
            f"({type(error).__name__}). ¿Está corriendo `ollama serve`?"
        ) from error
    if respuesta.status_code != 200:
        raise OllamaNoDisponible(f"Ollama respondió {respuesta.status_code} en {ruta}: {respuesta.text[:200]}")
    return respuesta.json()


def embeber(textos: list[str], en_cpu: bool | None = None) -> list[list[float]]:
    """Embeddings normalizados (bge-m3 vía Ollama) para una lista de textos.

    Por defecto (EMBEDDINGS_EN_CPU=1) bge-m3 corre en CPU: en una GPU de 4 GB no caben los dos modelos y
    Ollama descargaba llama3.2 en cada pregunta (unos 20 s de carga). El indexado pasa en_cpu=False.
    """
    config = obtener_configuracion()
    cpu = config.embeddings_en_cpu if en_cpu is None else en_cpu
    cuerpo = {"model": config.embeddings_modelo, "input": textos, "keep_alive": config.ollama_keep_alive}
    if cpu:
        cuerpo["options"] = {"num_gpu": 0}
    datos = _post("/api/embed", cuerpo, config.llm_timeout)
    embeddings = datos.get("embeddings")
    if not embeddings or len(embeddings) != len(textos):
        raise OllamaNoDisponible("Ollama devolvió una respuesta de embeddings inesperada.")
    return embeddings


def chatear(mensajes: list[dict], temperatura: float | None = None) -> str:
    config = obtener_configuracion()
    cuerpo = {
        "model": config.llm_modelo,
        "messages": mensajes,
        "stream": False,
        "keep_alive": config.ollama_keep_alive,
        "options": {
            "temperature": config.llm_temperatura if temperatura is None else temperatura,
            "num_ctx": config.llm_contexto,
            # Tope de tokens: con context-shift el modelo puede repetir sin fin (cr19 tardó 28 min).
            "num_predict": config.llm_max_tokens,
            "seed": 7,
        },
    }
    datos = _post("/api/chat", cuerpo, config.llm_timeout)
    return (datos.get("message") or {}).get("content", "").strip()


def estado_ollama() -> dict:
    """Estado de Ollama y presencia de los modelos configurados (para /salud)."""
    config = obtener_configuracion()
    try:
        respuesta = httpx.get(_url("/api/tags"), timeout=5)
        respuesta.raise_for_status()
        nombres = {m["name"].split(":")[0] for m in respuesta.json().get("models", [])}
    except (httpx.HTTPError, ValueError) as error:
        return {"disponible": False, "error": f"{type(error).__name__}: no responde en {config.ollama_url}"}
    return {
        "disponible": True,
        "url": config.ollama_url,
        "modelo_llm": {"nombre": config.llm_modelo, "instalado": config.llm_modelo.split(":")[0] in nombres},
        "modelo_embeddings": {
            "nombre": config.embeddings_modelo,
            "instalado": config.embeddings_modelo.split(":")[0] in nombres,
        },
    }
