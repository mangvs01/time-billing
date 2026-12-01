"""PDF des comptes annuels / du grand livre -> pages de LIGNES de MOTS positionnés (lecture par colonnes). Lecteur intégré seulement (bibliothèque standard,
`importation.pdf_texte`) : aucun programme lancé, aucun réseau, rien d'écrit sur le disque.

ORIGINE (copie adaptée, BILL-RC54, 01/12/2026) — `/root/akin-m-bilan/infra/vault-mac/bilan-societe/akin_bilan/mots.py` (Akin Bilan Société, commit a890e55,
sha256 de l'original a2a38d759a387bba…) : `Document`, `Ligne.numero`, `largeur_caractere`, `lignes_repetees`. Adaptations : les mots viennent de
`importation.releve_pdf.lignes_pdf` (déjà copié en rc53) ; pas de poppler ni d'OCR ; erreurs = codes de ce paquet."""
import re
import statistics

from ..importation import releve_pdf
from ..importation.modele import ErreurFormat
from ..importation.releve_pdf import norme


class Ligne:
    __slots__ = ("page", "numero", "y", "mots")

    def __init__(self, page, numero, y, mots):
        self.page, self.numero, self.y, self.mots = page, numero, y, sorted(mots, key=lambda m: m.x0)

    @property
    def texte(self):
        return " ".join(m.texte for m in self.mots)

    def largeur_car(self):
        return largeur_caractere(self.mots)


class Document:
    def __init__(self, pages, source="texte", approximatif=False):
        self.pages, self.source, self.approximatif = pages, source, approximatif

    @property
    def nb_pages(self):
        return len(self.pages)

    def lignes(self):
        for p in self.pages:
            for l in p:
                yield l


def largeur_caractere(mots, defaut=5.0):
    v = [(m.x1 - m.x0) / len(m.texte) for m in mots if m.texte and m.x1 > m.x0]
    return statistics.median(v) if v else defaut


def lire_pdf(octets, extracteur=None):
    """PDF (octets) -> `Document`. Lève ErreurFormat (code) : pdf_illisible, pdf_sans_texte, pdf_protege…"""
    if not octets or octets[:5] != b"%PDF-":
        raise ErreurFormat("pas_un_pdf")
    try:
        lignes, src = releve_pdf.lignes_pdf(octets, extracteur)
    except ErreurFormat:
        raise
    except (ValueError, ArithmeticError, RecursionError):
        raise ErreurFormat("pdf_illisible") from None
    pages = {}
    for l in lignes:
        pages.setdefault(l.page, []).append(l)
    sortie = []
    for k in sorted(pages):
        sortie.append([Ligne(k, n, l.y, l.mots) for n, l in enumerate(pages[k], 1)])
    return Document(sortie, src)


def lignes_repetees(doc, haut=3):
    """En-têtes de page : lignes (parmi les `haut` premières de chaque page) dont la forme, chiffres ignorés, revient sur au moins la moitié des pages (et au moins 2)."""
    signature = lambda l: re.sub(r"[0-9]+", "#", norme(l.texte))       # noqa: E731
    vu = {}
    for p in doc.pages:
        for l in p[:haut]:
            vu.setdefault(signature(l), set()).add(l.page)
    seuil = max(2, (doc.nb_pages + 1) // 2)
    retenues = {s for s, pages in vu.items() if len(pages) >= seuil and s}
    return {(l.page, l.numero) for p in doc.pages for l in p[:haut] if signature(l) in retenues}
