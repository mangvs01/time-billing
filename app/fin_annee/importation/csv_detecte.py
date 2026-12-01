"""CSV UBS dont les colonnes sont RECONNUES PAR LEURS TITRES (sans profil JSON), et repli « Associer les colonnes » (la personne désigne les colonnes par
leur TITRE ; son choix est gardé pour le compte UBS). Utilisé quand aucun profil `profils/ubs-*.json` ne reconnaît la ligne des titres (italien, ancien
e-banking, exports « Mouvements », fichier ré-enregistré par un tableur en UTF-16 ou avec des tabulations…).

ORIGINE (copie adaptée, BILL-RC53, 29/11/2026) — `/root/akin-m-bilan/infra/vault-mac/bilan-societe/akin_bilan/releve_csv.py` (Akin Bilan Société, commit
2a27673, lecteur corrigé et essayé par le superviseur sur les 10 vrais exports UBS du propriétaire), lui-même copié d'Akin Finances (`csv_bancaire.py`,
`csv_profil.py`, `tests/commun_ubs.py`). Repris : décodage (UTF-8 avec ou sans BOM, UTF-16 avec ou sans BOM, Windows-1252, Latin-1), recherche de la ligne
des titres dans les 60 premières lignes, rôles des colonnes par synonymes et préfixes (FR / DE / EN / IT, nouvel et ancien e-banking, « Mouvements »),
séparateur décimal déduit du fichier ENTIER, débit écrit positif OU négatif (la colonne dit le sens), lignes de détail d'un ordre groupé écartées
SEULEMENT si leur somme tombe juste sur la ligne principale voisine, ligne « Total » de pied comparée aux opérations, ordre rétabli par la chaîne des
soldes (ou par les dates), soldes du préambule (un solde VIDE = absent), diagnostic ANONYMISÉ (chiffres -> 9, lettres -> x), `analyser` et `association`.
Adaptations Time Billing : sortie = `Releve` / `Transaction` de ce paquet (centimes entiers, compte interne « ubs ») ; séparateurs « ; », « , » et
tabulation ; plusieurs devises dans le fichier = refus (`devise_incoherente`) au lieu d'écarter des lignes ; retirés : états non finaux et frais
(Revolut, Wise), carte de crédit, contrepartie IBAN ; l'association gardée ne contient PAS les titres en clair mais leur empreinte (la table des réglages
n'accepte que 64 caractères par valeur) ; une ligne illisible refuse tout le fichier avec son code (jamais son contenu). Bibliothèque standard seulement."""
import csv
import datetime as dt
import hashlib
import io
import re
from dataclasses import dataclass, field, replace

from .modele import ErreurFormat, Releve, Transaction
from .montants import sans_accents
from .normalisation import espaces, finaliser, nettoyer, sha256

TAILLE_MAX = 50 * 1024 * 1024
LIGNES_MAX = 200000
CENTIMES_MAX = 10 ** 13
ENTETE_CHERCHE = 60
SEPARATEURS = (";", ",", "\t")
NOMS_SEPARATEURS = {";": "pv", ",": "v", "\t": "t"}
MILLIERS_COMMUNS = "'’    "
COMPTE = "ubs"
# priorité : la première colonne trouvée dans cet ordre gagne (UBS a « Date de transaction » ET « Date de comptabilisation » : la date comptable est la seconde)
SYNONYMES = (
    ("date", ("buchungsdatum", "datedecomptabilisation", "datadiregistrazione", "bookingdate", "datecomptable", "date", "datum", "data", "transactiondate",
              "dateoperation", "datedoperation", "abschlussdatum", "datedetransaction", "tradedate", "datadelloperazione", "buchung", "booked")),
    ("valeur", ("valeur", "datevaleur", "datedevaleur", "valuta", "valutadatum", "valuedate", "valutadate", "value", "datadivaluta")),
    ("contrepartie", ("contrepartie", "beneficiaire", "nomdubeneficiaire", "begunstigter", "counterparty", "payee", "auftraggeber", "donneurdordre")),
    ("devise", ("devise", "monnaie", "monn", "wahrung", "waehrung", "whg", "whr", "currency", "ccy", "moneta", "mon", "divisa")),
    ("montant", ("debitcredit", "montant", "montantchf", "betrag", "betragchf", "amount", "amountchf", "importo")),
    ("detail", ("einzelbetrag", "sousmontant", "individualamount", "importosingolo", "betragdetail")),
    ("pdebut", ("datumvon", "datedu", "datefrom", "datadal")),          # ancien e-banking UBS : période répétée sur chaque ligne
    ("pfin", ("datumbis", "dateau", "dateto", "dataal")),
    ("ibancompte", ("iban",)),                                          # ancien e-banking UBS : IBAN du compte sur chaque ligne (contrôle, jamais gardé)
)
LIBELLES = ("libelle", "texte", "text", "testo", "textedenotification", "avisierungstext", "buchungstext", "bookingtext", "textecomptable",
            "textedecomptabilisation", "testocontabile", "description", "beschreibung", "descrizione", "avis", "details", "intitule", "designation", "mitteilung",
            "communication", "motif", "paymentreference", "zahlungszweck")
RE_LIBELLE_NUMEROTE = re.compile(r"(beschreibung|description|descrizione)[0-9]")
LIBELLES_NUS = ("beschreibung", "description", "descrizione")         # ancien e-banking : « Beschreibung » seul = nom du PRODUIT quand 1-3 existent
PREFIXES_COL = (("debit", ("debit", "belastung", "lastschrift", "sortie", "addebito")), ("credit", ("credit", "gutschrift", "entree", "accredito")),
                ("solde", ("solde", "saldo", "balance")))
EXCLUS = ("origamount", "origcurrency", "exchange", "taux", "kurs", "cours", "corso", "fussnoten", "transaktionsnr", "abschlusszeit", "id", "type", "categorie",
          "kategorie", "label", "cardnumber", "account", "compte", "iban", "kontonummer", "debitkarte", "creditcard")
SOLDES_OUVERTURE = frozenset({"anfangssaldo", "soldeinitial", "soldedouverture", "openingbalance", "saldoiniziale", "soldeaudebut"})
SOLDES_CLOTURE = frozenset({"schlusssaldo", "soldefinal", "soldedecloture", "closingbalance", "saldofinale", "soldealafin"})
NOMBRE_ANNONCE = frozenset({"nombredetransactionsdanscetteperiode", "anzahltransaktionenindiesemzeitraum", "numbersoftransactionsinthisperiod",
                            "numberoftransactionsinthisperiod", "numeroditransazioniinquestoperiodo"})
PERIODE_DEBUT = frozenset({"datede", "du", "von", "depuis", "from", "datedu", "periodedu", "datumvon", "dal"})
PERIODE_FIN = frozenset({"datea", "au", "bis", "jusqua", "to", "until", "dateau", "periodeau", "datumbis", "al"})
MOTS_TOTAL = ("total", "totaux", "totale", "summe", "somme", "umsatz")
DIALECTES = (                                       # (nom court, colonnes qui le signent) : rangé dans « version » (20 caractères au plus)
    ("ubs-ancien", {"bankbeziehung"}), ("ubs-ancien", {"relationbancaire"}), ("ubs-ancien", {"bankingrelationship"}), ("ubs-ancien", {"relazionebancaria"}),
    ("ubs", {"buchungsdatum", "belastung", "gutschrift", "einzelbetrag"}), ("ubs", {"datedecomptabilisation", "sousmontant"}),
    ("ubs", {"bookingdate", "individualamount"}), ("ubs", {"datadiregistrazione", "importosingolo"}),
    ("ubs-mouvements", {"date", "texte", "debit", "credit", "valeur", "solde"}), ("ubs-mouvements", {"datum", "text", "belastung", "gutschrift", "valuta", "saldo"}),
    ("ubs-mouvements", {"date", "text", "debit", "credit", "value", "balance"}), ("ubs-mouvements", {"data", "testo", "addebito", "accredito", "valuta", "saldo"}),
)
ROLES_ASSOCIES = ("date", "libelle", "montant", "debit", "credit", "solde")
RE_IBAN = re.compile(r"[A-Z]{2}[0-9]{2}[0-9A-Z]{11,30}")
NOMS_COMPTE = frozenset({"iban", "compte", "numerodecompte", "konto", "kontonummer", "account", "accountnumber", "accountno", "conto", "numerodiconto"})


class ErreurLigne(Exception):
    """Code seul."""


@dataclass
class Detecte:
    releve: Releve
    iban: str = ""                                   # IBAN lu dans le fichier (en mémoire seulement : jamais écrit)
    dialecte: str = "csv-detecte"
    ignorees: int = 0                                # lignes de détail d'un ordre groupé (déjà comptées par leur ligne principale)
    avertissements: list = field(default_factory=list)


def _nom(cellule):
    return re.sub(r"[^a-z0-9]", "", sans_accents(cellule or "").lower())


def montant_strict(texte, decimal):
    """Copié de `csv_profil.montant_strict` (via Akin Bilan) -> centimes. `decimal` : '.' ou ','. Au plus 2 décimales (4 tolérées si ce sont des zéros)."""
    t = (texte or "").strip().replace("−", "-")
    if not t:
        raise ErreurLigne("montant_absent")
    marques, negatif = 0, False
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
    modele = (r"(?P<ent>[0-9]{1,3}(?P<s>[%s])[0-9]{3}(?:(?P=s)[0-9]{3})*|[0-9]+)(?:%s(?P<frac>[0-9]{1,4}))?\Z" % (milliers, re.escape(decimal)))
    m = re.match(modele, t)
    if not m:
        raise ErreurLigne("montant_illisible")
    frac = m.group("frac") or ""
    if len(frac) > 2 and frac[2:].strip("0"):
        raise ErreurLigne("montant_illisible")
    valeur = int(re.sub(r"[^0-9]", "", m.group("ent"))) * 100 + int(frac[:2].ljust(2, "0"))
    if valeur > CENTIMES_MAX:
        raise ErreurLigne("montant_trop_grand")
    return -valeur if negatif else valeur


def date_souple(texte):
    """jj.mm.aaaa, jj/mm/aaaa, jj-mm-aaaa, jj.mm.aa, aaaa-mm-jj (heure facultative ignorée) -> AAAA-MM-JJ. Le jour passe avant le mois."""
    t = (texte or "").strip()
    m = re.fullmatch(r"([0-9]{4})-([0-9]{2})-([0-9]{2})(?:[T ].*)?", t)
    if m:
        a, mo, j = map(int, m.groups())
    else:
        m = re.fullmatch(r"([0-9]{1,2})[./-]([0-9]{1,2})[./-]([0-9]{4}|[0-9]{2})(?:[ T][0-9:.]+)?", t)
        if not m:
            raise ErreurLigne("date_illisible")
        j, mo, a = int(m.group(1)), int(m.group(2)), int(m.group(3))
        a += 2000 if a < 100 else 0
    try:
        d = dt.date(a, mo, j)
    except ValueError:
        raise ErreurLigne("date_illisible") from None
    if not 1990 <= d.year <= 2100:
        raise ErreurLigne("date_hors_plage")
    return d.isoformat()


def est_utf16(donnees):
    return donnees[:2] in (b"\xff\xfe", b"\xfe\xff") or (len(donnees) >= 4 and donnees[:4096].count(b"\x00") * 3 > len(donnees[:4096]))


def decoder(donnees):
    """UTF-8 (avec ou sans BOM), UTF-16 (avec BOM, ou deviné par ses octets nuls), Windows-1252, Latin-1 -> texte. Lève ErreurFormat('encodage_incorrect')."""
    try:
        if donnees.startswith(b"\xef\xbb\xbf"):
            return donnees[3:].decode("utf-8")
        if donnees.startswith(b"\xff\xfe"):
            return donnees[2:].decode("utf-16-le")
        if donnees.startswith(b"\xfe\xff"):
            return donnees[2:].decode("utf-16-be")
        if est_utf16(donnees):
            impairs, pairs = donnees[1::2].count(0), donnees[0::2].count(0)
            return donnees.decode("utf-16-le" if impairs > pairs else "utf-16-be").lstrip("﻿")
    except UnicodeDecodeError:
        raise ErreurFormat("encodage_incorrect") from None
    try:
        return donnees.decode("utf-8").lstrip("﻿")
    except UnicodeDecodeError:
        try:
            return donnees.decode("cp1252")
        except UnicodeDecodeError:
            return donnees.decode("latin-1")


def colonnes_partielles(entete):
    """-> {rôle: indice | [indices] pour le libellé} : tout ce que les titres des colonnes permettent de reconnaître (même incomplet)."""
    noms = [_nom(c) for c in entete]
    col = {}
    for role, syn in SYNONYMES:
        for s in syn:
            if s in noms and noms.index(s) not in col.values():
                col[role] = noms.index(s)
                break
    pris = set(col.values())
    for role, prefixes in PREFIXES_COL:
        for i, n in enumerate(noms):
            if i not in pris and n.startswith(prefixes) and role not in col and not n.startswith(EXCLUS):
                col[role] = i
                pris.add(i)
    numerotes = any(RE_LIBELLE_NUMEROTE.fullmatch(n) for n in noms)
    libs = [i for i, n in enumerate(noms) if i not in pris and ((n in LIBELLES and not (numerotes and n in LIBELLES_NUS)) or RE_LIBELLE_NUMEROTE.fullmatch(n))]
    if libs:
        col["libelle"] = libs
    if "debit" in col and "credit" in col:
        col.pop("montant", None)
    return col


def complet(col):
    return "date" in col and "libelle" in col and ("montant" in col or ("debit" in col and "credit" in col))


def colonnes(entete):
    col = colonnes_partielles(entete)
    return col if complet(col) else None


def dialecte(entete):
    noms = {_nom(c) for c in entete}
    for nom, signe in DIALECTES:
        if signe <= noms:
            return nom
    return "csv-detecte"


def _cellules(ligne, sep):
    try:
        return next(csv.reader([ligne], delimiter=sep))
    except (csv.Error, StopIteration):
        return []


def titres_normes(cellules):
    t = [_nom(c) for c in cellules]
    while t and not t[-1]:
        t.pop()
    return t


def empreinte_titres(cellules):
    """Empreinte (64 caractères) des titres normalisés : c'est elle qui est gardée pour reconnaître le même export, jamais les titres en clair."""
    return hashlib.sha256(("fin-annee-titres:" + "\x1f".join(titres_normes(cellules))).encode("utf-8")).hexdigest()


def _trouver_entete(lignes):
    for n, ligne in enumerate(lignes[:ENTETE_CHERCHE]):
        for sep in SEPARATEURS:
            if ligne.count(sep) < 1:
                continue
            cellules = _cellules(ligne, sep)
            col = colonnes(cellules)
            if col:
                return n, sep, cellules, col
    return None


def _entete_associee(lignes, association):
    """Association gardée : la ligne dont les titres ont EXACTEMENT l'empreinte gardée -> (n, sep, cellules, col) ou None."""
    sep, empreinte = association.get("separateur"), association.get("titres")
    if sep not in SEPARATEURS or not isinstance(empreinte, str) or len(empreinte) != 64:
        return None
    for n, ligne in enumerate(lignes[:ENTETE_CHERCHE]):
        cellules = _cellules(ligne, sep)
        if not cellules or empreinte_titres(cellules) != empreinte:
            continue
        col = colonnes_partielles(cellules)
        for r in ROLES_ASSOCIES:
            col.pop(r, None)
        for r in ROLES_ASSOCIES:
            v = association.get(r)
            if r == "libelle":
                if isinstance(v, list) and v and all(isinstance(i, int) and 0 <= i < len(cellules) for i in v):
                    col[r] = list(v)
            elif isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(cellules):
                col[r] = v
        utilises = [col[r] for r in ("date", "montant", "debit", "credit", "solde") if r in col] + col.get("libelle", [])
        for r in [k for k in col if k not in ROLES_ASSOCIES]:        # un rôle secondaire ne garde pas une colonne choisie par la personne
            if col[r] in utilises:
                col.pop(r)
        if "debit" in col and "credit" in col:
            col.pop("montant", None)
        if complet(col):
            return n, sep, cellules, col
    return None


def _cellule(row, i):
    return row[i].strip() if i is not None and i < len(row) else ""


def _decimal(rows, col):
    """Séparateur décimal déduit du fichier entier : virgule seulement si aucune cellule de montant n'a de point décimal et qu'au moins une a une virgule."""
    virgule = point = False
    for row in rows:
        for r in ("montant", "debit", "credit", "solde", "detail"):
            v = _cellule(row, col.get(r)) if r in col else ""
            if re.search(r"[0-9],[0-9]{2}(?:-)?$", v):
                virgule = True
            if re.search(r"[0-9]\.[0-9]{2}(?:-)?$", v):
                point = True
    return "," if virgule and not point else "."


def _preambule(preambule, decimal):
    """Lignes avant les titres -> dict : ouverture, clôture (absentes si vides ; None si illisibles), début, fin, nombre annoncé, IBAN (en mémoire seulement)."""
    trouves = {}
    for row in preambule:
        if len(row) < 2 or not row[1].strip():
            continue                                                  # « Solde initial:;; » VIDE (vrais exports UBS) : absent, jamais une erreur
        nom = _nom(row[0])
        sans_chiffres = re.sub(r"[0-9]", "", nom)
        v = row[1].strip()
        for cle, noms in (("o", SOLDES_OUVERTURE), ("c", SOLDES_CLOTURE)):
            if sans_chiffres in noms and cle not in trouves:
                try:
                    trouves[cle] = montant_strict(v, decimal)
                except ErreurLigne:
                    trouves[cle] = None
                    trouves["illisible"] = True
        try:
            if nom in PERIODE_DEBUT and "debut" not in trouves:
                trouves["debut"] = date_souple(v)
            elif nom in PERIODE_FIN and "fin" not in trouves:
                trouves["fin"] = date_souple(v)
        except ErreurLigne:
            pass
        if nom in NOMBRE_ANNONCE and re.fullmatch(r"[0-9]{1,6}", v):
            trouves.setdefault("nombre", int(v))
        if nom in NOMS_COMPTE and RE_IBAN.fullmatch(re.sub(r"\s", "", v).upper()):     # « IBAN: » ou « Konto; CH… » : seulement si la valeur EST un IBAN
            trouves.setdefault("iban", re.sub(r"\s", "", v).upper())
        if nom in ("evaluationen", "evalueen", "bewertetin", "valuedin", "valuationin", "valutatoin") and re.fullmatch(r"[A-Za-z]{3}", v):
            trouves.setdefault("devise", v.upper())
    return trouves


def _tient(ops):
    return sum(1 for a, b in zip(ops, ops[1:]) if a.solde_apres is not None and b.solde_apres is not None and b.solde_apres == a.solde_apres + b.montant_centimes)


def _est_total(row):
    for c in row:
        n = _nom(c)
        if n and not re.fullmatch(r"[0-9]+", n) and any(n.startswith(m) or n.endswith(m) for m in MOTS_TOTAL):
            return True
    return False


def lire_csv_detecte(donnees, association=None):
    """octets -> `Detecte`. `association` (voir `association_depuis_texte`) : colonnes choisies par la personne, appliquées si le fichier porte exactement ces
    titres ; sinon détection par les titres. Lève `ErreurFormat` (code seul) : entete_non_reconnu, csv_mal_forme, aucune_ligne, devise_incoherente, ou
    « ligne:<code> » pour une ligne illisible (jamais son contenu)."""
    if len(donnees) > TAILLE_MAX:
        raise ErreurFormat("fichier_trop_volumineux")
    texte = decoder(donnees)
    if "\x00" in texte:
        raise ErreurFormat("octets_nuls")
    toutes = texte.splitlines()
    if len(toutes) > LIGNES_MAX:
        raise ErreurFormat("trop_de_lignes")
    trouve = _entete_associee(toutes, association) if association else None
    associee = trouve is not None
    trouve = trouve or _trouver_entete(toutes)
    if trouve is None:
        raise ErreurFormat("entete_non_reconnu")
    debut, sep, entete, col = trouve
    try:
        preambule = list(csv.reader(toutes[:debut], delimiter=sep))
        rows = [(n, row) for n, row in enumerate(csv.reader(io.StringIO("\n".join(toutes[debut + 1:])), delimiter=sep), debut + 2)]
    except csv.Error:
        raise ErreurFormat("csv_mal_forme") from None
    decimal = _decimal([r for _, r in rows], col)
    pre = _preambule(preambule, decimal)
    if pre.get("illisible"):
        raise ErreurFormat("solde_preambule_illisible")
    devises = set()
    if "devise" in col:
        devises = {_cellule(row, col["devise"]).upper() for _, row in rows if _cellule(row, col["devise"])}
        if any(not re.fullmatch(r"[A-Z]{3}", d) for d in devises):
            raise ErreurFormat("ligne:devise_invalide")
    if pre.get("devise"):
        devises.add(pre["devise"])
    if len(devises) > 1:
        raise ErreurFormat("devise_incoherente")
    devise = devises.pop() if devises else "CHF"
    ops, suite, totaux, anomalies, par_ligne = [], [], [], [], {}
    for n, row in rows:
        if not any(c.strip() for c in row):
            continue
        brut_date = _cellule(row, col["date"])
        montants = [_cellule(row, col[r]) for r in ("montant", "debit", "credit") if r in col]
        detail = _cellule(row, col["detail"]) if "detail" in col else ""
        if not any(montants) and not detail:
            try:
                date_souple(brut_date)
            except ErreurLigne:
                continue                                              # pied de page, avis, ligne de commentaire : ni date ni montant
            raise ErreurFormat("ligne:montant_absent")
        if not any(montants) and detail:
            desc = tuple(_cellule(row, i) for i in col["libelle"])            # BILL-RC54 : bénéficiaire et motif de chaque facture de l'ordre groupé
            try:
                suite.append(("detail", montant_strict(detail, decimal), desc))    # détail d'un ordre groupé : déjà compté par sa ligne principale (contrôlé plus bas)
            except ErreurLigne:
                suite.append(("detail", None, desc))
            continue
        try:
            date_souple(brut_date)
        except ErreurLigne:
            if _est_total(row):
                totaux.append(row)                                    # ligne « Total » en pied : comparée aux opérations, jamais importée
                continue
        try:
            ops.append(_ligne(row, col, decimal, devise))
        except ErreurLigne as e:
            raise ErreurFormat("ligne:%s" % e) from None
        suite.append(("op", len(ops) - 1))
        par_ligne.setdefault("pdebut", _cellule(row, col["pdebut"]) if "pdebut" in col else "")
        par_ligne.setdefault("pfin", _cellule(row, col["pfin"]) if "pfin" in col else "")
        par_ligne.setdefault("iban", _cellule(row, col["ibancompte"]) if "ibancompte" in col else "")
    if not ops:
        raise ErreurFormat("aucune_ligne")
    details, groupes_faux, rattaches = _details(suite, ops)
    for k, lignes in rattaches.items():
        ops[k] = replace(ops[k], details=ops[k].details + tuple(lignes))
    if groupes_faux:
        anomalies.append("ecriture_groupee_incoherente")
    if totaux and "debit" in col and "credit" in col:
        sorties = sum(-o.montant_centimes for o in ops if o.montant_centimes < 0)
        entrees = sum(o.montant_centimes for o in ops if o.montant_centimes > 0)
        for row in totaux:
            try:
                td = abs(montant_strict(_cellule(row, col["debit"]), decimal)) if _cellule(row, col["debit"]) else 0
                tc = montant_strict(_cellule(row, col["credit"]), decimal) if _cellule(row, col["credit"]) else 0
            except ErreurLigne:
                continue
            if (td, tc) != (sorties, entrees):
                anomalies.append("totaux_imprimes_differents")
    soldes_complets = all(o.solde_apres is not None for o in ops)
    if (soldes_complets and _tient(ops[::-1]) > _tient(ops)) or (not soldes_complets and ops[0].date > ops[-1].date):
        ops = ops[::-1]                                               # export du plus récent au plus ancien
    empreinte = sha256(donnees)
    ops = finaliser([replace(o, source=empreinte) for o in ops])
    ouv = clo = None
    if soldes_complets:
        ouv, clo = ops[0].solde_apres - ops[0].montant_centimes, ops[-1].solde_apres
    ouv = pre["o"] if pre.get("o") is not None else ouv
    clo = pre["c"] if pre.get("c") is not None else clo
    dates = sorted(o.date for o in ops)
    p_debut, p_fin = pre.get("debut"), pre.get("fin")
    if not (p_debut and p_fin) and par_ligne.get("pdebut") and par_ligne.get("pfin"):
        try:
            p_debut, p_fin = date_souple(par_ligne["pdebut"]), date_souple(par_ligne["pfin"])
        except ErreurLigne:
            p_debut = p_fin = None
    declaree = bool(p_debut and p_fin and p_debut <= dates[0] and dates[-1] <= p_fin)
    avert = ["colonnes_associees"] if associee else []
    avert += ["lignes_de_pied_ignorees"] if totaux else []
    if pre.get("nombre") is not None and pre["nombre"] != len(ops):
        avert.append("nombre_annonce_different")                     # information : la banque compte peut-être autrement (ordres groupés)
    iban = pre.get("iban") or ""
    if not iban and par_ligne.get("iban") and RE_IBAN.fullmatch(re.sub(r"\s", "", par_ligne["iban"]).upper()):
        iban = re.sub(r"\s", "", par_ligne["iban"]).upper()
    r = Releve(compte=COMPTE, format="csv", sha256=empreinte, devise=devise, transactions=ops, solde_ouverture=ouv, solde_cloture=clo,
               origine_soldes="fichier" if ouv is not None and clo is not None else None, periode_debut=p_debut if declaree else dates[0],
               periode_fin=p_fin if declaree else dates[-1], periode_declaree=declaree, anomalies=anomalies)
    return Detecte(r, iban, "associe" if associee else dialecte(entete), details, avert)


def _details(suite, ops):
    """Lignes « sous-montant seul » (ordre groupé) : chaque groupe consécutif doit tomber juste sur la ligne principale juste avant ou juste après
    (somme des sous-montants = montant, au signe près). -> (nombre de lignes de détail, nombre de groupes qui ne tombent pas juste, {indice de la ligne
    principale: [(sous-montant, descriptions)]}). BILL-RC54 : chaque groupe est rattaché à la ligne principale sur laquelle il tombe juste (celle d'avant
    d'abord) ; s'il ne tombe juste sur aucune, à celle d'avant (l'import le garde alors entier et le signale)."""
    n, faux, k, rattaches = 0, 0, 0, {}
    while k < len(suite):
        if suite[k][0] != "detail":
            k += 1
            continue
        j = k
        while j < len(suite) and suite[j][0] == "detail":
            j += 1
        valeurs = [s[1] for s in suite[k:j]]
        n += j - k
        voisins = [suite[v][1] for v in (k - 1, j) if 0 <= v < len(suite) and suite[v][0] == "op"]
        justes = [i for i in voisins if None not in valeurs and (sum(valeurs) == ops[i].montant_centimes or sum(abs(v) for v in valeurs) == abs(ops[i].montant_centimes))]
        if not justes:
            faux += 1
        cible = justes[0] if justes else (voisins[0] if voisins and k > 0 and suite[k - 1][0] == "op" else None)
        if cible is not None:
            rattaches.setdefault(cible, []).extend((s[1], s[2]) for s in suite[k:j])
        k = j
    return n, faux, rattaches


def _ligne(row, col, decimal, devise):
    date = date_souple(_cellule(row, col["date"]))
    try:
        valeur = date_souple(_cellule(row, col["valeur"])) if "valeur" in col and _cellule(row, col["valeur"]) else date
    except ErreurLigne:
        valeur = date                                                # date de valeur illisible : sans effet (la date comptable fait foi)
    if "montant" in col:
        m = montant_strict(_cellule(row, col["montant"]), decimal)
    else:
        d, c = _cellule(row, col["debit"]), _cellule(row, col["credit"])
        if not d and not c:
            raise ErreurLigne("montant_absent")
        vd = abs(montant_strict(d, decimal)) if d else 0          # la colonne Débit dit le sens : « 12.00 » et « -12.00 » sont une sortie
        vc = montant_strict(c, decimal) if c else 0
        if vc < 0:
            raise ErreurLigne("signe_contradictoire")               # un crédit négatif n'est jamais retourné en silence
        if vd and vc:
            raise ErreurLigne("debit_et_credit")
        m = vc - vd
    solde = montant_strict(_cellule(row, col["solde"]), decimal) if "solde" in col and _cellule(row, col["solde"]) else None
    brut = espaces(" ".join(_cellule(row, i) for i in col["libelle"] if _cellule(row, i)))
    contre = espaces(_cellule(row, col["contrepartie"])) if "contrepartie" in col else ""
    if not brut and not contre:
        raise ErreurLigne("libelle_absent")
    propre, mode, ref = nettoyer(brut or contre)
    return Transaction(compte=COMPTE, date=date, valeur=valeur, montant_centimes=m, devise=devise, libelle=propre or brut or contre, libelle_brut=brut or contre,
                       contrepartie=contre or None, reference=ref, type_reference="QRR" if ref else None, mode=mode, solde_apres=solde,
                       descriptions=tuple(_cellule(row, i) for i in col["libelle"]))


# ----------------------------------------------------------------------------------------------- repli « Associer les colonnes »
def anonymiser(ligne, longueur=120):
    """Ligne -> forme SANS DONNÉE : chiffres -> 9, lettres -> x, le reste (séparateurs, guillemets, ponctuation) gardé ; coupée à `longueur`."""
    out = []
    for c in ligne[:longueur]:
        out.append("9" if c.isdigit() else "x" if c.isalpha() else c if c.isprintable() else "?")
    return "".join(out) + ("…" if len(ligne) > longueur else "")


def _date_ok(c):
    try:
        date_souple(c)
        return True
    except ErreurLigne:
        return False


def _essai_montant(v, d):
    try:
        montant_strict(v, d)
        return True
    except ErreurLigne:
        return False


def _ressemble_valeur(c):
    c = c.strip()
    return _date_ok(c) or _essai_montant(c, ".") or _essai_montant(c, ",") or bool(re.fullmatch(r"[0-9 .:/'’-]+", c))


def _candidate(lignes):
    """Ligne de titres PROBABLE (au moins 3 cellules de texte, aucune valeur) suivie de lignes datées -> (n, sep, cellules) ou None."""
    for n, ligne in enumerate(lignes[:ENTETE_CHERCHE]):
        meilleure = None
        for sep in SEPARATEURS:
            cellules = _cellules(ligne, sep)
            pleines = [c for c in cellules if c.strip()]
            if len(pleines) < 3 or any(_ressemble_valeur(c) for c in pleines):
                continue
            suivantes = [_cellules(l, sep) for l in lignes[n + 1:n + 9] if l.strip()]
            if not any(any(_date_ok(c) for c in s) for s in suivantes):
                continue
            if meilleure is None or len(pleines) > len([c for c in meilleure[2] if c.strip()]):
                meilleure = (n, sep, cellules)
        if meilleure:
            return meilleure
    return None


def analyser(donnees):
    """Pour l'écran « Associer les colonnes » : -> {"etat": "colonnes", "separateur", "titres" (TITRES de colonnes seulement, jamais une valeur), "empreinte"
    (des titres), "proposition" {rôle: indice | [indices]}} ; ou {"etat": "introuvable", "apercu": [3 premières lignes ANONYMISÉES]}."""
    try:
        texte = decoder(donnees[:TAILLE_MAX])
    except ErreurFormat:
        return {"etat": "introuvable", "apercu": []}
    lignes = texte.splitlines()
    c = _candidate(lignes)
    if c is None:
        return {"etat": "introuvable", "apercu": [anonymiser(l) for l in lignes if l.strip()][:3]}
    n, sep, cellules = c
    prop = colonnes_partielles(cellules)
    prop = {r: prop[r] for r in ROLES_ASSOCIES if r in prop}
    donnees_l = [_cellules(l, sep) for l in lignes[n + 1:n + 41] if l.strip()]
    largeur = len(cellules)

    def part(i, test):
        vals = [r[i].strip() for r in donnees_l if i < len(r) and r[i].strip()]
        return len([v for v in vals if test(v)]) / len(vals) if vals else 0.0

    def est_mt(v):
        return _essai_montant(v, ".") or _essai_montant(v, ",")
    pris = {v for k, v in prop.items() if k != "libelle"} | set(prop.get("libelle", []))
    if "date" not in prop:
        for i in range(largeur):
            if i not in pris and part(i, _date_ok) >= 0.6:
                prop["date"] = i
                pris.add(i)
                break
    if not ("montant" in prop or ("debit" in prop and "credit" in prop)):
        mts = [i for i in range(largeur) if i not in pris and part(i, est_mt) >= 0.6]
        if len(mts) == 1:
            prop["montant"] = mts[0]
            pris.add(mts[0])
        elif len(mts) == 2 and "solde" not in prop:
            prop["montant"], prop["solde"] = mts                      # deux colonnes de nombres : montant puis solde (la personne corrige au besoin)
            pris.update(mts)
    if "libelle" not in prop:
        textes = [(sum(len(r[i]) for r in donnees_l if i < len(r)), i) for i in range(largeur) if i not in pris and part(i, lambda v: not _ressemble_valeur(v)) >= 0.6]
        if textes:
            prop["libelle"] = [max(textes)[1]]
    titres = [espaces(x)[:60] or "(colonne %d sans titre)" % (k + 1) for k, x in enumerate(cellules)]
    while titres and titres[-1].startswith("(colonne ") and not cellules[len(titres) - 1].strip():
        titres.pop()                                                  # « ; » final : la dernière cellule vide n'est pas une colonne
    return {"etat": "colonnes", "separateur": sep, "titres": titres, "empreinte": empreinte_titres(cellules), "proposition": prop}


def association(analyse, choix):
    """Choix de l'écran (indices des menus, textes) -> association à garder ; lève `ErreurFormat` (code) si le choix est incomplet ou contradictoire."""
    n = len(analyse["titres"])

    def idx(k):
        v = (choix.get(k) or "").strip()
        if not v:
            return None
        if not re.fullmatch(r"[0-9]{1,3}", v) or int(v) >= n:
            raise ErreurFormat("association_invalide")
        return int(v)
    a = {r: idx(r) for r in ("date", "montant", "debit", "credit", "solde")}
    libs = [i for i in (idx("libelle"), idx("libelle2"), idx("libelle3")) if i is not None]
    if a["date"] is None or not libs:
        raise ErreurFormat("association_incomplete")
    if a["montant"] is None and (a["debit"] is None or a["credit"] is None):
        raise ErreurFormat("association_sans_montant")
    if a["montant"] is not None and (a["debit"] is not None or a["credit"] is not None):
        raise ErreurFormat("association_montant_ambigu")
    utilises = [v for v in a.values() if v is not None] + libs
    if len(set(utilises)) != len(utilises):
        raise ErreurFormat("association_colonne_repetee")
    sortie = {"separateur": analyse["separateur"], "titres": analyse["empreinte"], "libelle": libs}
    sortie.update({k: v for k, v in a.items() if v is not None})
    return sortie


# Forme gardée dans fin_reglage (64 caractères au plus par valeur) : « sep=pv,date=0,lib=1.2,mt=3,solde=4 » ; l'empreinte des titres est gardée à part.
_CLES = (("date", "date"), ("mt", "montant"), ("deb", "debit"), ("cre", "credit"), ("solde", "solde"))


def association_vers_texte(a):
    morceaux = ["sep=%s" % NOMS_SEPARATEURS[a["separateur"]]]
    for court, role in _CLES:
        if role in a:
            morceaux.append("%s=%d" % (court, a[role]))
    morceaux.append("lib=%s" % ".".join(str(i) for i in a["libelle"]))
    return ",".join(morceaux)


def association_depuis_texte(texte, empreinte):
    """Inverse de `association_vers_texte` ; None si le texte gardé est illisible (alors simplement ignoré)."""
    if not texte or not empreinte or not re.fullmatch(r"[0-9a-f]{64}", empreinte):
        return None
    d = {}
    for morceau in texte.split(","):
        k, _, v = morceau.partition("=")
        d[k] = v
    seps = {v: k for k, v in NOMS_SEPARATEURS.items()}
    if d.get("sep") not in seps:
        return None
    a = {"separateur": seps[d["sep"]], "titres": empreinte}
    for court, role in _CLES:
        if court in d:
            if not re.fullmatch(r"[0-9]{1,3}", d[court]):
                return None
            a[role] = int(d[court])
    if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){0,2}", d.get("lib", "")):
        return None
    a["libelle"] = [int(x) for x in d["lib"].split(".")]
    return a
