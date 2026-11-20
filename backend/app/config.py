"""Configuración central del backend.

Todas las variables se leen de config/.env (ver config/.env.example). Las rutas
relativas se resuelven contra la raíz del repositorio (carpeta Codigo/).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

RAIZ_PROYECTO = Path(__file__).resolve().parents[2]
RUTA_ENV = RAIZ_PROYECTO / "config" / ".env"


def _ruta(valor: str) -> Path:
    ruta = Path(valor)
    if not ruta.is_absolute():
        ruta = (RAIZ_PROYECTO / ruta).resolve()
    return ruta


def _entero(nombre: str, defecto: int) -> int:
    return int(os.getenv(nombre, str(defecto)))


def _flotante(nombre: str, defecto: float) -> float:
    return float(os.getenv(nombre, str(defecto)))


def _booleano(nombre: str, defecto: bool) -> bool:
    return os.getenv(nombre, "1" if defecto else "0").strip().lower() in {"1", "true", "si", "sí", "yes"}


@dataclass(frozen=True)
class Configuracion:
    ollama_url: str
    llm_modelo: str
    llm_temperatura: float
    llm_timeout: float
    llm_contexto: int
    llm_max_tokens: int
    embeddings_modelo: str
    embeddings_lote: int
    ruta_corpus: Path
    ruta_catalogo: Path
    ruta_procesados: Path
    ruta_vectorstore: Path
    coleccion: str
    tamano_fragmento: int
    traslape: int
    top_k: int
    umbral_similitud: float
    verificar_soporte: bool
    umbral_soporte: float
    max_longitud_pregunta: int
    pagina_cita_modo: str
    carpetas_ignoradas: tuple[str, ...]
    # Límites de la API (cada pregunta ocupa la GPU ~25 s): ver docs/reporte_seguridad.md, bloque E.
    concurrencia_max: int = 1
    cola_max: int = 4
    peticiones_por_minuto: int = 6
    tiempo_max_pregunta: float = 150.0
    api_docs: bool = False
    # bge-m3 en CPU: llama3.2 se queda cargado en la GPU de 4 GB y no se intercambian modelos en cada pregunta.
    embeddings_en_cpu: bool = True
    # Búsqueda híbrida (vector + palabras en común): ver docs/decisiones_tecnicas.md.
    peso_lexico: float = 0.10
    candidatos_hibridos: int = 20
    # Similitud del vector (sin bono léxico) mínima para mostrar el resumen de respaldo.
    umbral_respaldo: float = 0.58
    ollama_keep_alive: str = "30m"


@lru_cache(maxsize=1)
def obtener_configuracion() -> Configuracion:
    load_dotenv(RUTA_ENV, override=False)
    ruta_corpus = _ruta(os.getenv("RUTA_CORPUS", "../Fuentes"))
    catalogo = os.getenv("RUTA_CATALOGO", "").strip()
    return Configuracion(
        ollama_url=os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/"),
        llm_modelo=os.getenv("LLM_MODELO", "llama3.2"),
        llm_temperatura=_flotante("LLM_TEMPERATURA", 0.1),
        llm_timeout=_flotante("LLM_TIMEOUT", 180.0),
        llm_contexto=_entero("LLM_CONTEXTO", 4096),
        llm_max_tokens=max(64, _entero("LLM_MAX_TOKENS", 1024)),
        embeddings_modelo=os.getenv("EMBEDDINGS_MODELO", "bge-m3"),
        embeddings_lote=_entero("EMBEDDINGS_LOTE", 16),
        ruta_corpus=ruta_corpus,
        ruta_catalogo=_ruta(catalogo) if catalogo else ruta_corpus / "catalogo.csv",
        ruta_procesados=_ruta(os.getenv("RUTA_PROCESADOS", "./datos/procesados")),
        ruta_vectorstore=_ruta(os.getenv("RUTA_VECTORSTORE", "./datos/vectorstore")),
        coleccion=os.getenv("COLECCION", "fragmentos_corpus"),
        tamano_fragmento=_entero("TAMANO_FRAGMENTO", 800),
        traslape=_entero("TRASLAPE", 150),
        top_k=_entero("TOP_K", 4),
        umbral_similitud=_flotante("UMBRAL_SIMILITUD", 0.60),
        verificar_soporte=_booleano("VERIFICAR_SOPORTE", True),
        umbral_soporte=_flotante("UMBRAL_SOPORTE", 0.35),
        max_longitud_pregunta=_entero("MAX_LONGITUD_PREGUNTA", 500),
        pagina_cita_modo=os.getenv("PAGINA_CITA_MODO", "impresa").strip().lower(),
        carpetas_ignoradas=tuple(
            c.strip() for c in os.getenv("CARPETAS_IGNORADAS", "_libros_completos").split(",") if c.strip()
        ),
        concurrencia_max=max(1, _entero("CONCURRENCIA_MAX", 1)),
        cola_max=max(0, _entero("COLA_MAX", 4)),
        peticiones_por_minuto=max(0, _entero("PETICIONES_POR_MINUTO", 6)),
        tiempo_max_pregunta=max(0.0, _flotante("TIEMPO_MAX_PREGUNTA", 150.0)),
        api_docs=_booleano("API_DOCS", False),
        embeddings_en_cpu=_booleano("EMBEDDINGS_EN_CPU", True),
        peso_lexico=max(0.0, _flotante("PESO_LEXICO", 0.10)),
        candidatos_hibridos=max(1, _entero("CANDIDATOS_HIBRIDOS", 20)),
        umbral_respaldo=_flotante("UMBRAL_RESPALDO", 0.58),
        ollama_keep_alive=os.getenv("OLLAMA_KEEP_ALIVE", "30m").strip() or "30m",
    )
