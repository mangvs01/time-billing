# COPIE (BFA-F1, 18/11/2026) de /root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/integrite.py — dépôt Akin Finances au commit 1cae42d, sha256 de l'original c01111f73984fe2c…
# Copie, pas dépendance : adaptations éventuelles listées dans docs/FIN-ANNEE-F1.md (section « Origine des copies »).
"""Contrôle d'équilibre : ouverture + Σ montants = clôture au centime, dates dans la période, chaîne des soldes ligne à ligne,
devise unique, continuité d'un relevé à l'autre. Un relevé « rejete » n'entre jamais dans les calculs."""
from .modele import Controle


def verifier_integrite(releve, *, ouverture_attendue=None, cloture_attendue=None):
    motifs, ecart = list(releve.anomalies), None
    ouv, clo = releve.solde_ouverture, releve.solde_cloture
    somme = sum(t.montant_centimes for t in releve.transactions)
    if ouv is not None and clo is not None:
        ecart = ouv + somme - clo
        if ecart:
            motifs.append("ecart_solde")
    # chaîne des soldes publiés ligne à ligne (CSV avec colonne Solde) : localise l'erreur
    courant = ouv
    for t in releve.transactions:
        if t.solde_apres is not None and courant is not None:
            courant += t.montant_centimes
            if courant != t.solde_apres:
                motifs.append("solde_ligne_incoherent:%d" % t.position)
                break
    if ouv is not None and ouverture_attendue is not None and ouv != ouverture_attendue:
        motifs.append("ouverture_differente_precedent")
    if clo is not None and cloture_attendue is not None and clo != cloture_attendue:
        motifs.append("cloture_differente_attendue")
    if releve.periode_declaree and releve.periode_debut and releve.periode_fin:
        if any(not (releve.periode_debut <= t.date <= releve.periode_fin) for t in releve.transactions):
            motifs.append("date_hors_periode")
    if any(t.devise != releve.devise for t in releve.transactions):
        motifs.append("devise_incoherente")
    if motifs:
        return Controle("rejete", motifs, ecart)
    if ouv is None or clo is None:
        return Controle("non_verifiable", ["soldes_absents"], None)
    return Controle("ok", [], 0)


def verifier_chaine(releves):
    """Contrôle chaque relevé, avec comme ouverture attendue la clôture du relevé précédent du même compte.
    Un relevé dont la période chevauche le précédent (export qui recoupe un mois déjà importé) n'est pas chaîné.
    -> liste de (releve, Controle), même ordre que l'entrée."""
    resultats = {}
    par_compte = {}
    for i, r in enumerate(releves):
        par_compte.setdefault(r.compte, []).append((i, r))
    for lst in par_compte.values():
        lst.sort(key=lambda x: (x[1].periode_debut or "", x[1].periode_fin or ""))
        prec = None
        for i, r in lst:
            chevauche = prec is not None and r.periode_debut is not None and prec.periode_fin is not None and r.periode_debut <= prec.periode_fin
            attendu = prec.solde_cloture if prec is not None and not chevauche else None
            resultats[i] = verifier_integrite(r, ouverture_attendue=attendu)
            if not chevauche and r.solde_cloture is not None and resultats[i].statut != "rejete":
                prec = r
    return [(r, resultats[i]) for i, r in enumerate(releves)]
