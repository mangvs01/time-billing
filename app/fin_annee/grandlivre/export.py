"""Export Excel (.xlsx) du grand livre prévisionnel, pour la fiduciaire (BFA-FIDU). Construit en mémoire (rien n'est écrit sur le disque) avec openpyxl (déjà une dépendance de l'application).
Feuilles : Lisez-moi (français simple : contenu, état du dossier, ce qu'on demande à la fiduciaire de confirmer), Compte de résultat, Bilan, Balance (avant et après les écritures de clôture estimées),
Soldes d'ouverture, Grand livre, Écritures (avec la pièce de chaque écriture réelle), Impôt (estimation), Plan comptable (numéros de la fiduciaire s'ils sont importés).
Chaque feuille porte la mention « Réel » ou « Prévu ». Montants : nombres (CHF, 2 décimales), jamais du texte. Le numéro de compte de la fiduciaire est toujours la dernière colonne des feuilles qui portent des comptes. Les textes qui viennent des relevés (libellés, noms) sont neutralisés
contre l'injection de formule : un texte qui commencerait par = + - @ est précédé d'une apostrophe."""
from decimal import Decimal
import gc
import io
import re
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

from ..impot import service as imp
from . import moteur as mo

AVERTISSEMENT = "Projection : estimation, pas une comptabilité officielle ni une taxation. Les comptes annuels restent ceux de la fiduciaire. Numérotation des comptes indicative, à confirmer."
STATUT = {mo.REEL: "Réel", mo.PREVU: "Prévu"}
SOURCE = {"releve": "Relevé UBS", "facture": "Facture émise", "avoir": "Avoir émis", "facture_historique": "Facture historique", "travaux_en_cours": "Travaux en cours",
          "carnet": "Carnet de commandes", "encaissement_prevu": "Encaissement attendu", "recurrence": "Récurrence détectée", "echeance": "Échéance saisie",
          "impot": "Impôt estimé (page Impôt)"}
FORMAT = '#,##0.00;[Red]-#,##0.00'


_CONTROLES = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def txt(v):
    """Texte sûr pour une cellule : jamais interprété comme une formule."""
    v = "" if v is None else _CONTROLES.sub(" ", str(v))          # un caractère de contrôle (octet 1…31) fait refuser la cellule par openpyxl : remplacé par une espace
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def chf(centimes):
    return None if centimes is None else centimes / 100


def _en_tete(ws, titres, ligne):
    for i, t in enumerate(titres, 1):
        c = ws.cell(ligne, i, t); c.font = Font(bold=True); c.fill = PatternFill("solid", fgColor="DDE6F3"); c.alignment = Alignment(wrap_text=True, vertical="top")


def _largeurs(ws, largeurs):
    for i, w in enumerate(largeurs, 1): ws.column_dimensions[get_column_letter(i)].width = w



CLOTURE = ("travaux_en_cours", "impot")          # écritures de clôture ESTIMÉES (datées du 31.12) : variation des travaux en cours, impôt estimé
RUBRIQUES_IMPOT = (imp.CHARGE_IMPOT, imp.IMPOTS_COURUS)
PIECE_PREVUE = "Aucune : projection, pas une pièce"
ESTIM = " — impôt estimé (voir la feuille Impôt)"


def _jj(iso): return "%s.%s.%s" % (iso[8:10], iso[5:7], iso[:4]) if iso else ""


def _fid(g, numero): return (g["plan_rows"].get(numero, {}).get("numero_fiduciaire") or "")


def _avis(ws, texte): ws["A2"] = texte; ws["A2"].font = Font(italic=True, color="7A3E00")


def _gras(ws, r, c, v, fmt=True):
    cell = ws.cell(r, c, v); cell.font = Font(bold=True)
    if fmt and not isinstance(v, str): cell.number_format = FORMAT
    return cell


def _ouverture_dc(numero, montant_net):
    """(débit, crédit) en centimes d'un solde d'ouverture exprimé en net débit."""
    return (montant_net, 0) if montant_net >= 0 else (0, -montant_net)


def balance(g):
    """Balance de vérification par compte, en centimes : [{numero, libelle, ouverture, reel, prevu, cloture, avant, apres}] (net débit : positif = débit, négatif = crédit).
    avant = ouverture + réel + prévu hors clôture ; apres = avant + écritures de clôture estimées (variation des travaux en cours, impôt estimé)."""
    out = []
    for k in g["grand_livre"]:
        reel = sum(l["debit"] - l["credit"] for l in k["lignes"] if l["statut"] == mo.REEL)
        prevu = sum(l["debit"] - l["credit"] for l in k["lignes"] if l["statut"] == mo.PREVU and l["source"] not in CLOTURE)
        cloture = sum(l["debit"] - l["credit"] for l in k["lignes"] if l["source"] in CLOTURE)
        avant = k["ouverture"] + reel + prevu
        out.append(dict(numero=k["numero"], libelle=k["libelle"], ouverture=k["ouverture"], reel=reel, prevu=prevu, cloture=cloture, avant=avant, apres=avant + cloture,
                        reel_debit=sum(l["debit"] for l in k["lignes"] if l["statut"] == mo.REEL), reel_credit=sum(l["credit"] for l in k["lignes"] if l["statut"] == mo.REEL),
                        prevu_debit=sum(l["debit"] for l in k["lignes"] if l["statut"] == mo.PREVU and l["source"] not in CLOTURE), prevu_credit=sum(l["credit"] for l in k["lignes"] if l["statut"] == mo.PREVU and l["source"] not in CLOTURE)))
    return out


def _plan_fiduciaire(g):
    """-> (importe, nb_utilises, nb_rattaches) : le plan de la fiduciaire est « importé » dès qu'un compte porte un numéro fiduciaire."""
    importe = any(r.get("numero_fiduciaire") for r in g["plan_rows"].values())
    utilises = [k["numero"] for k in g["grand_livre"]]
    return importe, len(utilises), sum(1 for n in utilises if _fid(g, n))


def _lisez_moi(wb, g):
    ws = wb.active; ws.title = "Lisez-moi"
    importe, nb_util, nb_ratt = _plan_fiduciaire(g); e = g["etats"]; b = e["bilan"]; i = g["impot"]
    lignes = [("t", "Fin d'année %d — dossier pour la fiduciaire" % g["annee"], ""),
              ("", "Établi le", _jj(g["aujourd_hui"]) + ", à partir de l'application Time Billing : relevés UBS importés, factures émises et saisies du propriétaire."),
              ("", "", ""),
              ("h", "À savoir avant de lire", ""),
              ("", "Attention", AVERTISSEMENT),
              ("", "Période", ("Réel jusqu'au %s (dernier relevé UBS importé), prévu ensuite jusqu'au 31.12.%d." % (_jj(g["bascule"]), g["annee"])) if g["bascule"] else "Aucun relevé importé pour cet exercice : tout est prévu."),
              ("", "Réel et Prévu", "Réel = ce qui s'est vraiment passé : un mouvement du relevé UBS, une facture émise, un solde d'ouverture saisi. Prévu = une projection de l'application : encaissements attendus, mandats encore à facturer, travaux en cours, charges qui reviennent, impôt estimé. Un chiffre « Prévu » n'est jamais une pièce comptable."),
              ("", "Montants", "En francs suisses (CHF). Écritures et grand livre : le débit est à gauche, le crédit à droite. Compte de résultat : produits positifs, charges négatives. Balance : un solde est soit débiteur, soit créditeur."),
              ("", "Mots utilisés", "Débit / crédit : les deux côtés d'une écriture. Partie double : chaque écriture a un débit et un crédit de même montant, donc le total des débits est toujours égal au total des crédits. Écritures de clôture : écritures datées du 31.12 qui sont des estimations (travaux en cours, impôt estimé)."),
              ("", "", ""),
              ("h", "Les feuilles de ce fichier", ""),
              ("", "Compte de résultat", "Produits et charges de l'exercice, par compte : Réel, Prévu et total au 31.12."),
              ("", "Bilan", "Actif et passif au 31.12 (ouverture + réel + prévu). Affiché seulement si les soldes d'ouverture sont saisis et équilibrés."),
              ("", "Balance", "Tous les comptes : solde d'ouverture, mouvements réels, mouvements prévus, solde AVANT clôture, écritures de clôture estimées, solde APRÈS clôture."),
              ("", "Soldes d'ouverture", "Le bilan au 1er janvier tel que saisi par le propriétaire d'après les comptes annuels de l'an dernier."),
              ("", "Grand livre", "Chaque compte avec ses lignes datées, leur statut (Réel / Prévu), leur origine et leur pièce."),
              ("", "Écritures", "Le journal : chaque écriture avec sa date, son texte, sa pièce (facture, avoir, mouvement du relevé UBS) et ses deux côtés."),
              ("", "Impôt (estimation)", "Le calcul d'impôt estimé : ESTIMATION, ni taxation ni conseil fiscal."),
              ("", "Plan comptable", "Les comptes utilisés, avec le numéro de la fiduciaire quand il est connu."),
              ("", "", ""),
              ("h", "Où en est le dossier", ""),
              ("", "Soldes d'ouverture", ("saisis pour %d compte%s, équilibrés (actif = passif)." % (len(g["ouverture"]), "s" if len(g["ouverture"]) > 1 else "")) if b["affiche"] else
                                         ("PAS SAISIS : sans eux, ni le bilan ni la balance ne sont complets. À demander à la fiduciaire (bilan de clôture de l'an dernier)." if b["motif"] == "ouverture_absente" else
                                          "saisis mais NON équilibrés (écart %s CHF) : à corriger avant d'utiliser le bilan." % _chf(b["ouverture_ecart"]))),
              ("", "Plan de la fiduciaire", ("importé : %d des %d comptes utilisés portent un numéro de la fiduciaire. Les autres sont signalés « à rattacher » dans la feuille Plan comptable." % (nb_ratt, nb_util)) if importe else
                                            "PAS ENCORE IMPORTÉ : les numéros de compte de ce fichier sont ceux du plan de départ de l'application, à titre indicatif, pas ceux de la fiduciaire."),
              ("", "Mouvements UBS", ("%d mouvement%s pas encore classé%s, placé%s au compte d'attente 1099 : à classer avant l'envoi." % (g["nb_non_classes"], "s" if g["nb_non_classes"] > 1 else "", "s" if g["nb_non_classes"] > 1 else "", "s" if g["nb_non_classes"] > 1 else "")) if g["nb_non_classes"] else "Tous les mouvements UBS de l'exercice sont classés."),
              ("", "Impôt", ("estimé à %s CHF (estimation) : voir la feuille Impôt (estimation)." % _chf(i["calcul"]["impot_total"])) if i.get("calculable") else "NON CALCULÉ : il manque un taux de Genève ou le capital propre (le programme n'invente jamais un taux ; l'écran Impôt explique où les trouver). Aucun impôt n'est compté dans ce fichier."),
              ("", "", ""),
              ("h", "Contrôles faits par l'application", "")]
    lignes += [("", "", ("OK — " if x["niveau"] == "ok" else "Info — " if x["niveau"] == "info" else "Attention — " if x["niveau"] == "alerte" else "BLOQUANT — ") + x["texte"]) for x in g["controles"]]
    # BILL-ALERTES-QUITTANCER : une alerte que le propriétaire a marquée « vue » reste dans le fichier de la fiduciaire, dite comme telle
    lignes += [("", "", "Attention (marquée « vue » le %s) — %s" % (x["vu_le"], x["texte"])) for x in g.get("alertes_vues", [])]
    lignes += [("", "", ""), ("h", "Ce que nous vous demandons de confirmer", ""),
               ("", "1", "Plan de comptes : les comptes de la feuille Plan comptable correspondent-ils au vôtre ? Quels numéros faut-il pour ceux qui n'en ont pas ?"),
               ("", "2", "Soldes d'ouverture : ceux de la feuille Soldes d'ouverture sont-ils bien ceux de vos comptes annuels de l'an dernier ?"),
               ("", "3", "Classement : les mouvements UBS sont-ils au bon compte (feuille Grand livre) ? Que faire du compte d'attente 1099 ?"),
               ("", "4", "Travaux en cours et débiteurs : méthode de valorisation des heures non facturées (ici au coût, 0 par défaut) et traitement des factures historiques."),
               ("", "5", "Impôt : règles, taux et déductions de l'estimation (données fiscales « à vérifier », jamais relues par une fiduciaire à ce jour)."),
               ("", "6", "TVA : la société n'est pas assujettie ; confirmez que cela reste exact au vu du chiffre d'affaires de l'exercice.")]
    for r, (kind, a, c) in enumerate(lignes, 1):
        x = ws.cell(r, 1, txt(a)); y = ws.cell(r, 2, txt(c))
        if kind == "t": x.font = Font(bold=True, size=14); ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        elif kind == "h": x.font = Font(bold=True, size=12); x.fill = PatternFill("solid", fgColor="DDE6F3"); y.fill = PatternFill("solid", fgColor="DDE6F3"); ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        else: x.font = Font(bold=True)
    _largeurs(ws, [26, 130])
    for row in ws.iter_rows():
        for c in row: c.alignment = Alignment(wrap_text=True, vertical="top")


def _chf(n): return "%s%s.%02d" % ("-" if n < 0 else "", "{:,}".format(abs(n) // 100).replace(",", "’"), abs(n) % 100)


def classeur(g):
    """g : résultat de service.construire(). -> octets du fichier .xlsx.
    BFA-PERF : le ramasse-miettes cyclique est suspendu pendant la construction (60 000 cellules = des centaines de milliers d'objets neufs qui déclenchent des passes complètes sur tout le tas du serveur : +50 % de temps) ; rétabli aussitôt, même en cas d'erreur."""
    actif = gc.isenabled(); gc.disable()
    try: return _classeur(g)
    finally:
        if actif: gc.enable()


def _classeur(g):
    wb = Workbook(); _lisez_moi(wb, g)
    e = g["etats"]; res = e["resultat"]; reinj = g["impot"]["reinjecte"]
    avis = "Projection au %s : estimation, pas une comptabilité officielle. « Réel » = relevés UBS, factures émises, soldes d'ouverture saisis ; « Prévu » = projection." % _jj(g["aujourd_hui"])

    ws = wb.create_sheet("Compte de résultat")
    ws["A1"] = "Compte de résultat prévisionnel %d (%s) — CHF" % (g["annee"], "après impôt estimé" if reinj else "avant impôt sur le bénéfice"); ws["A1"].font = Font(bold=True); _avis(ws, avis)
    _en_tete(ws, ["Compte", "Libellé", "Réel", "Prévu", "Total au 31.12 (prévu)", "N° fiduciaire"], 3); r = 4
    for grp in res["groupes"]:
        if not grp["lignes"]: continue
        ws.cell(r, 2, txt(grp["titre"])).font = Font(bold=True); r += 1
        for l in grp["lignes"]:
            ws.cell(r, 1, txt(l["numero"])); ws.cell(r, 2, txt(l["libelle"] + (ESTIM if reinj and l["numero"] in RUBRIQUES_IMPOT else "")))
            for col, k in ((3, "reel"), (4, "prevu"), (5, "total")): ws.cell(r, col, chf(l[k])).number_format = FORMAT
            ws.cell(r, 6, txt(_fid(g, l["numero"]))); r += 1
    if reinj:
        ws.cell(r, 2, "Résultat avant impôt sur le bénéfice").font = Font(bold=True)
        for col, k in ((3, mo.REEL), (4, mo.PREVU), (5, "total")): c = ws.cell(r, col, chf(g["impot"]["avant"][k])); c.number_format = FORMAT; c.font = Font(bold=True)
        r += 1
    ws.cell(r, 2, "Résultat après impôt estimé" if reinj else "Résultat avant impôt sur le bénéfice").font = Font(bold=True)
    for col, k in ((3, mo.REEL), (4, mo.PREVU), (5, "total")): c = ws.cell(r, col, chf(res["total"][k])); c.number_format = FORMAT; c.font = Font(bold=True)
    ws.cell(r + 2, 2, "Produits : positifs ; charges : négatives (crédit − débit).")
    if reinj: ws.cell(r + 3, 2, "L'impôt sur le bénéfice est une ESTIMATION (feuille Impôt) : il n'est pas une charge comptabilisée.")
    _largeurs(ws, [10, 70, 16, 16, 22, 16])

    ws = wb.create_sheet("Bilan"); b = e["bilan"]
    ws["A1"] = "Bilan prévisionnel au 31.12.%d — CHF" % g["annee"]; ws["A1"].font = Font(bold=True); _avis(ws, avis)
    if not b["affiche"]:
        ws["A3"] = "Bilan non affiché : " + ("les soldes d'ouverture ne sont pas saisis." if b["motif"] == "ouverture_absente" else "les soldes d'ouverture ne sont pas équilibrés.")
    else:
        r = 3
        for titre, cote in (("ACTIF", "actif"), ("PASSIF", "passif")):
            ws.cell(r, 1, titre).font = Font(bold=True); r += 1
            _en_tete(ws, ["Compte", "Libellé", "Réel (ouverture + réel)", "Prévu", "Au 31.12 (prévu)", "N° fiduciaire"], r); r += 1
            for l in b[cote]:
                ws.cell(r, 1, txt(l["numero"])); ws.cell(r, 2, txt(l["libelle"] + (ESTIM if reinj and l["numero"] in RUBRIQUES_IMPOT else "")))
                for col, k in ((3, "reel"), (4, "prevu"), (5, "total")): ws.cell(r, col, chf(l[k])).number_format = FORMAT
                ws.cell(r, 6, txt(_fid(g, l["numero"]))); r += 1
            ws.cell(r, 2, "Total " + cote).font = Font(bold=True)
            for col, k in ((3, "reel"), (4, "prevu"), (5, "total")): c = ws.cell(r, col, chf(b["total_" + cote][k])); c.number_format = FORMAT; c.font = Font(bold=True)
            r += 2
        ws.cell(r, 2, "Contrôle actif = passif : " + ("OK" if b["equilibre"] else "ÉCART — ne pas utiliser"))
    _largeurs(ws, [10, 70, 24, 16, 20, 16])

    # --- balance : avant et après les écritures de clôture estimées
    ws = wb.create_sheet("Balance"); bal = balance(g)
    ws["A1"] = "Balance de vérification au 31.12.%d — CHF (avant et après les écritures de clôture estimées)" % g["annee"]; ws["A1"].font = Font(bold=True)
    _avis(ws, avis + " Écritures de clôture estimées : variation des travaux en cours, impôt estimé.")
    _en_tete(ws, ["Compte", "Libellé", "Ouverture débit", "Ouverture crédit", "Réel débit", "Réel crédit", "Prévu débit (hors clôture)", "Prévu crédit (hors clôture)",
                  "Solde AVANT clôture débiteur", "Solde AVANT clôture créditeur", "Clôture estimée débit", "Clôture estimée crédit", "Solde APRÈS clôture débiteur", "Solde APRÈS clôture créditeur", "N° fiduciaire"], 3)
    r = 4; tot = [0] * 12
    for x in bal:
        od, oc = _ouverture_dc(x["numero"], x["ouverture"]); ad, ac = _ouverture_dc(x["numero"], x["avant"]); pd, pc = _ouverture_dc(x["numero"], x["apres"])
        cl_d, cl_c = _ouverture_dc(x["numero"], x["cloture"])
        valeurs = [od, oc, x["reel_debit"], x["reel_credit"], x["prevu_debit"], x["prevu_credit"], ad, ac, cl_d, cl_c, pd, pc]
        ws.cell(r, 1, txt(x["numero"])); ws.cell(r, 2, txt(x["libelle"] + (ESTIM if reinj and x["numero"] in RUBRIQUES_IMPOT else "")))
        for j, v in enumerate(valeurs):
            tot[j] += v
            if v: ws.cell(r, 3 + j, chf(v)).number_format = FORMAT
        ws.cell(r, 15, txt(_fid(g, x["numero"]))); r += 1
    ws.cell(r, 2, "Totaux").font = Font(bold=True)
    for j, v in enumerate(tot): _gras(ws, r, 3 + j, chf(v))
    paires = [(tot[0], tot[1]), (tot[2], tot[3]), (tot[4], tot[5]), (tot[6], tot[7]), (tot[8], tot[9]), (tot[10], tot[11])]
    ok = all(d == c for d, c in paires)
    ws.cell(r + 2, 2, "Contrôle total des débits = total des crédits : " + ("OK" if ok else "ÉCART — ne pas utiliser (les soldes d'ouverture ne sont probablement pas équilibrés)"))
    if not g["ouverture"]: ws.cell(r + 3, 2, "Attention : les soldes d'ouverture ne sont pas saisis, les soldes des comptes de bilan sont donc incomplets.")
    ws.cell(r + 4, 2, "Un solde est présenté soit au débit, soit au crédit du compte (jamais les deux). Avant clôture = ouverture + réel + prévu hors écritures de clôture ; après clôture = avant clôture + écritures de clôture estimées.")
    _largeurs(ws, [10, 52] + [15] * 12 + [16]); ws.freeze_panes = "C4"

    # --- soldes d'ouverture
    ws = wb.create_sheet("Soldes d'ouverture")
    ws["A1"] = "Soldes d'ouverture au 01.01.%d — CHF" % g["annee"]; ws["A1"].font = Font(bold=True)
    _avis(ws, "Saisis par le propriétaire d'après les comptes annuels de l'an dernier. À CONFIRMER par la fiduciaire : l'application n'a aucun moyen de les vérifier.")
    if not g["ouverture"]:
        ws["A4"] = "Aucun solde d'ouverture n'est saisi pour cet exercice : à demander à la fiduciaire (bilan de clôture de l'an dernier)."
    else:
        _en_tete(ws, ["Compte", "Libellé", "Débit", "Crédit", "Origine", "N° fiduciaire"], 3); r = 4; td = tc = 0
        for n in sorted(g["ouverture"]):
            net = g["ouverture"][n] if n[0] == "1" else -g["ouverture"][n]; d, c = _ouverture_dc(n, net); td += d; tc += c
            ws.cell(r, 1, txt(n)); ws.cell(r, 2, txt(g["plan"].get(n, n)))
            if d: ws.cell(r, 3, chf(d)).number_format = FORMAT
            if c: ws.cell(r, 4, chf(c)).number_format = FORMAT
            ws.cell(r, 5, "Solde d'ouverture saisi"); ws.cell(r, 6, txt(_fid(g, n))); r += 1
        ws.cell(r, 2, "Totaux").font = Font(bold=True); _gras(ws, r, 3, chf(td)); _gras(ws, r, 4, chf(tc))
        ws.cell(r + 2, 2, "Contrôle débit = crédit : " + ("OK" if td == tc else "ÉCART de %s CHF — ne pas utiliser" % _chf(td - tc)))
    _largeurs(ws, [10, 62, 16, 16, 26, 16])

    ws = wb.create_sheet("Grand livre")
    ws["A1"] = "Grand livre par compte — CHF (débit / crédit)"; ws["A1"].font = Font(bold=True); _avis(ws, avis)
    _en_tete(ws, ["Compte", "Libellé du compte", "Date", "Statut", "Origine", "Texte", "Débit", "Crédit", "Pièce", "N° fiduciaire"], 3); r = 4
    for k in g["grand_livre"]:
        if k["ouverture"]:
            ws.cell(r, 1, txt(k["numero"])); ws.cell(r, 2, txt(k["libelle"])); ws.cell(r, 3, "%d-01-01" % g["annee"]); ws.cell(r, 4, "Réel"); ws.cell(r, 5, "Solde d'ouverture saisi"); ws.cell(r, 6, "Ouverture")
            ws.cell(r, 7 if k["ouverture"] > 0 else 8, chf(abs(k["ouverture"]))).number_format = FORMAT; ws.cell(r, 9, "Bilan d'ouverture saisi"); ws.cell(r, 10, txt(_fid(g, k["numero"]))); r += 1
        for l in k["lignes"]:
            ws.cell(r, 1, txt(k["numero"])); ws.cell(r, 2, txt(k["libelle"])); ws.cell(r, 3, l["date"]); ws.cell(r, 4, STATUT[l["statut"]]); ws.cell(r, 5, SOURCE.get(l["source"], l["source"])); ws.cell(r, 6, txt(l["libelle"]))
            if l["debit"]: ws.cell(r, 7, chf(l["debit"])).number_format = FORMAT
            if l["credit"]: ws.cell(r, 8, chf(l["credit"])).number_format = FORMAT
            ws.cell(r, 9, txt(l["piece"] or PIECE_PREVUE)); ws.cell(r, 10, txt(_fid(g, k["numero"]))); r += 1
    _largeurs(ws, [10, 44, 12, 9, 24, 44, 16, 16, 60, 16]); ws.freeze_panes = "A4"

    ws = wb.create_sheet("Écritures")
    ws["A1"] = "Écritures à partie double (journal) — CHF"; ws["A1"].font = Font(bold=True); _avis(ws, avis)
    _en_tete(ws, ["N°", "Date", "Statut", "Origine", "Texte", "Compte", "Débit", "Crédit", "Pièce", "N° fiduciaire"], 3); r = 4
    for i, ec in enumerate(g["ecritures"], 1):
        for compte, d, c in ec.lignes:
            ws.cell(r, 1, i); ws.cell(r, 2, ec.date); ws.cell(r, 3, STATUT[ec.statut]); ws.cell(r, 4, SOURCE.get(ec.source, ec.source)); ws.cell(r, 5, txt(ec.libelle)); ws.cell(r, 6, txt(compte))
            if d: ws.cell(r, 7, chf(d)).number_format = FORMAT
            if c: ws.cell(r, 8, chf(c)).number_format = FORMAT
            ws.cell(r, 9, txt(ec.piece or PIECE_PREVUE)); ws.cell(r, 10, txt(_fid(g, compte))); r += 1
    ws.cell(r + 1, 5, "Totaux").font = Font(bold=True)
    for col, v in ((7, g["totaux_partie_double"][0]), (8, g["totaux_partie_double"][1])): ws.cell(r + 1, col, chf(v)).number_format = FORMAT
    _largeurs(ws, [7, 12, 9, 24, 46, 10, 16, 16, 60, 16]); ws.freeze_panes = "A4"

    _feuille_impot(wb, g)

    ws = wb.create_sheet("Plan comptable")
    ws["A1"] = "Comptes utilisés (numérotation indicative ; compte de la fiduciaire s'il est connu)"; ws["A1"].font = Font(bold=True)
    importe = _plan_fiduciaire(g)[0]
    _avis(ws, "Le plan de la fiduciaire est importé : les comptes sans numéro sont à rattacher." if importe else "Le plan de la fiduciaire n'est pas encore importé : les numéros de la colonne « Compte » sont ceux du plan de départ de l'application, à titre indicatif.")
    _en_tete(ws, ["Compte", "Libellé", "Compte fiduciaire", "Libellé fiduciaire", "Situation"], 3); r = 4
    for k in g["grand_livre"]:
        row = g["plan_rows"].get(k["numero"], {})
        if k["numero"] == mo.ATTENTE: situation = "Compte d'attente de l'application : mouvements UBS pas encore classés, à classer avant l'envoi."
        elif row.get("numero_fiduciaire"): situation = "Rattaché au plan de la fiduciaire."
        elif importe: situation = "À rattacher : la fiduciaire doit donner son numéro pour ce compte."
        else: situation = "Plan de la fiduciaire pas encore importé."
        ws.cell(r, 1, txt(k["numero"])); ws.cell(r, 2, txt(k["libelle"])); ws.cell(r, 3, txt(row.get("numero_fiduciaire") or "")); ws.cell(r, 4, txt(row.get("libelle_fiduciaire") or "")); ws.cell(r, 5, situation); r += 1
    _largeurs(ws, [10, 60, 18, 40, 70])
    for ws in wb.worksheets:          # à l'impression : paysage, une page de large (la fiduciaire imprime parfois)
        ws.page_setup.orientation = "landscape"; ws.page_setup.fitToWidth = 1; ws.page_setup.fitToHeight = 0; ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    out = io.BytesIO(); wb.save(out)
    return out.getvalue()


def _feuille_impot(wb, g):
    """Feuille « Impôt (estimation) » : tout ce que la page Impôt calcule, marqué ESTIMATION, avec les données saisies et ce qui manque."""
    ws = wb.create_sheet("Impôt (estimation)"); i = g["impot"]; c = i.get("calcul") or {}
    ws["A1"] = "Impôt sur le bénéfice et sur le capital %d — ESTIMATION" % g["annee"]; ws["A1"].font = Font(bold=True, size=13, color="9C0006")
    _avis(ws, "ESTIMATION : ni taxation, ni décompte, ni conseil fiscal. Règles fiscales intégrées « à vérifier », jamais relues par une fiduciaire à ce jour. À faire confirmer.")
    r = 4
    def ligne(libelle, valeur=None, note="", gras=False):
        nonlocal r
        a = ws.cell(r, 1, txt(libelle))
        if valeur is not None:
            v = ws.cell(r, 2, chf(valeur) if isinstance(valeur, int) and not isinstance(valeur, bool) else txt(valeur))
            if isinstance(valeur, int) and not isinstance(valeur, bool): v.number_format = FORMAT
            if gras: v.font = Font(bold=True)
        if note: ws.cell(r, 3, txt(note))
        if gras: a.font = Font(bold=True)
        r += 1
    def titre(t):
        nonlocal r
        r += 1; ws.cell(r, 1, t).font = Font(bold=True); ws.cell(r, 1).fill = PatternFill("solid", fgColor="DDE6F3"); r += 1
    if i.get("erreur"):
        ligne("État", "Non calculé", "Le fichier des données fiscales n'a pas pu être lu : aucun impôt n'est compté dans ce fichier.", True); _largeurs(ws, [58, 22, 90]); return
    methode = {"bareme": "Barème officiel %s de Genève, commune de %s (calculette de l'administration fiscale cantonale ; à relire par la fiduciaire ; l'avis de taxation prévaut)." % ((i.get("bareme") or {}).get("periode", ""), i.get("commune") or ""),
               "estimation": "Estimation d'après l'an dernier : un seul taux (impôts ÷ bénéfice avant impôts de l'an dernier), à confirmer par la fiduciaire.",
               "avis": "Taux de l'avis de taxation saisis."}.get(i.get("methode"), "")
    ligne("État", "Estimation calculée" if i.get("calculable") else "NON CALCULÉ", methode if i.get("calculable") else "Valeurs à saisir d'après l'avis de taxation : %s. Aucun impôt n'est compté dans ce fichier (jamais un « 0 » à la place d'un taux manquant)." % (", ".join({"taux_benefice": "taux sur le bénéfice", "taux_capital": "taux sur le capital", "capital_propre": "capital propre"}.get(x, x) for x in c.get("manquants", [])) or "voir la page Impôt"), True)
    ligne("Bénéfice comptable avant impôt (estimation de l'exercice complet)", i["avant_impot"], "Réel + prévu au 31.12, avant tout impôt sur le bénéfice.")
    titre("Données saisies ou reprises")
    for libelle, cle in (("Taux sur le bénéfice (canton et commune)", "taux_benefice"), ("Taux sur le capital", "taux_capital")):
        t = i.get(cle)
        par = (i.get("parametres") or {}).get("ge_" + cle) or {}
        if c.get("mode") == "bareme":
            eff = c["taux_effectif_benefice"] if cle == "taux_benefice" else c["taux_effectif_capital"]
            ligne(libelle, "%s %s" % (format(eff.quantize(Decimal("0.0001")).normalize(), "f"), "%" if cle == "taux_benefice" else "‰ (avant réduction)"), "Barème officiel (calculette %s de Genève, commune de %s), statut « à vérifier »." % (i["bareme"]["periode"], i.get("commune")))
            continue
        ligne(libelle, (t["valeur"] + (" %" if cle == "taux_benefice" else " ‰")) if t else "à saisir", ("Source : %s%s" % (par.get("source") or "avis de taxation saisi", " (repris de l'année %d)" % par["annee_saisie"] if par.get("repris") else "")) if t else "")
    ligne("Taux de l'impôt fédéral direct", i["taux_ifd"] if isinstance(i.get("taux_ifd"), str) else format(i["taux_ifd"].normalize(), "f") + " %", "Donnée du fichier fiscal de l'application (statut « à vérifier »).")
    ligne("Capital propre retenu", c.get("capital_propre") if c.get("capital_propre") is not None else "à saisir", {"saisi": "Saisi à la main.", "ouverture": "Calculé d'après les soldes d'ouverture (capital + réserves + bénéfice reporté)."}.get(i.get("capital_source"), ""))
    ligne("Pertes reportées déduites", c.get("perte_reportee", 0) if c else 0)
    for x in i.get("corrections") or []: ligne("Correction fiscale : " + x["libelle"], x["montant"], "Positif = charge non admise (ajoutée au bénéfice) ; négatif = déduction.")
    if c.get("calculable") and c.get("mode") == "estimation":
        titre("Résultat de l'estimation")
        ligne("Bénéfice après corrections", c["apres_corrections"]); ligne("Base de l'estimation (après pertes reportées, jamais négative)", c["base_estimation"])
        ligne("Taux d'après l'an dernier", format(c["taux_global"].normalize(), "f") + " %", "Impôt fédéral, Genève et capital ensemble (non séparés).")
    elif c.get("calculable"):
        titre("Résultat de l'estimation")
        ligne("Bénéfice après corrections", c["apres_corrections"]); ligne("Bénéfice imposable (fédéral)", c["benefice_imposable"]); ligne("Impôt fédéral direct (estimation)", c["ifd"])
        ligne("Impôt cantonal et communal sur le bénéfice (estimation)", c["impot_benefice_cantonal"]); ligne("Impôt sur le capital (estimation)", c["impot_capital"])
    if c.get("calculable"):
        ligne("Impôt total estimé", c["impot_total"], "", True)
        titre("Acomptes et reste à payer")
        a = i["acomptes"]; ligne("Acomptes versés (relevés UBS classés au compte 2208 + saisis à la main)", a["total"])
        ligne("Reste à payer (estimation)", i["reste"], "À mettre de côté ; ce n'est pas un décompte." if i["reste"] else "")
        if i.get("credit"): ligne("Acomptes en trop (jamais présentés comme un remboursement acquis)", i["credit"])
        titre("Dans les autres feuilles")
        ligne("Écriture estimée au grand livre", i["a_ecrire"], "Charge 8900 / impôts courus 2300, datée du 31.12, statut « Prévu », comptée dans les écritures de clôture de la Balance." if i.get("reinjecte") else "Aucune écriture : estimation nulle ou déjà comptée.")
    else:
        ligne("Impôt fédéral seul, à titre indicatif", c.get("ifd_seul", 0), "Sans impôt cantonal ni capital : ne pas utiliser comme estimation de l'impôt total.")
    _largeurs(ws, [64, 24, 100])
