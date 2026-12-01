"""Lecture du GRAND LIVRE de la fiduciaire (PDF avec texte, une section par compte) -> comptes, soldes à nouveau, écritures, lignes de total.

Format attendu : en-tête de page (société, date d'édition, « Page n »), puis par compte une ligne « Compte <numéro> <libellé> Solde: <montant> », une ligne
de colonnes « Date C/P Pièce Libellé Débit Crédit Solde », une ligne « Solde à nouveau <compte> », les écritures (libellé éventuellement sur plusieurs
lignes), des lignes de total. Lecture TOLÉRANTE et par POSITION ; un montant exige deux décimales ; une ligne que le lecteur ne sait pas classer n'est JAMAIS
devinée : elle va dans `non_comprises`. Le signe du solde courant est DÉDUIT de l'enchaînement des lignes. Valeurs en centimes, débit positif.

ORIGINE (copie adaptée, BILL-RC54, 01/12/2026) — `/root/akin-m-bilan/infra/vault-mac/bilan-societe/akin_bilan/grand_livre.py` (Akin Bilan Société,
commit a890e55, sha256 de l'original 04eb5692dc12c5e6…). Adaptations : imports de ce paquet ; `lire_grand_livre`, `controle_compte` et la déduction des
conventions de signe inchangés."""
import re
from collections import Counter, OrderedDict

from ..importation.montants import parse_date
from ..importation.releve_pdf import est_date, est_montant, lire_montant, norme

NOMS_COLONNES = {"date": "date", "c/p": "cp", "cp": "cp", "contrepartie": "cp", "contre-partie": "cp", "gegenkonto": "cp", "piece": "piece", "pce": "piece", "libelle": "libelle",
                 "texte": "libelle", "description": "libelle", "debit": "debit", "doit": "debit", "credit": "credit", "avoir": "credit",
                 "solde": "solde", "groupe": "groupe", "ref": "ref", "reference": "ref"}
COLONNES_OBLIGATOIRES = ("date", "libelle", "debit", "credit", "solde")
COLONNES_MONTANT = ("debit", "credit", "solde")
COLONNES_TEXTE = ("date", "cp", "piece", "libelle", "groupe", "ref")
_RE_PAGE = re.compile(r"\bpage\s+[0-9]{1,4}\b")
_RE_NUMERO = re.compile(r"[0-9]{3,6}")
DEBUTS_TOTAL = ("total", "solde au", "solde final", "solde fin", "report", "a reporter", "mouvements")


class EnteteColonnes:
    def __init__(self, positions, cw):
        self.pos, self.cw = positions, cw
        self.debut_montants = min(self.pos[c][0] for c in COLONNES_MONTANT)
        self.fin_montants = self.pos["groupe"][0] if "groupe" in self.pos else (self.pos["ref"][0] if "ref" in self.pos else float("inf"))
        self.textes = sorted((c for c in COLONNES_TEXTE if c in self.pos), key=lambda c: self.pos[c][0])

    @classmethod
    def depuis_ligne(cls, ligne):
        pos = {}
        for m in ligne.mots:
            nom = NOMS_COLONNES.get(norme(m.texte).rstrip("."))
            if nom and nom not in pos:
                pos[nom] = (m.x0, m.x1)
        if not all(c in pos for c in COLONNES_OBLIGATOIRES):
            return None
        return cls(pos, ligne.largeur_car())

    def _colonne_montant(self, m):
        def distance(c):
            x0, x1 = self.pos[c]
            return min(abs(m.x1 - x1), abs(m.cx - (x0 + x1) / 2), abs(m.x0 - x0))
        return min(COLONNES_MONTANT, key=distance)

    def _colonne_texte(self, m):
        choix = self.textes[0]
        for c in self.textes:
            if self.pos[c][0] <= m.x0 + self.cw:
                choix = c
        return choix

    def ranger(self, ligne):
        cellules, hors = {c: [] for c in self.pos}, []
        for m in ligne.mots:
            dans_zone = m.x1 >= self.debut_montants - self.cw / 2 and m.x0 < self.fin_montants - self.cw / 2
            if est_montant(m.texte) and dans_zone:
                cellules[self._colonne_montant(m)].append(m)
            elif m.cx >= self.debut_montants and m.x0 < self.fin_montants - self.cw / 2:
                hors.append(m)
            else:
                cellules[self._colonne_texte(m)].append(m)
        return cellules, hors


class Ecriture:
    __slots__ = ("date", "cp", "piece", "libelle", "debit", "credit", "solde", "groupe", "ref", "page", "ligne")

    def __init__(self, date, cp, piece, libelle, debit, credit, solde, groupe, ref, page, ligne):
        self.date, self.cp, self.piece, self.libelle = date, cp, piece, libelle
        self.debit, self.credit, self.solde, self.groupe, self.ref, self.page, self.ligne = debit, credit, solde, groupe, ref, page, ligne

    @property
    def texte_libelle(self):
        return " ".join(self.libelle)

    @property
    def mouvement(self):
        return (self.debit or 0) - (self.credit or 0)


class CompteGL:
    def __init__(self, numero, libelle, page):
        self.numero, self.libelle = numero, libelle
        self.soldes_entete = []
        self.ouverture_affichee = None
        self.ouverture_debit = self.ouverture_credit = None
        self.ouverture_vue = False
        self.ecritures, self.totaux, self.pages = [], [], [page]
        self.anomalies = []
        self.convention = None
        self.convention_deduite = False
        self.forme = "compte"                  # BILL-RC54-GL : « extrait » = forme « Extrait de compte » (pas de solde à nouveau, soldes signés D/C)

    @property
    def classe(self):
        return int(self.numero[0])

    def _vers_d(self, affiche):
        if affiche is None:
            return None
        return -affiche if self.convention == "C" else affiche

    @property
    def ouverture(self):
        if self.ouverture_affichee is not None:
            return self._vers_d(self.ouverture_affichee)
        if self.ouverture_debit is not None or self.ouverture_credit is not None:
            return (self.ouverture_debit or 0) - (self.ouverture_credit or 0)
        return None

    @property
    def total_debit(self):
        return sum(e.debit or 0 for e in self.ecritures)

    @property
    def total_credit(self):
        return sum(e.credit or 0 for e in self.ecritures)

    @property
    def solde_calcule(self):
        return (self.ouverture or 0) + self.total_debit - self.total_credit

    @property
    def solde_entete(self):
        return self._vers_d(self.soldes_entete[-1]) if self.soldes_entete else None

    @property
    def solde_derniere_ligne(self):
        for e in reversed(self.ecritures):
            if e.solde is not None:
                return self._vers_d(e.solde)
        return None

    def soldes_totaux(self):
        return [self._vers_d(t["solde"]) for t in self.totaux if t["solde"] is not None]


class LectureGrandLivre:
    def __init__(self, source, approximatif, nb_pages):
        self.source, self.approximatif, self.nb_pages = source, approximatif, nb_pages
        self.comptes = OrderedDict()
        self.non_comprises = []
        self.lignes_entete = self.lignes_suite = 0
        self.pages_avec_lecture = set()
        self.date_debut = self.date_fin = None
        self.colonnes_reconnues = []

    def ecritures(self):
        for c in self.comptes.values():
            for e in c.ecritures:
                yield c, e

    @property
    def total_debit(self):
        return sum(c.total_debit for c in self.comptes.values())

    @property
    def total_credit(self):
        return sum(c.total_credit for c in self.comptes.values())


def _un_montant(mots):
    if len(mots) != 1:
        return None, len(mots) > 1
    return lire_montant(mots[0].texte), False


def _ligne_compte(ligne, cols):
    mots = ligne.mots
    if len(mots) < 2 or norme(mots[0].texte) != "compte" or not _RE_NUMERO.fullmatch(mots[1].texte):
        return None
    if cols is not None and mots[0].x0 > cols.pos["date"][0] + 3 * cols.cw:
        return None
    reste = mots[2:]
    k = next((i for i, m in enumerate(reste) if norme(m.texte).startswith("solde")), None)
    solde = None
    if k is not None:
        apres = [m for m in reste[k + 1:] if est_montant(m.texte)]
        solde = lire_montant(apres[0].texte) if len(apres) == 1 else None
        reste = reste[:k]
    elif reste and est_montant(reste[-1].texte):
        solde, reste = lire_montant(reste[-1].texte), reste[:-1]
    return mots[1].texte, " ".join(m.texte for m in reste), solde


def _texte(mots):
    return " ".join(m.texte for m in mots)


def lire_grand_livre(doc):
    """`document.Document` -> `LectureGrandLivre`. BILL-RC54-GL : la forme « Extrait de compte » (un compte par en-tête « 9999 INTITULÉ », colonne Contre-partie,
    soldes suffixés D/C) a son propre lecteur (`lire_extrait`) ; l'autre forme garde le lecteur d'origine."""
    if est_extrait(doc):
        return lire_extrait(doc)
    gl = LectureGrandLivre(doc.source, doc.approximatif, doc.nb_pages)
    cols, compte, derniere = None, None, None
    for page in doc.pages:
        debut_page = True
        for ligne in page:
            n = norme(ligne.texte)
            if not ligne.mots:
                continue
            if _RE_PAGE.search(n) and len(ligne.mots) <= 12 and (debut_page or not (est_date(ligne.mots[0].texte) or any(est_montant(m.texte) for m in ligne.mots))):
                gl.lignes_entete += 1
                if gl.date_debut is None:
                    _periode(gl, ligne)
                continue
            lc = _ligne_compte(ligne, cols)
            if lc:
                numero, libelle, solde = lc
                if compte is None or compte.numero != numero:
                    if numero in gl.comptes:
                        compte = gl.comptes[numero]
                        compte.anomalies.append(("compte_en_deux_endroits", ligne.page, ligne.numero))
                    else:
                        compte = gl.comptes[numero] = CompteGL(numero, libelle, ligne.page)
                elif libelle and compte.libelle and norme(libelle) != norme(compte.libelle):
                    compte.anomalies.append(("libelle_de_compte_different", ligne.page, ligne.numero))
                if ligne.page not in compte.pages:
                    compte.pages.append(ligne.page)
                if solde is not None:
                    compte.soldes_entete.append(solde)
                derniere, debut_page = None, False
                gl.pages_avec_lecture.add(ligne.page)
                continue
            h = EnteteColonnes.depuis_ligne(ligne)
            if h:
                cols, derniere, debut_page = h, None, False
                if not gl.colonnes_reconnues:
                    gl.colonnes_reconnues = sorted(h.pos, key=lambda c: h.pos[c][0])
                gl.pages_avec_lecture.add(ligne.page)
                continue
            if cols is None:
                if debut_page:
                    gl.lignes_entete += 1
                    if gl.date_debut is None:
                        _periode(gl, ligne)
                else:
                    gl.non_comprises.append((ligne.page, ligne.numero, "avant_ligne_de_colonnes"))
                continue
            cel, hors = cols.ranger(ligne)
            montants = {c: cel[c] for c in COLONNES_MONTANT}
            a_montant = any(montants.values())
            texte_lib = norme(_texte(cel["libelle"]) or _texte(ligne.mots))
            date_ok = len(cel["date"]) == 1 and est_date(cel["date"][0].texte)
            if debut_page and not (date_ok and a_montant) and "solde a nouveau" not in texte_lib:
                gl.lignes_entete += 1
                continue
            debut_page = False
            if "solde a nouveau" in texte_lib:
                derniere = None
                if compte is None:
                    gl.non_comprises.append((ligne.page, ligne.numero, "solde_a_nouveau_hors_compte"))
                    continue
                num = re.findall(r"[0-9]{3,6}", texte_lib.split("solde a nouveau", 1)[1])
                if num and num[0] != compte.numero:
                    compte.anomalies.append(("solde_a_nouveau_d_un_autre_compte", ligne.page, ligne.numero))
                vals = {}
                for c in COLONNES_MONTANT:
                    v, double = _un_montant(montants[c])
                    if double:
                        gl.non_comprises.append((ligne.page, ligne.numero, "plusieurs_montants_dans_une_colonne"))
                        break
                    vals[c] = v
                else:
                    if compte.ouverture_vue:
                        compte.anomalies.append(("solde_a_nouveau_repete", ligne.page, ligne.numero))
                    else:
                        compte.ouverture_vue = True
                        compte.ouverture_affichee, compte.ouverture_debit, compte.ouverture_credit = vals["solde"], vals["debit"], vals["credit"]
                    gl.pages_avec_lecture.add(ligne.page)
                continue
            if not date_ok and texte_lib.startswith(DEBUTS_TOTAL):
                derniere = None
                if compte is None:
                    gl.non_comprises.append((ligne.page, ligne.numero, "total_hors_compte"))
                    continue
                vals = {c: (lire_montant(montants[c][0].texte) if len(montants[c]) == 1 else None) for c in COLONNES_MONTANT}
                compte.totaux.append({"libelle": _texte(cel["libelle"]) or _texte(ligne.mots), "debit": vals["debit"], "credit": vals["credit"],
                                      "solde": vals["solde"], "page": ligne.page, "ligne": ligne.numero})
                gl.pages_avec_lecture.add(ligne.page)
                continue
            if date_ok:
                derniere = None
                raison = None
                if compte is None:
                    raison = "ecriture_hors_compte"
                elif hors:
                    raison = "texte_dans_une_colonne_de_montant"
                elif any(len(v) > 1 for v in montants.values()):
                    raison = "plusieurs_montants_dans_une_colonne"
                elif not montants["debit"] and not montants["credit"]:
                    raison = "ecriture_sans_debit_ni_credit"
                if raison:
                    gl.non_comprises.append((ligne.page, ligne.numero, raison))
                    continue
                v = {c: (lire_montant(montants[c][0].texte) if montants[c] else None) for c in COLONNES_MONTANT}
                e = Ecriture(parse_date(cel["date"][0].texte), _texte(cel.get("cp", [])), _texte(cel.get("piece", [])),
                             [_texte(cel["libelle"])] if cel["libelle"] else [], v["debit"], v["credit"], v["solde"],
                             _texte(cel.get("groupe", [])), _texte(cel.get("ref", [])), ligne.page, ligne.numero)
                compte.ecritures.append(e)
                if ligne.page not in compte.pages:
                    compte.pages.append(ligne.page)
                derniere = e
                gl.pages_avec_lecture.add(ligne.page)
                continue
            if not a_montant and not hors and derniere is not None and not any(cel[c] for c in ("date",)):
                derniere.libelle.append(_texte(ligne.mots))
                gl.lignes_suite += 1
                gl.pages_avec_lecture.add(ligne.page)
                continue
            derniere = None
            if cel["date"] and (a_montant or hors):
                raison = "date_illisible"
            elif hors:
                raison = "texte_dans_une_colonne_de_montant"
            elif a_montant:
                raison = "montant_sans_date"
            else:
                raison = "texte_isole"
            gl.non_comprises.append((ligne.page, ligne.numero, raison))
    _deduire_conventions(gl)
    return gl


def _periode(gl, ligne):
    dates = [m.texte for m in ligne.mots if est_date(m.texte)]
    if len(dates) >= 2:
        gl.date_debut, gl.date_fin = parse_date(dates[0]), parse_date(dates[1])


def _convention_du_compte(c):
    prec = c.ouverture_affichee
    d_ok = c_ok = 0
    for e in c.ecritures:
        if e.solde is None:
            prec = None
            continue
        if prec is not None:
            d_ok += e.solde == prec + e.mouvement
            c_ok += e.solde == prec - e.mouvement
        prec = e.solde
    if d_ok > c_ok:
        return "D"
    if c_ok > d_ok:
        return "C"
    return None


def _deduire_conventions(gl):
    par_classe, toutes = {}, Counter()
    for c in gl.comptes.values():
        c.convention = _convention_du_compte(c)
        if c.convention:
            par_classe.setdefault(c.numero[0], Counter())[c.convention] += 1
            toutes[c.convention] += 1
    for c in gl.comptes.values():
        if c.convention is None:
            cl = par_classe.get(c.numero[0])
            c.convention = (cl or toutes or Counter({"D": 1})).most_common(1)[0][0]
            c.convention_deduite = True


def controle_compte(c):
    """Solde à nouveau + débits − crédits = solde final affiché ; enchaînement ligne à ligne ; totaux. -> {"ok": bool, "ecarts": [(code, attendu, trouvé, page, ligne)]}"""
    ecarts = []
    calc = c.solde_calcule
    if not c.ouverture_vue and c.forme != "extrait":
        ecarts.append(("solde_a_nouveau_absent", None, None, c.pages[0], None))
    for nom, v in (("solde_en_tete", c.solde_entete), ("solde_derniere_ligne", c.solde_derniere_ligne)):
        if v is not None and v != calc:
            ecarts.append((nom + "_different", calc, v, None, None))
    for v in c.soldes_totaux():
        if v != calc:
            ecarts.append(("solde_de_la_ligne_de_total_different", calc, v, None, None))
    prec = c._vers_d(c.ouverture_affichee) if c.ouverture_affichee is not None else c.ouverture
    for e in c.ecritures:
        if e.solde is not None and prec is not None:
            attendu = prec + e.mouvement
            if c._vers_d(e.solde) != attendu:
                ecarts.append(("solde_courant_rompu", attendu, c._vers_d(e.solde), e.page, e.ligne))
        prec = c._vers_d(e.solde) if e.solde is not None else None
    for t in c.totaux:
        if t["debit"] is None and t["credit"] is None:
            continue
        sans = (t["debit"] or 0, t["credit"] or 0) == (c.total_debit, c.total_credit)
        avec = (t["debit"] or 0, t["credit"] or 0) == (c.total_debit + (c.ouverture_debit or 0), c.total_credit + (c.ouverture_credit or 0))
        if not (sans or avec):
            ecarts.append(("total_des_mouvements_different", c.total_debit - c.total_credit, (t["debit"] or 0) - (t["credit"] or 0), t["page"], t["ligne"]))
    return {"ok": not ecarts, "ecarts": ecarts}


# =========================================================================================================== BILL-RC54-GL : forme « Extrait de compte »
# Forme relevée par le superviseur sur le vrai grand livre 2025 de la société (structure masquée seulement) : chaque compte commence par « SOCIÉTÉ … Extrait de
# compte », la période « jj.mm.aaaa - jj.mm.aaaa », puis « 9999 INTITULÉ » ; colonnes Date | N° | Pièce | Libellé | Contre-partie | Débit | Crédit | Solde ;
# solde suffixé « D » / « C » (parfois sans suffixe) ; la ligne suivante porte souvent la suite de la pièce (« - 9A ») ou du libellé ; « Report de la page n »
# quand un compte continue ; « Total  débit  crédit  solde D/C » à la fin de chaque compte ; pied de page « jj.mm.aaaa hh:mm … ».
# Le SENS d'un montant (débit / crédit) est donné par la CHAÎNE DES SOLDES quand elle tranche (solde précédent ± montant = solde affiché), sinon par la position
# de la colonne ; si rien ne tranche, la ligne va dans `non_comprises` (jamais devinée). Soldes enregistrés SIGNÉS (débit positif) : convention « D ».
_RE_HEURE = re.compile(r"[0-9]{1,2}:[0-9]{2}(:[0-9]{2})?")
_RE_NUM_COMPTE = re.compile(r"[0-9]{3,8}")
_RE_NO = re.compile(r"[0-9]{1,8}")
DEBUTS_REPORT = ("report", "a reporter", "transport", "ubertrag", "uebertrag", "vortrag")
_RE_OUVERTURE = re.compile(r"\b(solde a nouveau|solde d'ouverture|solde initial|solde reporte|report de l'exercice|ouverture de l'exercice|bilan d'ouverture|"
                           r"saldovortrag|eroffnungssaldo|anfangssaldo)\b")
TOTAUX_GENERAUX = ("total general", "total du grand livre", "total des comptes", "total grand livre", "totaux generaux", "gesamttotal")
CP_DIVERS = frozenset(("div", "divers", "diverse", "div.", "*", "...", "…", "split", "plusieurs"))
DEVISES = frozenset(("CHF", "EUR", "USD", "GBP"))


def _ligne_compte_quelconque(ligne):
    return _ligne_compte(ligne, None) is not None


def est_extrait(doc):
    """Forme « Extrait de compte » : une ligne de colonnes avec « Contre-partie » (ou C/P) et aucune ligne « Compte 9999 … » (forme d'origine)."""
    cp = False
    for l in doc.lignes():
        if not l.mots:
            continue
        if _ligne_compte_quelconque(l):
            return False
        if not cp:
            h = EnteteColonnes.depuis_ligne(l)
            cp = bool(h and "cp" in h.pos)
    return cp


def _queue_montants(mots):
    """Montants en fin de ligne, de gauche à droite -> ([(centimes, suffixe 'D'|'C'|None, mot)], indice du premier mot de la queue)."""
    out, i = [], len(mots)
    while i > 0:
        t = mots[i - 1].texte
        if t in ("D", "C") and i >= 2 and est_montant(mots[i - 2].texte):
            out.insert(0, (lire_montant(mots[i - 2].texte), t, mots[i - 2]))
            i -= 2
        elif len(t) > 4 and t[-1] in "DC" and est_montant(t[:-1]):
            out.insert(0, (lire_montant(t[:-1]), t[-1], mots[i - 1]))
            i -= 1
        elif est_montant(t):
            out.insert(0, (lire_montant(t), None, mots[i - 1]))
            i -= 1
        else:
            break
    return out, i


def _signe(v, suffixe):
    """Solde affiché -> valeurs signées possibles (débit positif)."""
    if suffixe == "D":
        return [abs(v)]
    if suffixe == "C":
        return [-abs(v)]
    return [v] if v == 0 else [v, -v]


def _entete_de_compte(ligne, zone_entete, cols):
    mots = ligne.mots
    if len(mots) < 2 or not _RE_NUM_COMPTE.fullmatch(mots[0].texte):
        return None
    if any(est_montant(m.texte) or est_date(m.texte) for m in mots):
        return None
    libelle = " ".join(m.texte for m in mots[1:])
    lettres = [ch for ch in libelle if ch.isalpha()]
    if len(lettres) < 2:
        return None
    majuscules = sum(ch.isupper() for ch in lettres) >= 0.8 * len(lettres)
    a_gauche = cols is None or mots[0].x0 <= cols.pos["date"][0] + 3 * cols.cw
    if zone_entete or (majuscules and a_gauche):
        return mots[0].texte, libelle
    return None


def _cote_par_position(cols, mot):
    if cols is None:
        return None
    c = cols._colonne_montant(mot)
    return c if c in ("debit", "credit") else None


class _Etat:
    def __init__(self):
        self.prec = None          # solde signé courant du compte (None : inconnu)


def _ouvrir_compte(gl, compte, numero, libelle, ligne, etat):
    if compte is None or compte.numero != numero:
        if numero in gl.comptes:
            compte = gl.comptes[numero]
            compte.anomalies.append(("compte_en_deux_endroits", ligne.page, ligne.numero))
        else:
            compte = gl.comptes[numero] = CompteGL(numero, libelle, ligne.page)
            compte.forme, compte.convention, compte.ouverture_vue = "extrait", "D", False
        etat.prec = compte.ecritures[-1].solde if compte.ecritures else 0
    if ligne.page not in compte.pages:
        compte.pages.append(ligne.page)
    gl.pages_avec_lecture.add(ligne.page)
    return compte


def lire_extrait(doc):
    """`document.Document` (forme « Extrait de compte ») -> `LectureGrandLivre` (mêmes objets que la forme d'origine ; `Ecriture.cp` = contre-partie).
    En haut de chaque page (jusqu'à la ligne de colonnes ou la première écriture) : en-tête ; la DERNIÈRE ligne « 9999 INTITULÉ » de cette zone ouvre le compte
    (une adresse « 1204 GENÈVE » plus haut n'en est donc pas un)."""
    gl = LectureGrandLivre(doc.source, doc.approximatif, doc.nb_pages)
    gl.forme = "extrait"
    gl.lignes_pied = gl.lignes_report = gl.lignes_total = 0
    gl.reports_differents = 0
    cols, compte, derniere, etat = None, None, None, _Etat()
    for page in doc.pages:
        zone_entete, derniere, candidat = True, None, None
        for ligne in page:
            mots = ligne.mots
            if not mots:
                continue
            n = norme(ligne.texte)
            queue, debut_queue = _queue_montants(mots)
            premier = mots[0].texte
            # pied de page « jj.mm.aaaa hh:mm … Page n » / « Page n »
            if not queue and ((est_date(premier) and len(mots) > 1 and _RE_HEURE.fullmatch(mots[1].texte)) or (_RE_PAGE.search(n) and len(mots) <= 8 and not n.startswith(DEBUTS_REPORT))):
                gl.lignes_pied += 1
                derniere = None
                continue
            if "extrait de compte" in n or "kontoauszug" in n or "estratto conto" in n:
                zone_entete, derniere, candidat = True, None, None
                gl.lignes_entete += 1
                continue
            h = EnteteColonnes.depuis_ligne(ligne)
            if h:
                cols, zone_entete, derniere = h, False, None
                if candidat:
                    compte = _ouvrir_compte(gl, compte, candidat[0], candidat[1], candidat[2], etat)
                    candidat = None
                if not gl.colonnes_reconnues:
                    gl.colonnes_reconnues = sorted(h.pos, key=lambda c: h.pos[c][0])
                gl.pages_avec_lecture.add(ligne.page)
                continue
            if zone_entete:
                if est_date(premier) and queue and cols is not None:              # page sans ligne de colonnes : la première écriture ferme l'en-tête
                    zone_entete = False
                    if candidat:
                        compte = _ouvrir_compte(gl, compte, candidat[0], candidat[1], candidat[2], etat)
                        candidat = None
                else:
                    dates = [m for m in mots if est_date(m.texte)]
                    if not queue and len(dates) == 2 and len(mots) <= 4 and gl.date_debut is None:     # période « 01.01.2025 - 31.12.2025 »
                        _periode(gl, ligne)
                    ec = _entete_de_compte(ligne, True, cols)
                    if ec:
                        candidat = (ec[0], ec[1], ligne)
                    gl.lignes_entete += 1
                    continue
            ec = _entete_de_compte(ligne, False, cols)
            if ec:
                compte = _ouvrir_compte(gl, compte, ec[0], ec[1], ligne, etat)
                derniere = None
                continue
            if cols is None:
                gl.lignes_entete += 1
                continue
            if compte is not None and queue and _RE_OUVERTURE.search(n) and not compte.ecritures:
                # « Solde à nouveau » / « Report de l'exercice précédent » (daté ou non) : solde d'ouverture affiché (dernier montant)
                v, suf, _ = queue[-1]
                ouv = _signe(v, suf)[0] if suf else (-v if compte.numero[:1] in "23" else v)
                if not compte.ouverture_vue:
                    compte.ouverture_vue, compte.ouverture_affichee = True, ouv
                else:
                    compte.anomalies.append(("solde_a_nouveau_repete", ligne.page, ligne.numero))
                etat.prec, derniere = compte.ouverture_affichee, None
                gl.pages_avec_lecture.add(ligne.page)
                continue
            if not est_date(premier) and n.startswith(DEBUTS_REPORT) and (queue or "page" in n):
                derniere = None
                gl.lignes_report += 1
                if compte is not None and queue and etat.prec is not None and etat.prec not in _signe(queue[-1][0], queue[-1][1]):
                    compte.anomalies.append(("report_different", ligne.page, ligne.numero))
                    gl.reports_differents += 1
                continue
            if not est_date(premier) and n.startswith("total") and queue:
                derniere = None
                if n.startswith(TOTAUX_GENERAUX):
                    gl.lignes_total += 1
                    continue
                if compte is None:
                    gl.non_comprises.append((ligne.page, ligne.numero, "total_hors_compte"))
                    continue
                vals = {"debit": None, "credit": None, "solde": None}
                if len(queue) == 3:
                    vals["debit"], vals["credit"] = queue[0][0], queue[1][0]
                    vals["solde"] = _signe(queue[2][0], queue[2][1])[0]
                else:
                    for v, suf, m in queue:
                        c = cols._colonne_montant(m)
                        vals[c] = _signe(v, suf)[0] if c == "solde" else v
                compte.totaux.append({"libelle": "Total", "debit": vals["debit"], "credit": vals["credit"], "solde": vals["solde"], "page": ligne.page, "ligne": ligne.numero})
                gl.lignes_total += 1
                gl.pages_avec_lecture.add(ligne.page)
                continue
            if est_date(premier) and queue:
                derniere = _ecriture_extrait(gl, compte, cols, ligne, queue, debut_queue, etat)
                continue
            if not queue and derniere is not None:
                _suite_extrait(derniere, cols, mots)
                gl.lignes_suite += 1
                gl.pages_avec_lecture.add(ligne.page)
                continue
            derniere = None
            gl.non_comprises.append((ligne.page, ligne.numero, "montant_sans_date" if queue else ("ecriture_sans_debit_ni_credit" if est_date(premier) else "texte_isole")))
    return gl


def _ecriture_extrait(gl, compte, cols, ligne, queue, debut_queue, etat):
    """Ligne datée -> `Ecriture` ajoutée au compte (et rendue), ou None (ligne rangée dans `non_comprises`)."""
    def refus(raison):
        gl.non_comprises.append((ligne.page, ligne.numero, raison))
        etat.prec = None
        return None
    if compte is None:
        return refus("ecriture_hors_compte")
    mots = ligne.mots
    # un montant collé au libellé (loin à gauche des colonnes de montants) n'en est pas un
    while queue and cols is not None and queue[0][2].x1 < cols.debut_montants - 2 * cols.cw:
        queue.pop(0)
        debut_queue += 1
    if not queue:
        return refus("ecriture_sans_debit_ni_credit")
    if len(queue) > 3:
        return refus("plusieurs_montants_dans_une_colonne")
    corps = list(mots[1:debut_queue])
    cp = ""
    if corps:
        t = corps[-1].texte
        pres_cp = cols is None or "cp" not in cols.pos or corps[-1].x1 >= cols.pos["cp"][0] - 3 * cols.cw
        if (_RE_NUM_COMPTE.fullmatch(t) or norme(t) in CP_DIVERS) and pres_cp:
            cp = corps.pop().texte
    no = ""
    lim_lib = cols.pos["libelle"][0] - cols.cw / 2 if cols is not None and "libelle" in cols.pos else None
    lim_piece = cols.pos["piece"][0] - cols.cw / 2 if cols is not None and "piece" in cols.pos else None
    if corps and _RE_NO.fullmatch(corps[0].texte) and (lim_lib is None or corps[0].x0 < lim_lib) and (lim_piece is None or corps[0].x0 < lim_piece):
        no = corps.pop(0).texte
    piece = []
    if lim_lib is not None:
        while corps and corps[0].x0 < lim_lib:
            piece.append(corps.pop(0))
    else:                                                     # sans position : « U CHF » (mouvement bancaire) ou un code court
        if len(corps) > 2 and len(corps[0].texte) <= 3 and corps[1].texte in DEVISES:
            piece = corps[:2]
            corps = corps[2:]
        elif len(corps) > 1 and len(corps[0].texte) <= 3 and corps[0].texte.upper() == corps[0].texte:
            piece = [corps.pop(0)]
    libelle = _texte(corps)
    # sens des montants : chaîne des soldes d'abord, position ensuite
    debit = credit = solde = None
    if len(queue) == 3:
        debit, credit = queue[0][0], queue[1][0]
        cands = _signe(queue[2][0], queue[2][1])
        mvt = debit - credit
        solde = next((s for s in cands if etat.prec is not None and etat.prec + mvt == s), cands[0])
    elif len(queue) == 2:
        m, (sv, suf, smot) = queue[0][0], queue[1]
        cands = _signe(sv, suf)
        options = set()
        if etat.prec is not None and m != 0:
            for s in cands:
                if etat.prec + m == s:
                    options.add(("debit", s))
                if etat.prec - m == s:
                    options.add(("credit", s))
        cotes = {o[0] for o in options}
        if len(cotes) == 1:
            cote = cotes.pop()
            solde = next(s for c_, s in options)
        else:
            cote = _cote_par_position(cols, queue[0][2])
            if cote is None:
                return refus("sens_indetermine")
            attendu = None if etat.prec is None else etat.prec + (m if cote == "debit" else -m)
            solde = attendu if attendu in cands else (cands[0] if len(cands) == 1 else None)
            if (attendu is not None and solde is not None and solde != attendu and not compte.ecritures and not compte.ouverture_vue
                    and compte.ouverture_affichee is None):
                # première écriture d'un compte qui ne boucle pas depuis zéro : la forme n'imprime pas le solde d'ouverture -> déduit (solde affiché − mouvement), signalé
                compte.ouverture_affichee = solde - (m if cote == "debit" else -m)
                compte.anomalies.append(("ouverture_deduite", ligne.page, ligne.numero))
        if cote == "debit":
            debit = m
        else:
            credit = m
    else:
        m = queue[0][0]
        cote = _cote_par_position(cols, queue[0][2])
        if cote is None:
            return refus("sens_indetermine")
        if cote == "debit":
            debit = m
        else:
            credit = m
    mvt = (debit or 0) - (credit or 0)
    etat.prec = solde if solde is not None else (None if etat.prec is None else etat.prec + mvt)
    e = Ecriture(parse_date(mots[0].texte), cp, _texte(piece), [libelle] if libelle else [], debit, credit, solde, "", no, ligne.page, ligne.numero)
    compte.ecritures.append(e)
    if ligne.page not in compte.pages:
        compte.pages.append(ligne.page)
    gl.pages_avec_lecture.add(ligne.page)
    return e


def _suite_extrait(e, cols, mots):
    """Ligne de suite (sans date ni montant) : suite de la PIÈCE (« - 9A », dans la colonne Pièce) et / ou du LIBELLÉ."""
    piece, libelle = [], []
    if cols is not None and "libelle" in cols.pos:
        lim = cols.pos["libelle"][0] - cols.cw / 2
        fin = cols.pos["cp"][0] - cols.cw if "cp" in cols.pos else cols.debut_montants - cols.cw
        for m in mots:
            if m.x0 < lim:
                piece.append(m)
            elif m.x0 < fin:
                libelle.append(m)
    else:
        reste = list(mots)
        if len(reste) >= 2 and reste[0].texte in ("-", "–") and len(reste[1].texte) <= 6:
            piece, reste = reste[:2], reste[2:]
        libelle = reste
    if piece:
        e.piece = (e.piece + " " + _texte(piece)).strip()
    if libelle:
        e.libelle.append(_texte(libelle))


def diagnostic(gl):
    """Comptages seulement (aucune valeur, aucun libellé, aucun numéro de compte) : pour l'essai sur de vrais fichiers."""
    ecarts = Counter()
    en_ecart = 0
    for k in gl.comptes.values():
        codes = [x[0] for x in controle_compte(k)["ecarts"]]
        en_ecart += bool(codes)
        ecarts.update(codes)
    ecr = [e for _, e in gl.ecritures()]
    return {"forme": getattr(gl, "forme", "compte"), "pages": gl.nb_pages, "comptes": len(gl.comptes), "ecritures": len(ecr),
            "ecritures_avec_contrepartie": sum(1 for e in ecr if e.cp), "comptes_avec_total": sum(1 for k in gl.comptes.values() if k.totaux),
            "comptes_en_ecart": en_ecart, "ecarts_par_code": dict(sorted(ecarts.items())), "lignes_suite": gl.lignes_suite,
            "lignes_entete": gl.lignes_entete, "lignes_pied": getattr(gl, "lignes_pied", 0), "lignes_report": getattr(gl, "lignes_report", 0),
            "lignes_non_comprises": len(gl.non_comprises), "non_comprises_par_raison": dict(sorted(Counter(r for _, _, r in gl.non_comprises).items())),
            "colonnes": list(gl.colonnes_reconnues), "periode_lue": gl.date_fin is not None, "debit_egal_credit": gl.total_debit == gl.total_credit}
