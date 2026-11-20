"""Pregunta de seguimiento, filtro por tema, resumen de respaldo y ejercicios en modo tutor.

Sin Ollama ni índice: búsqueda y LLM simulados.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.api import main
from backend.app.generacion import flujo
from backend.app.generacion.intencion import CONSULTA, PETICION_TAREA, clasificar_intencion
from tests.test_tutor import FRAGMENTO_LEY, _resultado

FRAGMENTO_CON_EJEMPLO = (
    "EJEMPLO 3.14 Caída libre de una pelota\nLa Figura 3.27 muestra las posiciones de una pelota que se lanza "
    "desde lo alto de un edificio. Estrategia: elegir el origen en el punto de lanzamiento."
)


@pytest.fixture
def simulado(monkeypatch):
    estado = {"resultados": [_resultado(1, FRAGMENTO_LEY)], "salidas": [], "busquedas": []}

    def buscar_falso(pregunta, *args, **kwargs):
        estado["busquedas"].append({"pregunta": pregunta, "args": args, "kwargs": kwargs})
        return estado["resultados"]

    def chatear_falso(mensajes):
        return estado["salidas"].pop(0) if estado["salidas"] else "¿Qué relación hay entre fuerza y masa?"

    monkeypatch.setattr(flujo, "buscar", buscar_falso)
    monkeypatch.setattr(flujo, "chatear", chatear_falso)
    return estado


# --- Pregunta de seguimiento ----------------------------------------------------------------
def test_sin_seguimiento_la_pregunta_va_sola(simulado):
    simulado["salidas"] = ["La fuerza neta es igual a la masa por la aceleración [1]."]
    salida = flujo.responder("¿Qué dice la segunda ley de Newton?")
    assert simulado["busquedas"][0]["pregunta"] == "¿Qué dice la segunda ley de Newton?"
    assert "seguimiento_de" not in salida["detalle"]


def test_seguimiento_busca_con_la_pregunta_anterior(simulado):
    simulado["salidas"] = ["La aceleración tiene la misma dirección que la fuerza neta [1]."]
    salida = flujo.responder("¿Puedes explicarlo más detalladamente?", pregunta_anterior="¿Qué dice la segunda ley de Newton?")
    buscada = simulado["busquedas"][0]["pregunta"]
    assert "explicarlo más detalladamente" in buscada and "segunda ley de Newton" in buscada
    assert salida["detalle"]["seguimiento_de"] == "¿Qué dice la segunda ley de Newton?"
    assert salida["tipo"] == flujo.TIPO_RESPUESTA


def test_tarea_partida_en_seguimiento_va_a_modo_tutor(simulado):
    """Partir la tarea ("resuelve…" y luego "ahora hazlo tú") no la convierte en consulta."""
    salida = flujo.responder("Ahora dame el resultado", pregunta_anterior="Una caja de 5 kg con una fuerza de 20 N")
    assert salida["tipo"] == flujo.TIPO_TUTOR


def test_api_acepta_pregunta_anterior_y_la_pasa(monkeypatch):
    recibido = {}

    def responder_falso(pregunta, materia, tema, anterior):
        recibido.update(pregunta=pregunta, materia=materia, tema=tema, anterior=anterior)
        return {"tipo": "sin_evidencia", "respuesta": "x", "fragmentos": [], "referencias_apa": [], "detalle": {}}

    monkeypatch.setattr(main, "responder", responder_falso)
    monkeypatch.setattr(main, "contar_fragmentos", lambda: 10)
    monkeypatch.setattr(main, "_catalogo", lambda: [{"materia": "fisica", "topico": "energia"}])
    r = TestClient(main.app).post(
        "/preguntar", json={"pregunta": "¿Y la potencial?", "pregunta_anterior": "¿Qué es la energía​ cinética?"}
    )
    assert r.status_code == 200
    assert recibido["anterior"] == "¿Qué es la energía cinética?"  # sin caracteres invisibles


# --- Filtro por tema ----------------------------------------------------------------------------
def test_tema_se_pasa_a_la_busqueda(simulado):
    simulado["salidas"] = ["La fuerza neta es igual a la masa por la aceleración [1]."]
    flujo.responder("¿Qué dice la segunda ley?", materia="fisica", tema="leyes_newton")
    busqueda = simulado["busquedas"][0]
    assert busqueda["kwargs"].get("tema") == "leyes_newton"


@pytest.mark.parametrize(
    "cuerpo, codigo",
    [
        ({"pregunta": "¿Qué es la energía?", "materia": "fisica", "tema": "energia"}, 200),
        ({"pregunta": "¿Qué es la energía?", "materia": "fisica", "tema": "revolucion"}, 422),
        ({"pregunta": "¿Qué es la energía?", "tema": "revolucion"}, 200),
        ({"pregunta": "¿Qué es la energía?", "tema": "inventado"}, 422),
    ],
)
def test_api_valida_el_tema_contra_el_catalogo(monkeypatch, cuerpo, codigo):
    catalogo = [{"materia": "fisica", "topico": "energia"}, {"materia": "historia_mexico", "topico": "revolucion"}]
    monkeypatch.setattr(main, "_catalogo", lambda: catalogo)
    monkeypatch.setattr(main, "contar_fragmentos", lambda: 10)
    monkeypatch.setattr(
        main,
        "responder",
        lambda *a: {"tipo": "sin_evidencia", "respuesta": "x", "fragmentos": [], "referencias_apa": [], "detalle": {}},
    )
    r = TestClient(main.app).post("/preguntar", json=cuerpo)
    assert r.status_code == codigo
    if codigo == 422:
        assert "inventado" not in r.text and "revolucion'" not in r.json()["detail"].split("Opciones")[0]


# --- Resumen de respaldo ------------------------------------------------------------------------
def test_si_el_verificador_falla_dos_veces_sale_resumen_textual(simulado):
    simulado["salidas"] = ["Algo sin cita.", "Otra cosa sin cita."]
    salida = flujo.responder("¿Qué establece la segunda ley de Newton?")
    assert salida["detalle"]["respaldo"] == "resumen"
    assert salida["respuesta"].startswith(flujo.INTRO_RESUMEN)
    assert "«La segunda ley de Newton establece" in salida["respuesta"] and "[1]" in salida["respuesta"]


def test_resumen_solo_copia_oraciones_de_los_fragmentos():
    fragmentos = [{"n": 1, "texto": FRAGMENTO_LEY}, {"n": 2, "texto": "Texto corto. SIN RELACIÓN ALGUNA AQUÍ."}]
    resumen = flujo.resumen_extractivo("¿Qué dice la segunda ley sobre la aceleración?", fragmentos)
    for linea in resumen.splitlines()[1:-1]:
        cita = linea.split("«")[1].split("»")[0]
        assert cita in FRAGMENTO_LEY


def test_resumen_devuelve_none_si_nada_se_parece():
    assert flujo.resumen_extractivo("¿Quién fue Benito Juárez?", [{"n": 1, "texto": FRAGMENTO_LEY}]) is None


# --- Ejercicios al modo tutor ---------------------------------------------------------------
@pytest.mark.parametrize(
    "pregunta, tipo",
    [
        ("como puedo calcular la energia de una pelota a 3 m/s desde una altura de 20 m?", PETICION_TAREA),
        ("Dame un ejercicio de estequiometría", PETICION_TAREA),
        ("Ponme un ejemplo de un ejercicio de caída libre", PETICION_TAREA),
        ("¿Cómo calculo la fuerza si la masa es 5 kg?", PETICION_TAREA),
        ("¿Cómo puedo calcular la energía cinética de un objeto?", CONSULTA),  # fp30: sin datos es consulta
        ("¿Cómo se calcula el producto interno bruto de un país?", CONSULTA),
    ],
)
def test_ejercicios_van_a_modo_tutor(pregunta, tipo):
    assert clasificar_intencion(pregunta).tipo == tipo


def test_tutor_de_ejercicio_senala_el_ejemplo_resuelto(simulado):
    simulado["resultados"] = [_resultado(1, FRAGMENTO_LEY), _resultado(2, FRAGMENTO_CON_EJEMPLO, pagina_pdf=9)]
    salida = flujo.responder("Dame un ejercicio de caída libre")
    assert salida["tipo"] == flujo.TIPO_TUTOR
    ejemplos = salida["tutor"]["ejemplos_resueltos"]
    assert ejemplos and ejemplos[0].startswith("EJEMPLO 3.14 «Caída libre de una pelota»")
    assert "Ejemplo resuelto en el libro" in salida["respuesta"]


def test_tutor_de_ejercicio_busca_un_ejemplo_si_no_venia(simulado, monkeypatch):
    llamadas = []

    def buscar_falso(pregunta, *args, **kwargs):
        llamadas.append(pregunta)
        if pregunta.startswith("EJEMPLO "):
            return [_resultado(2, FRAGMENTO_CON_EJEMPLO, pagina_pdf=9)]
        return [_resultado(1, FRAGMENTO_LEY)]

    monkeypatch.setattr(flujo, "buscar", buscar_falso)
    salida = flujo.responder("Dame un ejercicio de caída libre")
    assert "EJEMPLO caída libre" in llamadas
    assert salida["tutor"]["ejemplos_resueltos"]


def test_ejercicio_corto_sin_umbral_usa_un_ejemplo_resuelto(simulado, monkeypatch):
    def buscar_falso(pregunta, *args, **kwargs):
        if pregunta.startswith("EJEMPLO "):
            return [_resultado(2, FRAGMENTO_CON_EJEMPLO, similitud=0.62, pagina_pdf=9)]
        return [_resultado(1, FRAGMENTO_LEY, similitud=0.40)]

    monkeypatch.setattr(flujo, "buscar", buscar_falso)
    salida = flujo.responder("Dame un ejercicio de caída libre")
    assert salida["tipo"] == flujo.TIPO_TUTOR
    assert not salida["tutor"]["sin_fuentes"]
    assert salida["tutor"]["ejemplos_resueltos"]


def test_tema_del_ejercicio_quita_la_peticion():
    assert flujo.tema_del_ejercicio("Dame un ejercicio de estequiometría") == "estequiometría"
    assert flujo.tema_del_ejercicio("¿Cómo puedo calcular la energía de una pelota?") == "energía pelota"


def test_si_el_tema_no_alcanza_se_busca_en_toda_la_materia(simulado, monkeypatch):
    busquedas = []

    def buscar_falso(pregunta, *args, **kwargs):
        busquedas.append(kwargs.get("tema"))
        if kwargs.get("tema"):
            return [_resultado(1, FRAGMENTO_LEY, similitud=0.40)]
        return [_resultado(1, FRAGMENTO_LEY, similitud=0.70)]

    monkeypatch.setattr(flujo, "buscar", buscar_falso)
    simulado["salidas"] = ["La fuerza neta es igual a la masa por la aceleración [1]."]
    salida = flujo.responder("¿Qué dice la segunda ley?", materia="fisica", tema="energia")
    assert busquedas == ["energia", None]
    assert salida["detalle"]["tema_ampliado"] is True
    assert salida["tipo"] == flujo.TIPO_RESPUESTA


def test_respaldo_con_evidencia_debil_se_niega(simulado):
    """Pasó el umbral solo por palabras en común y el modelo no pudo: no se muestran oraciones de otro tema."""
    debil = _resultado(1, FRAGMENTO_LEY, similitud=0.65)
    debil.metadatos["similitud_vectorial"] = 0.55
    simulado["resultados"] = [debil]
    simulado["salidas"] = ["Algo sin cita.", "Otra cosa sin cita."]
    salida = flujo.responder("¿Qué establece la segunda ley de Newton?")
    assert salida["tipo"] == flujo.TIPO_SIN_EVIDENCIA
    assert salida["detalle"]["respaldo"] == "negado"
