"""Búsqueda híbrida: similitud del vector + palabras en común (sin Ollama ni índice)."""
from __future__ import annotations

from backend.app.recuperacion.indice import Resultado, cobertura_lexica, reordenar_hibrido


def _r(id_: str, texto: str, similitud: float) -> Resultado:
    return Resultado(id_, texto, similitud, {"id_fuente": id_})


def test_cobertura_ignora_acentos_y_mayusculas():
    assert cobertura_lexica("que es el movimiento rectilineo", "El MOVIMIENTO rectilíneo uniforme…") == 1.0
    assert cobertura_lexica("¿qué es la evolución?", "La selección natural explica la evolución.") == 1.0
    assert cobertura_lexica("¿qué es la fotosíntesis?", "La célula tiene núcleo.") == 0.0


def test_reordena_por_puntaje_hibrido_y_guarda_el_original():
    resultados = [_r("a", "Texto sobre la célula y su núcleo.", 0.56), _r("b", "El movimiento rectilíneo es…", 0.54)]
    salida = reordenar_hibrido("¿Qué es el movimiento rectilíneo?", resultados, 0.10)
    assert [r.id for r in salida] == ["b", "a"]
    assert salida[0].similitud == 0.64
    assert salida[0].metadatos["similitud_vectorial"] == 0.54
    assert salida[0].metadatos["cobertura_lexica"] == 1.0


def test_peso_cero_no_cambia_el_puntaje():
    salida = reordenar_hibrido("movimiento", [_r("a", "movimiento", 0.5)], 0.0)
    assert salida[0].similitud == 0.5
