"""Fin d'année (lot F0 — fondations) : projection du bénéfice et de l'impôt. ÉTEINT PAR DÉFAUT.

Drapeau FIN_ANNEE_ENABLED (environnement : « 1 », « true », « oui », « yes ») lu à chaque appel, comme QR_BILL_ENABLED : absent = l'application est celle de
rc46 (aucune route, aucun menu, aucun fichier créé). Allumé : un onglet « Fin d'année » vide, derrière la même connexion que le reste de l'application,
et une base SQLITE SÉPARÉE (fin-annee.db, à côté de la base de facturation) qui reçoit les tables fin_*.
Ce paquet ne lit ni n'écrit les tables de facturation et n'ouvre aucun accès réseau (test statique : tests/test_fin_annee.py).
"""
import os

TRUTHY = ("1", "true", "oui", "yes")
DB_FILENAME = "fin-annee.db"


def enabled():
    return (os.environ.get("FIN_ANNEE_ENABLED") or "").strip().lower() in TRUTHY


def db_path(billing_db_path):
    """Fichier de la base séparée : FIN_ANNEE_DB_PATH, sinon fin-annee.db dans le dossier de la base de facturation (même volume, mêmes droits)."""
    return (os.environ.get("FIN_ANNEE_DB_PATH") or "").strip() or os.path.join(os.path.dirname(billing_db_path), DB_FILENAME)
