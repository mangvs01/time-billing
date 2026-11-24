"""Plan comptable : lecture du jeu de départ (fichier de données versionné, avec source et statut) et lecture du CSV du plan de la fiduciaire. Fonctions pures : aucune base ici.
Les erreurs sont des codes (ErreurFormat), jamais le contenu du fichier ; le détail utile à l'utilisateur (numéro de ligne, titres trouvés) est porté à part par `e.detail`
et ne va jamais au journal.

Le CSV de la fiduciaire est lu comme les exports courants des logiciels suisses (Abacus, Banana, Bexio, Sage 50, Excel) : voir docs/FIN-ANNEE-F3.md § 7 pour la liste des variantes
et leurs sources. Le lecteur ne devine rien en silence : il rend aussi un compte rendu (encodage, séparateur, colonnes comprises, lignes ignorées, numéros réécrits) que l'écran
montre à l'utilisateur AVANT d'appliquer."""
import base64, csv, collections, io, json, os, re, unicodedata, zlib

from ..importation.modele import ErreurFormat
from .categorisation import NATURES

DONNEES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "donnees")
TAILLE_MAX_CSV = 1024 * 1024
LIGNES_MAX = 3000
NUMERO_RE = re.compile(r"^[1-9][0-9]{2,7}(\.[0-9]{1,3})?$")
APERCU_LIGNES = 15
NATURE_PAR_CLASSE = {"1": "actif", "2": "passif", "3": "produit", "4": "charge", "5": "charge", "6": "charge", "7": "mixte", "8": "mixte", "9": "cloture"}

def lire_plan_pme(chemin=None):
    """-> dict (version, statut, source, avertissement, comptes : liste de dict numero, libelle, classe, nature, utilise, note). Le jeu de départ est contrôlé à chaque lecture."""
    chemin = chemin or os.path.join(DONNEES, "plan-pme.json")
    with open(chemin, "rb") as f: donnees = f.read()
    try: doc = json.loads(donnees.decode("utf-8"))
    except (UnicodeDecodeError, ValueError): raise ErreurFormat("plan_illisible") from None
    if not isinstance(doc, dict) or not doc.get("source") or doc.get("statut") not in ("confirme", "a_verifier"): raise ErreurFormat("plan_sans_source")
    vus, sortie = set(), []
    for d in doc.get("comptes") or []:
        n = d.get("numero", "")
        if not NUMERO_RE.match(n) or n in vus or not (d.get("libelle") or "").strip(): raise ErreurFormat("plan_compte_invalide")
        vus.add(n)
        nature = d.get("nature") or doc.get("nature_par_classe", NATURE_PAR_CLASSE)[n[0]]
        if nature not in NATURES: raise ErreurFormat("plan_nature_invalide")
        sortie.append(dict(numero=n, libelle=d["libelle"].strip(), classe=int(n[0]), nature=nature, utilise=int(d.get("utilise", 1)), note=d.get("note") or None))
    if not sortie: raise ErreurFormat("plan_vide")
    doc["comptes"] = sortie
    return doc


# ----------------------------------------------------------------------------------------------------------------------------------- reconnaissance des colonnes
# Titres d'en-tête reconnus (français, allemand, anglais), comparés sans accent, sans casse et sans ponctuation (« N° », « Konto-Nr. », « No. » → « n », « konto nr », « no »).
# Deux niveaux : si deux colonnes se disputent le même rôle au MÊME niveau, le fichier est refusé (colonne_ambigue) ; un titre précis l'emporte sur un titre générique (« Compte », « Name »).
COL_NUMERO = (("numero", "no", "n", "nr", "num", "nro", "kontonummer", "konto nr", "kontonr", "kto nr", "ktonr", "kto", "numero de compte", "n de compte", "numero compte", "no compte", "no de compte",
               "n compte", "account number", "account no", "account nr", "account num", "acct no", "number", "compte no", "konto no", "konto nummer"),
              ("compte", "konto", "account", "conto"))
COL_LIBELLE = (("libelle", "designation", "intitule", "libelle du compte", "designation du compte", "intitule du compte", "libelle compte", "nom du compte", "bezeichnung", "kontobezeichnung",
                "konto bezeichnung", "kontoname", "konto name", "kontobeschreibung", "beschreibung", "description", "account description", "account name", "text", "texte", "titre du compte"),
               ("nom", "name", "titre"))
COL_PME = ("pme", "equivalent", "equivalent pme", "correspond a", "compte pme", "kaefer", "kafer", "numero pme", "no pme", "kmu", "konto kmu")
# colonne « type » : une valeur de ce genre marque une ligne de titre ou de groupe, pas un compte (Abacus « Kontoart », Sage 50 « Type », Banana « Section »…)
COL_TYPE = ("type", "typ", "kontoart", "kontotyp", "art", "genre", "type de compte", "account type", "nature", "section", "zeile", "ligne")
VALEURS_TITRE = ("groupe", "group", "gruppe", "titre", "title", "titel", "ueberschrift", "uberschrift", "total", "totaux", "summe", "sous total", "zwischensumme", "header", "entete", "en tete",
                 "section", "chapitre", "kapitel", "classe", "klasse", "class", "*", "t", "g")
# un numéro qui n'en est pas un mais qui désigne clairement un titre (« Total », « Classe 1 », « Aktiven »…) : ligne ignorée, jamais refusée
TITRE_RE = re.compile(r"^(classe|klasse|class|groupe|gruppe|group|titre|titel|title|total|sous total|summe|zwischensumme|somme|section|kategorie|categorie|category|bilan|bilanz|"
                      r"actifs?|aktiven?|assets?|passifs?|passiven?|liabilit|charges?|aufwand|expenses?|produits?|ertrag|revenue|income|plan comptable|kontenplan|chart of accounts)\b")


def _plie(s):
    """Texte comparable : sans accent, sans casse, ponctuation → espace, espaces réduits."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold().replace("°", " ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9*]+", " ", s)).strip()


def _refus(code, **detail):
    e = ErreurFormat(code); e.detail = detail
    return e


# ----------------------------------------------------------------------------------------------------------------------------------- numéros de compte
_ESPACES = re.compile(r"[\s    '’‘`´]")
_MILLIERS_POINT = re.compile(r"^[1-9][0-9]{0,1}(\.[0-9]{3})+$")                    # 1.020 · 10.200 · 1.020.300 : points de milliers (2 chiffres au plus devant : ce n'est pas un compte à 3 chiffres)
_ZEROS_FINAUX = re.compile(r"^([0-9]+)[.,]0{1,2}$")                                 # 1020.00 · 1020,0 : décimales de tableur
_SEULEMENT_CHIFFRES = re.compile(r"^[0-9]+$")


def normaliser_numero(brut):
    """Numéro tel qu'écrit dans le fichier -> (numéro propre, réécrit ?) ou (None, False) si ce n'est pas un numéro de compte.
    Accepte : espaces (y compris insécables) et apostrophes de milliers (« 1 020 », « 1'020 »), points de milliers (« 1.020 »), décimales nulles de tableur (« 1020.00 »),
    apostrophe de texte d'Excel (« '1020 »), formule de texte (« ="1020" »), guillemets parasites. Un suffixe de sous-compte reste (« 6000.1 »)."""
    v = (brut or "").strip()
    if v.startswith("="): v = v[1:]
    v = v.strip().strip('"').lstrip("'’").strip()
    v = _ESPACES.sub("", v)
    if _MILLIERS_POINT.match(v): v = v.replace(".", "")
    m = _ZEROS_FINAUX.match(v)
    if m: v = m.group(1)
    if not NUMERO_RE.match(v): return None, False
    return v, v != (brut or "").strip()


def _chiffres_entete(brut):
    """Numéro trop court pour être un compte (1 à 3 chiffres) : en-tête de classe ou de groupe quand le plan compte des numéros plus longs. -> les chiffres, ou None."""
    t = _ZEROS_FINAUX.sub(r"\1", _ESPACES.sub("", (brut or "").strip().lstrip("=").strip('"')))
    return t if _SEULEMENT_CHIFFRES.match(t) and 1 <= len(t) <= 3 else None


# ----------------------------------------------------------------------------------------------------------------------------------- texte, encodage, séparateur
SIGNATURES = ((b"%PDF", "un document PDF"), (b"PK\x03\x04", "un classeur Excel (.xlsx) ou un fichier compressé"), (b"\xd0\xcf\x11\xe0", "un ancien classeur Excel (.xls)"),
              (b"{", "un fichier JSON"), (b"[", "un fichier JSON"), (b"<", "un fichier XML ou HTML"), (b"\x89PNG", "une image"), (b"\xff\xd8\xff", "une image"))


def _decoder(octets):
    """-> (texte, nom de l'encodage). UTF-8 (avec ou sans BOM), UTF-16 avec BOM (« Texte Unicode » d'Excel), sinon Windows-1252. Sinon refus."""
    if octets[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try: return octets.decode("utf-16"), "UTF-16"
        except UnicodeDecodeError: raise _refus("encodage_incorrect") from None
    if b"\x00" in octets: raise _refus("octets_nuls")
    try: return octets.decode("utf-8-sig"), ("UTF-8 avec BOM" if octets.startswith(b"\xef\xbb\xbf") else "UTF-8")
    except UnicodeDecodeError: pass
    try: return octets.decode("cp1252"), "Windows-1252"
    except UnicodeDecodeError: raise _refus("encodage_incorrect") from None


def _lignes_csv(texte, sep):
    """Lit tout le texte (cellules entre guillemets sur plusieurs lignes comprises) -> liste de (numéro de ligne, cellules). Lignes vides conservées avec cellules []."""
    lecteur = csv.reader(io.StringIO(texte, newline=""), delimiter=sep, strict=True)
    sortie = []
    for cellules in lecteur: sortie.append((lecteur.line_num, [c.strip() for c in cellules]))
    return sortie


def _separateur(texte):
    """Séparateur du fichier : indication « sep=; » d'Excel si présente, sinon celui qui donne un tableau régulier (même nombre de colonnes, au moins 2, sur le plus de lignes) parmi ; tabulation ,
    Les lignes de titre à une seule colonne placées avant le tableau ne le gênent pas. -> (séparateur ou None, texte sans l'indication)."""
    m = re.match(r"^\s*sep=(.)\s*(\r\n|\r|\n|$)", texte, re.I)
    if m: return m.group(1), texte[m.end():]
    meilleur = (0, 0, None)
    for rang, sep in enumerate((";", "\t", ",")):
        try:
            lecteur = csv.reader(io.StringIO(texte, newline=""), delimiter=sep, strict=False)
            tailles = [len(c) for c in lecteur if any(x.strip() for x in c)]
        except csv.Error: continue
        larges = collections.Counter(n for n in tailles if n >= 2)
        if not larges: continue
        frequent, nb = larges.most_common(1)[0]
        score = nb * (frequent - 1)
        if score > meilleur[0]: meilleur = (score, -rang, sep)
    return meilleur[2], texte


def _vide(cellules):
    return not any(c.strip() for c in cellules)


def _nettoyer_libelle(v):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", v)).strip()


# ----------------------------------------------------------------------------------------------------------------------------------- analyse
def _colonnes(entete):
    """Colonnes reconnues dans une ligne de titres -> dict(numero, libelle, pme, type) d'index ou None ; ou None si numéro ou libellé manque. Refus si deux colonnes se disputent un rôle."""
    ent = [_plie(c) for c in entete]

    def choisir(niveaux, role):
        for noms in niveaux:
            idx = [i for i, c in enumerate(ent) if c in noms]
            if len(idx) > 1: raise _refus("colonne_ambigue", role=role, colonnes=[entete[i] for i in idx])
            if idx: return idx[0]
        return None
    n, l = choisir(COL_NUMERO, "numero"), choisir(COL_LIBELLE, "libelle")
    if n is None or l is None or n == l: return None
    pme = [i for i, c in enumerate(ent) if c in COL_PME and i not in (n, l)]
    if len(pme) > 1: raise _refus("colonne_ambigue", role="pme", colonnes=[entete[i] for i in pme])
    typ = [i for i, c in enumerate(ent) if c in COL_TYPE and i not in (n, l) and i not in pme]
    return dict(numero=n, libelle=l, pme=pme[0] if pme else None, type=typ[0] if typ else None)


def analyser_csv_fiduciaire(octets):
    """Lit le CSV du plan de la fiduciaire et dit ce qui a été compris. Refus complet au moindre doute (rien d'écrit à moitié) : ErreurFormat(code), détail dans `.detail`.
    -> dict : comptes (liste de dict numero, libelle, classe, nature, pme), normalise (CSV propre « Numéro;Libellé[;PME] » en UTF-8, relisible par la même fonction : c'est lui qui est appliqué
    après l'aperçu), encodage, separateur, ligne_titres (None si le fichier n'a pas de ligne de titres), colonnes (titre lu -> rôle), non_utilisees (titres), ignorees (lignes de titre ou de groupe :
    liste de dict ligne, motif, texte — 40 au plus — et nb_ignorees), nb_vides, renumerotes (liste de (avant, après), 12 au plus, et nb_renumerotes), accents_suspects (libellés qui ressemblent à un mauvais encodage), classes (numéro de classe -> nombre de comptes)."""
    if not octets or not octets.strip(): raise _refus("fichier_vide")
    if len(octets) > TAILLE_MAX_CSV: raise _refus("fichier_trop_volumineux")
    for sig, quoi in SIGNATURES:
        if octets.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(sig): raise _refus("format_non_csv", quoi=quoi)
    texte, encodage = _decoder(octets)
    sep, texte = _separateur(texte)
    if sep is None: raise _refus("entete_absent")
    try: lignes = _lignes_csv(texte, sep)
    except csv.Error: raise _refus("csv_mal_forme") from None
    if len(lignes) > LIGNES_MAX + 40: raise _refus("trop_de_lignes")
    reste = [(n, c) for n, c in lignes if not _vide(c)]
    if not reste: raise _refus("fichier_vide")
    # --- ligne de titres : la première ligne (parmi les 30 premières) qui porte un titre « numéro » ET un titre « libellé »
    col, pos, trouvees = None, None, []
    for k, (n, c) in enumerate(reste[:30]):
        try: col = _colonnes(c)
        except ErreurFormat as e:
            e.detail["ligne"] = n; raise
        if col: pos = k; break
        if len(c) >= 2: trouvees.append(c)
    sans_titres = False
    if col is None:      # pas de titres : accepté seulement si le fichier ressemble à « numéro ; libellé » partout
        candidats = [(n, c) for n, c in reste if sum(1 for x in c if x.strip()) >= 2]
        ok = [1 for n, c in candidats if normaliser_numero(c[0])[0] or _chiffres_entete(c[0])]
        if candidats and len(ok) >= 0.8 * len(candidats) and len(ok) >= 1 and all(len(c) >= 2 for _, c in candidats):
            col, pos, sans_titres = dict(numero=0, libelle=1, pme=None, type=None), -1, True
        else: raise _refus("colonne_absente", trouvees=[x for x in (trouvees[0] if trouvees else (reste[0][1] if reste else [])) if x][:8])
    entete = [] if sans_titres else reste[pos][1]
    donnees = reste[pos + 1:]
    if len(donnees) > LIGNES_MAX: raise _refus("trop_de_lignes")
    i_num, i_lib, i_pme, i_typ = col["numero"], col["libelle"], col["pme"], col["type"]
    # --- première passe : longueur maximale des numéros (pour reconnaître les en-têtes de groupe « 10 », « 100 » d'un plan à 4 chiffres)
    longueur = 0
    for n, c in donnees:
        if len(c) > i_num:
            v, _ = normaliser_numero(c[i_num])
            if v: longueur = max(longueur, len(v.split(".")[0]))
    comptes, vus, ignorees, renum, nb_vides = [], {}, [], [], 0
    nb_ign = 0

    def ignorer(n, motif, c):
        nonlocal nb_ign
        nb_ign += 1
        if len(ignorees) < 40: ignorees.append(dict(ligne=n, motif=motif, texte=" · ".join(x for x in c if x.strip())[:80]))
    for n, c in donnees:
        brut = c[i_num] if len(c) > i_num else ""
        if not sans_titres and brut.strip() and _plie(brut) == _plie(entete[i_num]):          # ligne de titres répétée à chaque page de l'export
            ignorer(n, "titre", c); continue
        # ligne de titre signalée par la colonne « type »
        if i_typ is not None and len(c) > i_typ and _plie(c[i_typ]) in VALEURS_TITRE:
            ignorer(n, "titre", c); continue
        if not brut.strip():
            ignorer(n, "sans_numero", c); continue            # groupe ou total (Banana : « Groupe » rempli, « Compte » vide)
        v, reecrit = normaliser_numero(brut)
        if v is None:
            court = _chiffres_entete(brut)
            if court is not None and longueur >= 4: ignorer(n, "groupe", c); continue
            lib_vide = len(c) <= i_lib or not c[i_lib].strip()
            seule = len([x for x in c if x.strip()]) <= 1
            if TITRE_RE.match(_plie(brut)) or (lib_vide and seule and re.search(r"[^\W\d_]{3,}", brut)):          # titre, total ou pied de page (« Imprimé le… ») : une seule cellule, des mots
                ignorer(n, "titre", c); continue
            raise _refus("numero_invalide", ligne=n, valeur=brut[:30])
        if longueur >= 4 and len(v.split(".")[0]) <= 3:
            ignorer(n, "groupe", c); continue
        if len(c) <= i_lib: raise _refus("ligne_trop_courte", ligne=n)
        lib = _nettoyer_libelle(c[i_lib])
        if not lib or len(lib) > 160: raise _refus("libelle_invalide", ligne=n)
        if v in vus: raise _refus("numero_en_double", ligne=n, premiere=vus[v], valeur=v)
        vus[v] = n
        pme = ""
        if i_pme is not None and i_pme < len(c) and c[i_pme].strip():
            pme, _ = normaliser_numero(c[i_pme])
            if not pme: raise _refus("numero_pme_invalide", ligne=n)
        if reecrit: renum.append((brut.strip()[:20], v))
        comptes.append(dict(numero=v, libelle=lib, classe=int(v[0]), nature=NATURE_PAR_CLASSE.get(v[0], "mixte"), pme=pme or None))
    nb_vides = len(lignes) - len(reste)
    if not comptes: raise _refus("aucune_ligne")
    sortie = io.StringIO(newline="")
    w = csv.writer(sortie, delimiter=";", lineterminator="\n")
    avec_pme = any(x["pme"] for x in comptes)
    w.writerow(["Numéro", "Libellé"] + (["PME"] if avec_pme else []))
    for x in comptes: w.writerow([x["numero"], x["libelle"]] + ([x["pme"] or ""] if avec_pme else []))
    utilises = {i for i in (i_num, i_lib, i_pme, i_typ) if i is not None}
    roles = {}
    if not sans_titres:
        roles[entete[i_num]] = "numéro de compte"; roles[entete[i_lib]] = "libellé"
        if i_pme is not None: roles[entete[i_pme]] = "équivalent dans le plan de départ"
        if i_typ is not None: roles[entete[i_typ]] = "type de ligne (sert à repérer les titres et les groupes)"
    return dict(comptes=comptes, normalise=sortie.getvalue().encode("utf-8"), encodage=encodage, separateur=sep, ligne_titres=None if sans_titres else reste[pos][0], sans_titres=sans_titres,
                colonnes=roles, non_utilisees=[e for i, e in enumerate(entete) if i not in utilises and e.strip()], ignorees=ignorees, nb_ignorees=nb_ign, nb_vides=nb_vides,
                renumerotes=renum[:12], nb_renumerotes=len(renum), accents_suspects=any(re.search("Ã.|Â.|\ufffd", x["libelle"]) for x in comptes), classes=dict(sorted(collections.Counter(x["numero"][0] for x in comptes).items())))


def lire_csv_fiduciaire(octets):
    """CSV du plan de la fiduciaire -> liste de dict (numero, libelle, classe, nature, pme). Voir analyser_csv_fiduciaire pour les variantes acceptées."""
    return analyser_csv_fiduciaire(octets)["comptes"]


def vers_formulaire(octets):
    """CSV propre -> texte compact (zlib + base64) à glisser dans le formulaire de confirmation : le serveur ne garde RIEN entre l'aperçu et la confirmation."""
    return base64.urlsafe_b64encode(zlib.compress(octets, 9)).decode("ascii")


def depuis_formulaire(texte):
    """Inverse de vers_formulaire ; b'' si le texte est vide, altéré ou démesuré (le contenu est de toute façon relu et revalidé par lire_csv_fiduciaire)."""
    try:
        brut = base64.urlsafe_b64decode((texte or "").encode("ascii") + b"=" * (-len(texte or "") % 4))
        d = zlib.decompressobj(); sortie = d.decompress(brut, TAILLE_MAX_CSV + 1)
        return sortie if d.eof and not d.unconsumed_tail and len(sortie) <= TAILLE_MAX_CSV else b""          # flux tronqué, trop long : rien
    except (ValueError, zlib.error, UnicodeEncodeError): return b""
