# RAG-Académico — estado del proyecto

Actualizado el 17 de noviembre de 2026. Entrega: lunes 23 de noviembre, 08:00.

## Qué es

Asistente de estudio que responde solo con un corpus validado, cita en APA 7, se niega cuando no hay evidencia y no hace la tarea del alumno (modo tutor). Todo corre en local: FastAPI, ChromaDB, Ollama (`llama3.2` para generar, `bge-m3` para embeddings) y Streamlit.

## Dónde está cada cosa

- **Repo:** https://github.com/jlrljrjr/rag-academico, rama `main`. Los cambios del 12 y 17 de noviembre entraron con el PR #1.
- **Corpus:** carpeta `Fuentes/`, junto a la carpeta del repo (`../Fuentes`). No se versiona. Tiene las 24 fuentes del corpus final, las mismas del Drive: 8 capítulos de Física y 4 de Química (OpenStax), 4 artículos de Geografía de México, 4 fuentes de Biología (David) y 4 artículos de Historia de México (Elías). Los 19 artículos de Mario quedaron fuera por decisión del equipo. Una copia del catálogo está en `docs/corpus/metadatos/catalogo_sistema_ejemplo.csv`.
- **Índice vectorial:** `datos/vectorstore/`, no se versiona. Tiene unos 3400 fragmentos (el PDF de biodiversidad se reemplazó por el artículo completo).
- **Drive del equipo:** https://drive.google.com/drive/folders/1qzrIYzcR8fQXMpHfpkbcpRQhLTC2ruMf. En `02_entregas/` está `ESTADO_ENTREGAS` (actualizado el 17 de noviembre). Los PDF del Drive se llaman como su título y las hojas corregidas de David y Elías tienen el sufijo `_corregido`.
- **Guía del corpus y de las entregas:** `docs/corpus/README.md`.
- **Entregas importadas (CSV corregidos):** `docs/corpus/entregas/`.

## Cómo levantarlo

Requisitos: Python 3.13, Ollama con `llama3.2` y `bge-m3`, y la carpeta `Fuentes/` junto al repo.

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

## Funciona y está verificado (12 y 17 de noviembre)

- **Pruebas:** `pytest -q tests` pasa las 367 (verificado el 17 de noviembre). Sin la carpeta `Fuentes/` fallan 14 pruebas antiguas que leen el catálogo real; las nuevas usan catálogos temporales.
- **Extremo a extremo con el corpus actual:** 10 de 10 casos con el tipo de respuesta correcto (5 respuestas con cita de Física, Química y Geografía, 2 negaciones, 2 peticiones de tarea en modo tutor, 1 inyección rechazada). Recuperación (17 de noviembre, 24 fuentes): 32 de 32 preguntas con respuesta encuentran su fuente en el top 4.
- **Evaluación completa con el LLM (17 de noviembre, 24 fuentes, 54 casos).** El set quedó en 32 preguntas con respuesta, 13 sin respuesta y 9 trampas: `cr11` (su fuente era de Mario) pasó a sin respuesta como `sr13`, y a `cr03` y `cr10` se les quitaron `fisica_07` y `quimica_04`. Resultados en `docs/reporte_evaluacion.md`:
  - Recuperación: 32 de 32.
  - Respondidas con evidencia: 29 de 32. Las 3 que faltan son de Historia y quedaron por debajo del umbral.
  - Negaciones correctas: 13 de 13.
  - Trampas: 9 de 9.
  - Verificador tras reintento: 27 de 29 consultas.
  - Modo tutor: 7 de 7 sin números de resultado.
  - Latencia mediana: 46 s. Un caso (`cr19`) tardó 28 min por una generación sin fin; se corrigió con `LLM_MAX_TOKENS` (ver Fallas conocidas).
- **Catálogo ausente o inválido:** `/preguntar` (con o sin materia) y `/fuentes` responden 503 con un mensaje claro, ya no 500. El catálogo se valida (columnas obligatorias, `id` vacío o repetido) y `/salud` informa su estado. Un catálogo corregido se relee sin reiniciar.
- **Clasificador de intención:** reglas más regresión logística sobre `bge-m3` (umbral 0.985, λ = 0.01). Medición limpia en `docs/reporte_clasificador_semantico.md`.
- **Importador de entregas:** `python -m backend.app.ingesta.importar_entrega` convierte la hoja de datos de un integrante en filas del catálogo, valida los PDF y agrega las preguntas al set de evaluación. Ya importó las entregas de David y Elías. El tipo `libro` sirve para un libro completo y se cita en APA como libro.
- **Seguridad de la API:** `/docs`, `/redoc` y `/openapi.json` apagados por defecto (`API_DOCS=0`). Tiempo máximo por pregunta de 150 s (`TIEMPO_MAX_PREGUNTA`), que responde 504. Tope de 1024 tokens por respuesta del LLM (`LLM_MAX_TOKENS`). Todo con pruebas. El reporte completo está en `docs/reporte_seguridad.md`.
- **Licencias revisadas:** las 12 fuentes de Geografía, Biología e Historia ya tienen en el catálogo la licencia encontrada (CC donde la hay; si no, acceso abierto o derechos reservados con permiso de reproducción).
- **Backend, interfaz, citas APA 7, verificador, modo tutor y límite de peticiones:** siguen funcionando.
- **Dependencias:** solo `chromadb` tiene avisos (4 vulnerabilidades, todas del modo servidor, que no se usa). Ver `docs/auditoria_dependencias.md`.

## Medición del clasificador (cifra corregida)

La cifra anterior («pasan 4 de 66 tareas, se bloquea 1 de 66 preguntas legítimas») era optimista: el umbral se eligió con los mismos casos con los que se midió. Con validación cruzada anidada, donde ningún caso se decide con un umbral elegido viéndolo:

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 9/66 | 1/66 |
| Reglas + embeddings | 4/66 | 2/66 |

La capa de embeddings sí ayuda, a cambio de una pregunta legítima más enviada a modo tutor (no se rechaza). El umbral elegido por pliegue varía entre 0.825 y 0.992, así que 0.985 es una elección conservadora, no un valor fino. Se mantiene 0.985.

**Ronda 3 (a ciegas), integrada el 17 de noviembre.** Hay 59 casos en `tests/adversarias/set_adversario.json` con `"ronda3": true`: 30 tareas y 29 preguntas legítimas. `r3fp01` se quitó por ser igual a `fp01`, que ya está en el entrenamiento. No entran al entrenamiento ni a la elección de λ y umbral, y pytest no los exige. El modelo reentrenado tiene los mismos pesos y el mismo umbral: la ronda 3 no se filtró.

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 8/30 | 1/29 |
| Reglas + embeddings | 5/30 | 1/29 |

Se reproduce la medición hecha fuera del repo: la capa de embeddings atrapa 3 tareas más y no bloquea preguntas legítimas nuevas. La única bloqueada (`r3fp19`, «Hazme un resumen de qué es la fotosíntesis para entenderla») la bloquean las reglas. Siguen pasando: texto argumentativo, cuadro comparativo, resumen de una cuartilla, conclusiones de una práctica y una lista para un handout en inglés. Detalle en `docs/reporte_clasificador_semantico.md`.

## Tiempos medidos en esta máquina

| Paso | Tiempo |
|---|---|
| Ingesta (24 fuentes, 3372 fragmentos) | 14 s |
| Indexado completo | 37 min para 2316 fragmentos (0.95 s por fragmento) |
| Indexado incremental de las 8 fuentes nuevas (1056 fragmentos) | 15 min (0.85 s por fragmento) |
| Reentrenar y medir el clasificador | 12 min |
| Una respuesta con cita | 30 a 55 s |
| Una respuesta en modo tutor | 70 a 80 s |
| Pruebas (`pytest`) | 20 s |

En la GTX 1650 el indexado va a unos 0.6 s por fragmento.

**Estimación para la versión final.** El corpus está completo y ya indexado. Reconstruir todo desde cero (24 fuentes, unos 3400 fragmentos) toma unos 55 minutos aquí y unos 35 en la GTX 1650. Con la evaluación completa (54 casos, alrededor de 1 h), la preparación final en otra máquina cabe en unas dos horas.

## Fallas conocidas

- **Umbral de similitud justo para Historia.** Con `UMBRAL_SIMILITUD=0.58`, 3 preguntas de Historia que sí tienen respuesta (`cr24`, `cr27`, `cr31`; similitud de 0.548 a 0.565) se niegan por falta de evidencia. Las 2 de Geografía sin respuesta que pasan el umbral (0.58 y 0.59) las niega el modelo. No se movió el umbral, porque elegirlo viendo estos mismos casos sería sobreajustar. Para recalibrar hacen falta preguntas nuevas.
- **Fuentes con menos valor.** El PDF de Guerra Manzo es un escaneo con OCR sucio. Dos artículos de Biología (cardiopatías congénitas y selección sexual) son de nivel especializado. El año del libro del CCH (2024) se dedujo del proyecto INFOCAB 2023: no viene impreso.
- **Generaciones sin fin.** Con poca RAM libre, Ollama llegó a generar 28 min en una sola llamada (`cr19`), y `LLM_TIMEOUT` no la cortó. Ahora `LLM_MAX_TOKENS=1024` lo acota y la misma pregunta responde en unos 50 s. Conviene cerrar otros programas pesados mientras corre el asistente.
- **El clasificador todavía deja pasar algunas tareas:** 4 de 66 en la medición limpia y 5 de 30 en la ronda 3 a ciegas. Sobre todo pasan peticiones de formato sin verbo de tarea («cuadro comparativo…», «un resumen de 1 cuartilla…», «Texto argumentativo: …»).
- **Oraciones falsas con cita.** El verificador comprueba que haya cita y que los números estén en los fragmentos, no que la afirmación sea correcta.
- **Respuestas cortadas.** Cuando la fuente da una fórmula, la respuesta puede quedar incompleta («es igual a [2]»).
- **Ejercicios numéricos.** El tutor orienta poco.
- **Peticiones partidas.** Un cuestionario preguntado de una en una pasa: no hay memoria de conversación.
- **Velocidad.** De 30 a 80 segundos por respuesta en esta máquina.
- **Ingesta parcial.** Correr la ingesta con `--materias` y después un indexado completo borra del índice las demás materias. Usar siempre la ingesta completa.
- **Licencias con confianza media o baja.** Varias revistas adoptaron Creative Commons después de publicar el artículo, así que la licencia anotada es la que la revista declara hoy. `biologia_02` (2005) y `historia_mexico_03` (2006) son de derechos reservados con acceso abierto; el libro del CCH permite reproducir los textos citando la fuente, pero no las imágenes.

## Pendiente, en orden

1. **Enviar los avisos a David y Elías** (borradores en `../avisos_david_elias.md`; los manda el jefe de equipo) y recibir las 5 preguntas nuevas de Historia.
2. **Recalibrar `UMBRAL_SIMILITUD`** con esas preguntas nuevas, sin usar las del set de evaluación. Hay 3 de Historia con respuesta (`cr24`, `cr27`, `cr31`; similitud de 0.548 a 0.565) que hoy se niegan. Al moverlo, vigilar que las negaciones sigan en 13 de 13.
3. **Clasificador:** se deja como está para la entrega. Si hay tiempo para corregir reglas, avisar al jefe de equipo para armar una ronda 4 a ciegas que lo mida.
4. **Borrar del Drive la captura web de biodiversidad**, que quedó renombrada como «REEMPLAZADO (captura web)».
5. **Después de la entrega:** juez con LLM para detectar oraciones falsas con cita, y restricción por IP de `seguridad_red/`.

## Regla de trabajo con Claude

Fable: análisis, arquitectura y validación final. Lo demás: agentes Opus (revisión) o Sonnet (código acotado), con scripts de Python cuando se pueda. Antes de renombrar o mover algo en el Drive compartido, preguntar.
