"""Lecture d'un relevé UBS (octets) : détection du format, profil CSV UBS, contrôles. Aucune écriture, aucun réseau, aucune donnée dans les erreurs (codes seuls).

CSV (format conseillé, BILL-RC53 : le camt.053 n'est pas disponible pour le propriétaire) : d'abord les profils JSON ubs-fr / ubs-en / ubs-de (structure du
nouvel e-banking confirmée le 29/11 sur 10 vrais exports, valeurs masquées) ; sinon les colonnes sont reconnues par leurs TITRES (`csv_detecte` : italien,
ancien e-banking, « Mouvements », UTF-16, tabulations…) ; sinon une association de colonnes choisie par la personne (« Associer les colonnes ») et gardée
pour le compte. PDF : relevé de compte UBS avec couche de texte (`releve_pdf`). camt.053 : parseur d'Akin (DOCTYPE et entités refusés), toujours accepté.
Le compte du fichier est reconnu par l'empreinte de son IBAN ; ensuite il est remplacé par l'identifiant interne « ubs » (l'IBAN n'entre dans aucune clé
de déduplication). Un fichier qui ne porte AUCUN IBAN n'est lu que si la personne a confirmé que c'est bien le relevé du compte attendu."""
import os
from collections import Counter
from dataclasses import dataclass, field, replace

from . import iban as ibanlib
from . import csv_detecte, releve_pdf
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
             "fichier_trop_volumineux", "compte_absent", "devise_incoherente", "solde_preambule_illisible"}
CODES_LIGNE = {"montant_absent", "montant_illisible", "montant_trop_grand", "date_illisible", "date_hors_plage", "signe_contradictoire", "debit_et_credit", "libelle_absent",
               "devise_invalide"}
CODES_PDF = {"pdf_illisible", "pdf_sans_texte", "pdf_protege", "pdf_tableau_introuvable", "pdf_trop_de_pages", "fichier_trop_volumineux", "aucune_ligne",
             "montant_illisible", "date_illisible"}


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


def lire(octets, iban_attendu=None, association=None, compte_confirme=False):
    """octets -> Lu. Lève Refus (codes) si le fichier est refusé. `iban_attendu` : empreinte de l'IBAN configuré ; un camt.053 qui contient plusieurs comptes
    n'est lu que pour ce compte (les autres sont écartés et signalés), et refusé s'il ne le contient pas ou si aucun compte n'est attendu.
    `association` : colonnes associées gardées pour le compte (`csv_detecte.association_depuis_texte`), appliquées seulement à un CSV qui porte exactement
    les mêmes titres. `compte_confirme` : la personne a coché « c'est bien le relevé du compte attendu » (utile seulement si le fichier ne porte aucun IBAN)."""
    if not octets or not octets.strip():
        raise Refus(("fichier_vide", 1))
    if len(octets) > TAILLE_MAX:
        raise Refus(("fichier_trop_volumineux", 1))
    if octets[:5] == b"%PDF-":
        return _pdf(octets, compte_confirme)
    if octets[:4] == b"PK\x03\x04":
        raise Refus(("format_inconnu", 1))
    if csv_detecte.est_utf16(octets):                  # BILL-RC53 : export ré-enregistré en « Unicode » : relu en UTF-8, l'empreinte reste celle du fichier déposé
        try:
            texte = csv_detecte.decoder(octets)
        except ErreurFormat:
            raise Refus(("encodage_incorrect", 1)) from None
        if "\x00" in texte:
            raise Refus(("format_inconnu", 1))
        return _csv(texte.encode("utf-8-sig"), octets, association, compte_confirme)
    if b"\x00" in octets[:4096]:
        raise Refus(("format_inconnu", 1))
    return _camt(octets, iban_attendu) if _debut(octets) == b"<" else _csv(octets, octets, association, compte_confirme)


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


def _csv(octets, origine=None, association=None, compte_confirme=False):
    """Essaie chaque encodage (UTF-8 avec ou sans BOM, puis Windows-1252), chaque modèle UBS et chaque séparateur (; puis ,) : le premier dont la ligne des titres
    est reconnue gagne. Sinon (BILL-RC53) : colonnes reconnues par leurs titres, ou associées par la personne. Sans titres reconnus le fichier est refusé
    (code `profil_ubs_non_reconnu`) et l'écran propose « Associer les colonnes ». `origine` : octets déposés (empreinte du fichier)."""
    origine = octets if origine is None else origine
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
        return _csv_detecte(octets, origine, association, compte_confirme, mal_forme)
    if lecture.rejets:
        raise Refus(*sorted(Counter(c for _, c in lecture.rejets).items()))
    r, pre = lecture.releve, lecture.preambule
    if not pre.get("iban"):
        try:                                           # BILL-RC53 : ancien e-banking (IBAN répété sur chaque ligne, pas de préambule) : lu par les titres
            d = csv_detecte.lire_csv_detecte(octets)
        except ErreurFormat:
            d = None
        if d is not None and d.iban:
            return _terminer(d.releve, "csv", d.dialecte, origine, d.ignorees, list(d.avertissements), d.iban, compte_confirme)
    try:
        profil_obj = _profil(profil, "utf-8-sig")
        # BILL-RC53 : un solde de préambule VIDE est absent (les vrais exports UBS laissent souvent « Solde initial:;; ») ; chaque solde présent est contrôlé
        if pre.get("solde_ouverture"):
            r = replace(r, solde_ouverture=montant_strict(pre["solde_ouverture"], profil_obj.decimal), origine_soldes="fichier")
        if pre.get("solde_cloture"):
            r = replace(r, solde_cloture=montant_strict(pre["solde_cloture"], profil_obj.decimal), origine_soldes="fichier")
    except ErreurLigne:
        raise Refus(("solde_preambule_illisible", 1)) from None
    if pre.get("devise") and pre["devise"].strip().upper() != r.devise:
        raise Refus(("devise_incoherente", 1))
    return _terminer(r, "csv", profil, origine, lecture.ignorees, list(lecture.avertissements), pre.get("iban", ""), compte_confirme)


def _terminer(r, fmt, version, origine, ignorees, avertissements, iban_texte, compte_confirme, soldes_obligatoires=False):
    """Contrôles communs CSV / PDF : compte (IBAN ou confirmation), équilibre des soldes, chaîne des soldes -> Lu."""
    iban_texte = ibanlib.normaliser(iban_texte or "")
    if not iban_texte and not compte_confirme:
        raise Refus(("iban_absent", 1))
    if not iban_texte:
        avertissements.append("compte_confirme_sans_iban")
    resultats = verifier_chaine(_unifier([r]))
    controle = resultats[0][1]
    if controle.statut == "rejete":
        raise Refus(*sorted(Counter(m.split(":")[0] for m in controle.motifs).items()))
    if soldes_obligatoires and controle.statut != "ok":
        raise Refus(("pdf_soldes_absents", 1))
    rr = resultats[0][0]
    return Lu(fmt, version, sha256(origine), r.devise, rr.transactions, rr.solde_ouverture, rr.solde_cloture, rr.periode_debut, rr.periode_fin,
              "ok" if controle.statut == "ok" else "non_verifiable", ignorees, avertissements, ibanlib.empreinte(iban_texte) if iban_texte else None)


def _csv_detecte(octets, origine, association, compte_confirme, mal_forme):
    """BILL-RC53 : aucun profil n'a reconnu la ligne des titres -> colonnes reconnues par leurs titres, ou association gardée pour le compte."""
    try:
        d = csv_detecte.lire_csv_detecte(octets, association)
    except ErreurFormat as e:
        c = str(e)
        if c == "entete_non_reconnu":
            raise Refus(("csv_mal_forme" if mal_forme else "profil_ubs_non_reconnu", 1)) from None
        if c.startswith("ligne:"):
            c = c[len("ligne:"):]
            raise Refus((c if c in CODES_LIGNE else "format_illisible", 1)) from None
        raise Refus((c if c in CODES_CSV else "format_illisible", 1)) from None
    return _terminer(d.releve, "csv", d.dialecte, origine, d.ignorees, list(d.avertissements), d.iban, compte_confirme)


def _pdf(octets, compte_confirme=False):
    """BILL-RC53 : relevé de compte UBS en PDF avec texte. Sans soldes (ouverture ET clôture) il est refusé : rien ne permettrait de vérifier la lecture."""
    try:
        l = releve_pdf.lire_releve_pdf(octets)
    except ErreurFormat as e:
        c = str(e)
        raise Refus((c if c in CODES_PDF else "pdf_illisible", 1)) from None
    except (ValueError, ArithmeticError, RecursionError):
        raise Refus(("pdf_illisible", 1)) from None
    return _terminer(l.releve, "pdf", "pdf-ubs-" + l.source, octets, 0, list(l.avertissements), l.iban, compte_confirme, soldes_obligatoires=True)
