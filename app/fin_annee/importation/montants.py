# COPIE (BFA-F1, 18/11/2026) de /root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/montants.py — dépôt Akin Finances au commit 1cae42d, sha256 de l'original cea7a7da6fea24bd…
# Copie, pas dépendance : adaptations éventuelles listées dans docs/FIN-ANNEE-F1.md (section « Origine des copies »).
"""Lecture de montants et de dates sans flottants. Les messages d'erreur ne reprennent pas la valeur lue."""
import datetime as dt
import re
import unicodedata

from .modele import ErreurFormat

DEVISES = {"CHF", "EUR", "USD", "GBP"}


def parse_montant(texte, decimal=None):
    """'1\\'234.50', '1.234,50', '-12,5', '(10.00)', '12.00-' -> centimes (int).
    Sans `decimal` : si les deux séparateurs sont présents, le dernier est décimal ; s'il n'y en a qu'un et qu'il est suivi de
    1 ou 2 chiffres, il est décimal ; suivi de 3 chiffres (ou répété), il sépare les milliers. Avec `decimal` ('.' ou ',') : imposé."""
    t = (texte or "").strip()
    for c in "    ":
        t = t.replace(c, "")
    for c in "'’`´":
        t = t.replace(c, "")
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    if t.endswith("-"):
        neg, t = True, t[:-1]
    if t.startswith("-"):
        neg, t = True, t[1:]
    elif t.startswith("+"):
        t = t[1:]
    if not t or not re.fullmatch(r"[0-9.,]+", t):             # chiffres ASCII seulement
        raise ErreurFormat("montant illisible")
    dec = decimal
    if dec is None:
        if "," in t and "." in t:
            dec = "," if t.rfind(",") > t.rfind(".") else "."
        else:
            sep = "," if "," in t else "." if "." in t else None
            if sep and t.count(sep) == 1 and len(t.split(sep)[1]) in (1, 2):
                dec = sep
    if dec and dec in t:
        entier, _, frac = t.rpartition(dec)
    else:
        entier, frac = t, ""
    if not re.fullmatch(r"[0-9]*|[1-9][0-9]{0,2}(?:[.,][0-9]{3})+", entier):   # le premier groupe de milliers ne commence pas par 0 : « 0,125 » n'est pas 125  # séparateurs de milliers par groupes de 3 chiffres
        raise ErreurFormat("montant illisible")
    entier = re.sub(r"[.,]", "", entier)
    if not entier and not frac or len(frac) > 2 or (frac and not re.fullmatch(r"[0-9]+", frac)) or not re.fullmatch(r"[0-9]+", entier or "0"):
        raise ErreurFormat("montant illisible")
    v = int(entier or "0") * 100 + int(frac.ljust(2, "0") or "0")
    return -v if neg else v


def parse_date(texte):
    """AAAA-MM-JJ[...], JJ.MM.AAAA, JJ/MM/AAAA, JJ.MM.AA -> 'AAAA-MM-JJ'. Le jour passe avant le mois (convention suisse)."""
    t = (texte or "").strip()
    m = re.fullmatch(r"([0-9]{4})-([0-9]{2})-([0-9]{2})(?:[T ].*)?", t)
    if m:
        a, mo, j = map(int, m.groups())
    else:
        m = re.fullmatch(r"([0-9]{1,2})[./]([0-9]{1,2})[./]([0-9]{4}|[0-9]{2})", t)
        if not m:
            raise ErreurFormat("date illisible")
        j, mo, a = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if a < 100:
            a += 2000
    try:
        return dt.date(a, mo, j).isoformat()
    except ValueError:
        raise ErreurFormat("date invalide") from None


def sans_accents(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def cle_modulo10(chiffres):
    """Clé de contrôle modulo 10 récursif (référence QR, QRR)."""
    tab = [0, 9, 4, 6, 8, 2, 7, 1, 3, 5]
    report = 0
    for c in chiffres:
        report = tab[(report + int(c)) % 10]
    return str((10 - report) % 10)


def qrr_valide(ref):
    return bool(ref) and len(ref) == 27 and ref.isdigit() and cle_modulo10(ref[:26]) == ref[26]
