"""Prévision de trésorerie (lot F6) : FONCTIONS PURES (aucun fichier, aucune base, aucune date du jour, aucun réseau). Montants en centimes entiers, dates ISO « AAAA-MM-JJ ».

Un « flux » est un dict {date, montant (signé : + entrée, − sortie), categorie, libelle}. Catégories :
  facture (facture émise pas encore payée), carnet (facturation attendue d'un bon de commande, pas encore faite), entree (encaissement saisi à la main),
  charge (charge récurrente repérée dans les relevés), sortie (paiement saisi à la main), impot (échéance fiscale saisie).
Le SCÉNARIO PRUDENT part des mêmes flux et les durcit selon trois réglages (tous saisis, aucun n'est une constante cachée) :
  - les encaissements (facture, carnet, entree) arrivent `retard_jours` plus tard (hors horizon : non comptés) ;
  - seule la part `carnet_pct` % du carnet de commandes est comptée (travail pas encore facturé : le moins sûr) ;
  - les sorties (charge, sortie) sont majorées de `charges_pct` % (imprévus) ; les impôts ne sont jamais minorés ni majorés.
Le point bas est le plus petit solde atteint JOUR APRÈS JOUR (les sorties d'un jour passent avant les entrées du même jour : hypothèse prudente)."""
import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

ENCAISSEMENTS = ("facture", "carnet", "entree")
SORTIES = ("charge", "sortie")
CATEGORIES = ENCAISSEMENTS + SORTIES + ("impot", "scenario")          # « scenario » : mouvement ajouté par le simulateur (lot F7), jamais majoré ni retardé
PERIODES_PAR_MOIS = {"hebdomadaire": Decimal(52) / Decimal(12), "mensuelle": Decimal(1), "trimestrielle": Decimal(1) / Decimal(3), "annuelle": Decimal(1) / Decimal(12)}


def fin_de_mois(iso):
    d = date.fromisoformat(iso); return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1]).isoformat()


def ajouter_mois(iso, n):
    """Dernier jour du mois situé n mois après le mois de `iso`."""
    d = date.fromisoformat(iso); m = d.month - 1 + n; y, mo = d.year + m // 12, m % 12 + 1
    return date(y, mo, calendar.monthrange(y, mo)[1]).isoformat()


def horizon_fin(aujourd_hui, mois):
    """Fin de l'horizon : le dernier jour du mois qui est `mois` mois après le mois en cours (donc au moins `mois` mois pleins devant soi)."""
    return ajouter_mois(aujourd_hui, mois)


def _arrondi(x): return int(Decimal(x).quantize(Decimal(1), ROUND_HALF_UP))


def equivalent_mensuel(montant, periodicite):
    """Montant (centimes, positif) ramené à un mois : 0 pour un paiement unique ou une périodicité inconnue (pas une charge fixe)."""
    f = PERIODES_PAR_MOIS.get(periodicite)
    return 0 if f is None else _arrondi(Decimal(montant) * f)


def prudent(flux, retard_jours, carnet_pct, charges_pct):
    """Flux du scénario prudent (liste neuve ; les flux d'origine ne sont jamais modifiés)."""
    out = []
    for f in flux:
        g = dict(f)
        if f["categorie"] in ENCAISSEMENTS:
            g["date"] = (date.fromisoformat(f["date"]) + timedelta(days=retard_jours)).isoformat()
            if f["categorie"] == "carnet": g["montant"] = _arrondi(Decimal(f["montant"]) * carnet_pct / 100)
        elif f["categorie"] in SORTIES:
            g["montant"] = -_arrondi(Decimal(-f["montant"]) * (100 + charges_pct) / 100)
        if g["montant"] != 0: out.append(g)
    return out


def projeter(solde_depart, depart, fin, flux):
    """Courbe d'un scénario. solde_depart : solde réel à la date `depart` (inclus). Seuls les flux strictement après `depart` et jusqu'à `fin` (inclus) comptent.
    -> dict(mois=[{mois 'AAAA-MM', du, au, entrees, sorties, solde_fin, plus_bas, jour_plus_bas}], solde_fin, bas={date, solde}, jours=[(date, solde)], flux=[flux retenus])."""
    retenus = sorted((f for f in flux if depart < f["date"] <= fin), key=lambda f: (f["date"], 0 if f["montant"] < 0 else 1, f["libelle"]))
    mois, m_iso = [], fin_de_mois(depart)
    while True:
        mois.append(dict(mois=m_iso[:7], du=max(depart, m_iso[:7] + "-01"), au=m_iso, entrees=0, sorties=0, solde_fin=None, plus_bas=None, jour_plus_bas=None))
        if m_iso >= fin_de_mois(fin): break
        m_iso = ajouter_mois(m_iso, 1)
    if mois[0]["au"] == depart and len(mois) > 1: mois.pop(0)          # le dernier relevé s'arrête un fin de mois : aucun jour à prévoir dans ce mois
    index = {m["mois"]: m for m in mois}
    solde = solde_depart; bas = dict(date=depart, solde=solde); jours = [(depart, solde)]
    for f in retenus:
        solde += f["montant"]; m = index[f["date"][:7]]
        if f["montant"] > 0: m["entrees"] += f["montant"]
        else: m["sorties"] += -f["montant"]
        if m["plus_bas"] is None or solde < m["plus_bas"]: m["plus_bas"], m["jour_plus_bas"] = solde, f["date"]
        if solde < bas["solde"]: bas = dict(date=f["date"], solde=solde)
        jours.append((f["date"], solde)); m["solde_fin"] = solde
    courant = ouverture = solde_depart
    for m in mois:                                   # un mois sans mouvement garde le solde du mois précédent
        if m["solde_fin"] is None: m["solde_fin"] = courant
        courant = m["solde_fin"]
        if m["plus_bas"] is None: m["plus_bas"], m["jour_plus_bas"] = m["solde_fin"], m["du"]
        elif m["plus_bas"] > ouverture: m["plus_bas"], m["jour_plus_bas"] = ouverture, m["du"]       # le solde reporté du mois précédent compte aussi
        ouverture = m["solde_fin"]
    return dict(mois=mois, solde_fin=solde, bas=bas, jours=jours, flux=retenus)


def niveau(bas, marge):
    """'negatif' : le compte passerait sous zéro ; 'sous_marge' : il resterait positif mais sous la marge de sécurité ; 'ok' sinon."""
    if bas < 0: return "negatif"
    if bas < marge: return "sous_marge"
    return "ok"


def prevoir(solde_depart, depart, fin, flux, retard_jours, carnet_pct, charges_pct, marge):
    """Les deux scénarios et leur verdict. marge : centimes (marge de sécurité = nombre de mois × charges fixes mensuelles)."""
    normal = projeter(solde_depart, depart, fin, flux)
    dur = projeter(solde_depart, depart, fin, prudent(flux, retard_jours, carnet_pct, charges_pct))
    for s in (normal, dur): s["niveau"] = niveau(s["bas"]["solde"], marge)
    return dict(normal=normal, prudent=dur, marge=marge)


def solde_a(date_iso, solde_cloture, derniere_date, mouvements):
    """Solde réel à une date passée : solde du dernier relevé moins les mouvements postérieurs à cette date (jusqu'à la fin du relevé). mouvements : [(date, montant)]."""
    return solde_cloture - sum(m for d, m in mouvements if date_iso < d <= derniere_date)
