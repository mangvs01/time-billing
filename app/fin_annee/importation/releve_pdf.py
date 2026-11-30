"""Relevé de compte UBS en PDF AVEC COUCHE DE TEXTE (« Relevé de compte » / « Kontoauszug » / « Account statement » / « Estratto conto »). Lecture par
POSITION des colonnes : Date · Texte · Débit · Crédit · Valeur · Solde (la colonne Valeur peut être n'importe où, chez UBS entre Crédit et Solde).

Règle d'or : un relevé PDF dont les soldes ne bouclent pas est REFUSÉ, jamais corrigé ; un relevé PDF sans soldes est refusé aussi (rien ne permettrait de
vérifier la lecture). Sens d'un montant = sa COLONNE, confirmé par la CHAÎNE DES SOLDES (désaccord = refus). Report de solde entre pages contrôlé.
Pas d'OCR ni d'IA : un scan (aucun texte) est refusé. Diagnostic d'un tableau non reconnu : 3 premières lignes ANONYMISÉES (chiffres -> 9, lettres -> x).
Aucun message ne contient de libellé, de montant ni d'IBAN.

ORIGINE (copie adaptée, BILL-RC53, 29/11/2026) — Akin Bilan Société (`/root/akin-m-bilan/infra/vault-mac/bilan-societe/akin_bilan/`, commit 2a27673) :
`releve_pdf.py` (lecture du relevé, reports, totaux, lignes de suite du libellé, `_sens` copié de `GabaritBCL._sens` d'Akin Finances), `mots.py`
(mots positionnés -> lignes ; sans l'OCR ni l'enregistrement JSON), et dans `montants.py` : `est_montant`, `lire_montant`, `est_date`, `norme`.
Adaptations Time Billing : sortie = `Releve` / `Transaction` de ce paquet (centimes entiers, compte interne « ubs ») ; codes d'erreur de ce paquet ; dans
l'application, SEUL le lecteur intégré `pdf_texte` (bibliothèque standard ; positions déduites d'une chasse fixe : à confirmer sur un vrai relevé UBS).
`pdftotext` (poppler) n'est PAS dans l'image de production (python:3.12-slim) et ce paquet ne lance aucun programme (test `AucunReseau`) : il n'est
utilisable que par l'outil d'étalonnage hors application `outils/essai_releve_ubs.py`, qui passe son propre `extracteur` de mots."""
import re
import statistics
from dataclasses import dataclass, field

from . import pdf_texte
from .csv_detecte import anonymiser
from .modele import ErreurFormat, Releve, Transaction
from .montants import parse_date, parse_montant, sans_accents
from .normalisation import finaliser, nettoyer, sha256

COMPTE = "ubs"
NOMS = {"date": ("date", "datum", "data", "buchung", "buchungsdatum", "booking", "jour"), "valeur": ("valeur", "valuta", "value", "valutadatum"),
        "libelle": ("libelle", "texte", "text", "testo", "description", "beschreibung", "descrizione", "buchungstext", "designation", "avis", "details", "operation",
                    "operations", "mitteilung"),
        "debit": ("debit", "debits", "belastung", "belastungen", "lastschrift", "sortie", "sorties", "withdrawal", "withdrawals", "addebito", "addebiti"),
        "credit": ("credit", "credits", "gutschrift", "gutschriften", "entree", "entrees", "deposit", "deposits", "accredito", "accrediti"),
        "solde": ("solde", "saldo", "balance"), "montant": ("montant", "betrag", "amount", "importo")}
OUVERTURE = ("solde d'ouverture", "solde initial", "solde reporte", "report de solde", "solde precedent", "solde au debut", "ancien solde", "anfangssaldo",
             "eroffnungssaldo", "saldovortrag", "opening balance", "previous balance", "balance brought forward", "alter saldo", "saldo iniziale", "saldo riportato")
CLOTURE = ("solde de cloture", "solde final", "nouveau solde", "solde a la fin", "schlusssaldo", "neuer saldo", "closing balance", "new balance", "endsaldo",
           "kontostand", "saldo finale")
REPORTS = ("report", "a reporter", "ubertrag", "uebertrag", "carry", "carried", "transport", "riporto")
TOTAUX = ("total", "summe", "totale", "umsatz")
SUITE_MAX = 6
_RE_IBAN = re.compile(r"\b((?:CH|LI)[0-9]{2}(?:\s?[0-9A-Z]{4}){4}\s?[0-9A-Z])\b")
_RE_PERIODE = re.compile(r"([0-9]{1,2}\.[0-9]{1,2}\.[0-9]{2,4})\s*(?:-|–|au|bis|to|à|al)\s*([0-9]{1,2}\.[0-9]{1,2}\.[0-9]{2,4})")
_MOINS = "-−–‐"
_RE_MONTANT = re.compile(r"[%s]?(?:[0-9]{1,3}(?:['’`´ ][0-9]{3})+|[0-9]+)[.,][0-9]{2}[%s]?" % (_MOINS, _MOINS))
_RE_DATE = re.compile(r"([0-9]{1,2})\.([0-9]{1,2})\.([0-9]{4}|[0-9]{2})")


# ------------------------------------------------------------------------------------------------ montants et dates d'un document (copiés de montants.py du Bilan)
def norme(texte):
    t = sans_accents(texte or "").lower().replace("’", "'").replace("`", "'")
    return re.sub(r"\s+", " ", t).strip(" .:;")


def est_montant(mot):
    """Montant d'un document comptable : TOUJOURS deux décimales (« 1'234.50 », « -12.00 », « 12.00- ») ; un numéro ou un taux n'en est pas un."""
    return bool(_RE_MONTANT.fullmatch((mot or "").strip()))


def lire_montant(mot):
    t = (mot or "").strip()
    if not _RE_MONTANT.fullmatch(t):
        raise ErreurFormat("montant_illisible")
    neg = t[0] in _MOINS or t[-1] in _MOINS
    t = t.strip(_MOINS).replace(" ", "")
    try:
        v = parse_montant(t, decimal=t[-3])
    except ErreurFormat:
        raise ErreurFormat("montant_illisible") from None
    return -v if neg else v


def est_date(mot):
    m = _RE_DATE.fullmatch((mot or "").strip())
    if not m:
        return False
    try:
        parse_date(m.group(0))
    except ErreurFormat:
        return False
    return True


def _date(mot):
    try:
        return parse_date(mot)
    except ErreurFormat:
        raise ErreurFormat("date_illisible") from None


# ------------------------------------------------------------------------------------------------ mots positionnés -> lignes (copié de mots.py du Bilan)
class Mot:
    __slots__ = ("x0", "x1", "y", "h", "texte")

    def __init__(self, x0, x1, y, h, texte):
        self.x0, self.x1, self.y, self.h, self.texte = float(x0), float(x1), float(y), float(h), texte

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2


class Ligne:
    __slots__ = ("page", "y", "mots")

    def __init__(self, page, y, mots):
        self.page, self.y, self.mots = page, y, sorted(mots, key=lambda m: m.x0)

    @property
    def texte(self):
        return " ".join(m.texte for m in self.mots)

    def largeur_car(self):
        v = [(m.x1 - m.x0) / len(m.texte) for m in self.mots if m.texte and m.x1 > m.x0]
        return statistics.median(v) if v else 5.0


def _mots_texte(octets):
    pages = []
    for segs in pdf_texte.extraire_segments(octets):
        mots = []
        for x, y, corps, texte in segs:
            pas = pdf_texte.LARGEUR_CHASSE * corps
            i = 0
            for morceau in texte.split(" "):
                if morceau.strip():
                    x0 = x + i * pas
                    mots.append(Mot(x0, x0 + len(morceau) * pas, -y, corps, morceau.strip()))
                i += len(morceau) + 1
        pages.append(mots)
    return pages


def lignes_pdf(octets, extracteur=None):
    """PDF -> (liste de `Ligne` de haut en bas, page par page ; source utilisée). Sans `extracteur` : lecteur intégré `pdf_texte` (le seul de l'application).
    `extracteur(octets) -> [[Mot, …] par page]` : réservé à l'outil d'étalonnage hors application (source = son attribut `nom`)."""
    if extracteur is not None:
        pages, src = extracteur(octets), getattr(extracteur, "nom", "externe")
    else:
        pages, src = _mots_texte(octets), "texte"
    if not pages and not re.search(rb"/Type\s*/Page\b", octets):
        raise ErreurFormat("pdf_illisible")                           # aucune page dans le fichier : abîmé ou coupé, pas un scan
    if not any(pages):
        raise ErreurFormat("pdf_sans_texte")
    sortie = []
    for k, mots in enumerate(pages, 1):
        groupes, courante, y_ref, h_ref = [], [], None, None
        for m in sorted(mots, key=lambda m: (m.y, m.x0)):
            if courante and abs(m.y - y_ref) <= max(h_ref, m.h, 1.0) * 0.5:
                courante.append(m)
                continue
            if courante:
                groupes.append(courante)
            courante, y_ref, h_ref = [m], m.y, m.h
        if courante:
            groupes.append(courante)
        sortie += [Ligne(k, statistics.median(w.y for w in g), g) for g in groupes]
    return sortie, src


# ------------------------------------------------------------------------------------------------ lecture du relevé
@dataclass
class LuPdf:
    releve: Releve
    iban: str = ""
    source: str = ""
    avertissements: list = field(default_factory=list)


def _role(mot):
    n = norme(mot).strip(".:").replace(" ", "")
    for role, noms in NOMS.items():
        if n in noms:
            return role
    return None


def _entete(ligne):
    """Ligne des colonnes -> {rôle: (x0, x1)} si date + libellé + (débit et crédit, ou montant)."""
    pos = {}
    for m in ligne.mots:
        r = _role(m.texte)
        if r and r not in pos:
            pos[r] = (m.x0, m.x1)
    if "date" in pos and "libelle" in pos and (("debit" in pos and "credit" in pos) or "montant" in pos):
        return pos
    return None


def _centre(p):
    return (p[0] + p[1]) / 2


def _colonne_montant(m, pos):
    roles = [r for r in ("debit", "credit", "solde", "montant") if r in pos]
    return min(roles, key=lambda r: min(abs(m.x1 - pos[r][1]), abs(m.cx - _centre(pos[r]))))


def _contient(n, phrases):
    return any(p in n for p in phrases)


def apercu(octets, extracteur=None):
    """Les 3 premières lignes de texte du PDF, ANONYMISÉES (diagnostic d'un tableau non reconnu)."""
    try:
        lignes, _ = lignes_pdf(octets, extracteur)
    except ErreurFormat:
        return []
    return [anonymiser(l.texte) for l in lignes if l.mots][:3]


def lire_releve_pdf(octets, extracteur=None):
    """octets d'un PDF -> `LuPdf`. Lève `ErreurFormat` (code) : pdf_sans_texte (scan), pdf_protege, pdf_illisible, pdf_tableau_introuvable…
    Les anomalies (report, sens, totaux) sont posées dans `releve.anomalies` : le contrôle d'intégrité les refuse ensuite."""
    lignes_doc, src = lignes_pdf(octets, extracteur)
    devise, iban, ouverture, cloture = "CHF", "", None, None
    p_debut = p_fin = None
    anomalies, avert = [], []
    pos, courant, zone, lignes, totaux, reports = None, None, False, [], None, 0
    for ligne in lignes_doc:
        if not ligne.mots:
            continue
        n = norme(ligne.texte)
        h = _entete(ligne)
        if h:
            pos, zone, courant = h, True, None
            continue
        if not iban:
            m = _RE_IBAN.search(ligne.texte)
            if m:
                iban = re.sub(r"\s", "", m.group(1))
        if p_debut is None and ("periode" in n or "zeitraum" in n or "period" in n or "periodo" in n or " du " in " %s " % n):
            m = _RE_PERIODE.search(ligne.texte)
            if m:
                try:
                    p_debut, p_fin = _date(m.group(1)), _date(m.group(2))
                except ErreurFormat:
                    anomalies.append("periode_illisible")
        if not zone and re.search(r"\b(CHF|EUR|USD|GBP)\b", ligne.texte):
            devise = re.search(r"\b(CHF|EUR|USD|GBP)\b", ligne.texte).group(1)
        montants = [m for m in ligne.mots if est_montant(m.texte)]
        if not zone:
            if montants and _contient(n, OUVERTURE):
                ouverture = lire_montant(montants[-1].texte)
            continue
        premier = ligne.mots[0].texte
        if est_date(premier) and not _contient(n, OUVERTURE + CLOTURE) and not (len(ligne.mots) > 1 and norme(ligne.mots[1].texte).strip(".:") in REPORTS):
            courant = _ecriture(ligne, pos, anomalies)
            if courant is not None:
                lignes.append(courant)
            continue
        if montants:
            courant = None
            cases = _par_colonne(montants, pos)
            valeur = cases.get("solde", lire_montant(montants[-1].texte))
            if _contient(n, OUVERTURE) and not lignes:
                if ouverture is not None and ouverture != valeur:
                    anomalies.append("report_incoherent")
                ouverture = valeur
            elif _contient(n, REPORTS) or _contient(n, OUVERTURE):
                reports += 1                                       # report de solde entre deux pages : doit être le solde courant
                attendu = _solde_courant(lignes, ouverture)
                if attendu is not None and valeur != attendu:
                    anomalies.append("report_incoherent")
            elif _contient(n, TOTAUX) and ("debit" in cases or "credit" in cases):
                totaux = [abs(cases.get("debit", 0)), abs(cases.get("credit", 0))]
                if "solde" in cases:
                    cloture = cases["solde"]
            elif _contient(n, CLOTURE) or len(montants) == 1:
                cloture = valeur
            continue
        if (courant is not None and courant["suite"] < SUITE_MAX and ligne.page == courant["page"] and ligne.y - courant["y"] <= 2.2 * max(m.h for m in ligne.mots)
                and ligne.mots[0].x0 >= pos["libelle"][0] - 2 * ligne.largeur_car() and ligne.mots[-1].x1 <= _fin_libelle(pos)):
            courant["libelle"] += " " + ligne.texte                  # libellé sur plusieurs lignes (lignes voisines seulement)
            courant["suite"] += 1
            courant["y"] = ligne.y
            continue
        courant = None
    if not zone:
        raise ErreurFormat("pdf_tableau_introuvable")
    if not lignes:
        raise ErreurFormat("aucune_ligne")
    _sens(lignes, ouverture, anomalies)
    ops = []
    for l in lignes:
        propre, mode, ref = nettoyer(l["libelle"])
        ops.append(Transaction(compte=COMPTE, date=l["date"], valeur=l["valeur"], montant_centimes=l["montant"], devise=devise, libelle=propre or l["libelle"] or "(sans libellé)",
                               libelle_brut=l["libelle"], reference=ref, type_reference="QRR" if ref else None, mode=mode, solde_apres=l["solde"], source=sha256(octets)))
    ops = finaliser(ops)
    if any(a < b for a, b in zip([o.date for o in ops][1:], [o.date for o in ops])):
        anomalies.append("dates_hors_ordre")
    if totaux is not None:
        debits = sum(-o.montant_centimes for o in ops if o.montant_centimes < 0)
        credits = sum(o.montant_centimes for o in ops if o.montant_centimes > 0)
        if totaux != [debits, credits]:
            anomalies.append("totaux_imprimes_differents")
    if reports:
        avert.append("reports_de_solde_controles")
    declaree = bool(p_debut and p_fin)
    r = Releve(compte=COMPTE, format="pdf", sha256=sha256(octets), devise=devise, transactions=ops, solde_ouverture=ouverture, solde_cloture=cloture,
               origine_soldes="fichier" if ouverture is not None and cloture is not None else None, periode_debut=p_debut or ops[0].date,
               periode_fin=p_fin or ops[-1].date, periode_declaree=declaree, anomalies=anomalies)
    return LuPdf(r, iban, src, avert)


def _fin_libelle(pos):
    autres = [p[0] for k, p in pos.items() if k not in ("date", "libelle") and p[0] > pos["libelle"][0]]
    return min(autres) if autres else float("inf")


def _par_colonne(montants, pos):
    cases = {}
    for m in montants:
        cases.setdefault(_colonne_montant(m, pos), lire_montant(m.texte))
    return cases


def _solde_courant(lignes, ouverture):
    s = ouverture
    for l in lignes:
        s = l["solde"] if l["solde"] is not None else (s + l["sens"] * l["montant_abs"] if s is not None else None)
    return s


def _ecriture(ligne, pos, anomalies):
    mots = list(ligne.mots)
    try:
        date = _date(mots[0].texte)
    except ErreurFormat:
        anomalies.append("ligne_illisible")
        return None
    valeur, cases, texte = None, {}, []
    for m in mots[1:]:
        if valeur is None and est_date(m.texte) and "valeur" in pos and abs(m.cx - _centre(pos["valeur"])) < abs(m.cx - _centre(pos["libelle"])):
            valeur = _date(m.texte)                                   # colonne Valeur, où qu'elle soit (UBS : entre Crédit et Solde)
        elif est_montant(m.texte) and m.x1 > pos["libelle"][0] + 10 * ligne.largeur_car():
            c = _colonne_montant(m, pos)
            if c in cases:
                anomalies.append("ligne_illisible")
                return None
            cases[c] = lire_montant(m.texte)
        else:
            texte.append(m.texte)
    if "montant" in cases:
        mt, sens = abs(cases["montant"]), (-1 if cases["montant"] < 0 else 1)
    elif "debit" in cases or "credit" in cases:
        if "debit" in cases and "credit" in cases:
            anomalies.append("ligne_illisible")
            return None
        mt, sens = (abs(cases["debit"]), -1) if "debit" in cases else (abs(cases["credit"]), 1)
    else:
        anomalies.append("ligne_sans_montant")
        return None
    return {"date": date, "valeur": valeur or date, "libelle": " ".join(texte), "montant_abs": mt, "sens": sens, "solde": cases.get("solde"), "suite": 0,
            "page": ligne.page, "y": ligne.y}


def _sens(lignes, ouverture, anomalies):
    """Sens de la colonne, confirmé par la chaîne des soldes ; divergence = anomalie (le relevé sera refusé)."""
    prec = ouverture
    for k, l in enumerate(lignes, 1):
        deduit = None
        if prec is not None and l["solde"] is not None:
            if prec + l["montant_abs"] == l["solde"] and prec - l["montant_abs"] != l["solde"]:
                deduit = 1
            elif prec - l["montant_abs"] == l["solde"] and prec + l["montant_abs"] != l["solde"]:
                deduit = -1
        if deduit is not None and l["sens"] != deduit:
            anomalies.append("sens_incoherent")
        l["montant"] = l["sens"] * l["montant_abs"]
        prec = l["solde"] if l["solde"] is not None else (prec + l["montant"] if prec is not None else None)
