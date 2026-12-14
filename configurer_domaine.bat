@echo off
chcp 65001 >nul
:: Relance en administrateur (necessaire pour modifier le fichier hosts)
net session >nul 2>&1 || ( powershell -Command "Start-Process '%~f0' -Verb RunAs" & exit /b )
cd /d "%~dp0"
title Nieuwna - domaine nieuwna.local
set SERVEUR=elmoustapha@100.96.67.124
set HOSTS=%SystemRoot%\System32\drivers\etc\hosts

echo 1/3 Ajout de nieuwna.local dans le fichier hosts de ce PC...
findstr /i /c:"nieuwna.local" "%HOSTS%" >nul || (echo.& echo 100.96.67.124 nieuwna.local nieuwna) >> "%HOSTS%"
ipconfig /flushdns >nul

echo 2/3 Envoi du script vers le serveur...
scp configurer_domaine.sh %SERVEUR%:/tmp/
if errorlevel 1 ( echo Envoi impossible : Tailscale est-il connecte ? & pause & exit /b 1 )

echo 3/3 Configuration du serveur (mot de passe sudo demande)...
ssh -t %SERVEUR% "bash /tmp/configurer_domaine.sh"
echo.
echo Ouvrez maintenant : http://nieuwna.local
start http://nieuwna.local
pause
