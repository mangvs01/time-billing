# COPIE (BFA-F1, 18/11/2026) de /root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/csv_profil.py — dépôt Akin Finances au commit 1cae42d, sha256 de l'original c075172726df0549…
# Copie, pas dépendance : adaptations éventuelles listées dans docs/FIN-ANNEE-F1.md (section « Origine des copies »).
"""Import CSV générique piloté par un profil de banque (`profils.py`).

Garanties : montants en centimes ENTIERS (aucun flottant, aucun `float`, aucun `Decimal`) ; dates lues avec les formats du profil seulement ;
séparateur décimal imposé par le profil (jamais deviné) ; une ligne invalide est rejetée NETTEMENT avec un code et son numéro de ligne, jamais avec
son contenu (ni montant, ni libellé) ; un en-tête attendu absent refuse tout le fichier. Bibliothèque standard uniquement."""
import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, field, replace

from .modele import ErreurFormat, Releve, Transaction
from .montants import sans_accents
from .normalisation import espaces, finaliser, nettoyer, sha256
from .profils import RE_DEVISE

TAILLE_MAX = 50 * 1024 * 1024
LIGNES_MAX = 200000
CENTIMES_MAX = 10 ** 13                       # 100 milliards d'unités : bien en dessous de la limite d'un entier SQLite
ANNEE_MIN, ANNEE_MAX = 1990, 2100
MILLIERS_COMMUNS = "'’    "


class ErreurLigne(Exception):
    """Message = code seul."""


@dataclass
class Lecture:
    releve: Releve
    rejets: list = field(default_factory=list)       # [(numéro de ligne, code)] — jamais de contenu
    lignes_lues: int = 0                             # lignes de données non vides
    avertissements: list = field(default_factory=list)   # codes (ex. soldes_partiels) : à dire dans le rapport d'import
    preambule: dict = field(default_factory=dict)    # ADAPTATION F1 : {rôle du profil: texte lu} (IBAN, soldes déclarés…) ; jamais journalisé
    ignorees: int = 0                                # ADAPTATION F1 : lignes de détail d'une écriture groupée (pas des mouvements)


def montant_strict(texte, decimal, *, zeros_apres_decimales=0):
    """Texte -> centimes (int). `decimal` : '.' ou ','. Séparateurs de milliers acceptés : apostrophe, espaces (y compris insécables) et l'AUTRE
    caractère que le séparateur décimal, par groupes de 3 chiffres et toujours le même dans un nombre. Signe : '-' devant, '-' derrière ou
    parenthèses (un seul marqueur). Au plus 2 décimales (`zeros_apres_decimales` : chiffres supplémentaires tolérés s'ils sont des zéros)."""
    t = (texte or "").strip()
    if not t:
        raise ErreurLigne("montant_absent")
    marques = 0
    negatif = False
    if t.startswith("(") and t.endswith(")"):
        marques, negatif, t = marques + 1, True, t[1:-1].strip()
    if t.startswith("-"):
        marques, negatif, t = marques + 1, True, t[1:].strip()
    elif t.startswith("+"):
        t = t[1:].strip()
    if t.endswith("-"):
        marques, negatif, t = marques + 1, True, t[:-1].strip()
    if marques > 1:
        raise ErreurLigne("montant_illisible")
    autre = "." if decimal == "," else ","
    milliers = re.escape(MILLIERS_COMMUNS + autre)
    modele = (r"(?P<ent>[0-9]{1,3}(?P<s>[%s])[0-9]{3}(?:(?P=s)[0-9]{3})*|[0-9]+)(?:%s(?P<frac>[0-9]{1,%d}))?\Z"
              % (milliers, re.escape(decimal), 2 + zeros_apres_decimales))
    m = re.match(modele, t)
    if not m:
        raise ErreurLigne("montant_illisible")
    frac = m.group("frac") or ""
    if len(frac) > 2 and frac[2:].strip("0"):
        raise ErreurLigne("montant_illisible")
    entier = re.sub(r"[^0-9]", "", m.group("ent"))
    valeur = int(entier) * 100 + int((frac[:2]).ljust(2, "0"))
    if valeur > CENTIMES_MAX:
        raise ErreurLigne("montant_trop_grand")
    return -valeur if negatif else valeur


def date_stricte(texte, formats):
    t = (texte or "").strip()
    if not t:
        raise ErreurLigne("date_absente")
    for f in formats:
        try:
            d = dt.datetime.strptime(t, f).date()
        except ValueError:
            continue
        if not ANNEE_MIN <= d.year <= ANNEE_MAX:
            raise ErreurLigne("date_hors_plage")
        return d.isoformat()
    raise ErreurLigne("date_illisible")


def _nom(cellule):
    return re.sub(r"[^a-z0-9]", "", sans_accents(cellule).lower())


def _decoder(octets, encodage):
    try:
        return octets.decode(encodage)
    except UnicodeDecodeError:
        raise ErreurFormat("encodage_incorrect") from None


def _indices(profil, entete):
    """-> {role: indice | tuple d'indices (libellé)}. Un nom d'en-tête absent ou ambigu refuse tout le fichier."""
    def trouver(nom, facultative=False):
        voulus = {_nom(n) for n in nom.split("|")}       # ADAPTATION BILL-RC53 : « Monnaie|Devise » = l'un ou l'autre titre (les vrais exports UBS écrivent « Devise »)
        positions = [i for i, c in enumerate(entete) if _nom(c) in voulus]
        if not positions and facultative:
            return None                                  # ADAPTATION BFA-UBS-CSV : colonne facultative absente de cet export
        if len(positions) != 1:
            raise ErreurFormat("colonne_absente" if not positions else "colonne_ambigue")
        return positions[0]
    sortie = {}
    for role, spec in profil.colonnes.items():
        if role == "libelle":
            sortie[role] = tuple(spec) if profil.sans_entete else tuple(trouver(n) for n in spec)
        elif profil.sans_entete:
            sortie[role] = spec
        else:
            i = trouver(spec, role in profil.optionnelles)
            if i is not None:
                sortie[role] = i
    return sortie


def lire_csv_profil(octets, profil, compte=None):
    """Lit un CSV avec un profil de banque -> `Lecture`. `compte` remplace celui du profil. Lève `ErreurFormat` (code seul) si le fichier entier
    est inutilisable (trop gros, mauvais encodage, en-tête attendu absent, aucune ligne de données)."""
    if len(octets) > TAILLE_MAX:
        raise ErreurFormat("fichier_trop_volumineux")
    compte = compte or profil.compte
    if not compte:
        raise ErreurFormat("compte_absent")
    texte = _decoder(octets, profil.encodage)
    if "\x00" in texte:
        raise ErreurFormat("octets_nuls")
    lecteur = csv.reader(io.StringIO(texte, newline=""), delimiter=profil.separateur, strict=True)
    preambule = {}
    try:
        for _ in range(profil.lignes_a_ignorer):
            next(lecteur)
        if profil.sans_entete:
            entete, indices = [], _indices(profil, [])
        elif profil.entete_auto:
            entete, indices = _entete_auto(lecteur, profil, preambule)
        else:
            entete = next(lecteur)
            indices = _indices(profil, entete)
    except StopIteration:
        raise ErreurFormat("entete_absent") from None
    except csv.Error:
        raise ErreurFormat("csv_mal_forme") from None
    besoin = max(i for v in indices.values() for i in (v if isinstance(v, tuple) else (v,)))
    notes = _indice_notes(entete)                       # ADAPTATION BILL-RC56 : IBAN, référence et communication des lignes de détail d'un ordre groupé
    rejets, txs, soldes, lues, ignorees, pieds, suites, totaux = [], [], [], 0, 0, 0, 0, []
    largeur = len(entete) if entete else None
    try:
        for row in lecteur:
            if lecteur.line_num > LIGNES_MAX:
                raise ErreurFormat("trop_de_lignes")
            if not any(c.strip() for c in row):
                continue
            if _est_sous_ligne(row, indices):
                ignorees += 1
                if txs:                                   # ADAPTATION BILL-RC54 : le détail (bénéficiaire, motif, sous-montant) est rattaché à la ligne totale qui le précède
                    txs[-1] = replace(txs[-1], details=txs[-1].details + (_detail(row, indices, profil, notes),))
                continue
            genre = _hors_mouvement(row, indices, profil, preambule, bool(txs))
            if genre == "total":                          # ADAPTATION BILL-RC53 : ligne « Total » de pied, comparée aux mouvements (jamais importée)
                totaux.append((lecteur.line_num, row))
                pieds += 1
                continue
            if genre == "suite":                          # ADAPTATION BFA-UBS-CSV : libellé qui continue sur la ligne suivante
                txs[-1] = _avec_libelle(txs[-1], txs[-1].libelle_brut + " " + _libelle(row, indices))
                suites += 1
                continue
            if genre:                                     # ligne de solde ou de pied : jamais un mouvement
                pieds += 1
                continue
            lues += 1
            try:
                t = _ligne(row, indices, besoin, profil, compte, largeur)
            except ErreurLigne as e:
                rejets.append((lecteur.line_num, str(e)))
                continue
            txs.append(t)
            soldes.append(t.solde_apres)
    except csv.Error:
        raise ErreurFormat("csv_mal_forme") from None
    if lues == 0:
        raise ErreurFormat("aucune_ligne")
    for numero, row in totaux:
        if not _total_juste(row, indices, profil, txs):
            rejets.append((numero, "totaux_imprimes_differents"))
    avertissements = []
    if pieds:
        avertissements.append("lignes_de_pied_ignorees")
    if suites:
        avertissements.append("libelles_sur_plusieurs_lignes")
    if txs and all(s is not None for s in soldes) and not rejets:
        txs = _ordonner_selon_soldes(txs)
    elif "solde" in indices and any(s is not None for s in soldes) and not rejets:
        avertissements.append("soldes_partiels")        # l'ordre des opérations ne peut pas être établi : aucun solde de banque ne sera affiché
    if txs and not all(s is not None for s in soldes) and txs[0].date > txs[-1].date:
        txs = txs[::-1]                                  # ADAPTATION BILL-RC53 : export sans soldes du plus récent au plus ancien -> remis de l'ancien au récent (par les dates)
    empreinte = sha256(octets)
    txs = finaliser([replace(t, source=empreinte) for t in txs])
    ouverture = cloture = origine = None
    if txs and not rejets and txs[0].solde_apres is not None and all(t.solde_apres is not None for t in txs):
        ouverture, cloture, origine = txs[0].solde_apres - txs[0].montant_centimes, txs[-1].solde_apres, "fichier"
    dates = sorted(t.date for t in txs)
    releve = Releve(compte=compte, format="csv", sha256=empreinte, devise=profil.devise, transactions=txs, solde_ouverture=ouverture,
                    solde_cloture=cloture, origine_soldes=origine, periode_debut=dates[0] if dates else None, periode_fin=dates[-1] if dates else None)
    return Lecture(releve, rejets, lues, avertissements, preambule, ignorees)


def _cellule(row, i):
    return row[i].strip() if i is not None and i < len(row) else ""


def _ligne(row, indices, besoin, profil, compte, largeur=None):
    if len(row) <= besoin and not _optionnelles_seules(row, indices, besoin):
        raise ErreurLigne("ligne_trop_courte")
    if largeur and len(row) > largeur:
        raise ErreurLigne("ligne_trop_longue")           # ADAPTATION BFA-UBS-CSV : plus de cellules que de titres (séparateur dans un montant non protégé par des guillemets ?) : refusé, jamais décalé
    date = date_stricte(_cellule(row, indices["date"]), profil.formats_date)
    valeur = date_stricte(_cellule(row, indices["valeur"]), profil.formats_date) if "valeur" in indices and _cellule(row, indices["valeur"]) else date
    if "montant" in indices:
        m = montant_strict(_cellule(row, indices["montant"]), profil.decimal)
    else:
        d, c = _cellule(row, indices["debit"]), _cellule(row, indices["credit"])
        if not d and not c:
            raise ErreurLigne("montant_absent")
        vd = montant_strict(d, profil.decimal) if d else 0
        vc = montant_strict(c, profil.decimal) if c else 0
        if profil.debit_signe_libre:
            vd = abs(vd)                                 # ADAPTATION F1 (profil UBS) : débit écrit avec ou sans « - » ; le contrôle des soldes tranche
        if vd < 0 or vc < 0:
            raise ErreurLigne("signe_contradictoire")        # un crédit négatif ou un débit négatif n'est jamais « corrigé » en silence
        if vd and vc:
            raise ErreurLigne("debit_et_credit")
        m = vc - vd
    if profil.signe_inverse:
        m = -m
    solde = montant_strict(_cellule(row, indices["solde"]), profil.decimal) if "solde" in indices and _cellule(row, indices["solde"]) else None
    brut = _libelle(row, indices)
    if not brut:
        raise ErreurLigne("libelle_absent")
    devise = (_cellule(row, indices["devise"]) or profil.devise).upper() if "devise" in indices else profil.devise
    if not RE_DEVISE.match(devise):
        raise ErreurLigne("devise_invalide")
    propre, mode, ref = nettoyer(brut)
    return Transaction(compte=compte, date=date, valeur=valeur, montant_centimes=m, devise=devise, libelle=propre or brut, libelle_brut=brut,
                       contrepartie=espaces(_cellule(row, indices["contrepartie"])) or None if "contrepartie" in indices else None,
                       reference=ref, type_reference="QRR" if ref else None, mode=mode, solde_apres=solde,
                       descriptions=tuple(_cellule(row, i) for i in indices["libelle"]))


def _detail(row, indices, profil, notes=None):
    """ADAPTATION BILL-RC54 : ligne de détail d'un ordre groupé -> (sous-montant en centimes | None si illisible, (Description1, 2, 3[, Notes])).
    ADAPTATION BILL-RC56 : sur les vrais exports, le bénéficiaire est en Description1, son adresse en Description2 et l'IBAN, la référence QR et la communication
    dans « Notes de bas de page » : cette cellule est ajoutée (si elle n'est pas vide) pour reconnaître le tiers par son IBAN et montrer le motif."""
    try:
        v = montant_strict(_cellule(row, indices["sous_montant"]), profil.decimal)
    except ErreurLigne:
        v = None
    desc = tuple(_cellule(row, i) for i in indices["libelle"])
    if notes is not None and _cellule(row, notes):
        desc += (_cellule(row, notes),)
    return (v, desc)


TITRES_NOTES = ("notesdebasdepage", "notes", "fussnoten", "funoten", "footnotes", "noteapiedipagina")


def _indice_notes(entete):
    """ADAPTATION BILL-RC56 : position de la colonne « Notes de bas de page » (FR/DE/EN/IT) dans la ligne des titres, ou None. Jamais utilisée pour un mouvement :
    seulement pour le détail d'un ordre groupé (ni la clé de déduplication, ni le libellé d'une ligne du compte ne changent)."""
    for i, t in enumerate(entete or ()):
        if _nom(t) in TITRES_NOTES:
            return i
    return None


def _optionnelles_seules(row, indices, besoin):
    """Une ligne plus courte que la dernière colonne n'est tolérée que si cette dernière colonne est facultative (valeur, devise, contrepartie, solde)
    ET que les colonnes obligatoires (date, libellé, montant) sont présentes."""
    obligatoires = [indices[r] for r in ("date", "libelle", "montant", "debit", "credit") if r in indices]
    plus_loin = max(i for v in obligatoires for i in (v if isinstance(v, tuple) else (v,)))
    return len(row) > plus_loin


def _ordonner_selon_soldes(txs):
    """ADAPTATION F1 : fonction reprise telle quelle de csv_bancaire.py (module non copié). Les exports vont de l'ancien au récent ou l'inverse : on garde le sens
    pour lequel la chaîne des soldes tient le mieux."""
    def tient(l):
        return sum(1 for a, b in zip(l, l[1:]) if b.solde_apres == a.solde_apres + b.montant_centimes)
    inv = txs[::-1]
    return inv if tient(inv) > tient(txs) else txs


def _entete_auto(lecteur, profil, preambule):
    """ADAPTATION F1 : avance jusqu'à la première ligne qui contient TOUS les noms de colonnes du profil (au plus 80 lignes de préambule). Les lignes « clé;valeur »
    qui la précèdent alimentent `preambule` selon `profil.preambule`. Aucun en-tête trouvé -> ErreurFormat('entete_absent')."""
    voulus = []
    for role, spec in profil.colonnes.items():
        if role in profil.optionnelles:
            continue                                     # une colonne facultative ne sert pas à reconnaître l'en-tête
        for n in (spec if isinstance(spec, tuple) else (spec,)):
            voulus.append({_nom(x) for x in n.split("|")})
    etiquettes = {_nom(e): role for role, noms in profil.preambule.items() for e in noms}
    for _ in range(80):
        ligne = next(lecteur)
        noms = {_nom(c) for c in ligne}
        if all(v & noms for v in voulus):
            return ligne, _indices(profil, ligne)
        if len(ligne) >= 2 and _nom(ligne[0]) in etiquettes and ligne[1].strip():
            preambule.setdefault(etiquettes[_nom(ligne[0])], ligne[1].strip())   # ADAPTATION BILL-RC53 : « Solde initial:;; » VIDE (vrais exports UBS) = absent, pas illisible
    raise ErreurFormat("entete_absent")


def _est_sous_ligne(row, indices):
    """ADAPTATION F1 : ligne de détail d'une écriture groupée (profil UBS) : ni débit ni crédit, mais un « sous-montant ». Ce n'est pas un mouvement du compte."""
    if "sous_montant" not in indices:
        return False
    if "montant" in indices:                             # variante « une colonne de montant signée »
        return not _cellule(row, indices["montant"]) and bool(_cellule(row, indices["sous_montant"]))
    return not _cellule(row, indices["debit"]) and not _cellule(row, indices.get("credit")) and bool(_cellule(row, indices["sous_montant"]))


# ---------------------------------------------------------------- ADAPTATION BFA-UBS-CSV : lignes de solde, de pied et libellés sur plusieurs lignes
MOTS_OUVERTURE = ("soldeinitial", "soldedepart", "soldeprecedent", "soldedouverture", "openingbalance", "balancebroughtforward", "anfangssaldo", "eroffnungssaldo", "saldovortrag")
MOTS_CLOTURE = ("soldefinal", "soldedecloture", "soldecloture", "closingbalance", "balancecarriedforward", "schlusssaldo", "endsaldo", "abschlusssaldo", "saldouebertrag", "saldoubertrag")


def _libelle(row, indices):
    return espaces(" ".join(_cellule(row, i) for i in indices["libelle"]))


MOTS_TOTAL = ("total", "totaux", "totale", "summe", "somme", "umsatz")


def _est_total(row):
    """ADAPTATION BILL-RC53 (repris d'Akin Bilan `releve_csv._est_total`) : une cellule de texte commence ou finit par un mot de total."""
    for c in row:
        n = _nom(c)
        if n and not n.isdigit() and any(n.startswith(m) or n.endswith(m) for m in MOTS_TOTAL):
            return True
    return False


def _total_juste(row, indices, profil, txs):
    """La ligne « Total » donne (sorties, entrées) ou (montant net) : -> vrai si elle tombe juste sur les mouvements lus (au signe près des sorties)."""
    try:
        if "montant" in indices:
            return montant_strict(_cellule(row, indices["montant"]), profil.decimal) == sum(t.montant_centimes for t in txs)
        d, c = _cellule(row, indices["debit"]), _cellule(row, indices["credit"])
        td = abs(montant_strict(d, profil.decimal)) if d else 0
        tc = montant_strict(c, profil.decimal) if c else 0
    except ErreurLigne:
        return False
    sorties = sum(-t.montant_centimes for t in txs if t.montant_centimes < 0)
    entrees = sum(t.montant_centimes for t in txs if t.montant_centimes > 0)
    if profil.signe_inverse:
        sorties, entrees = entrees, sorties
    return (td, tc) == (sorties, entrees)


def _avec_libelle(t, brut):
    propre, mode, ref = nettoyer(brut)
    return replace(t, libelle=propre or brut, libelle_brut=brut, mode=t.mode or mode, reference=t.reference or ref,
                   type_reference=t.type_reference or ("QRR" if ref and not t.reference else None))


def _role_solde(texte):
    n = _nom(texte)
    for mots, role in ((MOTS_OUVERTURE, "solde_ouverture"), (MOTS_CLOTURE, "solde_cloture")):
        if any(m in n for m in mots):
            return role
    return None


def _hors_mouvement(row, indices, profil, preambule, a_precedent):
    """-> None (ligne de mouvement : à lire normalement), « solde » / « pied » (ligne à ignorer, jamais un mouvement) ou « suite » (libellé qui continue la ligne
    précédente). Une ligne qui porte un montant ou une date n'est JAMAIS écartée ici (sauf un solde nommé comme tel) : elle est lue, ou refusée avec son code.
    Les soldes lus dans une ligne de pied complètent le préambule sans jamais le remplacer."""
    montants = [indices[r] for r in ("montant", "debit", "credit", "sous_montant") if r in indices]
    if any(_cellule(row, i) for i in montants):
        if not _cellule(row, indices["date"]) and _est_total(row):
            return "total"                               # ADAPTATION BILL-RC53 : « Total » sans date (pied d'export) : contrôlé, jamais un mouvement
        return None
    pleines = [i for i, c in enumerate(row) if c.strip()]
    cases_libelle = set(indices["libelle"])
    date = _cellule(row, indices["date"])
    date_valide = False
    if date:
        try:
            date_stricte(date, profil.formats_date)
            date_valide = True
        except ErreurLigne:
            pass
    etiquettes = {_nom(e): role for role, noms in profil.preambule.items() for e in noms}
    premier = row[0].strip() if row else ""
    if premier and not date_valide and (premier.endswith(":") or _nom(premier) in etiquettes):
        role = etiquettes.get(_nom(premier.rstrip(":")))
        valeur = next((row[i].strip() for i in pleines if i > 0), "")
        if role and valeur:
            preambule.setdefault(role, valeur)
        return "pied"
    solde = _cellule(row, indices.get("solde"))
    role = _role_solde(_libelle(row, indices))
    if role and solde:
        preambule.setdefault(role, solde)
        return "solde"
    if date_valide:
        return None
    if not date and pleines and set(pleines) <= cases_libelle:
        return "suite" if a_precedent else "pied"
    if not date and len(pleines) == 1 and re.search(r"[^\W\d_]", row[pleines[0]]):
        return "pied"                                    # une seule cellule de texte (mention de bas de page)
    return None
