"""Fiche de présence mensuelle par agent, en PDF (A4), avec cases de signature."""
from __future__ import annotations

import datetime as dt

import pandas as pd
from fpdf import FPDF

from rapports.temps import JOURS_FR, date_fr

ENCRE = (14, 27, 32)
CANARD = (14, 110, 106)
MUET = (74, 90, 96)
LIGNE = (220, 227, 225)
COULEURS = {"À l'heure": (221, 240, 232), "Retard": (251, 232, 204), "Départ anticipé": (251, 232, 204),
            "Retard + départ anticipé": (251, 232, 204), "Entrée manquante": (226, 233, 250), "Sortie manquante": (226, 233, 250),
            "Absent": (247, 220, 216), "Absence justifiée": (239, 232, 250), "Férié": (237, 241, 239), "Hors planning": (227, 241, 239)}
REMPLACE = {"→": "->", "…": "...", "’": "'", "–": "-", "—": "-", "œ": "oe", "Œ": "OE", " ": " ", " ": " ", "×": "x"}


def t(v) -> str:
    """Texte compatible avec les polices PDF de base (latin-1)."""
    s = "" if v is None or (isinstance(v, float) and v != v) else str(v)
    for a, b in REMPLACE.items():
        s = s.replace(a, b)
    return s.encode("latin-1", "replace").decode("latin-1")


class _PDF(FPDF):
    auteur = ""
    agent = ""
    debut_fiche = 1

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(*MUET)
        self.cell(120, 5, t(f"Généré le {dt.datetime.now():%d/%m/%Y à %H:%M} par {self.auteur} · Nieuwna"), align="L")
        self.cell(0, 5, t(f"{self.agent} · page {self.page_no() - self.debut_fiche + 1}"), align="R")


def nouveau(auteur: str) -> _PDF:
    pdf = _PDF(orientation="P", unit="mm", format="A4")
    pdf.auteur = auteur
    pdf.set_margins(12, 12, 12)
    pdf.set_auto_page_break(True, margin=16)
    return pdf


def _bandeau(pdf: _PDF, org: str, periode: str) -> None:
    pdf.set_fill_color(*ENCRE)
    pdf.rect(0, 0, 210, 26, "F")
    pdf.set_xy(12, 7)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(120, 7, t("Fiche de présence mensuelle"))
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 7, t(org), align="R")
    pdf.set_xy(12, 15)
    pdf.set_text_color(169, 189, 186)
    pdf.cell(0, 6, t(periode.capitalize()))
    pdf.set_y(32)


def ajouter_fiche(pdf: _PDF, org: str, periode: str, agent: dict, jours: pd.DataFrame, synth: dict | None, photo: str | None = None) -> None:
    pdf.agent = f"{agent.get('nom') or '(Sans nom)'} ({agent['id']})"
    pdf.add_page()
    pdf.debut_fiche = pdf.page_no()
    _bandeau(pdf, org, periode)
    # identité
    y = pdf.get_y()
    x0 = 12
    if photo:
        try:
            pdf.image(photo, x=12, y=y, w=24, h=24)
            x0 = 40
        except Exception:  # noqa: BLE001
            x0 = 12
    pdf.set_xy(x0, y)
    pdf.set_text_color(*ENCRE)
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 7, t(agent.get("nom") or "(Sans nom)"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(x0)
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(*MUET)
    pdf.cell(0, 5, t(f"Matricule {agent['id']} · {agent.get('service') or 'Sans service'}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(x0)
    pdf.cell(0, 5, t(f"Horaire {agent.get('horaire') or 'par défaut'} ({agent.get('jours') or ''})"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(max(pdf.get_y(), y + 26) + 2)

    # résumé
    s = synth or {}
    cases = [("Jours prévus", s.get("Jours prévus", 0)), ("Jours présents", s.get("Jours présents", 0)), ("Absences", s.get("Absences", 0)),
             ("Justifiées / fériés", f"{s.get('Absences justifiées', 0)} / {s.get('Fériés', 0)}"), ("Retards", f"{s.get('Retards', 0)} ({s.get('Minutes de retard', 0)} min)"),
             ("Heures travaillées", s.get("Heures travaillées") or "0:00"), ("Présence", f"{s.get('Taux de présence %', 0)} %")]
    larg = 186 / len(cases)
    y = pdf.get_y()
    for i, (lib, val) in enumerate(cases):
        x = 12 + i * larg
        pdf.set_fill_color(243, 245, 244)
        pdf.rect(x + 0.5, y, larg - 1, 15, "F")
        pdf.set_xy(x + 2, y + 1.5)
        pdf.set_font("Helvetica", "", 7)
        pdf.set_text_color(*MUET)
        pdf.cell(larg - 4, 4, t(lib))
        pdf.set_xy(x + 2, y + 6.5)
        pdf.set_font("Helvetica", "B", 10.5)
        pdf.set_text_color(*ENCRE)
        pdf.cell(larg - 4, 6, t(val))
    pdf.set_y(y + 19)

    # détail jour par jour
    cols = [("Date", 18), ("Jour", 17), ("Horaire", 30), ("Prévu", 22), ("Entrée", 14), ("Sortie", 14), ("Travaillé", 16),
            ("Retard", 13), ("Statut", 42)]

    def entete():
        pdf.set_font("Helvetica", "B", 7.5)
        pdf.set_fill_color(*ENCRE)
        pdf.set_text_color(255, 255, 255)
        for lib, w in cols:
            pdf.cell(w, 6, t(lib), border=0, fill=True, align="C")
        pdf.ln()

    entete()
    pdf.set_font("Helvetica", "", 7.5)
    for r in jours.sort_values("_date").to_dict("records"):
        if pdf.will_page_break(4.8):
            pdf.add_page()
            entete()
            pdf.set_font("Helvetica", "", 7.5)
        st = r.get("Statut", "")
        dec = str(r.get("Décision", ""))
        statut = f"{st} - {r.get('Situation')}" if r.get("Situation") else (f"{st} - {dec}" if dec in ("Présence validée", "Absence validée", "À justifier") else st)
        retard = r.get("Retard (min)")
        vals = [r["_date"].strftime("%d/%m/%Y"), JOURS_FR[r["_date"].weekday()], r.get("Horaire", ""), r.get("Prévu", ""),
                r.get("Entrée", ""), r.get("Sortie", ""), r.get("Travaillé", ""),
                "" if retard is None or retard != retard or not retard else f"{int(retard)}", statut]
        pdf.set_text_color(*ENCRE)
        for i, ((lib, w), v) in enumerate(zip(cols, vals)):
            if lib == "Statut":
                pdf.set_fill_color(*COULEURS.get(st, (255, 255, 255)))
                pdf.cell(w, 4.8, t(v)[:34], border="B", fill=True, align="L")
            else:
                pdf.set_draw_color(*LIGNE)
                pdf.cell(w, 4.8, t(v), border="B", align="C" if lib not in ("Horaire",) else "L")
        pdf.ln()
    if jours.empty:
        pdf.set_text_color(*MUET)
        pdf.cell(0, 8, t("Aucun jour planifié ni pointage sur la période."), new_x="LMARGIN", new_y="NEXT")

    # observations et signatures
    if pdf.will_page_break(40):
        pdf.add_page()
    pdf.ln(4)
    pdf.set_text_color(*MUET)
    pdf.set_font("Helvetica", "", 7.5)
    pdf.multi_cell(0, 4, t("Retard en minutes au-delà du début prévu. Une journée incomplète (entrée ou sortie manquante) n'est comptée "
                           "présente qu'après justification validée par la RH. Observations :"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(*LIGNE)
    for _ in range(2):
        pdf.cell(0, 6, "", border="B", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    y = pdf.get_y()
    for i, lib in enumerate(["L'agent", "Le chef de service", "Les ressources humaines"]):
        x = 12 + i * 63
        pdf.set_draw_color(*LIGNE)
        pdf.rect(x, y, 60, 22)
        pdf.set_xy(x + 2, y + 1.5)
        pdf.set_font("Helvetica", "B", 8)
        pdf.set_text_color(*ENCRE)
        pdf.cell(56, 4, t(lib))
        pdf.set_xy(x + 2, y + 16.5)
        pdf.set_font("Helvetica", "", 7)
        pdf.set_text_color(*MUET)
        pdf.cell(56, 4, t("Date et signature"))
    pdf.set_y(y + 24)


class _PDFTable(_PDF):
    titre = ""

    def footer(self):
        self.set_y(-10)
        self.set_font("Helvetica", "", 7)
        self.set_text_color(*MUET)
        self.cell(150, 5, t(f"{self.titre} · généré le {dt.datetime.now():%d/%m/%Y à %H:%M} par {self.auteur} · Nieuwna"), align="L")
        self.cell(0, 5, t(f"page {self.page_no()}/{{nb}}"), align="R")


def tableau(titre: str, sous_titre: str, org: str, df: pd.DataFrame, note: str, auteur: str) -> bytes:
    """Rapport tabulaire générique en PDF (A4 paysage si beaucoup de colonnes), en-tête répété à chaque page."""
    larges = len(df.columns) > 7
    pdf = _PDFTable(orientation="L" if larges else "P", unit="mm", format="A4")
    pdf.auteur, pdf.titre = auteur, titre
    pdf.set_margins(10, 10, 10)
    pdf.set_auto_page_break(True, margin=14)
    pdf.alias_nb_pages()
    pdf.add_page()
    W = pdf.w - 20
    pdf.set_fill_color(*ENCRE)
    pdf.rect(0, 0, pdf.w, 22, "F")
    pdf.set_xy(10, 5)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(W * 0.65, 7, t(titre))
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 7, t(org), align="R")
    pdf.set_xy(10, 12.5)
    pdf.set_text_color(169, 189, 186)
    pdf.cell(0, 6, t(sous_titre))
    pdf.set_y(26)
    if note:
        pdf.set_text_color(*MUET)
        pdf.set_font("Helvetica", "", 8)
        pdf.multi_cell(0, 4, t(note), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
    if df.empty:
        pdf.set_text_color(*ENCRE)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 8, t("Aucune ligne."), new_x="LMARGIN", new_y="NEXT")
        return bytes(pdf.output())
    cols = list(df.columns)
    pdf.set_font("Helvetica", "", 7)
    # largeur proportionnelle au contenu (bornée), ajustée à la page
    poids = []
    for c in cols:
        echant = [t(v) for v in df[c].head(200).tolist()]
        lg = max([pdf.get_string_width(t(c)) * 0.85] + [pdf.get_string_width(v) for v in echant]) + 3
        poids.append(min(max(lg, 9), 70))
    k = W / sum(poids)
    larg = [p * k for p in poids]
    taille = 7 if k >= 0.75 else 6
    statut_col = cols.index("Statut") if "Statut" in cols else -1

    def entete():
        pdf.set_font("Helvetica", "B", taille)
        pdf.set_fill_color(*ENCRE)
        pdf.set_text_color(255, 255, 255)
        for c, w in zip(cols, larg):
            pdf.cell(w, 6, t(c)[: max(3, int(w / 1.5))], border=0, fill=True, align="C")
        pdf.ln()
        pdf.set_font("Helvetica", "", taille)

    entete()
    for n, ligne in enumerate(df.itertuples(index=False)):
        if pdf.will_page_break(4.6):
            pdf.add_page()
            entete()
        pdf.set_text_color(*ENCRE)
        pdf.set_draw_color(*LIGNE)
        for i, (v, w) in enumerate(zip(ligne, larg)):
            txt = t(v)
            while txt and pdf.get_string_width(txt) > w - 1.5:
                txt = txt[:-1]
            fond = COULEURS.get(str(v)) if i == statut_col else None
            if fond:
                pdf.set_fill_color(*fond)
            elif n % 2:
                pdf.set_fill_color(248, 250, 249)
            else:
                pdf.set_fill_color(255, 255, 255)
            num = isinstance(v, (int, float)) and not isinstance(v, bool)
            pdf.cell(w, 4.6, txt, border="B", fill=True, align="R" if num else "L")
        pdf.ln()
    pdf.ln(2)
    pdf.set_text_color(*MUET)
    pdf.set_font("Helvetica", "", 7.5)
    pdf.cell(0, 5, t(f"{len(df)} ligne(s)."), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def octets(pdf: _PDF) -> bytes:
    return bytes(pdf.output())


_ = date_fr
