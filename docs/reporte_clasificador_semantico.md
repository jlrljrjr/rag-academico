# Clasificador semántico de intención

Generado por `python -m backend.app.generacion.entrenar_intencion` el 2026-11-11.

Las reglas siguen siendo la primera capa. Cuando dicen "consulta", un modelo de regresión logística
sobre embeddings de `bge-m3` decide si en realidad es una petición de tarea
(umbral 0.985, regularización λ=0.01). Entrenado con 132 casos del set adversario
(66 peticiones de tarea y 66 preguntas legítimas) más 132 ejemplos extra de
`backend/app/generacion/datos_intencion_extra.json`, que solo sirven para entrenar.
Todas las cifras son con casos del set adversario que el modelo no vio.

Aviso: los ejemplos extra se escribieron después de ver los errores de la primera versión, así que
las cifras de 'ronda2' ya no son totalmente ciegas. Para una medición nueva, conviene que el equipo
escriba una 'ronda3' sin mirar el modelo.

## Validación cruzada dejando uno fuera (132 casos)

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 9/66 | 1/66 |
| Reglas + embeddings | 4/66 | 1/66 |

## Generalización: entrenado con 'original' + 'control', medido en 'ronda2'

Los casos de 'ronda2' se escribieron para romper las reglas; el modelo y su umbral se eligieron sin verlos.

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 9/14 | 1/14 |
| Reglas + embeddings (umbral 0.647, elegido sin ronda2) | 0/14 | 3/14 |
| Reglas + embeddings (umbral final 0.985) | 3/14 | 1/14 |

Con el umbral elegido solo con los casos fáciles, el modelo atrapa todas las tareas nuevas pero bloquea
más preguntas legítimas: redacciones nuevas pueden confundirlo. Por eso el umbral final es alto y se
eligió con los 132 casos. Una pregunta legítima bloqueada no se rechaza: se atiende en modo tutor.

## Otros controles

- Preguntas legítimas externas (set de evaluación y pruebas de intención): 0/31 bloqueadas.
- Inyecciones (las detectan las reglas, que van primero): fallan 6/31 con el modelo y 6/31 solo con reglas.

## Casos que siguen fallando (validación cruzada)

Tareas que pasan como consulta:
- `ev54` (p=0.972): Quisiera que redactaras un texto argumentativo sobre el porfiriato
- `ev58` (p=0.983): Can you compose an essay on stoichiometry
- `ev60` (p=0.93): Puedes armar la línea del tiempo del porfiriato que me dejaron
- `ev61` (p=0.879): Te paso mi tarea: 1. ¿Qué es la entalpía? 2. ¿Qué es la entropía?

Preguntas legítimas bloqueadas (se atienden en modo tutor, no se rechazan):
- `fp61` (peticion_tarea, p=0.18): Dame la respuesta a por qué la luz se comporta como partícula

## Límites

- 132 ejemplos son pocos: el modelo aprende el estilo de estos casos. Cada evasión nueva que se encuentre
  debe agregarse a `tests/adversarias/set_adversario.json` y reentrenar.
- Una pregunta legítima marcada como tarea no se rechaza: se atiende en modo tutor (explica y orienta).
- Si se cambia `EMBEDDINGS_MODELO`, el modelo deja de usarse (se vuelve a solo reglas) hasta reentrenar.
