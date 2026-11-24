"""Moteur comptable PUR du grand livre (aucune base, aucun fichier) : écritures à partie double, soldes, compte de résultat, bilan, contrôles.
Tous les montants sont des centimes entiers. Une écriture porte des lignes (compte, débit, crédit) dont les totaux doivent être ÉGAUX : sinon ErreurComptable (contrôle bloquant).
Chaque écriture est « reel » (vient d'un relevé ou d'une facture émise) ou « prevu » (vient de la projection) : cette étiquette suit tous les chiffres."""
from dataclasses import dataclass

REEL, PREVU = "reel", "prevu"
STATUTS = (REEL, PREVU)
# comptes techniques utilisés par le grand livre (numérotation du plan de départ, indicative [S] : le plan de la fiduciaire s'y rattache par le champ « compte fiduciaire »)
BANQUE, DEBITEURS, TRAVAUX_EN_COURS, TVA_DUE = "1020", "1100", "1280", "2200"
HONORAIRES, REDUCTIONS, VARIATION_TRAVAUX = "3400", "3800", "3900"
ATTENTE = "1099"          # compte d'attente : mouvements UBS pas encore classés (n'existe pas dans le plan : ajouté par le grand livre, jamais enregistré)
LIBELLE_ATTENTE = "Mouvements UBS pas encore classés (compte d'attente)"


class ErreurComptable(ValueError):
    """Une écriture n'est pas équilibrée, ou un montant est invalide. Le message ne contient aucun libellé ni montant."""


@dataclass(frozen=True)
class Ecriture:
    date: str
    statut: str
    source: str          # releve | facture | avoir | facture_historique | travaux_en_cours | carnet | encaissement_prevu | recurrence | echeance
    libelle: str
    lignes: tuple        # ((compte, debit, credit), …) en centimes
    ref: str = ""
    piece: str = ""      # pièce justificative en clair pour la fiduciaire (n° de facture ou d'avoir, date et référence du mouvement UBS) ; vide pour une écriture prévue (projection : pas de pièce)


def ecriture(date, statut, source, libelle, debits, credits, ref="", piece=""):
    """debits / credits : suites de (compte, montant > 0). Refuse une écriture déséquilibrée, vide, ou d'un statut inconnu."""
    if statut not in STATUTS: raise ErreurComptable("statut_inconnu")
    lignes = []
    for compte, m in debits:
        if type(m) is not int or m <= 0: raise ErreurComptable("montant_invalide")
        lignes.append((compte, m, 0))
    for compte, m in credits:
        if type(m) is not int or m <= 0: raise ErreurComptable("montant_invalide")
        lignes.append((compte, 0, m))
    e = Ecriture(date, statut, source, libelle, tuple(lignes), ref, piece)
    verifier(e)
    return e


def verifier(e):
    d = sum(l[1] for l in e.lignes); c = sum(l[2] for l in e.lignes)
    if not e.lignes or d != c or d <= 0: raise ErreurComptable("ecriture_desequilibree")
    return True


def equilibre(ecritures):
    """Contrôle global bloquant : chaque écriture est équilibrée, donc la somme des débits égale la somme des crédits. -> (total débits, total crédits)."""
    for e in ecritures: verifier(e)
    return sum(l[1] for e in ecritures for l in e.lignes), sum(l[2] for e in ecritures for l in e.lignes)


def soldes(ecritures):
    """{compte: {'reel': net débit, 'prevu': net débit}} (net = débits − crédits, en centimes)."""
    out = {}
    for e in ecritures:
        for compte, d, c in e.lignes:
            s = out.setdefault(compte, {REEL: 0, PREVU: 0}); s[e.statut] += d - c
    return out


def _cl(numero): return int(numero[0])


def etats(plan, ouverture, ecritures, apres_impot=False):
    """Compte de résultat et bilan PRÉVISIONNELS au 31/12, calculés UNIQUEMENT depuis les soldes d'ouverture et les écritures.
    plan : {numero: libelle} ; ouverture : {compte: net débit au 01/01} (le sens naturel est converti par l'appelant) ou None (pas saisie) ; ecritures : liste d'Ecriture.
    Trois colonnes partout : « reel » (ouverture + écritures réelles), « prevu » (écritures prévues seules), « total » (au 31/12).
    -> dict(resultat, bilan, controles_comptables). Le bilan n'est donné (affiche=True) que si l'ouverture est saisie ET équilibrée ; sinon affiche=False et le motif."""
    s = soldes(ecritures); ouv = ouverture or {}
    comptes = sorted(set(s) | set(ouv) | set(plan))
    ligne = lambda n: dict(numero=n, libelle=LIBELLE_ATTENTE if n == ATTENTE else plan.get(n, n), ouv=ouv.get(n, 0), reel=s.get(n, {}).get(REEL, 0), prevu=s.get(n, {}).get(PREVU, 0))
    # compte de résultat : classes 3 à 9, positif = produit (crédit), négatif = charge (débit)
    groupes = (("produits", "Produits d'exploitation", (3,)), ("materiel", "Charges de matériel et de prestations de tiers", (4,)), ("personnel", "Charges de personnel", (5,)),
               ("autres", "Autres charges d'exploitation", (6,)), ("hors", "Résultat hors exploitation, exceptionnel et impôts", (7, 8, 9)))
    res = dict(groupes=[], total={REEL: 0, PREVU: 0, "total": 0})
    for cle, titre, classes in groupes:
        lignes = []
        for n in comptes:
            if not n[0].isdigit() or _cl(n) not in classes: continue
            l = ligne(n); reel, prevu = -l["reel"], -l["prevu"]       # contribution au résultat : crédit − débit
            if reel == 0 and prevu == 0: continue
            lignes.append(dict(numero=n, libelle=l["libelle"], reel=reel, prevu=prevu, total=reel + prevu))
        g = dict(cle=cle, titre=titre, lignes=lignes, reel=sum(x["reel"] for x in lignes), prevu=sum(x["prevu"] for x in lignes))
        g["total"] = g["reel"] + g["prevu"]; res["groupes"].append(g)
        res["total"][REEL] += g["reel"]; res["total"][PREVU] += g["prevu"]
    res["total"]["total"] = res["total"][REEL] + res["total"][PREVU]
    produits, charges = res["groupes"][0], [g for g in res["groupes"][1:4]]
    res["produits"] = dict(reel=produits["reel"], prevu=produits["prevu"], total=produits["total"])
    res["charges"] = dict(reel=-sum(g["reel"] for g in charges), prevu=-sum(g["prevu"] for g in charges), total=-sum(g["total"] for g in charges))
    # bilan : classes 1 (actif, net débit) et 2 (passif, net crédit) ; le compte d'attente est un actif (négatif s'il est créditeur)
    bilan = dict(affiche=False, motif="", actif=[], passif=[])
    ouv_actif = sum(v for n, v in ouv.items() if n[0] == "1"); ouv_passif = -sum(v for n, v in ouv.items() if n[0] == "2")
    bilan["ouverture_ecart"] = ouv_actif - ouv_passif
    if ouverture is None or not ouv: bilan["motif"] = "ouverture_absente"
    elif ouv_actif != ouv_passif: bilan["motif"] = "ouverture_desequilibree"
    else:
        bilan["affiche"] = True; bilan["motif"] = ""
        for n in comptes:
            if not n[0].isdigit() or _cl(n) not in (1, 2): continue
            l = ligne(n)
            if l["ouv"] == 0 and l["reel"] == 0 and l["prevu"] == 0: continue
            if _cl(n) == 1: bilan["actif"].append(dict(numero=n, libelle=l["libelle"], reel=l["ouv"] + l["reel"], prevu=l["prevu"], total=l["ouv"] + l["reel"] + l["prevu"]))
            else: bilan["passif"].append(dict(numero=n, libelle=l["libelle"], reel=-(l["ouv"] + l["reel"]), prevu=-l["prevu"], total=-(l["ouv"] + l["reel"] + l["prevu"])))
        bilan["passif"].append(dict(numero="", libelle="Bénéfice ou perte de l'exercice (%s impôt sur le bénéfice)" % ("après" if apres_impot else "avant"), reel=res["total"][REEL], prevu=res["total"][PREVU], total=res["total"]["total"], resultat=True))
        for cote in ("actif", "passif"): bilan["total_" + cote] = {k: sum(x[k] for x in bilan[cote]) for k in ("reel", "prevu", "total")}
        bilan["equilibre"] = all(bilan["total_actif"][k] == bilan["total_passif"][k] for k in ("reel", "prevu", "total"))
    return dict(resultat=res, bilan=bilan)
