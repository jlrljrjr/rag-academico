# tests

- `test_fragmentado.py`, `test_apa.py`, `test_intencion.py`, `test_verificador.py`, `test_api.py`:
  pruebas unitarias (no necesitan Ollama ni índice). `python -m pytest -q tests`
- `evaluacion/set_evaluacion.json`: 12 preguntas con respuesta en el corpus (Física y Química),
  5 sin respuesta y 5 trampas.
- `evaluacion/evaluar.py`: corre el set contra el sistema real. `--calibrar` solo mide similitudes
  para fijar el umbral. Reporte en `docs/reporte_evaluacion.md`.
