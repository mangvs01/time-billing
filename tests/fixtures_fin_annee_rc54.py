"""BILL-RC54 — jeux ENTIÈREMENT INVENTÉS, fabriqués en mémoire (aucun fichier écrit) : relevés CSV UBS de trois mois (septembre à novembre 2026), comptes annuels
2025 et grand livre 2025 en PDF avec texte. Noms, adresses, montants, IBAN et références inventés (IBAN fictifs à clé valide, jamais réels).

STRUCTURE reproduite : celle des vrais exports CSV UBS du propriétaire, relevée par le superviseur (valeurs masquées, jamais vues ici) — UTF-8 avec BOM,
préambule de 9 lignes aux soldes VIDES, en-tête « Date de transaction;…;Description1;Description2;Description3;Notes de bas de page; », débit négatif,
Description1 = « Nom Du Tiers;Rue 99; 9999 Ville; Pays », Description2 = le mode (« Crédit », « Ordre e-banking », « Paiement carte de débit »…),
Description3 = « Raison du paiement: … ; No de transaction … ; IBAN: CH99 … » ; ordre groupé = ligne TOTALE (« Ordre groupé e-banking », « Total: n x-ordres… »)
puis lignes de DÉTAIL sans date, Débit et Crédit vides, « Sous-montant » NÉGATIF, bénéficiaire en 1er segment de Description1 (mesure du 01/12 sur 10 vrais CSV)."""
import datetime as dt

from app.fin_annee.importation import iban as ibanlib
from tests import fixtures_fin_annee as fx
from tests import fixtures_fin_annee_rc53 as f53

IBAN_COMPTE = fx.IBAN_ESPACES


def iban(n):
    """IBAN suisse fictif à clé valide, tiré d'un entier (jamais un vrai compte)."""
    bban = "0099%013d" % n
    i = "CH" + ibanlib.cle_controle("CH", bban) + bban
    return " ".join(i[k:k + 4] for k in range(0, len(i), 4))


IBAN_EMPLOYE, IBAN_GERANCE, IBAN_CAISSE, IBAN_ALPHA, IBAN_BETA, IBAN_GAMMA = iban(1), iban(2), iban(3), iban(4), iban(5), iban(6)
MOIS = {9: "septembre", 10: "octobre", 11: "novembre", 12: "décembre", 1: "janvier"}


def _desc(nom, adresse, mode, motif, ib=None, txn="2026000000"):
    d1 = "%s;%s" % (nom, adresse)
    d3 = "Raison du paiement: %s; No de transaction %s" % (motif, txn) + ("; IBAN: %s" % ib if ib else "")
    return (d1, mode, d3)


def operations(mois, annee=2026, groupe=None, avec_ordre=True):
    """Mouvements d'un mois : [(date, (D1, D2, D3), centimes, [(sous-montant, (D1, D2, D3))] | None)]. Le salaire, le loyer et l'AVS reviennent chaque mois avec un
    motif qui CHANGE (mois, numéro de facture) : c'est le tiers (nom, IBAN) qui reste."""
    d = lambda j: dt.date(annee, mois, j)                                       # noqa: E731
    m = MOIS.get(mois, str(mois))
    ops = [
        (d(2), _desc("Client Exemple SA", "Avenue Fictive 10; 1204 Genève; Suisse", "Crédit", "Facture 2026-%02d honoraires" % mois, iban(90), "26%02d0201" % mois), 1450000, None),
        (d(3), _desc("Gérance du Lac SA", "Quai Imaginaire 1; 1201 Genève; Suisse", "Ordre e-banking", "Loyer bureaux %s %d réf. %d" % (m, annee, 7000 + mois), IBAN_GERANCE, "26%02d0301" % mois), -320000, None),
        (d(5), ("Migros Genève Fictive;Rue du Marché 3; 1204 Genève", "Paiement carte de débit", "No de carte XXXX 1234; No de transaction 26%02d0501" % mois), -4590, None),
        (d(10), _desc("Caisse cantonale genevoise de compensation", "Rue des Gares 12; 1201 Genève; Suisse", "Ordre e-banking", "AVS/AI/APG décompte %02d.%d" % (mois, annee), IBAN_CAISSE, "26%02d1001" % mois), -185000, None),
        (d(25), _desc("Jean Exemple", "Chemin Inventé 9; 1227 Carouge; Suisse", "Ordre e-banking", "Salaire %s %d" % (m, annee), IBAN_EMPLOYE, "26%02d2501" % mois), -650000, None),
        (d(28), ("Prix pour ordres de paiement e-banking", "Frais", "Décompte %02d.%d" % (mois, annee)), -350, None),
    ]
    if avec_ordre:
        sous = groupe or [(-80000, _desc("Fournisseur Alpha Sàrl", "Rue 9; 1000 Lausanne", "", "Facture A-%d" % (100 + mois), IBAN_ALPHA)),
                          (-42050, _desc("Imprimerie Beta SA", "Route 4; 1700 Fribourg", "", "Facture B-%d" % (200 + mois), IBAN_BETA)),
                          (-15000, _desc("Gamma Conseil", "Place 2; 1003 Lausanne", "", "Note d'honoraires %d" % mois, IBAN_GAMMA))]
        total = sum(v for v, _ in sous)
        ops.append((d(15), ("Ordre groupé e-banking", "", "Total: %d x-ordres e-banking (*1); %s" % (len(sous), d(15).strftime("%d.%m.%Y"))), total, sous))
    return sorted(ops, key=lambda o: o[0])


def csv_ubs(mois, annee=2026, groupe=None, total_force=None, avec_ordre=True, ops=None):
    """Export CSV UBS (nouvel e-banking, français) inventé du mois : ordre du plus récent au plus ancien, soldes de ligne remplis (contrôle de la chaîne), soldes du préambule vides.
    `total_force` : montant imposé à la ligne TOTALE de l'ordre groupé (pour fabriquer un détail qui ne tombe pas juste)."""
    ops = ops if ops is not None else operations(mois, annee, groupe, avec_ordre)
    debut, fin = dt.date(annee, mois, 1), (dt.date(annee + (mois == 12), mois % 12 + 1, 1) - dt.timedelta(days=1))
    pre, entete = f53.NOUVEAU["fr"]
    s = 50000000 + mois * 100
    blocs = []
    for k, (d, desc, c, sous) in enumerate(ops):
        if sous is not None and total_force is not None:
            c = total_force
        s += c
        cell = [d.isoformat(), "", d.isoformat(), d.isoformat(), "CHF", f53._mt(c) if c < 0 else "", f53._mt(c) if c > 0 else "", "", f53._mt(s),
                "%04d%02dFI%05d" % (annee, mois, k), f53._q(desc[0]), f53._q(desc[1]), f53._q(desc[2]), f53._q("(*1) Détail fictif") if sous else ""]
        bloc = [";".join(cell) + ";"]
        for v, dd in sous or ():
            bloc.append(";".join(["", "", "", "", "CHF", "", "", f53._mt(v), "", "%04d%02dFI%05d" % (annee, mois, k), f53._q(dd[0]), f53._q(dd[1]), f53._q(dd[2]),
                                  f53._q("(*1) Détail fictif")]) + ";")
        blocs.append(bloc)
    blocs.reverse()
    tete = ["%s;0230 00777771.M1;" % pre[0], "%s;%s;" % (pre[1], IBAN_COMPTE), "%s;%s;" % (pre[2], debut.isoformat()), "%s;%s;" % (pre[3], fin.isoformat()),
            "%s;;" % pre[4], "%s;;" % pre[5], "%s;CHF;" % pre[6], "%s;%d;" % (pre[7], len(ops)), ""]
    lignes = tete + [entete] + [l for b in blocs for l in b]
    return b"\xef\xbb\xbf" + ("\r\n".join(lignes) + "\r\n").encode("utf-8")


# ------------------------------------------------------------------------------------------------ comptes annuels 2025 et grand livre 2025 (PDF avec texte, Courier)
BILAN_2025 = [                    # (côté, libellé, 2025, 2024) — postes d'un bilan suisse ; totaux égaux (actif = passif)
    ("actif", "Liquidités", 6234500, 5100000),
    ("actif", "Créances résultant de prestations", 412100, 350000),
    ("actif", "Actifs de régularisation", 120000, 90000),
    ("actif", "Mobilier et installations", 300000, 360000),
    ("passif", "Dettes résultant d'achats et de prestations de services", 95000, 80000),
    ("passif", "Passifs de régularisation", 180000, 150000),
    ("passif", "Capital-actions", 10000000, 10000000),
    ("passif", "Réserve légale issue du bénéfice", 200000, 150000),
    ("passif", "Bénéfice reporté", -4108400, -5080000),
    ("passif", "Bénéfice de l'exercice", 700000, 600000),
]
RESULTAT_2025 = [("Produits des prestations de services", 18500000, 17200000), ("Charges de personnel", 9800000, 9500000), ("Loyers", 3840000, 3840000),
                 ("Charges d'administration", 2100000, 1900000), ("Amortissements", 60000, 60000), ("Bénéfice de l'exercice", 700000, 600000)]


def _ch(c):
    return f53._mt(c, "'")


def pages_comptes_annuels(annee=2025, ecart=0):
    """Comptes annuels inventés : « Bilan au 31.12.<annee> » (Actif, Passif, totaux) puis « Compte de résultat ». `ecart` : centimes ajoutés au total du passif imprimé."""
    X1, X2 = 70, 92
    l = lambda txt, a=None, b=None: [(0, txt, "g")] + ([(X1, _ch(a), "d")] if a is not None else []) + ([(X2, _ch(b), "d")] if b is not None else [])   # noqa: E731
    p1 = [[(0, "Société Exemple SA (fictive)", "g")], [(0, "Comptes annuels %d" % annee, "g")], [], [(0, "Bilan au 31.12.%d" % annee, "g")],
          [(0, "CHF", "g"), (X1, "%d" % annee, "d"), (X2, "%d" % (annee - 1), "d")], [(0, "Actif", "g")]]
    for cote in ("actif", "passif"):
        if cote == "passif":
            p1.append([(0, "Passif", "g")])
        lignes = [x for x in BILAN_2025 if x[0] == cote]
        for _, lib, a, b in lignes:
            p1.append(l(lib, a, b))
        ta, tb = sum(x[2] for x in lignes), sum(x[3] for x in lignes)
        p1.append(l("Total %s" % cote, ta + (ecart if cote == "passif" else 0), tb))
    p2 = [[(0, "Compte de résultat pour l'exercice %d" % annee, "g")], [(0, "CHF", "g"), (X1, "%d" % annee, "d"), (X2, "%d" % (annee - 1), "d")]]
    for lib, a, b in RESULTAT_2025:
        p2.append(l(lib, a, b))
    return [p1, p2]


def pdf_comptes_annuels(annee=2025, ecart=0):
    return f53.pdf_courier(pages_comptes_annuels(annee, ecart))


GL_2025 = [   # (compte, libellé du compte, solde à nouveau (débit +), [(date, C/P, libellé, débit, crédit)])
    ("1020", "Banque UBS", 5100000, [("2025-10-10", "6570", "Swisscom abonnement octobre", 0, 8900), ("2025-11-03", "6000", "Loyer novembre Gérance du Lac", 0, 320000),
                                     ("2025-11-10", "6510", "Swisscom abonnement novembre", 0, 8900), ("2025-11-12", "6500", "Fournisseur Alpha Facture A-77", 0, 80000),
                                     ("2025-11-25", "5000", "Salaire novembre Jean Exemple", 0, 650000), ("2025-12-02", "1100", "Client Exemple paiement", 1450000, 0)]),
    ("1100", "Débiteurs", 350000, [("2025-12-02", "1020", "Client Exemple paiement", 0, 1450000), ("2025-12-15", "3400", "Facture 2025-40 Client Exemple", 1512100, 0)]),
    ("3400", "Honoraires", 0, [("2025-12-15", "1100", "Facture 2025-40 Client Exemple", 0, 1512100)]),
    ("5000", "Salaires", 0, [("2025-11-25", "1020", "Salaire novembre Jean Exemple", 650000, 0)]),
    ("6000", "Loyer", 0, [("2025-11-03", "1020", "Loyer novembre Gérance du Lac", 320000, 0)]),
    ("6570", "Informatique", 0, [("2025-10-10", "1020", "Swisscom abonnement octobre", 8900, 0)]),
    ("6510", "Télécommunications", 0, [("2025-11-10", "1020", "Swisscom abonnement novembre", 8900, 0)]),
    ("6500", "Frais d'administration", 0, [("2025-11-12", "1020", "Fournisseur Alpha Facture A-77", 80000, 0)]),
]


def pages_grand_livre(annee=2025):
    """Grand livre inventé : par compte « Compte 1020 Banque UBS Solde: … », colonnes « Date C/P Pièce Libellé Débit Crédit Solde », « Solde à nouveau », écritures."""
    D, CP, P, L, DB, CR, S = 0, 12, 18, 26, 72, 86, 100
    pages, page = [], [[(0, "Société Exemple SA (fictive) — Grand livre %d" % annee, "g")], [(0, "Période 01.01.%d - 31.12.%d" % (annee, annee), "g")], []]
    for numero, libelle, ouv, ecr in GL_2025:
        solde = ouv + sum(d - c for _, _, _, d, c in ecr)
        page.append([(0, "Compte", "g"), (8, numero, "g"), (14, libelle, "g"), (S - 18, "Solde:", "g"), (S, _ch(solde), "d")])
        page.append([(D, "Date", "g"), (CP, "C/P", "g"), (P, "Pièce", "g"), (L, "Libellé", "g"), (DB - 5, "Débit", "g"), (CR - 6, "Crédit", "g"), (S - 5, "Solde", "g")])
        page.append([(L, "Solde à nouveau %s" % numero, "g"), (S, _ch(ouv), "d")])
        s = ouv
        for k, (date, cp, lib, d, c) in enumerate(ecr, 1):
            s += d - c
            page.append([(D, dt.date.fromisoformat(date).strftime("%d.%m.%Y"), "g"), (CP, cp, "g"), (P, "%d" % (k + 10), "g"), (L, lib, "g")]
                        + ([(DB, _ch(d), "d")] if d else []) + ([(CR, _ch(c), "d")] if c else []) + [(S, _ch(s), "d")])
        page.append([])
    pages.append(page)
    return pages


def pdf_grand_livre(annee=2025):
    return f53.pdf_courier(pages_grand_livre(annee))
