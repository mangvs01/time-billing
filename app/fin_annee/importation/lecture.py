"""Lecture d'un relevé UBS (octets) : détection du format, profil CSV UBS, contrôles. Aucune écriture, aucun réseau, aucune donnée dans les erreurs (codes seuls).

camt.053 : parseur d'Akin (DOCTYPE et entités refusés, 50 Mo). CSV : profils JSON ubs-fr / ubs-en / ubs-de (« À CONFIRMER SUR UN VRAI RELEVÉ UBS » : écrits d'après la
documentation publique, aucun fichier réel n'a été vu). Le compte du fichier est reconnu par l'empreinte de son IBAN ; ensuite il est remplacé par l'identifiant
interne « ubs » (l'IBAN n'entre dans aucune clé de déduplication)."""
import os
from collections import Counter
from dataclasses import dataclass, field, replace

from . import iban as ibanlib
from .camt053 import parse_camt053
from .csv_profil import ErreurLigne, lire_csv_profil, montant_strict
from .integrite import verifier_chaine
from .modele import ErreurFormat
from .normalisation import finaliser, sha256
from .profils import charger_profil

COMPTE = "ubs"
TAILLE_MAX = 10 * 1024 * 1024        # le dépôt par navigateur est de toute façon borné par l'application
DOSSIER_PROFILS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profils")
PROFILS_UBS = ("ubs-fr", "ubs-en", "ubs-de", "ubs-fr-montant", "ubs-en-montant", "ubs-de-montant")   # Débit/Crédit en deux colonnes, puis une colonne de montant signée
SEPARATEURS = (";", ",")                                                      # essayés dans cet ordre (la ligne des titres décide)
ENCODAGES = ("utf-8-sig", "cp1252")

# Messages du parseur camt d'Akin (phrases) -> codes stables. Tout message inconnu devient « format_illisible » : jamais de texte du fichier.
CODES_CAMT = {"fichier trop volumineux": "fichier_trop_volumineux", "fichier_trop_volumineux": "fichier_trop_volumineux", "DOCTYPE/entité refusé": "xml_entite_refusee",
              "XML mal formé": "xml_mal_forme", "ce n'est pas un camt.053": "pas_camt053", "compte absent": "compte_absent", "montant illisible": "montant_illisible",
              "montant absent": "montant_illisible", "date illisible": "date_illisible", "date invalide": "date_illisible", "date comptable absente": "date_illisible",
              "sens CRDT/DBIT absent": "sens_absent", "aucun relevé dans le fichier": "aucun_releve"}
CODES_CSV = {"ligne_trop_longue", "colonne_absente", "colonne_ambigue", "entete_absent", "encodage_incorrect", "octets_nuls", "csv_mal_forme", "trop_de_lignes", "aucune_ligne",
             "fichier_trop_volumineux", "compte_absent"}


class Refus(Exception):
    """Fichier refusé en entier. `codes` : liste de (code, nombre) ; jamais de contenu."""
    def __init__(self, *codes):
        super().__init__(",".join(c for c, _ in codes))
        self.codes = list(codes)


@dataclass
class Lu:
    format: str
    version: str
    sha256: str
    devise: str
    transactions: list
    solde_ouverture: object
    solde_cloture: object
    periode_debut: object
    periode_fin: object
    controle: str                                     # "ok" | "non_verifiable"
    ignorees: int = 0
    avertissements: list = field(default_factory=list)
    iban_empreinte: object = None


def _code(e):
    return CODES_CAMT.get(str(e), "format_illisible")


def _profil(nom, encodage):
    with open(os.path.join(DOSSIER_PROFILS, nom + ".json"), "rb") as f:
        return replace(charger_profil(f.read(), nom), encodage=encodage)


def _debut(octets):
    t = octets[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
    return t[:1]


def lire(octets, iban_attendu=None):
    """octets -> Lu. Lève Refus (codes) si le fichier est refusé. `iban_attendu` : empreinte de l'IBAN configuré ; un camt.053 qui contient plusieurs comptes
    n'est lu que pour ce compte (les autres sont écartés et signalés), et refusé s'il ne le contient pas ou si aucun compte n'est attendu."""
    if not octets or not octets.strip():
        raise Refus(("fichier_vide", 1))
    if len(octets) > TAILLE_MAX:
        raise Refus(("fichier_trop_volumineux", 1))
    if octets[:2] in (b"\xff\xfe", b"\xfe\xff"):
        raise Refus(("encodage_utf16", 1))
    if octets[:5] == b"%PDF-" or octets[:4] == b"PK\x03\x04" or b"\x00" in octets[:4096]:
        raise Refus(("format_inconnu", 1))
    return _camt(octets, iban_attendu) if _debut(octets) == b"<" else _csv(octets)


def _unifier(releves):
    """Remplace l'IBAN de chaque relevé par l'identifiant interne et refait clés et rangs (l'IBAN ne reste dans aucune clé)."""
    sortie = []
    for r in releves:
        txs = finaliser([replace(t, compte=COMPTE) for t in r.transactions])
        sortie.append(replace(r, compte=COMPTE, transactions=txs))
    return sortie


def _camt(octets, iban_attendu=None):
    try:
        releves = parse_camt053(octets)
    except ErreurFormat as e:
        raise Refus((_code(e), 1)) from None
    except (ValueError, ArithmeticError, RecursionError):
        raise Refus(("format_illisible", 1)) from None
    ibans = {ibanlib.empreinte(r.compte) for r in releves}
    avert = []
    if len(ibans) > 1:
        if iban_attendu is None:
            raise Refus(("plusieurs_comptes", 1))
        if iban_attendu not in ibans:
            raise Refus(("iban_inattendu", 1))
        releves = [r for r in releves if ibanlib.empreinte(r.compte) == iban_attendu]
        ibans = {iban_attendu}
        avert.append("autres_comptes_ecartes")
    ibans_valides = all(ibanlib.valide(r.compte) for r in releves)
    empreinte_iban = ibans.pop()
    releves = _unifier(releves)
    devise = {r.devise for r in releves}
    if len(devise) != 1:
        raise Refus(("devise_incoherente", 1))
    resultats = verifier_chaine(releves)
    motifs = Counter(m.split(":")[0] for _, c in resultats if c.statut == "rejete" for m in c.motifs)
    if motifs:
        raise Refus(*sorted(motifs.items()))
    releves_tries = sorted((r for r, _ in resultats), key=lambda r: (r.periode_debut or "", r.periode_fin or ""))
    verifiable = all(c.statut == "ok" for _, c in resultats)
    txs = [t for r in releves_tries for t in r.transactions]
    txs = finaliser([replace(t, position=i) for i, t in enumerate(txs, 1)])       # un seul rang par clé sur tout le fichier
    debuts = [r.periode_debut for r in releves_tries if r.periode_debut]; fins = [r.periode_fin for r in releves_tries if r.periode_fin]
    if not ibans_valides:
        avert.append("iban_forme_inhabituelle")
    return Lu("camt053", releves[0].version or "", sha256(octets), devise.pop(), txs,
              releves_tries[0].solde_ouverture if verifiable else None, releves_tries[-1].solde_cloture if verifiable else None,
              min(debuts) if debuts else None, max(fins) if fins else None, "ok" if verifiable else "non_verifiable",
              sum(r.ignorees for r in releves), avert, empreinte_iban)


def _csv(octets):
    """Essaie chaque encodage (UTF-8 avec ou sans BOM, puis Windows-1252), chaque modèle UBS et chaque séparateur (; puis ,) : le premier dont la ligne des titres
    est reconnue gagne. Rien n'est deviné : sans titres reconnus le fichier est refusé."""
    lecture, profil, mal_forme = None, None, False
    for enc in ENCODAGES:
        mauvais_encodage = False
        for nom in PROFILS_UBS:
            for sep in SEPARATEURS:
                try:
                    lecture = lire_csv_profil(octets, replace(_profil(nom, enc), separateur=sep))
                except ErreurFormat as e:
                    c = str(e)
                    if c == "encodage_incorrect":
                        mauvais_encodage = True
                        break
                    if c == "csv_mal_forme":
                        mal_forme = True
                        continue
                    if c in ("entete_absent", "colonne_absente"):
                        continue                              # ce modèle (langue, variante, séparateur) n'est pas le bon : on essaie le suivant
                    raise Refus((c if c in CODES_CSV else "format_illisible", 1)) from None
                profil = nom
                break
            if mauvais_encodage or lecture:
                break
        if lecture:
            break
    if lecture is None:
        raise Refus(("csv_mal_forme" if mal_forme else "profil_ubs_non_reconnu", 1))
    if lecture.rejets:
        raise Refus(*sorted(Counter(c for _, c in lecture.rejets).items()))
    r, pre = lecture.releve, lecture.preambule
    iban_texte = ibanlib.normaliser(pre.get("iban", ""))
    if not iban_texte:
        raise Refus(("iban_absent", 1))
    try:
        profil_obj = _profil(profil, "utf-8-sig")
        if "solde_ouverture" in pre and "solde_cloture" in pre:
            r = replace(r, solde_ouverture=montant_strict(pre["solde_ouverture"], profil_obj.decimal),
                        solde_cloture=montant_strict(pre["solde_cloture"], profil_obj.decimal), origine_soldes="fichier")
    except ErreurLigne:
        raise Refus(("solde_preambule_illisible", 1)) from None
    if pre.get("devise") and pre["devise"].strip().upper() != r.devise:
        raise Refus(("devise_incoherente", 1))
    resultats = verifier_chaine(_unifier([r]))
    controle = resultats[0][1]
    if controle.statut == "rejete":
        raise Refus(*sorted(Counter(m.split(":")[0] for m in controle.motifs).items()))
    rr = resultats[0][0]
    return Lu("csv", profil, r.sha256, r.devise, rr.transactions, rr.solde_ouverture, rr.solde_cloture, rr.periode_debut, rr.periode_fin,
              "ok" if controle.statut == "ok" else "non_verifiable", lecture.ignorees, list(lecture.avertissements),
              ibanlib.empreinte(iban_texte))
