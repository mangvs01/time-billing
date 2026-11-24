"""BFA-PERF — générateur DÉTERMINISTE d'une année CHARGÉE FICTIVE pour mesurer la tenue des écrans « Fin d'année ».

Volume demandé : 5 000 mouvements bancaires, 600 factures, 80 comptes au plan, 3 ans d'historique (janvier 2024 à octobre 2026, date du jour figée au 18/11/2026).
Tout est inventé (société « Société Charge SA », 20 mandats, clients, fournisseurs, montants) ; même graine -> mêmes octets. Aucune donnée réelle, aucun réseau.

  generer_facturation(chemin_base_facturation)   -> écrit mandats, 600 factures émises, avoirs, heures dans une base créée par app.init()
  mouvements()                                   -> liste de dict(date, montant, libelle, nom, ref, compte, facture, ...) : 5 000 mouvements, chaque paiement connaît sa facture, chaque mouvement son compte
  camt_mensuels()                                -> [(nom, octets)] un relevé camt.053 par mois (34 fichiers chaînés) ; camt_unique() -> un seul fichier de 5 000 mouvements
  csv_plan_80()                                  -> plan comptable de 80 comptes (CSV « Numéro;Libellé;PME »)
Vérité : la liste des mouvements porte le compte réel et la facture réglée ; les contrôles comparent aux sommes simples (voir mesurer_perf_fin_annee.py)."""
import datetime, random, re, sqlite3, sys

GRAINE = 20261120
AUJOURDHUI = datetime.date(2026, 11, 18)
DEBUT = (2024, 1)
NB_MOIS = 34                                     # janvier 2024 .. octobre 2026
NB_MOUVEMENTS, NB_FACTURES, NB_MANDATS = 5000, 600, 20
OUVERTURE = 4125000                              # 41 250,00 au 01.01.2024


def _mois(i):
    a, m = divmod(DEBUT[1] - 1 + i, 12); return DEBUT[0] + a, m + 1


def _fin_mois(a, m): return (datetime.date(a + (m == 12), m % 12 + 1, 1) - datetime.timedelta(days=1)).day


def _iso(d): return d.isoformat()


MANDATS = [(i, "Mandat %02d" % i, "Client %02d Fictif %s" % (i, ("SA", "Sàrl")[i % 2]), 450 + 25 * (i % 13)) for i in range(1, NB_MANDATS + 1)]   # id, nom, client, tarif/jour


def factures():
    """600 factures réparties sur les 34 mois (17 ou 18 par mois, mandats en rotation) : [{id, numero, mandat, date, qte, tarif, ht (centimes)}], numérotées par année dans l'ordre des dates."""
    rnd = random.Random(GRAINE); out = []; k = 0
    for i in range(NB_MOIS):
        a, m = _mois(i); n = NB_FACTURES * (i + 1) // NB_MOIS - NB_FACTURES * i // NB_MOIS
        for j in range(n):
            mandat = MANDATS[k % NB_MANDATS]; k += 1
            jour = 2 + (j * 26) // max(n, 1); qte = rnd.randint(2, 12)
            out.append(dict(mandat=mandat[0], date="%04d-%02d-%02d" % (a, m, min(jour, _fin_mois(a, m))), qte=qte, tarif=mandat[3], ht=qte * mandat[3] * 100))
    out.sort(key=lambda f: (f["date"], f["mandat"])); par_an = {}
    for i, f in enumerate(out, 1):
        an = f["date"][:4]; par_an[an] = par_an.get(an, 0) + 1; f["id"] = i; f["numero"] = "%s-%d" % (an, par_an[an])
    return out


def generer_facturation(chemin):
    """Écrit la facturation fictive dans une base créée par app.init() : 20 mandats, 600 factures émises, 12 avoirs, ~3 000 saisies d'heures, 3 brouillons (jamais comptés)."""
    c = sqlite3.connect(chemin); rnd = random.Random(GRAINE + 1)
    try:
        for pid, nom, client, tarif in MANDATS:
            c.execute("INSERT INTO projects(id,name,client,client_legal_name,rate,vat,ordered_days,start_date,duration_months) VALUES(?,?,?,?,?,0,?,?,?)", (pid, nom, client, client, tarif, 120 if pid % 4 == 1 else 0, "2024-01-01" if pid % 4 == 1 else "", 36))
        fs = factures()
        for f in fs:
            c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(?,?,?,?,?,?,'day',?,0,'issued',?,?)",
                      (f["id"], f["numero"], f["mandat"], f["date"], f["date"], f["qte"], f["tarif"], f["date"] + "T08:00:00Z", f["date"]))
        for k in range(3): c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status) VALUES(?,NULL,?,'2026-11-01','2026-11-15',1,'day',500,0,'draft')", (9000 + k, k + 1))
        for k, f in enumerate(fs[10::50]):                                                       # 12 avoirs (compensation)
            c.execute("INSERT INTO credit_notes(reference,invoice_id,amount,reason,status,issued_at,qty,unit_rate,vat,treatment) VALUES(?,?,?,'geste commercial','issued',?,1,?,0,'compensation')",
                      ("NC-%s-%d" % (f["numero"], k + 1), f["id"], 100.0 + 10 * k, f["date"] + "T09:00:00Z", 100.0 + 10 * k))
        for i in range(NB_MOIS):
            a, m = _mois(i)
            for pid, *_ in MANDATS:
                for s in range(4):                                                               # ~2 700 saisies
                    c.execute("INSERT INTO entries(work_date,project_id,hours,description) VALUES(?,?,?,'travail fictif')", ("%04d-%02d-%02d" % (a, m, 1 + s * 7), pid, rnd.choice((4, 6, 8, 8, 8))))
        c.commit()
    finally: c.close()


# ---------------------------------------------------------------------------------------------------------------------------------------- mouvements bancaires
# Fournisseurs « inconnus des règles de base » (compte réel à valider ou règle apprise), un compte de charge chacun
COMPTES_AJOUTES = ["61%02d" % i for i in range(1, 19)]                                                          # 18 comptes ajoutés au plan -> 62 + 18 = 80
COMPTES_DIVERS = ["6100", "6200", "6400", "6500", "6600", "6640", "6700", "6800"] + COMPTES_AJOUTES
FOURNISSEURS = [("Papeterie Fictive %02d" % i, COMPTES_DIVERS[i % len(COMPTES_DIVERS)]) for i in range(1, 61)]    # 60 fournisseurs, 26 comptes
FIXES = (("loyer", "Loyer bureau fictif", "Régie Imaginaire SA", "6000", -120000, 1, 2), ("telecom", "Abonnement mobile fictif", "Swisscom (Suisse) SA", "6510", -8900, 2, 5),
         ("assurance", "Prime assurance RC fictive", "La Mobilière Fictive", "6300", -15000, 2, 10), ("avs", "Cotisations sociales fictives", "Caisse cantonale genevoise de compensation", "5700", -52000, 1, 12),
         ("frais", "Prix du compte Business-Paket fictif", "", "6940", -2500, 1, 28))
INFORMATIQUE = (("Microsoft 365 fictif", "Microsoft Irlande Fictive", -4200), ("GitHub fictif", "GitHub Inc Fictif", -1800), ("Infomaniak hébergement fictif", "Infomaniak Fictif SA", -3100), ("Adobe fictif", "Adobe Fictif", -6500))


def mouvements():
    """Les 5 000 mouvements, triés par date : dict(date, montant (centimes), libelle, nom, ref, compte (vrai compte), facture (numéro réglé ou None), famille, _ref). Déterministe."""
    rnd = random.Random(GRAINE + 2); fs = factures(); out = []
    def add(date, montant, libelle="", nom="", compte=None, facture=None, famille="", ref=None):
        out.append(dict(date=date, montant=montant, libelle=libelle, nom=nom, ref=ref, compte=compte, facture=facture, famille=famille))
    for i in range(NB_MOIS):
        a, m = _mois(i); d = lambda j: "%04d-%02d-%02d" % (a, m, min(j, _fin_mois(a, m)))
        for famille, lib, nom, compte, montant, fois, jour in FIXES:
            for k in range(fois): add(d(jour + k), montant, lib, nom, compte, famille=famille)
        for k in range(4): add(d(25), -200000 - 10000 * k, "Salaire collaborateur %d fictif" % (k + 1), "Collaborateur Fictif %d" % (k + 1), "5000", famille="salaire")
        for k, (lib, nom, montant) in enumerate(INFORMATIQUE): add(d(6 + k), montant, lib, nom, "6570", famille="informatique")
        if m in (3, 6, 9, 12): add(d(25), -90000, "Cotisation caisse de pension fictive", "Fondation collective Fictive", "5720", famille="lpp"); add(d(20), -120000, "Honoraires fiduciaire fictifs", "Fiduciaire Imaginaire SA", "6530", famille="fiduciaire")
        if m in (6, 12) and (a, m) <= (2026, 6): add(d(15), -200000, "Acompte impôt %d fictif" % a, "Administration fiscale cantonale", "2208", famille="impot")
        if m == 12: pass
        if m in (6, 12): add(d(30), 1240, "Intérêts créanciers fictifs", "", "6950", famille="interets")
    # paiements des clients : un par facture réglée avant le 31.10.2026 ; 7 sur 8 avec le numéro dans le libellé, 1 sur 8 par référence QR ; 20 factures restent ouvertes (les plus récentes)
    from tests import fixtures_fin_annee as fx
    fin = datetime.date(2026, 10, 31); nb_payes = 0
    for f in fs:
        date = datetime.date.fromisoformat(f["date"]) + datetime.timedelta(days=30 + rnd.randint(0, 9))
        if date > fin: continue
        client = MANDATS[f["mandat"] - 1][2]; par_ref = f["id"] % 8 == 0; nb_payes += 1
        add(_iso(date), f["ht"], "" if par_ref else "Paiement facture %s merci" % f["numero"], client, "1100", f["numero"], "paiement", fx.qrr(int(re.sub(r"\D", "", f["numero"])) * 7919 + f["id"]) if par_ref else None)
    # le reste des 5 000 : petits achats chez 60 fournisseurs (cartes, factures fournisseurs), montants et jours tirés
    reste = NB_MOUVEMENTS - len(out); assert reste > 0, len(out)
    for k in range(reste):
        a, m = _mois(rnd.randrange(NB_MOIS)); nom, compte = FOURNISSEURS[rnd.choice(range(len(FOURNISSEURS))) if k % 3 else rnd.choice(range(20))]
        add("%04d-%02d-%02d" % (a, m, rnd.randint(1, _fin_mois(a, m))), -rnd.randint(1500, 90000), "Achat %s" % nom, nom, compte, famille="divers")
    out.sort(key=lambda x: (x["date"], x["famille"], x["libelle"], x["montant"]))
    for i, x in enumerate(out, 1): x["_ref"] = "PERF-%05d" % i
    assert len(out) == NB_MOUVEMENTS
    return out


def solde_apres(mv, jusqu_a=None): return OUVERTURE + sum(x["montant"] for x in mv if jusqu_a is None or x["date"] <= jusqu_a)


def _statement(mv, a, m, solde, fx):
    du, au = "%04d-%02d-01" % (a, m), "%04d-%02d-%02d" % (a, m, _fin_mois(a, m))
    lignes = [fx.ecriture(x["date"], x["montant"], libelle=x["libelle"], nom=x["nom"], ref=x["ref"], ref_banque=x["_ref"]) for x in mv if du <= x["date"] <= au]
    return fx.stmt(lignes, solde, du, au, identifiant="P%04d%02d" % (a, m)), solde + sum(l["montant"] for l in lignes)


def camt_mensuels():
    """34 fichiers camt.053 (un par mois), chaînés : [(nom_de_fichier, octets)]."""
    from tests import fixtures_fin_annee as fx
    mv = mouvements(); solde = OUVERTURE; out = []
    for i in range(NB_MOIS):
        a, m = _mois(i); s, solde = _statement(mv, a, m, solde, fx); out.append(("releve-%04d-%02d.xml" % (a, m), fx.camt(s)))
    return out


def camt_unique():
    """Un seul fichier camt.053 de 34 relevés chaînés (5 000 mouvements) : le cas d'un export annuel déposé d'un coup."""
    from tests import fixtures_fin_annee as fx
    mv = mouvements(); solde = OUVERTURE; stmts = []
    for i in range(NB_MOIS):
        a, m = _mois(i); s, solde = _statement(mv, a, m, solde, fx); stmts.append(s)
    return fx.camt(*stmts)


def csv_plan_80():
    """Plan de la fiduciaire fictive : les 62 comptes du plan de départ renumérotés (numéro × 10) et reliés à leur équivalent, plus 18 comptes ajoutés = 80 comptes."""
    import json, os
    plan = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "fin_annee", "comptabilite", "donnees", "plan-pme.json"), encoding="utf-8"))["comptes"]
    lignes = ["Numéro;Libellé;PME"] + ["%s0;%s (fiduciaire);%s" % (c["numero"], c["libelle"].replace(";", ","), c["numero"]) for c in plan]
    lignes += ["%s0;Charges diverses %s;" % (n, n) for n in COMPTES_AJOUTES]
    return ("\n".join(lignes) + "\n").encode("utf-8")


if __name__ == "__main__":
    mv = mouvements(); fs = factures()
    print("mouvements", len(mv), "factures", len(fs), "mandats", NB_MANDATS, "clôture théorique", solde_apres(mv), "payés", sum(1 for x in mv if x["famille"] == "paiement"), file=sys.stderr)
