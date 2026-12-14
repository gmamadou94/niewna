"""Export Excel mis en forme (une feuille par tableau)."""
from __future__ import annotations

import datetime as dt

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

POLICE = "Arial"
BLEU = "1F4E78"
COULEURS = {
    # statuts du rapport par shift
    "À l'heure": "E2EFDA", "Retard": "FDF0D9", "Départ anticipé": "F5E8F6", "Retard + départ anticipé": "FDF0D9",
    "Entrée manquante": "E7EAF7", "Sortie manquante": "E7EAF7", "Absent": "FBE5E3",
    # entrées / sorties
    "OK": "E2EFDA", "Entrée non pointée": "FCE4D6", "Sortie non pointée": "FCE4D6",
}
CAT = {"B.": "E2EFDA", "C.": "FFF2CC", "D.": "FCE4D6", "E.": "EDEDED", "F.": "F8CBAD"}
fin = Side(style="thin", color="BFBFBF")
BORD = Border(left=fin, right=fin, top=fin, bottom=fin)
F10 = Font(name=POLICE, size=10)
F8 = Font(name=POLICE, size=8)
CENTRE = Alignment(horizontal="center")
_fonds: dict[str, PatternFill] = {}


def _fond(c: str) -> PatternFill:
    if c not in _fonds:
        _fonds[c] = PatternFill("solid", fgColor=c)
    return _fonds[c]


def _ecrire(ws, df: pd.DataFrame, titre: str, note: str, grille: bool = False):
    ws["A1"] = titre
    ws["A1"].font = Font(name=POLICE, bold=True, size=13)
    if note:
        ws["A2"] = note
        ws["A2"].font = Font(name=POLICE, italic=True, size=9, color="595959")
    df = df[[c for c in df.columns if not str(c).startswith("_")]]
    r0 = 4
    for j, c in enumerate(df.columns, 1):
        cell = ws.cell(r0, j, str(c))
        cell.font = Font(name=POLICE, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=BLEU)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORD
    ws.row_dimensions[r0].height = 32
    col_statut = next((j for j, c in enumerate(df.columns, 1) if c in ("Statut",)), None)
    col_cat = next((j for j, c in enumerate(df.columns, 1) if c == "Catégorie"), None)
    leger = len(df) * len(df.columns) > 60000  # gros tableau : mise en forme minimale (export rapide)
    col_conf = next((j for j, c in enumerate(df.columns, 1) if c == "Conformité"), None)
    for i, ligne in enumerate(df.itertuples(index=False), r0 + 1):
        fond = None
        if col_statut:
            fond = COULEURS.get(ligne[col_statut - 1])
        if col_cat:
            fond = CAT.get(str(ligne[col_cat - 1])[:2], fond)
        for j, v in enumerate(ligne, 1):
            if v is pd.NA or v is pd.NaT or (isinstance(v, float) and pd.isna(v)):
                v = None
            if isinstance(v, (list, tuple, set)):
                v = ", ".join(map(str, v))
            cell = ws.cell(i, j, v)
            if isinstance(v, (dt.date, dt.datetime)):
                cell.number_format = "DD/MM/YYYY"
            if leger:
                if fond:
                    cell.fill = _fond(fond)
                continue
            cell.font = F10
            cell.border = BORD
            if isinstance(v, (dt.date, dt.datetime)):
                cell.number_format = "DD/MM/YYYY"
            if j == col_conf and isinstance(v, (int, float)):
                cell.number_format = "0%"
            if grille and j > 2 and isinstance(v, str) and "→" in v:
                cell.fill = _fond("FCE4D6" if "??" in v else "E2EFDA")
                cell.alignment = CENTRE
                cell.font = F8
            elif fond:
                cell.fill = _fond(fond)
    # largeurs
    for j, c in enumerate(df.columns, 1):
        vals = [len(str(c))] + [len(str(v)) for v in df.iloc[:300, j - 1].tolist()]
        ws.column_dimensions[get_column_letter(j)].width = min(48, max(8, max(vals) + 2)) if not grille or j <= 3 else 12
    ws.freeze_panes = ws.cell(r0 + 1, 3 if grille else 2)
    if len(df):
        ws.auto_filter.ref = f"A{r0}:{get_column_letter(len(df.columns))}{r0 + len(df)}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1


def exporter(chemin: str, feuilles: list[tuple[str, pd.DataFrame, str]], titre: str, grilles: tuple[str, ...] = ()) -> str:
    """feuilles : [(nom de feuille, tableau, note)]."""
    wb = Workbook()
    wb.remove(wb.active)
    for nom, df, note in feuilles:
        if df is None:
            continue
        ws = wb.create_sheet(nom[:31])
        _ecrire(ws, df, f"{titre} – {nom}", note, grille=nom in grilles)
    if not wb.sheetnames:
        wb.create_sheet("Vide")
    wb.save(chemin)
    return chemin
