"""BILL-CATEGORIES-COULEUR — principales catégories de REVENUS et de DÉPENSES par période (année, semestre, mois), chacune avec une couleur STABLE.

MODULE PUR : bibliothèque standard seulement. Aucune base, aucun fichier, aucun import de Billing ni de Fin d'année : il peut être copié tel quel dans
Akin Bilan Société (mission jumelle AK-BILAN-21). L'appelant lui donne des `Ligne` (une ligne = un montant d'une catégorie à une date) ; il rend des
dictionnaires simples (montants en centimes entiers, parts en dixièmes de pour cent) que l'écran n'a plus qu'à afficher.

Règles (toutes testées dans tests/test_fin_annee_categories.py) :
- une catégorie est d'un seul côté, « revenu » ou « depense » : c'est l'appelant qui le décide (Billing : d'après le plan comptable) ;
- montant signé DANS LE SENS DU CÔTÉ : un revenu encaissé ou facturé est positif, une dépense payée est positive ; un remboursement reçu sur une
  dépense, ou une réduction accordée sur un revenu, est négatif ;
- sur une période, une catégorie dont le total est positif entre dans le classement et dans les parts ; une catégorie dont le total est nul ou négatif
  (remboursements plus élevés que les dépenses) est listée à part, jamais dans les parts ni dans le graphique ;
- les N plus grosses (7 par défaut) sont montrées une à une, le reste est regroupé en « Autres » ; s'il n'en reste qu'une, elle est montrée (pas d'« Autres » d'une seule) ;
- les parts sont arrondies au dixième de pour cent par la méthode du plus fort reste : elles font toujours exactement 100,0 % ;
- COULEUR = la catégorie, jamais son rang dans la période : les 8 catégories les plus importantes de TOUT l'historique fourni (par côté) reçoivent chacune
  une des 8 couleurs de la palette, dans un ordre fixe ; les autres et « Autres » sont en gris, avec leur nom et leur montant toujours écrits.
  La même catégorie garde donc la même couleur d'une période à l'autre, dans les deux blocs et dans le détail.
"""
from dataclasses import dataclass
from datetime import date

REVENU, DEPENSE = "revenu", "depense"
COTES = (REVENU, DEPENSE)
ANNEE, SEMESTRE, MOIS = "annee", "semestre", "mois"
GENRES = (ANNEE, SEMESTRE, MOIS)
AUTRES = "autres"
N_DEFAUT = 7
MOIS_FR = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")

# Palette catégorielle de référence (8 teintes, ordre fixe validé pour les daltonismes sur paires voisines, clair et sombre) ; gris pour « Autres » et le hors-palette.
# Les teintes claires sous 3:1 de contraste sont compensées par l'étiquette et la valeur toujours écrites à côté (jamais la couleur seule).
PALETTE_CLAIR = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
PALETTE_SOMBRE = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")
NOMS_COULEURS = ("bleu", "orange", "turquoise", "jaune", "rose", "vert", "violet", "rouge")
GRIS_CLAIR, GRIS_SOMBRE = "#8a8a8a", "#7a7a7a"            # catégorie hors des 8 premières
AUTRES_CLAIR, AUTRES_SOMBRE = "#c2c2c2", "#4f4f4f"        # « Autres »


@dataclass(frozen=True)
class Ligne:
    date: str                  # AAAA-MM-JJ
    categorie: str             # clé stable de la catégorie (Billing : numéro de compte)
    libelle_categorie: str
    cote: str                  # « revenu » ou « depense »
    montant: int               # centimes, dans le sens du côté (voir plus haut)
    libelle: str = ""          # ce qui compose la catégorie, en clair (facture, mouvement…)
    piece: str = ""


@dataclass(frozen=True)
class Periode:
    genre: str
    cle: str                   # « 2026 », « 2026-S1 », « 2026-03 »
    debut: str
    fin: str
    titre: str                 # « 2026 », « 1er semestre 2026 », « mars 2026 »
    titre_court: str           # « 2026 », « S1 2026 », « mars 2026 »


class PeriodeInvalide(ValueError):
    """Clé de période illisible (le message ne contient pas la clé)."""


def _fin_mois(a, m):
    return (date(a + (m == 12), m % 12 + 1, 1).toordinal() - 1)


def _periode(genre, a, n):
    """n = 1 pour l'année, 1-2 pour un semestre, 1-12 pour un mois."""
    if not 1900 <= a <= 2999: raise PeriodeInvalide("annee")
    if genre == ANNEE:
        return Periode(ANNEE, "%04d" % a, "%04d-01-01" % a, "%04d-12-31" % a, "%04d" % a, "%04d" % a)
    if genre == SEMESTRE:
        if n not in (1, 2): raise PeriodeInvalide("semestre")
        m1, m2 = (1, 6) if n == 1 else (7, 12)
        return Periode(SEMESTRE, "%04d-S%d" % (a, n), "%04d-%02d-01" % (a, m1), date.fromordinal(_fin_mois(a, m2)).isoformat(),
                       "%s semestre %04d" % ("1er" if n == 1 else "2e", a), "S%d %04d" % (n, a))
    if genre == MOIS:
        if not 1 <= n <= 12: raise PeriodeInvalide("mois")
        return Periode(MOIS, "%04d-%02d" % (a, n), "%04d-%02d-01" % (a, n), date.fromordinal(_fin_mois(a, n)).isoformat(),
                       "%s %04d" % (MOIS_FR[n - 1], a), "%s %04d" % (MOIS_FR[n - 1], a))
    raise PeriodeInvalide("genre")


def _numero(p):
    """(année, rang dans l'année)."""
    a = int(p.cle[:4])
    return a, (1 if p.genre == ANNEE else int(p.cle[6:]) if p.genre == SEMESTRE else int(p.cle[5:7]))


def periode(genre, cle):
    """Période d'après sa clé (« 2026 », « 2026-S2 », « 2026-03 ») ; PeriodeInvalide sinon."""
    cle = (cle or "").strip()
    if genre == ANNEE and len(cle) == 4 and cle.isdigit(): return _periode(ANNEE, int(cle), 1)
    if genre == SEMESTRE and len(cle) == 7 and cle[4:6] == "-S" and cle[:4].isdigit() and cle[6].isdigit(): return _periode(SEMESTRE, int(cle[:4]), int(cle[6]))
    if genre == MOIS and len(cle) == 7 and cle[4] == "-" and cle[:4].isdigit() and cle[5:].isdigit(): return _periode(MOIS, int(cle[:4]), int(cle[5:]))
    raise PeriodeInvalide("cle")


def periode_de(genre, jour):
    """Période du genre demandé qui contient le jour (AAAA-MM-JJ)."""
    a, m = int(jour[:4]), int(jour[5:7])
    return _periode(genre, a, 1 if genre == ANNEE else (1 if m <= 6 else 2) if genre == SEMESTRE else m)


def decaler(p, pas):
    """Période voisine : pas = -1 (précédente) ou +1 (suivante), ou plus."""
    a, n = _numero(p)
    par_an = {ANNEE: 1, SEMESTRE: 2, MOIS: 12}[p.genre]
    i = a * par_an + (n - 1) + pas
    return _periode(p.genre, i // par_an, i % par_an + 1)


def precedente(p): return decaler(p, -1)


def suivante(p): return decaler(p, 1)


def dans(ligne, p): return p.debut <= ligne.date <= p.fin


# --------------------------------------------------------------------------------------------------------------------------------------------- couleurs
def couleurs(lignes, cote):
    """{catégorie: rang de couleur 0-7, ou None (gris)} pour UN côté. Les 8 catégories les plus importantes de tout l'historique fourni (somme des montants
    positifs, puis clé) prennent les 8 couleurs dans l'ordre fixe de la palette. Ne dépend d'aucune période : une catégorie garde sa couleur partout."""
    poids = {}
    for l in lignes:
        if l.cote != cote: continue
        poids[l.categorie] = poids.get(l.categorie, 0) + max(l.montant, 0)
    ordre = sorted(poids, key=lambda k: (-poids[k], k))
    return {k: (i if i < len(PALETTE_CLAIR) else None) for i, k in enumerate(ordre)}


def teinte(rang, autres=False):
    """-> dict(clair, sombre, nom) pour un rang de couleur (None = gris)."""
    if autres: return dict(clair=AUTRES_CLAIR, sombre=AUTRES_SOMBRE, nom="gris clair")
    if rang is None: return dict(clair=GRIS_CLAIR, sombre=GRIS_SOMBRE, nom="gris")
    return dict(clair=PALETTE_CLAIR[rang], sombre=PALETTE_SOMBRE[rang], nom=NOMS_COULEURS[rang])


# --------------------------------------------------------------------------------------------------------------------------------------------- parts
def parts_dixiemes(montants):
    """Parts en dixièmes de pour cent (entiers) d'une liste de montants positifs, arrondies par le plus fort reste : la somme fait exactement 1000.
    Liste vide ou total nul -> zéros."""
    total = sum(montants)
    if total <= 0: return [0 for _ in montants]
    bruts = [m * 1000 for m in montants]
    parts = [b // total for b in bruts]
    reste = 1000 - sum(parts)
    ordre = sorted(range(len(montants)), key=lambda i: (-(bruts[i] % total), -montants[i], i))
    for i in ordre[:reste]: parts[i] += 1
    return parts


def texte_part(dixiemes):
    """234 -> « 23,4 % »."""
    return "%d,%d %%" % (dixiemes // 10, dixiemes % 10)


# --------------------------------------------------------------------------------------------------------------------------------------------- une période, un côté
def totaux(lignes, p, cote):
    """{catégorie: (montant net, nombre de lignes, libellé)} sur la période, pour un côté."""
    out = {}
    for l in lignes:
        if l.cote != cote or not dans(l, p): continue
        m, n, _ = out.get(l.categorie, (0, 0, l.libelle_categorie))
        out[l.categorie] = (m + l.montant, n + 1, l.libelle_categorie)
    return out


def _sens(ecart):
    return "hausse" if ecart > 0 else "baisse" if ecart < 0 else "egal"


def repartition(lignes, p, cote, n_max=N_DEFAUT, rangs=None, avant=None):
    """Bloc d'un côté pour une période.
    rangs : {catégorie: rang de couleur} (couleurs(lignes_de_tout_l_historique, cote)) ; avant : période de comparaison (None = pas de comparaison).
    -> dict(cote, total, total_net, total_avant, ecart, sens, categories=[...], autres=None|{...}, negatives=[...], disparues=[...], vide).
    Chaque catégorie : cle, libelle, montant, lignes, part (dixièmes), part_texte, rang, teinte, avant (montant ou None), ecart, sens (hausse|baisse|egal|nouveau)."""
    if n_max < 1: raise ValueError("n_max")
    rangs = rangs if rangs is not None else couleurs(lignes, cote)
    t = totaux(lignes, p, cote)
    tp = totaux(lignes, avant, cote) if avant is not None else None
    positives = sorted((k for k, v in t.items() if v[0] > 0), key=lambda k: (-t[k][0], k))
    negatives = sorted((k for k, v in t.items() if v[0] <= 0), key=lambda k: (t[k][0], k))
    montres, regroupes = (positives, []) if len(positives) <= n_max + 1 else (positives[:n_max], positives[n_max:])
    montants = [t[k][0] for k in montres] + ([sum(t[k][0] for k in regroupes)] if regroupes else [])
    parts = parts_dixiemes(montants)

    def comparer(montant, cles):
        if tp is None: return dict(avant=None, ecart=None, sens=None)
        presents = [k for k in cles if k in tp]
        if not presents: return dict(avant=None, ecart=None, sens="nouveau")
        a = sum(tp[k][0] for k in presents)
        return dict(avant=a, ecart=montant - a, sens=_sens(montant - a))

    cats = []
    for i, k in enumerate(montres):
        m, n, lib = t[k]
        cats.append(dict(cle=k, libelle=lib, montant=m, lignes=n, part=parts[i], part_texte=texte_part(parts[i]), rang=rangs.get(k), teinte=teinte(rangs.get(k)), **comparer(m, [k])))
    autres = None
    if regroupes:
        m = sum(t[k][0] for k in regroupes)
        autres = dict(cle=AUTRES, libelle="Autres (%d catégories)" % len(regroupes), montant=m, lignes=sum(t[k][1] for k in regroupes), part=parts[-1],
                      part_texte=texte_part(parts[-1]), rang=None, teinte=teinte(None, autres=True), cles=list(regroupes),
                      noms=[t[k][2] for k in regroupes], **comparer(m, regroupes))
    negs = [dict(cle=k, libelle=t[k][2], montant=t[k][0], lignes=t[k][1], rang=rangs.get(k), teinte=teinte(rangs.get(k)), **comparer(t[k][0], [k])) for k in negatives]
    total = sum(t[k][0] for k in positives)
    total_net = sum(v[0] for v in t.values())
    disparues = []
    total_avant = None
    if tp is not None:
        total_avant = sum(v[0] for v in tp.values() if v[0] > 0)
        disparues = [dict(cle=k, libelle=tp[k][2], avant=tp[k][0], rang=rangs.get(k), teinte=teinte(rangs.get(k)))
                     for k in sorted(tp, key=lambda k: (-tp[k][0], k)) if k not in t and tp[k][0] > 0]
    return dict(cote=cote, total=total, total_net=total_net, total_avant=total_avant, ecart=None if total_avant is None else total - total_avant,
                sens=None if total_avant is None else _sens(total - total_avant), categories=cats, autres=autres, negatives=negs, disparues=disparues,
                vide=not t)


def composantes(lignes, p, cote, cle, bloc=None):
    """Lignes (écritures) qui composent une catégorie sur la période, la plus récente d'abord ; cle = AUTRES -> toutes celles du regroupement (bloc requis)."""
    if cle == AUTRES: cles = set(bloc["autres"]["cles"]) if bloc and bloc.get("autres") else set()
    else: cles = {cle}
    return sorted((l for l in lignes if l.cote == cote and l.categorie in cles and dans(l, p)), key=lambda l: (l.date, l.categorie, l.libelle), reverse=True)


def analyse(lignes, p, n_max=N_DEFAUT, comparer=True):
    """Les deux blocs d'une période + la période précédente de même genre. Les couleurs sont calculées sur TOUTES les lignes fournies (tout l'historique)."""
    avant = precedente(p) if comparer else None
    return dict(periode=p, precedente=avant, suivante=suivante(p),
                blocs={c: repartition(lignes, p, c, n_max=n_max, rangs=couleurs(lignes, c), avant=avant) for c in COTES})
