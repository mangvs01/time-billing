"""BILL-RC54 — le TIERS d'un mouvement UBS (à qui l'on paie, de qui l'on reçoit) : nom sans adresse, IBAN (empreinte seulement), mode de paiement, motif court.

Pourquoi (propriétaire, 30/11) : « il ne reconnaît pas les mêmes charges, et on doit les classer les mêmes salaires etc. à chaque fois ». Les exports CSV UBS
mettent tout dans trois descriptions : Description1 = « Nom Du Tiers;Rue 99; 9999 Ville; Pays », Description2 = le mode (« Crédit », « Ordre e-banking »,
« Paiement carte… »), Description3 = « Raison du paiement: … ; No de transaction … ; IBAN: CH99 … » (structure relevée par le superviseur sur les vrais
fichiers, valeurs masquées). Le libellé recollé change chaque mois (mois du salaire, numéros, dates) : une règle apprise sur lui ne revenait jamais. Le
nom du tiers (1er segment de Description1) et son IBAN, eux, reviennent : c'est sur eux que portent désormais les règles apprises.

Deux entrées : `extraire(cellules)` à l'import (les descriptions séparées sont connues) ; `depuis_libelle(libelle)` pour les mouvements déjà importés
(libellé recollé : on retrouve le nom par le premier « ; » et les marques de mode). `pour_mouvement(...)` combine les deux pour le moteur de classement.
Garanties : aucune IA, aucun réseau ; l'IBAN du tiers n'est rendu que sous forme d'EMPREINTE (SHA-256, comme celui du compte) et de ses 4 derniers
caractères ; la clé d'un tiers ne garde ni chiffre, ni accent, ni forme juridique (« Gérance du Lac SA » = « gerance du lac »)."""
import functools
import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from . import iban as ibanlib

NOM_MAX, MOTIF_MAX, CLE_MAX = 80, 60, 80


@dataclass(frozen=True)
class Tiers:
    nom: str = ""                      # nom affiché, sans adresse ni numéros techniques ("" : inconnu)
    cle: Optional[str] = None          # nom normalisé : clé des règles « même tiers » (None : rien de stable)
    iban: Optional[str] = None         # EMPREINTE de l'IBAN du tiers (jamais l'IBAN en clair)
    iban_fin: Optional[str] = None     # 4 derniers caractères, pour l'affichage
    mode: Optional[str] = None         # credit | ebanking | carte | twint | lsv | ebill | ordre_permanent | qr | frais | retrait | None
    motif: str = ""                    # motif court (« Salaire novembre 2026 »)

    def affiche(self, libelle=""):
        """Libellé affiché : tiers + motif court ; à défaut, le libellé d'origine."""
        if self.nom and self.motif and _plat(self.motif) not in _plat(self.nom):
            return "%s — %s" % (self.nom, self.motif)
        return self.nom or (libelle or "")[:NOM_MAX + MOTIF_MAX]


def _plat(s):
    """Sans accents et en minuscules, MÊME LONGUEUR que `s` (les positions trouvées sur le texte plat valent pour le texte d'origine)."""
    out = []
    for ch in s or "":
        d = unicodedata.normalize("NFKD", ch)[:1] or ch
        low = d.lower()
        out.append(low if len(low) == 1 else d)
    return "".join(out)


def _espaces(s):
    return re.sub(r"\s+", " ", s or "").strip()


# modes : cherchés dans Description2 (ou au début de Description1, ancienne forme « Crédit; Client… ») ; l'ordre compte (« paiement carte » est une carte)
MODES = (
    ("retrait", r"retrait|bargeldbezug|\bbezug\b|withdrawal|prelievo|bancomat"),
    ("twint", r"\btwint\b"),
    ("carte", r"\bcarte\b|\bkarte|kartenzahlung|\bcard\b|\bcarta\b|maestro|v pay"),
    ("lsv", r"\blsv\b|prelevement|debit direct|lastschrift|direct debit|addebito diretto"),
    ("ebill", r"\bebill\b|e-bill|e-facture|e-rechnung|e-fattura"),
    ("ordre_permanent", r"ordre permanent|dauerauftrag|standing order|ordine permanente"),
    ("qr", r"\bqr\b|qr-facture|qr-rechnung|qr-bill"),
    ("frais", r"^prix pour|preis fur|price for|prezzo per|\bfrais\b|gebuhr|\bfees?\b|decompte de prix|preisabrechnung|kontofuhrung|tenue de compte|commission"),
    ("credit", r"^credit\b|gutschrift|^accredito|^versement|einzahlung|incoming|^entree"),
    ("ebanking", r"e-banking|paiement|zahlung|payment|pagamento|virement|uberweisung|transfer|bonifico|\bordre\b|auftrag"),
)
# un segment qui n'est QUE le mode (« Crédit », « Achat carte de débit ») n'est pas un nom de tiers
RE_SEULEMENT_MODE = re.compile(
    r"(credit|debit|virement|paiement|achat|versement|retrait|prelevement( lsv)?|lsv|twint|ordre( groupe)?( e-banking)?|e-banking|ordre permanent|"
    r"(achat|paiement|retrait)( par| avec)? carte( de (debit|credit))?|paiement qr(-facture)?|qr-facture|gutschrift|belastung|zahlung|kartenzahlung|"
    r"e-banking-auftrag|dauerauftrag|lastschrift|payment|card payment|debit card|credit card|accredito|addebito|bonifico|pagamento|ebill|e-facture)\W*\Z")
# segments techniques : jamais un nom de tiers
RE_TECHNIQUE = re.compile(
    r"(raison du paiement|motif( du paiement)?|communications?|mitteilungen?|zahlungsgrund|payment reason|reason for payment|causale|"
    r"no de transaction|n[o°]\.? de transaction|transaction no|transaktions-?nr|numero di transazione|iban|compte|konto|account|conto|"
    r"references?|referenz|riferimento|ref\b|carte|karte|card|carta|date|datum|frais de|gebuhr|montant|betrag|amount)\b")
# marques qui suivent le nom dans un libellé recollé (Description1 sans « ; », puis Description2 et 3)
RE_COUPURE = re.compile(
    r"\s(?=(credit|debit|ordre e-banking|ordre groupe|e-banking|paiement|achat carte|prelevement|twint|ordre permanent|virement|raison du paiement|"
    r"motif du paiement|communication|no de transaction|n° de transaction|gutschrift|belastung|zahlung|kartenzahlung|e-banking-auftrag|payment|"
    r"iban|reference|referenz|zahlungsgrund|mitteilung)\b)")
RE_PREFIXE_MODE = re.compile(
    r"((achat|paiement|retrait)( par| avec)? carte( de (debit|credit))?|paiement qr(-facture)?|ordre groupe e-banking|ordre e-banking|ordre permanent|"
    r"prelevement lsv|paiement twint|credit twint|e-banking-auftrag|kartenzahlung|credit|debit|virement|paiement|achat|versement|prelevement|twint|"
    r"gutschrift|belastung|zahlung|payment)\b\W*")
RE_MOTIF = re.compile(r"(raison du paiement|motif du paiement|motif|communications?|mitteilungen?|zahlungsgrund|payment reason|reason for payment|"
                      r"causale(?: del pagamento)?)\s*:\s*")
RE_FIN_MOTIF = re.compile(r"\s(?=(no de transaction|n° de transaction|transaction no|transaktions-?nr|iban|compte|konto|account|reference|referenz)\b)")
RE_IBAN_ETIQUETTE = re.compile(r"(?:iban|compte|konto|account|conto|numero de compte|kontonummer)\s*(?:n[o°.]*\s*)?:?\s*([a-z]{2}[0-9]{2}[a-z0-9 ]{10,44})")
RE_IBAN_NU = re.compile(r"(?<![a-z0-9])([a-z]{2}[0-9]{2}(?: ?[a-z0-9]){11,32})")
FORMES = frozenset({"sa", "ag", "sarl", "gmbh", "sagl", "srl", "ltd", "inc", "llc", "cie", "co", "plc", "bv", "nv", "kg", "spa", "sas", "twint"})


def mode_de(texte, debut=False):
    """Mode de paiement lu dans un texte (Description2) ; `debut` : seulement au début (première partie de Description1)."""
    p = _plat(_espaces(texte))
    if not p:
        return None
    for code, motif in MODES:
        m = re.search(motif, p)
        if m and (not debut or m.start() == 0):
            return code
    return None


def _seulement_mode(seg):
    return bool(RE_SEULEMENT_MODE.match(_plat(_espaces(seg))))


def _technique(seg):
    p = _plat(_espaces(seg))
    return bool(RE_TECHNIQUE.match(p) or RE_TOTAL.match(p) or RE_NOTE.match(p) or RE_CARTE.match(p) or not re.search(r"[a-z]", p))   # une date seule n'est pas un nom


RE_CARTE = re.compile(r"(no|n°|nr|numero|nummer)\.? de carte|kartennummer|karten-?nr|card (no|number)|numero di carta")


# ligne TOTALE d'un ordre groupé (« Total: 9 x-ordres … ») et renvois de bas de page (« (*1) … ») : jamais un tiers
RE_TOTAL = re.compile(r"(total|summe|totale)\s*:")
RE_NOTE = re.compile(r"\(\*")


def _propre(nom):
    s = _espaces(nom)
    s = re.sub(r"(?i)^twint\s*[*:\-]?\s*", "", s) if len(s) > 6 else s
    s = s.strip(" *:-,.")
    return s[:NOM_MAX].strip()


def cle(nom):
    """Clé stable d'un nom : sans accents, casse, chiffres, ponctuation, mots d'une lettre ni forme juridique. None si rien ne reste."""
    t = unicodedata.normalize("NFKD", nom or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).casefold()
    mots = [m for m in re.sub(r"[^a-z0-9]+", " ", t).split() if len(m) > 1 and not any(c.isdigit() for c in m) and m not in FORMES]
    k = " ".join(mots)[:CLE_MAX].strip()
    return k or None


def _iban_valide(candidat):
    s = re.sub(r"\s", "", candidat or "").upper()
    for n in range(min(34, len(s)), 14, -1):
        if ibanlib.valide(s[:n]):
            return s[:n]
    return None


def iban_de(texte):
    """IBAN d'un tiers lu dans un texte (« IBAN: CH.. », « Compte: CH.. », ou un IBAN nu à clé valide) -> IBAN normalisé ou None."""
    p = _plat(texte or "")
    for m in RE_IBAN_ETIQUETTE.finditer(p):
        i = _iban_valide(m.group(1))
        if i:
            return i
    for m in RE_IBAN_NU.finditer(p):
        i = _iban_valide(m.group(1))
        if i:
            return i
    return None


def _motif_de(texte):
    p = _plat(texte or "")
    m = RE_MOTIF.search(p)
    if not m:
        return ""
    reste = (texte or "")[m.end():]
    reste = reste.split(";")[0]
    f = RE_FIN_MOTIF.search(_plat(reste))
    if f:
        reste = reste[:f.start()]
    return _espaces(reste).strip(" ,.-")[:MOTIF_MAX]


def _segments(texte):
    return [s.strip() for s in (texte or "").split(";") if s.strip()]


def _avec_iban(nom, iban, mode, motif):
    return Tiers(nom=nom, cle=cle(nom), iban=ibanlib.empreinte(iban) if iban else None, iban_fin=ibanlib.fin(iban) if iban else None, mode=mode, motif=motif)


def extraire(cellules):
    """Import : `cellules` = les descriptions du CSV dans l'ordre (Description1, 2, 3…). -> Tiers."""
    c = [_espaces(x) for x in (cellules or ())]
    d1 = c[0] if c else ""
    d2 = c[1] if len(c) > 1 else ""
    d3 = " ; ".join(x for x in c[2:] if x)
    segs = _segments(d1)
    mode = mode_de(d2) if d2 and not _technique(d2) else None
    if segs and _seulement_mode(segs[0]):
        mode = mode or mode_de(segs[0], debut=True)
        if len(segs) > 1:
            segs = segs[1:]                                   # ancienne forme « Crédit; Client Exemple SA » : le mode d'abord, puis le nom
    mode = mode or (mode_de(segs[0], debut=True) if segs else None)
    nom = ""
    if segs and not _technique(segs[0]) and not (_seulement_mode(segs[0]) and len(segs) == 1 and d3):
        nom = _propre(segs[0])
    if not nom:                                               # paiement par carte, TWINT… : le commerçant peut être en Description3
        for s in _segments(d3):
            if not _technique(s) and not _seulement_mode(s):
                nom = _propre(s)
                break
    motif = _motif_de(d3) or _motif_de(d2)
    if not motif and d2 and not _seulement_mode(d2) and not mode_de(d2):
        motif = _espaces(_segments(d2)[0])[:MOTIF_MAX] if _segments(d2) else ""
    if not motif:                                             # ligne de détail d'un ordre groupé : « Facture 2026-123; Référence …; IBAN: … »
        libre = [s for s in _segments(d3) if not _technique(s) and not _seulement_mode(s) and _propre(s) != nom and not iban_de(s)]
        motif = _espaces(libre[0])[:MOTIF_MAX] if libre else ""
    iban = iban_de(d3) or iban_de(d1)
    return _avec_iban(nom, iban, mode, motif)


def extraire_detail(cellules):
    """BILL-RC56 — ligne de DÉTAIL d'un ordre groupé UBS : (Description1, Description2, Description3[, Notes]). Sur les vrais exports, Description1 = le
    bénéficiaire, Description2 = son ADRESSE (jamais un mode ni un motif), Description3 et Notes = IBAN, référence QR, communication. L'adresse ne sert donc
    qu'à retrouver un IBAN s'il n'est nulle part ailleurs ; le motif vient de la communication."""
    c = [_espaces(x) for x in (cellules or ())]
    d1, d2, reste = (c[0] if c else ""), (c[1] if len(c) > 1 else ""), c[2:]
    t = extraire((d1, "") + tuple(reste))
    if t.iban is None and d2:
        ib = iban_de(d2)
        if ib:
            t = _avec_iban(t.nom, ib, t.mode, t.motif)
    return t


@functools.lru_cache(maxsize=65536)
def depuis_libelle(libelle):
    """Mouvement déjà importé (libellé recollé « Nom;Rue; NPA Ville; Pays Ordre e-banking Raison du paiement: … ») -> Tiers."""
    s = _espaces(libelle)
    segs = _segments(s)
    while len(segs) > 1 and _seulement_mode(segs[0]):
        segs = segs[1:]
    nom = ""
    if segs:
        premier = segs[0]
        p = RE_PREFIXE_MODE.match(_plat(premier))
        if p and p.end() < len(premier):
            premier = premier[p.end():]                       # « Paiement carte de débit Papeterie… » (Description1 vide) : le mode d'abord
        k = RE_COUPURE.search(_plat(premier))
        if k:
            premier = premier[:k.start()]
        if not _technique(premier) and not _seulement_mode(premier):
            nom = _propre(premier)
    reste = s[len(segs[0]):] if segs else s
    return _avec_iban(nom, iban_de(s), mode_de(reste), _motif_de(s))


def libelle_affiche(libelle, contrepartie=None):
    """Libellé à montrer pour un mouvement : « tiers — motif court » pour un export CSV UBS (libellé recollé avec des « ; ») ; sinon comme avant rc54
    (la contrepartie, ou le libellé)."""
    if ";" in (libelle or ""):
        return pour_mouvement(libelle, contrepartie).affiche(libelle)
    return contrepartie or libelle or ""


@functools.lru_cache(maxsize=65536)
def pour_mouvement(libelle, contrepartie=None, iban_empreinte=None, iban_fin=None):
    """Tiers d'un mouvement en base : la contrepartie lue à l'import (rc54, camt) passe avant le nom retrouvé dans le libellé ; l'IBAN lu à l'import passe
    avant celui retrouvé dans le libellé."""
    b = depuis_libelle(libelle or "")
    a_contrepartie = bool(contrepartie and contrepartie.strip())
    nom = _propre(contrepartie) if a_contrepartie else b.nom
    motif = b.motif
    if not motif and a_contrepartie and ";" not in (libelle or ""):
        motif = _espaces(libelle)[:MOTIF_MAX]                 # camt.053 : le libellé est la communication elle-même
    if iban_empreinte:
        return Tiers(nom=nom, cle=cle(nom), iban=iban_empreinte, iban_fin=iban_fin, mode=b.mode, motif=motif)
    return Tiers(nom=nom, cle=cle(nom), iban=b.iban, iban_fin=b.iban_fin, mode=b.mode, motif=motif)
