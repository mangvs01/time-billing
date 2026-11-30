"""Couche texte d'un PDF -> mots avec boîtes, par `pdftotext -bbox-layout` (poppler), s'il est installé sur la machine.

HORS APPLICATION (BILL-RC53) : rangé dans `outils/` parce que `app/fin_annee/` ne lance aucun programme (test `tests.test_fin_annee.AucunReseau`) et que
`pdftotext` n'est pas dans l'image de production (python:3.12-slim). Sert à l'étalonnage sur de vrais relevés (`outils/essai_releve_ubs.py --poppler`) ;
le faire entrer dans l'application demanderait une décision (poppler-utils dans l'image + exception explicite au test `AucunReseau`).

Ce module ne fait QUE : lancer l'outil, borner ses ressources, analyser sa sortie (`html.parser` de la bibliothèque standard : aucune entité externe, aucun
DOCTYPE interprété) et rendre des pages de mots. Aucune écriture disque (le PDF passe par l'entrée standard, la sortie est lue en mémoire), aucun réseau.
Garanties : argv FIXE (rien ne vient de l'utilisateur ni du fichier), `shell=False`, environnement réduit, délai, plafonds (taille d'entrée, pages, mots,
sortie, longueur d'un mot) ; PDF protégé, corrompu, sans texte ou à boîtes folles = refus par un code, SANS jamais citer le contenu.

ORIGINE (copie adaptée, BILL-RC53, 29/11/2026) — `/root/akin-m-bilan/infra/vault-mac/bilan-societe/akin_bilan/pdf_poppler.py` (Akin Bilan Société, commit
2a27673), lui-même copié d'Akin Finances (`finances-ingest/akin_finances/pdf_poppler.py`). Adaptations : erreur `ErreurFormat` de ce paquet ; PAS de
`preexec_fn` (limites CPU / écriture du fils) : l'application tourne sous gunicorn à plusieurs fils, où `preexec_fn` n'est pas sûr ; restent le délai, les
plafonds de sortie et l'arrêt du processus ; plus de cache ni de contrôle de version (une lecture par dépôt)."""
import math
import os
import re
import subprocess
import threading
from html.parser import HTMLParser

from app.fin_annee.importation.modele import ErreurFormat

CHEMINS = ("/usr/bin", "/usr/local/bin", "/opt/homebrew/bin")
TAILLE_MAX = 30 * 1024 * 1024
PAGES_MAX = 200
MOTS_MAX = 250000
SORTIE_MAX = 120 * 1024 * 1024
MOT_LONGUEUR_MAX = 300
COORDONNEE_MAX = 20000.0
DELAI = 60.0
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}
ARGV = ("-bbox-layout", "-enc", "UTF-8", "-l", str(PAGES_MAX + 1), "-", "-")     # PDF sur l'entrée standard, HTML sur la sortie standard
_RE_NOMBRE = re.compile(r"-?[0-9]{1,9}(?:\.[0-9]{1,9})?\Z")


class Mot:
    __slots__ = ("x0", "y0", "x1", "y1", "texte")

    def __init__(self, x0, y0, x1, y1, texte):
        self.x0, self.y0, self.x1, self.y1, self.texte = x0, y0, x1, y1, texte


class Page:
    __slots__ = ("largeur", "hauteur", "mots")

    def __init__(self, largeur, hauteur):
        self.largeur, self.hauteur, self.mots = largeur, hauteur, []


def trouver_pdftotext():
    """-> chemin de l'exécutable, ou None. Seuls les dossiers fixes de la liste sont regardés (jamais le PATH)."""
    for d in CHEMINS:
        p = os.path.join(d, "pdftotext")
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def _nombre(texte):
    if not isinstance(texte, str) or not _RE_NOMBRE.match(texte.strip()):
        raise ErreurFormat("pdf_illisible")
    v = float(texte)
    if not math.isfinite(v) or abs(v) > COORDONNEE_MAX:
        raise ErreurFormat("pdf_illisible")
    return v


class _Analyseur(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pages, self.mots, self._mot, self._texte = [], 0, None, []

    def handle_starttag(self, balise, attrs):
        a = dict(attrs)
        if balise == "page":
            if len(self.pages) >= PAGES_MAX:
                raise ErreurFormat("pdf_trop_de_pages")
            l, h = _nombre(a.get("width")), _nombre(a.get("height"))
            if l <= 0 or h <= 0:
                raise ErreurFormat("pdf_illisible")
            self.pages.append(Page(l, h))
        elif balise == "word":
            if not self.pages:
                raise ErreurFormat("pdf_illisible")
            self.mots += 1
            if self.mots > MOTS_MAX:
                raise ErreurFormat("pdf_trop_de_pages")
            self._mot = tuple(_nombre(a.get(k)) for k in ("xmin", "ymin", "xmax", "ymax"))
            self._texte = []

    def handle_data(self, data):
        if self._mot is not None:
            self._texte.append(data)
            if sum(len(t) for t in self._texte) > MOT_LONGUEUR_MAX:
                raise ErreurFormat("pdf_illisible")

    def handle_endtag(self, balise):
        if balise != "word" or self._mot is None:
            return
        x0, y0, x1, y1 = self._mot
        self._mot = None
        texte = "".join(c for c in "".join(self._texte).strip() if c.isprintable())
        if not texte:
            return
        page = self.pages[-1]
        cote = max(page.largeur, page.hauteur)                 # page tournée : poppler donne la taille NON tournée
        if x1 < x0 or y1 < y0 or x0 < -2 or y0 < -2 or x1 > cote + 2 or y1 > cote + 2 or (y1 - y0) > 400:
            raise ErreurFormat("pdf_illisible")
        page.mots.append(Mot(x0, y0, x1, y1, texte))


def analyser_sortie(texte):
    """Sortie HTML de `pdftotext -bbox-layout` -> liste de `Page`. Pure : testable sans l'outil."""
    if "</doc>" not in texte[-200:]:
        raise ErreurFormat("pdf_illisible")                     # sortie coupée : jamais une lecture partielle acceptée en silence
    a = _Analyseur()
    try:
        a.feed(texte)
        a.close()
    except ErreurFormat:
        raise
    except Exception:                                          # noqa: BLE001 — jamais le message de l'analyseur
        raise ErreurFormat("pdf_illisible") from None
    if not a.pages or not a.mots or not any(p.mots for p in a.pages):
        raise ErreurFormat("pdf_sans_texte")
    return a.pages


def _lancer(octets, chemin):
    """Lance l'outil : -> (code de sortie, sortie standard décodée, texte d'erreur). Sortie plafonnée, erreurs drainées, processus tué quoi qu'il arrive."""
    try:
        p = subprocess.Popen([chemin] + list(ARGV), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False, env=dict(ENV),
                             close_fds=True)
    except OSError:
        raise ErreurFormat("pdf_illisible") from None
    sortie, erreur, trop = [], [], []

    def ecrire():
        try:
            p.stdin.write(octets)
        except OSError:
            pass
        finally:
            try:
                p.stdin.close()
            except OSError:
                pass

    def lire(flux, tampon, plafond, drapeau):
        total = 0
        while True:
            morceau = flux.read(65536)
            if not morceau:
                return
            total += len(morceau)
            if total > plafond:
                if drapeau is not None:
                    drapeau.append(True)
                    p.kill()
                    return
                continue
            tampon.append(morceau)

    fils = [threading.Thread(target=ecrire, daemon=True), threading.Thread(target=lire, args=(p.stdout, sortie, SORTIE_MAX, trop), daemon=True),
            threading.Thread(target=lire, args=(p.stderr, erreur, 1 << 20, None), daemon=True)]
    try:
        for f in fils:
            f.start()
        try:
            p.wait(timeout=DELAI)
        except subprocess.TimeoutExpired:
            raise ErreurFormat("pdf_illisible") from None
        for f in fils:
            f.join(5)
        if any(f.is_alive() for f in fils):
            raise ErreurFormat("pdf_illisible")
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        for f in fils:
            f.join(1)
        for flux in (p.stdout, p.stderr):
            try:
                flux.close()
            except OSError:
                pass
    if trop:
        raise ErreurFormat("pdf_illisible")
    return p.returncode, b"".join(sortie).decode("utf-8", "replace"), b"".join(erreur).decode("utf-8", "replace")


def extraire(octets):
    """PDF (octets) -> liste de `Page` de mots. Lève `ErreurFormat` (code seul)."""
    if not octets or b"%PDF-" not in octets[:1024]:
        raise ErreurFormat("pdf_illisible")
    if len(octets) > TAILLE_MAX:
        raise ErreurFormat("fichier_trop_volumineux")
    chemin = trouver_pdftotext()
    if chemin is None:
        raise ErreurFormat("pdf_illisible")
    code, sortie, erreur = _lancer(octets, chemin)
    if code != 0:
        bas = erreur.lower()
        if "password" in bas or "encrypt" in bas:
            raise ErreurFormat("pdf_protege")
        raise ErreurFormat("pdf_illisible")
    return analyser_sortie(sortie)
