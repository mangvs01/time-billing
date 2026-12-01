"""Lecture du fichier de données fiscales versionné (donnees/donnees-fiscales.json). SEUL endroit où vit une constante fiscale ; le programme n'en contient aucune.
Chaque donnée a sa source citée et un statut : « a_verifier » (jamais confrontée à un texte officiel), « confirme » (relue) ou « a_saisir » (pas de valeur : on la saisit)."""
import json, os
from decimal import Decimal, InvalidOperation

DONNEES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "donnees", "donnees-fiscales.json")
STATUTS = ("a_verifier", "confirme", "a_saisir")


class ErreurDonnees(ValueError):
    """Fichier fiscal absent, illisible ou incohérent : le calcul est refusé (code seulement)."""


def lire(chemin=None):
    """-> dict(version, statut_global, avertissement, parametres: {id: dict}). Contrôlé à chaque lecture."""
    try:
        with open(chemin or DONNEES, "rb") as f: doc = json.loads(f.read().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError): raise ErreurDonnees("fichier_illisible") from None
    if not isinstance(doc, dict) or doc.get("statut_global") not in STATUTS or not isinstance(doc.get("parametres"), list): raise ErreurDonnees("structure_invalide")
    par = {}
    for p in doc["parametres"]:
        if not isinstance(p, dict) or not p.get("id") or p["id"] in par or not (p.get("source") or "").strip() or p.get("statut") not in STATUTS: raise ErreurDonnees("parametre_sans_source")
        if p.get("valeur") is None and p["statut"] != "a_saisir" and p.get("unite") != "aucun": raise ErreurDonnees("valeur_absente")
        if p.get("unite") == "liste": _controler_communes(p.get("valeur"))
        par[p["id"]] = p
    doc["parametres"] = par
    return doc


def decimal(donnees, cle):
    """Valeur numérique d'une donnée (Decimal), ou None si elle est à saisir / sans valeur."""
    v = donnees["parametres"].get(cle, {}).get("valeur")
    if v is None or isinstance(v, bool): return None
    try: return Decimal(str(v))
    except InvalidOperation: raise ErreurDonnees("valeur_invalide") from None


def booleen(donnees, cle):
    v = donnees["parametres"].get(cle, {}).get("valeur")
    if type(v) is not bool: raise ErreurDonnees("booleen_attendu")
    return v


def exiger(donnees, cle):
    """Valeur numérique obligatoire (le calcul ne démarre pas sans elle)."""
    v = decimal(donnees, cle)
    if v is None: raise ErreurDonnees("valeur_manquante")
    return v


# ----------------------------------------------------------------------------------------------------------------------------------------------- barème de Genève
# BILLING-IMPOT-TAUX : barème officiel relevé dans la calculette 2026 de l'administration fiscale cantonale (source citée dans le fichier, statut « a_verifier »).
# Rien ici n'est un chiffre : les identifiants des données seulement. Une donnée absente -> pas de barème (jamais un taux inventé).
BAREME = ("ge.bareme.periode", "ge.benefice.taux_base", "ge.benefice.centimes_cantonaux", "ge.benefice.centimes_complementaires", "ge.capital.taux_base", "ge.capital.centimes_cantonaux",
          "ge.commune.part_communale", "ge.commune.part_perequation", "ge.commune.perequation_centimes")
COMMUNE_DEFAUT = "Genève"            # siège indiqué au superviseur (code postal 1205) ; commune à confirmer par le propriétaire, modifiable à l'écran


def _controler_communes(v):
    if not isinstance(v, list) or not v: raise ErreurDonnees("liste_invalide")
    noms = set()
    for x in v:
        if not isinstance(x, dict) or not isinstance(x.get("nom"), str) or not x["nom"].strip() or x["nom"] in noms: raise ErreurDonnees("liste_invalide")
        try: c = Decimal(str(x.get("centimes")))
        except InvalidOperation: raise ErreurDonnees("liste_invalide") from None
        if not (0 <= c < 1000): raise ErreurDonnees("liste_invalide")
        noms.add(x["nom"])


def communes(donnees):
    """[{nom, code, centimes}] relevées dans le fichier (ordre du fichier), [] si absentes."""
    return list(donnees["parametres"].get("ge.communes", {}).get("valeur") or [])


def bareme_ge(donnees, annee, commune=None):
    """-> (bareme | None, motif). bareme = dict(periode, commune, code, benefice_base (%), capital_base (‰), lignes_benefice [(cle, libelle, centimes %, part %)],
    lignes_capital [...], imputation (bool)). Motifs : 'incomplet' (une donnée manque), 'autre_annee' (barème d'une autre période fiscale), 'commune_inconnue'."""
    try:
        v = {k: exiger(donnees, k) for k in BAREME}
        imput = booleen(donnees, "ge.capital.imputation")
    except ErreurDonnees:
        return None, "incomplet"
    liste = communes(donnees)
    if not liste: return None, "incomplet"
    periode = int(v["ge.bareme.periode"])
    if periode != annee: return dict(periode=periode), "autre_annee"
    nom = commune or COMMUNE_DEFAUT
    choix = next((x for x in liste if x["nom"] == nom), None)
    if choix is None: return None, "commune_inconnue"
    cc = Decimal(str(choix["centimes"]))
    part_c, part_p, pereq = v["ge.commune.part_communale"], v["ge.commune.part_perequation"], v["ge.commune.perequation_centimes"]
    commun = [("communaux", "Centimes additionnels de la commune (%s)" % choix["nom"], cc, part_c), ("perequation", "Fonds de péréquation intercommunale", pereq, part_p)]
    return dict(periode=periode, commune=choix["nom"], code=choix.get("code"), defaut=commune is None, benefice_base=v["ge.benefice.taux_base"], capital_base=v["ge.capital.taux_base"],
                lignes_benefice=[("cantonaux", "Centimes additionnels cantonaux", v["ge.benefice.centimes_cantonaux"], Decimal(100)),
                                 ("complementaires", "Centimes additionnels complémentaires", v["ge.benefice.centimes_complementaires"], Decimal(100))] + commun,
                lignes_capital=[("cantonaux", "Centimes additionnels cantonaux", v["ge.capital.centimes_cantonaux"], Decimal(100))] + commun,
                imputation=imput), ""
