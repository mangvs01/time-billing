"""Génère les fichiers FICTIFS de tests/fixtures/plan_fictifs/ : un plan comptable inventé (société « Exemple SA », aucun compte réel) écrit comme les exports courants des logiciels
comptables suisses (Abacus, Banana, Bexio, Sage 50, Excel) l'écrivent d'après leur documentation publique : séparateur, encodage, titres, colonnes en plus, lignes de groupe, numéros.
Les en-têtes sont ceux que la documentation de chaque logiciel laisse attendre ; aucun fichier réel n'a été vu (voir docs/FIN-ANNEE-F3.md § 7).
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/generer_plans_fictifs.py   (réécrit les fichiers ; aucun réseau, aucune donnée réelle)"""
import os

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "fixtures", "plan_fictifs")
COMPTES = [("1000", "Caisse", "Kasse", "Cash"), ("1020", "Banque CHF", "Bank CHF", "Bank CHF"), ("1100", "Créances clients", "Forderungen aus Lieferungen und Leistungen", "Trade receivables"),
           ("1500", "Machines et appareils", "Maschinen und Apparate", "Machinery"), ("2000", "Dettes fournisseurs", "Verbindlichkeiten aus Lieferungen und Leistungen", "Trade payables"),
           ("2800", "Capital-actions", "Aktienkapital", "Share capital"), ("3400", "Honoraires", "Honorare", "Fees"), ("4000", "Charges de matériel", "Materialaufwand", "Cost of materials"),
           ("5000", "Salaires", "Löhne", "Salaries"), ("6000", "Loyer", "Mietaufwand", "Rent"), ("6510", "Téléphone et internet", "Telefon und Internet", "Telephone and internet"),
           ("6940", "Frais bancaires", "Bankspesen", "Bank charges"), ("8900", "Impôts directs", "Direkte Steuern", "Direct taxes")]
GROUPES = {"1": ("Actifs", "Aktiven", "Assets"), "10": ("Actifs circulants", "Umlaufvermögen", "Current assets"), "100": ("Liquidités", "Flüssige Mittel", "Liquid assets"),
           "2": ("Passifs", "Passiven", "Liabilities"), "3": ("Produits", "Ertrag", "Revenue"), "4": ("Charges de matériel", "Materialaufwand", "Material costs")}
FR, DE, EN = 1, 2, 3


def ecrire(nom, texte, enc="utf-8", fin="\n"):
    with open(os.path.join(OUT, nom), "wb") as f: f.write(texte.replace("\n", fin).encode(enc))


def ligne(cases, sep): return sep.join(cases)


def tout():
    os.makedirs(OUT, exist_ok=True)
    # --- Abacus (allemand), Windows-1252, « ; », titres au-dessus, une colonne de type et une de TVA
    rows = ["Kontenplan Exemple SA;;;;", "Stand 18.11.2026;;;;", ";;;;", "Konto-Nr;Kontobezeichnung;Kontoart;MWST-Code;Währung"]
    rows += ["1;Aktiven;Gruppe;;", "10;Umlaufvermögen;Gruppe;;"]
    for c in COMPTES:
        rows.append(";".join([c[0], c[DE], "Bestandeskonto" if c[0][0] in "12" else "Erfolgskonto", "" if c[0][0] in "12" else "USt81", "CHF"]))
    ecrire("abacus-de-windows1252-titres-groupes-tva.csv", "\n".join(rows) + "\n", "cp1252", "\r\n")
    # --- Abacus (français), « ; », colonnes en plus (classe, type, TVA), pied de page
    rows = ["Plan comptable — Exemple SA;;;;", "N° compte;Désignation du compte;Classe;Type de compte;Code TVA"]
    for c in COMPTES: rows.append(";".join([c[0], c[FR], c[0][0], "Bilan" if c[0][0] in "12" else "Résultat", ""]))
    rows += [";;;;", "Total;;;;", "Imprimé le 18.11.2026;;;;"]
    ecrire("abacus-fr-windows1252-classe-type-tva-pied.csv", "\n".join(rows) + "\n", "cp1252", "\r\n")
    # --- Banana Comptabilité, tabulation, UTF-8 : colonnes Section / Groupe / Compte / Description, lignes de groupe (Groupe rempli, Compte vide)
    for nom, entete, lang in (("banana-fr-tabulation-utf8-groupes.txt", ["Section", "Groupe", "Compte", "Description", "ClBil", "Gr"], FR),
                              ("banana-en-tabulation-utf8-groupes.txt", ["Section", "Group", "Account", "Description", "BClass", "Gr"], EN),
                              ("banana-de-tabulation-utf8-groupes.txt", ["Section", "Gruppe", "Konto", "Beschreibung", "KlBil", "Gr"], DE)):
        rows = ["\t".join(entete), "*\t\t\tExemple SA\t\t"]
        rows += ["\t1\t\t%s\t1\t" % GROUPES["1"][lang - 1], "\t10\t\t%s\t1\t1" % GROUPES["10"][lang - 1]]
        for c in COMPTES: rows.append("\t\t%s\t%s\t%s\t%s" % (c[0], c[lang], "1" if c[0][0] in "12" else "3", "10" if c[0][0] == "1" else ""))
        ecrire(nom, "\n".join(rows) + "\n")
    # --- Bexio (allemand et français), « ; », UTF-8 avec BOM
    rows = ["Konto-Nr.;Bezeichnung;Kontoart;Steuer;Kontogruppe"] + [";".join([c[0], c[DE], "Aktiv" if c[0][0] == "1" else "Erfolg", "", c[0][0]]) for c in COMPTES]
    ecrire("bexio-de-utf8-bom-colonnes-en-plus.csv", "\n".join(rows) + "\n", "utf-8-sig", "\r\n")
    rows = ["Numéro de compte;Nom du compte;Groupe de comptes;Type;TVA"] + [";".join([c[0], c[FR], c[0][0], "Actif" if c[0][0] == "1" else "Résultat", ""]) for c in COMPTES]
    ecrire("bexio-fr-utf8-bom-colonnes-en-plus.csv", "\n".join(rows) + "\n", "utf-8-sig", "\r\n")
    # --- Sage 50 (français), virgule, tout entre guillemets, libellés contenant des virgules
    rows = ['"Compte","Intitulé","Type","Catégorie","TVA"']
    for c in COMPTES:
        lib = c[FR].replace("Téléphone et internet", "Téléphone, internet, abonnements")
        rows.append(",".join('"%s"' % x for x in (c[0], lib, "Compte", "Bilan" if c[0][0] in "12" else "Résultat", "")))
    ecrire("sage50-fr-virgule-guillemets-virgules-dans-libelles.csv", "\n".join(rows) + "\n", "cp1252", "\r\n")
    # --- Sage 50 (allemand), « ; », titres de groupe avec ligne « Titel »
    rows = ["Konto;Kontobezeichnung;Typ;Kategorie;MWST", "1;Aktiven;Titel;;", "100;Flüssige Mittel;Titel;;"] + [";".join([c[0], c[DE], "Konto", "", ""]) for c in COMPTES]
    ecrire("sage50-de-titres-typ-titel.csv", "\n".join(rows) + "\n", "cp1252", "\r\n")
    # --- Excel : « Enregistrer sous CSV » (FR : « ; » et Windows-1252), décimales de tableur dans les numéros
    rows = ["Numéro;Libellé"] + ["%s,00;%s" % (c[0], c[FR]) for c in COMPTES]
    ecrire("excel-fr-point-virgule-windows1252-numeros-1020-virgule-00.csv", "\n".join(rows) + "\n", "cp1252", "\r\n")
    rows = ["Konto;Bezeichnung"] + ["%s.0;%s" % (c[0], c[DE]) for c in COMPTES]
    ecrire("excel-de-point-virgule-numeros-point-zero.csv", "\n".join(rows) + "\n", "cp1252", "\r\n")
    # --- Excel (anglais, « , ») avec l'indication « sep=; » en première ligne, UTF-8 avec BOM
    rows = ["sep=;", "Account;Name"] + [";".join((c[0], c[EN])) for c in COMPTES]
    ecrire("excel-indication-sep-point-virgule-utf8-bom.csv", "\n".join(rows) + "\n", "utf-8-sig", "\r\n")
    rows = ["Account,Name"] + [",".join((c[0], c[EN])) for c in COMPTES]
    ecrire("excel-en-virgule-utf8.csv", "\n".join(rows) + "\n", "utf-8", "\n")
    # --- Excel « Texte Unicode » : UTF-16 avec BOM, tabulation
    rows = ["Numéro\tLibellé"] + ["\t".join((c[0], c[FR])) for c in COMPTES]
    ecrire("excel-texte-unicode-utf16-tabulation.txt", "\r\n".join(rows) + "\r\n", "utf-16", "\n")
    # --- Excel Mac ancien : fins de ligne « \r » seules
    rows = ["Numéro;Libellé"] + [";".join((c[0], c[FR])) for c in COMPTES]
    ecrire("excel-fins-de-ligne-cr-seul-utf8.csv", "\n".join(rows) + "\n", "utf-8", "\r")
    # --- numéros écrits avec points, espaces (y compris insécables) et apostrophes de milliers ; un sous-compte « 6000.1 »
    rows = ["Numéro;Libellé", "1.000;Caisse", "1 020;Banque CHF", "1 100;Créances clients", "1'500;Machines et appareils", "2 000;Dettes fournisseurs", "2.800;Capital-actions",
            "3400;Honoraires", "6000;Loyer", "6000.1;Loyer place de parc", "6’510;Téléphone et internet", "8900;Impôts directs"]
    ecrire("numeros-points-espaces-apostrophes-sous-compte.csv", "\n".join(rows) + "\n", "utf-8")
    rows = ['Numéro;Libellé', '="1000";Caisse', "'1020;Banque CHF", '"1100";Créances clients', "3400;Honoraires"]
    ecrire("numeros-formule-texte-apostrophe-excel.csv", "\n".join(rows) + "\n", "utf-8")
    # --- sans ligne de titres
    ecrire("sans-titres-numero-libelle.csv", "\n".join(";".join((c[0], c[FR])) for c in COMPTES) + "\n", "cp1252")
    # --- équivalent PME indiqué + colonnes en plus
    rows = ["N°;Libellé;Classe;Type;TVA;PME", "40100;Loyer de la fiduciaire;4;Charge;;6000", "40200;Téléphone;4;Charge;;6510", "10200;Banque principale;1;Actif;;1020", "99999;Compte propre à la fiduciaire;9;Clôture;;"]
    ecrire("pme-colonne-equivalent-classe-type-tva.csv", "\n".join(rows) + "\n", "utf-8")
    # --- lignes vides au milieu, lignes de total, cellules vides en fin de ligne
    rows = ["Plan comptable;;;", "", "Numéro;Libellé;;", "1000;Caisse;;", ";;;", "1020;Banque CHF;;", "Total actifs;;;", "3400;Honoraires;;", ";;;"]
    ecrire("lignes-vides-totaux-colonnes-vides.csv", "\n".join(rows) + "\n", "utf-8")
    # --- libellé sur plusieurs lignes entre guillemets
    rows = ['Numéro;Libellé', '1000;Caisse', '1020;"Banque CHF\nCompte principal"', '3400;"Honoraires ""conseil"""']
    ecrire("libelle-sur-deux-lignes-entre-guillemets.csv", "\n".join(rows) + "\n", "utf-8")
    # --- plan à numéros de 5 chiffres avec groupes à 2, 3 et 4 chiffres
    rows = ["Konto;Bezeichnung", "10;Umlaufvermögen", "100;Flüssige Mittel", "10000;Kasse", "10200;Bank CHF", "11000;Forderungen", "34000;Honorare"]
    ecrire("numeros-cinq-chiffres-groupes-courts.csv", "\n".join(rows) + "\n", "utf-8")
    # --- export imprimé page par page : la ligne de titres revient au début de chaque page, avec un titre de page
    rows = ["Plan comptable — page 1;;", "N° compte;Désignation;Type"] + [";".join((c[0], c[FR], "Compte")) for c in COMPTES[:6]] + ["Plan comptable — page 2;;", "N° compte;Désignation;Type"] + [";".join((c[0], c[FR], "Compte")) for c in COMPTES[6:]]
    ecrire("abacus-fr-en-tete-repete-a-chaque-page.csv", "\n".join(rows) + "\n", "cp1252", "\r\n")
    # --- refus
    ecrire("rejet-classeur-excel.xlsx", "PK\x03\x04\x14\x00\x06\x00fictif, pas un vrai classeur", "latin-1")
    ecrire("rejet-document-pdf.pdf", "%PDF-1.4\n% fictif, pas un vrai document\n", "latin-1")
    ecrire("rejet-releve-bancaire-pas-un-plan.csv", "Date;Libellé;Débit;Crédit;Solde\n02.11.2026;Loyer fictif;1800.00;;4200.00\n05.11.2026;Honoraires fictifs;;3500.00;7700.00\n", "cp1252")
    ecrire("rejet-sans-colonne-libelle.csv", "Compte;Solde\n1020;100.00\n3400;-200.00\n", "utf-8")
    ecrire("rejet-un-numero-invalide-ligne-4.csv", "Numéro;Libellé\n1000;Caisse\n1020;Banque CHF\nABC;Compte douteux\n3400;Honoraires\n", "utf-8")
    ecrire("rejet-numero-en-double.csv", "Numéro;Libellé\n1000;Caisse\n1020;Banque CHF\n1000;Caisse bis\n", "utf-8")
    ecrire("rejet-deux-colonnes-numero.csv", "Numéro;N°;Libellé\n1000;1;Caisse\n", "utf-8")
    ecrire("rejet-libelle-vide.csv", "Numéro;Libellé\n1000;Caisse\n1020;\n", "utf-8")
    ecrire("rejet-guillemets-non-fermes.csv", 'Numéro;Libellé\n1000;"Caisse\n1020;Banque\n', "utf-8")
    ecrire("rejet-fichier-json.json", '{"comptes": [{"numero": "1000", "libelle": "Caisse"}]}\n', "utf-8")
    ecrire("rejet-fichier-camt-xml.xml", '<?xml version="1.0"?><Document><BkToCstmrStmt/></Document>\n', "utf-8")
    ecrire("rejet-texte-libre.txt", "Voici le plan comptable de la société.\nMerci de le vérifier.\n", "utf-8")


if __name__ == "__main__": tout()
