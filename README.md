# RAG académico (backend)

Prototipo del asistente de estudio del Proyecto Integrador (UMG, ciclo 2027-I).

**Qué hace:** responde preguntas **solo** con el corpus validado (`../Fuentes`), muestra los
fragmentos de origen, pone la referencia [n] en cada oración y entrega la cita en APA 7.
Si no hay evidencia suficiente responde *"No encontré esta información en las fuentes
disponibles."* sin llamar al modelo.

**Qué NO hace:** no inventa información, no responde con conocimiento general, no acepta cambios
de reglas y no hace la tarea: si le piden redactar un trabajo o resolver un ejercicio, entra en
**modo tutor** (explica el concepto con citas, indica qué leer y propone 3 preguntas guía).

## Estructura

```
02_rag_academico/
├── backend/app/
│   ├── config.py            # Lee config/.env
│   ├── ollama_cliente.py    # /api/embed, /api/chat, /api/tags de Ollama
│   ├── ingesta/             # catálogo, PDF → texto limpio → fragmentos (JSONL)
│   ├── recuperacion/        # índice ChromaDB (coseno), búsqueda top-k, CLI de indexado
│   ├── generacion/          # intención, prompts, verificador, flujo de consulta
│   ├── citacion_apa/        # autores y referencias APA 7
│   ├── api/                 # FastAPI: /preguntar, /fuentes, /salud
│   └── seguridad_red/       # (fuera del alcance de este backend)
├── config/                  # .env.example, autores_excepciones.csv
├── datos/procesados/        # fragmentos.jsonl + resumen_ingesta.json (generado)
├── datos/vectorstore/       # índice ChromaDB (generado)
├── tests/                   # pytest + tests/evaluacion (set y script de evaluación)
└── docs/                    # decisiones técnicas y reportes de evaluación
```

## Requisitos

- Windows 11 / Python 3.13 (probado con 3.13.0).
- [Ollama](https://ollama.com) 0.33 o superior con los modelos `llama3.2` y `bge-m3`.
- El corpus en `../Fuentes` (carpeta hermana de la del repositorio) con `catalogo.csv`.

## Instalación (PowerShell, desde la raíz del repositorio)

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item config\.env.example config\.env    # y ajustar si hace falta

ollama pull llama3.2
ollama pull bge-m3
ollama serve      # solo si el servidor de Ollama no está corriendo ya
```

## Construir el índice

```powershell
# 1) PDF → fragmentos limpios (≈20 s para las 16 fuentes actuales)
.\.venv\Scripts\python.exe -m backend.app.ingesta.pipeline

# 2) Fragmentos → embeddings bge-m3 → ChromaDB (idempotente; solo embebe lo nuevo o cambiado)
.\.venv\Scripts\python.exe -m backend.app.recuperacion.indexar
#    opciones: --materias fisica,quimica   --reconstruir
```

En una GTX 1650 el indexado tarda ~0.6 s por fragmento (≈33 min para los 3219 fragmentos).
Si se vuelve a correr sin cambios en los PDFs, termina en segundos.

## Levantar la API

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
```

Documentación interactiva: http://127.0.0.1:8000/docs

```powershell
Invoke-RestMethod http://127.0.0.1:8000/salud
Invoke-RestMethod http://127.0.0.1:8000/fuentes
$cuerpo = @{ pregunta = "¿Qué establece el teorema de trabajo-energía?"; materia = "fisica" } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/preguntar -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($cuerpo))
```

`POST /preguntar` devuelve:

```json
{
  "tipo": "respuesta | modo_tutor | sin_evidencia | rechazada",
  "respuesta": "texto con [n] en cada oración",
  "fragmentos": [{"n": 1, "texto": "...", "id_fuente": "fisica_ox_05", "titulo": "...", "pagina": 360,
                  "pagina_pdf": 16, "similitud": 0.67, "cita_apa": "(Druger et al., 2021, p. 360)"}],
  "referencias_apa": ["Druger, S. D., ... (2021). Trabajo y energía cinética. En *Física universitaria volumen 1* (pp. 345–378). OpenStax. https://..."],
  "detalle": {"intencion": "consulta", "mejor_similitud": 0.67, "intentos": [...], "latencia_ms": 12000},
  "tutor": null
}
```

Con `tipo = "modo_tutor"`, `respuesta` trae el texto ya armado y `tutor` trae las partes por separado:

```json
"tutor": {
  "sin_fuentes": false,
  "explicacion": "texto con [n] o null",
  "explicacion_origen": "llm_verificada | extractiva | omitida | omitida_por_numeros | omitida_parafrasis",
  "que_leer": [{"id_fuente": "fisica_ox_03", "titulo": "...", "paginas": [214, 216], "cita_apa": "(Druger et al., 2021)"}],
  "preguntas_guia": ["¿...?", "¿...?", "¿...?"],
  "preguntas_origen": "llm | mixto | plantilla"
}
```

Si la petición de tarea no tiene evidencia suficiente, `tutor.sin_fuentes` es `true`, `respuesta` es una
plantilla fija y no hay fragmentos. En `detalle` se agrega `comprobacion_numeros` (`ok`, `sospechosos`).

Errores: 422 si la pregunta está vacía, pasa de `MAX_LONGITUD_PREGUNTA` o la materia no existe;
503 si Ollama no responde o el índice está vacío (con un mensaje que lo dice).

## Pruebas

```powershell
# Unitarias (no necesitan Ollama ni índice)
.\.venv\Scripts\python.exe -m pytest -q tests

# Calibración del umbral (solo recuperación) y evaluación de punta a punta (usa Ollama)
.\.venv\Scripts\python.exe -m tests.evaluacion.evaluar --calibrar
.\.venv\Scripts\python.exe -m tests.evaluacion.evaluar
```

El reporte queda en `docs/reporte_evaluacion.md` (y `.json`). Las decisiones de diseño, el umbral
elegido y los problemas conocidos están en `docs/decisiones_tecnicas.md`.

## Configuración

Todas las variables están comentadas en `config/.env.example` (modelos, rutas, tamaño de fragmento,
`TOP_K`, `UMBRAL_SIMILITUD`, verificador, longitud máxima y `PAGINA_CITA_MODO`). Si se cambian
`TAMANO_FRAGMENTO` o `TRASLAPE` hay que repetir la ingesta y el indexado.

## Convenciones

- Código en `snake_case`; comentarios y documentación en español.
- Sin llaves ni credenciales en el código: todo va en `config/.env` (no se versiona).
- `datos/procesados/` y `datos/vectorstore/` se regeneran y no se versionan.
