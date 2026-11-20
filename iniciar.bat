@echo off
rem Arranca el asistente en Windows: instala lo que falte la primera vez, levanta la API y abre la interfaz.
rem Uso: doble clic, o "iniciar.bat" desde la carpeta del repositorio.
setlocal
cd /d "%~dp0"

where ollama >nul 2>nul
if errorlevel 1 (
    echo [X] No se encontro Ollama. Instalalo desde https://ollama.com/download y vuelve a correr este archivo.
    pause & exit /b 1
)

if not exist "..\Fuentes\catalogo.csv" (
    echo [X] Falta la carpeta Fuentes junto a esta carpeta. Revisa el README, seccion "Probar en tu computadora".
    pause & exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Primera vez: creando el entorno de Python e instalando dependencias. Tarda unos minutos.
    py -3.13 -m venv .venv || (echo [X] Hace falta Python 3.13: https://www.python.org/downloads/ & pause & exit /b 1)
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt -r frontend\requirements.txt || (pause & exit /b 1)
)

if not exist "config\.env" copy "config\.env.example" "config\.env" >nul

rem Si Ollama no responde, se arranca en otra ventana.
curl -s http://localhost:11434/api/version >nul 2>nul
if errorlevel 1 (
    start "Ollama" /min ollama serve
    timeout /t 5 /nobreak >nul
)

ollama list | findstr /b "llama3.2" >nul || ollama pull llama3.2
ollama list | findstr /b "bge-m3" >nul || ollama pull bge-m3

if not exist "datos\vectorstore\chroma.sqlite3" (
    echo No hay indice. Copia la carpeta datos del zip del Drive, o espera a que se construya ^(30 min o mas^).
    ".venv\Scripts\python.exe" -m backend.app.ingesta.pipeline || (pause & exit /b 1)
    ".venv\Scripts\python.exe" -m backend.app.recuperacion.indexar || (pause & exit /b 1)
)

start "RAG - API" ".venv\Scripts\python.exe" -m uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
timeout /t 5 /nobreak >nul
start "RAG - Interfaz" ".venv\Scripts\python.exe" -m streamlit run frontend\app.py
echo.
echo Listo. La interfaz se abre en el navegador: http://localhost:8501
echo Para apagar el asistente, cierra las ventanas "RAG - API" y "RAG - Interfaz".
pause
