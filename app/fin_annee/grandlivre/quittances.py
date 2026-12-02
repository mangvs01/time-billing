"""BILL-ALERTES-QUITTANCER (retour du propriétaire, 02/12/2026) — « Vu, ne plus afficher » sur les alertes « À regarder » du grand livre.
Une alerte est marquée « vue » pour UN exercice et UNE situation : sa `cle` (le type d'alerte) et sa SITUATION = l'ensemble des éléments qui la rendent unique
(identifiants de mouvements ou de factures, montants, dates). Elle reste masquée tant que la situation du moment est CONTENUE dans celle qui a été vue (rien de nouveau) ;
dès qu'un élément nouveau apparaît (un nouveau paiement non rapproché, un montant qui change), elle revient. « Réafficher » ne supprime rien (la ligne passe à « reaffiche »).
Seules les alertes SANS bouton propre se marquent « vues » : celles qui ont déjà un geste (premier relevé, seuil de TVA volontaire, « semble déjà payée ») le gardent.
Journal : codes et compteurs seulement."""
import hashlib
import sqlite3
from datetime import datetime, timezone

# types d'alertes « À regarder » qui peuvent être marquées vues (voir docs/rapports/BILL-ALERTES-QUITTANCER.md : règle de la situation de chacune)
QUITTANCABLES = ("actif_passif", "banque", "releves", "non_classes", "tva", "debiteurs_negatifs", "paiements_non_rapproches", "historiques_a_confirmer",
                 "factures_anciennes", "encaissement_en_produit", "travaux_en_cours_gardes", "exercice_autre", "seuil_tva")
SEP = "\n"
TEXTE_MAX = 2000


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def empreinte(elements):
    """Empreinte courte de la situation (mise dans le formulaire : le clic n'enregistre que la situation réellement affichée)."""
    return hashlib.sha256(SEP.join(sorted(set(elements))).encode("utf-8")).hexdigest()[:16]


def lire(c, annee):
    """{cle: [dict(id, elements=frozenset, cree_le)]} des alertes vues ACTIVES de l'exercice, la plus récente d'abord. {} si la table n'existe pas encore (base v10)."""
    out = {}
    try: rows = c.execute("SELECT id, cle, situation, cree_le FROM fin_alerte_vue WHERE annee=? AND statut='actif' ORDER BY id DESC", (annee,)).fetchall()
    except sqlite3.Error: return {}
    for r in rows: out.setdefault(r[1], []).append(dict(id=r[0], elements=frozenset(r[2].split(SEP)), cree_le=r[3]))
    return out


def _date_locale(cree_le):
    """« 2026-12-02T06:30:00Z » -> « 02.12.2026 » (date de Zurich)."""
    try:
        from zoneinfo import ZoneInfo
        d = datetime.strptime(cree_le, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Europe/Zurich")).date().isoformat()
    except Exception: d = cree_le[:10]
    return "%s.%s.%s" % (d[8:10], d[5:7], d[:4])


def appliquer(controles, situations, vues):
    """Sépare les contrôles : (visibles, vues). Chaque alerte quittançable reçoit vu=dict(empreinte, elements) (le bouton « Vu, ne plus afficher ») ;
    celles dont la situation est contenue dans une alerte vue active passent dans la liste repliée « Alertes quittancées », avec la date."""
    visibles, cachees = [], []
    for x in controles:
        el = x.get("situation") or situations.get(x["cle"])
        if x["niveau"] == "alerte" and not x.get("geste") and x["cle"] in QUITTANCABLES and el:
            el = sorted(set(str(e) for e in el))
            x = dict(x, vu=dict(empreinte=empreinte(el), elements=el))
            q = next((v for v in vues.get(x["cle"], []) if set(el) <= v["elements"]), None)
            if q:
                cachees.append(dict(x, vu_le=_date_locale(q["cree_le"]))); continue
        visibles.append(x)
    return visibles, cachees


def enregistrer(c, annee, cle, elements, texte):
    """Ajoute une alerte vue (jamais une mise à jour)."""
    c.execute("INSERT INTO fin_alerte_vue(annee, cle, situation, texte, cree_le) VALUES(?,?,?,?,?)", (annee, cle, SEP.join(elements), texte[:TEXTE_MAX], _now()))


def reafficher(c, annee, cle):
    """Toutes les alertes vues actives de ce type et de cet exercice passent à « reaffiche » (la ligne reste). -> nombre de lignes."""
    return c.execute("UPDATE fin_alerte_vue SET statut='reaffiche', reaffiche_le=? WHERE annee=? AND cle=? AND statut='actif'", (_now(), annee, cle)).rowcount
