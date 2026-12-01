"""Lecture des COMPTES ANNUELS (PDF avec texte) : « Bilan au <date> », « Compte de résultat pour l'exercice », « Annexe aux comptes annuels »,
« Proposition du Conseil d'administration concernant l'emploi du bénéfice ».

Mise en page attendue : une colonne de libellés, deux colonnes de montants (exercice, exercice précédent) dont les en-têtes (années ou dates)
donnent la position. Une ligne peut porter un numéro de compte (comptes détaillés) ou non (postes) : les deux cas sont lus.
Libellé sur deux lignes : la suite d'un libellé commence par une minuscule ; une ligne courte sans montant qui commence par une majuscule est un titre.
Rien n'est deviné : une ligne non classable est rangée dans `non_comprises`. Le `diagnostic()` ne contient aucune valeur.

ORIGINE (copie adaptée, BILL-RC54, 01/12/2026) — `/root/akin-m-bilan/infra/vault-mac/bilan-societe/akin_bilan/comptes_annuels.py` (Akin Bilan Société,
commit a890e55, sha256 de l'original 97adcbb7b4659b3a…). Adaptations : imports de ce paquet (`document`, `importation.releve_pdf`, `importation.montants`) ;
pas d'OCR (un scan est refusé) ; `soldes_par_compte` inchangé ; ajout de `postes_du_bilan` et `totaux` pour l'écran « Bilan de l'an dernier »."""
import re
from collections import Counter

from ..importation.montants import parse_date
from ..importation.releve_pdf import est_date, est_montant, lire_montant, norme
from .document import lignes_repetees

SECTIONS = (("bilan au", "bilan"), ("compte de resultat", "resultat"), ("compte de pertes et profits", "resultat"), ("annexe aux comptes", "annexe"),
            ("annexe", "annexe"), ("proposition du conseil", "proposition"), ("proposition", "proposition"))
_RE_PAGE = re.compile(r"\bpage\s+[0-9]{1,4}\b")
_RE_AN = re.compile(r"(19|20)[0-9]{2}")
_RE_TITRE_ANNEXE = re.compile(r"([0-9]{1,2})\.?\s+(\S.*)")
_RE_COMPTE = re.compile(r"[0-9]{4,6}")


class LigneCA:
    __slots__ = ("section", "cote", "numero", "libelle", "montant", "precedent", "page", "ligne", "nature")

    def __init__(self, section, cote, numero, libelle, montant, precedent, page, ligne, nature):
        self.section, self.cote, self.numero, self.libelle = section, cote, numero, libelle
        self.montant, self.precedent, self.page, self.ligne, self.nature = montant, precedent, page, ligne, nature


class LectureComptesAnnuels:
    def __init__(self, source, approximatif, nb_pages):
        self.source, self.approximatif, self.nb_pages = source, approximatif, nb_pages
        self.date_cloture = None
        self.lignes, self.annexe, self.titres, self.non_comprises = [], [], [], []
        self.sous_totaux = 0                   # BILL-RC54-GL : sous-totaux sans libellé (forme D/C), ignorés
        self.forme_dc = False                  # BILL-RC54-GL : montants suffixés « D » / « C »

    def de(self, section, cote=None, nature=None):
        return [l for l in self.lignes if l.section == section and (cote is None or l.cote == cote) and (nature is None or l.nature == nature)]

    def total(self, cote):
        """Ligne « Total actif » / « Total passif » (la dernière du côté), ou None."""
        t = [l for l in self.de("bilan", cote, "total") if norme(l.libelle) in ("total " + cote, "total des " + cote + "s", "total " + cote + "s", "total de l'" + cote,
                                                                                  "total du " + cote)]
        return t[-1] if t else None

    def resultat(self):
        r = self.de("resultat", nature="resultat")
        return r[-1] if r else None

    def diagnostic(self):
        par_page = Counter(p for p, _, _ in self.non_comprises)
        return {"source": self.source, "lecture_approximative": self.approximatif, "pages": self.nb_pages,
                "date_de_cloture_lue": self.date_cloture is not None, "sections": sorted(set(l.section for l in self.lignes) | ({"annexe"} if self.annexe else set())),
                "lignes_bilan": len(self.de("bilan")), "comptes_numerotes": sum(1 for l in self.lignes if l.numero),
                "lignes_resultat": len(self.de("resultat")), "sections_d_annexe": len(self.annexe),
                "lignes_proposition": len(self.de("proposition")), "total_actif_lu": self.total("actif") is not None,
                "total_passif_lu": self.total("passif") is not None, "lignes_non_comprises": len(self.non_comprises),
                "lignes_non_comprises_par_page": dict(sorted(par_page.items()))}


def _ancres(ligne):
    """Ligne d'en-tête des colonnes : une ou deux années / dates à droite -> [x1 exercice, x1 précédent]."""
    vals = [m for m in ligne.mots if _RE_AN.fullmatch(m.texte) or est_date(m.texte)]
    if not vals or len(vals) > 2:
        return None
    avant = [m for m in ligne.mots if m.x1 <= vals[0].x0]
    if len(avant) + len(vals) != len(ligne.mots) or len(avant) > 3:
        return None
    if avant and vals[0].x0 - avant[-1].x1 < 10 * ligne.largeur_car():   # « Comptes annuels 2025 » : un titre, pas un en-tête de colonnes
        return None
    return [m.x1 for m in vals]


def _section(n):
    for debut, nom in SECTIONS:
        if n.startswith(debut):
            return nom
    # BILL-RC54-GL : titre de page « SOCIÉTÉ SARL … Bilan » / « … Compte de résultat » (le nom de la société avant le titre)
    for fin, nom in (("bilan", "bilan"), ("compte de resultat", "resultat"), ("compte de pertes et profits", "resultat")):
        if n == fin or n.endswith(" " + fin):
            return nom
    return None


_COTES = ("actif", "actifs", "passif", "passifs")
_MOTS_ENTETE = frozenset(("total", "totaux", "chf", "exercice", "montant", "montants", "solde", "soldes"))


def _cote_entete(n):
    """« Actif » / « PASSIF … Total » (en-tête de côté, éventuellement suivi des titres de colonnes) -> 'actif' | 'passif' | None."""
    mots = n.split()
    if not mots or mots[0] not in _COTES:
        return None
    if all(m in _MOTS_ENTETE or _RE_AN.fullmatch(m) or est_date(m) for m in mots[1:]):
        return mots[0].rstrip("s")
    return None


def _montants_fin(mots):
    """Montants en fin de ligne (au plus deux), suffixe « D » / « C » compris -> ([(mot montant, suffixe|None)], reste des mots)."""
    mots, out = list(mots), []
    while mots and len(out) < 2:
        t = mots[-1].texte
        if t in ("D", "C") and len(mots) >= 2 and est_montant(mots[-2].texte):
            out.insert(0, (mots[-2], t))
            del mots[-2:]
        elif len(t) > 4 and t[-1] in "DC" and est_montant(t[:-1]):
            m = mots.pop()
            out.insert(0, (_Mot(m, t[:-1]), t[-1]))
        elif est_montant(t):
            out.insert(0, (mots.pop(), None))
        else:
            break
    return out, mots


class _Mot:
    """Mot montant sans son suffixe collé (« 1'234.50D » -> « 1'234.50 »), mêmes positions."""
    __slots__ = ("x0", "x1", "y", "h", "texte")

    def __init__(self, m, texte):
        self.x0, self.x1, self.y, self.h, self.texte = m.x0, m.x1, getattr(m, "y", 0), getattr(m, "h", 0), texte


def _signe_dc(v, suffixe, section, cote, numero):
    """Montant affiché + suffixe D/C -> montant dans le sens NATUREL de la ligne (actif et charges au débit, passif et produits au crédit)."""
    if v is None or suffixe is None:
        return v
    if section == "bilan":
        naturel = "D" if cote == "actif" else "C"
    elif numero:
        naturel = "C" if numero[0] in "37" else "D"
    else:
        return abs(v)
    return abs(v) if suffixe == naturel else -abs(v)


def lire_comptes_annuels(doc):
    """`document.Document` -> `LectureComptesAnnuels`."""
    ca = LectureComptesAnnuels(doc.source, doc.approximatif, doc.nb_pages)
    section, cote, ancres, en_attente, derniere = None, None, None, None, None
    annexe_cour = None
    repetees = lignes_repetees(doc)
    for page in doc.pages:
        for ligne in page:
            if not ligne.mots:
                continue
            n = norme(ligne.texte)
            avec_suffixe, mots = _montants_fin(ligne.mots)
            montants_fin = [m for m, _ in avec_suffixe]
            suffixes = [x for _, x in avec_suffixe]
            if any(suffixes):
                ca.forme_dc = True
            if (ligne.page, ligne.numero) in repetees:
                # BILL-RC54-GL : un en-tête de page répété (« SOCIÉTÉ SARL … Bilan », date de clôture) dit quand même la section et la date
                s = _section(n) if not montants_fin else None
                if s and s != section:
                    section, cote, en_attente, derniere = s, None, None, None
                    ca.titres.append((ligne.page, " ".join(m.texte for m in ligne.mots)))
                if section == "bilan" and ca.date_cloture is None and len(ligne.mots) == 1 and est_date(ligne.mots[0].texte):
                    ca.date_cloture = parse_date(ligne.mots[0].texte)
                continue
            if _RE_PAGE.search(n) and not montants_fin:
                continue
            if not montants_fin and len(ligne.mots) <= 3 and est_date(ligne.mots[0].texte) and all(est_date(m.texte) or ":" in m.texte for m in ligne.mots):
                if section == "bilan" and ca.date_cloture is None and len(ligne.mots) == 1:      # « 31.12.2025 » sous le titre « Bilan »
                    ca.date_cloture = parse_date(ligne.mots[0].texte)
                continue                                                                          # date (et heure) d'édition en pied de page
            s = _section(n) if not montants_fin else None
            if s:
                if s != section:
                    cote = None
                section, en_attente, derniere = s, None, None
                ca.titres.append((ligne.page, " ".join(m.texte for m in ligne.mots)))
                if s == "bilan":
                    dates = [m.texte for m in ligne.mots if est_date(m.texte)]
                    if dates and ca.date_cloture is None:
                        ca.date_cloture = parse_date(dates[0])
                continue
            a = _ancres(ligne) if not montants_fin else None
            if a:
                ancres = a
                continue
            if section is None:
                continue                                          # en-tête du document (société, « Comptes annuels <année> »)
            if section == "annexe":
                m = _RE_TITRE_ANNEXE.fullmatch(ligne.texte.strip())
                if m and not montants_fin and int(m.group(1)) <= 30 and m.group(2)[:1].isupper():
                    annexe_cour = [m.group(1), m.group(2), []]
                    ca.annexe.append(annexe_cour)
                elif annexe_cour is not None:
                    annexe_cour[2].append(ligne.texte)
                else:
                    ca.non_comprises.append((ligne.page, ligne.numero, "texte_d_annexe_hors_section"))
                continue
            if section == "bilan" and not montants_fin and _cote_entete(n):
                cote, en_attente, derniere = _cote_entete(n), None, None
                continue
            if any(est_montant(m.texte) for m in mots):
                ca.non_comprises.append((ligne.page, ligne.numero, "montant_dans_le_libelle"))
                en_attente = derniere = None
                continue
            numero = ""
            if len(mots) > 1 and _RE_COMPTE.fullmatch(mots[0].texte):
                numero = mots.pop(0).texte
            texte = " ".join(m.texte for m in mots)
            commence_minuscule = texte[:1].islower()
            if not montants_fin:
                if commence_minuscule and not numero and derniere is not None:
                    derniere.libelle += " " + texte                 # suite du libellé de la ligne précédente
                elif commence_minuscule and not numero and en_attente is not None:
                    en_attente[1] += " " + texte
                elif texte:
                    if en_attente is not None:
                        ca.lignes.append(LigneCA(section, cote, "", " ".join(en_attente).strip(), None, None, ligne.page, ligne.numero - 1, "titre"))
                    en_attente, derniere = [numero, texte], None     # début d'un libellé sur deux lignes, ou titre
                continue
            if en_attente is not None:
                if (commence_minuscule and not numero) or not texte:
                    numero, texte = en_attente[0], (en_attente[1] + " " + texte).strip()
                else:
                    ca.lignes.append(LigneCA(section, cote, "", " ".join(en_attente).strip(), None, None, ligne.page, ligne.numero - 1, "titre"))
                en_attente = None
            if not texte:
                derniere = None
                if any(suffixes):                                      # BILL-RC54-GL : sous-total (forme D/C) : ignoré, les TOTAL ACTIF / PASSIF sont lus
                    ca.sous_totaux += 1
                else:
                    ca.non_comprises.append((ligne.page, ligne.numero, "montant_sans_libelle"))
                continue
            v = _ranger(montants_fin, ancres, ligne.largeur_car())
            if v is None:
                ca.non_comprises.append((ligne.page, ligne.numero, "deux_montants_dans_une_colonne"))
                derniere = None
                continue
            if any(suffixes):
                v = tuple(_signe_dc(x, sx, section, cote, numero) for x, sx in zip(v, suffixes + [None] * (2 - len(suffixes))))
            nt = norme(texte)
            if nt.startswith("total"):
                nature = "total"
            elif section in ("resultat", "bilan") and re.match(r"(benefice|perte|resultat)( net)? de l'exercice", nt):
                nature = "resultat"
            else:
                nature = "compte" if numero else "poste"
            derniere = LigneCA(section, cote, numero, texte, v[0], v[1], ligne.page, ligne.numero, nature)
            ca.lignes.append(derniere)
        if en_attente is not None:
            ca.lignes.append(LigneCA(section, cote, "", " ".join(en_attente).strip(), None, None, page[-1].page if page else 0, 0, "titre"))
            en_attente = None
        derniere = None
    return ca


def _ranger(montants, ancres, cw):
    if not montants:
        return (None, None)
    if not ancres:
        return (lire_montant(montants[0].texte), lire_montant(montants[1].texte) if len(montants) > 1 else None)
    out = [None, None]
    for m in montants:
        k = min(range(len(ancres)), key=lambda i: abs(m.x1 - ancres[i]))
        if out[k] is not None:
            return None
        out[k] = lire_montant(m.texte)
    return tuple(out)


def soldes_par_compte(ca):
    """Comptes numérotés du bilan -> {numéro: centimes, débit positif} (actif tel quel, passif changé de signe). Vide si le document n'a que des postes."""
    s = {}
    for l in ca.de("bilan", nature="compte"):
        if l.montant is not None and l.cote in ("actif", "passif"):
            s[l.numero] = l.montant if l.cote == "actif" else -l.montant
    return s


def totaux(ca, colonne="montant"):
    """BILL-RC54 : (total de l'actif, total du passif) pour la colonne demandée (« montant » = exercice, « precedent ») : la ligne « Total » lue, sinon la
    somme des postes / comptes du côté (sans les titres ni les sous-totaux). None si rien n'est lu."""
    out = []
    for cote in ("actif", "passif"):
        t = ca.total(cote)
        if t is not None and getattr(t, colonne) is not None:
            out.append(getattr(t, colonne))
            continue
        vals = [getattr(l, colonne) for l in ca.de("bilan", cote) if l.nature in ("poste", "compte") and getattr(l, colonne) is not None]
        out.append(sum(vals) if vals else None)
    return tuple(out)


def resultat_du_bilan(ca, colonne="montant"):
    """BILL-RC54-GL : ligne « Résultat de l'exercice » du bilan (sens naturel du passif : bénéfice positif), ou None."""
    r = [l for l in ca.de("bilan", nature="resultat") if getattr(l, colonne) is not None]
    return getattr(r[-1], colonne) if r else None


def controle_bilan(ca, colonne="montant"):
    """Total de l'actif = total du passif, ou = total du passif + « Résultat de l'exercice » imprimé APRÈS le total du passif (forme D/C : le total du passif
    s'arrête aux capitaux propres du début d'exercice). -> ('ok' | 'ecart' | 'non_verifiable', écart en centimes ou None). Rien n'est corrigé."""
    ta, tp = totaux(ca, colonne)
    if ta is None or tp is None:
        return "non_verifiable", None
    if ta == tp:
        return "ok", 0
    tot = ca.total("passif")
    res = [l for l in ca.de("bilan", nature="resultat") if getattr(l, colonne) is not None]
    if res and tot is not None and (res[-1].page, res[-1].ligne) > (tot.page, tot.ligne):
        e = ta - tp - getattr(res[-1], colonne)
        return ("ok" if e == 0 else "ecart"), e
    return "ecart", ta - tp
