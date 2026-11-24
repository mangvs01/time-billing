"""IBAN : normalisation, contrôle (longueur suisse + clé modulo 97), empreinte et fin d'affichage. L'IBAN complet n'est JAMAIS écrit dans la base : on garde son
empreinte SHA-256 (pour reconnaître le compte d'un fichier) et ses 4 derniers caractères (pour l'affichage)."""
import hashlib
import re

_FORME = re.compile(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{10,30}\Z")


def normaliser(texte):
    return re.sub(r"[\s.-]", "", texte or "").upper()


def valide(texte):
    """Forme IBAN + clé modulo 97 ; pour la Suisse et le Liechtenstein, 21 caractères exactement."""
    i = normaliser(texte)
    if not _FORME.match(i) or (i[:2] in ("CH", "LI") and len(i) != 21):
        return False
    nombre = "".join(str(int(c, 36)) for c in i[4:] + i[:4])
    return int(nombre) % 97 == 1


def cle_controle(pays, bban):
    """Clé de contrôle (2 chiffres) d'un BBAN : sert aux jeux de test fictifs."""
    nombre = "".join(str(int(c, 36)) for c in bban.upper() + pays.upper() + "00")
    return "%02d" % (98 - int(nombre) % 97)


def empreinte(texte):
    return hashlib.sha256(("fin-annee-iban:" + normaliser(texte)).encode("ascii", "replace")).hexdigest()


def fin(texte):
    return normaliser(texte)[-4:]
