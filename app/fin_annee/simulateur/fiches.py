"""Fiches du simulateur « Et si ? » (lot F7) : FONCTIONS PURES (aucun fichier, aucune base, aucune date du jour, aucun réseau). Chaque fiche reçoit des saisies déjà validées et un contexte `ctx` ;
elle rend les lignes « avant / après » de la société (bénéfice, impôt F5, compte UBS F6), séparément les effets PRIVÉS du propriétaire, les avertissements et les données manquantes.
Aucune constante fiscale ici : plafonds, taux d'amortissement, durée de blocage, impôt anticipé viennent du fichier de données sourcé (ctx["val"], statut « à vérifier »), et les taux marginaux privés, cotisations,
quote-part imposable sont SAISIS. Une valeur qui manque n'est jamais remplacée par zéro : la ligne concernée reste « à calculer ». ESTIMATIONS : à confirmer par la fiduciaire. Montants en centimes entiers.

Le contexte (dict) :
  annee, aujourd_hui (ISO), depart / fin (ISO ou None : dernier relevé et fin de l'horizon de la trésorerie), date_defaut (jour de paiement proposé),
  avant_impot (centimes : bénéfice du grand livre avant impôt), impot_base (centimes ou None si l'impôt n'est pas calculable), impot_apres(delta) -> centimes ou None,
  tres (None sans relevé, sinon dict normal_fin, prudent_fin, bas_normal, bas_prudent), tres_apres(flux) -> même dict, encaissements (liste de {date, montant, categorie, libelle}),
  val(id) -> Decimal ou None (fichier de données), amortissements (liste de (id, libelle, taux))."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

PHRASE = "Estimation — à confirmer par votre fiduciaire. Ce n'est pas un conseil fiscal."

FICHES = {"lpp": "Rachat dans la caisse de pension (2e pilier)", "pilier3a": "Versement au 3e pilier A", "salaire_dividende": "Salaire ou dividende",
          "achat": "Achat avant le 31 décembre", "report_facture": "Reporter une facture"}
OUI_NON = [("oui", "Oui"), ("non", "Non")]


def _c(nom, libelle, genre, niveau, aide="", options=None): return dict(nom=nom, libelle=libelle, genre=genre, niveau=niveau, aide=aide, options=options)


# niveau : « obligatoire » (sans lui, aucun calcul), « requis » (sans lui, la ligne concernée reste « à calculer »), « option »
CHAMPS = {
    "lpp": [_c("montant", "Montant du rachat (CHF)", "chf", "obligatoire", "ce que vous versez à la caisse de pension"),
            _c("lacune", "Lacune de prévoyance attestée par la caisse (CHF)", "chf", "requis", "chiffre du certificat de prévoyance : au-delà, le rachat n'est pas déductible"),
            _c("taux_marginal", "Votre taux marginal d'impôt privé (%)", "taux", "requis", "d'après votre dernier avis de taxation personnel : la part d'impôt sur le franc supplémentaire"),
            _c("employeur", "La société finance-t-elle ce rachat (contribution extraordinaire de l'employeur) ?", "choix", "option", "cas particulier, présenté à part ; laisser vide pour le cas général", OUI_NON),
            _c("date", "Date du versement", "date", "option", "utile seulement si la société le finance : sinon, le jour même ou le lendemain du dernier relevé")],
    "pilier3a": [_c("montant", "Montant versé (CHF)", "chf", "obligatoire", "versement à faire avant le 31 décembre"),
                 _c("affilie", "Êtes-vous affilié à une caisse de pension (2e pilier) ?", "choix", "requis", "oui : le plafond est petit ; non : plafond lié au revenu", OUI_NON),
                 _c("revenu_net", "Revenu net de l'activité lucrative (CHF)", "chf", "option", "nécessaire seulement si vous n'êtes pas affilié à une caisse de pension"),
                 _c("plafond", "Plafond de l'année (CHF), si vous le connaissez", "chf", "option", "passe avant la valeur du fichier de données, qui reste à vérifier"),
                 _c("taux_marginal", "Votre taux marginal d'impôt privé (%)", "taux", "requis", "d'après votre dernier avis de taxation personnel")],
    "salaire_dividende": [_c("montant", "Montant à sortir de la société, avant impôt (CHF)", "chf", "obligatoire", "bénéfice avant impôt que vous voulez vous verser, sous forme de salaire ou de dividende"),
                          _c("cot_employeur", "Cotisations sociales de la société sur un salaire (%)", "taux", "requis", "part employeur (AVS, AI, APG, chômage, prévoyance…) : d'après votre fiduciaire"),
                          _c("cot_employe", "Cotisations sociales retenues sur votre salaire (%)", "taux", "requis", "part salarié : d'après votre fiduciaire"),
                          _c("taux_marginal", "Votre taux marginal d'impôt privé (%)", "taux", "requis", "d'après votre dernier avis de taxation personnel"),
                          _c("quote_part", "Part du dividende imposée chez vous (%)", "taux", "requis", "100 si le dividende est imposé en entier ; moins si votre canton applique une imposition partielle : à confirmer par la fiduciaire"),
                          _c("date", "Date du paiement", "date", "option", "sinon le jour même ou le lendemain du dernier relevé")],
    "achat": [_c("prix", "Prix payé (CHF)", "chf", "obligatoire", "montant réellement payé (la société n'est pas assujettie à la TVA : pas de TVA à part)"),
              _c("mise_en_service", "Date de mise en service", "date", "obligatoire", "facture reçue et bien utilisé pour l'activité dans l'exercice"),
              _c("categorie", "Type de bien", "choix", "requis", "donne le taux d'amortissement du fichier de données (à vérifier)", "amortissements"),
              _c("taux", "Taux d'amortissement annuel (%), si vous le connaissez", "taux", "option", "passe avant celui du fichier de données"),
              _c("date_paiement", "Date du paiement", "date", "option", "sinon le jour même ou le lendemain du dernier relevé")],
    "report_facture": [_c("encaissement", "Facture ou travail à encaisser", "choix", "obligatoire", "choisie parmi ce que la trésorerie attend déjà", "encaissements"),
                       _c("nouvelle_date", "Nouvelle date d'encaissement", "date", "obligatoire", "après le dernier relevé importé")],
}


def chf(n):
    return "%s%s.%02d" % ("-" if n < 0 else "", "{:,}".format(abs(n) // 100).replace(",", "’"), abs(n) % 100)


def _arrondi(x): return int(Decimal(x).quantize(Decimal(1), ROUND_HALF_UP))
def _pct(montant, taux): return None if montant is None or taux is None else _arrondi(Decimal(montant) * Decimal(taux) / 100)
def _ligne(libelle, avant, apres, note=""): return dict(libelle=libelle, avant=avant, apres=apres, note=note)
def _prive(libelle, valeur, note=""): return dict(libelle=libelle, valeur=valeur, note=note)
def _moins(a, b): return None if a is None or b is None else a - b


def societe(ctx, delta, flux):
    """Lignes « avant / après » de la société si le bénéfice avant impôt varie de `delta` (centimes signés) et si `flux` s'ajoute à la trésorerie. Valeur inconnue : None (« à calculer »)."""
    avant, apres = ctx["avant_impot"], ctx["avant_impot"] + delta
    i0, i1 = ctx["impot_base"], (ctx["impot_apres"](delta) if ctx["impot_base"] is not None else None)
    t0 = ctx["tres"]; t1 = ctx["tres_apres"](flux, delta) if t0 else None
    fin = " au " + "%s.%s.%s" % (ctx["fin"][8:10], ctx["fin"][5:7], ctx["fin"][:4]) if ctx.get("fin") else ""
    f31 = "%04d-12-31" % ctx["annee"] if ctx.get("annee") else None
    def au_31(t):
        """Solde de la courbe au 31.12 de l'exercice, seulement si cette date est dans la prévision (après le dernier relevé et avant la fin de l'horizon)."""
        if not t or not f31 or not ctx.get("depart") or not (ctx["depart"] < f31 <= ctx["fin"]): return None
        pts = [v for d, v in (t.get("jours_normal") or []) if d <= f31]
        return pts[-1] if pts else None
    ligne_31 = [_ligne("Compte UBS au 31.12.%d, scénario normal" % ctx["annee"], au_31(t0), au_31(t1), "")] if au_31(t0) is not None else []
    return [_ligne("Bénéfice de l'exercice avant impôt (grand livre)", avant, apres),
            _ligne("Impôt estimé de la société (page Impôt)", i0, i1, "calculé avec les taux saisis d'après votre avis de taxation" if i0 is not None else "taux d'impôt de Genève à saisir dans la page Impôt"),
            _ligne("Bénéfice après impôt estimé", _moins(avant, i0), _moins(apres, i1)),
            _ligne("Compte UBS" + fin + ", scénario normal", t0["normal_fin"] if t0 else None, t1["normal_fin"] if t1 else None, "" if t0 else "aucun relevé importé"),
            ] + ligne_31 + [_ligne("Point le plus bas du compte, scénario prudent", t0["bas_prudent"]["solde"] if t0 else None, t1["bas_prudent"]["solde"] if t1 else None)]


def _variante(titre, intro, lignes, prive=(), mentions=()): return dict(titre=titre, intro=intro, lignes=lignes, prive=list(prive), mentions=list(mentions))
def _resultat(fiche, manquants, avertissements, variantes, comparaison=None, erreurs=()):
    return dict(fiche=fiche, titre=FICHES[fiche], phrase=PHRASE, manquants=manquants, avertissements=avertissements, variantes=variantes, comparaison=comparaison, erreurs=list(erreurs),
                calculable=not erreurs and bool(variantes))


def _manque(p, fiche):
    """Libellés des champs « obligatoire » ou « requis » encore vides."""
    return [c["libelle"] for c in CHAMPS[fiche] if c["niveau"] in ("obligatoire", "requis") and p.get(c["nom"]) is None]


def _flux(date_iso, montant, libelle): return [dict(date=date_iso, montant=montant, categorie="scenario", libelle=libelle)]


def _hors_horizon(ctx, jour):
    """Phrase si le paiement tombe hors de la période couverte par la trésorerie (alors il n'est pas compté dans le compte UBS)."""
    if not ctx["tres"]: return []
    if jour <= ctx["depart"]: return ["Cette date est avant ou le jour du dernier relevé importé (%s) : le mouvement n'est pas compté dans la prévision du compte UBS." % _jj(ctx["depart"])]
    if jour > ctx["fin"]: return ["Cette date est après la fin de la prévision (%s) : le mouvement ne change pas le compte UBS affiché." % _jj(ctx["fin"])]
    return []


def _jj(iso): return "%s.%s.%s" % (iso[8:10], iso[5:7], iso[:4])


# ------------------------------------------------------------------------------------------------------------------------------------------ 1. rachat dans la caisse de pension
def lpp(p, ctx):
    manq = _manque(p, "lpp"); av = []
    if p.get("montant") is None: return _resultat("lpp", manq, av, [])
    montant, lacune, taux = p["montant"], p.get("lacune"), p.get("taux_marginal")
    retenu = montant
    if lacune is not None and montant > lacune:
        retenu = lacune; av.append("Le rachat dépasse la lacune attestée (%s) : seule cette part est comptée ici ; le reste ne serait pas déductible." % chf(lacune))
    annees = ctx["val"]("lpp.blocage_retrait_capital_annees")
    av.append("Après un rachat, les prestations qui en découlent ne peuvent pas être retirées en capital pendant %s ans (valeur du fichier, à vérifier) : à peser avant de racheter." % (annees if annees is not None else "— (durée à saisir : donnée absente)"))
    av.append("Le rachat est une déduction PERSONNELLE de l'assuré : sans effet sur le bénéfice de la société. La lacune se lit sur le certificat de prévoyance ; un rachat échelonné est conseillé.")
    eco = _pct(retenu, taux)
    general = _variante("Cas général : vous payez le rachat vous-même", "Déduction de votre revenu privé. La société n'est pas touchée : mêmes chiffres avant et après.",
                        societe(ctx, 0, []), [_prive("Montant déductible de votre revenu (estimé)", retenu), _prive("Économie d'impôt privé (estimée)", eco, "montant × votre taux marginal" if eco is not None else "indiquer votre taux marginal")])
    variantes = [general]
    if p.get("employeur") == "oui":
        jour = p.get("date") or ctx["date_defaut"]
        av.append("Cas particulier : une contribution extraordinaire de l'employeur suppose une réserve de cotisations d'employeur, le respect de l'égalité de traitement entre assurés et le règlement de la caisse. Ne pas additionner avec le cas général : le rachat n'est payé qu'une fois.")
        av += _hors_horizon(ctx, jour)
        variantes.append(_variante("Cas particulier : la société finance le rachat (contribution extraordinaire de l'employeur)", "Charge de la société : le bénéfice baisse du montant versé et l'impôt de la société avec lui. Aucune déduction personnelle en plus pour vous.",
                                   societe(ctx, -retenu, _flux(jour, -retenu, "Rachat LPP (simulation)"))))
    return _resultat("lpp", manq, av, variantes)


# ------------------------------------------------------------------------------------------------------------------------------------------ 2. 3e pilier A
def pilier3a(p, ctx):
    manq = _manque(p, "pilier3a"); av = []
    if p.get("montant") is None: return _resultat("pilier3a", manq, av, [])
    montant, taux, affilie = p["montant"], p.get("taux_marginal"), p.get("affilie")
    plafond, origine = None, ""
    if p.get("plafond") is not None: plafond, origine = p["plafond"], "saisi"
    elif affilie == "oui":
        v = ctx["val"]("pilier3a.plafond_petit")
        if v is not None: plafond, origine = _arrondi(v * 100), "fichier"
    elif affilie == "non":
        v, pct, rev = ctx["val"]("pilier3a.plafond_grand_max"), ctx["val"]("pilier3a.grand_pourcentage"), p.get("revenu_net")
        if rev is None: manq.append("Revenu net de l'activité lucrative (nécessaire sans caisse de pension)")
        elif v is not None and pct is not None: plafond, origine = min(_arrondi(v * 100), _pct(rev, pct)), "fichier"
    if origine == "fichier": av.append("Le plafond (%s) vient du fichier de données, encore « à vérifier » : il change chaque année. Saisissez celui de l'année si vous le connaissez." % chf(plafond))
    retenu = None if plafond is None else min(montant, plafond)
    if plafond is not None and montant > plafond: av.append("Le versement dépasse le plafond (%s) : seule la part jusqu'au plafond est déductible." % chf(plafond))
    if ctx["aujourd_hui"] > "%04d-12-31" % ctx["annee"]: av.append("Le versement doit être fait avant le 31 décembre de l'exercice : cette date est passée.")
    av.append("Déduction PERSONNELLE : sans effet sur le bénéfice de la société, qui ne paie rien ici. Ne pas la compter comme une économie de la société. Garder le justificatif de versement.")
    eco = _pct(retenu, taux)
    prive = [_prive("Plafond retenu", plafond, {"saisi": "saisi par vous", "fichier": "fichier de données, à vérifier", "": "à déterminer"}[origine]), _prive("Montant déductible de votre revenu (estimé)", retenu),
             _prive("Économie d'impôt privé (estimée)", eco, "montant déductible × votre taux marginal" if eco is not None else "indiquer votre taux marginal et le plafond")]
    return _resultat("pilier3a", manq, av, [_variante("Versement payé par vous", "Aucun effet sur la société : mêmes chiffres avant et après.", societe(ctx, 0, []), prive)])


# ------------------------------------------------------------------------------------------------------------------------------------------ 3. salaire ou dividende
def condition_quote_part(ctx):
    """BILL-SIMU-PREREMPLI — condition de l'imposition partielle du dividende (texte affiché, jamais un refus) ; la participation minimale vient du fichier de données."""
    mini = ctx["val"]("dividende.participation_minimale")
    m = ("%s %%" % format(mini.normalize(), "f").replace(".", ",")) if mini is not None else "la part minimale prévue par la loi"
    return "Une part imposée de moins de 100 %% suppose que vous détenez au moins %s du capital de la société, dans votre fortune privée ; sinon, mettre 100. À confirmer par la fiduciaire." % m


def salaire_dividende(p, ctx):
    manq = _manque(p, "salaire_dividende"); av = []
    if p.get("montant") is None: return _resultat("salaire_dividende", manq, av, [])
    M, ce, cs, tm, qp = p["montant"], p.get("cot_employeur"), p.get("cot_employe"), p.get("taux_marginal"), p.get("quote_part")
    jour = p.get("date") or ctx["date_defaut"]
    if M > ctx["avant_impot"]: av.append("Ce montant dépasse le bénéfice avant impôt prévu (%s) : la société serait en perte ; l'impôt économisé est alors limité." % chf(ctx["avant_impot"]))
    av += _hors_horizon(ctx, jour)
    if qp is not None and Decimal(str(qp)) < 100: av.append(condition_quote_part(ctx))                 # ne bloque jamais : la condition est dite
    av += ["Un salaire doit rester conforme au marché : un salaire trop bas ou une distribution disproportionnée peut être requalifié par l'administration fiscale ou les assurances sociales.",
           "Un dividende suppose des réserves distribuables et une décision de l'assemblée générale. Ce simulateur ne regarde ni la prévoyance ni les droits aux rentes que donnent les cotisations."]
    ia = ctx["val"]("dividende.impot_anticipe")
    # -- salaire : la société verse M en tout (salaire brut + cotisations patronales)
    brut = None if ce is None else _arrondi(Decimal(M) / (1 + Decimal(ce) / 100))
    cot_sal = _pct(brut, cs); imposable = _moins(brut, cot_sal); imp_sal = _pct(imposable, tm); net_sal = _moins(imposable, imp_sal)
    v_sal = _variante("Option A : verser un salaire", "La société paie le montant en tout (salaire brut et cotisations patronales) : charge déductible, le bénéfice et l'impôt de la société baissent.", societe(ctx, -M, _flux(jour, -M, "Salaire (simulation)")),
                      [_prive("Salaire brut", brut, "montant ÷ (1 + cotisations patronales)" if brut is not None else "indiquer les cotisations de la société"), _prive("Cotisations retenues sur votre salaire", cot_sal), _prive("Impôt privé sur le salaire (estimé)", imp_sal),
                       _prive("Net dans votre poche (estimé)", net_sal)])
    # -- dividende : la société garde le bénéfice, paie l'impôt, puis distribue ce qui reste de M
    i0 = ctx["impot_base"]; i1 = ctx["impot_apres"](-M) if i0 is not None else None
    eco = _moins(i0, i1); D = _moins(M, eco)
    imp_div = None if D is None or qp is None or tm is None else _arrondi(Decimal(D) * Decimal(qp) / 100 * Decimal(tm) / 100); net_div = _moins(D, imp_div)
    ant = _pct(D, ia)
    v_div = _variante("Option B : verser un dividende", "Le bénéfice reste dans la société, qui paie l'impôt dessus ; il en reste le montant ci-dessous à distribuer, après décision de l'assemblée générale.",
                      societe(ctx, 0, _flux(jour, -D, "Dividende (simulation)") if D is not None else []),
                      [_prive("Dividende brut distribuable (estimé)", D, "montant − impôt supplémentaire de la société" if D is not None else "taux d'impôt de Genève à saisir dans la page Impôt"),
                       _prive("Impôt anticipé retenu à la source, imputable ou remboursable", ant, "avance de trésorerie, pas un coût définitif si le dividende est déclaré (taux du fichier, à vérifier)" if ant is not None else ""),
                       _prive("Impôt privé sur le dividende (estimé)", imp_div), _prive("Net dans votre poche (estimé)", net_div)])
    comp = None
    if net_sal is not None and net_div is not None:
        comp = dict(net_salaire=net_sal, net_dividende=net_div, ecart=net_div - net_sal,
                    texte="Pour %s sortis de la société avant impôt : il vous reste %s avec un salaire et %s avec un dividende, soit un écart de %s. Ce n'est pas une recommandation : voir les avertissements ci-dessus." % (chf(M), chf(net_sal), chf(net_div), chf(abs(net_div - net_sal))))
    else:
        comp = dict(net_salaire=None, net_dividende=None, ecart=None, texte="Comparaison non affichée : il manque des données (voir la liste). Sans elles, le programme ne désigne aucune meilleure option.")
    return _resultat("salaire_dividende", manq + (["Impôt de la société (taux d'impôt de Genève à saisir dans la page Impôt)"] if i0 is None else []), av, [v_sal, v_div], comp)


# ------------------------------------------------------------------------------------------------------------------------------------------ 4. achat avant le 31 décembre
def achat(p, ctx):
    manq = _manque(p, "achat"); av = []
    if p.get("prix") is None or p.get("mise_en_service") is None: return _resultat("achat", manq, av, [])
    prix, mes = p["prix"], p["mise_en_service"]
    jour = p.get("date_paiement") or ctx["date_defaut"]
    taux = p.get("taux"); origine = "saisi" if taux is not None else ""
    if taux is not None: manq = [m for m in manq if m != "Type de bien"]          # un taux saisi remplace le choix du type de bien
    elif p.get("categorie"):
        v = ctx["val"](p["categorie"])
        if v is not None: taux, origine = v, "fichier"
        else: manq.append("Taux d'amortissement (absent du fichier de données)")
    exercice = "%04d" % ctx["annee"]
    if mes[:4] != exercice: av.append("La mise en service n'est pas dans l'exercice %s : aucun amortissement n'est compté cet exercice." % exercice)
    mois = (13 - int(mes[5:7])) if mes[:4] == exercice else 0
    amort = None if taux is None else _arrondi(Decimal(prix) * Decimal(taux) / 100 * mois / 12)
    if origine == "fichier": av.append("Le taux d'amortissement (%s %%) vient du fichier de données, encore « à vérifier » ; l'administration fiscale peut en admettre un autre." % str(taux).replace(".", ","))
    av.append("Un achat n'est pas une charge pour son prix entier : il est inscrit à l'actif puis amorti. Ici, l'amortissement de l'exercice est calculé au prorata des mois d'utilisation (%d mois) : méthode à confirmer par la fiduciaire." % mois)
    av.append("L'achat doit avoir un sens pour l'activité et la facture et la mise en service doivent être dans l'exercice. Ne jamais acheter « pour l'impôt » : on dépense le prix pour économiser une fraction seulement de ce prix en impôt.")
    av += _hors_horizon(ctx, jour)
    lignes = societe(ctx, -(amort or 0), _flux(jour, -prix, "Achat (simulation)"))
    if amort is None:                         # sans taux, ni le bénéfice ni l'impôt ne peuvent être chiffrés : « à calculer », jamais « inchangé »
        for k in range(3): lignes[k] = _ligne(lignes[k]["libelle"], lignes[k]["avant"], None, "taux d'amortissement à choisir" if k == 0 else "")
    elif lignes[1]["avant"] is not None and lignes[1]["apres"] is not None:
        eco = lignes[1]["avant"] - lignes[1]["apres"]
        phrase = "Vous dépensez %s pour économiser environ %s d'impôt de la société cette année" % (chf(prix), chf(eco))
        if prix: phrase += " (%s %% du prix)" % ("%.1f" % (eco * 100 / prix)).replace(".", ",")
        av.append(phrase + ".")
    return _resultat("achat", manq, av, [_variante("Achat payé par la société", "Le bénéfice baisse seulement de l'amortissement de l'année ; le compte UBS baisse du prix payé.", lignes,
                                                   [_prive("Amortissement de l'exercice (estimé)", amort, "prix × taux × mois d'utilisation ÷ 12" if amort is not None else ""), _prive("Valeur restant à amortir les années suivantes", None if amort is None else prix - amort)])])


# ------------------------------------------------------------------------------------------------------------------------------------------ 5. reporter une facture
def report_facture(p, ctx):
    manq = _manque(p, "report_facture"); av = []; erreurs = []
    if not ctx["tres"]: return _resultat("report_facture", manq + ["Un relevé UBS importé (la prévision de trésorerie n'existe pas sans lui)"], av, [])
    if p.get("encaissement") is None or p.get("nouvelle_date") is None: return _resultat("report_facture", manq, av, [])
    sel = next((e for e in ctx["encaissements"] if "%s|%d|%s" % (e["date"], e["montant"], e["categorie"]) == p["encaissement"]), None)
    if sel is None: return _resultat("report_facture", manq, av, [], erreurs=["Cet encaissement n'est plus dans la prévision : choisir à nouveau."])
    nd = p["nouvelle_date"]
    if nd <= ctx["depart"]: return _resultat("report_facture", manq, av, [], erreurs=["La nouvelle date doit être après le dernier relevé importé (%s)." % _jj(ctx["depart"])])
    av += _hors_horizon(ctx, nd)
    av.append("Reporter une facture ne réduit PAS le bénéfice de la société : le produit appartient à l'exercice où la prestation est faite, pas à celui où la facture est envoyée. Seul l'encaissement est décalé. Il n'y a pas de TVA ici (société non assujettie).")
    if nd < sel["date"]: av.append("La nouvelle date est avant la date prévue : c'est un encaissement avancé (par exemple après relance), pas un report.")
    av.append("Ne jamais antidater ni modifier une facture émise : ce simulateur ne déplace que la date d'encaissement attendue.")
    fl = [dict(date=sel["date"], montant=-sel["montant"], categorie=sel["categorie"], libelle="Annulation prévue (simulation)"), dict(date=nd, montant=sel["montant"], categorie=sel["categorie"], libelle="Encaissement décalé (simulation)")]
    lignes = societe(ctx, 0, fl)
    return _resultat("report_facture", manq, av, [_variante("Encaissement décalé du %s au %s" % (_jj(sel["date"]), _jj(nd)), "Bénéfice et impôt inchangés (0 CHF d'effet). Seule la trésorerie bouge.", lignes,
                                                             [_prive("Montant décalé", sel["montant"], sel["libelle"])])])


CALCULS = {"lpp": lpp, "pilier3a": pilier3a, "salaire_dividende": salaire_dividende, "achat": achat, "report_facture": report_facture}
