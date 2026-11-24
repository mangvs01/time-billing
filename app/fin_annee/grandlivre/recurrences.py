"""Charges et encaissements RÉCURRENTS (lot F4) : détection dans les mouvements classés (périodes 7 / 30 / 90 / 365 jours, tolérance 3 jours — 1 jour pour 7 —, au moins 3 occurrences)
et échéances saisies à la main. Fonctions pures. Idée reprise de recurrences.py d'Akin Finances (réécrite pour la société : pas de « dépense inhabituelle » de ménage).
Une récurrence n'est qu'une PRÉVISION : elle ne produit que des écritures « prévues », après la date de bascule."""
import re
import unicodedata
from datetime import date, timedelta
from statistics import median

PERIODES = (("hebdomadaire", 7, 1), ("mensuelle", 30, 3), ("trimestrielle", 90, 3), ("annuelle", 365, 3))
MIN_OCCURRENCES = 3
PAS_MOIS = {"mensuelle": 1, "trimestrielle": 3, "annuelle": 12}


def cle(contrepartie, libelle):
    """Clé stable d'une contrepartie : nom (sinon libellé) sans accent, casse, chiffres ni ponctuation, 60 caractères au plus."""
    t = unicodedata.normalize("NFKD", (contrepartie or libelle or "")); t = "".join(c for c in t if not unicodedata.combining(c)).casefold()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z]+", " ", t)).strip()[:60]


def ajouter_mois(d, n):
    """d (date) + n mois, jour ramené au dernier jour du mois si besoin (31 janvier + 1 mois = 28/29 février)."""
    m = d.month - 1 + n; y = d.year + m // 12; m = m % 12 + 1
    for jour in (d.day, 30, 29, 28):
        try: return date(y, m, jour)
        except ValueError: continue


def detecter(mouvements):
    """mouvements : [{date 'AAAA-MM-JJ', compte, cle, montant (centimes signé)}] -> liste de récurrences
    {cle, compte, sens ('debit'|'credit'), periodicite, jours, nb, derniere, montant (médiane des 3 derniers, positif), dates}. Triée par compte puis clé."""
    groupes = {}
    for m in mouvements:
        if not m["cle"]: continue
        groupes.setdefault((m["compte"], m["cle"], "credit" if m["montant"] > 0 else "debit"), []).append(m)
    sortie = []
    for (compte, k, sens), ms in groupes.items():
        ms.sort(key=lambda x: x["date"])
        if len(ms) < MIN_OCCURRENCES: continue
        dates = [date.fromisoformat(x["date"]) for x in ms]
        ecarts = [(b - a).days for a, b in zip(dates, dates[1:])]
        for nom, jours, tol in PERIODES:
            if all(abs(e - jours) <= tol for e in ecarts):
                dern = ms[-3:]
                sortie.append(dict(cle=k, compte=compte, sens=sens, periodicite=nom, jours=jours, nb=len(ms), derniere=ms[-1]["date"], montant=int(median(abs(x["montant"]) for x in dern)),
                                   dates=[x["date"] for x in ms]))
                break
    return sorted(sortie, key=lambda r: (r["compte"], r["cle"], r["sens"]))


def dates_futures(derniere, periodicite, jours, apres, fin):
    """Dates attendues après `apres` (exclu) et jusqu'à `fin` (inclus), en partant de la dernière occurrence connue."""
    d0 = date.fromisoformat(derniere); apres = date.fromisoformat(apres); fin = date.fromisoformat(fin); out = []
    for k in range(1, 400):
        d = ajouter_mois(d0, PAS_MOIS[periodicite] * k) if periodicite in PAS_MOIS else d0 + timedelta(days=jours * k)
        if d > fin: break
        if d > apres: out.append(d.isoformat())
    return out


def dates_echeance(premiere, periodicite, derniere, apres, debut, fin):
    """Dates d'une échéance saisie : de `premiere` (puis tous les 1 / 3 / 12 mois, ou une seule fois), sans dépasser `derniere` ni `fin`, uniquement après `apres` (exclu) et dès `debut`."""
    d0 = date.fromisoformat(premiere); apres = date.fromisoformat(apres); fin = date.fromisoformat(fin); debut = date.fromisoformat(debut)
    stop = min(fin, date.fromisoformat(derniere)) if derniere else fin
    pas = {"mensuelle": 1, "trimestrielle": 3, "annuelle": 12}.get(periodicite)
    out, k = [], 0
    while k < 400:
        d = d0 if k == 0 else ajouter_mois(d0, pas * k) if pas else None
        if d is None or d > stop: break
        if d > apres and d >= debut: out.append(d.isoformat())
        k += 1
        if pas is None: break
    return out
