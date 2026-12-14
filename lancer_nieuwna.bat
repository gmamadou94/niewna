@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Nieuwna - presences et pointage
if not exist ".venv\Scripts\python.exe" (
  echo Premiere utilisation : installation de l environnement, 2 a 5 minutes...
  where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
)
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo Python est introuvable. Installez-le depuis https://www.python.org/downloads/
  echo en cochant "Add python.exe to PATH", puis relancez ce fichier.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, jinja2, multipart, itsdangerous, PIL, fpdf, pandas, openpyxl" 2>nul
if errorlevel 1 (
  echo Installation des bibliotheques...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt -r requirements-web.txt --quiet
  if errorlevel 1 (
    echo Installation impossible. Verifiez la connexion Internet puis relancez.
    pause
    exit /b 1
  )
)
echo.
echo  ==========================================================
echo   Nieuwna est demarre.
echo   Sur ce PC          : http://localhost:8502
echo   Depuis le reseau   : http://%COMPUTERNAME%:8502
echo                        (ou http://ADRESSE-IP-DE-CE-PC:8502)
echo   Au premier lancement, les donnees de l ancienne plateforme
echo   (dossier RapportsPointage voisin) sont reprises automatiquement.
echo   Laissez cette fenetre ouverte. Fermez-la pour arreter.
echo  ==========================================================
echo.
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8502 " ^| findstr "LISTENING"') do taskkill /f /pid %%p >nul 2>nul
start "" cmd /c "timeout /t 6 >nul & start http://localhost:8502"
:boucle
".venv\Scripts\python.exe" -m serveur --port 8502
if errorlevel 3 if not errorlevel 4 (
  echo Redemarrage...
  goto boucle
)
pause
