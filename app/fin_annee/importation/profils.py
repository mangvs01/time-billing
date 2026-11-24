# COPIE (BFA-F1, 18/11/2026) de /root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/profils.py — dépôt Akin Finances au commit 1cae42d, sha256 de l'original 5a58bf93db5adeff…
# Copie, pas dépendance : adaptations éventuelles listées dans docs/FIN-ANNEE-F1.md (section « Origine des copies »).
"""Profils de banque pour l'import générique (étape 1, usage réel sur le Mac du coffre).

Un profil est un petit fichier JSON, un par banque, que le propriétaire écrit ou corrige lui-même (aucun code à toucher). Il dit comment lire
l'export de SA banque : format (csv, ofx, camt053), compte interne, et pour le CSV : encodage, séparateur, colonnes, format de date, séparateur
décimal. Lecture STRICTE : une clé inconnue, un type faux ou une valeur hors liste est refusé avec un code (jamais d'exemple tiré d'un relevé).
Bibliothèque standard uniquement ; compatible Python 3.9."""
import json
import re
from dataclasses import dataclass, field

from .modele import ErreurFormat

FORMATS = ("csv", "ofx", "camt053")
ENCODAGES = ("utf-8", "utf-8-sig", "cp1252", "latin-1")
SEPARATEURS = (";", ",", "\t", "|")
ROLES_COLONNES = ("date", "valeur", "libelle", "contrepartie", "montant", "debit", "credit", "devise", "solde", "sous_montant")   # ADAPTATION F1 : « sous_montant » (lignes de détail d'une écriture groupée)
ROLES_PREAMBULE = ("iban", "solde_ouverture", "solde_cloture", "devise", "periode_debut", "periode_fin")   # ADAPTATION F1 : lignes « clé;valeur » avant l'en-tête
RE_IDENTIFIANT = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}\Z")
RE_DEVISE = re.compile(r"[A-Z]{3}\Z")
RE_FORMAT_DATE = re.compile(r"(?:%[dmYy]|[-./ ])+\Z")
CLES_COMMUNES = {"format", "compte", "devise", "comptes", "commentaire"}
CLES_CSV = {"encodage", "separateur", "lignes_a_ignorer", "sans_entete", "colonnes", "format_date", "decimal", "signe_inverse", "entete_auto", "preambule", "debit_signe_libre", "colonnes_optionnelles"}


@dataclass(frozen=True)
class ProfilBanque:
    banque: str
    format: str
    compte: str = ""                                   # identifiant interne du compte (cc-principal…), jamais l'IBAN
    devise: str = "CHF"
    comptes: dict = field(default_factory=dict)        # OFX : ACCTID -> identifiant interne ; camt.053 : IBAN sans espaces -> identifiant interne
    # --- CSV seulement
    encodage: str = "utf-8"
    separateur: str = ";"
    lignes_a_ignorer: int = 0                          # lignes AVANT l'en-tête (préambule de la banque)
    sans_entete: bool = False                          # vrai : les colonnes sont désignées par leur numéro (0 = première)
    colonnes: dict = field(default_factory=dict)       # rôle -> nom d'en-tête (str), numéro (int) ou liste de noms (libellé seulement)
    formats_date: tuple = ()                           # ex. ("%d.%m.%Y",) ; jour, mois et année exactement une fois chacun
    decimal: str = ","
    signe_inverse: bool = False                        # vrai : les dépenses sont écrites positives (carte de crédit)
    # --- ADAPTATION F1 (export UBS e-banking : préambule « clé;valeur », colonnes Débit/Crédit, lignes de détail)
    entete_auto: bool = False                          # vrai : l'en-tête est la première ligne qui porte TOUS les noms de colonnes (préambule de longueur variable)
    preambule: dict = field(default_factory=dict)      # rôle (ROLES_PREAMBULE) -> libellés possibles de la ligne « clé;valeur » du préambule
    debit_signe_libre: bool = False                    # vrai : une colonne Débit peut être écrite avec ou sans « - » (le contrôle des soldes tranche)
    optionnelles: tuple = ()                           # ADAPTATION BFA-UBS-CSV : rôles de colonnes qui peuvent manquer dans l'en-tête (valeur, devise, solde, sous_montant)


def _texte(d, cle, defaut=None):
    v = d.get(cle, defaut)
    if not isinstance(v, str):
        raise ErreurFormat("profil_type_invalide")
    return v


def _formats_date(valeur):
    liste = [valeur] if isinstance(valeur, str) else valeur
    if not isinstance(liste, list) or not liste or not all(isinstance(x, str) for x in liste):
        raise ErreurFormat("profil_format_date_invalide")
    for f in liste:
        if not RE_FORMAT_DATE.match(f) or any(f.count(d) != 1 for d in ("%d", "%m")) or (f.count("%Y") + f.count("%y")) != 1:
            raise ErreurFormat("profil_format_date_invalide")
    return tuple(liste)


def _colonnes(valeur, sans_entete):
    if not isinstance(valeur, dict) or not valeur:
        raise ErreurFormat("profil_colonnes_invalides")
    sortie = {}
    for role, spec in valeur.items():
        if role not in ROLES_COLONNES:
            raise ErreurFormat("profil_colonne_inconnue")
        if role == "libelle" and isinstance(spec, list):
            if not spec or not all(isinstance(x, (int if sans_entete else str)) and not isinstance(x, bool) for x in spec):
                raise ErreurFormat("profil_colonnes_invalides")
            sortie[role] = tuple(spec)
            continue
        attendu = int if sans_entete else str
        if isinstance(spec, bool) or not isinstance(spec, attendu) or (attendu is int and spec < 0) or (attendu is str and not spec.strip()):
            raise ErreurFormat("profil_colonnes_invalides")
        sortie[role] = (spec,) if role == "libelle" else spec
    if "date" not in sortie or "libelle" not in sortie:
        raise ErreurFormat("profil_colonnes_incompletes")
    a_montant, a_dc = "montant" in sortie, "debit" in sortie or "credit" in sortie
    if a_montant == a_dc or (a_dc and ("debit" not in sortie or "credit" not in sortie)):
        raise ErreurFormat("profil_montant_ambigu")          # soit « montant », soit « debit » ET « credit »
    return sortie


def _preambule(valeur):
    if not isinstance(valeur, dict):
        raise ErreurFormat("profil_preambule_invalide")
    sortie = {}
    for role, noms in valeur.items():
        if role not in ROLES_PREAMBULE or not isinstance(noms, list) or not noms or not all(isinstance(n, str) and n.strip() for n in noms):
            raise ErreurFormat("profil_preambule_invalide")
        sortie[role] = tuple(noms)
    return sortie


def _optionnelles(valeur, colonnes):
    roles_ok = {"valeur", "devise", "solde", "sous_montant", "contrepartie"}
    if not isinstance(valeur, list) or not all(isinstance(r, str) and r in roles_ok for r in valeur):
        raise ErreurFormat("profil_valeur_invalide")
    return tuple(r for r in valeur if r in colonnes)


def charger_profil(octets, banque):
    """`octets` : contenu du fichier JSON ; `banque` : nom du profil (= nom du fichier sans .json). Erreurs = codes `ErreurFormat`."""
    if not isinstance(banque, str) or not RE_IDENTIFIANT.match(banque):
        raise ErreurFormat("profil_nom_invalide")
    try:
        d = json.loads(octets.decode("utf-8"), parse_constant=lambda _c: (_ for _ in ()).throw(ValueError("constante")))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ErreurFormat("profil_illisible") from None
    if not isinstance(d, dict):
        raise ErreurFormat("profil_illisible")
    fmt = _texte(d, "format", "")
    if fmt not in FORMATS:
        raise ErreurFormat("profil_format_invalide")
    permises = CLES_COMMUNES | (CLES_CSV if fmt == "csv" else set())
    if set(d) - permises:
        raise ErreurFormat("profil_cle_inconnue")
    compte = _texte(d, "compte", "")
    devise = _texte(d, "devise", "CHF")
    comptes = d.get("comptes", {})
    if not isinstance(comptes, dict):
        raise ErreurFormat("profil_type_invalide")
    if compte and not RE_IDENTIFIANT.match(compte):
        raise ErreurFormat("profil_compte_invalide")
    if not RE_DEVISE.match(devise):
        raise ErreurFormat("profil_devise_invalide")
    cartes = {}
    for cle, val in comptes.items():
        if not isinstance(cle, str) or not isinstance(val, str) or not RE_IDENTIFIANT.match(val) or not re.fullmatch(r"[A-Za-z0-9 ._-]{1,40}", cle):
            raise ErreurFormat("profil_comptes_invalides")
        cartes[cle.replace(" ", "").upper()] = val
    if not compte and not cartes:
        raise ErreurFormat("profil_compte_absent")
    base = dict(banque=banque, format=fmt, compte=compte, devise=devise, comptes=cartes)
    if fmt != "csv":
        return ProfilBanque(**base)
    encodage = _texte(d, "encodage", "utf-8")
    separateur = _texte(d, "separateur", ";")
    decimal = _texte(d, "decimal", ",")
    ignorer, sans_entete, inverse = d.get("lignes_a_ignorer", 0), d.get("sans_entete", False), d.get("signe_inverse", False)
    if encodage not in ENCODAGES or separateur not in SEPARATEURS or decimal not in (".", ","):
        raise ErreurFormat("profil_valeur_invalide")
    if isinstance(ignorer, bool) or not isinstance(ignorer, int) or not 0 <= ignorer <= 100 or not isinstance(sans_entete, bool) or not isinstance(inverse, bool):
        raise ErreurFormat("profil_valeur_invalide")
    if "format_date" not in d:
        raise ErreurFormat("profil_format_date_invalide")
    auto, libre = d.get("entete_auto", False), d.get("debit_signe_libre", False)
    if not isinstance(auto, bool) or not isinstance(libre, bool):
        raise ErreurFormat("profil_valeur_invalide")
    preambule = _preambule(d.get("preambule", {}))
    colonnes = _colonnes(d.get("colonnes"), sans_entete)
    optionnelles = _optionnelles(d.get("colonnes_optionnelles", []), colonnes)
    return ProfilBanque(optionnelles=optionnelles, entete_auto=auto, preambule=preambule, debit_signe_libre=libre, encodage=encodage, separateur=separateur, lignes_a_ignorer=ignorer, sans_entete=sans_entete,
                        colonnes=colonnes, formats_date=_formats_date(d["format_date"]), decimal=decimal,
                        signe_inverse=inverse, **base)
