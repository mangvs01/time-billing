"""Rapprochement paiements <-> factures (lot F2) : lit les mouvements et les rapprochements de fin-annee.db et les factures émises (base de facturation, lecture seule), pose
ou annule des rapprochements dans fin_rapprochement. N'écrit JAMAIS dans la base de facturation. Journal : codes et compteurs seulement (aucun libellé, montant, nom, numéro).

Toute écriture refait l'analyse DANS la transaction (BEGIN IMMEDIATE) : on ne confirme jamais une proposition devenue fausse entre l'affichage et le clic."""
import re
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from .. import journal
from . import facturation, regles


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def parse_montant(texte):
    """« 1'250.50 », « 1 250,5 », « 300 » -> centimes ; None si ce n'est pas un montant positif à deux décimales au plus."""
    t = re.sub(r"[\s'’  ]", "", str(texte or "")).replace(",", ".")
    if not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", t): return None
    try: n = int((Decimal(t) * 100).to_integral_value())
    except InvalidOperation: return None
    return n if n > 0 else None


def _etat(c):
    # BILL-RC54 : les PARTIES d'un mouvement (détail d'un ordre groupé, ventilation) ne sont pas des paiements de la banque : seul le mouvement d'origine se rapproche
    mouvements = [dict(r) for r in c.execute("SELECT id,date,valeur,montant_centimes,libelle,contrepartie,reference FROM fin_mouvement WHERE id NOT IN (SELECT mouvement_id FROM fin_sous_mouvement) ORDER BY date,id")]
    liens = [dict(r) for r in c.execute("SELECT id,mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,cree_le FROM fin_rapprochement WHERE statut='actif' ORDER BY id")]
    annules = {(r[0], r[1]) for r in c.execute("SELECT mouvement_id,facture_id FROM fin_rapprochement WHERE statut='annule'")}
    return mouvements, liens, annules


def tableau(fin_path, billing_path, aujourd_hui):
    """Tout ce que l'écran « Paiements et factures » affiche (lecture seule). aujourd_hui : date ISO du jour (injectée pour les tests)."""
    jour = date.fromisoformat(aujourd_hui)
    factures = facturation.factures(billing_path)
    delai = facturation.delai_paiement(billing_path)
    c = _open(fin_path)
    try:
        mouvements, liens, annules = _etat(c)
        imports = c.execute("SELECT COUNT(*) AS n, MAX(periode_fin) AS fin FROM fin_import").fetchone()
    finally:
        c.close()
    a = regles.analyser(mouvements, factures, liens, annules, delai)
    par_mvt = {m["id"]: m for m in mouvements}
    par_fact = {f["id"]: f for f in factures}
    liens_par_facture = {}
    for l in liens: liens_par_facture.setdefault(l["facture_id"], []).append(l)
    # situation actuelle (rapprochements posés seulement) : le « du restant » de l'analyse tient déjà compte des rapprochements sûrs EN ATTENTE, pas celui-ci
    du_actuel, pris = regles.etat_depart(factures, liens)
    lignes, delais = [], {}
    for f in factures:
        pay = [(par_mvt[l["mouvement_id"]]["date"], l["montant_centimes"]) for l in liens_par_facture.get(f["id"], []) if l["mouvement_id"] in par_mvt]
        s = regles.statut_facture(f, du_actuel[f["id"]], pay, jour, delai)
        lignes.append(dict(f, **s, liens=liens_par_facture.get(f["id"], [])))
        if s["statut"] == "payee" and s["delai_reel_jours"] is not None: delais.setdefault(f["client"], []).append(s["delai_reel_jours"])
    debiteurs = sorted((l for l in lignes if l["statut"] in ("ouverte", "en_retard", "partielle")), key=lambda l: (-l["retard_jours"], l["date"], l["id"]))
    en_retard = [l for l in debiteurs if l["retard_jours"] > 0]
    non_rapp = [dict(m, restant=m["montant_centimes"] - pris.get(m["id"], 0)) for m in mouvements if m["montant_centimes"] > 0 and m["montant_centimes"] - pris.get(m["id"], 0) > 0]
    verifs = {v["mouvement"]["id"]: v for v in a["a_verifier"]}
    autos = {x["mouvement_id"]: x for x in a["auto"]}
    for m in non_rapp:
        m["verif"] = verifs.get(m["id"]); m["auto"] = autos.get(m["id"])
    liens_aff = []
    for l in liens:
        m = par_mvt.get(l["mouvement_id"]); f = par_fact.get(l["facture_id"])
        liens_aff.append(dict(l, date=m["date"] if m else "", contrepartie=(m["contrepartie"] or m["libelle"]) if m else "", introuvable=f is None))
    return dict(
        couverture=dict(imports=imports["n"], jusqu_au=imports["fin"]), delai=delai, aujourd_hui=aujourd_hui,
        resume=dict(emises_n=len(factures), emises=sum(f["du"] for f in factures), encaisse=sum(l["paye"] for l in lignes),
                    ouvert=sum(l["du_restant"] for l in debiteurs), debiteurs_n=len(debiteurs), retard_n=len(en_retard), retard=sum(l["du_restant"] for l in en_retard),
                    non_rapproches_n=len(non_rapp), non_rapproches=sum(m["restant"] for m in non_rapp), auto_n=len(a["auto"]), a_verifier_n=len(a["a_verifier"])),
        factures=sorted(lignes, key=lambda l: (l["date"], l["id"]), reverse=True), debiteurs=debiteurs, non_rapproches=non_rapp,
        liens=sorted(liens_aff, key=lambda l: -l["id"]), choix_factures=[l for l in lignes if l["du_restant"] > 0],
        delai_moyen=sorted((client, round(sum(v) / len(v)), len(v)) for client, v in delais.items()))


def rapprocher_auto(fin_path, billing_path):
    """Pose les rapprochements SÛRS (référence de paiement, ou numéro de facture dans le message, avec le montant exact du solde dû). Idempotent : rejoué, il ne crée rien de plus.
    -> nombre de rapprochements posés."""
    factures = facturation.factures(billing_path); delai = facturation.delai_paiement(billing_path)
    c = _open(fin_path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            mouvements, liens, annules = _etat(c)
            a = regles.analyser(mouvements, factures, liens, annules, delai)
            now = _now()
            for x in a["auto"]:
                c.execute("INSERT INTO fin_rapprochement(mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,statut,cree_le) VALUES(?,?,?,?,?,'auto','actif',?)",
                          (x["mouvement_id"], x["facture_id"], x["numero"][:40], x["montant"], x["methode"], now))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally:
        c.close()
    if a["auto"]: journal.log(fin_path, "rapprochement_auto", compteur=len(a["auto"]))
    return len(a["auto"])


def confirmer(fin_path, billing_path, mouvement_id, cle):
    """Confirme UNE proposition (identifiée par les numéros internes de ses factures, ex. « 12 » ou « 12+15 »). Refait l'analyse : si la proposition n'existe plus -> None.
    -> nombre de rapprochements posés."""
    factures = facturation.factures(billing_path); delai = facturation.delai_paiement(billing_path)
    c = _open(fin_path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            mouvements, liens, annules = _etat(c)
            a = regles.analyser(mouvements, factures, liens, annules, delai)
            v = next((v for v in a["a_verifier"] if v["mouvement"]["id"] == mouvement_id), None)
            opt = next((o for o in (v["options"] if v else []) if o["cle"] == cle), None)
            if not opt:
                c.execute("ROLLBACK"); return None
            now = _now()
            for l in opt["lignes"]:
                c.execute("INSERT INTO fin_rapprochement(mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,statut,cree_le) VALUES(?,?,?,?,?,'humain','actif',?)",
                          (mouvement_id, l["facture_id"], l["numero"][:40], l["montant"], opt["methode"], now))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally:
        c.close()
    journal.log(fin_path, "rapprochement_confirme", compteur=len(opt["lignes"]))
    return len(opt["lignes"])


def lier(fin_path, billing_path, mouvement_id, facture_id, montant_centimes):
    """Rapprochement à la main : ce paiement (ou une partie ; montant None = le maximum possible) pour cette facture. -> « ok » ou un code de refus : mouvement_inconnu,
    facture_inconnue, montant_invalide, deja_lie (ce paiement est déjà rapproché de cette facture : annuler pour modifier), rien_a_affecter (paiement déjà épuisé ou facture déjà soldée), depasse_paiement (plus que ce qui reste du paiement),
    depasse_facture (plus que le solde dû)."""
    if montant_centimes is not None and (not isinstance(montant_centimes, int) or montant_centimes <= 0): return "montant_invalide"      # None : le maximum possible
    factures = facturation.factures(billing_path)
    f = next((x for x in factures if x["id"] == facture_id), None)
    if not f: return "facture_inconnue"
    c = _open(fin_path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            mouvements, liens, _ = _etat(c)
            m = next((x for x in mouvements if x["id"] == mouvement_id and x["montant_centimes"] > 0), None)
            if not m:
                c.execute("ROLLBACK"); return "mouvement_inconnu"
            if any(l["mouvement_id"] == mouvement_id and l["facture_id"] == facture_id for l in liens):
                c.execute("ROLLBACK"); return "deja_lie"
            du, pris = regles.etat_depart(factures, liens)
            reste = m["montant_centimes"] - pris.get(m["id"], 0)
            if montant_centimes is None: montant_centimes = min(reste, du[f["id"]])
            if montant_centimes <= 0:
                c.execute("ROLLBACK"); return "rien_a_affecter"
            if montant_centimes > reste:
                c.execute("ROLLBACK"); return "depasse_paiement"
            if montant_centimes > du[f["id"]]:
                c.execute("ROLLBACK"); return "depasse_facture"
            c.execute("INSERT INTO fin_rapprochement(mouvement_id,facture_id,facture_numero,montant_centimes,methode,par,statut,cree_le) VALUES(?,?,?,?,'manuel','humain','actif',?)",
                      (mouvement_id, f["id"], f["numero"][:40], montant_centimes, _now()))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally:
        c.close()
    journal.log(fin_path, "rapprochement_manuel", compteur=1)
    return "ok"


def annuler(fin_path, lien_id):
    """Annule un rapprochement actif (la trace reste, marquée annulée ; la paire n'est plus reproposée automatiquement). -> vrai si un rapprochement a été annulé."""
    c = _open(fin_path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            mv = c.execute("SELECT mouvement_id FROM fin_rapprochement WHERE id=? AND statut='actif'", (lien_id,)).fetchone()
            n = c.execute("UPDATE fin_rapprochement SET statut='annule', annule_le=? WHERE id=? AND statut='actif'", (_now(), lien_id)).rowcount
            if n and mv:          # un classement « rapprochement » (1100) n'est plus couvert : on le retire tout de suite (sinon l'encaissement resterait compté deux fois jusqu'au prochain « Classer »)
                try: c.execute("DELETE FROM fin_categorisation WHERE mouvement_id=? AND source='rapprochement'", (mv[0],))
                except sqlite3.OperationalError: pass          # schéma plus ancien (avant F3) : pas de classement
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally:
        c.close()
    if n: journal.log(fin_path, "rapprochement_annule", compteur=1)
    return bool(n)
