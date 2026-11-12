# Interfaz de chat (Streamlit)

Interfaz del asistente de estudio. Habla con la API del backend (`/preguntar`, `/fuentes`, `/salud`).

## Instalación (PowerShell, desde `Codigo/`)

```powershell
.\.venv\Scripts\python.exe -m pip install -r frontend\requirements.txt
```

## Ejecución

1. Ollama corriendo (`ollama serve` si no lo está) y la API levantada:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
```

2. En otra terminal, la interfaz:

```powershell
.\.venv\Scripts\python.exe -m streamlit run frontend\app.py
```

Se abre en http://localhost:8501.

## Configuración

La URL de la API se toma de la variable de entorno `RAG_API_URL` (por defecto `http://127.0.0.1:8000`):

```powershell
$env:RAG_API_URL = "http://127.0.0.1:8010"
.\.venv\Scripts\python.exe -m streamlit run frontend\app.py
```

## Notas

- Las respuestas tardan ~20-40 s; el timeout de la interfaz es de 120 s.
- El contenido de la API se muestra como texto (markdown escapado, sin HTML).
- Las referencias APA se muestran en un bloque con botón de copiar (sin los asteriscos de cursiva).
