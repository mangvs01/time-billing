"""BILL-REVENUS-ENCAISSEMENT — fonctions PURES (aucune base, aucun fichier, aucun réseau ; bibliothèque standard seulement). Montants en centimes entiers, jamais de flottant.

1) Part de revenu d'un encaissement : un client paie le TTC de la facture ; le revenu (honoraires, compte 3400) et le rabais accordé sur la facture (réductions, 3800)
   sont comptés au prorata de ce qui est encaissé, par CUMUL (versement après versement) : la somme des versements arrondis est exactement la part du total payé,
   au centime (une facture payée en deux fois ne perd ni ne gagne un centime). La TVA éventuelle n'est pas un revenu.
2) Arbitrage d'une facture pas (ou pas entièrement) encaissée : « payée / pas encore payée » et « à compter / à ne pas compter » ; par défaut, pas encore payée et
   comptée seulement si payée."""

HONORAIRES, REDUCTIONS = "3400", "3800"


def arrondi(n, d):
    """n / d arrondi au plus proche (moitié vers l'extérieur), entiers ; d > 0."""
    if d <= 0: raise ValueError("diviseur nul")
    q = (2 * abs(n) + d) // (2 * d)
    return q if n >= 0 else -q


def parts(facture, cumul):
    """(honoraires, réduction) attribués quand `cumul` centimes du TTC de la facture sont encaissés. facture : {ht (net, après rabais), remise (>= 0), ttc}."""
    ttc = facture.get("ttc") or 0
    if ttc <= 0: return cumul, 0                   # facture sans TTC lisible : tout ce qui est reçu est compté en honoraires (jamais perdu)
    brut = facture["ht"] + (facture.get("remise") or 0)
    return arrondi(cumul * brut, ttc), arrondi(cumul * (facture.get("remise") or 0), ttc)


def versements(facture, montants):
    """Pour des encaissements successifs (dans l'ordre) : [(honoraires, réduction)] de chacun, calculés par cumul."""
    out, cumul, h0, r0 = [], 0, 0, 0
    for m in montants:
        cumul += m
        h, r = parts(facture, cumul)
        out.append((h - h0, r - r0)); h0, r0 = h, r
    return out


def revenu_entre(facture, deja, jusqua):
    """Revenu net (honoraires − réduction) d'une facture entre `deja` et `jusqua` centimes encaissés (ex. : ce que vaut le reste dû d'une facture en partie payée)."""
    h1, r1 = parts(facture, jusqua); h0, r0 = parts(facture, deja)
    return (h1 - h0) - (r1 - r0)


def comptee(payee, compter):
    """Le choix « à compter » (s'il est posé) passe avant ; sinon une facture compte dans la projection si, et seulement si, elle est marquée payée."""
    return bool(compter) if compter is not None else bool(payee)


DEFAUT = (0, None)          # (payée, compter) d'une facture sur laquelle le propriétaire n'a rien choisi


def etat_suivant(actuel, champ, valeur):
    """Nouvel état (payée, compter) après un clic. champ 'payee' (0/1) ou 'compter' (0/1). ValueError si le champ ou la valeur est invalide."""
    if valeur not in (0, 1): raise ValueError("valeur")
    payee, compter = actuel
    if champ == "payee": return (valeur, compter)
    if champ == "compter": return (payee, valeur)
    raise ValueError("champ")


def raison(payee, compter):
    """Raison, en phrase simple, de « Comptée dans la projection » / « Pas comptée » (l'écran écrit ce début ; la raison suit les deux-points)."""
    if compter in (0, 1): return "c'est votre choix."
    if payee: return "vous l'avez marquée payée."
    return "une facture pas encore payée ne compte pas, sauf si vous choisissez « À compter »."
