"""Calcul PUR de l'impôt estimé de la société (aucune base, aucun fichier, aucune constante fiscale : tous les taux et règles arrivent en paramètres, lus dans le fichier de données
fiscales versionné ou saisis d'après l'avis de taxation). Montants en centimes entiers ; taux en Decimal (pour cent, ou pour mille pour le capital). ESTIMATION, jamais une taxation.

Principe (plan § 3) : le bénéfice net imposable se calcule APRÈS déduction des impôts eux-mêmes (charges justifiées par l'usage commercial) : pour un impôt au taux t sur « le bénéfice net »,
N = (bénéfice − autres déductions) / (1 + somme des taux) : la solution exacte du système, sans itération. Les arrondis se font au centime, une seule fois, sur chaque impôt.

Base du taux cantonal et communal (selon la présentation de l'avis de taxation) :
  « apres_impot » : le taux s'applique au bénéfice net APRÈS déduction de tous les impôts sur le bénéfice (même base que l'impôt fédéral) ;
  « avant_impot » : le taux s'applique au bénéfice AVANT déduction de l'impôt cantonal et communal lui-même (l'impôt fédéral reste calculé sur le bénéfice net après toutes les déductions).
Un impôt jamais négatif : un bénéfice négatif ou nul donne 0 (et une perte fiscale à reporter, information seulement)."""
from decimal import Decimal, ROUND_HALF_UP

BASES = ("apres_impot", "avant_impot")
CENT = Decimal(1)


class ErreurCalcul(ValueError):
    """Paramètre invalide (taux hors bornes, base inconnue). Le message ne contient aucune valeur."""


def _arrondi(x):
    return int(Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP))


def _taux(valeur, maximum, nom):
    if valeur is None: return None
    v = Decimal(valeur)
    if v < 0 or v >= maximum: raise ErreurCalcul("taux_hors_bornes:" + nom)
    return v


def impot_capital(capital_propre, taux_pour_mille):
    """Impôt sur le capital propre : capital (centimes) × taux (pour mille) ; jamais négatif."""
    if capital_propre is None or taux_pour_mille is None: return None
    return _arrondi(Decimal(max(capital_propre, 0)) * Decimal(taux_pour_mille) / Decimal(1000))


def estimer(*, avant_impot, corrections=(), perte_reportee=0, capital_propre=None, taux_ifd, taux_benefice=None, taux_capital=None, base=BASES[0], ifd_deductible=True, capital_deductible=True):
    """-> dict. avant_impot : bénéfice comptable AVANT impôt sur le bénéfice (centimes, peut être négatif) ; corrections : [(libelle, centimes signé)] ; perte_reportee : centimes ≥ 0 ;
    capital_propre : centimes ou None (inconnu) ; taux_ifd, taux_benefice : pour cent (Decimal/str) ; taux_capital : pour mille ; base : voir BASES.
    calculable=False tant qu'une valeur saisie manque (taux cantonal, taux ou base du capital) : alors AUCUN total n'est donné (jamais « 0 » à la place d'une valeur manquante) ; l'impôt fédéral seul
    est donné à titre indicatif (ifd_seul, sans impôt cantonal déduit)."""
    if base not in BASES: raise ErreurCalcul("base_inconnue")
    r1 = _taux(taux_ifd, Decimal(100), "ifd") / Decimal(100)
    r2 = _taux(taux_benefice, Decimal(100), "benefice")
    r2 = None if r2 is None else r2 / Decimal(100)
    rc = _taux(taux_capital, Decimal(100), "capital")
    if type(avant_impot) is not int or type(perte_reportee) is not int or perte_reportee < 0: raise ErreurCalcul("montant_invalide")
    corr = [(l, m) for l, m in corrections if m]
    for _, m in corr:
        if type(m) is not int: raise ErreurCalcul("montant_invalide")
    total_corr = sum(m for _, m in corr)
    x = avant_impot + total_corr
    manquants = []
    if r2 is None: manquants.append("taux_benefice")
    if rc is None: manquants.append("taux_capital")
    if rc is not None and rc > 0 and capital_propre is None: manquants.append("capital_propre")          # taux nul : le capital n'a pas besoin d'être connu
    c = (0 if rc == 0 else impot_capital(capital_propre, rc)) if not ("taux_capital" in manquants or "capital_propre" in manquants) else None
    out = dict(avant_impot=avant_impot, corrections=corr, total_corrections=total_corr, apres_corrections=x, perte_reportee=perte_reportee, capital_propre=capital_propre,
               base=base, manquants=manquants, calculable=not manquants, impot_capital=c)

    def noyau(r_cant, cap):
        """Bénéfice imposable et impôts sur le bénéfice pour un taux cantonal donné et un impôt sur le capital `cap` (centimes)."""
        deduit_cap = cap if capital_deductible else 0
        y0 = x - deduit_cap - perte_reportee                    # bénéfice avant la déduction des impôts sur le bénéfice
        if y0 <= 0: return dict(y0=y0, n_ifd=0, n_cant=0, ifd=0, cant=0, deduit_cap=deduit_cap)
        if base == "apres_impot":
            n = Decimal(y0) / (1 + ((r1 + r_cant) if ifd_deductible else 0))
            n_ifd = n_cant = n
        else:
            cant_ex = Decimal(y0) * r_cant
            n_cant = Decimal(y0)
            n_ifd = (Decimal(y0) - (cant_ex if ifd_deductible else 0)) / (1 + (r1 if ifd_deductible else 0))
        return dict(y0=y0, n_ifd=n_ifd, n_cant=n_cant, ifd=_arrondi(n_ifd * r1), cant=_arrondi(n_cant * r_cant), deduit_cap=deduit_cap)

    # impôt fédéral seul, à titre indicatif quand le taux cantonal n'est pas saisi (sans impôt cantonal ni capital déduits)
    out["ifd_seul"] = noyau(Decimal(0), 0)["ifd"]
    if manquants: return out
    k = noyau(r2, c)
    perte_fiscale = max(0, -(x - k["deduit_cap"]))
    out.update(benefice_imposable=_arrondi(k["n_ifd"]), base_cantonale=_arrondi(k["n_cant"]), ifd=k["ifd"], impot_benefice_cantonal=k["cant"], deduction_capital=k["deduit_cap"],
               impot_total=k["ifd"] + k["cant"] + c, perte_fiscale=perte_fiscale)
    return out


def reste_a_payer(impot_total, acomptes):
    """-> dict(reste, credit). reste = impôt − acomptes si positif, sinon 0 ; credit = acomptes − impôt si les acomptes dépassent l'impôt (jamais présenté comme acquis)."""
    d = impot_total - acomptes
    return dict(reste=max(d, 0), credit=max(-d, 0))
