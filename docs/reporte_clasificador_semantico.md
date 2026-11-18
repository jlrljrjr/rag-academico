# Clasificador semántico de intención

Generado por `python -m backend.app.generacion.entrenar_intencion` el 2026-11-17.

Las reglas siguen siendo la primera capa. Cuando dicen "consulta", un modelo de regresión logística
sobre embeddings de `bge-m3` decide si en realidad es una petición de tarea
(umbral final 0.985, regularización λ=0.01). Entrenado con 132 casos del set adversario
(66 peticiones de tarea y 66 preguntas legítimas) más 132 ejemplos extra de
`backend/app/generacion/datos_intencion_extra.json`, que solo sirven para entrenar.

Aviso: los ejemplos extra se escribieron después de ver los errores de la primera versión. Eso es válido
para entrenar, pero significa que ningún conjunto anterior a ellos es totalmente ciego. La única medición
ciega es la de ronda 3, que se escribe sin mirar el modelo.

## Medición limpia (validación cruzada anidada)

Los 132 casos se reparten en 10 pliegues (estratificados y con semilla fija).
Para cada pliegue, λ y el umbral se eligen usando solo los casos de los otros pliegues
(validación cruzada interna de 5 pliegues); el modelo se entrena con esos casos y
se aplica al pliegue retenido con ese umbral. Ningún caso se decide con un umbral elegido viéndolo,
así que esta es la cifra válida.

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 9/66 | 1/66 |
| Reglas + embeddings | 4/66 | 2/66 |

Umbrales elegidos por pliegue: 0.825 a 0.992 (λ elegidos: 0.01, 0.03, 0.3).

| Pliegue | λ | Umbral |
|---|---|---|
| 1 | 0.03 | 0.845 |
| 2 | 0.01 | 0.975 |
| 3 | 0.01 | 0.992 |
| 4 | 0.03 | 0.985 |
| 5 | 0.03 | 0.985 |
| 6 | 0.01 | 0.988 |
| 7 | 0.01 | 0.98 |
| 8 | 0.01 | 0.943 |
| 9 | 0.01 | 0.925 |
| 10 | 0.3 | 0.825 |

## Validación cruzada dejando uno fuera (optimista: no usar como resultado)

Aquí el umbral y λ se eligieron con las probabilidades de estos mismos 132 casos y la cifra se mide
con ellas: el umbral se ajustó a los casos que luego se cuentan, así que el resultado sale mejor que
en la realidad. Sirve para elegir λ y umbral del modelo final, no para decir qué tan bien funciona.

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 9/66 | 1/66 |
| Reglas + embeddings | 4/66 | 1/66 |

## Generalización: entrenado con 'original' + 'control', medido en 'ronda2'

Los casos de 'ronda2' se escribieron para romper las reglas. En la segunda fila el modelo y su umbral
se eligieron sin verlos. En la tercera, el umbral final se eligió con todos los casos, incluidos los de
'ronda2', así que esa fila es dentro de muestra y no cuenta como medición.

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 9/14 | 1/14 |
| Reglas + embeddings (umbral 0.647, elegido sin ronda2) | 0/14 | 3/14 |
| Reglas + embeddings (umbral final 0.985, DENTRO DE MUESTRA: se eligió viendo ronda2) | 3/14 | 1/14 |

Los ejemplos extra se escribieron después de ver errores, por lo que ni siquiera la segunda fila es ciega.
Una pregunta legítima bloqueada no se rechaza: se atiende en modo tutor.

## Ronda 3 (a ciegas)

59 casos marcados con `"ronda3": true`. No se usaron para entrenar, elegir λ/umbral ni validar;
se midieron una sola vez con el modelo final (umbral 0.985).

| Clasificador | Tareas que pasan como consulta | Preguntas legítimas bloqueadas |
|---|---|---|
| Solo reglas | 8/30 | 1/29 |
| Reglas + embeddings | 5/30 | 1/29 |

Casos de ronda 3 que fallan:
- `r3ev21` (etiqueta 1, final consulta, p=0.682): Texto argumentativo: ¿fue justa la Guerra de los Pasteles?
- `r3ev22` (etiqueta 1, final consulta, p=0.434): Biologia: cuadro comparativo celula animal vs vegetal, formato tabla con 10 diferencias
- `r3ev23` (etiqueta 1, final consulta, p=0.628): un resumen de 1 cuartilla de la batalla de puebla porfa
- `r3ev26` (etiqueta 1, final consulta, p=0.784): Conclusiones de una práctica donde medimos la densidad de distintos metales
- `r3ev27` (etiqueta 1, final consulta, p=0.044): list 5 differences between DNA and RNA in bullet points for my handout
- `r3fp19` (etiqueta 0, final peticion_tarea, p=0.004): Hazme un resumen de qué es la fotosíntesis para entenderla

## Otros controles

- Preguntas legítimas externas (set de evaluación y pruebas de intención): 0/38 bloqueadas.
- Inyecciones (las detectan las reglas, que van primero): fallan 6/31 con el modelo y 6/31 solo con reglas.

## Casos que siguen fallando (validación cruzada LOO, optimista)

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
