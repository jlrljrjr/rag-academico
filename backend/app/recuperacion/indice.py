"""Índice vectorial persistente (ChromaDB, distancia coseno) y búsqueda top-k.

La similitud que se expone es la similitud coseno: similitud = 1 - distancia.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import chromadb

from backend.app.config import obtener_configuracion
from backend.app.ollama_cliente import embeber

CAMPOS_METADATOS = ("id_fuente", "materia", "topico", "titulo", "pagina_pdf", "pagina_cita", "pagina_impresa")


@dataclass
class Resultado:
    id: str
    texto: str
    similitud: float
    metadatos: dict


@lru_cache(maxsize=1)
def _cliente() -> chromadb.ClientAPI:
    config = obtener_configuracion()
    config.ruta_vectorstore.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(config.ruta_vectorstore))


def obtener_coleccion(crear: bool = False):
    config = obtener_configuracion()
    if crear:
        return _cliente().get_or_create_collection(
            config.coleccion, configuration={"hnsw": {"space": "cosine"}}, embedding_function=None
        )
    return _cliente().get_collection(config.coleccion, embedding_function=None)


def borrar_coleccion() -> None:
    config = obtener_configuracion()
    if config.coleccion in [c.name for c in _cliente().list_collections()]:
        _cliente().delete_collection(config.coleccion)


def contar_fragmentos() -> int:
    try:
        return obtener_coleccion().count()
    except Exception:  # colección inexistente
        return 0


def metadatos_para_indice(fragmento: dict) -> dict:
    """Chroma no admite None en metadatos: se usa -1 como 'sin dato'."""
    return {c: (fragmento.get(c) if fragmento.get(c) is not None else -1) for c in CAMPOS_METADATOS}


def buscar(
    pregunta: str,
    top_k: int | None = None,
    materia: str | None = None,
    devolver_vector: bool = False,
    tema: str | None = None,
) -> list[Resultado] | tuple[list[Resultado], list[float]]:
    """Recupera los top-k fragmentos más parecidos a la pregunta (similitud coseno).

    Con `devolver_vector=True` devuelve también el embedding de la pregunta, para que el
    clasificador de intención lo reutilice sin pedirlo otra vez a Ollama.
    """
    config = obtener_configuracion()
    coleccion = obtener_coleccion()
    vector = embeber([pregunta])[0]
    condiciones = [{"materia": materia}] if materia else []
    if tema:
        condiciones.append({"topico": tema})  # el tema viene de la columna "topico" del catálogo
    filtro = condiciones[0] if len(condiciones) == 1 else ({"$and": condiciones} if condiciones else None)
    respuesta = coleccion.query(
        query_embeddings=[vector],
        n_results=top_k or config.top_k,
        where=filtro,
        include=["documents", "metadatas", "distances"],
    )
    resultados = []
    for id_, texto, meta, distancia in zip(
        respuesta["ids"][0], respuesta["documents"][0], respuesta["metadatas"][0], respuesta["distances"][0]
    ):
        meta = {k: (None if v == -1 else v) for k, v in meta.items()}
        resultados.append(Resultado(id_, texto, round(1.0 - float(distancia), 4), meta))
    return (resultados, vector) if devolver_vector else resultados


def materias_indexadas() -> list[str]:
    try:
        metas = obtener_coleccion().get(include=["metadatas"])["metadatas"]
    except Exception:
        return []
    return sorted({m["materia"] for m in metas})
