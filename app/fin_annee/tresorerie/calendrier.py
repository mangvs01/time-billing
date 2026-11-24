"""Échéances de Fin d'année pour le calendrier EXISTANT de Time Billing (lot F6) : acomptes d'impôt, solde, dépôt de la déclaration, 3e pilier A, tels qu'ils ont été SAISIS sur la page Trésorerie.
LECTURE SEULE (base ouverte en mode « mode=ro » : jamais créée, jamais écrite) ; ne lève jamais d'exception (une base absente, ancienne ou illisible donne simplement aucune échéance, le
calendrier reste celui d'avant). Les événements ont la forme des événements de app/calendar_service.py ; le calendrier les ajoute à son agenda, derrière la même connexion (jamais dans le flux
d'abonnement public, qui ne contient aucune donnée de la société). Aucune échéance de TVA : la société n'est pas assujettie.
rc51 (choix n° 3 du propriétaire, 24/11/2026 : « seulement la date ») : AUCUN MONTANT dans le calendrier (page /calendrier, fichier /calendrier.ics) : l'intitulé et la date seulement, le
montant reste sur la page Trésorerie ; le texte ne dit pas non plus si un montant a été saisi ni d'où part le paiement."""
import os, sqlite3
from datetime import date

GENRES = {"acompte": "Acompte d'impôt à payer", "solde": "Solde d'impôt à payer", "declaration": "Dépôt de la déclaration d'impôt de la société", "pilier3a": "Versement au 3e pilier A prévu"}
LIEN = "/fin-annee/tresorerie"



def _uri(chemin):
    """Chemin protégé pour une URI SQLite « file: » : %, ? et # ne doivent pas être pris pour de la syntaxe (le module urllib est interdit ici : aucun import réseau)."""
    return chemin.replace("%", "%25").replace("?", "%3f").replace("#", "%23")

SANS_MONTANT = "Montant : sur la page Trésorerie de Fin d'année (le calendrier ne montre que la date). Date saisie sur la page Trésorerie (Fin d'année)."


def evenements(fin_path, debut, fin):
    """debut, fin : dates (incluses). -> liste d'événements du calendrier, [] si rien ou si la base n'est pas lisible."""
    if not fin_path or not os.path.exists(fin_path): return []
    try:
        c = sqlite3.connect("file:%s?mode=ro" % _uri(str(fin_path)), uri=True, timeout=5); c.row_factory = sqlite3.Row
        try:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_tresor_echeance'").fetchone(): return []
            rows = [dict(r) for r in c.execute("SELECT * FROM fin_tresor_echeance WHERE date BETWEEN ? AND ? ORDER BY date, id", (debut.isoformat(), fin.isoformat()))]
        finally: c.close()
    except (sqlite3.Error, OSError, ValueError): return []
    out = []
    for r in rows:
        d = date.fromisoformat(r["date"]); titre = GENRES[r["genre"]] + (" — exercice %d" % r["annee"] if r["genre"] in ("solde", "declaration") else "")
        if r["genre"] == "declaration": detail = "Date saisie sur la page Trésorerie (Fin d'année), d'après le courrier de l'administration fiscale."
        else: detail = SANS_MONTANT          # rc51 : même texte que le montant soit saisi ou non (jamais le montant, ni « payé depuis le compte »)
        if r["libelle"] and r["libelle"] != GENRES.get(r["genre"]): detail = r["libelle"] + " — " + detail
        out.append({"genre": "echeance", "date": d, "fin": None, "titre": titre, "detail": detail, "source": None, "statut": "", "niveau": "", "lien": LIEN, "public": False,
                    "ident": "fin-annee-%d" % r["id"], "note": "", "source_complementaire": None})
    return out
