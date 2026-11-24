# COPIE (BFA-F1, 18/11/2026) de /root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/normalisation.py — dépôt Akin Finances au commit 1cae42d, sha256 de l'original bd5e65ec9a6cba3a…
# Copie, pas dépendance : adaptations éventuelles listées dans docs/FIN-ANNEE-F1.md (section « Origine des copies »).
"""Nettoyage des libellés, extraction de la référence QR, clé et rang de déduplication."""
import hashlib
import re
import unicodedata
from dataclasses import replace

from .montants import qrr_valide

# préfixes de mode de paiement retirés du libellé (profil par banque : étendre cette liste, jamais copier de ligne réelle)
PREFIXES = [("achat carte débit", "carte"), ("achat carte de débit", "carte"), ("paiement par carte", "carte"),
            ("prélèvement lsv", "lsv"), ("prélèvement direct", "lsv"), ("ordre permanent", "ordre_permanent"),
            ("paiement qr-facture", "qr"), ("paiement qr", "qr"), ("twint", "twint")]
_QRR = re.compile(r"(?<!\d)\d{27}(?!\d)")
_MOT_REF = re.compile(r"(?:\b(?:REF|Ref|Réf|Référence|Reference)\b\.?\s*:?\s*)$")


def sha256(donnees):
    return hashlib.sha256(donnees).hexdigest()


def espaces(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", s or "")).strip()


def nettoyer(libelle_brut):
    """-> (libellé nettoyé, mode | None, référence QRR | None). Une séquence de 27 chiffres n'est une référence que si sa clé est valide."""
    s = espaces(libelle_brut)
    mode = None
    bas = s.casefold()
    for p, m in PREFIXES:
        if bas.startswith(p) and (len(s) == len(p) or s[len(p)] in " :-"):
            s, mode = s[len(p):].lstrip(" :-"), m
            break
    ref = None
    for trouve in _QRR.finditer(s):
        if qrr_valide(trouve.group()):
            ref = trouve.group()
            avant = _MOT_REF.sub("", s[:trouve.start()])
            s = avant + " " + s[trouve.end():]
            break
    return espaces(s), mode, ref


def cle_dedup(compte, date, montant, libelle, reference):
    return "|".join([compte, date, str(montant), unicodedata.normalize("NFC", libelle).casefold(), reference or ""])


def finaliser(transactions):
    """Pose clé et rang : le rang compte les occurrences d'une même clé dans l'ordre du fichier. Deux achats identiques
    le même jour restent deux transactions (rang 1 et 2) ; rien n'est supprimé."""
    vus, sortie = {}, []
    for i, t in enumerate(transactions, 1):
        cle = cle_dedup(t.compte, t.date, t.montant_centimes, t.libelle, t.reference)
        vus[cle] = vus.get(cle, 0) + 1
        sortie.append(replace(t, cle_dedup=cle, rang_jour=vus[cle], position=i))
    return sortie
