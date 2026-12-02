"""Trésorerie (lot F6) : lit fin-annee.db (relevés, rapprochements, classements, échéances et récurrences du lot F4, échéances fiscales saisies) et la facturation (lecture seule, par
paiements/facturation.py), puis CONSTRUIT à chaque appel la prévision du compte UBS (normal et prudent). Rien n'est stocké de ce qui est calculé : seuls les réglages et les échéances fiscales
SAISIES le sont. N'écrit JAMAIS dans la base de facturation. Journal : codes et compteurs seulement. Société non assujettie à la TVA : aucune échéance ni montant de TVA ici."""
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone

from .. import journal
from ..comptabilite import service as compta
from ..grandlivre import recurrences as rec, service as gl, moteur as mo
from ..paiements import facturation, regles as regles_paiement, suivi, service as paiements_service
from . import prevision as pv

LIBELLE_MAX = 80
PLAFOND = 10 ** 11
# réglage -> (libellé, défaut, minimum, maximum, aide). Stockés dans fin_reglage (déjà là depuis F1) : aucune migration pour eux.
REGLAGES = {
    "tres_horizon": ("Horizon de la prévision (mois)", 3, 3, 6, "de 3 à 6 mois à partir de la fin du mois en cours"),
    "tres_marge_mois": ("Marge de sécurité (mois de charges fixes)", 3, 0, 12, "ce que le compte devrait toujours garder, exprimé en mois de charges fixes"),
    "tres_prudent_retard": ("Scénario prudent : encaissements en retard de (jours)", 30, 0, 180, "chaque encaissement attendu arrive plus tard"),
    "tres_prudent_charges": ("Scénario prudent : charges majorées de (%)", 10, 0, 100, "provision pour imprévus sur les paiements récurrents ou saisis"),
    "tres_prudent_carnet": ("Scénario prudent : part du travail pas encore facturé comptée (%)", 50, 0, 100, "le bon de commande pas encore facturé est le moins sûr"),
}
GENRES = {"acompte": "Acompte d'impôt", "solde": "Solde de l'impôt d'un exercice", "declaration": "Dépôt de la déclaration d'impôt", "pilier3a": "Versement au 3e pilier A"}


def _now(): return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def _iso(s):
    try: return date.fromisoformat(s).isoformat() == s
    except (TypeError, ValueError): return False


# --------------------------------------------------------------------------------------------------------------------------------------- réglages
def reglages(path):
    """{cle: valeur entière} : valeur enregistrée si elle est valide, sinon le défaut."""
    c = _open(path)
    try: brut = {r["cle"]: r["valeur"] for r in c.execute("SELECT cle, valeur FROM fin_reglage WHERE cle LIKE 'tres\\_%' ESCAPE '\\'")}
    finally: c.close()
    out = {}
    for cle, (_, defaut, lo, hi, _) in REGLAGES.items():
        v = brut.get(cle, "")
        out[cle] = int(v) if re.fullmatch("[0-9]{1,4}", v) and lo <= int(v) <= hi else defaut
    return out


def regler(path, cle, texte):
    """-> 'ok' | 'cle_inconnue' | 'valeur_invalide' (entier entre le minimum et le maximum du réglage)."""
    if cle not in REGLAGES: return "cle_inconnue"
    t = (texte or "").strip(); _, _, lo, hi, _ = REGLAGES[cle]
    if not (re.fullmatch("[0-9]{1,4}", t) and lo <= int(t) <= hi): return "valeur_invalide"
    c = _open(path)
    try: c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES(?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (cle, str(int(t))))
    finally: c.close()
    journal.log(path, "tresorerie_reglage", compteur=1)
    return "ok"


# --------------------------------------------------------------------------------------------------------------------------------------- échéances fiscales saisies
def echeances_fiscales(path):
    c = _open(path)
    try: return [dict(r) for r in c.execute("SELECT * FROM fin_tresor_echeance ORDER BY date, id")]
    finally: c.close()


def ajouter_echeance_fiscale(path, genre, annee, jour, montant, libelle, sur_compte=None):
    """montant : centimes (None permis pour « solde » = à estimer, et « declaration » = sans montant). sur_compte : le paiement part-il du compte UBS de la société ? (défaut : oui pour un acompte ou un
    solde, non pour le 3e pilier et la déclaration). -> 'ok' | 'genre_invalide' | 'annee_invalide' | 'date_invalide' | 'montant_invalide' | 'libelle_invalide'."""
    if genre not in GENRES: return "genre_invalide"
    if type(annee) is not int or not 2000 <= annee <= 2100: return "annee_invalide"
    if not _iso(jour): return "date_invalide"
    libelle = " ".join((libelle or "").split()) or GENRES[genre]
    if len(libelle) > LIBELLE_MAX: return "libelle_invalide"
    if genre == "declaration": montant, sur_compte = None, 0
    else:
        if montant is None and genre != "solde": return "montant_invalide"
        if montant is not None and (type(montant) is not int or not 0 < montant <= PLAFOND): return "montant_invalide"
        if sur_compte is None: sur_compte = 1 if genre in ("acompte", "solde") else 0
        sur_compte = 1 if sur_compte else 0
    compta.initialiser(path)
    c = _open(path)
    try: c.execute("INSERT INTO fin_tresor_echeance(genre,annee,date,montant,libelle,sur_compte,cree_le) VALUES(?,?,?,?,?,?,?)", (genre, annee, jour, montant, libelle, sur_compte, _now()))
    finally: c.close()
    journal.log(path, "echeance_fiscale_ajoutee", compteur=1)
    return "ok"


def supprimer_echeance_fiscale(path, ident):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_tresor_echeance WHERE id=?", (ident,)).rowcount
    finally: c.close()
    if n: journal.log(path, "echeance_fiscale_supprimee", compteur=n)
    return bool(n)


# --------------------------------------------------------------------------------------------------------------------------------------- construction
def _chf(n): return "%s%s.%02d" % ("-" if n < 0 else "", "{:,}".format(abs(n) // 100).replace(",", "’"), abs(n) % 100)


def construire(fin_path, billing_path, aujourd_hui, horizon=None):
    """Tout ce que la page affiche. aujourd_hui : date ISO du jour (injectée : les tests la figent). horizon : mois (3 à 6), sinon le réglage.
    Lève sqlite3.Error / OSError si une base est indisponible. Sans relevé importé (ou sans solde de clôture) : calculable = False, rien n'est inventé."""
    compta.initialiser(fin_path)
    cfg = reglages(fin_path)
    n_mois = horizon if horizon in (3, 4, 5, 6) else cfg["tres_horizon"]
    fin = pv.horizon_fin(aujourd_hui, n_mois)
    delai = facturation.delai_paiement(billing_path)
    c = _open(fin_path)
    try:
        dernier = c.execute("SELECT solde_cloture, periode_fin FROM fin_import WHERE periode_fin IS NOT NULL ORDER BY periode_fin DESC, id DESC LIMIT 1").fetchone()
        premier = c.execute("SELECT periode_debut FROM fin_import WHERE periode_debut IS NOT NULL ORDER BY periode_debut ASC, id ASC LIMIT 1").fetchone()
        # BILL-RC54 : la trésorerie suit l'ARGENT du compte : le total d'un ordre groupé (payé en une fois), jamais ses parties en plus
        mouvements = [dict(r) for r in c.execute("""SELECT m.id, m.date, m.montant_centimes, m.libelle, m.contrepartie, z.compte AS compte_classe FROM fin_mouvement m
                                                    LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id AND z.etat IN ('categorisee','validee')
                                                    WHERE m.id NOT IN (SELECT mouvement_id FROM fin_sous_mouvement) ORDER BY m.date, m.id""")]
        liens = [dict(r) for r in c.execute("SELECT id, mouvement_id, facture_id, montant_centimes FROM fin_rapprochement WHERE statut='actif'")]
        saisies_f4 = [dict(r) for r in c.execute("SELECT * FROM fin_echeance ORDER BY premiere, id")]
        ignorees = {(r["cle"], r["compte"]) for r in c.execute("SELECT cle, compte FROM fin_recurrence_ignoree")}
        fiscales = [dict(r) for r in c.execute("SELECT * FROM fin_tresor_echeance ORDER BY date, id")]
        ctx = paiements_service.contexte_suivi(c, billing_path)          # BILL-RAPPROCHER-HISTORIQUE : mêmes règles que le grand livre (factures historiques d'abord)
    finally: c.close()
    base = dict(aujourd_hui=aujourd_hui, fin=fin, horizon=n_mois, reglages=cfg, delai=delai, calculable=False, motif="", alertes=[], depart=None, solde_depart=None)
    if not dernier or dernier["solde_cloture"] is None:
        base["motif"] = "aucun_releve" if not dernier else "solde_inconnu"
        base["fiscales"] = [dict(e, etat="non_calculee", montant_effectif=e["montant"]) for e in fiscales]
        return base
    depart, solde = dernier["periode_fin"], dernier["solde_cloture"]
    flux = []

    # 1. factures émises pas encore payées (reste dû après rapprochements) : encaissement au plus tôt le lendemain du dernier relevé. Pas comptées : celles dont l'argent est déjà dans le relevé (paiement
    #    de même montant pas encore rapproché) et celles échues avant le premier relevé (payées, très probablement, avant qu'on les voie).
    factures = facturation.factures(billing_path)
    du, _ = regles_paiement.etat_depart(factures, liens)
    part = suivi.partager(factures, du, suivi.credits_libres(mouvements, liens + ctx["liens"]), premier["periode_debut"] if premier else None, delai,
                          historiques=ctx["historiques"], refus_historiques=ctx["refus"], exclusions=ctx["exclusions"])
    for f, reste in part["a_encaisser"]:
        quand = max((date.fromisoformat(f["date"]) + timedelta(days=delai)).isoformat(), (date.fromisoformat(depart) + timedelta(days=1)).isoformat())
        flux.append(dict(date=quand, montant=reste, categorie="facture", libelle="Facture " + f["numero"] + (" — " + f["client"] if f["client"] else "")))

    # 2. carnet de commandes : solde des bons de commande à facturer en fin de mois (HT : pas de TVA), encaissé après le délai de paiement
    sans_date = []
    for annee in range(date.fromisoformat(aujourd_hui).year, date.fromisoformat(fin).year + 1):
        carnet = facturation.carnet_commandes(billing_path, aujourd_hui, annee); sans_date = carnet["sans_date"] or sans_date
        for l in carnet["lignes"]:
            if l["montant"] <= 0: continue
            quand = (date.fromisoformat(pv.fin_de_mois(l["mois"] + "-01")) + timedelta(days=delai)).isoformat()
            quand = max(quand, (date.fromisoformat(depart) + timedelta(days=1)).isoformat())
            flux.append(dict(date=quand, montant=l["montant"], categorie="carnet", libelle="À facturer : " + l["projet"]))

    # 3. charges récurrentes repérées dans les relevés (paiements seulement : les encaissements viennent des factures et du carnet, jamais comptés deux fois)
    recurrables = []
    for m in mouvements:
        cible = m["compte_classe"]
        if cible is None or cible[0] not in "345678" or m["montant_centimes"] == 0: continue
        recurrables.append(dict(date=m["date"], compte=cible, cle=rec.cle(m["contrepartie"], m["libelle"]), montant=m["montant_centimes"]))
    charges_fixes = 0; detectees = []
    for r in rec.detecter(recurrables):
        if r["sens"] != "debit": continue
        r["ignoree"] = (r["cle"], r["compte"]) in ignorees; detectees.append(r)
        if r["ignoree"]: continue
        charges_fixes += pv.equivalent_mensuel(r["montant"], r["periodicite"])
        for d in rec.dates_futures(r["derniere"], r["periodicite"], r["jours"], depart, fin):
            flux.append(dict(date=d, montant=-r["montant"], categorie="charge", libelle=(r["cle"] or "Charge récurrente")[:LIBELLE_MAX]))

    # 4. échéances saisies dans le grand livre (lot F4) : paiements ou encaissements réguliers
    for e in saisies_f4:
        if e["sens"] == "debit": charges_fixes += pv.equivalent_mensuel(e["montant"], e["periodicite"])
        for d in rec.dates_echeance(e["premiere"], e["periodicite"], e["derniere"], depart, "2000-01-01", fin):
            flux.append(dict(date=d, montant=-e["montant"] if e["sens"] == "debit" else e["montant"], categorie="sortie" if e["sens"] == "debit" else "entree", libelle=e["libelle"]))

    # 5. échéances fiscales saisies (acomptes, solde, 3e pilier) : comptées seulement si elles partent du compte UBS et tombent après le dernier relevé.
    #    Un « solde » sans montant = reste à payer de la page Impôt MOINS les acomptes à venir déjà saisis ici pour le même exercice (sinon l'impôt serait compté deux fois).
    estimations = {}
    lignes_fiscales = []; alertes = []
    for e in fiscales:
        montant = e["montant"]; etat = ""
        if montant is None and e["genre"] == "solde":
            if e["annee"] not in estimations:
                try:
                    imp = gl.construire(fin_path, billing_path, e["annee"], aujourd_hui)["impot"]
                    estimations[e["annee"]] = imp["reste"] if imp.get("calculable") and imp.get("reste") is not None else None
                except (mo.ErreurComptable, sqlite3.Error, OSError): estimations[e["annee"]] = None
            montant = estimations[e["annee"]]
            if montant is not None:
                a_venir = sum(x["montant"] for x in fiscales if x["genre"] == "acompte" and x["annee"] == e["annee"] and x["sur_compte"] and x["montant"] and x["date"] > depart)
                montant = max(0, montant - a_venir)
        if e["date"] <= depart: etat = "passee"
        elif e["genre"] == "declaration": etat = "calendrier"          # sans montant : pas une question d'horizon, elle va dans le calendrier
        elif e["date"] > fin: etat = "hors_horizon"
        elif not e["sur_compte"]: etat = "hors_compte"
        elif montant is None and e["genre"] != "declaration": etat = "montant_inconnu"; alertes.append(dict(cle="montant_inconnu", texte="Le montant du « %s » n'est pas connu : il n'est pas compté dans la prévision. Le saisir, ou compléter la page Impôt." % e["libelle"]))
        else:
            etat = "comptee"
            if montant: flux.append(dict(date=e["date"], montant=-montant, categorie="impot", libelle=e["libelle"]))
        lignes_fiscales.append(dict(e, etat=etat, montant_effectif=montant, estime=e["montant"] is None and montant is not None))

    marge = cfg["tres_marge_mois"] * charges_fixes
    p = pv.prevoir(solde, depart, fin, flux, cfg["tres_prudent_retard"], cfg["tres_prudent_carnet"], cfg["tres_prudent_charges"], marge)

    notes = {k: sum(1 for f in p["normal"]["flux"] if f["categorie"] == c) for k, c in (("factures", "facture"), ("carnet", "carnet"), ("charges", "charge"), ("impots", "impot"))}
    notes["saisies"] = sum(1 for f in p["normal"]["flux"] if f["categorie"] in ("sortie", "entree"))          # nombres de mouvements prévus dans l'horizon

    # partie RÉELLE de la courbe : fins de mois des trois mois précédents (solde du relevé moins les mouvements postérieurs) et solde du dernier relevé
    reel = []
    debut_releves = premier["periode_debut"] if premier else depart
    cible = pv.fin_de_mois(depart)
    for k in range(1, 4):
        d = pv.ajouter_mois(cible, -k)
        if d >= depart or d < debut_releves: continue
        reel.append(dict(date=d, solde=pv.solde_a(d, solde, depart, [(m["date"], m["montant_centimes"]) for m in mouvements])))
    reel.sort(key=lambda x: x["date"]); reel.append(dict(date=depart, solde=solde))

    for a in gl.alertes_suivi(part):
        if a["cle"] in ("paiements_non_rapproches", "historiques_a_confirmer", "deja_recus", "factures_anciennes"): alertes.append(dict(cle=a["cle"], texte=a["texte"]))
    if not any(x["etat"] == "comptee" and x["genre"] in ("acompte", "solde") for x in lignes_fiscales):
        alertes.append(dict(cle="impot_non_compte", texte="L'impôt estimé de la société n'est pas dans cette prévision tant qu'aucune échéance d'impôt (acompte ou solde) n'est saisie à la section « Échéances fiscales » : le compte réel pourrait baisser davantage. Voir la page Impôt pour le montant."))
    if (date.fromisoformat(aujourd_hui) - date.fromisoformat(depart)).days > 35:
        alertes.append(dict(cle="releve_ancien", texte="Le dernier relevé importé s'arrête le %s : importez le relevé le plus récent pour une prévision fiable." % _jj(depart)))
    if not charges_fixes: alertes.append(dict(cle="sans_charges", texte="Aucune charge récurrente n'a été repérée : la marge de sécurité est nulle. Classer les relevés dans « Plan comptable » ou saisir des échéances dans le grand livre."))
    if sans_date: alertes.append(dict(cle="carnet_sans_date", texte="%d mandat%s sans date de début : son bon de commande est réparti à partir du mois en cours." % (len(sans_date), "s" if len(sans_date) > 1 else "")))
    return dict(base, calculable=True, depart=depart, solde_depart=solde, prevision=p, reel=reel, charges_fixes=charges_fixes, marge=marge, alertes=alertes, notes=notes,
                flux=flux, recurrences=detectees, fiscales=lignes_fiscales, fiscales_comptees=sum(1 for x in lignes_fiscales if x["etat"] == "comptee"), sans_date=sans_date)


def avec_flux(t, supplementaires):
    """Prévision recalculée comme si des mouvements SUPPLÉMENTAIRES (simulateur « Et si ? ») s'ajoutaient à ceux connus : calcul pur sur une copie des flux de `t` (résultat de construire), aucune
    base lue ni écrite. supplementaires : [{date, montant (signé), categorie, libelle}] ; la catégorie « scenario » n'est ni majorée ni retardée dans le scénario prudent."""
    cfg = t["reglages"]
    return pv.prevoir(t["solde_depart"], t["depart"], t["fin"], list(t["flux"]) + list(supplementaires), cfg["tres_prudent_retard"], cfg["tres_prudent_carnet"], cfg["tres_prudent_charges"], t["marge"])


def _jj(iso): return "%s.%s.%s" % (iso[8:10], iso[5:7], iso[:4])
