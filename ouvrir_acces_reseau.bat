@echo off
chcp 65001 >nul
:: Autorise les autres PC du reseau a ouvrir l'application (port 8502). A lancer une fois, en administrateur.
net session >nul 2>nul
if errorlevel 1 (
  echo Clic droit sur ce fichier puis "Executer en tant qu'administrateur".
  pause
  exit /b 1
)
netsh advfirewall firewall delete rule name="Nieuwna (8502)" >nul 2>nul
netsh advfirewall firewall add rule name="Nieuwna (8502)" dir=in action=allow protocol=TCP localport=8502 profile=domain,private
echo.
echo Acces reseau autorise sur le port 8502 (reseaux prives et domaine).
pause
