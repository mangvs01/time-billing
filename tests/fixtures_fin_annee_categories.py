"""BILL-CATEGORIES-COULEUR — jeu ENTIÈREMENT INVENTÉ sur trois ans (janvier 2024 à octobre 2026) pour l'écran « Catégories » : sociétés, montants, libellés et dates sont fictifs.
Cas couverts : mois creux (août 2025 : ni mouvement ni facture), mois sans revenu (août 2024, juillet 2026), catégorie qui disparaît (sous-traitance 4400, 2024 seulement),
catégorie qui apparaît (publicité 6600, dès septembre 2025), remboursements (voyage 6640 : remboursement plus élevé que la dépense en avril 2025 ; véhicules 6200 :
remboursement partiel le même mois), avoir sur facture (réductions 3800 en juin 2025), produits financiers (6950) et hors exploitation (8100) comptés en revenus,
encaissements clients classés en débiteurs (jamais comptés deux fois), un mouvement laissé non classé (octobre 2026), une facture historique validée (janvier 2024).
Aucune donnée réelle. Utilisé par tests/test_fin_annee_categories.py et par la recette navigateur (captures fictives).

BILL-REVENUS-ENCAISSEMENT : les revenus comptent à la date d'ENCAISSEMENT. Chaque facture est payée (virement du client, rapproché) le 28 du même mois, sauf :
F-2025-05 (avoir de 500 CHF) payée nette le 27.06.2025 ; F-2025-12 payée le 15.01.2026 (facture d'une autre année encaissée cette année) ; F-2026-03 payée en deux
fois (20.04 et 20.05.2026) ; F-2026-09 payée à moitié le 20.10.2026 ; F-2026-10 jamais payée ; deux factures de plus jamais payées, F-2026-06B (à exclure dans les
tests) et F-2026-10B (à marquer payée sans relevé). La facture historique est payée le 29.01.2024 (reliée)."""
import sqlite3

from app.fin_annee.comptabilite import service as cs
from app.fin_annee.importation import service as releves
from app.fin_annee.paiements import service as pay
from tests import fixtures_fin_annee as fx

AUJ = "2026-11-18"
MOIS = [(a, m) for a in (2024, 2025, 2026) for m in range(1, 13) if (a, m) <= (2026, 10)]
CREUX = (2025, 8)                                 # aucun mouvement, aucune facture
SANS_REVENU = ((2024, 8), (2025, 8), (2026, 7))   # aucune facture émise
TARIF = 1200                                      # CHF par jour (fictif)


def _j(a, m, j): return "%04d-%02d-%02d" % (a, m, j)


def operations():
    """Mouvements UBS inventés : (date, compte, montant en centimes signé comme la banque : débit < 0, libellé). compte None = laissé non classé."""
    ops = []
    for a, m in MOIS:
        if (a, m) == CREUX: continue
        ops.append((_j(a, m, 1), "6000", -180000, "Loyer bureau fictif"))
        if (a, m) >= (2024, 3): ops.append((_j(a, m, 25), "5000", -650000, "Salaire employé fictif"))
        if m in (3, 6, 9, 12): ops.append((_j(a, m, 28), "5700", -120000, "Caisse AVS fictive"))
        ops.append((_j(a, m, 5), "6570", -12000, "Abonnement logiciel fictif"))
        ops.append((_j(a, m, 30 if m != 2 else 28), "6940", -1500, "Frais de tenue de compte fictifs"))
        ops.append((_j(a, m, 12), "6510", -8500, "Opérateur téléphone fictif"))
        if m == 1: ops.append((_j(a, m, 15), "6300", -95000, "Assurance choses fictive"))
        if m == 4: ops.append((_j(a, m, 20), "6530", -240000, "Fiduciaire fictive honoraires"))
        if a == 2024 and m in (2, 5, 9): ops.append((_j(a, m, 18), "4400", -300000, "Sous-traitant fictif"))
        if (a, m) >= (2025, 9) and m % 2 == 1: ops.append((_j(a, m, 8), "6600", -70000, "Annonce fictive"))
        if m == 12: ops.append((_j(a, m, 31), "6950", 1250, "Intérêts créanciers fictifs"))
    ops += [("2025-03-14", "6640", -80000, "Billet de train fictif"),
            ("2025-04-09", "6640", 100000, "Remboursement voyage fictif"),            # remboursement PLUS élevé que la dépense du mois : catégorie négative en avril 2025
            ("2026-02-10", "6200", -30000, "Garage fictif"),
            ("2026-02-20", "6200", 10000, "Remboursement garage fictif"),            # remboursement partiel le même mois
            ("2026-05-15", "8100", 200000, "Vente fictive d'un ancien ordinateur"),
            ("2026-10-22", None, -4500, "Achat fictif pas encore classé")]
    return sorted(ops)


def factures():
    """Factures émises inventées : (id, numéro, date, jours) ; HT = jours × 1 200 CHF, pas de TVA."""
    out, i = [], 0
    for a, m in MOIS:
        if (a, m) in SANS_REVENU: continue
        i += 1
        out.append((i, "F-%04d-%02d" % (a, m), _j(a, m, 26), 6 + (m * 7 + a) % 9))
    return out


EXTRA = ((900, "F-2026-06B", "2026-06-26", 2), (901, "F-2026-10B", "2026-10-28", 4))          # factures jamais payées (arbitrage)
JAMAIS_PAYEES = ("F-2026-10", "F-2026-06B", "F-2026-10B")
PAIEMENTS_SPECIAUX = {"F-2025-05": [("2025-06-27", -50000)], "F-2025-12": [("2026-01-15", 0)], "F-2026-03": [("2026-04-20", "moitie"), ("2026-05-20", "moitie")],
                      "F-2026-09": [("2026-10-20", "moitie")]}
PAIEMENT_HISTORIQUE = "2024-01-29"


def toutes_factures():
    """factures() + EXTRA, dans l'ordre des dates."""
    return sorted(factures() + list(EXTRA), key=lambda f: (f[2], f[0]))


def paiements():
    """Encaissements inventés : [(date de banque, numéro de facture, montant en centimes)] ; numéro « HIST » = la facture historique. Montant = TTC (pas de TVA), moins l'avoir."""
    out = []
    for _, num, jour, jours in toutes_factures():
        if num in JAMAIS_PAYEES: continue
        ttc = jours * TARIF * 100
        for quand, mt in PAIEMENTS_SPECIAUX.get(num, [(jour[:8] + "28", 0)]):
            out.append((quand, num, ttc // 2 if mt == "moitie" else ttc + mt))
    out.append((PAIEMENT_HISTORIQUE, "HIST", int(HISTORIQUE[1] * 100)))
    return sorted(out)


AVOIR = ("NC-FICTIF-1", "F-2025-05", "2025-06-10T08:00:00Z", 500)           # avoir de 500 CHF sur la facture de mai 2025, émis en juin 2025
HISTORIQUE = ("2024-01-10", 2500.0)                                         # facture historique validée (avant la facturation numérotée)


def construire(billing_path, fin_path):
    """Remplit les deux bases jetables (la base de facturation doit déjà exister : app.init())."""
    c = sqlite3.connect(billing_path)
    try:
        c.execute("INSERT INTO projects(id,name,client,client_legal_name,rate,vat) VALUES(1,'Mandat fictif Orion','Client Orion Imaginaire SA','Client Orion Imaginaire SA',1200,0)")
        for iid, num, jour, jours in toutes_factures():
            c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(?,?,1,?,?,?,'day',?,0,'issued',?,?)",
                      (iid, num, jour, jour, jours, TARIF, jour + "T08:00:00Z", jour))
        ref, fac, quand, montant = AVOIR
        fid = c.execute("SELECT id FROM invoices WHERE number=?", (fac,)).fetchone()[0]
        c.execute("INSERT INTO credit_notes(reference,invoice_id,amount,reason,status,issued_at,qty,unit_rate,vat,treatment) VALUES(?,?,?,'geste commercial fictif','issued',?,1,?,0,'compensation')",
                  (ref, fid, montant, quand, montant))
        c.execute("""INSERT INTO historical_invoices(id,project_id,source_file,source_sheet,source_cell,invoice_date,qty_days,amount_ht,basis,status,created_at,validated_at,validated_by)
                     VALUES(1,1,'SUIVI-INVENTE.xlsx','Feuille','A1',?,NULL,?,'amount','validated',?,?,'admin')""", (HISTORIQUE[0], HISTORIQUE[1], HISTORIQUE[0], HISTORIQUE[0]))
        c.commit()
    finally: c.close()
    assert releves.configurer_iban(fin_path, fx.IBAN_ESPACES)
    ops = operations(); solde = 20000000
    refs = {}; pays = {}
    for annee in (2024, 2025, 2026):
        lignes = []
        for k, (d, compte, montant, lib) in enumerate(ops):
            if int(d[:4]) != annee: continue
            rb = "CAT-%04d" % k; refs[rb] = compte
            lignes.append(fx.ecriture(d, montant, libelle=lib, nom=lib, ref_banque=rb))
        for k, (d, num, montant) in enumerate(paiements()):          # virements des clients (inventés), sans numéro de facture dans le texte : reliés plus bas
            if int(d[:4]) != annee: continue
            rb = "PAY-%04d" % k; pays[rb] = (num, montant)
            lignes.append(fx.ecriture(d, montant, libelle="Virement Client Orion Imaginaire SA", nom="Client Orion Imaginaire SA", ref_banque=rb))
        fin = "%04d-12-31" % annee if annee < 2026 else "2026-10-31"
        r = releves.importer(fin_path, fx.camt(fx.stmt(lignes, solde, "%04d-01-01" % annee, fin, identifiant="CAT%d" % annee)))
        assert r.statut == "importe", (annee, r.statut, r.rejets)
        solde += sum(x["montant"] for x in lignes)
    cs.initialiser(fin_path)
    c = sqlite3.connect(fin_path)
    try: ids = dict(c.execute("SELECT ref_banque, id FROM fin_mouvement"))
    finally: c.close()
    for rb, compte in refs.items():
        if compte is None: continue
        code = cs.valider(fin_path, ids[rb], compte=compte, apprendre=False)
        assert code == "ok", (rb, compte, code)
    c = sqlite3.connect(billing_path)
    try: num_id = dict(c.execute("SELECT number, id FROM invoices"))
    finally: c.close()
    for rb, (num, montant) in sorted(pays.items()):
        code = pay.confirmer_historique(fin_path, billing_path, ids[rb], 1) if num == "HIST" else pay.lier(fin_path, billing_path, ids[rb], num_id[num], montant)
        assert code == "ok", (rb, num, code)
    return ops
