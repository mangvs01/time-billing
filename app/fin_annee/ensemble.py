"""Vue d'ensemble (lot F8) : UNE page qui répond à la demande de départ — bénéfice de l'exercice, impôt estimé, réserve à mettre de côté, compte UBS — en reprenant EXACTEMENT les chiffres des pages
Grand livre, Impôt et Trésorerie (aucun calcul nouveau ici : FONCTION PURE qui lit les résultats déjà construits par ces trois pages). Estimation, jamais une taxation."""

LIENS = {"paiements_non_rapproches": "/fin-annee/paiements", "deja_recus": "/fin-annee/paiements", "factures_anciennes": "/fin-annee/paiements",
         "non_classes": "/fin-annee/comptes", "encaissement_en_produit": "/fin-annee/comptes", "releves": "/fin-annee"}
MANQUANT = "Impôt : il manque une valeur à saisir (taux de Genève sur le bénéfice ou sur le capital, capital propre) : le chiffre d'impôt reste « à calculer »."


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
    for x in g["controles"]:
        if x["cle"] == "paiements_non_rapproches": continue          # montré en tête de page (compteur + lien) : une seule fois
        if x["niveau"] != "ok": out["alertes"].append(dict(niveau=x["niveau"], texte=x["texte"], lien=LIENS.get(x["cle"], "/fin-annee/grand-livre?annee=%d" % annee)))
    if calc.get("manquants") and impot is None: out["alertes"].append(dict(niveau="alerte", texte=MANQUANT, lien="/fin-annee/impot?annee=%d" % annee))
    for a in t.get("alertes", []):
        if a["cle"] in ("paiements_non_rapproches", "deja_recus", "factures_anciennes"): continue          # déjà signalées par le grand livre : une seule fois
        out["alertes"].append(dict(niveau="alerte", texte=a["texte"], lien="/fin-annee/tresorerie"))
    if not t.get("calculable"): out["alertes"].append(dict(niveau="alerte", texte="Trésorerie : aucun relevé UBS (avec son solde de clôture) n'est importé, aucune prévision n'est faite.", lien="/fin-annee"))
    out["alertes"].sort(key=lambda a: 0 if a["niveau"] == "bloquant" else 1)
    return out
