# COPIE ADAPTÉE (BFA-F3, 19/11/2026) de /root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/categorisation.py — dépôt Akin Finances au commit 1cae42d, sha256 de l'original 5da08c5a70fffb25…
# Copie, pas dépendance. Moteur conservé (règles déclaratives qr | marchand | regex | mot_cle, priorité, sens, bornes de montant, exceptions « sauf », file « à valider », proposer_regle).
# ADAPTATIONS F3 (listées dans docs/FIN-ANNEE-F3.md) : (1) « catégorie » = numéro de COMPTE du plan comptable (le dict `categories` est le plan : compte -> Compte) ; (2) IA locale SUPPRIMÉE
# (FournisseurIA, Suggestion, _suggerer) : aucune IA, règles seulement ; (3) champ de règle `a_confirmer` : la règle ne fait que PROPOSER, l'humain confirme (salaires, impôts, privé…) ;
# (4) `forfait` retiré (alerte de frais de ménage) ; (5) seuil « grosse dépense » : un débit de charge au-dessus du seuil passe en « à valider » (charge ou investissement ?) ; (6) source
# « rapprochement » ajoutée côté service (encaissement relié à une facture) ; (7) `proposer_regle` choisit la contrepartie si elle existe, et le libellé sinon ; (8) `categoriser` ne reçoit plus d'IA.
# ADAPTATION BILL-RC54 (01/12/2026) : (9) type de règle « tiers » (motif « iban:<empreinte> » ou « nom:<nom normalisé> ») cherché par INDEX (une règle par tiers, des centaines
# possibles) ; il ne change pas l'ordre des autres règles (priorité puis type puis identifiant) ; (10) champ `sans_seuil` : une règle posée par un classement humain (même tiers
# -> même compte) n'est pas retenue par le seuil « grosse dépense » (l'humain a déjà répondu « charge » pour ce tiers).
"""Catégorisation : règles déclaratives (fichier versionné + règles apprises) -> validation humaine.

Garanties :
- `categorie` (un numéro de compte) n'est fixée que par une règle sûre ou par l'humain (`source` = "regle" | "humain") ; une règle `a_confirmer` n'écrit que `categorie_proposee`.
- Aucun appel réseau, aucune IA.
- Les journaux (`resume_journal`) ne contiennent que des compteurs et des identifiants de règles."""
import functools
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Optional

from ..importation.modele import ErreurFormat

TYPES_REGLE = ("qr", "marchand", "regex", "mot_cle", "tiers")   # ordre de départage à priorité égale
SENS = (None, "debit", "credit")
LONGUEUR_MAX_REGEX = 200
NATURES = ("actif", "passif", "produit", "charge", "mixte", "cloture")


@functools.lru_cache(maxsize=65536)      # BFA-PERF : fonction pure (texte -> texte) appelée des milliers de fois par classement (chaque règle x chaque mouvement) ; mêmes résultats, calculés une fois
def plier(s):
    """Texte comparable : sans accents, minuscules, espaces simples."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s.casefold()).strip()


@dataclass(frozen=True)
class Compte:
    numero: str
    libelle: str
    nature: str                      # actif | passif | produit | charge | mixte | cloture


@dataclass(frozen=True)
class Condition:
    type: str
    motif: str


@dataclass(frozen=True)
class Regle:
    id: str
    priorite: int
    type: str
    motif: str
    categorie: str                   # numéro de compte
    sens: Optional[str] = None       # "debit" | "credit" | None
    montant_min: Optional[int] = None   # valeur absolue en centimes, incluse
    montant_max: Optional[int] = None
    sauf: tuple = ()                 # exceptions : si l'une correspond, la règle est ignorée
    a_confirmer: bool = False        # la règle PROPOSE ; l'humain confirme (cas qui exigent l'humain)
    active: bool = True
    commentaire: str = ""
    sans_seuil: bool = False         # BILL-RC54 : règle « même tiers » posée par l'humain : le seuil « grosse dépense » ne la retient pas


@dataclass(frozen=True)
class Regles:
    version: int
    empreinte: str                   # SHA-256 du fichier de règles : trace de la version appliquée
    categories: dict                 # numéro -> Compte (le plan comptable)
    regles: tuple                    # triées par évaluation (sans les règles « tiers »)
    tiers: dict = field(default_factory=dict, compare=False)   # BILL-RC54 : motif « iban:… » / « nom:… » -> règles « tiers » triées

    def avec_regle(self, regle):
        """Nouvel ensemble avec une règle en plus (une proposition acceptée par l'humain). Ne modifie aucun fichier."""
        if any(r.id == regle.id for r in self.regles):
            raise ErreurFormat("regle_identifiant_en_double")
        _verifier_regle(regle, self.categories)
        return replace(self, regles=_trier(self.regles + (regle,)))


def _trier(regles):
    return tuple(sorted(regles, key=lambda r: (r.priorite, TYPES_REGLE.index(r.type), r.id)))


def _verifier_condition(type_, motif):
    if type_ not in TYPES_REGLE:
        raise ErreurFormat("regle_type_inconnu")
    if not isinstance(motif, str) or not motif.strip():
        raise ErreurFormat("regle_motif_vide")
    if type_ == "regex":
        if len(motif) > LONGUEUR_MAX_REGEX:
            raise ErreurFormat("regle_regex_trop_longue")
        try:
            re.compile(motif)
        except re.error:
            raise ErreurFormat("regle_regex_invalide") from None


def _verifier_regle(r, categories):
    _verifier_condition(r.type, r.motif)
    if r.categorie not in categories:
        raise ErreurFormat("regle_compte_inconnu")
    if r.sens not in SENS:
        raise ErreurFormat("regle_sens_invalide")
    if not isinstance(r.priorite, int) or isinstance(r.priorite, bool):
        raise ErreurFormat("regle_priorite_invalide")
    for c in r.sauf:
        _verifier_condition(c.type, c.motif)


def regle_depuis_dict(d):
    return Regle(id=d["id"], priorite=d["priorite"], type=d["type"], motif=d["motif"], categorie=d["compte"],
                 sens=d.get("sens"), montant_min=d.get("montant_min"), montant_max=d.get("montant_max"),
                 sauf=tuple(Condition(c["type"], c["motif"]) for c in d.get("sauf", ())),
                 a_confirmer=bool(d.get("a_confirmer", False)), active=bool(d.get("active", True)), commentaire=d.get("commentaire", ""))


def charger_regles(donnees, comptes, supplementaires=()):
    """`donnees` : octets du fichier JSON de règles ; `comptes` : dict numéro -> Compte ; `supplementaires` : règles (Regle) apprises, déjà validées par l'humain.
    Les erreurs sont des codes, sans contenu du fichier."""
    try:
        doc = json.loads(donnees.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ErreurFormat("regles_illisibles") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("version"), int):
        raise ErreurFormat("regles_version_absente")
    try:
        regles = []
        for d in doc["regles"]:
            r = regle_depuis_dict(d)
            _verifier_regle(r, comptes)
            regles.append(r)
    except (KeyError, TypeError):
        raise ErreurFormat("regles_structure_invalide") from None
    regles.extend(supplementaires)
    if len({r.id for r in regles}) != len(regles):
        raise ErreurFormat("regle_identifiant_en_double")
    for r in supplementaires:
        _verifier_regle(r, comptes)
    index = {}
    for r in _trier([r for r in regles if r.type == "tiers"]):
        index.setdefault(r.motif, []).append(r)
    return Regles(doc["version"], hashlib.sha256(donnees).hexdigest(), dict(comptes), _trier([r for r in regles if r.type != "tiers"]),
                  {k: tuple(v) for k, v in index.items()})


def _texte(t):
    return "%s | %s" % (t.libelle, t.contrepartie or "")


@functools.lru_cache(maxsize=4096)
def _regex(motif):
    return re.compile(motif, re.IGNORECASE)


def cles_tiers(t):
    """Motifs « tiers » qui désignent le tiers d'un mouvement : son IBAN (empreinte) d'abord, puis son nom normalisé."""
    out = []
    if getattr(t, "tiers_iban", None):
        out.append("iban:" + t.tiers_iban)
    if getattr(t, "tiers_cle", None):
        out.append("nom:" + t.tiers_cle)
    return out


def _correspond(type_, motif, t):
    if type_ == "tiers":
        return motif in cles_tiers(t)
    if type_ == "qr":
        return bool(t.reference) and (t.reference.startswith(motif[:-1]) if motif.endswith("*") else t.reference == motif)
    if type_ == "marchand":
        m = plier(motif)
        return plier(t.libelle) == m or (t.contrepartie is not None and plier(t.contrepartie) == m)
    if type_ == "regex":
        return any(_regex(motif).search(x) for x in (t.libelle, t.contrepartie) if x)   # champ par champ : les ancres ^ $ restent utilisables
    return plier(motif) in plier(_texte(t))


def regle_applicable(r, t):
    if not r.active:
        return False
    if r.sens and (t.montant_centimes < 0) != (r.sens == "debit"):
        return False
    absolu = abs(t.montant_centimes)
    if (r.montant_min is not None and absolu < r.montant_min) or (r.montant_max is not None and absolu > r.montant_max):
        return False
    if not _correspond(r.type, r.motif, t):
        return False
    return not any(_correspond(c.type, c.motif, t) for c in r.sauf)


def _rang(r):
    return (r.priorite, TYPES_REGLE.index(r.type), r.id)


def appliquer_regles(regles, t):
    """-> première règle applicable (priorité puis type puis identifiant) ou None. Les règles « tiers » sont cherchées par index (BILL-RC54)."""
    meilleure = None
    for k in cles_tiers(t):
        for r in regles.tiers.get(k, ()):
            if regle_applicable(r, t) and (meilleure is None or _rang(r) < _rang(meilleure)):
                meilleure = r
                break
    for r in regles.regles:
        if meilleure is not None and _rang(r) >= _rang(meilleure):
            break
        if regle_applicable(r, t):
            return r
    return meilleure


@dataclass(frozen=True)
class Categorisation:
    transaction: str                          # identifiant du mouvement
    categorie: Optional[str] = None           # numéro de compte, fixé seulement par une règle sûre ou par l'humain
    source: Optional[str] = None              # "regle" | "humain" | None
    regle: Optional[str] = None
    categorie_proposee: Optional[str] = None  # proposition d'une règle `a_confirmer`, jamais appliquée seule
    etat: str = "a_valider"                   # "categorisee" | "a_valider" | "validee"
    motif: Optional[str] = None               # code : aucune_regle, confirmation_obligatoire, grosse_depense
    priorite_file: Optional[str] = None       # "confirmation" (une proposition existe) | "examen" (rien de proposé)


def _sens(t):
    return "debit" if t.montant_centimes < 0 else "credit"


def categoriser(transactions, regles, seuil_grosse_depense=None):
    """-> liste de Categorisation, dans l'ordre des transactions. Règle sûre -> classé ; règle `a_confirmer` ou grosse dépense -> proposition à valider ; sinon à examiner.
    seuil_grosse_depense : centimes (valeur absolue) à partir duquel un DÉBIT de compte de charge n'est jamais classé seul (charge ou investissement ?) ; None = pas de seuil."""
    sortie = []
    for t in transactions:
        r = appliquer_regles(regles, t)
        if r is None:
            sortie.append(Categorisation(t.identifiant, motif="aucune_regle", priorite_file="examen")); continue
        nature = regles.categories[r.categorie].nature
        if r.a_confirmer:
            sortie.append(Categorisation(t.identifiant, regle=r.id, categorie_proposee=r.categorie, motif="confirmation_obligatoire", priorite_file="confirmation"))
        elif seuil_grosse_depense is not None and t.montant_centimes < 0 and abs(t.montant_centimes) >= seuil_grosse_depense and nature == "charge" and not r.sans_seuil:
            sortie.append(Categorisation(t.identifiant, regle=r.id, categorie_proposee=r.categorie, motif="grosse_depense", priorite_file="confirmation"))
        else:
            sortie.append(Categorisation(t.identifiant, r.categorie, "regle", r.id, etat="categorisee"))
    return sortie


def valider(c, regles, categorie=None):
    """Décision de l'humain : `categorie` donnée = correction ; absente = acceptation de la proposition."""
    choix = categorie if categorie is not None else c.categorie_proposee
    if choix is None:
        raise ErreurFormat("validation_sans_categorie")
    if choix not in regles.categories:
        raise ErreurFormat("validation_compte_inconnu")
    return replace(c, categorie=choix, source="humain", etat="validee", motif=None, categorie_proposee=None)


def file_a_valider(resultats):
    """Mouvements en attente : d'abord ceux qui ont une proposition à confirmer, puis ceux sans proposition ; à égalité, l'identifiant."""
    ordre = {"confirmation": 0, "examen": 1}
    attente = [c for c in resultats if c.etat == "a_valider"]
    return sorted(attente, key=lambda c: (c.categorie_proposee is None, ordre.get(c.priorite_file, 2), c.transaction))


def motif_de_regle(t):
    """Texte sur lequel porte une règle apprise : la contrepartie si elle existe (c'est la plus stable), sinon le libellé nettoyé."""
    return (t.contrepartie or "").strip() or t.libelle


def proposer_regle(t, c_validee, id_regle, priorite=60):
    """Après une validation humaine, propose (sans l'appliquer) une règle `marchand`. L'humain l'accepte via `Regles.avec_regle` ou la refuse en l'ignorant."""
    if c_validee.etat != "validee":
        raise ErreurFormat("proposition_regle_sans_validation")
    return Regle(id=id_regle, priorite=priorite, type="marchand", motif=motif_de_regle(t), categorie=c_validee.categorie,
                 sens=_sens(t), commentaire="proposée après validation humaine")


def resume_journal(resultats):
    """Compteurs seuls : jamais de libellé, montant, compte ni identifiant de mouvement."""
    n = {"total": len(resultats), "regle": 0, "a_valider": 0, "validee": 0, "avec_proposition": 0, "sans_proposition": 0}
    regles = {}
    for c in resultats:
        if c.source == "regle":
            n["regle"] += 1
            regles[c.regle] = regles.get(c.regle, 0) + 1
        n["a_valider"] += c.etat == "a_valider"
        n["validee"] += c.etat == "validee"
        if c.etat == "a_valider":
            n["avec_proposition" if c.categorie_proposee else "sans_proposition"] += 1
    n["usages_regles"] = dict(sorted(regles.items()))
    return n
