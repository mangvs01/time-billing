# COPIE (BFA-F1, 18/11/2026) de /root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/dedup.py — dépôt Akin Finances au commit 1cae42d, sha256 de l'original 8cb1a7e4cae89474…
# Copie, pas dépendance : adaptations éventuelles listées dans docs/FIN-ANNEE-F1.md (section « Origine des copies »).
"""Déduplication par clé (compte, date, montant, libellé nettoyé, référence) + rang d'occurrence.
Rien n'est jamais supprimé : on sépare ce qui est déjà connu de ce qui est nouveau, et on signale les doublons possibles."""
from collections import namedtuple

Resultat = namedtuple("Resultat", "nouvelles deja_connues")


def dedoublonner(connues, nouvelles):
    """`connues` : transactions déjà en base ; `nouvelles` : transactions d'un fichier qu'on importe.
    Une transaction est déjà connue si sa clé ET son rang existent (un export qui recoupe un mois importé n'ajoute rien ;
    le 2ᵉ de deux achats identiques le même jour reste nouveau si seul le 1ᵉʳ était connu)."""
    ids = {t.identifiant for t in connues}
    neuves, connus = [], []
    for t in nouvelles:
        (connus if t.identifiant in ids else neuves).append(t)
    return Resultat(neuves, connus)


def doublons_possibles(transactions):
    """Transactions de rang ≥ 2 pour une même clé : doublon bancaire OU achats identiques légitimes. Rien dans les
    données ne les distingue : c'est un signal pour l'alerte `doublon` (lot 4) et la validation humaine, pas une suppression."""
    return [t for t in transactions if t.rang_jour >= 2]
