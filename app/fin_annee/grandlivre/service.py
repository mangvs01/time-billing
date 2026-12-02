"""Grand livre prévisionnel (lot F4) : lit fin-annee.db (relevés, rapprochements, classements, soldes d'ouverture, échéances) et la facturation (lecture seule, par paiements/facturation.py)
et CONSTRUIT, à chaque appel, les écritures à partie double, le compte de résultat et le bilan prévisionnels au 31/12. Rien n'est stocké de ce qui est calculé : seuls les réglages saisis
(soldes d'ouverture, échéances, coût horaire, récurrences ignorées) le sont. N'écrit JAMAIS dans la base de facturation. Journal : codes et compteurs seulement."""
import hashlib
import re
import sqlite3
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from .. import journal
from ..comptabilite import service as compta
from ..importation import tiers as tierslib
from ..anterieur import service as ant
from ..paiements import facturation, regles as regles_paiement, suivi, service as paiements_service
from ..impot import service as impot, donnees as dfisc
from . import moteur as mo, recurrences as rec, quittances as qt

LIBELLE_MAX = 80


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def _iso(s):
    try: return date.fromisoformat(s).isoformat() == s
    except (TypeError, ValueError): return False


def _fin_mois(iso):
    d = date.fromisoformat(iso); return date(d.year, d.month, monthrange(d.year, d.month)[1]).isoformat()


# --------------------------------------------------------------------------------------------------------------------------------------- réglages saisis
def ouverture(path, annee):
    """{compte: montant dans le sens naturel du compte} saisi pour l'année ; {} si rien."""
    c = _open(path)
    try: return {r["compte"]: r["montant"] for r in c.execute("SELECT compte, montant FROM fin_ouverture WHERE annee=? ORDER BY compte", (annee,))}
    finally: c.close()


def enregistrer_ouverture(path, annee, compte, centimes):
    """Pose (ou remplace) le solde d'ouverture d'un compte de bilan (classe 1 ou 2). Montant négatif accepté (correction de valeur : ducroire, perte reportée). 0 efface la ligne.
    -> 'ok' | 'compte_inconnu' | 'compte_hors_bilan' | 'montant_invalide'."""
    if type(centimes) is not int or abs(centimes) > 10 ** 11: return "montant_invalide"
    compta.initialiser(path)
    c = _open(path)
    try:
        r = c.execute("SELECT classe FROM fin_compte WHERE numero=?", (compte,)).fetchone()
        if r is None: return "compte_inconnu"
        if r["classe"] not in (1, 2): return "compte_hors_bilan"
        if centimes == 0: c.execute("DELETE FROM fin_ouverture WHERE annee=? AND compte=?", (annee, compte))
        else: c.execute("INSERT INTO fin_ouverture(annee,compte,montant,maj_le) VALUES(?,?,?,?) ON CONFLICT(annee,compte) DO UPDATE SET montant=excluded.montant, maj_le=excluded.maj_le", (annee, compte, centimes, _now()))
    finally: c.close()
    journal.log(path, "ouverture_enregistree" if centimes else "ouverture_effacee", compteur=1)
    return "ok"


def effacer_ouverture(path, annee, compte):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_ouverture WHERE annee=? AND compte=?", (annee, compte)).rowcount
    finally: c.close()
    if n: journal.log(path, "ouverture_effacee", compteur=n)
    return bool(n)


def echeances(path):
    c = _open(path)
    try: return [dict(r) for r in c.execute("SELECT e.*, k.libelle AS compte_libelle FROM fin_echeance e JOIN fin_compte k ON k.numero=e.compte ORDER BY e.premiere, e.id")]
    finally: c.close()


def ajouter_echeance(path, libelle, compte, sens, centimes, premiere, periodicite, derniere=None):
    """-> 'ok' | 'libelle_invalide' | 'compte_inconnu' | 'compte_non_utilise' | 'compte_bilan_refuse' | 'sens_invalide' | 'montant_invalide' | 'date_invalide' | 'periodicite_invalide'."""
    libelle = " ".join((libelle or "").split())
    if not 1 <= len(libelle) <= LIBELLE_MAX: return "libelle_invalide"
    if sens not in ("debit", "credit"): return "sens_invalide"
    if type(centimes) is not int or not 0 < centimes <= 10 ** 11: return "montant_invalide"
    if periodicite not in ("unique", "mensuelle", "trimestrielle", "annuelle"): return "periodicite_invalide"
    if not _iso(premiere) or (derniere and (not _iso(derniere) or derniere < premiere)): return "date_invalide"
    compta.initialiser(path)
    c = _open(path)
    try:
        r = c.execute("SELECT classe, utilise FROM fin_compte WHERE numero=?", (compte,)).fetchone()
        if r is None: return "compte_inconnu"
        if not r["utilise"]: return "compte_non_utilise"
        if r["classe"] in (1, 2): return "compte_bilan_refuse"          # une échéance prévoit une charge ou un produit ; le bilan n'est pas saisi à la main
        c.execute("INSERT INTO fin_echeance(libelle,compte,sens,montant,premiere,periodicite,derniere,cree_le) VALUES(?,?,?,?,?,?,?,?)", (libelle, compte, sens, centimes, premiere, periodicite, derniere or None, _now()))
    finally: c.close()
    journal.log(path, "echeance_ajoutee", compteur=1)
    return "ok"


def supprimer_echeance(path, echeance_id):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_echeance WHERE id=?", (echeance_id,)).rowcount
    finally: c.close()
    if n: journal.log(path, "echeance_supprimee", compteur=n)
    return bool(n)


def ignorer_recurrence(path, cle, compte):
    c = _open(path)
    try:
        if not c.execute("SELECT 1 FROM fin_compte WHERE numero=?", (compte,)).fetchone() or not cle or len(cle) > 200: return False
        n = c.execute("INSERT OR IGNORE INTO fin_recurrence_ignoree(cle,compte) VALUES(?,?)", (cle, compte)).rowcount
    finally: c.close()
    if n: journal.log(path, "recurrence_ignoree", compteur=1)
    return True


def reprendre_recurrence(path, cle, compte):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_recurrence_ignoree WHERE cle=? AND compte=?", (cle, compte)).rowcount
    finally: c.close()
    if n: journal.log(path, "recurrence_reprise", compteur=n)
    return bool(n)


def cout_horaire(path):
    """Coût horaire de revient (centimes) servant à valoriser les travaux en cours au bilan. Défaut 0 = prudent : aucun bénéfice latent (CO art. 960c, à confirmer par la fiduciaire [S])."""
    c = _open(path)
    try:
        r = c.execute("SELECT valeur FROM fin_reglage WHERE cle='cout_horaire'").fetchone()
        return int(r[0]) if r and re.fullmatch("[0-9]{1,12}", r[0]) else 0
    finally: c.close()


def regler_cout_horaire(path, centimes):
    if type(centimes) is not int or not 0 <= centimes <= 10 ** 7: return False
    c = _open(path)
    try: c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES('cout_horaire',?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (str(centimes),))
    finally: c.close()
    journal.log(path, "cout_horaire_regle", compteur=1)
    return True


# --------------------------------------------------------------------------------------------------------------------------------------- construction
def _signe_ouverture(numero, montant):
    """Sens naturel -> net débit : un compte d'actif (classe 1) se saisit au débit, un compte de passif (classe 2) au crédit."""
    return montant if numero[0] == "1" else -montant


def construire(fin_path, billing_path, annee, aujourd_hui):
    """Tout ce que l'écran et l'export affichent. aujourd_hui : date ISO du jour (injectée : les tests figent la date).
    Lève mo.ErreurComptable si une écriture n'est pas équilibrée (contrôle bloquant), sqlite3.Error / OSError si une base est indisponible."""
    compta.initialiser(fin_path)
    debut, fin = "%04d-01-01" % annee, "%04d-12-31" % annee
    delai = facturation.delai_paiement(billing_path)
    c = _open(fin_path)
    try:
        plan_rows = {r["numero"]: dict(r) for r in c.execute("SELECT * FROM fin_compte")}
        imp = c.execute("SELECT MIN(periode_debut) AS d, MAX(periode_fin) AS f, COUNT(*) AS n FROM fin_import").fetchone()
        dernier = c.execute("SELECT solde_cloture, periode_fin FROM fin_import ORDER BY periode_fin DESC, id DESC LIMIT 1").fetchone()
        premier = c.execute("SELECT solde_ouverture, periode_debut FROM fin_import ORDER BY periode_debut ASC, id ASC LIMIT 1").fetchone()
        # BILL-RC54 : un mouvement découpé (ordre groupé UBS, ventilation) est compté par SES PARTIES, jamais en plus de son total
        mouvements = [dict(r) for r in c.execute("""SELECT m.id, m.date, m.montant_centimes, m.libelle, m.contrepartie, m.ref_banque, z.compte AS compte_classe FROM fin_mouvement m
                                                    LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id AND z.etat IN ('categorisee','validee')
                                                    WHERE m.id NOT IN (SELECT parent_id FROM fin_sous_mouvement) ORDER BY m.date, m.id""")]
        liens = [dict(r) for r in c.execute("SELECT id, mouvement_id, facture_id, facture_numero, montant_centimes FROM fin_rapprochement WHERE statut='actif' ORDER BY id")]
        ouv_nat = {r["compte"]: r["montant"] for r in c.execute("SELECT compte, montant FROM fin_ouverture WHERE annee=?", (annee,))}
        # BILL-RC54 : soldes repris du bilan de l'exercice précédent (comptes annuels déposés), seulement pour les comptes SANS saisie manuelle (la saisie passe avant)
        ouv_reprise = ant.ouverture_reprise(c, annee)
        ouv_saisie = set(ouv_nat)
        ouv_nat = dict(ouv_reprise, **ouv_nat)
        saisies = [dict(r) for r in c.execute("SELECT * FROM fin_echeance ORDER BY premiere, id")]
        ignorees = {(r["cle"], r["compte"]) for r in c.execute("SELECT cle, compte FROM fin_recurrence_ignoree")}
        # BILL-RAPPROCHER-HISTORIQUE : paiements reliés à des factures historiques, factures historiques encore libres, « ce n'est pas elle », constats de l'exercice
        ctx = paiements_service.contexte_suivi(c, billing_path)
        avis_annee = _avis(c, annee)
        vues = qt.lire(c, annee)          # BILL-ALERTES-QUITTANCER : alertes marquées « vues » pour cet exercice (actives)
        exclus = [dict(r) for r in c.execute("""SELECT x.facture_id, x.mouvement_id, m.date, m.montant_centimes, m.contrepartie, m.libelle FROM fin_suivi_exclusion x
                                                JOIN fin_mouvement m ON m.id=x.mouvement_id ORDER BY m.date, x.facture_id""")] if paiements_service._table(c, "fin_suivi_exclusion") else []
    finally: c.close()
    cout = cout_horaire(fin_path)
    plan = {n: r["libelle"] for n, r in plan_rows.items()}; plan[mo.ATTENTE] = mo.LIBELLE_ATTENTE
    for k in (mo.BANQUE, mo.DEBITEURS, mo.HONORAIRES, mo.REDUCTIONS, mo.TRAVAUX_EN_COURS, mo.VARIATION_TRAVAUX, mo.TVA_DUE):
        if k not in plan_rows: raise mo.ErreurComptable("compte_technique_absent")
    bascule = None
    if imp["f"]:
        bascule = max(imp["f"], max((m["date"] for m in mouvements), default=imp["f"]))
        bascule = min(bascule, fin)
        if bascule < debut: bascule = None          # le dernier relevé est d'une année précédente : tout l'exercice est projeté
    debut_prevu = (date.fromisoformat(bascule) + timedelta(days=1)).isoformat() if bascule else max(aujourd_hui, debut)
    avant_prevu = (date.fromisoformat(debut_prevu) - timedelta(days=1)).isoformat()
    ecr, alertes_tva = [], 0; pieces_tva = []
    lien_total = {}
    lien_factures = {}
    for l in liens:
        lien_total[l["mouvement_id"]] = lien_total.get(l["mouvement_id"], 0) + l["montant_centimes"]
        if l["facture_numero"] not in lien_factures.setdefault(l["mouvement_id"], []): lien_factures[l["mouvement_id"]].append(l["facture_numero"])
    for l in ctx["liens"]:          # un paiement relié à une facture historique solde les débiteurs (la facture historique a déjà compté le produit : rien de plus en produit)
        lien_total[l["mouvement_id"]] = lien_total.get(l["mouvement_id"], 0) + l["montant_centimes"]
        lien_factures.setdefault(l["mouvement_id"], []).append("historique du " + _jj(l["facture_date"]))

    # --- 1. RÉEL : mouvements UBS (classés par F3 ; sinon relié à une facture -> débiteurs ; sinon compte d'attente ; un encaissement relié EN PARTIE est coupé : la part reliée aux débiteurs, le reste en attente)
    nb_non_classes = 0; recurrables = []; en_produit = 0; ids_attente = []; ids_en_produit = []
    for m in mouvements:
        montant = m["montant_centimes"]
        if montant == 0: continue
        if m["compte_classe"] and m["compte_classe"][0] in "345678":           # toute l'histoire sert à repérer les charges qui reviennent (une prime annuelle ne se voit pas dans une seule année)
            recurrables.append(dict(date=m["date"], compte=m["compte_classe"], cle=rec.cle(m["contrepartie"], m["libelle"]), montant=montant))
        if not debut <= m["date"] <= fin: continue
        cible = m["compte_classe"]
        nom = tierslib.libelle_affiche(m["libelle"], m["contrepartie"])[:LIBELLE_MAX]      # BILL-RC54 : « tiers — motif » pour un export CSV UBS ; sinon comme avant
        piece = _piece_releve(m, lien_factures.get(m["id"], []))
        parts = [(cible, abs(montant))] if cible else None
        if cible is None:
            lie = lien_total.get(m["id"], 0)
            if montant > 0 and 0 < lie <= montant:
                parts = [(mo.DEBITEURS, lie)] + ([(mo.ATTENTE, montant - lie)] if montant > lie else [])
                nb_non_classes += 1 if montant > lie else 0
                if montant > lie: ids_attente.append(m["id"])
            else: parts = [(mo.ATTENTE, abs(montant))]; nb_non_classes += 1; ids_attente.append(m["id"])
        elif montant > 0 and cible[0] == "3": en_produit += 1; ids_en_produit.append(m["id"])
        for compte, a in parts:
            ecr.append(mo.ecriture(m["date"], mo.REEL, "releve", nom, [(mo.BANQUE, a)] if montant > 0 else [(compte, a)], [(compte, a)] if montant > 0 else [(mo.BANQUE, a)], ref="mouvement", piece=piece))

    # --- 2. RÉEL : factures émises, avoirs, factures historiques validées (facturation lue seulement)
    mat = facturation.ecritures_factures(billing_path)
    for f in mat["factures"]:
        if not debut <= f["date"] <= fin or f["ttc"] <= 0: continue
        # BILLING-AUTRES-NEGATIF: a rebate granted on the invoice (negative « AUTRES ») is booked like the credit notes, on the reductions account (3800): the fees
        # account receives the amount before the rebate, the reductions account the rebate; the net HT and the debtor stay those of the invoice. Without a rebate: unchanged.
        remise = f.get("remise") or 0
        credits = ([(mo.HONORAIRES, f["ht"] + remise)] if f["ht"] + remise > 0 else []) + ([(mo.TVA_DUE, f["tva"])] if f["tva"] > 0 else [])
        alertes_tva += 1 if f["tva"] else 0
        if f["tva"]: pieces_tva.append("f%d" % f["id"])
        ecr.append(mo.ecriture(f["date"], mo.REEL, "facture", "Facture " + f["numero"], [(mo.DEBITEURS, f["ttc"])] + ([(mo.REDUCTIONS, remise)] if remise > 0 else []), credits,
                               ref=f["numero"], piece="Facture " + f["numero"]))
    for a in mat["avoirs"]:
        if not debut <= a["date"] <= fin or a["ttc"] <= 0: continue
        debits = ([(mo.REDUCTIONS, a["ht"])] if a["ht"] > 0 else []) + ([(mo.TVA_DUE, a["tva"])] if a["tva"] > 0 else [])
        alertes_tva += 1 if a["tva"] else 0
        if a["tva"]: pieces_tva.append("a" + hashlib.sha256(repr((a["date"], a["facture"], a.get("reference"), a["ttc"], a["tva"])).encode("utf-8")).hexdigest()[:16])
        ecr.append(mo.ecriture(a["date"], mo.REEL, "avoir", "Avoir sur la facture " + a["facture"] if a["facture"] else "Avoir", debits, [(mo.DEBITEURS, a["ttc"])], ref=a["facture"], piece=("Avoir " + a["reference"]) if a.get("reference") else ("Avoir sur la facture " + a["facture"] if a["facture"] else "Avoir")))
    for h in mat["historiques"]:
        if not debut <= h["date"] <= fin or h["ht"] <= 0: continue
        ecr.append(mo.ecriture(h["date"], mo.REEL, "facture_historique", "Facture historique " + h["ref"] if h["ref"] else "Facture historique", [(mo.DEBITEURS, h["ht"])], [(mo.HONORAIRES, h["ht"])], ref=h["ref"], piece="Facture historique " + h["ref"] if h["ref"] else "Facture historique"))

    # --- 3. PRÉVU : encaissement des factures encore ouvertes (reste dû après rapprochements), au plus tôt le lendemain de la bascule ; JAMAIS une facture dont l'argent est déjà dans le relevé
    factures = facturation.factures(billing_path)
    du, _ = regles_paiement.etat_depart(factures, liens)
    part = suivi.partager(factures, du, suivi.credits_libres(mouvements, liens + ctx["liens"]), imp["d"], delai,
                          historiques=ctx["historiques"], refus_historiques=ctx["refus"], exclusions=ctx["exclusions"])
    for f, reste in part["a_encaisser"]:
        quand = max((date.fromisoformat(f["date"]) + timedelta(days=delai)).isoformat(), debut_prevu)
        if quand <= fin: ecr.append(mo.ecriture(quand, mo.PREVU, "encaissement_prevu", "Encaissement attendu de la facture " + f["numero"], [(mo.BANQUE, reste)], [(mo.DEBITEURS, reste)], ref=f["numero"]))

    # --- 4. PRÉVU : carnet de commandes (solde des bons de commande réparti sur les mois restants) et son encaissement
    carnet = facturation.carnet_commandes(billing_path, aujourd_hui, annee)
    for l in carnet["lignes"]:
        if l["montant"] <= 0: continue
        jour = _fin_mois(l["mois"] + "-01")
        ecr.append(mo.ecriture(jour, mo.PREVU, "carnet", "Mandat à facturer : " + l["projet"], [(mo.DEBITEURS, l["montant"])], [(mo.HONORAIRES, l["montant"])], ref=l["projet"]))
        paye = (date.fromisoformat(jour) + timedelta(days=delai)).isoformat()
        if paye <= fin: ecr.append(mo.ecriture(paye, mo.PREVU, "encaissement_prevu", "Encaissement attendu : " + l["projet"], [(mo.BANQUE, l["montant"])], [(mo.DEBITEURS, l["montant"])], ref=l["projet"]))

    # --- 5. PRÉVU : travaux en cours = heures non facturées, au COÛT (défaut 0 = prudent) ; la valeur de vente reste à part. Les heures non facturées sont celles d'AUJOURD'HUI : elles ne valent que pour l'exercice en cours.
    exercice_courant = annee == date.fromisoformat(aujourd_hui).year
    en_cours = facturation.travaux_en_cours(billing_path) if exercice_courant else []
    jours_carnet = {}
    for l in carnet["lignes"]: jours_carnet[l["projet"]] = jours_carnet.get(l["projet"], 0) + l["montant"]
    heures = vente = valeur_cout = Decimal(0); lignes_tec = []
    for t in en_cours:
        deja = (Decimal(jours_carnet.get(t["projet"], 0)) / Decimal(t["taux"])) if t["taux"] > 0 else Decimal(0)           # jours que le carnet facturera avant le 31/12
        reste_h = max(Decimal(0), t["heures"] - deja * t["heures_par_jour"])
        v = (t["heures"] * Decimal(t["taux"]) / t["heures_par_jour"]) if t["heures_par_jour"] else Decimal(0)
        heures += t["heures"]; vente += v; valeur_cout += reste_h * Decimal(cout)
        lignes_tec.append(dict(projet=t["projet"], heures=t["heures"], jours=t["jours"], vente=int(v.quantize(Decimal(1), ROUND_HALF_UP)), heures_au_bilan=reste_h))
    valeur = int(valeur_cout.quantize(Decimal(1), ROUND_HALF_UP))
    ouv_tec = ouv_nat.get(mo.TRAVAUX_EN_COURS, 0)
    tec_gardes = False
    if not exercice_courant: valeur = ouv_tec                      # exercice autre que l'année en cours : aucune projection des heures, le solde d'ouverture est gardé tel quel
    elif cout == 0 and ouv_tec: valeur = ouv_tec; tec_gardes = True       # sans coût horaire saisi, effacer des travaux en cours d'ouverture créerait une perte fictive : on les garde et on le dit
    variation = valeur - ouv_tec
    if variation > 0: ecr.append(mo.ecriture(fin, mo.PREVU, "travaux_en_cours", "Variation des travaux en cours", [(mo.TRAVAUX_EN_COURS, variation)], [(mo.VARIATION_TRAVAUX, variation)]))
    elif variation < 0: ecr.append(mo.ecriture(fin, mo.PREVU, "travaux_en_cours", "Variation des travaux en cours", [(mo.VARIATION_TRAVAUX, -variation)], [(mo.TRAVAUX_EN_COURS, -variation)]))

    # --- 6. PRÉVU : récurrences détectées dans les mouvements classés, et échéances saisies
    detectees = []
    for r in rec.detecter(recurrables):
        futures = rec.dates_futures(r["derniere"], r["periodicite"], r["jours"], avant_prevu, fin)
        r["ignoree"] = (r["cle"], r["compte"]) in ignorees; r["futures"] = futures; r["libelle_compte"] = plan.get(r["compte"], r["compte"])
        detectees.append(r)
        if r["ignoree"] or r["montant"] <= 0: continue
        for d in futures:
            nom = r["cle"][:LIBELLE_MAX] or "Récurrence"
            ecr.append(mo.ecriture(d, mo.PREVU, "recurrence", nom, [(r["compte"], r["montant"])] if r["sens"] == "debit" else [(mo.BANQUE, r["montant"])],
                                   [(mo.BANQUE, r["montant"])] if r["sens"] == "debit" else [(r["compte"], r["montant"])]))
    for e in saisies:
        for d in rec.dates_echeance(e["premiere"], e["periodicite"], e["derniere"], avant_prevu, debut, fin):
            ecr.append(mo.ecriture(d, mo.PREVU, "echeance", e["libelle"], [(e["compte"], e["montant"])] if e["sens"] == "debit" else [(mo.BANQUE, e["montant"])],
                                   [(mo.BANQUE, e["montant"])] if e["sens"] == "debit" else [(e["compte"], e["montant"])]))
    for e in saisies: e["compte_libelle"] = plan.get(e["compte"], e["compte"])

    # --- 7. PRÉVU : impôt estimé de l'exercice (lot F5), réinjecté comme charge (8900) et impôts courus (2300), SEULEMENT si le calcul est complet (taux saisis) : jamais un « 0 » à la place d'un taux manquant
    avant = sum(c - d for e in ecr for compte, d, c in e.lignes if compte[0] in "3456789" and compte != impot.CHARGE_IMPOT)
    deja = sum(d - c for e in ecr for compte, d, c in e.lignes if compte == impot.CHARGE_IMPOT)
    deja_col = {col: sum(d - c for e in ecr if e.statut == col for compte, d, c in e.lignes if compte == impot.CHARGE_IMPOT) for col in (mo.REEL, mo.PREVU)}
    estim = impot.estimation(fin_path, annee, avant, ouv_nat, charge_deja_comptee=deja)
    estim["avant_impot"] = avant
    if estim["a_ecrire"] > 0: ecr.append(mo.ecriture(fin, mo.PREVU, "impot", "Impôt estimé de l'exercice (impôts courus)", [(impot.CHARGE_IMPOT, estim["a_ecrire"])], [(impot.IMPOTS_COURUS, estim["a_ecrire"])]))
    elif estim["a_ecrire"] < 0: ecr.append(mo.ecriture(fin, mo.PREVU, "impot", "Impôt estimé de l'exercice (impôts courus)", [(impot.IMPOTS_COURUS, -estim["a_ecrire"])], [(impot.CHARGE_IMPOT, -estim["a_ecrire"])]))
    estim["reinjecte"] = bool(estim["calculable"] and estim["a_ecrire"] != 0)
    ecr.sort(key=lambda e: (e.date, 0 if e.statut == mo.REEL else 1))

    # --- états et contrôles
    ouverture_nette = {n: _signe_ouverture(n, v) for n, v in ouv_nat.items()} if ouv_nat else None
    etats = mo.etats(plan, ouverture_nette, ecr, apres_impot=estim["reinjecte"])
    tot = etats["resultat"]["total"]; ajout = estim["a_ecrire"] if estim["reinjecte"] else 0           # bénéfice AVANT impôt, par colonne : l'impôt est une écriture « prévue »
    estim["avant"] = dict(reel=tot[mo.REEL] + deja_col[mo.REEL], prevu=tot[mo.PREVU] + ajout + deja_col[mo.PREVU], total=tot["total"] + ajout + deja)       # = bénéfice avant TOUT impôt sur le bénéfice : le même chiffre que la page Impôt
    debits, credits_total = mo.equilibre(ecr)
    s = mo.soldes(ecr)
    controles = [dict(cle="partie_double", niveau="ok", texte="Partie double : chaque écriture est équilibrée (débit = crédit), %d écritures." % len(ecr))]
    b = etats["bilan"]
    if b["affiche"]:
        controles.append(dict(cle="actif_passif", niveau="ok" if b["equilibre"] else "bloquant",
                              texte="Bilan : total de l'actif = total du passif (réel, prévu et au 31/12)." if b["equilibre"] else "Bilan déséquilibré : l'actif et le passif ne sont pas égaux. Ne pas utiliser ces chiffres."))
    elif b["motif"] == "ouverture_absente": controles.append(dict(cle="actif_passif", niveau="alerte", texte="Bilan non affiché : saisissez d'abord les soldes d'ouverture au 1er janvier (bilan de clôture de l'an dernier)."))
    else: controles.append(dict(cle="actif_passif", niveau="bloquant", texte="Bilan non affiché : les soldes d'ouverture ne sont pas équilibrés (actif ≠ passif, écart de %s CHF)." % _chf(b["ouverture_ecart"])))
    if dernier and dernier["solde_cloture"] is not None:
        calcule = _signe_ouverture(mo.BANQUE, ouv_nat.get(mo.BANQUE, 0)) + s.get(mo.BANQUE, {}).get(mo.REEL, 0)
        if calcule == dernier["solde_cloture"]: controles.append(dict(cle="banque", niveau="ok", texte="Compte UBS du grand livre = solde du dernier relevé (%s CHF)." % _chf(calcule)))
        else: controles.append(dict(cle="banque", niveau="alerte", texte="Compte UBS du grand livre (%s CHF) ≠ solde du dernier relevé (%s CHF)%s : un solde d'ouverture ou un relevé manque." % (_chf(calcule), _chf(dernier["solde_cloture"]),
                                    "" if mo.BANQUE in ouv_nat else " — le solde d'ouverture du compte UBS n'est pas saisi")))
    if not imp["n"]: controles.append(dict(cle="releves", niveau="alerte", texte="Aucun relevé UBS importé : tout est prévu, rien n'est réel côté banque."))
    elif imp["d"] > debut:
        # BILL-RAPPROCHER-HISTORIQUE : le propriétaire peut dire « c'est normal : pas de mouvements avant cette date » (mémorisé pour l'exercice et CETTE date ; annulable).
        # Le contrôle du solde d'ouverture (compte UBS = solde du dernier relevé) n'est pas touché : il continue de dire s'il manque quelque chose.
        if avis_annee.get("releves_debut_normal") == imp["d"]:
            controles.append(dict(cle="releves", niveau="ok", texte="Premier relevé le %s : vous avez indiqué qu'il n'y a pas eu de mouvements avant cette date, rien ne manque." % _jj(imp["d"]),
                                  geste=dict(type="releves_annuler")))
        else:
            controles.append(dict(cle="releves", niveau="alerte", texte="Le premier relevé commence le %s : les mouvements bancaires de janvier à cette date manquent. S'il n'y a eu aucun mouvement avant cette date, dites-le avec le bouton : l'alerte deviendra une ligne « OK »." % _jj(imp["d"]),
                                  geste=dict(type="releves_normal", date=imp["d"])))
    if nb_non_classes: controles.append(dict(cle="non_classes", niveau="alerte", texte="%d mouvement%s UBS pas encore classé%s : en compte d'attente. Les classer dans « Plan comptable »." % (nb_non_classes, "s" if nb_non_classes > 1 else "", "s" if nb_non_classes > 1 else "")))
    if alertes_tva: controles.append(dict(cle="tva", niveau="alerte", texte="%d facture%s ou avoir%s comporte%s de la TVA alors que la société n'est pas assujettie : le montant est porté au compte de TVA due, à examiner." % (alertes_tva, "s" if alertes_tva > 1 else "", "s" if alertes_tva > 1 else "", "nt" if alertes_tva > 1 else "")))
    deb = s.get(mo.DEBITEURS, {mo.REEL: 0, mo.PREVU: 0}); deb_total = _signe_ouverture(mo.DEBITEURS, ouv_nat.get(mo.DEBITEURS, 0)) + deb[mo.REEL] + deb[mo.PREVU]
    if deb_total < 0: controles.append(dict(cle="debiteurs_negatifs", niveau="alerte", texte="Les débiteurs sont négatifs au 31/12 : il manque probablement des débiteurs d'ouverture (factures de l'an dernier payées cette année)."))
    controles.extend(alertes_suivi(part, en_produit, tec_gardes, exercice_courant))
    controles.extend(lignes_exclusions(exclus, factures, du))
    tva = alerte_seuil_tva(etats["resultat"]["produits"]["total"], volontaire=bool(avis_annee.get("seuil_tva_volontaire")))
    controles[0:0] = [x for x in tva if x.get("en_tete")]          # au seuil, ou marge sous 5 % alors que c'est « volontaire » : en tête de la liste, visible d'abord
    controles.extend(x for x in tva if not x.get("en_tete"))
    # BILL-ALERTES-QUITTANCER : SITUATION de chaque alerte (ce qui la rend unique) ; une alerte « vue » revient dès qu'un élément nouveau apparaît
    situations = dict(actif_passif=["ouverture_absente"], releves=["aucun_releve"] if not imp["n"] else None,
                      non_classes=["m%d" % i for i in ids_attente], tva=pieces_tva, debiteurs_negatifs=["%d" % deb_total],
                      paiements_non_rapproches=["m%d" % x["id"] for x in part["credits_restants"]],
                      historiques_a_confirmer=["m%d-h%d" % (x["id"], h["id"]) for x, h in part.get("historiques_probables") or []],
                      factures_anciennes=["f%d" % f["id"] for f, _ in part["hors_suivi"]], encaissement_en_produit=["m%d" % i for i in ids_en_produit],
                      travaux_en_cours_gardes=["%d" % ouv_tec], exercice_autre=["exercice_autre"])
    if dernier and dernier["solde_cloture"] is not None:
        situations["banque"] = ["%d|%d|%s" % (calcule, dernier["solde_cloture"], dernier["periode_fin"])]
    controles, alertes_vues = qt.appliquer(controles, situations, vues)
    suggestion = premier["solde_ouverture"] if premier and premier["solde_ouverture"] is not None and premier["periode_debut"] <= debut else None
    libres = part["credits_restants"] + [c for c, _ in part["historiques_probables"]]          # pas encore rapprochés : ceux qui ont une facture historique à confirmer aussi
    suivi_paiements = dict(non_rapproches=len(libres), montant=sum(c["montant"] for c in libres), deja_recus=len(part["deja_recu"]), anciennes=len(part["hors_suivi"]),
                           historiques=len(part["historiques_probables"]))
    return dict(ouverture_reprise=ouv_reprise, ouverture_saisie=ouv_saisie, annee=annee, suivi_paiements=suivi_paiements, bascule=bascule, debut_prevu=debut_prevu, aujourd_hui=aujourd_hui, ecritures=ecr, plan=plan, plan_rows=plan_rows, ouverture=ouv_nat, etats=etats, controles=controles,
                bloquant=any(x["niveau"] == "bloquant" for x in controles), totaux_partie_double=(debits, credits_total), nb_non_classes=nb_non_classes, delai=delai,
                travaux=dict(heures=heures, vente=vente, cout_horaire=cout, valeur=valeur, ouverture=ouv_tec, variation=variation, lignes=lignes_tec),
                carnet=carnet, recurrences=detectees, alertes_vues=alertes_vues, saisies=saisies, suggestion_banque=suggestion, nb_releves=imp["n"], releves_du=imp["d"],
                grand_livre=grand_livre(plan, ouverture_nette, ecr), impot=estim)


MARGE_TVA_POURCENT = 5          # seuil « volontaire, ne pas dépasser » : ré-alerte quand la marge passe sous 5 % du seuil


def alerte_seuil_tva(chiffre_affaires, volontaire=False):
    """La société n'est pas assujettie à la TVA tant que son chiffre d'affaires reste sous le seuil (fichier de données fiscales, jamais écrit ici). Alerte à 80 % du seuil, puis au seuil. [] si le seuil est illisible.
    BILL-RAPPROCHER-HISTORIQUE : volontaire = le propriétaire a indiqué « c'est volontaire, ne pas dépasser » (mémorisé par exercice, annulable) : l'alerte à 80 % devient une ligne
    d'information (niveau « info ») avec la marge restante ; ré-alerte seulement si la marge passe sous 5 % du seuil, ou au seuil (toujours)."""
    try: seuil = dfisc.decimal(dfisc.lire(), "tva.seuil_chiffre_affaires")
    except dfisc.ErreurDonnees: return []
    if seuil is None or seuil <= 0: return []
    s = int(seuil * 100); ca = chiffre_affaires
    if ca >= s: return [dict(cle="seuil_tva", niveau="alerte", texte="Le chiffre d'affaires projeté de l'exercice (%s CHF) atteint ou dépasse le seuil de %s CHF au-delà duquel l'assujettissement à la TVA est à examiner : en parler à la fiduciaire." % (_chf(ca), _chf(s)),
                             geste=dict(type="tva_annuler") if volontaire else None, en_tete=True,
                             situation=None if volontaire else ["%d|%d" % (s, ca * 100 // (s * MARGE_TVA_POURCENT))])]          # « vue » : revient si le seuil change ou si le chiffre d'affaires change de tranche de 5 % du seuil
    marge = s - ca
    if volontaire:
        if marge * 100 < s * MARGE_TVA_POURCENT:
            return [dict(cle="seuil_tva", niveau="alerte", texte="Seuil de TVA : il ne reste que %s CHF de marge (moins de %d %% du seuil de %s CHF ; chiffre d'affaires projeté %s CHF). Vous avez indiqué ne pas vouloir dépasser le seuil : à surveiller avant toute nouvelle facture." % (
                _chf(marge), MARGE_TVA_POURCENT, _chf(s), _chf(ca)), geste=dict(type="tva_annuler"), en_tete=True)]
        return [dict(cle="seuil_tva", niveau="info", texte="Chiffre d'affaires projeté %s CHF sur seuil %s CHF : marge %s CHF (rester sous le seuil est volontaire ; nouvelle alerte si la marge passe sous %d %% du seuil)." % (
            _chf(ca), _chf(s), _chf(marge), MARGE_TVA_POURCENT), geste=dict(type="tva_annuler"))]
    if ca * 100 >= s * 80: return [dict(cle="seuil_tva", niveau="alerte", texte="Le chiffre d'affaires projeté de l'exercice (%s CHF) approche le seuil de %s CHF au-delà duquel l'assujettissement à la TVA est à examiner (alerte dès 80 %%)." % (_chf(ca), _chf(s)),
                                       geste=dict(type="tva_volontaire"))]
    return []


def alertes_suivi(part, en_produit=0, tec_gardes=False, exercice_courant=True):
    """Alertes communes (F8) sur ce qui peut fausser l'encaissement prévu : paiements reçus pas rapprochés, factures anciennes, encaissements rangés en produit, travaux en cours gardés."""
    out = []
    restants = part["credits_restants"]
    if restants and (part["a_encaisser"] or part["deja_recu"] or part.get("historiques_probables")):
        out.append(dict(cle="paiements_non_rapproches", niveau="alerte", texte="%d paiement%s reçu%s (%s CHF) pas encore rapproché%s d'une facture : l'encaissement prévu de factures peut être compté deux fois. Les rapprocher dans « Paiements et factures »." % (
            len(restants), "s" if len(restants) > 1 else "", "s" if len(restants) > 1 else "", _chf(sum(c["montant"] for c in restants)), "s" if len(restants) > 1 else "")))
    hp = part.get("historiques_probables") or []
    if hp:
        out.append(dict(cle="historiques_a_confirmer", niveau="alerte", texte="%d paiement%s reçu%s (%s CHF) correspond%s chacun, au centime, à une facture historique datée d'avant le paiement : sans doute %s règlement%s. À confirmer d'un clic dans « Paiements et factures » (rien n'est relié d'office)." % (
            len(hp), "s" if len(hp) > 1 else "", "s" if len(hp) > 1 else "", _chf(sum(c["montant"] for c, _ in hp)), "ent" if len(hp) > 1 else "", "leurs" if len(hp) > 1 else "son", "s" if len(hp) > 1 else "")))
    credits = part.get("credits") or {}
    for f, reste, cid in part["deja_recu"]:          # une ligne PAR facture : laquelle, quel paiement, pourquoi, et deux gestes (rapprocher ; ce n'est pas elle)
        c = credits.get(cid) or {}
        payeur = (c.get("nom") or "").strip()
        out.append(dict(cle="deja_recus", niveau="alerte", texte="La facture %s%s du %s (%s CHF) semble déjà payée : un paiement de %s CHF reçu le %s%s est dans le relevé, du même montant et arrivé après la date de la facture, sans être relié à aucune facture. L'application le suppose : elle ne compte donc pas cette facture comme encaissement à venir." % (
            f["numero"], (" (mandat « %s »)" % f["projet"]) if f.get("projet") else "", _jj(f["date"]), _chf(reste), _chf(c.get("montant", reste)), _jj(c["date"]) if c.get("date") else "?", (" de « %s »" % payeur[:80]) if payeur else ""),
            geste=dict(type="deja_recu", facture_id=f["id"], mouvement_id=cid)))
    if part["hors_suivi"]:
        out.append(dict(cle="factures_anciennes", niveau="alerte", texte="%d facture%s ouverte%s (%s CHF) est échue avant le premier relevé importé : on ne sait pas si elle a été payée, elle n'est pas comptée comme encaissement à venir. Si elle est vraiment impayée, importer le relevé qui la couvre ou la saisir dans les soldes d'ouverture." % (
            len(part["hors_suivi"]), "s" if len(part["hors_suivi"]) > 1 else "", "s" if len(part["hors_suivi"]) > 1 else "", _chf(sum(x[1] for x in part["hors_suivi"])))))
    if en_produit:
        out.append(dict(cle="encaissement_en_produit", niveau="alerte", texte="%d encaissement%s est classé%s en produit (compte 3…) : une facture compte déjà le produit, un paiement de client va en « Débiteurs » (1100). Le produit risque d'être compté deux fois : reclasser." % (en_produit, "s" if en_produit > 1 else "", "s" if en_produit > 1 else "")))
    if tec_gardes:
        out.append(dict(cle="travaux_en_cours_gardes", niveau="alerte", texte="Des travaux en cours sont saisis à l'ouverture mais aucun coût horaire n'est réglé : ils sont gardés tels quels au bilan (rien n'est effacé). Régler le coût horaire pour les revaloriser."))
    if not exercice_courant:
        out.append(dict(cle="exercice_autre", niveau="alerte", texte="Cet exercice n'est pas l'année en cours : les heures non facturées d'aujourd'hui ne sont pas projetées ici (les travaux en cours d'ouverture sont gardés)."))
    return out


def lignes_exclusions(exclus, factures, du):
    """Les « ce n'est pas elle » posés, en lignes OK annulables : la facture est comptée à encaisser (tant qu'elle reste due)."""
    par = {f["id"]: f for f in factures}; out = []
    for x in exclus:
        f = par.get(x["facture_id"])
        if f is None or du.get(f["id"], 0) <= 0: continue
        nom = (x["contrepartie"] or x["libelle"] or "").strip()
        out.append(dict(cle="pas_ce_paiement", niveau="ok", texte="La facture %s est comptée à encaisser : vous avez indiqué que le paiement de %s CHF reçu le %s%s ne la règle pas." % (
            f["numero"], _chf(x["montant_centimes"]), _jj(x["date"]), (" de « %s »" % nom[:80]) if nom else ""), geste=dict(type="exclusion_annuler", facture_id=f["id"], mouvement_id=x["mouvement_id"])))
    return out


# --------------------------------------------------------------------------------------------------------------------------------------- constats du propriétaire (BILL-RAPPROCHER-HISTORIQUE)
AVIS = ("releves_debut_normal", "seuil_tva_volontaire")


def _avis(c, annee):
    try: return {r[0]: r[1] for r in c.execute("SELECT genre, valeur FROM fin_avis WHERE annee=?", (annee,))}
    except sqlite3.Error: return {}


def avis(path, annee):
    """{genre: valeur} des constats posés pour l'exercice."""
    c = _open(path)
    try: return _avis(c, annee)
    finally: c.close()


def poser_avis(path, genre, annee, valeur="oui"):
    """Mémorise un constat de l'exercice (« pas de mouvements avant le premier relevé » avec sa date ; « seuil de TVA volontaire »). -> 'ok' | 'genre_invalide' | 'valeur_invalide'."""
    if genre not in AVIS or not isinstance(annee, int) or not 2000 <= annee <= 2100: return "genre_invalide"
    if genre == "releves_debut_normal" and not _iso(valeur): return "valeur_invalide"
    if genre == "seuil_tva_volontaire": valeur = "oui"
    c = _open(path)
    try: c.execute("INSERT INTO fin_avis(genre,annee,valeur,cree_le) VALUES(?,?,?,?) ON CONFLICT(genre,annee) DO UPDATE SET valeur=excluded.valeur, cree_le=excluded.cree_le", (genre, annee, valeur, _now()))
    finally: c.close()
    journal.log(path, "avis_pose", compteur=1)
    return "ok"


def retirer_avis(path, genre, annee):
    """Annule un constat : l'alerte d'origine revient. -> vrai si un constat a été retiré."""
    if genre not in AVIS: return False
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_avis WHERE genre=? AND annee=?", (genre, annee)).rowcount
    finally: c.close()
    if n: journal.log(path, "avis_retire", compteur=n)
    return bool(n)


# --------------------------------------------------------------------------------------------------------------------------------------- alertes « vues » (BILL-ALERTES-QUITTANCER)
def marquer_vue(fin_path, billing_path, annee, aujourd_hui, cle, emp):
    """« Vu, ne plus afficher » sur une alerte du grand livre : la situation est RECALCULÉE ici et n'est enregistrée que si elle est celle qui était affichée (même empreinte).
    -> 'ok' | 'cle_invalide' | 'deja_vue' | 'introuvable' (l'alerte n'est plus là) | 'situation_changee' (elle a changé depuis l'affichage : rien n'est enregistré)."""
    if cle not in qt.QUITTANCABLES or not isinstance(annee, int) or not 2000 <= annee <= 2100: return "cle_invalide"
    g = construire(fin_path, billing_path, annee, aujourd_hui)
    if any(x["cle"] == cle for x in g["alertes_vues"]): return "deja_vue"
    x = next((x for x in g["controles"] if x["cle"] == cle and x.get("vu")), None)
    if x is None: return "introuvable"
    if x["vu"]["empreinte"] != (emp or ""): return "situation_changee"
    c = _open(fin_path)
    try: qt.enregistrer(c, annee, cle, x["vu"]["elements"], x["texte"])
    finally: c.close()
    journal.log(fin_path, "alerte_vue", compteur=1)
    return "ok"


def reafficher_vue(fin_path, annee, cle):
    """« Réafficher » : l'alerte revient dans la liste « À regarder » (rien n'est effacé). -> nombre d'alertes vues réaffichées."""
    if cle not in qt.QUITTANCABLES: return 0
    c = _open(fin_path)
    try: n = qt.reafficher(c, annee, cle)
    finally: c.close()
    if n: journal.log(fin_path, "alerte_reaffichee", compteur=n)
    return n


def _piece_releve(m, factures):
    """Pièce justificative d'un mouvement UBS, en clair : relevé UBS du jour, référence de la banque, factures auxquelles le paiement est rattaché (jamais un identifiant interne)."""
    p = "Relevé UBS du %s" % _jj(m["date"])
    if m.get("ref_banque"): p += ", réf. banque " + m["ref_banque"][:40]
    if factures: p += " ; facture%s %s" % ("s" if len(factures) > 1 else "", ", ".join(factures))
    return p


def _chf(n): return "%s%s.%02d" % ("-" if n < 0 else "", "{:,}".format(abs(n) // 100).replace(",", "’"), abs(n) % 100)
def _jj(iso): return "%s.%s.%s" % (iso[8:10], iso[5:7], iso[:4])


def grand_livre(plan, ouverture, ecritures):
    """Grand livre par compte : [{numero, libelle, ouverture, lignes: [{date, statut, source, libelle, debit, credit}], reel, prevu}] (soldes en net débit), comptes sans mouvement omis."""
    par = {}
    for e in ecritures:
        for compte, d, c in e.lignes: par.setdefault(compte, []).append(dict(date=e.date, statut=e.statut, source=e.source, libelle=e.libelle, debit=d, credit=c, piece=e.piece))
    out = []
    for n in sorted(set(par) | set(ouverture or {})):
        ls = par.get(n, [])
        out.append(dict(numero=n, libelle=plan.get(n, n), ouverture=(ouverture or {}).get(n, 0), lignes=ls,
                        reel=sum(l["debit"] - l["credit"] for l in ls if l["statut"] == mo.REEL), prevu=sum(l["debit"] - l["credit"] for l in ls if l["statut"] == mo.PREVU)))
    return out
