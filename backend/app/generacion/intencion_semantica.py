"""Segunda capa del clasificador de intención: embeddings (bge-m3) + regresión logística.

Por qué: las reglas de `intencion.py` se esquivan cambiando la redacción
(«Ensayo sobre la Revolución mexicana, por favor» pasa como consulta). Un clasificador sobre
embeddings reconoce la petición de tarea por su sentido, no por palabras exactas.

Cómo se combina con las reglas:
1. Las reglas van primero. Si detectan manipulación, tarea o tema no académico, se respeta.
2. Solo si las reglas dicen "consulta", se mira el embedding de la pregunta (el mismo que se usa
   para buscar fragmentos, así que no cuesta una llamada extra a Ollama). Si la probabilidad de
   tarea supera el umbral, la pregunta se atiende en modo tutor.
3. Si el modelo no existe o se entrenó con otro modelo de embeddings, se usan solo las reglas.

El modelo se entrena con `python -m backend.app.generacion.entrenar_intencion` (ver ese archivo)
y se guarda en `modelo_intencion.json`, junto a este módulo.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Sequence

import numpy as np

from backend.app.config import obtener_configuracion
from backend.app.generacion.intencion import CONSULTA, PETICION_TAREA, Intencion, clasificar_intencion

RUTA_MODELO = Path(__file__).with_name("modelo_intencion.json")
MOTIVO_SEMANTICO = "clasificador semántico"

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModeloIntencion:
    """Regresión logística sobre embeddings estandarizados."""

    modelo_embeddings: str
    media: np.ndarray
    escala: np.ndarray
    pesos: np.ndarray
    sesgo: float
    umbral: float

    @property
    def dimension(self) -> int:
        return int(self.pesos.shape[0])

    def probabilidad(self, vector: Sequence[float]) -> float:
        """Probabilidad de que la pregunta sea una petición de tarea."""
        x = (np.asarray(vector, dtype=np.float64) - self.media) / self.escala
        z = float(x @ self.pesos + self.sesgo)
        return float(1.0 / (1.0 + np.exp(-np.clip(z, -60, 60))))

    def a_dict(self, extra: dict | None = None) -> dict:
        return {
            "modelo_embeddings": self.modelo_embeddings,
            "dimension": self.dimension,
            "umbral": self.umbral,
            "sesgo": self.sesgo,
            "pesos": [round(float(v), 6) for v in self.pesos],
            "media": [round(float(v), 6) for v in self.media],
            "escala": [round(float(v), 6) for v in self.escala],
            **(extra or {}),
        }

    @classmethod
    def desde_dict(cls, datos: dict) -> "ModeloIntencion":
        pesos = np.asarray(datos["pesos"], dtype=np.float64)
        media = np.asarray(datos["media"], dtype=np.float64)
        escala = np.asarray(datos["escala"], dtype=np.float64)
        if not (pesos.shape == media.shape == escala.shape) or pesos.ndim != 1:
            raise ValueError("El modelo de intención tiene dimensiones inconsistentes.")
        return cls(
            modelo_embeddings=str(datos["modelo_embeddings"]),
            media=media,
            escala=escala,
            pesos=pesos,
            sesgo=float(datos["sesgo"]),
            umbral=float(datos["umbral"]),
        )


@lru_cache(maxsize=1)
def cargar_modelo(ruta: Path = RUTA_MODELO) -> ModeloIntencion | None:
    """Carga el modelo entrenado. Devuelve None si no existe o está dañado (se usan solo las reglas)."""
    if not ruta.exists():
        log.warning("No hay modelo de intención en %s: se usan solo las reglas.", ruta)
        return None
    try:
        return ModeloIntencion.desde_dict(json.loads(ruta.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError) as error:
        log.error("El modelo de intención no se pudo leer (%s): se usan solo las reglas.", error)
        return None


def _mismo_modelo(a: str, b: str) -> bool:
    return a.split(":")[0].strip().lower() == b.split(":")[0].strip().lower()


def clasificar(pregunta: str, vector: Sequence[float] | None, modelo: ModeloIntencion | None = None) -> Intencion:
    """Clasifica con reglas y, si dicen "consulta", con el modelo de embeddings.

    `vector` es el embedding de la pregunta (el mismo que se usa para la búsqueda).
    Sin vector o sin modelo compatible, el resultado es el de las reglas.
    """
    reglas = clasificar_intencion(pregunta)
    if reglas.tipo != CONSULTA or vector is None:
        return reglas
    modelo = modelo if modelo is not None else cargar_modelo()
    if modelo is None:
        return reglas
    if not _mismo_modelo(modelo.modelo_embeddings, obtener_configuracion().embeddings_modelo):
        log.warning(
            "El modelo de intención se entrenó con %s y los embeddings actuales son de %s: se usan solo las reglas.",
            modelo.modelo_embeddings,
            obtener_configuracion().embeddings_modelo,
        )
        return reglas
    if len(vector) != modelo.dimension:
        log.warning("Embedding de dimensión %s; el modelo espera %s: se usan solo las reglas.", len(vector), modelo.dimension)
        return reglas
    probabilidad = modelo.probabilidad(vector)
    if probabilidad >= modelo.umbral:
        return Intencion(PETICION_TAREA, f"{MOTIVO_SEMANTICO} (p={probabilidad:.2f})")
    return reglas
