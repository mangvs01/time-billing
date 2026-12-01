"""BILLING-IMPOT-TAUX — aides de test.

Depuis BILLING-IMPOT-TAUX, le fichier de données fiscales contient le barème officiel 2026 de Genève (calculette de l'administration fiscale cantonale, statut « a_verifier ») :
pour l'exercice 2026, l'impôt est donc calculé par défaut avec ce barème. Les tests écrits AVANT (chemin « aucun taux saisi -> à calculer », chiffres calculés à la main
avec des taux d'avis de taxation inventés) gardent leur sens si le barème n'est pas là : `SansBareme` (à mettre AVANT la classe de base) fait lire, le temps du test (setUp compris),
une copie du fichier de données SANS les données du barème (rien d'autre ne change : même taux fédéral, mêmes règles). Le chemin « barème » est testé par
tests/test_fin_annee_impot_taux.py. Aucune donnée réelle, aucun réseau."""
import json, os, tempfile
from unittest import mock

from app.fin_annee.impot import donnees

_CHEMIN = []


def ids_bareme():
    return set(donnees.BAREME) | {"ge.capital.imputation", "ge.communes"}


def chemin_sans_bareme():
    """Copie du fichier de données fiscales sans le barème de Genève (fichier temporaire, un par processus de test)."""
    if _CHEMIN and os.path.exists(_CHEMIN[0]): return _CHEMIN[0]
    with open(donnees.DONNEES, encoding="utf-8") as f: doc = json.load(f)
    doc["parametres"] = [p for p in doc["parametres"] if p["id"] not in ids_bareme()]
    fd, p = tempfile.mkstemp(prefix="donnees-sans-bareme-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f: json.dump(doc, f, ensure_ascii=False)
    _CHEMIN[:] = [p]
    return p


class SansBareme:
    """Mélange à placer en PREMIER : class X(SansBareme, Base). Le fichier de données lu par le programme est la copie sans barème pendant setUp et le test."""
    def setUp(self):
        p = mock.patch.object(donnees, "DONNEES", chemin_sans_bareme()); p.start(); self.addCleanup(p.stop)
        super().setUp()
