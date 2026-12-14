@echo off
chcp 65001 >nul
cd /d "%~dp0"
:: Copie la base Nieuwna dans donnees\sauvegardes (a planifier chaque jour).
".venv\Scripts\python.exe" -c "import sqlite3,datetime,pathlib; d=pathlib.Path('donnees/sauvegardes'); d.mkdir(parents=True,exist_ok=True); c=datetime.datetime.now().strftime('%%Y%%m%%d_%%H%%M'); s=sqlite3.connect('donnees/nieuwna.db'); b=sqlite3.connect(str(d/('nieuwna_'+c+'.db'))); s.backup(b); b.close(); s.close(); print('Sauvegarde creee : donnees/sauvegardes/nieuwna_'+c+'.db')"
pause
