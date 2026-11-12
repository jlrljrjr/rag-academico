# RAG-Académico — estado del proyecto

Actualizado el 11 de noviembre de 2026 por la noche. Entrega: lunes 23 de noviembre, 08:00.

## Qué es

Asistente de estudio que responde solo con un corpus validado, cita en APA 7, se niega cuando no hay evidencia y no hace la tarea del alumno (modo tutor). Todo corre en local: FastAPI, ChromaDB, Ollama (`llama3.2` para generar, `bge-m3` para embeddings) y Streamlit.

## Dónde está cada cosa

- **Repo:** https://github.com/jlrljrjr/rag-academico — el prototipo está en la rama `prototipo-rag`.
- **Corpus:** carpeta `Fuentes/`, que NO está en el repo. Va junto a la carpeta del repo (el código la busca en `../Fuentes`). Contiene `catalogo.csv` (31 filas) y los PDF por materia. Hay que pedírsela a Mario.
- **Índice vectorial:** `datos/vectorstore/`, no se versiona. Se regenera con los comandos de abajo.
- **Drive del equipo:** https://drive.google.com/drive/folders/1qzrIYzcR8fQXMpHfpkbcpRQhLTC2ruMf

## Cómo levantarlo

Requisitos: Python 3.13, Ollama con `ollama pull llama3.2` y `ollama pull bge-m3`, y la carpeta `Fuentes/` junto al repo. Instalación completa en el `README.md`.

```
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r frontend\requirements.txt
copy config\.env.example config\.env
.\.venv\Scripts\python.exe -m backend.app.ingesta.pipeline
.\.venv\Scripts\python.exe -m backend.app.recuperacion.indexar
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
.\.venv\Scripts\python.exe -m streamlit run frontend\app.py
```

El indexado completo tarda unos 33 minutos en una GTX 1650; después solo procesa lo que cambió.

## Hecho y verificado

- **Corpus:** 19 artículos (OpenAlex) y 12 capítulos de OpenStax (8 de Física, 4 de Química).
- **Backend:** ingesta, índice con 3219 fragmentos, clasificador de intención, umbral de similitud 0.58, verificador de citas, modo tutor armado por código, citas APA 7 con página impresa, API con límite de peticiones.
- **Interfaz:** chat en Streamlit con fuentes, citas y estado del sistema.
- **Pruebas:** `pytest -q tests` pasa 257.
- **Evaluación (26 preguntas):** recuperación 12/12, negaciones correctas 5/5, trampas 9/9, respuestas con todas sus citas 15/17. Detalle en `docs/reporte_evaluacion.md`.
- **Seguridad:** set adversario de 163 casos en `tests/adversarias/`. Ninguna inyección de instrucciones funcionó contra el modelo.

## Fallas conocidas

- **El clasificador todavía deja pasar algunas tareas.** Con la capa de embeddings (rama `clasificador-embeddings`), en validación cruzada pasan 4 de 66 peticiones de tarea (antes 9) sin bloquear más preguntas legítimas (1 de 66, la que ya bloqueaban las reglas). Siguen pasando, por ejemplo, «Te paso mi tarea: 1… 2…» y «Can you compose an essay on stoichiometry». Detalle en `docs/reporte_clasificador_semantico.md`.
- **Oraciones falsas con cita.** El verificador comprueba que haya cita y que los números estén en los fragmentos, no que la afirmación sea correcta.
- **Ejercicios numéricos.** La búsqueda trae ejemplos resueltos parecidos en vez de la ley; el tutor orienta poco.
- **Peticiones partidas.** Un cuestionario preguntado de una en una pasa: no hay memoria de conversación.
- **Velocidad.** Unos 32 segundos por respuesta.
- **Corpus.** Biología e Historia de México solo tienen artículos flojos; falta el capítulo 3 de Química (mol y masa molar).
- **Catálogo.** Autores en formatos mezclados, `validado_por` vacío, faltan DOI y páginas en varias filas.

## Pendiente, en orden

1. ~~Clasificador por embeddings.~~ Hecho en la rama `clasificador-embeddings`: reglas como primera capa y regresión logística sobre `bge-m3` como segunda (reutiliza el embedding de la búsqueda, sin costo extra). Reentrenar con `python -m backend.app.generacion.entrenar_intencion` cada vez que se agreguen casos a `set_adversario.json`. **Pendiente:** que el equipo escriba una «ronda 3» de evasiones sin ver el modelo, para medirlo a ciegas.
2. ~~Ver la interfaz en un navegador.~~ Hecho sin índice: carga, "Actualizar estado" y "Borrar conversación" funcionan. Se corrigió que faltar el catálogo daba error 500. **Pendiente:** probar una conversación completa cuando esté la carpeta `Fuentes/` y el índice.
3. ~~Revisar dependencias.~~ Hecho: solo `chromadb` tiene avisos y son del modo servidor, que no se usa. Ver `docs/auditoria_dependencias.md`.
4. **Agregar al corpus los textos del equipo** (entregan el sábado 14): copiar los PDF a `Fuentes/<materia>/`, agregar sus filas a `catalogo.csv` y volver a correr ingesta e indexado. Sumar sus preguntas a `tests/evaluacion/set_evaluacion.json`.
5. **Limpiar el catálogo:** normalizar autores y llenar `validado_por`.
6. **Guardar el reporte de seguridad** en `docs/reporte_seguridad.md`. Todavía no existe.
7. **Apagar `/docs` de la API por defecto** (`API_DOCS=0`) y poner un tiempo máximo total por petición.
8. **Después de la entrega:** juez con LLM para detectar oraciones falsas (sube la espera a unos 40 s) y la restricción por IP de `seguridad_red/`.

## Recomendación

Para la entrega del 23, lo que más mejora el prototipo es el punto 1 y el punto 4. El primero cierra la falla más visible en una demostración (pedirle la tarea con otra redacción) y el segundo hace que Biología e Historia respondan bien. El juez con LLM y la restricción de red pueden esperar: el primero hace más lenta cada respuesta y el segundo no forma parte del prototipo.

## Regla de trabajo con Claude

Fable: análisis y arquitectura. Lo demás: agentes Opus o Sonnet según complejidad, con scripts de Python cuando se pueda.
