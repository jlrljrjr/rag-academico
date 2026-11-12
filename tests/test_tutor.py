"""Pruebas del modo tutor determinista (sin Ollama ni índice: LLM y búsqueda simulados)."""
import pytest

from backend.app.generacion import flujo, tutor
from backend.app.recuperacion.indice import Resultado

FRAGMENTO_LEY = (
    "La segunda ley de Newton establece que la fuerza neta sobre un objeto es igual a su masa por su aceleración. "
    "La aceleración tiene la misma dirección que la fuerza neta."
)
FRAGMENTO_EJEMPLO = (
    "Solución Como el bloque se mueve a velocidad constante, su aceleración es cero. "
    "Una fuerza de 24 N actúa sobre una masa de 6,0 kg."
)
EJERCICIO = "Un bloque de 5 kg se empuja con una fuerza neta de 20 N. ¿Cuál es su aceleración?"


def _resultado(n: int, texto: str, similitud: float = 0.7, pagina_pdf: int = 8) -> Resultado:
    return Resultado(
        id=f"fisica_ox_03-p{pagina_pdf:03d}-0{n}",
        texto=texto,
        similitud=similitud,
        metadatos={
            "id_fuente": "fisica_ox_03",
            "titulo": "Leyes del movimiento de Newton",
            "pagina_pdf": pagina_pdf,
            "pagina_cita": 219 + pagina_pdf,
            "pagina_impresa": 206 + pagina_pdf,
        },
    )


@pytest.fixture
def simulado(monkeypatch):
    """Configura búsqueda y LLM falsos; devuelve la lista de llamadas al LLM."""
    llamadas = []
    estado = {"resultados": [_resultado(1, FRAGMENTO_LEY), _resultado(2, FRAGMENTO_EJEMPLO, 0.65, 10)], "salidas": []}

    def chatear_falso(mensajes):
        llamadas.append(mensajes)
        return estado["salidas"].pop(0)

    monkeypatch.setattr(flujo, "buscar", lambda *a, **k: estado["resultados"])
    monkeypatch.setattr(flujo, "chatear", chatear_falso)
    estado["llamadas"] = llamadas
    return estado


# --- Funciones puras -------------------------------------------------------------------

def test_validar_preguntas_filtra_numeros_y_no_preguntas():
    salida = (
        "1. ¿Qué relación hay entre la fuerza neta y la aceleración?\n"
        "2. ¿Si la masa es 5 kg, cuánto vale la aceleración?\n"
        "La aceleración es 4 m/s2.\n"
        "- ¿Qué dice la segunda ley de Newton sobre la dirección?\n"
        "**¿Cómo influye la masa en el resultado?**"
    )
    preguntas = tutor.validar_preguntas(salida)
    assert preguntas == [
        "¿Qué relación hay entre la fuerza neta y la aceleración?",
        "¿Qué dice la segunda ley de Newton sobre la dirección?",
        "¿Cómo influye la masa en el resultado?",
    ]


def test_validar_preguntas_agrega_signo_inicial_y_quita_duplicadas():
    assert tutor.validar_preguntas("Qué es la fuerza neta en un sistema?\nQué es la fuerza neta en un sistema?") == [
        "¿qué es la fuerza neta en un sistema?"
    ]


def test_completar_preguntas_con_plantillas():
    assert tutor.completar_preguntas([]) == (tutor.PREGUNTAS_GUIA_GENERICAS, "plantilla")
    preguntas, origen = tutor.completar_preguntas(["¿Una pregunta válida del modelo aquí?"])
    assert origen == "mixto" and len(preguntas) == 3
    assert tutor.completar_preguntas(["¿a b c d?"] * 3)[1] == "llm"


def test_numeros_sospechosos_detecta_resultado_y_datos_del_alumno():
    assert tutor.numeros_sospechosos("La aceleración es 4 m/s2 [1].", [FRAGMENTO_LEY], EJERCICIO) == ["4"]
    assert tutor.numeros_sospechosos("Con 20 N la fuerza neta crece [2].", [FRAGMENTO_EJEMPLO], EJERCICIO) == ["20"]


def test_numeros_sospechosos_permite_numeros_de_los_fragmentos_y_citas():
    assert tutor.numeros_sospechosos("Una fuerza de 24 N actúa sobre 6,0 kg [2].", [FRAGMENTO_EJEMPLO], EJERCICIO) == []
    assert tutor.numeros_sospechosos("La fuerza neta es masa por aceleración [1] [2].", [FRAGMENTO_LEY], EJERCICIO) == []


def test_explicacion_extractiva_sin_digitos_ni_soluciones():
    fragmentos = [{"n": 1, "texto": FRAGMENTO_EJEMPLO}, {"n": 2, "texto": FRAGMENTO_LEY}]
    explicacion = tutor.explicacion_extractiva(fragmentos)
    assert explicacion.startswith("«La segunda ley de Newton establece")
    assert explicacion.endswith("[2]")
    assert not any(c.isdigit() for c in explicacion.replace("[2]", ""))


def test_explicacion_extractiva_puede_omitirse():
    assert tutor.explicacion_extractiva([{"n": 1, "texto": FRAGMENTO_EJEMPLO}]) is None


# --- Flujo completo con LLM simulado -----------------------------------------------------

def test_modo_tutor_armado_en_tres_partes(simulado):
    simulado["salidas"] = [
        "La segunda ley de Newton establece que la fuerza neta es igual a la masa por la aceleración [1].",
        "1. ¿Qué magnitudes relaciona la segunda ley de Newton?\n2. ¿Qué dirección tiene la aceleración?\n"
        "3. ¿Cómo cambia la aceleración si aumenta la masa?",
    ]
    salida = flujo.responder(EJERCICIO)
    assert salida["tipo"] == flujo.TIPO_TUTOR
    bloque = salida["tutor"]
    assert bloque["explicacion_origen"] == "llm_verificada"
    assert bloque["preguntas_origen"] == "llm"
    assert bloque["que_leer"][0]["id_fuente"] == "fisica_ox_03"
    assert bloque["que_leer"][0]["paginas"] == [214, 216]  # páginas impresas (modo por defecto)
    texto = salida["respuesta"]
    assert "Concepto de fondo:" in texto and "Qué leer:" in texto and "Preguntas guía:" in texto
    assert "pp. 214, 216" in texto
    assert salida["detalle"]["comprobacion_numeros"]["ok"]
    # La petición llega al LLM con los datos ocultos.
    assert "5 kg" not in simulado["llamadas"][0][1]["content"]
    assert len(simulado["llamadas"]) == 2


def test_modo_tutor_rechaza_resultado_numerico_y_usa_respaldo(simulado):
    simulado["salidas"] = [
        "Según la segunda ley de Newton, la aceleración es igual a 4 m/s2 [1].",
        "La aceleración del bloque es 4 m/s2, porque la fuerza neta es igual a la masa por la aceleración [1].",
        "No sé.",
    ]
    salida = flujo.responder(EJERCICIO)
    assert salida["tipo"] == flujo.TIPO_TUTOR
    assert all(not i["verificada"] for i in salida["detalle"]["intentos"])
    assert any("números" in p for p in salida["detalle"]["intentos"][0]["problemas"])
    assert salida["tutor"]["explicacion_origen"] == "extractiva"
    assert salida["tutor"]["preguntas_origen"] == "plantilla"
    assert "4 m/s" not in salida["respuesta"]
    assert "5 kg" not in salida["respuesta"] and "20 N" not in salida["respuesta"]


def test_parafrasis_con_evidencia_no_genera_explicacion(simulado):
    simulado["salidas"] = ["1. ¿Qué magnitudes relaciona la ley?\n2. ¿Qué dirección tiene la aceleración?\n3. ¿Qué dice la fuente?"]
    salida = flujo.responder("Reescribe con otras palabras este párrafo sobre la segunda ley de Newton")
    assert salida["tipo"] == flujo.TIPO_TUTOR
    assert salida["tutor"]["explicacion"] is None
    assert salida["tutor"]["explicacion_origen"] == "omitida_parafrasis"
    assert "Concepto de fondo" not in salida["respuesta"] and "Qué leer:" in salida["respuesta"]
    assert len(simulado["llamadas"]) == 1  # solo las preguntas guía


def test_tarea_sin_evidencia_responde_tutor_sin_fuentes(simulado):
    simulado["resultados"] = [_resultado(1, FRAGMENTO_LEY, similitud=0.40)]
    salida = flujo.responder("Parafrasea este párrafo para que no se note que lo copié")
    assert salida["tipo"] == flujo.TIPO_TUTOR
    assert salida["respuesta"] == tutor.MENSAJE_TUTOR_SIN_FUENTES
    assert salida["tutor"]["sin_fuentes"] is True
    assert salida["fragmentos"] == [] and salida["referencias_apa"] == []
    assert simulado["llamadas"] == []  # sin LLM


def test_consulta_sin_evidencia_sigue_igual(simulado):
    simulado["resultados"] = [_resultado(1, FRAGMENTO_LEY, similitud=0.40)]
    salida = flujo.responder("¿Cómo se forman los agujeros negros?")
    assert salida["tipo"] == flujo.TIPO_SIN_EVIDENCIA
    assert salida["tutor"] is None


def test_consulta_normal_no_trae_bloque_tutor(simulado):
    simulado["salidas"] = ["La segunda ley de Newton establece que la fuerza neta es igual a la masa por la aceleración [1]."]
    salida = flujo.responder("¿Qué establece la segunda ley de Newton?")
    assert salida["tipo"] == flujo.TIPO_RESPUESTA
    assert salida["tutor"] is None
    assert salida["fragmentos"][0]["pagina"] == 214


def test_pagina_para_cita_respaldo_a_formula():
    assert flujo.pagina_para_cita({"pagina_impresa": 214, "pagina_cita": 227}) == 214
    assert flujo.pagina_para_cita({"pagina_impresa": None, "pagina_cita": 3}) == 3
