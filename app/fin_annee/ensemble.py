"""Vue d'ensemble (lot F8) : UNE page qui répond à la demande de départ — bénéfice de l'exercice, impôt estimé, réserve à mettre de côté, compte UBS — en reprenant EXACTEMENT les chiffres des pages
Grand livre, Impôt et Trésorerie (aucun calcul nouveau ici : FONCTION PURE qui lit les résultats déjà construits par ces trois pages). Estimation, jamais une taxation."""

LIENS = {"paiements_non_rapproches": "/fin-annee/paiements", "historiques_a_confirmer": "/fin-annee/paiements", "factures_anciennes": "/fin-annee/paiements",
         "non_classes": "/fin-annee/comptes", "encaissement_en_produit": "/fin-annee/comptes", "releves": "/fin-annee"}
MANQUANT = "Impôt : il manque une valeur pour l'impôt de Genève (taux sur le bénéfice ou sur le capital, ou capital propre) : le chiffre d'impôt reste « à calculer ». L'écran Impôt explique où trouver ces taux."


def solde_au(jours, date_iso):
    pts = [v for d, v in jours if d <= date_iso]
    return pts[-1] if pts else None


def resume(g, t, annee):
    """g : grandlivre.service.construire ; t : tresorerie.service.construire (même date du jour) ; annee : exercice. -> dict pour le gabarit."""
    i, res = g["impot"], g["etats"]["resultat"]
    calc = i.get("calcul") or {}
    impot = calc.get("impot_total") if i.get("calculable") else None
    out = dict(annee=annee, produits=res["produits"], charges=res["charges"], avant=i["avant"], bascule=g["bascule"], impot=impot, reste=i.get("reste") if impot is not None else None, credit=i.get("credit") if impot is not None else None,
               acomptes=(i.get("acomptes") or {}).get("total", 0), paiements=g.get("suivi_paiements") or dict(non_rapproches=0, montant=0, deja_recus=0, anciennes=0), apres=(i["avant"]["total"] - impot) if impot is not None else None, tres=None, alertes=[])
    if t.get("calculable"):
        f31 = "%04d-12-31" % annee; n, u = t["prevision"]["normal"], t["prevision"]["prudent"]
        dans = t["depart"] < f31 <= t["fin"]
        out["tres"] = dict(depart=t["depart"], solde_depart=t["solde_depart"], fin=t["fin"], normal_31=solde_au(n["jours"], f31) if dans else None, prudent_31=solde_au(u["jours"], f31) if dans else None,
                           bas_prudent=u["bas"], niveau_prudent=u["niveau"], niveau_normal=n["niveau"], marge=t["marge"])
    out["impot_lignes"] = lignes_impot(i, annee)
    for x in g["controles"]:
        if x["cle"] == "paiements_non_rapproches": continue          # montré en tête de page (compteur + lien) : une seule fois
        if x["niveau"] not in ("ok", "info"): out["alertes"].append(dict(niveau=x["niveau"], texte=x["texte"], lien=LIENS.get(x["cle"], "/fin-annee/grand-livre?annee=%d" % annee)))
    if calc.get("manquants") and impot is None: out["alertes"].append(dict(niveau="alerte", texte=MANQUANT, lien="/fin-annee/impot?annee=%d" % annee))
    for a in t.get("alertes", []):
        if a["cle"] in ("paiements_non_rapproches", "historiques_a_confirmer", "deja_recus", "factures_anciennes"): continue          # déjà signalées par le grand livre : une seule fois
        out["alertes"].append(dict(niveau="alerte", texte=a["texte"], lien="/fin-annee/tresorerie"))
    if not t.get("calculable"): out["alertes"].append(dict(niveau="alerte", texte="Trésorerie : aucun relevé UBS (avec son solde de clôture) n'est importé, aucune prévision n'est faite.", lien="/fin-annee"))
    out["alertes"].sort(key=lambda a: 0 if a["niveau"] == "bloquant" else 1)
    return out


def lignes_impot(i, annee):
    """BILLING-IMPOT-TAUX : détail de l'impôt pour la vue d'ensemble, MÊMES chiffres que l'écran Impôt. Sans taux de Genève : l'impôt fédéral (déjà calculable, indicatif) et
    une ligne « impôt de Genève : à calculer » qui mène à l'écran Impôt. -> [dict(libelle, montant (centimes ou None), note, lien)]."""
    c = i.get("calcul") or {}
    lien = "/fin-annee/impot?annee=%d#comment" % annee
    if i.get("erreur") or not c: return []
    if c.get("mode") == "estimation":
        return [dict(libelle="Impôt total d'après l'an dernier (fédéral + Genève + capital, %s %% du bénéfice avant impôt)" % format(c["taux_global"].normalize(), "f").replace(".", ","),
                     montant=c["impot_total"], note="estimation d'après l'an dernier, à confirmer par la fiduciaire", lien="")]
    if i.get("calculable"):
        q = "barème officiel %s, commune de %s" % (i["bareme"]["periode"], i.get("commune")) if c.get("mode") == "bareme" else "taux de votre avis de taxation"
        return [dict(libelle="Impôt fédéral direct", montant=c["ifd"], note="", lien=""),
                dict(libelle="Impôt de Genève sur le bénéfice (canton + commune)", montant=c["impot_benefice_cantonal"], note=q, lien=""),
                dict(libelle="Impôt de Genève sur le capital", montant=c["impot_capital"], note=q, lien="")]
    return [dict(libelle="Impôt fédéral direct", montant=c.get("ifd_seul", 0), note="indicatif : sans l'impôt de Genève déduit", lien=""),
            dict(libelle="Impôt de Genève (bénéfice et capital)", montant=None, note="à calculer", lien=lien)]
