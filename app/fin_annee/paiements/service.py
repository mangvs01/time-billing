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


# ----------------------------------------------------------------------------------------------------------------------------------- BILL-RAPPROCHER-HISTORIQUE
def _table(c, nom):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nom,)).fetchone())


def liens_historiques(c):
    """Rapprochements ACTIFS paiement <-> facture historique : [{id, mouvement_id, historique_id, facture_date, montant_centimes, cree_le}]. Schéma plus ancien : []."""
    if not _table(c, "fin_rapprochement_historique"): return []
    return [dict(r) for r in c.execute("SELECT id, mouvement_id, historique_id, facture_date, montant_centimes, cree_le FROM fin_rapprochement_historique WHERE statut='actif' ORDER BY id")]


def contexte_suivi(c, billing_path):
    """Ce dont suivi.partager a besoin en plus des factures numérotées (grand livre et trésorerie : mêmes règles, mêmes chiffres). c : connexion ouverte sur fin-annee.db.
    -> dict(liens=[liens historiques actifs], historiques=[historiques validées PAS encore reliées], refus={(paiement, historique) annulées}, exclusions={(facture, paiement)},
            toutes=[toutes les historiques validées])."""
    return contexte_suivi_sans_facturation(c, facturation.historiques(billing_path))


def contexte_suivi_sans_facturation(c, toutes):
    """Idem, les factures historiques (facturation.historiques) déjà lues."""
    liens = liens_historiques(c)
    pris = {l["historique_id"] for l in liens}
    refus = {(r[0], r[1]) for r in c.execute("SELECT mouvement_id, historique_id FROM fin_rapprochement_historique WHERE statut='annule'")} if _table(c, "fin_rapprochement_historique") else set()
    exclusions = {(r[0], r[1]) for r in c.execute("SELECT facture_id, mouvement_id FROM fin_suivi_exclusion")} if _table(c, "fin_suivi_exclusion") else set()
    return dict(liens=liens, historiques=[h for h in toutes if h["id"] not in pris], refus=refus, exclusions=exclusions, toutes=list(toutes))


def _sans_part_historique(mouvements, liens_hist):
    """Les mouvements vus par les règles des factures numérotées : la part déjà reliée à une facture historique en est retirée (un paiement ne règle jamais deux fois)."""
    pris = {}
    for l in liens_hist: pris[l["mouvement_id"]] = pris.get(l["mouvement_id"], 0) + l["montant_centimes"]
    out = []
    for m in mouvements:
        if m["id"] in pris:
            if m["montant_centimes"] <= 0 or m["montant_centimes"] - pris[m["id"]] <= 0: continue
            m = dict(m, montant_centimes=m["montant_centimes"] - pris[m["id"]])
        out.append(m)
    return out


def tableau(fin_path, billing_path, aujourd_hui):
    """Tout ce que l'écran « Paiements et factures » affiche (lecture seule). aujourd_hui : date ISO du jour (injectée pour les tests)."""
    jour = date.fromisoformat(aujourd_hui)
    factures = facturation.factures(billing_path)
    delai = facturation.delai_paiement(billing_path)
    tous_hist = facturation.historiques(billing_path)
    c = _open(fin_path)
    try:
        mouvements_bruts, liens, annules = _etat(c)
        imports = c.execute("SELECT COUNT(*) AS n, MAX(periode_fin) AS fin FROM fin_import").fetchone()
        ctx = contexte_suivi_sans_facturation(c, tous_hist)
    finally:
        c.close()
    mouvements = _sans_part_historique(mouvements_bruts, ctx["liens"])
    a = regles.analyser(mouvements, factures, liens, annules, delai)
    par_mvt = {m["id"]: m for m in mouvements_bruts}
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
    non_rapp = [dict(par_mvt[m["id"]], restant=m["montant_centimes"] - pris.get(m["id"], 0)) for m in mouvements if m["montant_centimes"] > 0 and m["montant_centimes"] - pris.get(m["id"], 0) > 0]
    verifs = {v["mouvement"]["id"]: v for v in a["a_verifier"]}
    autos = {x["mouvement_id"]: x for x in a["auto"]}
    hist_n = 0
    for m in non_rapp:
        m["verif"] = verifs.get(m["id"]); m["auto"] = autos.get(m["id"])
        # BILL-RAPPROCHER-HISTORIQUE : factures historiques de même montant, antérieures au paiement (toutes, la plus proche en date d'abord) — à confirmer, jamais d'office
        m["historiques"] = regles.candidats_historiques(dict(id=m["id"], date=m["date"], montant=m["restant"]), ctx["historiques"], ctx["refus"])
        hist_n += 1 if m["historiques"] else 0
        # priorité : une proposition « même montant, même nom » pour une facture NUMÉROTÉE passe après la facture historique (la référence ou le numéro cité restent plus forts)
        m["historique_d_abord"] = bool(m["historiques"] and m["verif"] and all(o["methode"] in ("montant_client_date", "groupe_partiel") for o in m["verif"]["options"]))
    liens_aff = []
    for l in liens:
        m = par_mvt.get(l["mouvement_id"]); f = par_fact.get(l["facture_id"])
        liens_aff.append(dict(l, date=m["date"] if m else "", contrepartie=(m["contrepartie"] or m["libelle"]) if m else "", introuvable=f is None, genre="numerotee"))
    par_hist = {h["id"]: h for h in tous_hist}
    for l in ctx["liens"]:
        m = par_mvt.get(l["mouvement_id"]); h = par_hist.get(l["historique_id"])
        liens_aff.append(dict(id=l["id"], mouvement_id=l["mouvement_id"], montant_centimes=l["montant_centimes"], date=m["date"] if m else "", contrepartie=(m["contrepartie"] or m["libelle"]) if m else "",
                              introuvable=h is None, genre="historique", facture_date=l["facture_date"], mandat=h["mandat"] if h else "", tri=l["cree_le"]))
    return dict(
        couverture=dict(imports=imports["n"], jusqu_au=imports["fin"]), delai=delai, aujourd_hui=aujourd_hui,
        resume=dict(emises_n=len(factures), emises=sum(f["du"] for f in factures), encaisse=sum(l["paye"] for l in lignes),
                    ouvert=sum(l["du_restant"] for l in debiteurs), debiteurs_n=len(debiteurs), retard_n=len(en_retard), retard=sum(l["du_restant"] for l in en_retard),
                    non_rapproches_n=len(non_rapp), non_rapproches=sum(m["restant"] for m in non_rapp), auto_n=len(a["auto"]), a_verifier_n=len(a["a_verifier"]), historiques_n=hist_n),
        factures=sorted(lignes, key=lambda l: (l["date"], l["id"]), reverse=True), debiteurs=debiteurs, non_rapproches=non_rapp,
        liens=sorted(liens_aff, key=lambda l: (l.get("tri") or l.get("cree_le") or "", l["id"]), reverse=True), choix_factures=[l for l in lignes if l["du_restant"] > 0],
        historiques=dict(validees=len(tous_hist), reliees=len(ctx["liens"])),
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
            mouvements = _sans_part_historique(mouvements, liens_historiques(c))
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
            mouvements = _sans_part_historique(mouvements, liens_historiques(c))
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
    deja_historique (ce paiement est déjà relié à une facture historique : annuler d'abord),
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
            lh = liens_historiques(c)
            if any(l["mouvement_id"] == mouvement_id for l in lh):
                c.execute("ROLLBACK"); return "deja_historique"
            mouvements = _sans_part_historique(mouvements, lh)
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


# ----------------------------------------------------------------------------------------------------------------------------------- BILL-RAPPROCHER-HISTORIQUE : gestes
def confirmer_historique(fin_path, billing_path, mouvement_id, historique_id):
    """Confirme qu'un paiement règle une facture HISTORIQUE validée. Refait le contrôle dans la transaction : montant identique au centime à ce qui reste du paiement, facture
    datée au plus tard le jour du paiement, facture pas déjà reliée, paiement pas déjà relié à une facture historique. Une paire annulée peut être reconfirmée (geste humain).
    -> « ok » ou un code : mouvement_inconnu, historique_inconnue, deja_lie, deja_reliee (cette facture historique a déjà son paiement), montant_different, date_posterieure."""
    h = next((x for x in facturation.historiques(billing_path) if x["id"] == historique_id), None)
    if h is None: return "historique_inconnue"
    c = _open(fin_path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            mouvements, liens, _ = _etat(c)
            m = next((x for x in mouvements if x["id"] == mouvement_id and x["montant_centimes"] > 0), None)
            if m is None:
                c.execute("ROLLBACK"); return "mouvement_inconnu"
            lh = liens_historiques(c)
            if any(l["mouvement_id"] == mouvement_id for l in lh):
                c.execute("ROLLBACK"); return "deja_lie"
            if any(l["historique_id"] == historique_id for l in lh):
                c.execute("ROLLBACK"); return "deja_reliee"
            reste = m["montant_centimes"] - sum(l["montant_centimes"] for l in liens if l["mouvement_id"] == mouvement_id)
            if reste != h["montant"]:
                c.execute("ROLLBACK"); return "montant_different"
            if h["date"] > m["date"]:
                c.execute("ROLLBACK"); return "date_posterieure"
            c.execute("INSERT INTO fin_rapprochement_historique(mouvement_id,historique_id,facture_date,montant_centimes,statut,cree_le) VALUES(?,?,?,?,'actif',?)",
                      (mouvement_id, historique_id, h["date"], h["montant"], _now()))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally:
        c.close()
    journal.log(fin_path, "rapprochement_historique_confirme", compteur=1)
    return "ok"


def annuler_historique(fin_path, lien_id):
    """Annule un rapprochement avec une facture historique (la trace reste ; la paire n'est plus proposée). -> vrai si annulé."""
    c = _open(fin_path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            mv = c.execute("SELECT mouvement_id FROM fin_rapprochement_historique WHERE id=? AND statut='actif'", (lien_id,)).fetchone()
            n = c.execute("UPDATE fin_rapprochement_historique SET statut='annule', annule_le=? WHERE id=? AND statut='actif'", (_now(), lien_id)).rowcount
            if n and mv:          # le classement « rapprochement » (1100) n'est plus couvert : retiré tout de suite (comme pour une facture numérotée)
                c.execute("DELETE FROM fin_categorisation WHERE mouvement_id=? AND source='rapprochement'", (mv[0],))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally:
        c.close()
    if n: journal.log(fin_path, "rapprochement_historique_annule", compteur=1)
    return bool(n)


def pas_ce_paiement(fin_path, billing_path, facture_id, mouvement_id):
    """« Ce n'est pas elle : la compter à encaisser » : ce paiement n'est plus supposé régler cette facture numérotée (mémorisé). -> « ok » | facture_inconnue | mouvement_inconnu."""
    if not any(f["id"] == facture_id for f in facturation.factures(billing_path)): return "facture_inconnue"
    c = _open(fin_path)
    try:
        if not c.execute("SELECT 1 FROM fin_mouvement WHERE id=? AND montant_centimes>0", (mouvement_id,)).fetchone(): return "mouvement_inconnu"
        n = c.execute("INSERT OR IGNORE INTO fin_suivi_exclusion(facture_id,mouvement_id,cree_le) VALUES(?,?,?)", (facture_id, mouvement_id, _now())).rowcount
    finally:
        c.close()
    if n: journal.log(fin_path, "suivi_exclusion_posee", compteur=1)
    return "ok"


def reprendre_ce_paiement(fin_path, facture_id, mouvement_id):
    """Annule « ce n'est pas elle » : l'application peut de nouveau supposer que ce paiement règle cette facture. -> vrai si une ligne a été retirée."""
    c = _open(fin_path)
    try: n = c.execute("DELETE FROM fin_suivi_exclusion WHERE facture_id=? AND mouvement_id=?", (facture_id, mouvement_id)).rowcount
    finally: c.close()
    if n: journal.log(fin_path, "suivi_exclusion_retiree", compteur=1)
    return bool(n)


def exclusions(fin_path):
    """[{facture_id, mouvement_id, date, montant_centimes, nom}] : les « ce n'est pas elle » posés (pour les afficher et les annuler)."""
    c = _open(fin_path)
    try:
        if not _table(c, "fin_suivi_exclusion"): return []
        return [dict(r) for r in c.execute("""SELECT x.facture_id, x.mouvement_id, m.date, m.montant_centimes, COALESCE(NULLIF(TRIM(m.contrepartie),''), m.libelle) AS nom
                                              FROM fin_suivi_exclusion x JOIN fin_mouvement m ON m.id=x.mouvement_id ORDER BY m.date, x.facture_id""")]
    finally:
        c.close()
