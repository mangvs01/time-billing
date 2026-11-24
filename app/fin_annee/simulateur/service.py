"""Simulateur « Et si ? » (lot F7) : construit le contexte (grand livre F4, impôt F5, trésorerie F6 : tout en LECTURE), valide les saisies d'une fiche et rend ses résultats (fiches.py, calcul pur).
Ne modifie JAMAIS les données réelles : le seul écrit de ce module est la table fin_scenario (saisies gardées par le propriétaire, jamais un résultat) et le journal (codes et compteurs).
Les fichiers de la facturation ne sont jamais ouverts en écriture. Société non assujettie à la TVA : aucune TVA ici. Aucune constante fiscale : voir donnees/donnees-simulateur.json (statut « à vérifier »)."""
import json, os, sqlite3
from datetime import date, datetime, timedelta, timezone

from .. import journal
from ..grandlivre import service as gl
from ..impot import donnees as dfisc, service as imp
from ..tresorerie import service as tres
from . import fiches

DONNEES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "donnees", "donnees-simulateur.json")
MAX_SCENARIOS = 30
NOM_MAX, VALEUR_MAX = 80, 40
PLAFOND = 10 ** 11


def _now(): return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    return c


def _iso(s):
    try: return date.fromisoformat(s).isoformat() == s
    except (TypeError, ValueError): return False


def lire_donnees(chemin=None): return dfisc.lire(chemin or DONNEES)


# ---------------------------------------------------------------------------------------------------------------------------------------------- contexte
def _solde_au(jours, date_iso):
    """Solde de la courbe à une date (dernier point connu jusqu'à cette date) ; None si la date est avant le départ."""
    pts = [v for d, v in jours if d <= date_iso]
    return pts[-1] if pts else None


def _resume_tres(t, prevision):
    n, u = prevision["normal"], prevision["prudent"]
    return dict(normal_fin=n["solde_fin"], prudent_fin=u["solde_fin"], bas_normal=n["bas"], bas_prudent=u["bas"], niveau_normal=n["niveau"], niveau_prudent=u["niveau"], marge=prevision["marge"],
                jours_normal=n["jours"], jours_prudent=u["jours"])


def contexte(fin_path, billing_path, annee, aujourd_hui, chemin_donnees=None, horizon=None):
    """Tout ce dont les fiches ont besoin (lecture seule). Lève mo.ErreurComptable / sqlite3.Error / OSError / dfisc.ErreurDonnees comme les écrans F4-F6."""
    g = gl.construire(fin_path, billing_path, annee, aujourd_hui)
    t = tres.construire(fin_path, billing_path, aujourd_hui, horizon)
    d = lire_donnees(chemin_donnees)
    est = g["impot"]
    ouverture, deja = g["ouverture"], est.get("charge_deja_comptee", 0)

    def impot_apres(delta):
        e = imp.estimation(fin_path, annee, est["avant_impot"] + delta, ouverture, charge_deja_comptee=deja)
        return e["calcul"]["impot_total"] if e.get("calculable") else None

    def flux_solde(delta):
        """Effet de la baisse (ou hausse) d'impôt simulée sur les échéances « solde » SANS montant saisi (estimées = reste à payer de la page Impôt, moins les acomptes à venir) qui tombent dans
        l'horizon : mouvement supplémentaire = ancien montant − nouveau montant, à la date de l'échéance. Les échéances à montant saisi ne bougent pas ; autre exercice : aucun effet."""
        if not delta or not t["calculable"] or est.get("reste") is None: return []
        e2 = imp.estimation(fin_path, annee, est["avant_impot"] + delta, ouverture, charge_deja_comptee=deja)
        if not e2.get("calculable") or e2.get("reste") is None: return []
        out = []
        for e in t["fiscales"]:
            if e["etat"] != "comptee" or e["genre"] != "solde" or not e.get("estime") or e["annee"] != annee: continue
            a_venir = sum(x["montant"] for x in t["fiscales"] if x["genre"] == "acompte" and x["annee"] == annee and x["sur_compte"] and x["montant"] and x["date"] > t["depart"])
            nouveau = max(0, e2["reste"] - a_venir)
            if nouveau != e["montant_effectif"]: out.append(dict(date=e["date"], montant=e["montant_effectif"] - nouveau, categorie="scenario", libelle="Solde d'impôt estimé recalculé"))
        return out

    calc = bool(est.get("calculable"))
    ctx = dict(annee=annee, aujourd_hui=aujourd_hui, depart=t["depart"] if t["calculable"] else None, fin=t["fin"], avant_impot=est["avant_impot"],
               impot_base=est["calcul"]["impot_total"] if calc else None, impot_apres=impot_apres, tres=None, tres_apres=None, encaissements=[],
               val=lambda cle: dfisc.decimal(d, cle), amortissements=[(k, v["libelle"], v.get("valeur")) for k, v in d["parametres"].items() if k.startswith("amortissement.")], donnees=d)
    ctx["date_defaut"] = max(aujourd_hui, (date.fromisoformat(t["depart"]) + timedelta(days=1)).isoformat()) if t["calculable"] else aujourd_hui
    if t["calculable"]:
        ctx["tres"] = _resume_tres(t, t["prevision"])
        ctx["tres_apres"] = lambda flux, delta=0: _resume_tres(t, tres.avec_flux(t, list(flux) + flux_solde(delta)))
        ctx["encaissements"] = [dict(date=f["date"], montant=f["montant"], categorie=f["categorie"], libelle=f["libelle"]) for f in t["prevision"]["normal"]["flux"] if f["categorie"] in ("facture", "carnet") and f["montant"] > 0]
    return dict(ctx, g=g, t=t, impot_calculable=calc, impot_manquants=list(est["calcul"]["manquants"]) if est.get("calcul") else [])


def options(ctx, champ):
    """Choix proposés par un champ à liste (le type de bien, l'encaissement à reporter)."""
    o = champ["options"]
    if o == "amortissements": return [(k, l) for k, l, _ in ctx["amortissements"]]
    if o == "encaissements": return [("%s|%d|%s" % (e["date"], e["montant"], e["categorie"]), "%s — %s — %s" % (fiches._jj(e["date"]), fiches.chf(e["montant"]), e["libelle"])) for e in ctx["encaissements"]]
    return o or []


def champs(fiche, ctx):
    """Champs de la fiche avec leurs choix résolus."""
    return [dict(c, options=options(ctx, c)) for c in fiches.CHAMPS[fiche]]


# ---------------------------------------------------------------------------------------------------------------------------------------------- validation des saisies
def lire_saisies(fiche, brut, ctx):
    """brut : {nom: texte}. -> (valeurs {nom: valeur ou None si vide}, erreurs {nom: message}). Un champ vide n'est PAS une erreur : c'est une donnée manquante."""
    valeurs, erreurs = {}, {}
    for c in champs(fiche, ctx):
        n, t = c["nom"], (brut.get(c["nom"]) or "").strip()
        valeurs[n] = None
        if not t: continue
        if len(t) > VALEUR_MAX * 3: erreurs[n] = "Valeur trop longue."; continue
        if c["genre"] == "chf":
            v = imp.centimes(t)
            if v is None or (c["niveau"] == "obligatoire" and v == 0): erreurs[n] = "Montant invalide : indiquer un montant en francs, par exemple 3200."
            else: valeurs[n] = v
        elif c["genre"] == "taux":
            v = imp.parse_taux(t)
            if v is None: erreurs[n] = "Taux invalide : un pourcentage entre 0 et 100, par exemple 25,5."
            else: valeurs[n] = v
        elif c["genre"] == "date":
            if _iso(t): valeurs[n] = t
            else: erreurs[n] = "Date invalide (format AAAA-MM-JJ)."
        elif c["genre"] == "choix":
            if t in [k for k, _ in c["options"]]: valeurs[n] = t
            else: erreurs[n] = "Choix invalide."
    return valeurs, erreurs


def simuler(fiche, brut, ctx):
    """-> dict(resultat ou None, erreurs {champ: message}, saisies). Rien n'est écrit. Aucun résultat tant qu'une saisie est invalide."""
    if fiche not in fiches.CALCULS: return dict(resultat=None, erreurs={"fiche": "Fiche inconnue."}, saisies={})
    valeurs, erreurs = lire_saisies(fiche, brut, ctx)
    if erreurs: return dict(resultat=None, erreurs=erreurs, saisies=valeurs)
    return dict(resultat=fiches.CALCULS[fiche](valeurs, ctx), erreurs={}, saisies=valeurs)


def donnees_manquantes(ctx, resultat=None):
    """Liste claire de ce qui manque pour chiffrer plus juste : [{texte, lien}] (lien : page où le saisir). Ne contient ni invention ni zéro de remplacement."""
    out = []; a = ctx["annee"]
    if not ctx["tres"]: out.append(dict(texte="Un relevé UBS importé (sans lui, ni solde de départ ni prévision du compte)", lien="/fin-annee"))
    noms = {"taux_benefice": "Taux d'impôt de Genève sur le bénéfice (avis de taxation)", "taux_capital": "Taux d'impôt de Genève sur le capital (avis de taxation)", "capital_propre": "Capital propre (soldes d'ouverture ou capital imposable)"}
    for k in ctx["impot_manquants"]: out.append(dict(texte=noms.get(k, k), lien="/fin-annee/impot?annee=%d#reglages" % a))
    if not ctx["g"]["ouverture"]: out.append(dict(texte="Soldes d'ouverture au 1er janvier", lien="/fin-annee/grand-livre?annee=%d#ouverture" % a))
    if ctx["g"].get("nb_non_classes"): out.append(dict(texte="%d mouvement%s UBS à classer (le bénéfice de départ en dépend)" % (ctx["g"]["nb_non_classes"], "s" if ctx["g"]["nb_non_classes"] > 1 else ""), lien="/fin-annee/comptes"))
    for m in (resultat or {}).get("manquants", []): out.append(dict(texte=m, lien=""))
    vus = set(); res = []
    for x in out:
        if x["texte"] not in vus: vus.add(x["texte"]); res.append(x)
    return res


def donnees_utilisees(ctx):
    """Valeurs du fichier de données avec leur source et leur statut (affichées en bas de page)."""
    d = ctx["donnees"]
    return dict(statut_global=d["statut_global"], avertissement=d.get("avertissement", ""), revu_le=d.get("revu_le"),
                lignes=[dict(id=k, libelle=v["libelle"], valeur=v.get("valeur"), unite=v.get("unite", ""), source=v["source"], statut=v["statut"]) for k, v in d["parametres"].items()])


# ---------------------------------------------------------------------------------------------------------------------------------------------- scénarios gardés
def lister(path):
    c = _open(path)
    try: rows = [dict(r) for r in c.execute("SELECT id, fiche, annee, nom, parametres, cree_le FROM fin_scenario ORDER BY id DESC")]
    finally: c.close()
    for r in rows:
        try: r["parametres"] = {k: str(v) for k, v in json.loads(r["parametres"]).items()}
        except (ValueError, AttributeError): r["parametres"] = {}
    return rows


def enregistrer(path, fiche, annee, nom, brut):
    """Garde les SAISIES d'une fiche (jamais un résultat). -> 'ok' | 'fiche_inconnue' | 'nom_invalide' | 'annee_invalide' | 'trop_de_scenarios'. Aucune autre table n'est touchée."""
    if fiche not in fiches.CHAMPS: return "fiche_inconnue"
    nom = " ".join((nom or "").split())
    if not 1 <= len(nom) <= NOM_MAX: return "nom_invalide"
    if type(annee) is not int or not 2000 <= annee <= 2100: return "annee_invalide"
    saisies = {c["nom"]: " ".join((brut.get(c["nom"]) or "").split())[:VALEUR_MAX] for c in fiches.CHAMPS[fiche]}
    saisies = {k: v for k, v in saisies.items() if v}
    c = _open(path)
    try:
        if c.execute("SELECT COUNT(*) FROM fin_scenario").fetchone()[0] >= MAX_SCENARIOS: return "trop_de_scenarios"
        c.execute("INSERT INTO fin_scenario(fiche,annee,nom,parametres,cree_le) VALUES(?,?,?,?,?)", (fiche, annee, nom, json.dumps(saisies, ensure_ascii=False, sort_keys=True), _now()))
    finally: c.close()
    journal.log(path, "scenario_enregistre", compteur=1)
    return "ok"


def supprimer(path, ident):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_scenario WHERE id=?", (ident,)).rowcount
    finally: c.close()
    if n: journal.log(path, "scenario_supprime", compteur=n)
    return bool(n)
