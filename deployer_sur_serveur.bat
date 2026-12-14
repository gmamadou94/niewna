@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Deploiement Nieuwna vers le serveur Ubuntu (Tailscale)
set SERVEUR=elmoustapha@100.96.67.124

echo 1/3 Preparation de l'archive (sans .venv ni logs)...
cd ..
tar -czf "%TEMP%\nieuwna.tar.gz" --exclude=Nieuwna/.venv --exclude=Nieuwna/logs --exclude=Nieuwna/__pycache__ --exclude=*.pyc Nieuwna
if errorlevel 1 ( echo Echec de creation de l'archive & pause & exit /b 1 )
cd Nieuwna

echo 2/3 Envoi vers %SERVEUR% ...
scp "%TEMP%\nieuwna.tar.gz" installer_serveur.sh %SERVEUR%:/tmp/
if errorlevel 1 ( echo Envoi impossible : Tailscale est-il connecte sur ce PC ? & pause & exit /b 1 )

echo 3/3 Installation sur le serveur (le mot de passe sudo peut etre demande)...
ssh -t %SERVEUR% "bash /tmp/installer_serveur.sh /tmp/nieuwna.tar.gz"
echo.
pause
