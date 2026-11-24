"""BFA-F8 — RECETTE de bout en bout sur une copie FICTIVE d'une année entière (société « Société Test SA », quatre clients inventés, vingt factures, un relevé UBS camt.053 de dix mois).
Aucune donnée réelle, aucune base de production, aucun réseau : tout est fabriqué dans un dossier temporaire. Utilisé par tests/test_fin_annee_recette.py (vérités) et outils/recette_fin_annee.py (rapport, captures).

La VÉRITÉ est calculée ici, À PART, par de simples additions sur les listes ci-dessous (jamais avec les fonctions de l'application) :
  - chaque paiement connaît la facture qu'il règle réellement (champ `facture`) : on contrôle qu'AUCUN rapprochement posé par l'application ne s'écarte de cette vérité ;
  - chaque mouvement connaît son vrai compte (champ `compte`) : on contrôle les classements et le résultat réel ;
  - la projection (carnet, travaux en cours, charges qui reviennent, encaissements, impôt) est recalculée à la main plus bas (voir `verite()`), avec des fractions exactes pour l'impôt."""
import datetime, io, os, re, sqlite3
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction

from tests import fixtures_fin_annee as fx

ANNEE = 2026
AUJOURDHUI = datetime.date(2026, 11, 18)           # date du jour figée
OUVERTURE_BANQUE = 4125000                          # 41 250,00
CAPITAL, REPORT = 2000000, 2125000                  # capital-actions 20 000,00 + bénéfice reporté 21 250,00 = 41 250,00 (bilan d'ouverture : banque seule à l'actif)
TAUX_BENEFICE, TAUX_CAPITAL = "11.5", "0.5"         # taux d'avis de taxation FICTIFS : 11,5 % du bénéfice (après impôt), 0,5 ‰ du capital
COUT_HORAIRE = 9000                                  # 90,00 par heure (travaux en cours au coût)
DELAI = 30

# id, nom du mandat, client, rate, jours commandés (carnet), début, durée (mois)
MANDATS = ((1, "Mandat Alpha", "Alpha Conseil Fictif SA", 650, 72, "2026-01-01", 12), (2, "Mandat Beta", "Beta Industrie Fictive Sàrl", 800, 0, "", 12),
           (3, "Mandat Gamma", "Gamma Services Fictifs SA", 500, 0, "", 12), (4, "Mandat Delta", "Delta Immobilier Fictif SA", 700, 0, "", 12))
# (mandat, date, quantité en jours, tarif) ; les numéros 2026-1, 2026-2… sont donnés dans l'ordre des dates
FACTURES_BRUT = ([(1, "2026-%02d-03" % m, 6, 650) for m in range(1, 11)]                                              # Alpha : 10 × 3 900,00
                 + [(2, "2026-02-10", 4, 800), (2, "2026-05-10", 4, 800), (2, "2026-08-10", 4, 800), (2, "2026-10-12", 3, 800)]     # Beta : 3 × 3 200,00 + 2 400,00
                 + [(3, "2026-03-20", 5, 500), (3, "2026-06-20", 5, 500), (3, "2026-09-18", 5, 500)]                  # Gamma : 3 × 2 500,00
                 + [(4, "2026-04-15", 8, 700), (4, "2026-07-15", 8, 700), (4, "2026-10-20", 4, 700)])                 # Delta : 2 × 5 600,00 + 2 800,00
AVOIR = (2, "2026-08-10", 50000)                    # avoir de 500,00 sur la facture Beta d'août (traitement « compensation » : déduit du solde dû)
HEURES = {1: 496, 3: 160}                           # heures saisies : Alpha 62 j (60 facturés), Gamma 20 j (15 facturés -> 5 j = 40 h non facturées)


def factures():
    """[{id, numero, mandat, date, qte, tarif, ht}] dans l'ordre des dates (numéros 2026-1, 2026-2…)."""
    out = []
    for i, (pid, d, q, t) in enumerate(sorted(FACTURES_BRUT, key=lambda x: (x[1], x[0])), 1):
        out.append(dict(id=i, numero="2026-%d" % i, mandat=pid, date=d, qte=q, tarif=t, ht=q * t * 100))
    return out


def _jour_plus(date, n): return (datetime.date.fromisoformat(date) + datetime.timedelta(days=n)).isoformat()


def mouvements():
    """Liste ordonnée de dict(date, montant, libelle, nom, ref, compte (vrai compte), facture (numéro réglé ou None), famille)."""
    F = {f["numero"]: f for f in factures()}; par_mandat = {}
    for f in factures(): par_mandat.setdefault(f["mandat"], []).append(f)
    out = []
    def add(date, montant, libelle="", nom="", compte=None, facture=None, famille="", ref=None):
        out.append(dict(date=date, montant=montant, libelle=libelle, nom=nom, ref=ref, compte=compte, facture=facture, famille=famille))
    # --- charges mensuelles, janvier à octobre
    for m in range(1, 11):
        add("2026-%02d-02" % m, -120000, "Loyer bureau fictif", "Régie Imaginaire SA", "6000", famille="loyer")
        add("2026-%02d-05" % m, -8900, "Abonnement mobile fictif", "Swisscom (Suisse) SA", "6510", famille="telecom")
        add("2026-%02d-10" % m, -15000, "Prime assurance RC fictive", "La Mobilière Fictive", "6300", famille="assurance")
        add("2026-%02d-12" % m, -52000, "Cotisations sociales fictives", "Caisse cantonale genevoise de compensation", "5700", famille="avs")
        add("2026-%02d-25" % m, -200000, "Salaire propriétaire fictif", "Propriétaire Fictif", "5000", famille="salaire")
        add("2026-%02d-28" % m, -2500, "Prix du compte Business-Paket fictif", "", "6940", famille="frais")
    for m in (3, 6, 9): add("2026-%02d-25" % m, -90000, "Cotisation caisse de pension fictive", "Fondation collective Fictive", "5720", famille="lpp")
    for m in (2, 5, 8): add("2026-%02d-20" % m, -120000, "Honoraires fiduciaire fictifs", "Fiduciaire Imaginaire SA", "6530", famille="fiduciaire")
    add("2026-03-08", -340000, "Licence Microsoft annuelle fictive", "Microsoft Irlande Fictive", "6570", famille="gros")             # grosse dépense : à valider
    add("2026-06-15", -200000, "Acompte impôt 2026 fictif", "Administration fiscale cantonale", "2208", famille="impot")
    add("2026-06-30", 1240, "Intérêts créanciers fictifs", "", "6950", famille="interets")
    add("2026-07-14", 77700, "Remboursement fictif", "La Mobilière Fictive", "6300", famille="remboursement")                              # aucune piste : à examiner
    # --- paiements des clients (la facture réellement réglée est notée dans `facture`)
    def paye(numero, jours, montant=None, libelle=None, avec_ref=False, nom=None):
        f = F[numero]; client = [m for m in MANDATS if m[0] == f["mandat"]][0][2]
        ref = fx.qrr(int(re.sub(r"\D", "", numero))) if avec_ref else None
        add(_jour_plus(f["date"], jours), montant if montant is not None else f["ht"], libelle if libelle is not None else "Paiement facture %s merci" % numero, nom or client, "1100", numero, "paiement", ref)
    alpha = par_mandat[1]
    for i, f in enumerate(alpha[:8]):                       # Alpha janvier à août
        if i in (1, 4): paye(f["numero"], 33, libelle="Virement client", avec_ref=False)                    # sans numéro : proposition « montant + nom »
        elif i == 6: paye(f["numero"], 33, libelle="", avec_ref=True)                                         # par référence QR
        else: paye(f["numero"], 33)
    paye(alpha[8]["numero"], 35, montant=300000, libelle="Acompte facture %s" % alpha[8]["numero"])           # septembre : paiement partiel de 3 000,00 (reste 900,00)
    beta = par_mandat[2]
    paye(beta[0]["numero"], 38); paye(beta[1]["numero"], 43); paye(beta[2]["numero"], 46, montant=270000)      # Beta : la facture d'août est réglée nette de l'avoir (2 700,00)
    gamma = par_mandat[3]
    paye(gamma[0]["numero"], 35); paye(gamma[1]["numero"], 37, libelle="Virement")                              # Gamma : mars par numéro, juin sans numéro
    delta = par_mandat[4]
    add("2026-08-20", delta[0]["ht"] + delta[1]["ht"], "Factures %s et %s" % (delta[0]["numero"], delta[1]["numero"]), "Delta Immobilier Fictif SA", "1100", delta[0]["numero"] + "+" + delta[1]["numero"], "paiement")   # groupé
    out.sort(key=lambda x: x["date"])
    for i, x in enumerate(out, 1): x["_ref"] = "F8-%04d" % i
    return out


def camt():
    """Un seul fichier camt.053 : dix relevés mensuels chaînés (clôture d'un mois = ouverture du suivant)."""
    mv = mouvements(); solde = OUVERTURE_BANQUE; stmts = []; E = fx.ecriture
    for m in range(1, 11):
        du, au = "2026-%02d-01" % m, "2026-%02d-%02d" % (m, [31, 28, 31, 30, 31, 30, 31, 31, 30, 31][m - 1])
        lignes = []
        for x in [x for x in mv if du <= x["date"] <= au]:
            lignes.append(E(x["date"], x["montant"], libelle=x["libelle"], nom=x["nom"], ref=x["ref"], ref_banque=x["_ref"]))
        stmts.append(fx.stmt(lignes, solde, du, au, identifiant="S%02d" % m)); solde += sum(l["montant"] for l in lignes)
    return fx.camt(*stmts)


def base_facturation(chemin):
    """Mandats, factures ÉMISES, un brouillon (jamais compté), un avoir, des heures saisies : dans une base créée par app.init()."""
    c = sqlite3.connect(chemin)
    try:
        for pid, nom, client, rate, jours, debut, duree in MANDATS:
            c.execute("INSERT INTO projects(id,name,client,client_legal_name,rate,vat,ordered_days,start_date,duration_months) VALUES(?,?,?,?,?,0,?,?,?)", (pid, nom, client, client, rate, jours, debut, duree))
        for f in factures():
            c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(?,?,?,?,?,?,'day',?,0,'issued',?,?)",
                      (f["id"], f["numero"], f["mandat"], f["date"], f["date"], f["qte"], f["tarif"], f["date"] + "T08:00:00Z", f["date"]))
        c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status) VALUES(99,NULL,1,'2026-11-01','2026-11-15',1,'day',650,0,'draft')")
        pid, jour, montant = AVOIR; fid = [f["id"] for f in factures() if f["mandat"] == pid and f["date"] == jour][0]
        c.execute("INSERT INTO credit_notes(reference,invoice_id,amount,reason,status,issued_at,qty,unit_rate,vat,treatment) VALUES('NC-2026-1-1',?,?,'geste commercial','issued','2026-08-12T08:00:00Z',1,?,0,'compensation')", (fid, montant / 100, montant / 100))
        for pid, h in HEURES.items(): c.execute("INSERT INTO entries(work_date,project_id,hours,description) VALUES('2026-10-20',?,?,'travail fictif')", (pid, h))
        c.commit()
    finally:
        c.close()


# ------------------------------------------------------------------------------------------------------------------------------------------ VÉRITÉ calculée à part
def _arrondi(x): return int((Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal(1), ROUND_HALF_UP))


def verite():
    """Tous les chiffres attendus, en centimes, par additions simples (aucune fonction de l'application)."""
    fs, mv = factures(), mouvements()
    v = dict(nb_factures=len(fs), nb_mouvements=len(mv))
    v["cloture_31_10"] = OUVERTURE_BANQUE + sum(x["montant"] for x in mv)
    v["facture_ht"] = sum(f["ht"] for f in fs); v["avoir"] = AVOIR[2]
    v["produits_reels"] = v["facture_ht"] - v["avoir"]                                                                   # 72 500,00 − 500,00
    # charges réelles (classes 5 et 6 ; l'impôt payé (2208) n'est pas une charge ; remboursement et intérêts réduisent les charges / s'ajoutent aux produits financiers)
    v["charges_reelles"] = -sum(x["montant"] for x in mv if x["compte"] and x["compte"][0] in "56")
    # prévu : carnet (jours commandés − facturés) × tarif, sur novembre et décembre ; travaux en cours ; charges qui reviennent jusqu'au 31.12
    jours_factures = sum(f["qte"] for f in fs if f["mandat"] == 1)
    v["carnet"] = (72 - jours_factures) * 650 * 100                                                                        # 12 j × 650 = 7 800,00 (3 900,00 en novembre et en décembre)
    v["heures_non_facturees"] = HEURES[3] - sum(f["qte"] for f in fs if f["mandat"] == 3) * 8                              # 40 h ; Alpha : le carnet facture plus que le non facturé -> 0
    v["travaux_en_cours"] = v["heures_non_facturees"] * COUT_HORAIRE
    mensuel = -sum(x["montant"] for x in mv if x["date"].startswith("2026-10") and x["famille"] in ("loyer", "telecom", "assurance", "avs", "salaire", "frais"))
    lpp = -[x["montant"] for x in mv if x["famille"] == "lpp"][-1]; fidu = -[x["montant"] for x in mv if x["famille"] == "fiduciaire"][-1]
    v["charges_mensuelles"] = mensuel; v["charges_prevues"] = 2 * mensuel + lpp + fidu                                     # novembre + décembre ; une cotisation LPP (25.12) et une facture fiduciaire (vers le 19.11)
    # le remboursement (+777,00) et les intérêts (+12,40) sont DÉJÀ dans « charges_reelles » : leurs comptes (6300, 6950) sont de la classe 6
    v["avant_impot"] = v["produits_reels"] + v["carnet"] + v["travaux_en_cours"] - v["charges_reelles"] - v["charges_prevues"]
    # impôt (fractions exactes) : N = (B − impôt sur le capital) / (1 + IFD + Genève) ; chacun arrondi une fois
    cap_propre = CAPITAL + REPORT; t_ifd, t_ge, t_cap = Fraction(85, 1000), Fraction(115, 1000), Fraction(5, 10000)
    capital_tax = _arrondi(Fraction(cap_propre) * t_cap)
    N = (Fraction(v["avant_impot"]) - capital_tax) / (1 + t_ifd + t_ge)
    v["impot_capital"] = capital_tax; v["impot_ifd"] = _arrondi(N * t_ifd); v["impot_ge"] = _arrondi(N * t_ge)
    v["impot_total"] = v["impot_ifd"] + v["impot_ge"] + capital_tax
    v["acomptes"] = -sum(x["montant"] for x in mv if x["famille"] == "impot")
    v["reste_a_payer"] = v["impot_total"] - v["acomptes"]
    # factures ouvertes au 31.10 et trésorerie à la fin de l'année
    paye = {}
    for x in mv:
        if x["facture"] and "+" not in x["facture"]: paye[x["facture"]] = paye.get(x["facture"], 0) + x["montant"]
        elif x["facture"]:
            for n in x["facture"].split("+"): paye[n] = paye.get(n, 0) + [f["ht"] for f in fs if f["numero"] == n][0]
    avoir_numero = [f["numero"] for f in fs if f["mandat"] == AVOIR[0] and f["date"] == AVOIR[1]][0]
    dus = {f["numero"]: f["ht"] - (AVOIR[2] if f["numero"] == avoir_numero else 0) - paye.get(f["numero"], 0) for f in fs}
    v["ouvertes"] = {n: d for n, d in dus.items() if d > 0}; v["debiteurs"] = sum(v["ouvertes"].values())
    # solde du compte au 31.12 (scénario normal) : clôture + factures ouvertes (toutes échues avant le 31.12 : leur échéance ≤ 19.11) + novembre du carnet (encaissé le 30.12) − charges prévues − acompte saisi du 15.12
    v["acompte_saisi"] = 200000
    v["solde_31_12"] = v["cloture_31_10"] + v["debiteurs"] + v["carnet"] // 2 - v["charges_prevues"] - v["acompte_saisi"]
    v["charges_fixes_mensuelles"] = mensuel + lpp // 3 + fidu // 3          # la LPP et la fiduciaire (trimestrielles) comptent pour un tiers chaque mois
    v["marge"] = 3 * v["charges_fixes_mensuelles"]                          # marge de sécurité : 3 mois de charges fixes
    return v


# ------------------------------------------------------------------------------------------------------------------------------------------ parcours complet par l'application
def parcours(work, client_http, billing_db, fin_db, log=print, source="camt"):
    """Rejoue le travail du propriétaire (source : \"camt\" = un fichier camt.053 ; \"csv\" = dix exports CSV de l'e-banking) : IBAN, import, rapprochement, classement, soldes d'ouverture, taux, impôt, trésorerie, simulateur. client_http : client de test Flask déjà connecté.
    Retourne un dict de mesures (centimes) lu dans l'application, à comparer à verite()."""
    from app.fin_annee.comptabilite import service as cs
    from app.fin_annee.grandlivre import service as gl
    from app.fin_annee.importation import service as releves
    from app.fin_annee.paiements import regles as regles_pay, service as pay, facturation
    from app.fin_annee.tresorerie import service as ts
    from app.fin_annee.simulateur import service as sv
    mes = {}; c = client_http
    def post(url, **data):
        r = c.post(url, data=data); assert r.status_code in (200, 302), (url, r.status_code); return r
    # 1. IBAN puis import du relevé (par l'écran, comme le fait le propriétaire) : un camt.053 de dix mois, ou dix exports CSV de l'e-banking (une forme différente par mois) + un export qui recoupe
    post("/fin-annee/releves/compte", iban=fx.IBAN_ESPACES)
    if source == "csv": _importer_csv(c, work, mes)
    else: _importer_camt(c, work, mes)
    cnx = sqlite3.connect(fin_db); mes["nb_mouvements"] = cnx.execute("SELECT COUNT(*) FROM fin_mouvement").fetchone()[0]
    mes["cloture"] = cnx.execute("SELECT solde_cloture FROM fin_import ORDER BY periode_fin DESC LIMIT 1").fetchone()[0]; mes["nb_releves"] = cnx.execute("SELECT COUNT(*) FROM fin_import").fetchone()[0]; cnx.close()
    # 2. rapprochement : automatique, puis les propositions sûres confirmées une à une (le propriétaire clique)
    post("/fin-annee/paiements/auto"); mes["auto"] = _scalaire(fin_db, "SELECT COUNT(*) FROM fin_rapprochement WHERE statut='actif'")
    confirmes = 0
    for _ in range(40):
        cnx = sqlite3.connect(fin_db); cnx.row_factory = sqlite3.Row
        mvs = [dict(r) for r in cnx.execute("SELECT id, date, montant_centimes, libelle, contrepartie, reference FROM fin_mouvement")]
        liens = [dict(r) for r in cnx.execute("SELECT mouvement_id, facture_id, montant_centimes FROM fin_rapprochement WHERE statut='actif'")]
        annules = {(r[0], r[1]) for r in cnx.execute("SELECT mouvement_id, facture_id FROM fin_rapprochement WHERE statut='annule'")}; cnx.close()
        a = regles_pay.analyser(mvs, facturation.factures(billing_db), liens, annules, facturation.delai_paiement(billing_db))
        propositions = [(x["mouvement"]["id"], o["cle"]) for x in a["a_verifier"] for o in x["options"][:1]]
        if not propositions: break
        mid, cle = propositions[0]; r = post("/fin-annee/paiements/confirmer", mouvement_id=str(mid), cle=cle); confirmes += 1
    mes["confirmes"] = confirmes; mes["rapproches"] = _scalaire(fin_db, "SELECT COUNT(*) FROM fin_rapprochement WHERE statut='actif'")
    # 3. classement : règles sûres ; puis le propriétaire tranche chaque proposition ou mouvement « à examiner »
    post("/fin-annee/comptes/classer"); mes["a_valider_avant"] = _scalaire(fin_db, "SELECT COUNT(*) FROM fin_categorisation WHERE etat='a_valider'")
    cnx = sqlite3.connect(fin_db); cnx.row_factory = sqlite3.Row
    a_traiter = [dict(r) for r in cnx.execute("SELECT m.id, m.libelle, m.contrepartie, m.montant_centimes, z.propose FROM fin_categorisation z JOIN fin_mouvement m ON m.id=z.mouvement_id WHERE z.etat='a_valider'")]; cnx.close()
    mes["a_traiter"] = [(x["libelle"], x["contrepartie"], x["propose"]) for x in a_traiter]
    for x in a_traiter:
        t = (x["libelle"] + " " + (x["contrepartie"] or "")).lower()
        compte = "5000" if "salaire" in t else "2208" if "acompte impôt" in t else "6570" if "microsoft" in t else "6300" if "remboursement" in t else None
        assert compte, "mouvement à classer inattendu : %r" % (x["libelle"],)
        post("/fin-annee/comptes/valider", mouvement_id=str(x["id"]), compte=compte)
    post("/fin-annee/comptes/classer")
    # 4. bilan d'ouverture, coût horaire, taux de l'avis de taxation, échéance fiscale saisie
    for n, m in (("1020", OUVERTURE_BANQUE), ("2800", CAPITAL), ("2970", REPORT)): post("/fin-annee/grand-livre/ouverture", annee=str(ANNEE), compte=n, montant="%d.%02d" % (m // 100, m % 100))
    post("/fin-annee/grand-livre/cout-horaire", annee=str(ANNEE), cout="90")
    for k, val in (("taux_benefice", TAUX_BENEFICE), ("taux_capital", TAUX_CAPITAL), ("base", "apres_impot")): post("/fin-annee/impot/taux", annee=str(ANNEE), **{k: val})
    ts.ajouter_echeance_fiscale(fin_db, "acompte", ANNEE, "2026-12-15", 200000, "Acompte d'impôt fictif")
    # 5. lecture des résultats dans l'application
    aujourd = AUJOURDHUI.isoformat()
    g = gl.construire(fin_db, billing_db, ANNEE, aujourd); i = g["impot"]; res = g["etats"]["resultat"]
    mes["produits_reels"] = res["produits"]["reel"]; mes["charges_reelles"] = res["charges"]["reel"]; mes["bascule"] = g["bascule"]
    mes["carnet"] = sum(e.lignes[1][2] for e in g["ecritures"] if e.source == "carnet"); mes["travaux_en_cours"] = g["travaux"]["valeur"]
    mes["avant_impot"] = i["avant_impot"]; mes["avant_total"] = i["avant"]["total"]; mes["impot_total"] = i["calcul"]["impot_total"]; mes["impot_ifd"] = i["calcul"]["ifd"]; mes["impot_ge"] = i["calcul"]["impot_benefice_cantonal"]
    mes["impot_capital"] = i["calcul"].get("impot_capital"); mes["acomptes"] = i["acomptes"]["total"]; mes["reste"] = i["reste"]
    mes["bilan_equilibre"] = g["etats"]["bilan"]["equilibre"]; mes["partie_double"] = g["totaux_partie_double"][0] == g["totaux_partie_double"][1]; mes["controles"] = [(x["cle"], x["niveau"]) for x in g["controles"]]
    mes["non_classes"] = g["nb_non_classes"]; mes["banque_reel_31_10"] = [l for l in g["etats"]["bilan"]["actif"] if l["numero"] == "1020"][0]["reel"]
    t = ts.construire(fin_db, billing_db, aujourd); n = t["prevision"]["normal"]
    mes["tres_depart"] = t["solde_depart"]; mes["tres_31_12"] = [v for d, v in n["jours"] if d <= "2026-12-31"][-1]; mes["tres_marge"] = t["marge"]; mes["tres_bas_prudent"] = t["prevision"]["prudent"]["bas"]; mes["tres_alertes"] = [a["cle"] for a in t["alertes"]]
    ctx = sv.contexte(fin_db, billing_db, ANNEE, aujourd)
    mes["simu_rachat_prive"] = sv.simuler("lpp", dict(montant="10000", lacune="50000", taux_marginal="30", employeur=""), ctx)["resultat"]
    mes["simu_report_inchange"] = _report(ctx, sv)
    liens = _liens(fin_db); du, _ = regles_pay.etat_depart(facturation.factures(billing_db), [dict(mouvement_id=m, facture_id=f, montant_centimes=a) for m, f, a, _n in liens])
    mes["factures_ouvertes"] = {f["numero"]: du[f["id"]] for f in facturation.factures(billing_db) if du[f["id"]] > 0}; mes["liens"] = liens
    return mes


# ------------------------------------------------------------------------------------------------------------------------------------------ import : camt.053 ou exports CSV (BFA-UBS-CSV)
def _importer_camt(c, work, mes):
    chemin = os.path.join(work, "releve-fictif.xml"); open(chemin, "wb").write(camt())
    with open(chemin, "rb") as f: r = c.post("/fin-annee/releves/importer", data={"releve": (f, "releve-fictif.xml")}, content_type="multipart/form-data")
    assert r.status_code == 200 and "cohérent au centime" in r.get_data(as_text=True), "import refusé"
    with open(chemin, "rb") as f: r2 = c.post("/fin-annee/releves/importer", data={"releve": (f, "releve-fictif.xml")}, content_type="multipart/form-data")
    mes["reimport_deja_connu"] = "déjà été importé" in r2.get_data(as_text=True)
    os.remove(chemin)


# une forme d'export différente par mois (langue, encodage, séparateur, dates, milliers, colonnes, ordre) : ce que l'e-banking peut produire d'une fois à l'autre
VARIANTES_CSV = (dict(langue="fr"), dict(langue="en"), dict(langue="de"), dict(langue="fr", signe=True), dict(langue="fr", sep=",", milliers=","), dict(langue="fr", encodage="cp1252"),
                 dict(langue="fr", dates="suisse"), dict(langue="fr", milliers="'"), dict(langue="fr", milliers="\u2019"), dict(langue="fr", ordre_recent_d_abord=False))


def csv_releve(du, au, variante):
    """Un export CSV fictif de l'e-banking pour la période [du, au] : mêmes mouvements que le camt.053, soldes cohérents, libellés « nom ; texte ; référence QR » sur trois colonnes."""
    import csv, io
    from tests import fixtures_fin_annee_ubs as ubs
    v = dict(variante); e = ubs.ETIQ[v.get("langue", "fr")]; signe = v.get("signe", False); sep = v.get("sep", ";"); mil = v.get("milliers", ""); dates = v.get("dates", "iso")
    mv = sorted(mouvements(), key=lambda x: x["date"]); solde = OUVERTURE_BANQUE + sum(x["montant"] for x in mv if x["date"] < du); ouverture = solde; lignes = []
    for i, x in enumerate([x for x in mv if du <= x["date"] <= au]):
        solde += x["montant"]; d = ubs.date_txt(x["date"], dates)
        montants = [ubs.somme(x["montant"], mil)] if signe else [ubs.somme(x["montant"], mil) if x["montant"] < 0 else "", ubs.somme(x["montant"], mil) if x["montant"] > 0 else ""]
        lignes.append([d, "", d, d, "CHF"] + montants + ["", ubs.somme(solde, mil), "REC-%s" % x["_ref"], x["nom"], x["libelle"], ("Réf. %s" % x["ref"]) if x["ref"] else "", "", ""])
    if v.get("ordre_recent_d_abord", True): lignes = lignes[::-1]
    sortie = io.StringIO(); w = csv.writer(sortie, delimiter=sep, lineterminator="\r\n")
    for ligne in ((e["compte"], "0230 00777771.M1"), (e["iban"], fx.IBAN_ESPACES), (e["du"], ubs.date_txt(du, dates)), (e["au"], ubs.date_txt(au, dates)), (e["ouv"], ubs.somme(ouverture, mil)),
                  (e["clo"], ubs.somme(solde, mil)), (e["eval"], "CHF"), (e["nb"], len(lignes))): w.writerow(ligne)
    w.writerow([])
    titres = [e["date_tr"], e["heure"], e["date"], e["valeur"], e["devise"]] + ([e["montant"]] if signe else [e["debit"], e["credit"]]) + [e["sous"], e["solde"], e["no"], "Description1", "Description2", "Description3", e["pied"], ""]
    w.writerow([t.replace("Description", "Beschreibung") if v.get("langue") == "de" else t for t in titres])
    for l in lignes: w.writerow(l)
    return sortie.getvalue().encode(v.get("encodage", "utf-8-sig"))


def _importer_csv(c, work, mes):
    """Dix exports mensuels, un par forme, puis un 11e export (mars et avril ensemble) qui recoupe deux mois déjà importés : fusionné sans doublon. Retour : mes['csv_refus'] (fichier inconnu refusé, rien enregistré)."""
    fin = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31]
    fichiers = [("releve-%02d.csv" % (m + 1), csv_releve("2026-%02d-01" % (m + 1), "2026-%02d-%02d" % (m + 1, fin[m]), VARIANTES_CSV[m])) for m in range(10)]
    fichiers.append(("releve-mars-avril.csv", csv_releve("2026-03-01", "2026-04-30", dict(langue="fr", encodage="cp1252", dates="suisse", milliers="'"))))
    mes["csv_cumul"] = []                       # nombre de mouvements après chaque import : 85 après le dixième, toujours 85 après l'export qui recoupe (fusionné sans doublon)
    for nom, octets in fichiers:
        r = c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(octets), nom)}, content_type="multipart/form-data")
        assert r.status_code == 200 and "Relevé refusé" not in r.get_data(as_text=True), "export CSV refusé : " + nom
        mes["csv_cumul"].append(_scalaire(os.environ["FIN_ANNEE_DB_PATH"], "SELECT COUNT(*) FROM fin_mouvement"))
    inconnu = "Datum;Text;Betrag EUR\r\n01.10.2026;Kaffee fiktiv;-4,90\r\n".encode("cp1252")
    r = c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(inconnu), "format-inconnu.csv")}, content_type="multipart/form-data")
    mes["csv_refus"] = ("Relevé refusé : rien n&#39;a été enregistré" in r.get_data(as_text=True) or "Relevé refusé : rien n'a été enregistré" in r.get_data(as_text=True),
                        _scalaire(os.environ["FIN_ANNEE_DB_PATH"], "SELECT COUNT(*) FROM fin_mouvement") == mes["csv_cumul"][-1])
    mes["reimport_deja_connu"] = True


def _scalaire(db, q):
    c = sqlite3.connect(db)
    try: return c.execute(q).fetchone()[0]
    finally: c.close()


def _liens(fin_db):
    c = sqlite3.connect(fin_db)
    try: return [tuple(r) for r in c.execute("SELECT r.mouvement_id, r.facture_id, r.montant_centimes, r.facture_numero FROM fin_rapprochement r WHERE r.statut='actif' ORDER BY r.id")]
    finally: c.close()


def _report(ctx, sv):
    """Report de facture : bénéfice et impôt inchangés (le report ne change que l'encaissement)."""
    enc = [e for e in ctx["encaissements"] if e["categorie"] == "facture"]
    if not enc: return None
    e = enc[0]; r = sv.simuler("report_facture", dict(encaissement="%s|%d|%s" % (e["date"], e["montant"], e["categorie"]), nouvelle_date="2027-03-15"), ctx)["resultat"]
    ligne = [x for x in r["variantes"][0]["lignes"] if x["libelle"].startswith("Bénéfice de l'exercice")][0]
    return ligne["avant"] == ligne["apres"]
