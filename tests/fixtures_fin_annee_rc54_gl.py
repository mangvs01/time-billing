"""BILL-RC54-GL — PDF ENTIÈREMENT INVENTÉS (fabriqués en mémoire, aucun fichier écrit) des deux formes relevées par le superviseur sur les vrais documents 2025 de la
société (structure masquée seulement, docs/structures-reelles/hudd-l.md, jamais les valeurs) :

- GRAND LIVRE « Extrait de compte » : chaque compte commence par « SOCIÉTÉ … Extrait de compte », la période « jj.mm.aaaa - jj.mm.aaaa », puis « 9999 INTITULÉ » en
  majuscules ; colonnes Date | N° | Pièce | Libellé | Contre-partie | Débit | Crédit | Solde ; solde suffixé « D » / « C » ; pièce « U CHF » (mouvement bancaire) ou
  code de 2 lettres ; la ligne suivante porte la suite de la pièce (« - 7A ») ou du libellé ; « Report de la page n » quand un compte continue ; « Total » à la fin
  de chaque compte ; pied de page « jj.mm.aaaa hh:mm … Page n ». Libellés bancaires « TIERS/ MOTIF », « TIERS - MOTIF », « SOCIÉTÉ/ F : 2025-3 - CLIENT ».
- BILAN « 9999 Libellé 99'999.99 D|C » : ACTIF / PASSIF, sous-totaux sans libellé, TOTAL ACTIF / TOTAL PASSIF, « Résultat de l'exercice » après le total du passif.

Tiers, sociétés, montants : inventés (aucun nom réel)."""
import datetime as dt

from tests import fixtures_fin_annee_rc53 as f53

SOCIETE = "SOCIÉTÉ FICTIVE SARL"
SIGLE = "FICTIVA"                                                     # nom court de la société dans les libellés bancaires (« SOCIÉTÉ/ F : … »)
D, NO, P, L, CP, DB, CR, S = 0, 12, 17, 25, 70, 95, 110, 126          # colonnes (en caractères) ; montants alignés à droite sur DB, CR, S
SUF = S + 1                                                          # suffixe « D » / « C » après le solde


def _ch(c):
    return f53._mt(abs(c), "'", signe=False)


def _solde(s):
    """Solde signé (débit positif) -> cellules « 1'234.50 D » (zéro : « 0.00 » sans suffixe)."""
    return [(S, _ch(s), "d")] + ([(SUF, "D" if s > 0 else "C", "g")] if s else [])


# ------------------------------------------------------------------------------------------------------------------------------ grand livre 2025
COMPTES = [("1020", "BANQUE"), ("1100", "CRÉANCES ENVERS DES TIERS SUISSES"), ("1300", "CHARGES PAYÉES D'AVANCE"), ("2200", "TVA DUE"),
           ("3400", "VENTES DE PRESTATIONS"), ("5000", "SALAIRES"), ("5740", "ASSURANCE INDEMNITÉS JOURNALIÈRES MALADIE"), ("6000", "LOYERS"),
           ("6500", "FRAIS D'ADMINISTRATION"), ("6510", "TÉLÉPHONE ET INTERNET"), ("6570", "INFORMATIQUE"), ("6940", "FRAIS BANCAIRES")]
OUVERTURES = {"1020": 3000000, "1100": 300000}                      # soldes au 01.01.2025 (débit positif) : NON imprimés (la forme n'a pas de ligne d'ouverture)


def transactions(annee=2025):
    """[(date, pièce, libellé, compte débité, compte crédité, centimes, suite du libellé ou None)] — écritures doubles inventées, dans l'ordre des dates."""
    t = []
    d = lambda m, j: dt.date(annee, m, j)                                                                 # noqa: E731
    for m in range(1, 13):
        t.append((d(m, 3), "U CHF", "Gérance Fictive SA/ Loyer bureaux %02d.%d" % (m, annee), "6000", "1020", 240000, None))
        t.append((d(m, 10), "U CHF", "Telecom Exemple AG - Abonnement %02d.%d" % (m, annee), "6570" if m == 7 else "6510", "1020", 8990, None))
        t.append((d(m, 25), "U CHF", "Jean Fictif/ Salaire %02d.%d" % (m, annee), "5000", "1020", 580000, None))
    for k, m in enumerate((3, 6, 9, 12), 1):
        t.append((d(m, 28), "U CHF", "ESTV/ MWST décompte T%d %d" % (k, annee), "2200", "1020", 123450 + k * 1000, None))
    for k, m in enumerate((2, 5, 8, 11), 1):
        t.append((d(m, 15), "U CHF", "%s/ F : %d-%d - Client Alpha SA" % (SIGLE, annee, k), "1020", "3400", 1250000 + k * 10000, None))
    t.append((d(4, 12), "U CHF", "%s/ F : %d-11 - Client Beta Sàrl" % (SIGLE, annee), "1020", "1100", 300000, None))
    t.append((d(1, 20), "U CHF", "Assurance Fictive Maladie - IJM collective -", "5740", "1020", 148000, "01.01.25 - 31.12.25"))
    for m in (2, 8):
        t.append((d(m, 11), "U CHF", "Swissfictel/ Abonnement mobile", "6510", "1020", 4500, None))       # nom court au grand livre, nom complet au relevé
    t.append((d(3, 18), "U CHF", "Papeterie Delta/ fournitures", "6500", "1020", 12500, None))
    t.append((d(9, 18), "U CHF", "Papeterie Delta/ cartouches", "6570", "1020", 9900, None))
    t.append((d(12, 31), "U CHF", "Frais de tenue de compte %d" % annee, "6940", "1020", 6000, None))
    t.append((d(12, 20), "VE", "Facture %d-90 Client Gamma" % annee, "1100", "3400", 400000, None))
    t.sort(key=lambda x: x[0])
    return t


def extraits(annee=2025):
    """Écritures par compte -> {compte: [(date, n°, pièce, libellé, contre-partie, débit, crédit, suite)]} (n° = rang de la transaction)."""
    par = {k: [] for k, _ in COMPTES}
    for no, (date, piece, lib, deb, cre, mt, suite) in enumerate(transactions(annee), 1):
        par[deb].append((date, no, piece, lib, cre, mt, 0, suite))
        par[cre].append((date, no, piece, lib, deb, 0, mt, suite))
    return par


def pages_grand_livre(annee=2025, par_page=30, entete_repete=True, total_faux=None, report_faux=None):
    """Grand livre « Extrait de compte » inventé : un compte par page (plusieurs pages si plus de `par_page` écritures, avec « Report de la page n »).
    `entete_repete` : l'en-tête « 1020 BANQUE » est répété sur la page de suite ; `total_faux` = {compte: centimes ajoutés au débit de la ligne « Total »} ;
    `report_faux` = centimes ajoutés au solde de la ligne de report."""
    par = extraits(annee)
    pages = []
    no_page = [0]

    def nouvelle(numero, libelle, avec_compte=True):
        no_page[0] += 1
        p = [[(0, SOCIETE, "g"), (S, "Extrait de compte", "d")], [(S, "01.01.%d - 31.12.%d" % (annee, annee), "d")]]
        if avec_compte:
            p.append([(0, numero, "g"), (6, libelle, "g")])
        p.append([(D, "Date", "g"), (NO, "N°", "g"), (P, "Pièce", "g"), (L, "Libellé", "g"), (CP, "Contre-partie", "g"), (DB - 5, "Débit", "g"),
                  (CR - 6, "Crédit", "g"), (S - 5, "Solde", "g")])
        return p

    def pied(p):
        p.append([])
        p.append([(0, "01.12.2026 08:20", "g"), (S, "Page %d" % no_page[0], "d")])
        pages.append(p)

    for numero, libelle in COMPTES:
        ecr = par[numero]
        s = OUVERTURES.get(numero, 0)
        td = tc = 0
        p = nouvelle(numero, libelle)
        for k, (date, no, piece, lib, cp, deb, cre, suite) in enumerate(ecr):
            if k and k % par_page == 0:                                           # page suivante : report
                pied(p)
                p = nouvelle(numero, libelle, entete_repete)
                p.append([(L, "Report de la page %d" % (no_page[0] - 1), "g"), (DB, _ch(td), "d"), (CR, _ch(tc), "d")] + _solde(s + (report_faux or 0)))
            s += deb - cre
            td += deb
            tc += cre
            p.append([(D, date.strftime("%d.%m.%Y"), "g"), (NO, str(no), "g"), (P, piece, "g"), (L, lib, "g"), (CP, cp, "g")]
                     + ([(DB, _ch(deb), "d")] if deb else []) + ([(CR, _ch(cre), "d")] if cre else []) + _solde(s))
            if piece == "U CHF":
                p.append([(P, "- %dA" % no, "g")] + ([(L, suite, "g")] if suite else []))
            elif suite:
                p.append([(L, suite, "g")])
        if ecr:
            p.append([(0, "Total", "g"), (DB, _ch(td + (total_faux or {}).get(numero, 0)), "d"), (CR, _ch(tc), "d")] + _solde(s))
        pied(p)
    return pages


def pdf_grand_livre(annee=2025, **kw):
    return f53.pdf_courier(pages_grand_livre(annee, **kw))


def soldes_finaux(annee=2025):
    """{compte: solde au 31.12 (débit positif)} attendus."""
    out = dict(OUVERTURES)
    for _, _, _, deb, cre, mt, _ in transactions(annee):
        out[deb] = out.get(deb, 0) + mt
        out[cre] = out.get(cre, 0) - mt
    return out


# ------------------------------------------------------------------------------------------------------------------------------ bilan 2025 (forme D/C)
BILAN_ACTIF = [("Actif circulant", [("Trésorerie et actifs cotés en bourse détenus à court terme", [("1020", "Banque", 5234560)]),
                                    ("Créances résultant prestations envers des tiers", [("1100", "Créances envers des tiers suisses", 825000)]),
                                    ("Actifs de régularisation", [("1300", "Charges payées d'avance", 45000)])])]
BILAN_PASSIF = [("Dettes à court terme", [("Dettes à court terme résultant d'achats et de prestations de services", [("2270", "Dettes c/assurances sociales", 312040)]),
                                          ("Passifs de régularisation et provisions à court terme", [("2300", "Charges à payer", 250000)])]),
                ("Capitaux propres", [("Capital social ou capital de la fondation, le cas échéant ventilé par catégories de droits de participation",
                                       [("2800", "Capital propre en début d'exercice", 4800000)])])]


def pages_bilan(annee=2025, resultat=742520, ecart_total=0, sous_totaux=True):
    """Bilan inventé, forme D/C, 2 pages (ACTIF, PASSIF). Montants dans le sens naturel (actif D, passif C) ; `resultat` > 0 = bénéfice (C), < 0 = perte (D).
    `ecart_total` : centimes ajoutés au TOTAL ACTIF imprimé."""
    M = 120

    def mt(v, nat):
        suf = nat if v >= 0 else ("C" if nat == "D" else "D")
        return [(M, _ch(v), "d"), (M + 1, suf, "g")]

    def page(titre, groupes, nat, no):
        p = [[(0, SOCIETE, "g"), (M + 2, "Bilan", "d")], [(M + 2, "31.12.%d" % annee, "d")], [(0, titre, "g"), (M + 2, "Total", "d")]]
        tot = 0
        for g, sous in groupes:
            p.append([(0, g, "g")])
            tg = 0
            for st, comptes in sous:
                p.append([(9, st, "g")])
                for num, lib, v in comptes:
                    p.append([(13, "%s %s" % (num, lib), "g")] + mt(v, nat))
                    tg += v
                if sous_totaux:
                    p.append(mt(sum(v for _, _, v in comptes), nat))
            if sous_totaux:
                p.append(mt(tg, nat))
            tot += tg
        return p, tot

    p1, ta = page("ACTIF", BILAN_ACTIF, "D", 1)
    p1.append([(0, "TOTAL ACTIF", "g")] + mt(ta + ecart_total, "D"))
    p1 += [[], [(0, "01.12.2026 08:20", "g"), (M + 2, "Page 1", "d")]]
    p2, tp = page("PASSIF", BILAN_PASSIF, "C", 2)
    p2.append([(0, "TOTAL PASSIF", "g")] + mt(tp, "C"))
    p2.append([(0, "Résultat de l'exercice", "g")] + mt(resultat, "C"))
    p2 += [[], [(0, "01.12.2026 08:20", "g"), (M + 2, "Page 2", "d")]]
    return [p1, p2]


def total_actif():
    return sum(v for _, sous in BILAN_ACTIF for _, cs in sous for _, _, v in cs)


def total_passif():
    return sum(v for _, sous in BILAN_PASSIF for _, cs in sous for _, _, v in cs)


def pdf_bilan(annee=2025, **kw):
    return f53.pdf_courier(pages_bilan(annee, **kw))
