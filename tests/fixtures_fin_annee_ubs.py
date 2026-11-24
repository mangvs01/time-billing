"""Fichiers FICTIFS des variantes de l'export UBS (lot BFA-UBS-CSV) : société, noms, montants, références et IBAN inventés ; aucune donnée réelle.
Les variantes imitent ce que la documentation publique de l'e-banking UBS et du camt.053 suisse (SIX / ISO 20022) permet de rencontrer ; elles restent
« à confirmer sur un vrai relevé ». Les fichiers écrits dans tests/fixtures/ubs_fictifs/ sont produits par ce module :
    python -I tests/fixtures_fin_annee_ubs.py        (réécrit les fichiers ; un test vérifie qu'ils n'ont pas dérivé)
"""
import csv
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests import fixtures_fin_annee as fx  # noqa: E402

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "ubs_fictifs")

ETIQ = {
    "fr": dict(compte="Numéro de compte:", iban="IBAN:", du="Du:", au="Au:", ouv="Solde initial:", clo="Solde final:", eval="Evaluation en:", nb="Nombre de transactions dans cette période:",
               date_tr="Date de transaction", heure="Heure de transaction", date="Date de comptabilisation", valeur="Date de valeur", devise="Monnaie", debit="Débit",
               credit="Crédit", montant="Montant", sous="Sous-montant", solde="Solde", no="N° de transaction", pied="Notes de bas de page", ouv_ligne="Solde initial", clo_ligne="Solde final"),
    "en": dict(compte="Account number:", iban="IBAN:", du="From:", au="Until:", ouv="Opening balance:", clo="Closing balance:", eval="Valuation in:", nb="Number of transactions in this period:",
               date_tr="Trade date", heure="Trade time", date="Booking date", valeur="Value date", devise="Currency", debit="Debit", credit="Credit", montant="Amount",
               sous="Individual amount", solde="Balance", no="Transaction no.", pied="Footnotes", ouv_ligne="Opening balance", clo_ligne="Closing balance"),
    "de": dict(compte="Kontonummer:", iban="IBAN:", du="Von:", au="Bis:", ouv="Anfangssaldo:", clo="Schlusssaldo:", eval="Bewertet in:", nb="Anzahl Transaktionen in diesem Zeitraum:",
               date_tr="Abschlussdatum", heure="Abschlusszeit", date="Buchungsdatum", valeur="Valutadatum", devise="Währung", debit="Belastung", credit="Gutschrift", montant="Betrag",
               sous="Einzelbetrag", solde="Saldo", no="Transaktions-Nr.", pied="Fussnoten", ouv_ligne="Anfangssaldo", clo_ligne="Schlusssaldo"),
}


def somme(centimes, milliers=""):
    """Centimes signés -> texte « -12'500.00 » (point décimal, séparateur de milliers au choix : '', « ' », « ’ », « , »)."""
    v = abs(centimes)
    entier = "{:,}".format(v // 100).replace(",", milliers) if milliers else str(v // 100)
    return "%s%s.%02d" % ("-" if centimes < 0 else "", entier, v % 100)


def date_txt(iso, style):
    return iso if style == "iso" else "%s.%s.%s" % (iso[8:10], iso[5:7], iso[0:4])


def mouvements():
    """Les 6 mouvements comptabilisés d'octobre 2026, du plus ancien au plus récent : [(date ISO, centimes, libellé, solde après)]."""
    s, sortie = fx.OUVERTURE_OCTOBRE, []
    for e in fx.ecritures_octobre():
        if e["statut"] != "BOOK":
            continue
        s += e["montant"]
        sortie.append((e["date"], e["montant"], e["libelle"] or e["nom"], s))
    return sortie


def csv_variante(langue="fr", *, signe=False, sep=";", encodage="utf-8-sig", dates="iso", milliers="", soldes_entete=True, soldes_pied=False, lignes_solde=False,
                 libelle_multiligne=False, libelle_suite=False, mentions_pied=False, ordre_recent_d_abord=True, iban=fx.IBAN_ESPACES, retour_ligne="\r\n"):
    """Un export UBS fictif. signe=True : une seule colonne de montant signée (au lieu de Débit / Crédit)."""
    e = ETIQ[langue]
    mv = mouvements()
    sortie = io.StringIO()
    w = csv.writer(sortie, delimiter=sep, lineterminator=retour_ligne)
    w.writerow([e["compte"], "0230 00777771.M1"])
    w.writerow([e["iban"], iban])
    w.writerow([e["du"], date_txt("2026-10-01", dates)])
    w.writerow([e["au"], date_txt("2026-10-31", dates)])
    if soldes_entete:
        w.writerow([e["ouv"], somme(fx.OUVERTURE_OCTOBRE, milliers)])
        w.writerow([e["clo"], somme(mv[-1][3], milliers)])
    w.writerow([e["eval"], "CHF"])
    w.writerow([e["nb"], len(mv)])
    w.writerow([])
    titres = [e["date_tr"], e["heure"], e["date"], e["valeur"], e["devise"]] + ([e["montant"]] if signe else [e["debit"], e["credit"]]) + [e["sous"], e["solde"], e["no"], "Description1", "Description2", "Description3"]
    titres = [t.replace("Description", {"fr": "Description", "en": "Description", "de": "Beschreibung"}[langue]) for t in titres]
    w.writerow(titres + [e["pied"], ""])
    lignes = []

    def ligne(date, centimes, solde, d1="", d2="", d3="", numero=""):
        d = date_txt(date, dates)
        if centimes is None:
            montants = [""] if signe else ["", ""]
        elif signe:
            montants = [somme(centimes, milliers)]
        else:
            montants = [somme(centimes, milliers) if centimes < 0 else "", somme(centimes, milliers) if centimes > 0 else ""]
        return [d, "", d, d, "CHF"] + montants + ["", somme(solde, milliers) if solde is not None else "", numero, d1, d2, d3, "", ""]

    if lignes_solde:
        lignes.append(ligne("2026-10-01", None, fx.OUVERTURE_OCTOBRE, e["ouv_ligne"]))
    for i, (date, c, lib, solde) in enumerate(mv):
        d2 = ""
        if libelle_multiligne and i == 1:
            d2 = "suite du libellé\nsur une deuxième ligne"          # cellule entre guillemets contenant un retour à la ligne
        lignes.append(ligne(date, c, solde, lib, d2, "", "FICT-%04d" % (i + 1)))
        if libelle_suite and i == 1:
            lignes.append(_suite(signe, "reste du libellé sur la ligne d'après"))
    if lignes_solde:
        lignes.append(ligne("2026-10-31", None, mv[-1][3], e["clo_ligne"]))
    if ordre_recent_d_abord:
        lignes = _inverser(lignes, lignes_solde, libelle_suite)
    for l in lignes:
        w.writerow(l)
    if soldes_pied:
        w.writerow([])
        w.writerow([e["ouv"], somme(fx.OUVERTURE_OCTOBRE, milliers)])
        w.writerow([e["clo"], somme(mv[-1][3], milliers)])
    if mentions_pied:
        w.writerow([e["nb"], len(mv)])
        w.writerow(["Document établi automatiquement, sans valeur contractuelle (texte fictif)."])
    return sortie.getvalue().encode(encodage)


def _suite(signe, texte):
    """Ligne de suite d'un libellé : tout vide sauf Description2."""
    largeur = 5 + (1 if signe else 2) + 3 + 3 + 2          # dates/heure/devise + montants + sous/solde/n° + descriptions + 2 cellules finales
    l = [""] * largeur
    l[5 + (1 if signe else 2) + 3 + 1] = texte
    return l


def _inverser(lignes, lignes_solde, libelle_suite):
    """Du plus récent au plus ancien, en gardant chaque ligne de suite juste après sa ligne mère."""
    blocs, courant = [], []
    for l in lignes:
        if l[0] == "" and libelle_suite and courant:
            courant.append(l)
        else:
            if courant:
                blocs.append(courant)
            courant = [l]
    blocs.append(courant)
    return [l for b in blocs[::-1] for l in b]


# ------------------------------------------------------------------ camt.053
def camt_deux_comptes():
    """Un seul fichier, deux comptes (le compte UBS attendu et un autre compte de la même société), chacun avec son relevé."""
    a = fx.stmt([e for e in fx.ecritures_octobre() if e["statut"] == "BOOK"], fx.OUVERTURE_OCTOBRE, "2026-10-01", "2026-10-31", identifiant="A")
    b = fx.stmt([fx.ecriture("2026-10-08", -777700, libelle="Virement fictif autre compte", nom="Fournisseur Imaginaire SA")], 900000, "2026-10-01", "2026-10-31", iban=fx.IBAN_AUTRE, identifiant="B")
    return fx.camt(a, b)


def camt_releves_journaliers():
    """Un relevé par jour (pratique des exports quotidiens), clôture de la veille = ouverture du lendemain, deux comptes entrelacés."""
    e = [x for x in fx.ecritures_octobre() if x["statut"] == "BOOK"]
    o, jours, autre = fx.OUVERTURE_OCTOBRE, [], 500000
    for i, date in enumerate(("2026-10-02", "2026-10-05", "2026-10-12", "2026-10-20", "2026-10-31")):
        du_jour = [x for x in e if x["date"] == date]
        jours.append(fx.stmt(du_jour, o, date, date, identifiant="J%d" % i))
        o += sum(x["montant"] for x in du_jour)
        jours.append(fx.stmt([fx.ecriture(date, -100 * (i + 1), libelle="Frais fictifs autre compte")], autre, date, date, iban=fx.IBAN_AUTRE, identifiant="K%d" % i))
        autre -= 100 * (i + 1)
    return fx.camt(*jours)


def camt_v08_bom():
    """camt.053.001.08 : statut <Sts><Cd>BOOK</Cd></Sts>, précédé d'un BOM UTF-8."""
    x = fx.camt_octobre().decode("utf-8").replace("camt.053.001.04", "camt.053.001.08")
    x = x.replace("<Sts>BOOK</Sts>", "<Sts><Cd>BOOK</Cd></Sts>").replace("<Sts>PDNG</Sts>", "<Sts><Cd>PDNG</Cd></Sts>")
    return b"\xef\xbb\xbf" + x.encode("utf-8")


def camt_latin1():
    """Même relevé déclaré en ISO-8859-1 (encodage du fichier = encodage déclaré)."""
    x = fx.camt_octobre().decode("utf-8").replace('encoding="UTF-8"', 'encoding="ISO-8859-1"')
    return x.encode("latin-1")


# ------------------------------------------------------------------ catalogue : nom du fichier -> octets
def catalogue():
    c = {
        "csv-fr-debit-credit-utf8-bom.csv": csv_variante("fr"),
        "csv-en-debit-credit.csv": csv_variante("en"),
        "csv-de-debit-credit.csv": csv_variante("de"),
        "csv-fr-montant-signe.csv": csv_variante("fr", signe=True),
        "csv-en-montant-signe.csv": csv_variante("en", signe=True),
        "csv-de-montant-signe.csv": csv_variante("de", signe=True),
        "csv-fr-virgule-guillemets.csv": csv_variante("fr", sep=",", milliers=","),
        "csv-fr-virgule-montant-signe.csv": csv_variante("fr", sep=",", signe=True, milliers="'"),
        "csv-fr-windows1252.csv": csv_variante("fr", encodage="cp1252"),
        "csv-fr-dates-jj-mm-aaaa.csv": csv_variante("fr", dates="suisse"),
        "csv-fr-milliers-apostrophe.csv": csv_variante("fr", milliers="'"),
        "csv-fr-milliers-apostrophe-typographique.csv": csv_variante("fr", milliers="’"),
        "csv-fr-ancien-vers-recent.csv": csv_variante("fr", ordre_recent_d_abord=False),
        "csv-fr-soldes-en-pied.csv": csv_variante("fr", soldes_entete=False, soldes_pied=True, mentions_pied=True),
        "csv-fr-lignes-de-solde-dans-le-tableau.csv": csv_variante("fr", soldes_entete=False, lignes_solde=True),
        "csv-fr-libelle-sur-plusieurs-lignes-guillemets.csv": csv_variante("fr", libelle_multiligne=True),
        "csv-fr-libelle-suite-ligne-suivante.csv": csv_variante("fr", libelle_suite=True),
        "csv-fr-fins-de-ligne-unix.csv": csv_variante("fr", retour_ligne="\n"),
        "camt053-deux-comptes.xml": camt_deux_comptes(),
        "camt053-releves-journaliers-deux-comptes.xml": camt_releves_journaliers(),
        "camt053-v08-bom-utf8.xml": camt_v08_bom(),
        "camt053-iso-8859-1.xml": camt_latin1(),
    }
    # fichiers volontairement inutilisables (rejets)
    c["rejet-csv-decimale-virgule.csv"] = csv_variante("fr").replace(b"-1800.00", b"-1800,00")
    c["rejet-csv-virgule-non-guillemetee.csv"] = csv_variante("fr", sep=",", milliers=",").replace(b'"12,500.00"', b"12,500.00")
    c["rejet-csv-colonnes-inconnues.csv"] = "Datum;Text;Betrag EUR\r\n01.10.2026;Kaffee fiktiv;-4,90\r\n".encode("cp1252")
    c["rejet-utf16.csv"] = csv_variante("fr", encodage="utf-16")
    c["rejet-tableur.xlsx"] = b"PK\x03\x04" + b"\x00" * 64 + b"[Content_Types].xml"
    return c


def ecrire(dossier=DOSSIER):
    os.makedirs(dossier, exist_ok=True)
    for nom, octets in catalogue().items():
        with open(os.path.join(dossier, nom), "wb") as f:
            f.write(octets)
    return sorted(catalogue())


if __name__ == "__main__":
    for n in ecrire():
        print(n)
