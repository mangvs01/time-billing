"""BILL-CATEGORIES-COULEUR — adaptateur Billing du module pur `calcul` : transforme les écritures RÉELLES du grand livre (relevés UBS classés, factures émises,
avoirs, factures historiques validées) en lignes « revenu » / « dépense » par compte du plan comptable. Les catégories sont les comptes du classement existant :
rien n'est inventé, rien n'est enregistré (lecture seule ; le grand livre est recalculé comme sur son propre écran).

Côté d'un compte (fixe, ne dépend pas de la période) :
- classe 3 (produits d'exploitation, y compris les réductions de produits, qui comptent en moins) -> revenu ;
- libellé qui commence par « Produit » (produits financiers 6950, produits hors exploitation 8100…) ou nature « produit » -> revenu ;
- classes 4 à 8 sinon -> dépense (un remboursement reçu compte en moins) ; classe 9 (clôture) et comptes de bilan (1, 2) : jamais.
Seul le RÉEL est compté (les écritures « prévues » du grand livre sont des projections) ; les mouvements pas encore classés (compte d'attente) ne sont dans
aucune catégorie : leur nombre et leur montant sont rendus à part pour que l'écran le dise.

BILL-REVENUS-ENCAISSEMENT (choix du propriétaire, 02/12/2026) : un revenu compte à la DATE D'ENCAISSEMENT seulement (date de banque du paiement reçu), plus jamais à
la date de la facture. Les écritures « facture », « avoir » et « facture historique » du grand livre ne sont donc pas reprises ici : à leur place, chaque encaissement
de client (encaissements/service.py) apporte ses honoraires (3400) et, s'il y a un rabais sur la facture, sa part de réduction (3800, en moins). Une facture pas encore
payée n'est dans aucune période ; une facture payée en plusieurs fois compte à chaque versement. Les dépenses ne changent pas (date de paiement)."""
import sqlite3
import unicodedata

from ..grandlivre import moteur as mo, service as gl
from ..paiements import facturation
from ..encaissements import service as enc
from . import calcul

ANNEES_MAX = 12          # au plus 12 exercices relus (les plus récents) : au-delà, la page resterait lente pour un gain nul


def _plie(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).casefold().strip()


def cote_du_compte(numero, libelle, nature):
    """'revenu', 'depense' ou None (compte de bilan, de clôture, compte d'attente)."""
    if not numero or not numero[0].isdigit() or numero[0] not in "345678": return None
    if numero[0] == "3" or nature == "produit" or _plie(libelle).startswith("produit"): return calcul.REVENU
    return calcul.DEPENSE


def annees_disponibles(fin_path, billing_path, aujourd_hui):
    """Exercices où il y a quelque chose à montrer (mouvements UBS, factures, avoirs, factures historiques), jusqu'à l'année en cours, les plus récents (12 au plus)."""
    an = int(aujourd_hui[:4]); vus = set()
    c = sqlite3.connect(fin_path, timeout=15)
    try:
        for (d,) in c.execute("SELECT DISTINCT substr(date,1,4) FROM fin_mouvement"):
            if d and d.isdigit(): vus.add(int(d))
    finally: c.close()
    mat = facturation.ecritures_factures(billing_path)
    for genre in ("factures", "avoirs", "historiques"):
        for x in mat[genre]:
            if x.get("date") and x["date"][:4].isdigit(): vus.add(int(x["date"][:4]))
    return sorted(a for a in vus if a <= an)[-ANNEES_MAX:]


def lignes(fin_path, billing_path, annees, aujourd_hui):
    """-> (lignes calcul.Ligne, attente [(date, montant absolu en centimes)] des mouvements pas encore classés, plan {numero: libellé}).
    Lève mo.ErreurComptable si une écriture n'est pas équilibrée (même contrôle bloquant que le grand livre)."""
    out, attente, plan = [], [], {}
    encs = enc.encaissements(fin_path, billing_path) if annees else []
    for annee in annees:
        g = gl.construire(fin_path, billing_path, annee, aujourd_hui)
        rows = g["plan_rows"]; plan.update(g["plan"])
        out.extend(enc.lignes_categories(encs, g["plan"], "%04d-01-01" % annee, "%04d-12-31" % annee, calcul.Ligne, calcul.REVENU))
        for e in g["ecritures"]:
            if e.statut != mo.REEL or e.source in enc.SOURCES_FACTURE: continue          # revenus à l'encaissement : la facture elle-même ne compte pas
            for compte, d, c in e.lignes:
                if compte == mo.ATTENTE: attente.append((e.date, d + c)); continue
                r = rows.get(compte) or {}
                cote = cote_du_compte(compte, r.get("libelle") or g["plan"].get(compte, ""), r.get("nature"))
                if cote is None: continue
                montant = (c - d) if cote == calcul.REVENU else (d - c)
                out.append(calcul.Ligne(date=e.date, categorie=compte, libelle_categorie=g["plan"].get(compte, compte), cote=cote, montant=montant,
                                        libelle=e.libelle, piece=e.piece))
    return out, attente, plan


def ecran(fin_path, billing_path, genre, cle, aujourd_hui, voir=None, n_max=calcul.N_DEFAUT):
    """Tout ce que l'écran « Catégories » affiche. genre/cle invalides -> la période de l'année en cours (genre conservé s'il est valide).
    voir = « revenu:3400 » / « depense:autres » -> détail des écritures de cette catégorie sur la période."""
    if genre not in calcul.GENRES: genre = calcul.ANNEE
    try: p = calcul.periode(genre, cle)
    except calcul.PeriodeInvalide: p = calcul.periode_de(genre, aujourd_hui)
    annees = annees_disponibles(fin_path, billing_path, aujourd_hui)
    if not annees: annees = [int(aujourd_hui[:4])]
    premiere, derniere = calcul.periode_de(genre, "%04d-01-01" % annees[0]), calcul.periode_de(genre, aujourd_hui)
    if p.fin < premiere.debut: p = premiere
    if p.debut > derniere.fin: p = derniere
    # TOUT l'historique disponible est relu : les couleurs (les 8 catégories les plus importantes de l'historique) ne dépendent ainsi pas de la période affichée
    ls, attente, _ = lignes(fin_path, billing_path, annees, aujourd_hui)
    # la période d'avant n'est comparée que si elle a pu avoir des données (sinon tout serait « nouveau » à tort)
    a = calcul.analyse(ls, p, n_max=n_max, comparer=calcul.precedente(p).fin >= premiere.debut)
    detail = None
    if voir and ":" in voir:
        cote, k = voir.split(":", 1)
        bloc = a["blocs"].get(cote)
        if bloc is not None:
            connues = {x["cle"]: x for x in bloc["categories"] + bloc["negatives"]}
            if bloc["autres"]: connues[calcul.AUTRES] = bloc["autres"]
            if k in connues:
                comp = calcul.composantes(ls, p, cote, k, bloc)
                detail = dict(cote=cote, cle=k, libelle=connues[k]["libelle"], teinte=connues[k]["teinte"], montant=connues[k]["montant"], lignes=comp,
                              noms=connues[k].get("noms"))
    hors = [m for d, m in attente if p.debut <= d <= p.fin]          # mouvements UBS de la période pas encore classés : dans aucune catégorie, l'écran le dit
    non_classes = dict(nombre=len(hors), montant=sum(hors))
    return dict(analyse=a, periode=p, precedente=a["precedente"], suivante=a["suivante"] if a["suivante"].debut <= derniere.fin else None,
                precedente_nav=a["precedente"], annees=annees, detail=detail, non_classes=non_classes,
                nb_lignes=len(ls), bascules={g: calcul.periode_de(g, min(p.fin, aujourd_hui)).cle for g in calcul.GENRES})
