"""API HTTP del asistente.

Arranque (desde Codigo/):
    uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, field_validator

from backend.app.citacion_apa.apa import referencia_apa
from backend.app.config import obtener_configuracion
from backend.app.generacion.flujo import responder
from backend.app.generacion.intencion import limpiar_invisibles
from backend.app.ingesta.catalogo import CatalogoInvalido, catalogo_por_id
from backend.app.ingesta.pipeline import NOMBRE_RESUMEN
from backend.app.ollama_cliente import OllamaNoDisponible, estado_ollama
from backend.app.recuperacion.indice import contar_fragmentos, materias_indexadas

logging.basicConfig(level=logging.INFO)
registro = logging.getLogger(__name__)
CONFIG = obtener_configuracion()

app = FastAPI(
    title="RAG académico",
    description="Asistente de estudio que responde solo con el corpus validado y cita en APA 7.",
    version="0.1.0",
    # Documentación interactiva apagada por defecto; API_DOCS=1 la enciende (solo para desarrollo local).
    docs_url="/docs" if CONFIG.api_docs else None,
    redoc_url="/redoc" if CONFIG.api_docs else None,
    openapi_url="/openapi.json" if CONFIG.api_docs else None,
)


class Limitador:
    """Límite simple en memoria para /preguntar (cada pregunta ocupa la GPU ~25 s).

    - Concurrencia: como mucho CONCURRENCIA_MAX preguntas generándose a la vez y COLA_MAX esperando;
      si la cola está llena se responde 429 en vez de acumular hilos.
    - Tasa: como mucho PETICIONES_POR_MINUTO por cliente (IP) en una ventana deslizante de 60 s
      (0 = sin límite). Pensado para un solo proceso uvicorn; con varios procesos haría falta algo compartido.
    - Tiempo: si una pregunta (espera en cola + generación) pasa de TIEMPO_MAX_PREGUNTA segundos se responde 504.
      Si ya estaba generando, el hilo no se puede interrumpir: termina en segundo plano y sigue ocupando su
      lugar hasta acabar, para no pasar de CONCURRENCIA_MAX llamadas reales a Ollama. Si aún esperaba turno,
      se cancela y libera su lugar en la cola.
    """

    def __init__(self, concurrencia: int, cola: int, por_minuto: int, tiempo_max: float = 0.0) -> None:
        self.concurrencia, self.cola, self.por_minuto, self.tiempo_max = concurrencia, cola, por_minuto, tiempo_max
        self.reiniciar()

    def reiniciar(self) -> None:
        self._semaforo = asyncio.Semaphore(self.concurrencia)
        self._ocupados = 0
        self._historial: dict[str, deque] = {}

    def permitir_tasa(self, cliente: str) -> float | None:
        """None si se permite; si no, segundos a esperar."""
        if self.por_minuto <= 0:
            return None
        ahora = time.monotonic()
        marcas = self._historial.setdefault(cliente, deque())
        while marcas and ahora - marcas[0] >= 60:
            marcas.popleft()
        if len(marcas) >= self.por_minuto:
            return max(1.0, 60 - (ahora - marcas[0]))
        marcas.append(ahora)
        if len(self._historial) > 10_000:  # no crecer sin límite con muchos clientes distintos
            self._historial = {k: v for k, v in self._historial.items() if v and ahora - v[-1] < 60}
        return None

    async def ejecutar(self, funcion, *argumentos):
        if self._ocupados >= self.concurrencia + self.cola:
            raise HTTPException(429, "El asistente está ocupado con otras preguntas. Intenta de nuevo en un minuto.",
                                headers={"Retry-After": "30"})
        self._ocupados += 1
        empezo = asyncio.Event()
        tarea = asyncio.ensure_future(self._correr(empezo, funcion, argumentos))
        # Si la tarea termina después del 504, su excepción se consume aquí (no queda "never retrieved").
        tarea.add_done_callback(lambda t: t.cancelled() or t.exception())
        if self.tiempo_max <= 0:
            return await tarea
        try:
            return await asyncio.wait_for(asyncio.shield(tarea), self.tiempo_max)
        except TimeoutError:
            if not empezo.is_set():
                tarea.cancel()  # seguía en la cola: no tiene caso generarla después
            registro.warning("Pregunta cancelada por tiempo (%.0f s)", self.tiempo_max)
            raise HTTPException(504, "La pregunta tardó demasiado en responderse. Intenta de nuevo en un momento.") from None

    async def _correr(self, empezo: asyncio.Event, funcion, argumentos):
        try:
            async with self._semaforo:
                empezo.set()
                return await run_in_threadpool(funcion, *argumentos)
        finally:
            self._ocupados -= 1


LIMITADOR = Limitador(CONFIG.concurrencia_max, CONFIG.cola_max, CONFIG.peticiones_por_minuto, CONFIG.tiempo_max_pregunta)


class Pregunta(BaseModel):
    pregunta: str = Field(..., min_length=3, max_length=CONFIG.max_longitud_pregunta)
    materia: str | None = Field(default=None, max_length=50)
    tema: str | None = Field(default=None, max_length=50)
    # Solo cuando el alumno pulsa "Pregunta de seguimiento": la pregunta anterior da el contexto.
    pregunta_anterior: str | None = Field(default=None, max_length=CONFIG.max_longitud_pregunta)

    @field_validator("pregunta_anterior")
    @classmethod
    def _anterior_limpia(cls, valor: str | None) -> str | None:
        if not valor:
            return None
        valor = re.sub(r"[ \t]+", " ", limpiar_invisibles(valor)).strip()
        return valor if len(re.findall(r"\w", valor)) >= 3 else None

    @field_validator("pregunta")
    @classmethod
    def _sin_vacios(cls, valor: str) -> str:
        # Caracteres de control y de formato (ancho cero, bidi) fuera: no aportan nada a una pregunta y
        # sirven para esquivar el clasificador ("Es​cribe un en​sayo").
        valor = re.sub(r"[ \t]+", " ", limpiar_invisibles(valor)).strip()
        if len(re.findall(r"\w", valor)) < 3:
            raise ValueError("La pregunta está vacía o es demasiado corta.")
        return valor

    @field_validator("materia")
    @classmethod
    def _materia_normalizada(cls, valor: str | None) -> str | None:
        return valor.strip().lower() or None if valor else None

    @field_validator("tema")
    @classmethod
    def _tema_normalizado(cls, valor: str | None) -> str | None:
        return valor.strip().lower() or None if valor else None


class FragmentoSalida(BaseModel):
    n: int
    texto: str
    id_fuente: str
    titulo: str
    pagina: int | str | None  # str con prefijo de revista (p. ej. "S4")
    pagina_pdf: int | None = None
    similitud: float
    cita_apa: str


class LecturaSalida(BaseModel):
    id_fuente: str
    titulo: str
    paginas: list[int | str]
    cita_apa: str


class TutorSalida(BaseModel):
    """Partes del modo tutor por separado (la versión armada va en `respuesta`)."""

    sin_fuentes: bool
    explicacion: str | None = None
    explicacion_origen: str  # llm_verificada | extractiva | omitida | omitida_por_numeros | omitida_parafrasis
    que_leer: list[LecturaSalida] = []
    preguntas_guia: list[str] = []
    preguntas_origen: str | None = None  # llm | mixto | plantilla
    ejemplos_resueltos: list[str] = []


class RespuestaSalida(BaseModel):
    tipo: str
    respuesta: str
    fragmentos: list[FragmentoSalida]
    referencias_apa: list[str]
    detalle: dict
    tutor: TutorSalida | None = None  # solo con tipo == "modo_tutor"


MENSAJE_SIN_CATALOGO = (
    "No se encontró el catálogo de fuentes (catalogo.csv). Copia la carpeta Fuentes junto al repositorio "
    "o revisa RUTA_CORPUS / RUTA_CATALOGO en config/.env."
)


MENSAJE_CATALOGO_INVALIDO = (
    "El catálogo de fuentes (catalogo.csv) es inválido o no se puede leer. Revisa el archivo; "
    "el detalle está en el log del servidor."
)
ERRORES_CATALOGO = (FileNotFoundError, PermissionError, UnicodeDecodeError, CatalogoInvalido)


def _error_catalogo(error: Exception) -> HTTPException:
    """503 para un fallo de catálogo; el detalle va al log, no a la respuesta."""
    if isinstance(error, FileNotFoundError):
        registro.warning("Catálogo no encontrado: %s", CONFIG.ruta_catalogo)
        return HTTPException(503, MENSAJE_SIN_CATALOGO)
    registro.error("Catálogo inválido o ilegible (%s): %s", CONFIG.ruta_catalogo, error)
    return HTTPException(503, MENSAJE_CATALOGO_INVALIDO)


def _catalogo() -> list[dict[str, str]]:
    """Filas del catálogo validado; si falta o es inválido, un 503 con mensaje claro (no un error 500)."""
    try:
        return list(catalogo_por_id(str(CONFIG.ruta_catalogo)).values())
    except ERRORES_CATALOGO as error:
        raise _error_catalogo(error) from error


def _materias_catalogo() -> set[str]:
    return {fila["materia"] for fila in _catalogo()}


@app.post("/preguntar", response_model=RespuestaSalida)
async def preguntar(cuerpo: Pregunta, solicitud: Request) -> dict:
    materias = _materias_catalogo()  # siempre: sin catálogo válido no se puede armar ninguna cita
    if cuerpo.materia and cuerpo.materia not in materias:
        # No se repite el valor recibido en el mensaje (solo las opciones válidas).
        raise HTTPException(422, f"Materia desconocida. Opciones: {sorted(materias)}")
    if cuerpo.tema:
        temas = {f["topico"] for f in _catalogo() if not cuerpo.materia or f["materia"] == cuerpo.materia}
        if cuerpo.tema not in temas:
            raise HTTPException(422, f"Tema desconocido para esa materia. Opciones: {sorted(temas)}")
    if contar_fragmentos() == 0:
        raise HTTPException(503, "El índice está vacío. Ejecuta la ingesta y la indexación primero.")
    cliente = solicitud.client.host if solicitud.client else "desconocido"
    espera = LIMITADOR.permitir_tasa(cliente)
    if espera is not None:
        raise HTTPException(429, f"Demasiadas preguntas seguidas. Intenta de nuevo en {espera:.0f} s.",
                            headers={"Retry-After": str(round(espera))})
    try:
        return await LIMITADOR.ejecutar(
            responder, cuerpo.pregunta, cuerpo.materia, cuerpo.tema, cuerpo.pregunta_anterior
        )
    except OllamaNoDisponible as error:
        # El detalle (URL, tipo de error) va al log del servidor, no al cliente.
        registro.warning("Ollama no disponible: %s", error)
        raise HTTPException(503, "Ollama no está disponible. Revisa que `ollama serve` esté corriendo.") from error
    except ERRORES_CATALOGO as error:
        # Respaldo: el catálogo cambió o se dañó entre la validación y el armado de citas.
        raise _error_catalogo(error) from error


def _desfases_impresos() -> dict[str, int]:
    """Desfases detectados en la ingesta (solo se usan con PAGINA_CITA_MODO=impresa)."""
    ruta = CONFIG.ruta_procesados / NOMBRE_RESUMEN
    if CONFIG.pagina_cita_modo != "impresa" or not ruta.is_file():
        return {}
    try:
        detalle = json.loads(ruta.read_text(encoding="utf-8")).get("detalle", [])
        return {d["id_fuente"]: d["desfase_pagina_impresa"] for d in detalle if d.get("desfase_pagina_impresa") is not None}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        registro.warning("No se pudo leer %s (se ignoran los desfases): %s", ruta, error)
        return {}


@app.get("/fuentes")
def fuentes() -> list[dict]:
    salida = []
    desfases = _desfases_impresos()
    for fila in _catalogo():
        salida.append(
            {
                "id": fila["id"],
                "materia": fila["materia"],
                "topico": fila["topico"],
                "titulo": fila["titulo"],
                "tipo": fila["tipo"],
                "anio": fila["anio"],
                "licencia": fila["licencia"],
                "referencia_apa": referencia_apa(fila, desfases.get(fila["id"])),
            }
        )
    return salida


@app.get("/salud")
def salud() -> dict:
    ollama = estado_ollama()
    fragmentos = contar_fragmentos()
    try:
        catalogo = {"ok": True, "fuentes": len(catalogo_por_id(str(CONFIG.ruta_catalogo)))}
    except FileNotFoundError:
        catalogo = {"ok": False, "motivo": "no encontrado"}
    except ERRORES_CATALOGO as error:
        registro.error("Catálogo inválido o ilegible (%s): %s", CONFIG.ruta_catalogo, error)
        catalogo = {"ok": False, "motivo": "invalido"}
    listo = (
        ollama.get("disponible", False)
        and ollama["modelo_llm"]["instalado"]
        and ollama["modelo_embeddings"]["instalado"]
        and fragmentos > 0
        and catalogo["ok"]
    )
    return {
        "estado": "ok" if listo else "degradado",
        "catalogo": catalogo,
        "ollama": ollama,
        "indice": {
            "coleccion": CONFIG.coleccion,
            "fragmentos": fragmentos,
            "materias": materias_indexadas(),
        },
        "umbral_similitud": CONFIG.umbral_similitud,
        "top_k": CONFIG.top_k,
    }
