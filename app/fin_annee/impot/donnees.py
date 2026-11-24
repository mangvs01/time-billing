"""Lecture du fichier de données fiscales versionné (donnees/donnees-fiscales.json). SEUL endroit où vit une constante fiscale ; le programme n'en contient aucune.
Chaque donnée a sa source citée et un statut : « a_verifier » (jamais confrontée à un texte officiel), « confirme » (relue) ou « a_saisir » (pas de valeur : on la saisit)."""
import json, os
from decimal import Decimal, InvalidOperation

DONNEES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "donnees", "donnees-fiscales.json")
STATUTS = ("a_verifier", "confirme", "a_saisir")


class ErreurDonnees(ValueError):
    """Fichier fiscal absent, illisible ou incohérent : le calcul est refusé (code seulement)."""


def lire(chemin=None):
    """-> dict(version, statut_global, avertissement, parametres: {id: dict}). Contrôlé à chaque lecture."""
    try:
        with open(chemin or DONNEES, "rb") as f: doc = json.loads(f.read().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError): raise ErreurDonnees("fichier_illisible") from None
    if not isinstance(doc, dict) or doc.get("statut_global") not in STATUTS or not isinstance(doc.get("parametres"), list): raise ErreurDonnees("structure_invalide")
    par = {}
    for p in doc["parametres"]:
        if not isinstance(p, dict) or not p.get("id") or p["id"] in par or not (p.get("source") or "").strip() or p.get("statut") not in STATUTS: raise ErreurDonnees("parametre_sans_source")
        if p.get("valeur") is None and p["statut"] != "a_saisir" and p.get("unite") != "aucun": raise ErreurDonnees("valeur_absente")
        par[p["id"]] = p
    doc["parametres"] = par
    return doc


def decimal(donnees, cle):
    """Valeur numérique d'une donnée (Decimal), ou None si elle est à saisir / sans valeur."""
    v = donnees["parametres"].get(cle, {}).get("valeur")
    if v is None or isinstance(v, bool): return None
    try: return Decimal(str(v))
    except InvalidOperation: raise ErreurDonnees("valeur_invalide") from None


def booleen(donnees, cle):
    v = donnees["parametres"].get(cle, {}).get("valeur")
    if type(v) is not bool: raise ErreurDonnees("booleen_attendu")
    return v


def exiger(donnees, cle):
    """Valeur numérique obligatoire (le calcul ne démarre pas sans elle)."""
    v = decimal(donnees, cle)
    if v is None: raise ErreurDonnees("valeur_manquante")
    return v
