"""Nieuwna — gestion des présences et du pointage pour la RH (FastAPI). Lancement : python -m serveur (voir lancer_nieuwna.bat)."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from rapports import __version__, affectations, lecture, presence, shift
from rapports import import_universel as imp
from rapports.projet import Horaire, lister_projets
from rapports.temps import date_fr, duree, en_minutes, jours_texte

from . import base, calculs, fiche_pdf, indicateurs, lecteurs, rapports_rh

ICI = Path(__file__).resolve().parent
@asynccontextmanager
async def _cycle(_app):
    n = base.reprendre_utilisateurs_anciens()
    if n:
        base.tracer("système", None, f"{n} compte(s) repris de l'ancienne application")
    if not os.environ.get("NIEUWNA_SANS_PLANIFICATEUR"):
        lecteurs.demarrer_planificateur()
    yield


app = FastAPI(title="Nieuwna", docs_url=None, redoc_url=None, lifespan=_cycle)
app.add_middleware(SessionMiddleware, secret_key=base.secret(), same_site="strict", max_age=12 * 3600, session_cookie="nieuwna_session")
app.mount("/static", StaticFiles(directory=ICI / "static"), name="static")
tpl = Jinja2Templates(directory=ICI / "templates")
tpl.env.filters["nombre"] = lambda v: f"{float(v or 0):,.0f}".replace(",", " ")
tpl.env.filters["datefr"] = lambda v: date_fr(dt.date.fromisoformat(str(v)[:10])) if v else ""
tpl.env.filters["heurefr"] = lambda v: str(v)[11:16] if v else ""
tpl.env.globals["ROLES"] = base.ROLES
tpl.env.globals["VERSION"] = __version__

# qui peut faire quoi (l'administrateur peut tout)
DROITS = {
    "voir": {"rh", "compta", "chef", "lecture"},
    "rapports": {"rh", "compta", "chef", "lecture"},
    "decider": {"rh", "chef"},
    "importer": {"rh"},
    "agents": {"rh"},
    "horaires": {"rh"},
    "calendrier": {"rh"},
    "analyse": {"rh"},
}


class Redirection(Exception):
    def __init__(self, url: str):
        self.url = url


@app.exception_handler(Redirection)
async def _redir(request: Request, exc: Redirection):
    return RedirectResponse(exc.url, status_code=303)


def peut(u: dict, action: str) -> bool:
    return u["role"] == "admin" or u["role"] in DROITS.get(action, set())


def flash(request: Request, texte: str, genre: str = "ok") -> None:
    request.session.setdefault("flash", []).append([genre, texte])


def contexte(request: Request, action: str = "voir") -> dict:
    """Utilisateur connecté, organisation courante et période ; redirige si besoin."""
    if not base.nb_utilisateurs():
        raise Redirection("/premier-lancement")
    login = request.session.get("login")
    u = base.utilisateur(login) if login else None
    if not u:
        raise Redirection("/connexion?suite=" + request.url.path)
    orgs = base.orgs_autorisees(u)
    if not orgs:
        if u["role"] == "admin" and request.url.path != "/organisations":
            raise Redirection("/organisations")
        org = None
    else:
        org = request.session.get("org")
        if org not in [o["id"] for o in orgs]:
            org = orgs[0]["id"]
            request.session["org"] = org
    if not peut(u, action):
        flash(request, "Votre profil ne permet pas cette action.", "erreur")
        raise Redirection("/")
    p = request.query_params.get("p")
    if p:
        request.session["p"] = p
    ctx = {"request": request, "u": u, "orgs": orgs, "org": org, "org_nom": next((o["nom"] for o in orgs if o["id"] == org), ""),
           "peut": lambda a: peut(u, a), "chemin": request.url.path, "flash": request.session.pop("flash", [])}
    if org:
        debut, fin, cle, lib = calculs.periode(request.session.get("p"), org)
        ctx.update(debut=debut, fin=fin, cle=cle, periode_lib=lib, mois=calculs.mois_disponibles(org),
                   nb_anomalies=_nb_anomalies(org, debut, fin))
    return ctx


def _nb_anomalies(org: int, debut, fin) -> int:
    try:
        _, s, _ = calculs.calcul(org, debut, fin)
        return int(s["À justifier"].sum()) if not s.empty else 0
    except Exception:  # noqa: BLE001
        return 0


def page(nom: str, ctx: dict, **kw) -> HTMLResponse:
    return tpl.TemplateResponse(ctx["request"], nom, {**ctx, **kw})


def retour(request: Request, defaut: str = "/") -> RedirectResponse:
    ref = request.headers.get("referer") or defaut
    return RedirectResponse(ref, status_code=303)


def qui(ctx) -> str:
    return ctx["u"]["login"]


def xlsx(contenu: bytes, nom: str) -> Response:
    return Response(contenu, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"'})


# ================================================================== connexion
@app.get("/premier-lancement", response_class=HTMLResponse)
def premier(request: Request):
    if base.nb_utilisateurs():
        return RedirectResponse("/connexion", 303)
    return tpl.TemplateResponse(request, "premier.html", {"modeles": [p.name for p in lister_projets()], "erreur": None})


@app.post("/premier-lancement")
def premier_post(request: Request, login: str = Form(...), nom: str = Form(""), mdp: str = Form(...), mdp2: str = Form(...),
                 organisation: str = Form(...), modele: str = Form("")):
    if base.nb_utilisateurs():
        return RedirectResponse("/connexion", 303)
    if len(mdp) < 8 or mdp != mdp2 or not login.strip() or not organisation.strip():
        return tpl.TemplateResponse(request, "premier.html", {"modeles": [p.name for p in lister_projets()],
                                                              "erreur": "Tous les champs sont obligatoires, mot de passe de 8 caractères minimum, identique deux fois."})
    base.creer_utilisateur(login, nom, "admin", mdp)
    org = base.creer_organisation(organisation, modele)
    request.session.update(login=login.strip().lower(), org=org)
    base.tracer(login, org, f"Création du compte administrateur et de l'organisation {organisation}")
    return RedirectResponse("/", 303)


@app.get("/connexion", response_class=HTMLResponse)
def connexion(request: Request, suite: str = "/"):
    if not base.nb_utilisateurs():
        return RedirectResponse("/premier-lancement", 303)
    return tpl.TemplateResponse(request, "connexion.html", {"suite": suite, "erreur": None})


@app.post("/connexion")
def connexion_post(request: Request, login: str = Form(...), mdp: str = Form(...), suite: str = Form("/")):
    u = base.verifier(login, mdp)
    if not u:
        return tpl.TemplateResponse(request, "connexion.html", {"suite": suite, "erreur": "Identifiant ou mot de passe incorrect."}, status_code=401)
    request.session.clear()
    request.session["login"] = u["login"]
    base.tracer(u["login"], None, "Connexion")
    return RedirectResponse(suite if suite.startswith("/") and not suite.startswith("//") else "/", 303)


@app.get("/deconnexion")
def deconnexion(request: Request):
    request.session.clear()
    return RedirectResponse("/connexion", 303)


@app.get("/org/{org}")
def changer_org(request: Request, org: int):
    ctx = contexte(request)
    if org in [o["id"] for o in ctx["orgs"]]:
        request.session["org"] = org
        request.session.pop("p", None)
    return RedirectResponse("/", 303)


# ============================================================== tableau de bord
@app.get("/", response_class=HTMLResponse)
def tableau(request: Request, service: str = "", mode: str = ""):
    ctx = contexte(request)
    if not ctx["org"]:
        return page("vide.html", ctx)
    org, debut, fin = ctx["org"], ctx["debut"], ctx["fin"]
    d, s, alertes = calculs.calcul(org, debut, fin)
    services = sorted({x or "(Sans service)" for x in s.Service}) if not s.empty else []
    sf = s
    if not s.empty and service:
        sf = sf[sf.Service.replace("", "(Sans service)") == service]
    if not s.empty and mode:
        sf = sf[sf.Mode == mode]
    df = d[d.ID.isin(set(sf.ID))] if not d.empty else d
    k = {}
    if not sf.empty:
        prev = int(sf["Jours prévus"].sum() - sf["Absences justifiées"].sum() - sf["Fériés"].sum())
        pres = int(sf["Jours présents"].sum())
        presents_ok = df[df.Statut.isin(presence.PRESENT)]
        k = dict(agents=len(sf), services=len({x for x in sf.Service}), presence=round(100 * pres / prev) if prev else 0,
                 ponctualite=round(100 * (presents_ok.Statut == "À l'heure").sum() / len(presents_ok)) if len(presents_ok) else 0,
                 retards=int(sf.Retards.sum()), anomalies=int(sf["À justifier"].sum()), absences=int(sf.Absences.sum()),
                 justifiees=int(sf["Absences justifiées"].sum()), hs=round(sf["HS (min)"].sum() / 60),
                 heures=round(sf._trav.sum() / 60), departs=int(sf["Départs anticipés"].sum()))
    jours = []
    if not df.empty:
        x = df.assign(G=df.Statut.map(calculs.GROUPE))
        t = x.groupby(["_date", "G"]).size().unstack(fill_value=0)
        for dte, r in t.iterrows():
            jours.append({"j": dte.strftime("%d/%m"), **{g: int(r.get(g, 0)) for g in ("ok", "ret", "inc", "abs", "conge", "ferie", "hors")}})
    dep = presence.par_departement(sf).to_dict("records") if not sf.empty else []
    inc = df[df["Décision"] == "À justifier"] if not df.empty else df
    a_traiter = {"sortie": int((inc.Statut == "Sortie manquante").sum()) if len(inc) else 0,
                 "entree": int((inc.Statut == "Entrée manquante").sum()) if len(inc) else 0,
                 "hors": int((df.Statut == "Hors planning").sum()) if len(df) else 0}
    top_retards = sf[sf.Retards > 0].sort_values("Minutes de retard", ascending=False).head(8).to_dict("records") if not sf.empty else []
    top_abs = sf[sf.Absences > 0].sort_values("Absences", ascending=False).head(8).to_dict("records") if not sf.empty else []
    return page("tableau.html", ctx, k=k, jours=json.dumps(jours), dep=dep, services=services, service=service, mode=mode,
                a_traiter=a_traiter, top_retards=top_retards, top_abs=top_abs, alertes=alertes, modes=presence.MODES)


# =================================================================== présences
VUES = {"jour": "Jour par jour", "grille": "Grille agent × jour", "shift": "Par shift", "mensuel": "Synthèse par agent",
        "service": "Par département", "brut": "Pointages bruts"}
STATUTS_FILTRE = ["À l'heure", "Retard", "Départ anticipé", "Retard + départ anticipé", "Entrée manquante", "Sortie manquante",
                  "Absent", "Absence justifiée", "Férié", "Hors planning"]


def _presences(ctx: dict, vue: str, service: str, statut: str, horaire: str, q: str, jour: str) -> tuple[pd.DataFrame, dict]:
    """Tableau de la vue demandée (déjà filtré) + infos annexes."""
    org = ctx["org"]
    d, s, _ = calculs.calcul(org, ctx["debut"], ctx["fin"])
    info = {"services": sorted({x or "(Sans service)" for x in d.Service}) if not d.empty else [],
            "horaires": sorted({x for x in d.Horaire if x}) if not d.empty else []}
    if vue == "brut":
        p = base.pointages(org, ctx["debut"], ctx["fin"])
        p = p[(p.Horodatage.dt.date >= ctx["debut"]) & (p.Horodatage.dt.date <= ctx["fin"])]
        if service:
            p = p[p.Service.replace("", "(Sans service)") == service]
        if q:
            p = p[p.Nom.str.contains(q, case=False, na=False, regex=False) | p.ID.str.contains(q, case=False, na=False, regex=False)]
        if jour:
            p = p[p.Horodatage.dt.date == dt.date.fromisoformat(jour)]
        t = pd.DataFrame({"Nom": p.Nom, "ID": p.ID, "Service": p.Service, "Date": p.Horodatage.dt.strftime("%d/%m/%Y"),
                          "Heure": p.Horodatage.dt.strftime("%H:%M:%S"), "Lecteur": p.Terminal, "Sens": p.Sens,
                          "Source": p.Fichier.str.replace(r"^\d{8}_\d{6}_", "", regex=True)})
        return t.sort_values(["Date", "Heure", "Nom"]).reset_index(drop=True), info
    if d.empty:
        return pd.DataFrame(), info
    x = d
    if service:
        x = x[x.Service.replace("", "(Sans service)") == service]
    if horaire:
        x = x[x.Horaire == horaire]
    if q:
        x = x[x.Nom.str.contains(q, case=False, na=False, regex=False) | x.ID.str.contains(q, case=False, na=False, regex=False)]
    if jour:
        x = x[x._date == dt.date.fromisoformat(jour)]
    if vue == "jour":
        if statut:
            x = x[x.Statut == statut]
        t = presence.detail_affichage(x)
        return t, info
    if vue == "grille":
        if x.empty:
            return pd.DataFrame(), info
        g = x.assign(cell=[(f"{e or '??'} → {s_ or '??'}" if st not in ("Absent", "Absence justifiée", "Férié") else st)
                           for e, s_, st in zip(x["Entrée"], x.Sortie, x.Statut)],
                     col=x._date.map(lambda v: f"{['Lu','Ma','Me','Je','Ve','Sa','Di'][v.weekday()]} {v:%d/%m}"),
                     gr=x.Statut.map(calculs.GROUPE))
        dates = sorted(x._date.unique())
        cols = [f"{['Lu','Ma','Me','Je','Ve','Sa','Di'][v.weekday()]} {v:%d/%m}" for v in dates]
        piv = g.pivot_table(index=["Nom", "ID", "Service"], columns="col", values="cell", aggfunc="first").reindex(columns=cols).fillna("")
        cls = g.pivot_table(index=["Nom", "ID", "Service"], columns="col", values="gr", aggfunc="first").reindex(columns=cols).fillna("")
        stats = g.groupby(["Nom", "ID", "Service"]).agg(**{
            "Présents": ("Statut", lambda v: int((~v.isin(["Absent", "Absence justifiée", "Férié"])).sum())),
            "Absents": ("Statut", lambda v: int((v == "Absent").sum())),
            "Retards": ("Statut", lambda v: int(v.isin(["Retard", "Retard + départ anticipé"]).sum()))})
        t = piv.join(stats).reset_index()
        cls = cls.reset_index()
        ordre = _ordre(t.assign(_i=range(len(t))))["_i"].tolist()
        t = t.iloc[ordre].reset_index(drop=True)
        info["classes"] = cls.iloc[ordre][cols].values.tolist()
        info["jours_cols"] = cols
        return t, info
    plan = x[x.Statut != "Hors planning"]
    if vue == "shift":
        return shift.synthese_par_shift(plan, base.projet(org)), info
    ids = set(x.ID)
    sx = s[s.ID.isin(ids)] if not s.empty else s
    if vue == "mensuel":
        cols = ["Nom", "ID", "Service", "Horaire", "Jours prévus", "Jours présents", "Absences justifiées", "Fériés", "Absences", "À justifier",
                "Retards", "Minutes de retard", "Départs anticipés", "Hors planning", "Heures travaillées", "Heures sup", "Taux de présence %"]
        return sx[[c for c in cols if c in sx.columns]].reset_index(drop=True), info
    if vue == "service":
        return presence.par_departement(sx), info
    return pd.DataFrame(), info


def _ordre(t: pd.DataFrame) -> pd.DataFrame:
    """Agents nommés et rattachés à un département d'abord, les « Sans nom / sans service » à la fin."""
    if t.empty or "Nom" not in t.columns:
        return t
    cle = (t.Nom.fillna("").isin(["", "(Sans nom)"]).astype(int).astype(str) + t.get("Service", pd.Series("", index=t.index)).fillna("").eq("").astype(int).astype(str)
           + t.get("Service", pd.Series("", index=t.index)).fillna("") + "|" + t.Nom.fillna(""))
    return t.loc[cle.sort_values(kind="stable").index].reset_index(drop=True)


@app.get("/presences", response_class=HTMLResponse)
def presences(request: Request, vue: str = "jour", service: str = "", statut: str = "", horaire: str = "", q: str = "", jour: str = "",
              page_: int = 1):
    ctx = contexte(request)
    vue = vue if vue in VUES else "jour"
    t, info = _presences(ctx, vue, service, statut, horaire, q, jour)
    if vue in ("jour", "mensuel"):
        t = _ordre(t)
    par_page = 50 if vue == "grille" else 200
    total = len(t)
    pages = max(1, (total + par_page - 1) // par_page)
    page_ = min(max(1, page_), pages)
    morceau = t.iloc[(page_ - 1) * par_page: page_ * par_page]
    classes = info.get("classes", [])[(page_ - 1) * par_page: page_ * par_page] if vue == "grille" else []
    params = urlencode({k: v for k, v in {"vue": vue, "service": service, "statut": statut, "horaire": horaire, "q": q, "jour": jour}.items() if v})
    jours = [(x.isoformat(), x.strftime("%d/%m/%Y")) for x in pd.date_range(ctx["debut"], ctx["fin"]).date]
    return page("presences.html", ctx, vue=vue, vues=VUES, cols=[c for c in t.columns if not str(c).startswith("_")],
                lignes=morceau.to_dict("records"), classes=classes, jours_cols=info.get("jours_cols", []), total=total, page_=page_,
                pages=pages, params=params, services=info["services"], horaires=info["horaires"], statuts=STATUTS_FILTRE,
                service=service, statut=statut, horaire=horaire, q=q, jour=jour, jours=jours)


@app.get("/presences/export")
def presences_export(request: Request, vue: str = "jour", service: str = "", statut: str = "", horaire: str = "", q: str = "", jour: str = ""):
    ctx = contexte(request)
    vue = vue if vue in VUES else "jour"
    t, _ = _presences(ctx, vue, service, statut, horaire, q, jour)
    filtres = ", ".join(f"{k} : {v}" for k, v in {"département": service, "statut": statut, "horaire": horaire, "recherche": q, "jour": jour}.items() if v)
    titre = f"{ctx['org_nom']} – {VUES[vue]} – {ctx['periode_lib']}"
    feuilles = [(VUES[vue], t, filtres or "Tous les agents")]
    if vue == "jour":  # export complet : on ajoute la grille et la synthèse
        g, _ = _presences(ctx, "grille", service, "", horaire, q, jour)
        m, _ = _presences(ctx, "mensuel", service, "", horaire, q, jour)
        sh, _ = _presences(ctx, "shift", service, "", horaire, q, jour)
        feuilles += [("Grille", g, "HH:MM → HH:MM ; ?? = pointage manquant"), ("Synthèse par agent", m, ""), ("Par shift", sh, "")]
    contenu = calculs.excel_bytes(feuilles, titre)
    return xlsx(contenu, f"presences_{vue}_{re.sub(r'[^A-Za-z0-9]+', '_', ctx['org_nom'])}_{ctx['cle']}.xlsx")


# ============================================================ indicateurs RH
@app.get("/indicateurs", response_class=HTMLResponse)
def indicateurs_page(request: Request, n: int = 3, service: str = ""):
    ctx = contexte(request)
    n = n if n in (1, 3, 6, 12) else 3
    res = indicateurs.calculer(ctx["org"], ctx["fin"], n)
    ag, dep, evo = res["agents"], res["departements"], res["evolution"]
    k = {}
    if not ag.empty:
        x = ag if not service else ag[ag.Service == service]
        dus = int(x["Jours dus"].sum())
        k = {"absenteisme": round(100 * x["Jours d'absence"].sum() / dus, 1) if dus else 0,
             "presence": round(100 * x["Jours présents"].sum() / dus, 1) if dus else 0,
             "surveiller": int((x["Indice de Bradford"] >= 51).sum()), "action": int((x["Indice de Bradford"] >= 400).sum()),
             "hs": round(float(x["Heures au-delà du shift"].sum())), "agents": len(x)}
        ag = x
    bradford = ag[ag["Indice de Bradford"] > 0].sort_values("Indice de Bradford", ascending=False).head(25).to_dict("records") if not ag.empty else []
    hs = ag[ag["Heures au-delà du shift"] > 0].sort_values("Heures au-delà du shift", ascending=False).head(15).to_dict("records") if not ag.empty else []
    du, au = res["mois"][0][0], res["mois"][-1][1]
    return page("indicateurs.html", ctx, n=n, k=k, dep=dep.to_dict("records"), evo=evo.to_dict("records"),
                evo_json=json.dumps(evo.to_dict("records")), dep_json=json.dumps(dep[["Service", "Taux d'absentéisme %", "Taux de présence %"]].to_dict("records")) if not dep.empty else "[]",
                bradford=bradford, hs=hs, service=service, services=sorted(set(res["agents"].Service)) if not res["agents"].empty else [],
                plage=f"du {date_fr(du)} au {date_fr(min(au, ctx['fin']))}", seuils=indicateurs.SEUILS_BRADFORD)


@app.get("/indicateurs/export")
def indicateurs_export(request: Request, n: int = 3):
    ctx = contexte(request)
    n = n if n in (1, 3, 6, 12) else 3
    res = indicateurs.calculer(ctx["org"], ctx["fin"], n)
    titre = f"Indicateurs RH – {ctx['org_nom']} – {n} mois jusqu'à {ctx['periode_lib']}"
    note = "Bradford = (nombre d'épisodes d'absence)² × jours d'absence. Seuils usuels : 51 à surveiller, 125 entretien, 400 action."
    contenu = calculs.excel_bytes([("Évolution", res["evolution"], titre), ("Départements", res["departements"], "Classés du plus faible absentéisme au plus fort"),
                                   ("Agents", res["agents"].sort_values("Indice de Bradford", ascending=False), note)], "Indicateurs RH")
    return xlsx(contenu, f"indicateurs_{re.sub(r'[^A-Za-z0-9]+', '_', ctx['org_nom'])}_{ctx['cle']}_{n}mois.xlsx")


# ======================================================== fiches PDF
def _fiches(ctx: dict, ids: list[str]) -> bytes:
    org = ctx["org"]
    d, s, _ = calculs.calcul(org, ctx["debut"], ctx["fin"])
    synth = s.set_index("ID").to_dict("index") if not s.empty else {}
    pdf = fiche_pdf.nouveau(ctx["u"].get("nom") or ctx["u"]["login"])
    for ident in ids:
        a = base.agent(org, ident)
        if not a:
            continue
        jours = d[d.ID == ident] if not d.empty else d
        ph = base.photo(org, ident)
        fiche_pdf.ajouter_fiche(pdf, ctx["org_nom"], ctx["periode_lib"], a, jours, synth.get(ident), str(ph) if ph else None)
    return fiche_pdf.octets(pdf)


def _pdf(contenu: bytes, nom: str) -> Response:
    return Response(contenu, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{nom}"'})


# ================================================================ rapports RH
def _donnees_rapport(ctx: dict, service: str, q: str, jour: str):
    j = None
    if jour:
        try:
            j = dt.date.fromisoformat(jour)
        except ValueError:
            j = None
    return rapports_rh.donnees(ctx["org"], ctx["debut"], ctx["fin"], service, q, j)


def _nom_fichier(ctx: dict, cle: str) -> str:
    return f"{cle}_{re.sub(r'[^A-Za-z0-9]+', '_', ctx['org_nom'])}_{ctx['cle']}"


@app.get("/rapports", response_class=HTMLResponse)
def rapports_page(request: Request):
    ctx = contexte(request, "rapports")
    if not ctx["org"]:
        return page("vide.html", ctx)
    d, s, _ = calculs.calcul(ctx["org"], ctx["debut"], ctx["fin"])
    services = sorted({x or "(Sans service)" for x in d.Service}) if not d.empty else []
    return page("rapports.html", ctx, catalogue=rapports_rh.CATALOGUE, services=services,
                nb=dict(agents=len(s), jours=int(d._date.nunique()) if not d.empty else 0))


@app.get("/rapports/pack.xlsx")
def rapports_pack(request: Request, service: str = "", q: str = ""):
    ctx = contexte(request, "rapports")
    D = _donnees_rapport(ctx, service, q, "")
    titre = f"{ctx['org_nom']} – {ctx['periode_lib']}{' – ' + service if service else ''}"
    feuilles = []
    for cle in ("recap_agent", "grille", "recap_departement", "evolution", "retards", "departs", "incomplets", "absences",
                "justifiees", "heures", "heures_sup", "hors_planning", "ponctualite", "assiduite", "premier_dernier", "par_lecteur"):
        t, note = rapports_rh.produire(cle, D)
        feuilles.append((rapports_rh.RAPPORTS[cle]["titre"][:31], t if not t.empty else pd.DataFrame({"Information": [note]}), note))
    base.tracer(qui(ctx), ctx["org"], f"Export du dossier complet de rapports {ctx['cle']}")
    return xlsx(calculs.excel_bytes(feuilles, titre), _nom_fichier(ctx, "rapports_rh") + ".xlsx")


@app.get("/rapports/{cle}", response_class=HTMLResponse)
def rapport_page(request: Request, cle: str, service: str = "", q: str = "", jour: str = "", page_: int = 1):
    ctx = contexte(request, "rapports")
    if cle not in rapports_rh.RAPPORTS:
        return RedirectResponse("/rapports", 303)
    r = rapports_rh.RAPPORTS[cle]
    D = _donnees_rapport(ctx, service, q, jour)
    t, note = rapports_rh.produire(cle, D)
    services = sorted({x or "(Sans service)" for x in calculs.calcul(ctx["org"], ctx["debut"], ctx["fin"])[0].Service}) if ctx["org"] else []
    par_page = 300
    total = len(t)
    pages = max(1, (total + par_page - 1) // par_page)
    page_ = min(max(1, page_), pages)
    params = urlencode({k: v for k, v in {"service": service, "q": q, "jour": jour}.items() if v})
    jours = [(x.isoformat(), x.strftime("%d/%m/%Y")) for x in pd.date_range(ctx["debut"], ctx["fin"]).date]
    return page("rapport.html", ctx, r=r, cols=list(t.columns), lignes=t.iloc[(page_ - 1) * par_page: page_ * par_page].to_dict("records"),
                note=note, total=total, page_=page_, pages=pages, params=params, services=services, service=service, q=q,
                jour=jour or (D.jour_ref().isoformat() if r["jour"] else ""), jours=jours, autres=rapports_rh.CATALOGUE)


@app.get("/rapports/{cle}/excel")
def rapport_excel(request: Request, cle: str, service: str = "", q: str = "", jour: str = ""):
    ctx = contexte(request, "rapports")
    if cle not in rapports_rh.RAPPORTS:
        return RedirectResponse("/rapports", 303)
    r = rapports_rh.RAPPORTS[cle]
    D = _donnees_rapport(ctx, service, q, jour)
    t, note = rapports_rh.produire(cle, D)
    sous = f"{ctx['org_nom']} – {('le ' + date_fr(D.jour_ref())) if r['jour'] else ctx['periode_lib']}{' – ' + service if service else ''}"
    base.tracer(qui(ctx), ctx["org"], f"Export Excel du rapport « {r['titre']} »")
    return xlsx(calculs.excel_bytes([(r["titre"][:31], t, f"{sous}. {note}")], r["titre"]), _nom_fichier(ctx, cle) + ".xlsx")


@app.get("/rapports/{cle}/pdf")
def rapport_pdf(request: Request, cle: str, service: str = "", q: str = "", jour: str = ""):
    ctx = contexte(request, "rapports")
    if cle not in rapports_rh.RAPPORTS:
        return RedirectResponse("/rapports", 303)
    r = rapports_rh.RAPPORTS[cle]
    D = _donnees_rapport(ctx, service, q, jour)
    t, note = rapports_rh.produire(cle, D)
    sous = f"{('Le ' + date_fr(D.jour_ref())) if r['jour'] else ctx['periode_lib'].capitalize()}{' · ' + service if service else ''}{' · ' + q if q else ''}"
    contenu = fiche_pdf.tableau(r["titre"], sous, ctx["org_nom"], t, note, ctx["u"].get("nom") or qui(ctx))
    return _pdf(contenu, _nom_fichier(ctx, cle) + ".pdf")


@app.get("/agents/{ident}/fiche.pdf")
def fiche_agent_pdf(request: Request, ident: str):
    ctx = contexte(request)
    base.tracer(qui(ctx), ctx["org"], f"Fiche de présence PDF de {ident} ({ctx['cle']})")
    return _pdf(_fiches(ctx, [ident]), f"fiche_presence_{re.sub(r'[^A-Za-z0-9]+', '_', ident)}_{ctx['cle']}.pdf")


@app.get("/presences/fiches.pdf")
def fiches_pdf(request: Request, service: str = ""):
    ctx = contexte(request)
    d, s, _ = calculs.calcul(ctx["org"], ctx["debut"], ctx["fin"])
    if s.empty:
        flash(request, "Aucune donnée sur la période.", "erreur")
        return RedirectResponse("/presences", 303)
    x = s if not service else s[s.Service.replace("", "(Sans service)") == service]
    x = x.assign(_k=x.Nom.isin(["", "(Sans nom)"])).sort_values(["_k", "Service", "Nom"])
    base.tracer(qui(ctx), ctx["org"], f"Fiches de présence PDF ({len(x)} agents, {service or 'tous départements'}, {ctx['cle']})")
    nom = re.sub(r"[^A-Za-z0-9]+", "_", service or "tous")
    return _pdf(_fiches(ctx, x.ID.tolist()), f"fiches_presence_{nom}_{ctx['cle']}.pdf")


# =================================================================== anomalies
@app.get("/anomalies", response_class=HTMLResponse)
def anomalies(request: Request, type: str = "", service: str = "", q: str = "", etat: str = "a_valider", page_: int = 1):
    ctx = contexte(request)
    org = ctx["org"]
    d, s, _ = calculs.calcul(org, ctx["debut"], ctx["fin"])
    pr = base.projet(org)
    an = calculs.anomalies(d, pr)
    compte = {"tout": 0, "sortie": 0, "entree": 0}
    lignes, services, total = [], [], 0
    if not an.empty:
        services = sorted({x or "(Sans service)" for x in an.Service})
        x = an
        if etat == "a_valider":
            x = x[x["Décision"] == "À justifier"]
        elif etat == "tranchees":
            x = x[x["Décision"] != "À justifier"]
        if service:
            x = x[x.Service.replace("", "(Sans service)") == service]
        if q:
            x = x[x.Nom.str.contains(q, case=False, na=False, regex=False) | x.ID.str.contains(q, case=False, na=False, regex=False)]
        compte = {"tout": len(x), "sortie": int((x.Statut == "Sortie manquante").sum()), "entree": int((x.Statut == "Entrée manquante").sum())}
        if type == "sortie":
            x = x[x.Statut == "Sortie manquante"]
        elif type == "entree":
            x = x[x.Statut == "Entrée manquante"]
        elif type == "valider":
            x = x[x.Recommandation == "Valider"]
        total = len(x)
        x = x.assign(_sv=x.Service.eq("")).sort_values(["_date", "_sv", "Service", "Nom"])
        page_ = max(1, page_)
        lignes = x.iloc[(page_ - 1) * 100: page_ * 100].to_dict("records")
    params = {k: v for k, v in {"type": type, "service": service, "q": q, "etat": etat}.items() if v}
    return page("anomalies.html", ctx, lignes=lignes, compte=compte, total=total, services=services, type=type, service=service, q=q,
                etat=etat, page_=page_, pages=max(1, (total + 99) // 100), params=urlencode(params),
                nb_valider=int((an.Recommandation == "Valider").sum()) if not an.empty and "Recommandation" in an else 0)


@app.get("/anomalies/detail", response_class=HTMLResponse)
def anomalie_detail(request: Request, cle: str):
    ctx = contexte(request)
    org = ctx["org"]
    ident, jour = cle.split("|")
    d, _, _ = calculs.calcul(org, ctx["debut"], ctx["fin"])
    an = calculs.anomalies(d, base.projet(org))
    r = an[an["Clé"] == cle]
    if r.empty:
        return HTMLResponse("<p class='muet'>Journée introuvable (déjà traitée ?).</p>")
    r = r.iloc[0].to_dict()
    jour_d = dt.date.fromisoformat(jour)
    p = base.pointages(org, jour_d, jour_d, ident)
    h = base.projet(org).horaire(r["Horaire"])
    garder = [jour_d, jour_d + dt.timedelta(days=1)] if h and h.nuit else [jour_d]
    p = p[p.Horodatage.dt.date.isin(garder)]
    dec = base.decisions(org).get((ident, jour))
    return page("anomalie_detail.html", ctx, a_photo=bool(base.photo(org, ident)), r=r, pointages=p.to_dict("records"), dec=dec, jour=jour_d)


@app.post("/anomalies/decider")
async def anomalies_decider(request: Request):
    ctx = contexte(request, "decider")
    f = await request.form()
    cles = f.getlist("cle")
    action = f.get("action")
    motif = (f.get("motif") or "").strip()
    if f.get("tout_recommande"):
        d, _, _ = calculs.calcul(ctx["org"], ctx["debut"], ctx["fin"])
        an = calculs.anomalies(d, base.projet(ctx["org"]))
        cles = an[(an["Décision"] == "À justifier") & (an.Recommandation == "Valider")]["Clé"].tolist()
        action = "valider"
        motif = motif or "Suggestion acceptée (habitude de l'agent)"
    if not cles:
        flash(request, "Aucune ligne sélectionnée.", "erreur")
        return retour(request, "/anomalies")
    val = {"valider": True, "refuser": False, "annuler": None}.get(action)
    choix = [(c.split("|")[0], dt.date.fromisoformat(c.split("|")[1]), val) for c in cles]
    base.enregistrer_validations(ctx["org"], choix, qui(ctx), motif)
    lib = {"valider": "validée(s) en présence", "refuser": "validée(s) en absence", "annuler": "remise(s) à justifier"}[action]
    base.tracer(qui(ctx), ctx["org"], f"{len(choix)} journée(s) {lib}{' – ' + motif if motif else ''}")
    flash(request, f"{len(choix)} journée(s) {lib}.")
    return retour(request, "/anomalies")


@app.post("/anomalies/pointage")
def anomalies_pointage(request: Request, cle: str = Form(...), heure: str = Form(...), sens: str = Form(...), motif: str = Form(...)):
    ctx = contexte(request, "decider")
    ident, jour = cle.split("|")
    m = en_minutes(heure)
    if m is None or not motif.strip():
        flash(request, "Heure (HH:MM) et motif obligatoires pour une saisie manuelle.", "erreur")
        return retour(request, "/anomalies")
    quand = dt.datetime.combine(dt.date.fromisoformat(jour), dt.time(m // 60, m % 60))
    a = base.agent(ctx["org"], ident)
    h = base.projet(ctx["org"]).horaire(a["horaire"]) if a else None
    if sens == "Sortie" and h and h.nuit and m < h.d:
        quand += dt.timedelta(days=1)  # sortie d'un shift de nuit : le lendemain matin
    base.pointage_manuel(ctx["org"], ident, quand, sens, qui(ctx), motif.strip())
    base.tracer(qui(ctx), ctx["org"], f"Pointage manuel {sens.lower()} {ident} le {date_fr(quand.date())} à {heure} – {motif.strip()}")
    flash(request, f"Pointage de {sens.lower()} ajouté pour {ident} ({date_fr(quand.date())} {heure}).")
    return retour(request, "/anomalies")


# ===================================================================== agents
@app.get("/agents", response_class=HTMLResponse)
def agents(request: Request, service: str = "", mode: str = "", q: str = ""):
    ctx = contexte(request)
    org = ctx["org"]
    a = base.agents(org)
    services = sorted({x or "(Sans service)" for x in a.Service}) if not a.empty else []
    x = a
    if service:
        x = x[x.Service.replace("", "(Sans service)") == service]
    if mode:
        x = x[x.Mode == mode]
    if q:
        x = x[x.Nom.str.contains(q, case=False, na=False, regex=False) | x.ID.str.contains(q, case=False, na=False, regex=False)]
    stats = {"total": len(a), "suivis": int((a.Mode == presence.SUIVI).sum()) if len(a) else 0,
             "auto": int((a.Mode == presence.AUTO).sum()) if len(a) else 0, "inactifs": int((~a.Actif).sum()) if len(a) else 0}
    return page("agents.html", ctx, photos=base.ids_avec_photo(org), agents=x.to_dict("records"), services=services, service=service, mode=mode, q=q, stats=stats,
                horaires=[h["nom"] for h in base.horaires(org)], modes=presence.MODES, jours_types=["Lun-Ven", "Lun-Sam", "7j/7", "Sam, Dim"])


@app.post("/agents/modifier")
async def agents_modifier(request: Request):
    ctx = contexte(request, "agents")
    f = await request.form()
    org = ctx["org"]
    a = base.agents(org).set_index("ID")
    ids = f.getlist("id")
    if f.get("groupe"):
        cibles = [i for i in f.getlist("sel") if i in a.index]
        if not cibles:
            flash(request, "Cochez au moins un agent.", "erreur")
            return retour(request, "/agents")
        y = a.loc[cibles].copy()
        for champ, cle in (("Mode", "g_mode"), ("Horaire", "g_horaire"), ("Jours", "g_jours"), ("Service", "g_service")):
            if f.get(cle):
                y[champ] = f.get(cle)
        if f.get("g_actif") in ("0", "1"):
            y["Actif"] = f.get("g_actif") == "1"
        base.enregistrer_agents(org, y.reset_index())
        base.tracer(qui(ctx), org, f"Modification groupée de {len(y)} agent(s)")
        flash(request, f"{len(y)} agent(s) modifié(s).")
        return retour(request, "/agents")
    lignes = []
    for i in ids:
        if i not in a.index:
            continue
        n = dict(ID=i, Nom=f.get(f"nom_{i}", a.at[i, "Nom"]), Service=f.get(f"service_{i}", a.at[i, "Service"]),
                 Mode=f.get(f"mode_{i}", a.at[i, "Mode"]), Taux=a.at[i, "Taux"], Horaire=f.get(f"horaire_{i}", a.at[i, "Horaire"]),
                 Jours=f.get(f"jours_{i}", a.at[i, "Jours"]), Actif=f.get(f"actif_{i}") == "1")
        avant = a.loc[i]
        if any(str(n[c]) != str(avant[c]) for c in ("Nom", "Service", "Mode", "Horaire", "Jours", "Actif")):
            lignes.append(n)
    if lignes:
        base.enregistrer_agents(org, pd.DataFrame(lignes))
        base.tracer(qui(ctx), org, f"Modification de {len(lignes)} agent(s) : {', '.join(l['ID'] for l in lignes[:10])}")
    flash(request, f"{len(lignes)} agent(s) enregistré(s)." if lignes else "Aucun changement.")
    return retour(request, "/agents")


@app.post("/agents/import")
async def agents_import(request: Request, fichier: UploadFile = File(...)):
    ctx = contexte(request, "agents")
    from rapports import import_agents
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / Path(fichier.filename or "agents.xlsx").name
        p.write_bytes(await fichier.read())
        try:
            n = base.enregistrer_agents(ctx["org"], import_agents.lire(str(p), base.agents(ctx["org"])))
            base.tracer(qui(ctx), ctx["org"], f"Import de {n} agent(s) depuis {fichier.filename}")
            flash(request, f"{n} agent(s) créés ou mis à jour.")
        except Exception as e:  # noqa: BLE001
            flash(request, str(e), "erreur")
    return RedirectResponse("/agents", 303)


@app.get("/agents/export")
def agents_export(request: Request):
    ctx = contexte(request)
    a = base.agents(ctx["org"])
    return xlsx(calculs.excel_bytes([("Agents", a, "Modifiez puis réimportez dans la page Agents")], f"Agents – {ctx['org_nom']}"), "agents.xlsx")


@app.get("/photos/{ident}")
def photo_agent(request: Request, ident: str):
    ctx = contexte(request)
    f = base.photo(ctx["org"], ident)
    if not f:
        return Response(status_code=404)
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


@app.post("/agents/photos")
async def agents_photos(request: Request, fichiers: list[UploadFile] = File(...)):
    """Photos en lot : images ou dossier compressé (.zip), chaque fichier nommé par le matricule (ou le nom) de l'agent."""
    import io
    import unicodedata
    import zipfile
    ctx = contexte(request, "agents")
    org = ctx["org"]
    a = base.agents(org)
    norm = lambda t: re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFD", str(t)).encode("ascii", "ignore").decode().lower()).strip()  # noqa: E731
    par_id = {norm(i): i for i in a.ID}
    par_nom = {}
    for i, n in zip(a.ID, a.Nom):
        if n and n != "(Sans nom)":
            par_nom.setdefault(norm(n), []).append(i)
    images = []
    for f in fichiers:
        contenu = await f.read()
        nom = Path(f.filename or "").name
        if nom.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(contenu)) as z:
                for info in z.infolist():
                    if not info.is_dir() and Path(info.filename).suffix.lower() in base.EXT_PHOTOS:
                        images.append((Path(info.filename).name, z.read(info)))
        elif Path(nom).suffix.lower() in base.EXT_PHOTOS:
            images.append((nom, contenu))
    faites, inconnues = 0, []
    for nom, contenu in images:
        cle = norm(Path(nom).stem)
        ident = par_id.get(cle) or par_id.get(cle.lstrip("0")) or (par_nom.get(cle, [None])[0] if len(par_nom.get(cle, [])) == 1 else None)
        if not ident:
            inconnues.append(nom)
            continue
        try:
            base.enregistrer_photo(org, ident, contenu)
            faites += 1
        except ValueError:
            inconnues.append(nom)
    base.tracer(qui(ctx), org, f"Import de {faites} photo(s)")
    flash(request, f"{faites} photo(s) enregistrée(s).")
    if inconnues:
        flash(request, f"{len(inconnues)} fichier(s) sans agent correspondant ou illisible(s) : {', '.join(inconnues[:15])}{'…' if len(inconnues) > 15 else ''}", "attention")
    return RedirectResponse("/agents", 303)


@app.post("/agents/{ident}/photo")
async def agent_photo(request: Request, ident: str, fichier: UploadFile = File(...)):
    ctx = contexte(request, "agents")
    try:
        base.enregistrer_photo(ctx["org"], ident, await fichier.read())
        base.tracer(qui(ctx), ctx["org"], f"Photo de l'agent {ident} mise à jour")
        flash(request, "Photo enregistrée.")
    except ValueError as e:
        flash(request, str(e), "erreur")
    return RedirectResponse(f"/agents/{ident}", 303)


@app.post("/agents/{ident}/photo/supprimer")
def agent_photo_supprimer(request: Request, ident: str):
    ctx = contexte(request, "agents")
    base.supprimer_photo(ctx["org"], ident)
    base.tracer(qui(ctx), ctx["org"], f"Photo de l'agent {ident} supprimée")
    return RedirectResponse(f"/agents/{ident}", 303)


@app.post("/agents/purger")
def agents_purger(request: Request):
    ctx = contexte(request, "agents")
    n = base.supprimer_agents_sans_pointages(ctx["org"])
    base.tracer(qui(ctx), ctx["org"], f"Suppression de {n} agent(s) sans pointage")
    flash(request, f"{n} agent(s) sans pointage supprimé(s).")
    return RedirectResponse("/agents", 303)


@app.get("/agents/{ident}", response_class=HTMLResponse)
def fiche(request: Request, ident: str):
    ctx = contexte(request)
    org = ctx["org"]
    a = base.agent(org, ident)
    if not a:
        flash(request, "Agent introuvable.", "erreur")
        return RedirectResponse("/agents", 303)
    d, s, _ = calculs.calcul(org, ctx["debut"], ctx["fin"])
    j = d[d.ID == ident] if not d.empty else d
    sa = s[s.ID == ident].iloc[0].to_dict() if not s.empty and (s.ID == ident).any() else None
    debut = ctx["debut"]
    cases = [{"vide": True}] * debut.weekday()
    par_jour = {r["_date"]: r for r in j.to_dict("records")} if not j.empty else {}
    x = debut
    while x <= ctx["fin"]:
        r = par_jour.get(x)
        cases.append({"jour": x.day, "g": calculs.GROUPE.get(r["Statut"], "") if r else "repos",
                      "texte": (f"{r['Entrée'] or '?'}–{r['Sortie'] or '?'}" if r and r["Statut"] not in ("Absent", "Absence justifiée", "Férié")
                                else (r["Statut"] if r else "")), "titre": f"{date_fr(x)} : {r['Décision'] if r else 'non planifié'}"})
        x += dt.timedelta(days=1)
    arrivees = [{"j": r["_date"].strftime("%d/%m"), "e": r["Entrée"], "s": r["Sortie"]} for r in j.to_dict("records")
                if r["Statut"] in presence.PRESENT] if not j.empty else []
    detail = presence.detail_affichage(j).to_dict("records") if not j.empty else []
    return page("fiche.html", ctx, a=a, sa=sa, a_photo=bool(base.photo(org, ident)), cases=cases, arrivees=json.dumps(arrivees), detail=detail,
                conges=base.conges(org, ident), horaires=[h["nom"] for h in base.horaires(org)], modes=presence.MODES,
                types_conges=list(base.TYPES_CONGES))


@app.post("/agents/{ident}")
def fiche_post(request: Request, ident: str, nom: str = Form(""), service: str = Form(""), mode: str = Form(...),
               horaire: str = Form(""), jours: str = Form("Lun-Ven"), actif: str = Form("0")):
    ctx = contexte(request, "agents")
    base.enregistrer_agents(ctx["org"], pd.DataFrame([dict(ID=ident, Nom=nom, Service=service, Mode=mode, Horaire=horaire,
                                                           Jours=jours, Actif=actif == "1")]))
    base.tracer(qui(ctx), ctx["org"], f"Fiche agent {ident} modifiée ({mode}, horaire {horaire}, {jours})")
    flash(request, "Fiche enregistrée.")
    return retour(request)


# =================================================================== horaires
@app.get("/horaires", response_class=HTMLResponse)
def horaires(request: Request):
    ctx = contexte(request)
    org = ctx["org"]
    a = base.agents(org)
    compte = a.Horaire.value_counts().to_dict() if not a.empty else {}
    hs = base.horaires(org)
    for h in hs:
        hh = Horaire(**{k: h[k] for k in ("nom", "debut", "fin")})
        h["duree"] = duree(hh.f - hh.d)
        h["nuit"] = hh.nuit
        h["agents"] = compte.get(h["nom"], 0)
    return page("horaires.html", ctx, horaires=hs, reglages=base.organisation(org)["reglages"])


@app.post("/horaires")
def horaires_post(request: Request, nom: str = Form(...), debut: str = Form(...), fin: str = Form(...), service: str = Form(""),
                  entree_de: str = Form(""), entree_a: str = Form(""), sortie_de: str = Form(""), sortie_a: str = Form(""),
                  ancien: str = Form("")):
    ctx = contexte(request, "horaires")
    if en_minutes(debut) is None or en_minutes(fin) is None or not nom.strip():
        flash(request, "Nom, début et fin (HH:MM) obligatoires.", "erreur")
        return RedirectResponse("/horaires", 303)
    base.enregistrer_horaire(ctx["org"], Horaire(nom.strip(), debut, fin, service, entree_de, entree_a, sortie_de, sortie_a), ancien or None)
    base.tracer(qui(ctx), ctx["org"], f"Horaire {nom} enregistré ({debut}-{fin})")
    flash(request, f"Horaire « {nom} » enregistré.")
    return RedirectResponse("/horaires", 303)


@app.post("/horaires/supprimer")
def horaires_supprimer(request: Request, nom: str = Form(...)):
    ctx = contexte(request, "horaires")
    base.supprimer_horaire(ctx["org"], nom)
    base.tracer(qui(ctx), ctx["org"], f"Horaire {nom} supprimé")
    flash(request, f"Horaire « {nom} » supprimé.")
    return RedirectResponse("/horaires", 303)


# ================================================================= calendrier
@app.get("/calendrier", response_class=HTMLResponse)
def calendrier(request: Request):
    ctx = contexte(request)
    org = ctx["org"]
    a = base.agents(org)
    return page("calendrier.html", ctx, feries=base.feries(org), conges=base.conges(org), types=base.TYPES_CONGES,
                agents=a[["ID", "Nom", "Service"]].to_dict("records"))


@app.post("/feries")
def feries_post(request: Request, date: str = Form(...), libelle: str = Form(...)):
    ctx = contexte(request, "calendrier")
    base.ajouter_ferie(ctx["org"], dt.date.fromisoformat(date), libelle.strip())
    base.tracer(qui(ctx), ctx["org"], f"Jour férié {date} ({libelle})")
    flash(request, "Jour férié ajouté.")
    return RedirectResponse("/calendrier", 303)


@app.post("/feries/supprimer")
def feries_supprimer(request: Request, date: str = Form(...)):
    ctx = contexte(request, "calendrier")
    base.supprimer_ferie(ctx["org"], date)
    base.tracer(qui(ctx), ctx["org"], f"Jour férié {date} supprimé")
    return RedirectResponse("/calendrier", 303)


@app.post("/conges")
def conges_post(request: Request, ident: str = Form(...), du: str = Form(...), au: str = Form(...), type: str = Form(...),
                motif: str = Form("")):
    ctx = contexte(request, "calendrier")
    ident = ident.split(" ")[0].strip()
    d, f = dt.date.fromisoformat(du), dt.date.fromisoformat(au)
    if f < d or not base.agent(ctx["org"], ident):
        flash(request, "Agent inconnu ou dates incohérentes.", "erreur")
        return retour(request, "/calendrier")
    base.ajouter_conge(ctx["org"], ident, d, f, type, motif.strip(), qui(ctx))
    base.tracer(qui(ctx), ctx["org"], f"{type} pour {ident} du {date_fr(d)} au {date_fr(f)}")
    flash(request, f"{type} enregistré pour {ident}.")
    return retour(request, "/calendrier")


@app.post("/conges/supprimer")
def conges_supprimer(request: Request, num: int = Form(...)):
    ctx = contexte(request, "calendrier")
    base.supprimer_conge(ctx["org"], num)
    base.tracer(qui(ctx), ctx["org"], f"Absence justifiée n°{num} supprimée")
    return retour(request, "/calendrier")


@app.get("/imports", response_class=HTMLResponse)
def imports(request: Request):
    ctx = contexte(request, "importer")
    org = ctx["org"]
    attente = request.session.get("a_mapper")
    mapping = None
    if attente and Path(attente[0]).exists():
        mapping = _formulaire_mapping(attente[0], attente[1], request.query_params)
    fs = base.fichiers(org)
    for f in fs:
        f["origine"] = re.sub(r"^\d{8}_\d{6}_", "", f["fichier"])
    return page("imports.html", ctx, fichiers=fs, mapping=mapping, roles=imp.ROLES)


def _formulaire_mapping(chemin: str, nom: str, q) -> dict:
    feuilles = imp.charger(chemin)
    noms = list(feuilles)
    feuille = q.get("feuille") if q.get("feuille") in noms else noms[0]
    df = feuilles[feuille]
    c = imp.analyser(chemin)
    ligne = int(q.get("ligne") or ((c.ligne_entete + 1) if c and c.feuille == feuille and c.ligne_entete >= 0 else 1))
    entete = [str(x) for x in df.iloc[ligne - 1].tolist()] if 0 < ligne <= len(df) else []
    apercu = df.head(12).astype(object).where(df.head(12).notna(), "").astype(str).values.tolist()
    colonnes = [(i, f"{imp.lettre(i)} – {entete[i][:30] if i < len(entete) else ''}") for i in range(df.shape[1])]
    choisis = c.colonnes if c and c.feuille == feuille else {}
    return {"chemin": chemin, "nom": nom, "feuilles": noms, "feuille": feuille, "ligne": ligne, "apercu": apercu,
            "lettres": [imp.lettre(i) for i in range(df.shape[1])], "colonnes": colonnes, "choisis": choisis}


@app.post("/imports")
async def imports_post(request: Request, fichiers: list[UploadFile] = File(...)):
    ctx = contexte(request, "importer")
    org = ctx["org"]
    dossier = base.DOSSIER / "imports" / str(org)
    dossier.mkdir(parents=True, exist_ok=True)
    request.session.pop("a_mapper", None)
    for f in fichiers:
        if not f.filename:
            continue
        propre = re.sub(r"[^\w.\-]+", "_", Path(f.filename).name)
        chemin = dossier / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{propre}"
        chemin.write_bytes(await f.read())
        _importer(request, ctx, str(chemin), f.filename)
    return RedirectResponse("/imports", 303)


def _importer(request: Request, ctx: dict, chemin: str, nom: str, corr=None) -> None:
    org = ctx["org"]
    try:
        t = lecture.type_fichier(chemin) if corr is None else "pointages"
        if t in ("filo", "rapport"):
            flash(request, f"« {nom} » est un rapport déjà calculé : importez les pointages bruts (Access Record, Transaction…).", "erreur")
            return
        ok, ko = lecture.lire_pointages([chemin], {chemin: corr} if corr else None)
    except imp.ImportImpossible:
        request.session["a_mapper"] = [chemin, nom]
        flash(request, f"« {nom} » : colonnes non reconnues automatiquement, indiquez-les ci-dessous.", "attention")
        return
    except Exception as e:  # noqa: BLE001
        flash(request, f"« {nom} » : {e}", "erreur")
        return
    n = base.ajouter_pointages(org, ok)
    na = base.ajouter_agents_inconnus(org, ok, base.projet(org).horaire_defaut) if not ok.empty else 0
    base.tracer(qui(ctx), org, f"Import de {nom} : {n} nouveau(x) pointage(s), {na} nouvel(aux) agent(s)")
    if ok.empty:
        flash(request, f"« {nom} » : aucun pointage accepté.", "erreur")
    else:
        flash(request, f"« {nom} » : {len(ok)} pointages lus ({ok.Horodatage.min():%d/%m/%Y} → {ok.Horodatage.max():%d/%m/%Y}), "
                       f"{n} nouveaux, {len(ok) - n} déjà présents, {len(ko)} refusés par l'appareil, {na} nouvel(aux) agent(s).")
        if na:
            flash(request, f"{na} nouvel(aux) agent(s) ajouté(s) en « Suivi si pointages » : vérifiez leur horaire et leur département.", "attention")
        if n:
            request.session["p"] = f"{ok.Horodatage.max():%Y-%m}"


@app.post("/imports/correspondance")
async def imports_correspondance(request: Request):
    ctx = contexte(request, "importer")
    f = await request.form()
    attente = request.session.get("a_mapper")
    if not attente:
        return RedirectResponse("/imports", 303)
    chemin, nom = attente
    feuilles = imp.charger(chemin)
    feuille = f.get("feuille") or list(feuilles)[0]
    ligne = int(f.get("ligne") or 1)
    df = feuilles[feuille]
    colonnes = {r: int(f.get(f"role_{r}")) for r in imp.ROLES if f.get(f"role_{r}") not in (None, "")}
    if not (("id" in colonnes or "nom" in colonnes) and ("horodatage" in colonnes or "date" in colonnes)):
        flash(request, "Indiquez au minimum l'identifiant (ou le nom) et la date/heure.", "erreur")
        return RedirectResponse(f"/imports?feuille={feuille}&ligne={ligne}", 303)
    ordre = f.get("ordre")
    c = imp.Correspondance(format="passages", feuille=feuille, ligne_entete=ligne - 1, colonnes=colonnes, confiance=1.0,
                           jour_avant_mois=None if ordre == "auto" else ordre == "jour", signature=imp.signature(df, ligne - 1) if ligne else "")
    if f.get("modele"):
        imp.enregistrer_modele(f.get("modele"), c, [str(x) for x in df.iloc[ligne - 1].tolist()] if ligne else [])
    request.session.pop("a_mapper", None)
    _importer(request, ctx, chemin, nom, c)
    return RedirectResponse("/imports", 303)


@app.post("/imports/annuler-correspondance")
def imports_annuler(request: Request):
    contexte(request, "importer")
    request.session.pop("a_mapper", None)
    return RedirectResponse("/imports", 303)


@app.post("/imports/supprimer-fichier")
def imports_supprimer_fichier(request: Request, fichier: str = Form(...), nettoyer: str = Form("")):
    ctx = contexte(request, "importer")
    n = base.supprimer_fichier(ctx["org"], fichier)
    na = base.supprimer_agents_sans_pointages(ctx["org"]) if nettoyer else 0
    base.tracer(qui(ctx), ctx["org"], f"Suppression du fichier {fichier} ({n} pointages, {na} agents)")
    flash(request, f"{n} pointage(s) et {na} agent(s) supprimé(s). Vous pouvez réimporter.")
    return RedirectResponse("/imports", 303)


@app.post("/imports/supprimer-periode")
def imports_supprimer_periode(request: Request, du: str = Form(...), au: str = Form(...), nettoyer: str = Form("")):
    ctx = contexte(request, "importer")
    d, f = dt.date.fromisoformat(du), dt.date.fromisoformat(au)
    n = base.supprimer_pointages(ctx["org"], d, f)
    na = base.supprimer_agents_sans_pointages(ctx["org"]) if nettoyer else 0
    base.tracer(qui(ctx), ctx["org"], f"Suppression des pointages du {date_fr(d)} au {date_fr(f)} ({n}, {na} agents)")
    flash(request, f"{n} pointage(s) et {na} agent(s) supprimé(s).")
    return RedirectResponse("/imports", 303)


@app.post("/imports/reinitialiser")
def imports_reinitialiser(request: Request, garder_agents: str = Form("")):
    ctx = contexte(request, "importer")
    n = base.reinitialiser(ctx["org"], bool(garder_agents))
    calculs.vider_cache()
    base.tracer(qui(ctx), ctx["org"], f"Nouveau traitement : {n['pointages']} pointages, {n['agents']} agents supprimés (sauvegarde {n['sauvegarde']})")
    flash(request, f"Organisation remise à zéro : {n['pointages']} pointages et {n['agents']} agents supprimés. Sauvegarde : {n['sauvegarde']}.")
    request.session.pop("p", None)
    return RedirectResponse("/imports", 303)


# ===================================================================== analyse
@app.get("/analyse", response_class=HTMLResponse)
def analyse(request: Request, lancer: str = ""):
    ctx = contexte(request, "analyse")
    org = ctx["org"]
    res, synth = [], []
    if lancer:
        p = base.pointages(org, ctx["debut"], ctx["fin"])
        p = p[(p.Horodatage.dt.date >= ctx["debut"]) & (p.Horodatage.dt.date <= ctx["fin"])]
        pr = base.projet(org)
        try:
            an = affectations.analyser(p, pr, fusion=True)
        except ValueError as e:
            flash(request, str(e), "erreur")
            return RedirectResponse("/horaires", 303)
        if not an.empty:
            actuel = base.agents(org).set_index("ID")
            an["Horaire actuel"] = an.ID.map(actuel.Horaire).fillna("")
            an["Jours actuels"] = an.ID.map(actuel.Jours).fillna("")
            an["Change"] = (an.Action == "À affecter") & ((an["Horaire proposé"] != an["Horaire actuel"]) | (an["Jours de travail"] != an["Jours actuels"]))
            res = an.to_dict("records")
            synth = an.groupby("Catégorie").size().reset_index(name="Agents").to_dict("records")
    return page("analyse.html", ctx, res=res, synth=synth, lancer=lancer)


@app.post("/analyse/appliquer")
async def analyse_appliquer(request: Request):
    ctx = contexte(request, "analyse")
    f = await request.form()
    org = ctx["org"]
    a = base.agents(org).set_index("ID")
    lignes = []
    for v in f.getlist("appliquer"):
        ident, hor, jours = v.split("|")
        if ident in a.index:
            r = a.loc[ident].to_dict()
            r.update(ID=ident, Horaire=hor, Jours=jours)
            lignes.append(r)
    if lignes:
        base.enregistrer_agents(org, pd.DataFrame(lignes))
        base.tracer(qui(ctx), org, f"Analyse : horaire appliqué à {len(lignes)} agent(s)")
    flash(request, f"Horaire et jours appliqués à {len(lignes)} agent(s).")
    return RedirectResponse("/agents", 303)


# ================================================================= paramètres
@app.get("/parametres", response_class=HTMLResponse)
def parametres(request: Request):
    ctx = contexte(request)
    org = ctx["org"]
    return page("parametres.html", ctx, r=base.regles(org), reg=base.organisation(org)["reglages"],
                horaires=[h["nom"] for h in base.horaires(org)])


@app.post("/parametres")
async def parametres_post(request: Request):
    ctx = contexte(request, "admin")
    f = await request.form()
    org = ctx["org"]
    num = lambda k, d: float(str(f.get(k) or d).replace(",", "."))  # noqa: E731
    base.definir_regles(org, presence.Regles(heures_sup=bool(f.get("heures_sup")), seuil_hs_min=int(num("seuil_hs_min", 30)),
                                             incomplets_presents=bool(f.get("incomplets_presents"))))
    base.definir_reglages(org, {"tolerance_min": int(num("tolerance_min", 15)), "fenetre_min": int(num("fenetre_min", 120)),
                                "ecart_sortie_min": int(num("ecart_sortie_min", 30)), "heure_bascule": f.get("heure_bascule") or "13:00",
                                "horaire_defaut": f.get("horaire_defaut") or ""})
    base.tracer(qui(ctx), org, "Règles de présence et de pointage modifiées")
    flash(request, "Règles enregistrées : tous les calculs et rapports sont mis à jour.")
    return RedirectResponse("/parametres", 303)


@app.get("/organisations", response_class=HTMLResponse)
def organisations(request: Request):
    ctx = contexte(request, "admin")
    orgs = base.organisations()
    for o in orgs:
        a, b = base.bornes(o["id"])
        o["du"], o["au"] = (date_fr(a) if a else ""), (date_fr(b) if b else "")
        o["agents"] = len(base.agents(o["id"]))
    return page("organisations.html", ctx, toutes=orgs, modeles=[p.name for p in lister_projets()], ancienne=base.ANCIENNE.exists())


@app.post("/organisations")
def organisations_post(request: Request, nom: str = Form(...), modele: str = Form("")):
    ctx = contexte(request, "admin")
    if not nom.strip() or nom.strip().lower() in {o["nom"].lower() for o in base.organisations()}:
        flash(request, "Nom vide ou déjà utilisé.", "erreur")
        return RedirectResponse("/organisations", 303)
    org = base.creer_organisation(nom, modele)
    request.session["org"] = org
    base.tracer(qui(ctx), org, f"Organisation {nom} créée")
    flash(request, f"Organisation « {nom} » créée et sélectionnée.")
    return RedirectResponse("/organisations", 303)


@app.post("/organisations/{org}/renommer")
def organisations_renommer(request: Request, org: int, nom: str = Form(...)):
    ctx = contexte(request, "admin")
    base.renommer_organisation(org, nom)
    base.tracer(qui(ctx), org, f"Organisation renommée en {nom}")
    return RedirectResponse("/organisations", 303)


@app.post("/organisations/{org}/reprendre")
def organisations_reprendre(request: Request, org: int):
    ctx = contexte(request, "admin")
    n = base.reprendre_donnees_anciennes(org)
    base.tracer(qui(ctx), org, f"Reprise des données de l'ancienne application : {n}")
    flash(request, f"Données reprises : {', '.join(f'{v} {k}' for k, v in n.items()) or 'rien à reprendre'}.")
    return RedirectResponse("/organisations", 303)


@app.post("/organisations/{org}/supprimer")
def organisations_supprimer(request: Request, org: int, confirmation: str = Form("")):
    ctx = contexte(request, "admin")
    o = base.organisation(org)
    if not o or confirmation.strip() != o["nom"]:
        flash(request, "Tapez exactement le nom de l'organisation pour confirmer.", "erreur")
        return RedirectResponse("/organisations", 303)
    base.sauvegarder(f"avant_suppression_org{org}")
    base.supprimer_organisation(org)
    base.tracer(qui(ctx), None, f"Organisation {o['nom']} supprimée")
    request.session.pop("org", None)
    flash(request, f"Organisation « {o['nom']} » supprimée (sauvegarde faite avant).")
    return RedirectResponse("/organisations", 303)


@app.get("/utilisateurs", response_class=HTMLResponse)
def utilisateurs(request: Request):
    ctx = contexte(request, "admin")
    return page("utilisateurs.html", ctx, liste=base.utilisateurs(), toutes=base.organisations())


@app.post("/utilisateurs")
async def utilisateurs_post(request: Request):
    ctx = contexte(request, "admin")
    f = await request.form()
    login = (f.get("login") or "").strip().lower()
    orgs = "*" if f.get("toutes") or not f.getlist("orgs") else ",".join(f.getlist("orgs"))
    existe = any(x["login"] == login for x in base.utilisateurs())
    mdp = f.get("mdp") or ""
    if not login or (not existe and len(mdp) < 8) or (mdp and len(mdp) < 8):
        flash(request, "Identifiant obligatoire et mot de passe de 8 caractères minimum.", "erreur")
        return RedirectResponse("/utilisateurs", 303)
    if existe:
        if login == qui(ctx) and (f.get("role") != "admin" or not f.get("actif")):
            flash(request, "Vous ne pouvez pas retirer vos propres droits d'administrateur.", "erreur")
            return RedirectResponse("/utilisateurs", 303)
        base.modifier_utilisateur(login, f.get("nom") or "", f.get("role"), bool(f.get("actif")), orgs)
        if mdp:
            base.changer_mdp(login, mdp)
        base.tracer(qui(ctx), None, f"Compte {login} modifié ({base.ROLES.get(f.get('role'))})")
    else:
        base.creer_utilisateur(login, f.get("nom") or "", f.get("role"), mdp, orgs)
        base.tracer(qui(ctx), None, f"Compte {login} créé ({base.ROLES.get(f.get('role'))})")
    flash(request, f"Compte « {login} » enregistré.")
    return RedirectResponse("/utilisateurs", 303)


@app.get("/journal", response_class=HTMLResponse)
def journal(request: Request, tout: str = ""):
    ctx = contexte(request, "admin")
    return page("journal.html", ctx, lignes=base.journal(None if tout else ctx["org"], 1000), tout=tout)


@app.get("/sauvegardes", response_class=HTMLResponse)
def sauvegardes(request: Request):
    ctx = contexte(request, "admin")
    return page("sauvegardes.html", ctx, liste=base.sauvegardes())


@app.post("/sauvegardes")
def sauvegardes_post(request: Request):
    ctx = contexte(request, "admin")
    c = base.sauvegarder("manuelle")
    base.tracer(qui(ctx), None, f"Sauvegarde {c.name}")
    flash(request, f"Sauvegarde créée : {c.name}")
    return RedirectResponse("/sauvegardes", 303)


@app.get("/sauvegardes/{nom}")
def sauvegardes_telecharger(request: Request, nom: str):
    contexte(request, "admin")
    f = base.DOSSIER / "sauvegardes" / Path(nom).name
    if not f.exists():
        return RedirectResponse("/sauvegardes", 303)
    return FileResponse(f, filename=f.name)


@app.post("/redemarrer")
def redemarrer(request: Request):
    ctx = contexte(request, "admin")
    base.tracer(qui(ctx), None, "Redémarrage de Nieuwna")
    threading.Timer(1.0, lambda: os._exit(3)).start()
    return HTMLResponse("<meta http-equiv='refresh' content='6;url=/'><p style='font-family:sans-serif;padding:40px'>"
                        "Redémarrage… la page se recharge dans quelques secondes.</p>")


@app.get("/compte", response_class=HTMLResponse)
def compte(request: Request):
    return page("compte.html", contexte(request))


@app.post("/compte")
def compte_post(request: Request, ancien: str = Form(...), mdp: str = Form(...), mdp2: str = Form(...)):
    ctx = contexte(request)
    if not base.verifier(qui(ctx), ancien):
        flash(request, "Mot de passe actuel incorrect.", "erreur")
    elif len(mdp) < 8 or mdp != mdp2:
        flash(request, "8 caractères minimum, identiques dans les deux champs.", "erreur")
    else:
        base.changer_mdp(qui(ctx), mdp)
        base.tracer(qui(ctx), None, "Changement de mot de passe")
        flash(request, "Mot de passe changé.")
    return RedirectResponse("/compte", 303)




_ = jours_texte


# --------------------------------------------------------------------- lecteurs (lecture directe des pointeuses)
@app.get("/lecteurs", response_class=HTMLResponse)
def lecteurs_page(request: Request):
    ctx = contexte(request, "importer")
    org = ctx["org"]
    liste = lecteurs.lister(org)
    edition = None
    if request.query_params.get("modifier", "").isdigit():
        edition = lecteurs.obtenir(int(request.query_params["modifier"]), org)
    type_choisi = (edition or {}).get("type") or request.query_params.get("type") or "hikconnect"
    essai = None
    if request.query_params.get("essai", "").isdigit():
        brut = base.param(f"lecteur_essai_{int(request.query_params['essai'])}")
        essai = json.loads(brut) if brut else None
    return page("lecteurs.html", ctx, lecteurs=liste, types=lecteurs.TYPES, edition=edition, type_choisi=type_choisi,
                essai=essai, heures_defaut=lecteurs.HEURES_DEFAUT, adresse=request.url.hostname or "",
                adms_inconnu=base.param("adms_inconnu"))


@app.post("/lecteurs")
async def lecteurs_post(request: Request):
    ctx = contexte(request, "importer")
    f = await request.form()
    type_ = f.get("type") or ""
    num = int(f["num"]) if str(f.get("num") or "").isdigit() else None
    prefixe = f"c_{type_}__"
    valeurs = {k[len(prefixe):]: v for k, v in f.items() if k.startswith(prefixe)}
    try:
        num = lecteurs.enregistrer(ctx["org"], num, f.get("nom") or "", type_, valeurs, bool(f.get("actif")), f.get("heures") or "")
    except lecteurs.ErreurLecteur as e:
        flash(request, str(e), "erreur")
        return RedirectResponse(f"/lecteurs?type={type_}", 303)
    base.tracer(qui(ctx), ctx["org"], f"Lecteur « {f.get('nom')} » enregistré ({lecteurs.TYPES[type_]['nom']})")
    flash(request, "Lecteur enregistré. Cliquez sur « Tester » pour vérifier la connexion.")
    return RedirectResponse("/lecteurs", 303)


@app.post("/lecteurs/{num}/tester")
def lecteurs_tester(request: Request, num: int):
    ctx = contexte(request, "importer")
    if not lecteurs.obtenir(num, ctx["org"]):
        return RedirectResponse("/lecteurs", 303)
    r = lecteurs.synchroniser(num, qui(ctx), test=True)
    base.definir(f"lecteur_essai_{num}", json.dumps({"num": num, **r}, default=str, ensure_ascii=False)[:20000])
    flash(request, r["message"], "ok" if r["ok"] else "erreur")
    return RedirectResponse(f"/lecteurs?essai={num}", 303)


@app.post("/lecteurs/{num}/synchroniser")
def lecteurs_synchroniser(request: Request, num: int):
    ctx = contexte(request, "importer")
    if lecteurs.obtenir(num, ctx["org"]):
        r = lecteurs.synchroniser(num, qui(ctx))
        flash(request, r["message"], "ok" if r["ok"] else "erreur")
    return RedirectResponse("/lecteurs", 303)


@app.post("/lecteurs/tout")
def lecteurs_tout(request: Request):
    ctx = contexte(request, "importer")
    for lec in lecteurs.lister(ctx["org"]):
        if lec["actif"] and lec["type"] != "zk_adms":
            r = lecteurs.synchroniser(lec["num"], qui(ctx))
            flash(request, f"{lec['nom']} : {r['message']}", "ok" if r["ok"] else "erreur")
    return RedirectResponse("/lecteurs", 303)


@app.post("/lecteurs/{num}/supprimer")
def lecteurs_supprimer(request: Request, num: int):
    ctx = contexte(request, "importer")
    lec = lecteurs.obtenir(num, ctx["org"])
    if lec:
        lecteurs.supprimer(ctx["org"], num)
        base.tracer(qui(ctx), ctx["org"], f"Lecteur « {lec['nom']} » supprimé (ses pointages déjà lus sont conservés)")
        flash(request, f"Lecteur « {lec['nom']} » supprimé. Les pointages déjà lus sont conservés.")
    return RedirectResponse("/lecteurs", 303)


# Protocole ADMS / Push (ZKTeco et compatibles) : la pointeuse appelle ces adresses d'elle-même, sans session.
@app.get("/iclock/cdata")
def adms_options(SN: str = ""):  # noqa: N803
    return PlainTextResponse(lecteurs.options_adms(SN) if lecteurs.lecteur_adms(SN) else "OK")


@app.post("/iclock/cdata")
async def adms_donnees(request: Request, SN: str = "", table: str = ""):  # noqa: N803
    texte = (await request.body()).decode("utf-8", "replace")
    n = lecteurs.recevoir_adms(SN, table, texte)
    return PlainTextResponse(f"OK: {n}")


@app.get("/iclock/getrequest")
def adms_commandes(SN: str = ""):  # noqa: N803
    return PlainTextResponse("OK")


@app.post("/iclock/devicecmd")
def adms_retour_commande():
    return PlainTextResponse("OK")
