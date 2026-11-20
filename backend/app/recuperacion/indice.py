"""Índice vectorial persistente (ChromaDB, distancia coseno) y búsqueda top-k.

La similitud que se expone es la similitud coseno: similitud = 1 - distancia.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache

import chromadb

from backend.app.config import obtener_configuracion
from backend.app.generacion.verificador import raices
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
    k = top_k or config.top_k
    respuesta = coleccion.query(
        query_embeddings=[vector],
        # Búsqueda híbrida: se traen más candidatos por vector y se reordenan sumando las palabras en común.
        n_results=max(k, config.candidatos_hibridos) if config.peso_lexico else k,
        where=filtro,
        include=["documents", "metadatas", "distances"],
    )
    resultados = []
    for id_, texto, meta, distancia in zip(
        respuesta["ids"][0], respuesta["documents"][0], respuesta["metadatas"][0], respuesta["distances"][0]
    ):
        meta = {k: (None if v == -1 else v) for k, v in meta.items()}
        resultados.append(Resultado(id_, texto, round(1.0 - float(distancia), 4), meta))
    if config.peso_lexico:
        resultados = reordenar_hibrido(pregunta, resultados, config.peso_lexico)[:k]
    return (resultados, vector) if devolver_vector else resultados


@lru_cache(maxsize=1)
def _frecuencias_corpus() -> tuple[int, dict[str, int]]:
    """En cuántos fragmentos aparece cada raíz (para el IDF). Vacío si no hay fragmentos procesados."""
    config = obtener_configuracion()
    ruta = config.ruta_procesados / "fragmentos.jsonl"
    total, frecuencias = 0, {}
    if ruta.is_file():
        with ruta.open(encoding="utf-8") as archivo:
            for linea in archivo:
                if linea.strip():
                    total += 1
                    for raiz in raices(json.loads(linea).get("texto", "")):
                        frecuencias[raiz] = frecuencias.get(raiz, 0) + 1
    return total, frecuencias


def _idf(raiz: str) -> float:
    total, frecuencias = _frecuencias_corpus()
    if not total:
        return 1.0
    return math.log((total + 1) / (frecuencias.get(raiz, 0) + 1)) + 1.0


def cobertura_lexica(pregunta: str, texto: str) -> float:
    """Parte de las palabras de contenido de la pregunta que aparecen en el texto, ponderada por IDF.

    Sin acentos ni mayúsculas y por raíz de 5 letras, así que "evolucion" encuentra "evolución" y
    "rectilineo" encuentra "rectilíneo". Las palabras raras pesan más: en "¿cómo funciona una red
    neuronal?", "funciona" aparece en todo el corpus y "neuronal" en ningún fragmento, así que
    encontrar solo "funciona" casi no suma.
    """
    claves = raices(pregunta)
    if not claves:
        return 0.0
    pesos = {c: _idf(c) for c in claves}
    presentes = claves & raices(texto)
    return sum(pesos[c] for c in presentes) / sum(pesos.values())


def reordenar_hibrido(pregunta: str, resultados: list[Resultado], peso: float) -> list[Resultado]:
    """Puntaje híbrido = similitud del vector + peso × cobertura léxica.

    El vector entiende el sentido pero da poco a preguntas cortas de definición ("¿qué es el movimiento
    rectilíneo?" ≈ 0.54 contra el capítulo que lleva ese nombre); las palabras en común lo compensan.
    Se guarda la similitud del vector en metadatos["similitud_vectorial"].
    """
    salida = []
    for r in resultados:
        cobertura = cobertura_lexica(pregunta, r.texto)
        meta = dict(r.metadatos, similitud_vectorial=r.similitud, cobertura_lexica=round(cobertura, 3))
        salida.append(Resultado(r.id, r.texto, round(r.similitud + peso * cobertura, 4), meta))
    return sorted(salida, key=lambda r: r.similitud, reverse=True)


def materias_indexadas() -> list[str]:
    try:
        metas = obtener_coleccion().get(include=["metadatas"])["metadatas"]
    except Exception:
        return []
    return sorted({m["materia"] for m in metas})
