"""Couche texte d'un PDF -> morceaux de texte positionnés, bibliothèque standard uniquement (lecteur de repli quand poppler n'est pas installé).

Pris en charge : flux de contenu non filtrés ou FlateDecode, chaînes littérales et hexadécimales, opérateurs BT/ET, Tf, Tm, Td, TD, T*, TL, Tj, TJ, ' et ".
Polices supposées à chasse fixe (0,6 em) pour reconstruire les colonnes. Non pris en charge (le texte est alors vide ou faux, et le relevé est refusé par
ses contrôles de soldes) : polices Type0/CID, flux d'objets, PDF chiffrés (refusés), matrices `cm` complexes, images. Aucune écriture disque ; les erreurs
sont des codes, jamais un contenu du document.

ORIGINE (copie adaptée, BILL-RC53, 29/11/2026) — `/root/akin-m-bilan/infra/vault-mac/bilan-societe/akin_bilan/pdf_texte.py` (Akin Bilan Société, commit
2a27673 ; lui-même copié d'Akin Finances `finances-ingest/akin_finances/pdf_texte.py`). Adaptations : erreurs = codes de ce paquet ; seule la fonction
`extraire_segments` est gardée (la reconstruction « -layout » en lignes de texte n'est pas utilisée ici)."""
import base64
import math
import re
import zlib

from .modele import ErreurFormat

TAILLE_MAX = 20 * 1024 * 1024
DECOMPRESSE_MAX = 50 * 1024 * 1024
DECOMPRESSE_TOTAL_MAX = 100 * 1024 * 1024
COORDONNEE_MAX = 1e7
PAGES_MAX = 300
JETONS_MAX = 2_000_000
LARGEUR_CHASSE = 0.6
_ECHAPPEMENTS = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
_BLANCS = b" \t\r\n\f\x00"
_DELIMITEURS = b"()<>[]{}/%"
_DEBUT_OBJET = re.compile(rb"(?<!\d)\d+[ \t\r\n\f\x00]+\d+[ \t\r\n\f\x00]+obj")


def _decompresser(data):
    d = zlib.decompressobj()
    sortie = d.decompress(data, DECOMPRESSE_MAX)
    if d.unconsumed_tail:
        raise ErreurFormat("pdf_illisible")
    return sortie


def _objets(donnees):
    for morceau in donnees.split(b"endobj")[:-1]:
        m = _DEBUT_OBJET.search(morceau)
        if m:
            yield morceau[m.end():]


def _flux_de_l_objet(corps, cut):
    debut = cut + len(b"stream")
    if corps[debut:debut + 2] == b"\r\n":
        debut += 2
    elif corps[debut:debut + 1] == b"\n":
        debut += 1
    else:
        return None
    fin = corps.find(b"endstream", debut)
    if fin < 0:
        return None
    fin -= 2 if corps[max(fin - 2, debut):fin] == b"\r\n" else 1 if corps[max(fin - 1, debut):fin] == b"\n" else 0
    return corps[debut:max(fin, debut)]


def _flux_de_contenu(donnees):
    """Flux de contenu des pages, dans l'ordre du fichier (un flux contenant BT/ET = une page)."""
    if not donnees.startswith(b"%PDF-"):
        raise ErreurFormat("pdf_illisible")
    if len(donnees) > TAILLE_MAX:
        raise ErreurFormat("fichier_trop_volumineux")
    if re.search(rb"/Encrypt\b", donnees):
        raise ErreurFormat("pdf_protege")
    flux, budget = [], DECOMPRESSE_TOTAL_MAX
    for corps in _objets(donnees):
        cut = corps.find(b"stream")
        if cut < 0:
            continue
        entete = corps[:cut]
        if re.search(rb"/Subtype\s*/Image|/Type\s*/XObject|/FontFile|/Type\s*/ObjStm|/Type\s*/XRef|/Length1|/Subtype\s*/Type1C|/Subtype\s*/CIDFontType0C", entete):
            continue
        brut = _flux_de_l_objet(corps, cut)
        if brut is None:
            continue
        filtres = set(re.findall(rb"/([A-Za-z0-9]+Decode)\b", entete))
        if filtres - {b"ASCII85Decode", b"FlateDecode"}:
            continue                      # filtre non géré : page vide
        if b"ASCII85Decode" in filtres:    # ADAPTATION BILL-RC53 : [/ASCII85Decode /FlateDecode] (reportlab et d'autres générateurs)
            try:
                brut = base64.a85decode(brut.strip().split(b"~>")[0], ignorechars=b" \t\n\r\x0b")
            except ValueError:
                raise ErreurFormat("pdf_illisible") from None
        if b"FlateDecode" in filtres:
            try:
                brut = _decompresser(brut)
            except zlib.error:
                raise ErreurFormat("pdf_illisible") from None
            budget -= len(brut)
            if budget < 0:
                raise ErreurFormat("pdf_illisible")
        if b"BT" in brut and b"ET" in brut:
            flux.append(brut)
        if len(flux) > PAGES_MAX:
            raise ErreurFormat("pdf_trop_de_pages")
    return flux


def _jetons(flux):
    i, n, compte = 0, len(flux), 0
    while i < n:
        c = flux[i:i + 1]
        if c in (b" ", b"\t", b"\r", b"\n", b"\f", b"\x00"):
            i += 1
            continue
        compte += 1
        if compte > JETONS_MAX:
            raise ErreurFormat("pdf_illisible")
        if c == b"%":
            while i < n and flux[i] not in b"\r\n":
                i += 1
        elif c == b"(":
            profondeur, i, sortie = 1, i + 1, bytearray()
            while i < n and profondeur:
                o = flux[i]
                if o == 0x5C and i + 1 < n:
                    s = flux[i + 1]
                    if 0x30 <= s <= 0x37:
                        j = i + 1
                        while j < n and j < i + 4 and 0x30 <= flux[j] <= 0x37:
                            j += 1
                        sortie.append(int(flux[i + 1:j], 8) & 0xFF)
                        i = j
                        continue
                    if s in (10, 13):
                        i += 2 + (1 if s == 13 and flux[i + 2:i + 3] == b"\n" else 0)
                        continue
                    sortie.append(_ECHAPPEMENTS.get(s, s))
                    i += 2
                    continue
                if o == 0x28:
                    profondeur += 1
                elif o == 0x29:
                    profondeur -= 1
                    if not profondeur:
                        i += 1
                        break
                sortie.append(o)
                i += 1
            yield ("s", bytes(sortie))
        elif c == b"<" and flux[i + 1:i + 2] != b"<":
            j = flux.find(b">", i)
            j = n if j < 0 else j
            h = re.sub(rb"\s", b"", flux[i + 1:j])
            if len(h) % 2:
                h += b"0"
            try:
                yield ("s", bytes.fromhex(h.decode("ascii")))
            except ValueError:
                yield ("s", b"")
            i = j + 1
        elif c in (b"<", b">"):
            i += 2
        elif c == b"[":
            yield ("[",)
            i += 1
        elif c == b"]":
            yield ("]",)
            i += 1
        elif c == b"/":
            j = i + 1
            while j < n and flux[j] not in _BLANCS and flux[j] not in _DELIMITEURS:
                j += 1
            yield ("/", flux[i + 1:j])
            i = j
        else:
            j = i
            while j < n and flux[j] not in _BLANCS and flux[j] not in _DELIMITEURS:
                j += 1
            if j == i:
                i += 1
                continue
            mot = flux[i:j]
            i = j
            if re.fullmatch(rb"[+-]?(?:\d+\.?\d*|\.\d+)", mot):
                v = float(mot)
                yield ("n", v if math.isfinite(v) and abs(v) <= COORDONNEE_MAX else 0.0)
            else:
                yield ("o", mot)


def _segments(flux):
    """Flux d'une page -> [(x, y, corps, texte)] (y vers le HAUT)."""
    x = y = lx = ly = 0.0
    corps, interligne = 10.0, 0.0
    sortie, pile = [], []

    def montrer(octets):
        nonlocal x
        texte = octets.decode("cp1252", "replace")
        if texte.strip():
            sortie.append((x, y, corps, texte))
        x += len(texte) * LARGEUR_CHASSE * corps

    def ligne_suivante(dx, dy):
        nonlocal x, y, lx, ly
        lx, ly = lx + dx, ly + dy
        x, y = lx, ly

    for t in _jetons(flux):
        if t[0] in ("n", "s", "/"):
            pile.append(t)
            if len(pile) > 64:
                del pile[0]
        elif t[0] == "[":
            pile.append(("[",))
        elif t[0] == "]":
            morceaux = []
            while pile and pile[-1][0] != "[":
                morceaux.append(pile.pop())
            if pile:
                pile.pop()
            pile.append(("a", [m[1] for m in reversed(morceaux) if m[0] == "s"]))
        else:
            op = t[1]
            nums = [p[1] for p in pile if p[0] == "n"]
            if op == b"BT":
                x = y = lx = ly = 0.0
            elif op == b"Tf" and nums:
                corps = abs(nums[-1]) or corps
            elif op == b"Tm" and len(nums) >= 6:
                lx, ly = nums[-2], nums[-1]
                x, y = lx, ly
            elif op in (b"Td", b"TD") and len(nums) >= 2:
                if op == b"TD":
                    interligne = -nums[-1]
                ligne_suivante(nums[-2], nums[-1])
            elif op == b"TL" and nums:
                interligne = nums[-1]
            elif op == b"T*":
                ligne_suivante(0.0, -interligne)
            elif op == b"Tj" and pile and pile[-1][0] == "s":
                montrer(pile[-1][1])
            elif op == b"TJ" and pile and pile[-1][0] == "a":
                montrer(b"".join(pile[-1][1]))
            elif op in (b"'", b'"'):
                ligne_suivante(0.0, -interligne)
                s = [p for p in pile if p[0] == "s"]
                if s:
                    montrer(s[-1][1])
            pile = []
    return sortie


def extraire_segments(donnees):
    """PDF (octets) -> liste de pages, chacune liste de (x, y, corps, texte) en points PDF (y vers le HAUT)."""
    return [_segments(f) for f in _flux_de_contenu(donnees)]
