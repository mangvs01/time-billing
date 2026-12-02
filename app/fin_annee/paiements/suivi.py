"""Quelles factures ouvertes la prévision doit-elle encore compter comme « à encaisser » ? (lot F8, revue indépendante : double comptage.) FONCTIONS PURES : aucun fichier, aucune base, aucun réseau.

Avant tout : un encaissement qui peut régler une facture HISTORIQUE (même montant, payé après elle) est d'abord rapporté à elle (BILL-RAPPROCHER-HISTORIQUE).
Trois cas à ne pas compter comme argent à venir :
  - la facture est « ouverte » parce qu'AUCUN rapprochement n'a encore été posé, mais un encaissement du même montant, arrivé depuis, est déjà dans le solde du relevé (il attend seulement son rapprochement) ;
  - la facture est ancienne : son échéance tombe AVANT le début du premier relevé importé ; on ne peut pas savoir si elle a été payée (très probablement oui) : ne pas la compter comme un encaissement futur ;
  - sinon : à encaisser.
Les encaissements qui restent sans facture (groupés, partiels, montant différent) sont comptés et signalés : ils peuvent encore faire double emploi, l'écran le dit.
Montants en centimes entiers, dates ISO."""
from datetime import date, timedelta

from . import regles


def partager(factures, du, credits_libres, premier_debut, delai, historiques=(), refus_historiques=(), exclusions=()):
    """factures : [{id, numero, date, ...}] ; du : {id: reste dû} ; credits_libres : [{id, date, montant, nom}] (encaissements du relevé pas encore reliés à une facture : montant = part non reliée, > 0) ;
    premier_debut : début du premier relevé importé (None si aucun relevé : rien n'est écarté) ; delai : jours de paiement.
    BILL-RAPPROCHER-HISTORIQUE : historiques = factures historiques validées PAS encore reliées [{id, date, montant, mandat}] ; refus_historiques = paires (paiement, historique) annulées ;
    exclusions = paires (facture, paiement) dont le propriétaire a dit « ce n'est pas elle ».
    ORDRE DE PRIORITÉ : un paiement qui peut régler une facture HISTORIQUE (même montant au centime, paiement le jour de la facture ou après) lui est d'abord attribué ; une facture
    numérotée n'est « déjà reçue » que si un paiement de même montant reste ensuite libre.
    -> dict(a_encaisser=[(facture, reste)], deja_recu=[(facture, reste, credit_id)], hors_suivi=[(facture, reste)], historiques_probables=[(credit, historique)],
            credits_restants=[credits non utilisés], credits={id: credit})."""
    libres = sorted(credits_libres, key=lambda c: (c["date"], c["id"]))
    exclusions = set(exclusions)
    hist = regles.affecter_historiques(libres, list(historiques), set(refus_historiques))
    utilises = set(hist)
    out = dict(a_encaisser=[], deja_recu=[], hors_suivi=[], historiques_probables=[(c, hist[c["id"]]) for c in libres if c["id"] in hist])
    for f in sorted(factures, key=lambda f: (f["date"], f["id"])):
        reste = du.get(f["id"], 0)
        if reste <= 0: continue
        echeance = (date.fromisoformat(f["date"]) + timedelta(days=delai)).isoformat()
        if premier_debut and echeance < premier_debut:
            out["hors_suivi"].append((f, reste)); continue
        c = next((c for c in libres if c["id"] not in utilises and c["montant"] == reste and c["date"] >= f["date"] and (f["id"], c["id"]) not in exclusions), None)
        if c is not None:
            utilises.add(c["id"]); out["deja_recu"].append((f, reste, c["id"])); continue
        out["a_encaisser"].append((f, reste))
    out["credits_restants"] = [c for c in libres if c["id"] not in utilises]
    out["credits"] = {c["id"]: c for c in libres}
    return out


def credits_libres(mouvements, liens, premier_debut=None):
    """Encaissements (montant > 0) du relevé dont une part n'est reliée à aucune facture ET qui ne sont pas déjà rangés dans un autre compte que les débiteurs.
    mouvements : [{id, date, montant_centimes, compte_classe, contrepartie?, libelle?}] ; liens : [{mouvement_id, montant_centimes}] (rapprochements actifs, factures
    numérotées ET historiques). nom = le payeur tel qu'il est écrit dans le relevé (contrepartie, sinon libellé)."""
    pris = {}
    for l in liens: pris[l["mouvement_id"]] = pris.get(l["mouvement_id"], 0) + l["montant_centimes"]
    out = []
    for m in mouvements:
        if m["montant_centimes"] <= 0: continue
        if m.get("compte_classe") not in (None, "1100"): continue          # classé ailleurs (intérêts, remboursement…) : pas un paiement de facture
        reste = m["montant_centimes"] - pris.get(m["id"], 0)
        if reste > 0: out.append(dict(id=m["id"], date=m["date"], montant=reste, nom=(m.get("contrepartie") or m.get("libelle") or "").strip()))
    return out
