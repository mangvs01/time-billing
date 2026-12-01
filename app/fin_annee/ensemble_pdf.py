"""« Fin d'année en une page » (BFA-PDF) : un PDF A4 d'une seule page qui reprend EXACTEMENT les chiffres de la vue d'ensemble (bénéfice prévisionnel, impôt estimé, trésorerie au point bas), trois actions
conseillées tirées des écrans et la date de calcul. FONCTION PURE : elle lit le dict déjà construit par ensemble.resume (aucun calcul nouveau, aucune lecture de base) et dessine avec le même moteur PDF que les
factures (app.pdf_layout : ReportLab, polices libres embarquées). Estimation, jamais une taxation : le mot est sur la page. Aucune donnée n'est écrite ni conservée."""
from datetime import date

from app import billing_rules as rules
from app import pdf_layout as pl
from app.fin_annee.ensemble import MANQUANT

NOIR, GRIS, ROUGE, FOND, TRAIT = pl.black, pl.GREY, pl.RED, pl.TOTAL_BAND, pl.GRID
GAUCHE, DROITE = 56, pl.W - 56
LARGEUR = DROITE - GAUCHE
MAX_ACTIONS = 3
BANDEAU = ("Estimation : projection du bénéfice et de l'impôt, pas une taxation ni la comptabilité officielle. "
           "La comptabilité et la déclaration restent celles de la fiduciaire. Ce n'est pas un conseil fiscal.")


def chf(centimes):
    """Même écriture que l'écran (filtres « centimes » puis « chf »)."""
    if centimes is None: return None
    s = "%s%d.%02d" % ("-" if centimes < 0 else "", abs(centimes) // 100, abs(centimes) % 100)
    return rules.fr_chf(s)


def jour(iso):
    return date.fromisoformat(iso).strftime("%d.%m.%Y")


def actions(r):
    """Trois actions au plus, dans l'ordre d'urgence, formulées comme sur les écrans (Vue d'ensemble, Impôt, Trésorerie, Paiements). Chaque action = (phrase, écran où la faire)."""
    out = []; annee = r["annee"]

    def ajouter(texte, ecran):
        if texte not in [t for t, _ in out]: out.append((texte, ecran))
    for a in r["alertes"]:
        if a["niveau"] == "bloquant": ajouter(a["texte"], "Vue d'ensemble")
    if r["impot"] is None:
        ajouter("Obtenir les taux de Genève (avis de taxation, fiduciaire, ou estimation d'après les comptes de l'an dernier) : sans eux, l'impôt reste « à calculer ».", "Impôt")
    p = r["paiements"]
    if p["non_rapproches"]:
        qui = "le paiement reçu" if p["non_rapproches"] == 1 else "les %d paiements reçus" % p["non_rapproches"]
        ajouter("Rapprocher %s (%s) d'une facture : tant que ce n'est pas fait, les chiffres peuvent compter deux fois cet argent." % (qui, chf(p["montant"])), "Paiements et factures")
    t = r["tres"]
    if t is None:
        ajouter("Importer le dernier relevé UBS : sans lui, aucune prévision de trésorerie n'est faite.", "Relevés UBS")
    elif t["niveau_prudent"] == "negatif":
        ajouter("Prévoir l'argent nécessaire : dans le scénario prudent, le compte passerait sous zéro le %s (%s)." % (jour(t["bas_prudent"]["date"]), chf(t["bas_prudent"]["solde"])), "Trésorerie")
    elif t["niveau_prudent"] == "sous_marge":
        ajouter("Surveiller le compte : dans le scénario prudent, il reste sous la marge de sécurité (%s) autour du %s." % (chf(t["marge"]), jour(t["bas_prudent"]["date"])), "Trésorerie")
    if r["credit"]:
        ajouter("Ne pas compter comme acquis le crédit d'impôt de %s (acomptes supérieurs à l'impôt estimé) avant l'avis de taxation." % chf(r["credit"]), "Impôt")
    for a in r["alertes"]:
        if a["niveau"] != "bloquant" and not (a["texte"] == MANQUANT and r["impot"] is None): ajouter(a["texte"], "Vue d'ensemble")      # déjà dit par « Saisir le taux… »
    ajouter("Faire relire ces chiffres par la fiduciaire avant toute décision (impôt, acompte, versement).", "Grand livre")
    if r["bascule"]:
        ajouter("Importer le relevé UBS le plus récent avant de décider : les chiffres sont réels jusqu'au %s, prévus ensuite." % jour(r["bascule"]), "Relevés UBS")
    ajouter("Essayer une idée avant le 31.12 (rachat de caisse de pension, 3e pilier A, salaire ou dividende, report d'une facture) : rien n'est écrit dans votre comptabilité.", "Et si ?")
    return out[:MAX_ACTIONS]


def _bloc(d, top, titre, valeur, lignes, hauteur=84, estime=False, rouge=False):
    d.bar(GAUCHE, DROITE, top, top + hauteur, FOND)
    d.text(GAUCHE + 12, top + 18, titre, size=10, font=pl.SHEET_BOLD, color=GRIS)
    if estime: d.text(DROITE - 12, top + 18, "ESTIMATION", size=9, font=pl.SHEET_BOLD, color=ROUGE, align="right")
    d.text(GAUCHE + 12, top + 46, valeur, size=22, font=pl.SHEET_BOLD, color=ROUGE if rouge else NOIR)
    y = top + 62
    for l in lignes:
        d.text(GAUCHE + 12, y, l, size=8.5, font=pl.SHEET, color=GRIS); y += 12
    return top + hauteur + 12


def _paragraphe(d, top, texte, largeur, taille, police=pl.SHEET, couleur=NOIR, x=GAUCHE, pas=None):
    pas = pas or taille * 1.35
    for l in pl.wrap_text(texte, largeur, taille, police):
        d.text(x, top, l, size=taille, font=police, color=couleur); top += pas
    return top


def pdf(r, date_calcul):
    """r : dict de ensemble.resume ; date_calcul : 'AAAA-MM-JJ' (le jour du calcul). -> octets du PDF (une page)."""
    d = pl.Doc(placeholders=False); annee = r["annee"]
    d.text(GAUCHE, 70, "Fin d'année %d en une page" % annee, size=20, font=pl.SHEET_BOLD)
    d.text(GAUCHE, 88, "Où en est la société, et combien d'impôt prévoir", size=11, font=pl.SHEET, color=GRIS)
    d.bar(GAUCHE, DROITE, 96, 97, NOIR)
    top = _paragraphe(d, 114, BANDEAU, LARGEUR, 8.5, pl.SHEET_BOLD, ROUGE) + 6
    av = r["avant"]
    top = _bloc(d, top, "Bénéfice prévisionnel avant impôt au 31.12.%d" % annee, chf(av["total"]),
                ["Réel %s + Prévu %s" % (chf(av["reel"]), chf(av["prevu"])),
                 ("Réel jusqu'au %s (dernier relevé UBS importé), prévu ensuite." % jour(r["bascule"])) if r["bascule"] else "Aucun relevé UBS pour %d : rien n'est réel côté banque." % annee])
    if r["impot"] is not None:
        l = ["fédéral + Genève + capital ; bénéfice après impôt estimé : %s" % chf(r["apres"]), "Réserve à mettre de côté : %s (impôt estimé − acomptes déjà versés : %s)" % (chf(r["reste"]), chf(r["acomptes"]))]
    else:
        l = ["Il manque une valeur à saisir (taux de Genève, capital propre) : le chiffre reste « à calculer »."]
    top = _bloc(d, top, "Impôt estimé de l'exercice %d" % annee, chf(r["impot"]) if r["impot"] is not None else "à calculer", l, estime=True)
    t = r["tres"]
    if t:
        b = t["bas_prudent"]; marque = {"negatif": "Attention : le compte passerait sous zéro.", "sous_marge": "Le compte reste positif mais sous la marge de sécurité (%s)." % chf(t["marge"])}.get(t["niveau_prudent"], "Au-dessus de la marge de sécurité (%s)." % chf(t["marge"]))
        top = _bloc(d, top, "Trésorerie au point bas (scénario prudent) : le %s" % jour(b["date"]), chf(b["solde"]),
                    ["%s Compte UBS au %s (dernier relevé) : %s" % (marque, jour(t["depart"]), chf(t["solde_depart"])), "Prévision jusqu'au %s ; l'impôt n'y est compté que si ses échéances sont saisies." % jour(t["fin"])], rouge=t["niveau_prudent"] == "negatif")
    else:
        top = _bloc(d, top, "Trésorerie au point bas", "à calculer", ["Aucun relevé UBS (avec son solde de clôture) n'est importé : aucune prévision n'est faite."])
    d.text(GAUCHE, top + 8, "Trois actions conseillées", size=12, font=pl.SHEET_BOLD); top += 26
    for k, (texte, ecran) in enumerate(actions(r), 1):
        d.text(GAUCHE, top, "%d." % k, size=10.5, font=pl.SHEET_BOLD)
        fin = _paragraphe(d, top, texte, LARGEUR - 20, 10.5, x=GAUCHE + 18, pas=14)
        d.text(GAUCHE + 18, fin, "Voir l'écran « %s »" % ecran, size=8.5, font=pl.SHEET, color=GRIS); top = fin + 20
    d.bar(GAUCHE, DROITE, pl.H - 62, pl.H - 61.5, TRAIT)
    d.text(GAUCHE, pl.H - 48, "Calculé le %s à partir des écrans Vue d'ensemble, Impôt et Trésorerie de Time Billing. Estimation à faire relire par la fiduciaire." % jour(date_calcul), size=8, font=pl.SHEET, color=GRIS)
    return d.finish()
