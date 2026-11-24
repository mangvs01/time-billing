"""Quelles factures ouvertes la prévision doit-elle encore compter comme « à encaisser » ? (lot F8, revue indépendante : double comptage.) FONCTIONS PURES : aucun fichier, aucune base, aucun réseau.

Trois cas à ne pas compter comme argent à venir :
  - la facture est « ouverte » parce qu'AUCUN rapprochement n'a encore été posé, mais un encaissement du même montant, arrivé depuis, est déjà dans le solde du relevé (il attend seulement son rapprochement) ;
  - la facture est ancienne : son échéance tombe AVANT le début du premier relevé importé ; on ne peut pas savoir si elle a été payée (très probablement oui) : ne pas la compter comme un encaissement futur ;
  - sinon : à encaisser.
Les encaissements qui restent sans facture (groupés, partiels, montant différent) sont comptés et signalés : ils peuvent encore faire double emploi, l'écran le dit.
Montants en centimes entiers, dates ISO."""
from datetime import date, timedelta


def partager(factures, du, credits_libres, premier_debut, delai):
    """factures : [{id, numero, date, ...}] ; du : {id: reste dû} ; credits_libres : [{id, date, montant}] (encaissements du relevé pas encore reliés à une facture : montant = part non reliée, > 0) ;
    premier_debut : début du premier relevé importé (None si aucun relevé : rien n'est écarté) ; delai : jours de paiement.
    -> dict(a_encaisser=[(facture, reste)], deja_recu=[(facture, reste, credit_id)], hors_suivi=[(facture, reste)], credits_restants=[credits non utilisés])."""
    libres = sorted(credits_libres, key=lambda c: (c["date"], c["id"]))
    utilises = set()
    out = dict(a_encaisser=[], deja_recu=[], hors_suivi=[])
    for f in sorted(factures, key=lambda f: (f["date"], f["id"])):
        reste = du.get(f["id"], 0)
        if reste <= 0: continue
        echeance = (date.fromisoformat(f["date"]) + timedelta(days=delai)).isoformat()
        if premier_debut and echeance < premier_debut:
            out["hors_suivi"].append((f, reste)); continue
        c = next((c for c in libres if c["id"] not in utilises and c["montant"] == reste and c["date"] >= f["date"]), None)
        if c is not None:
            utilises.add(c["id"]); out["deja_recu"].append((f, reste, c["id"])); continue
        out["a_encaisser"].append((f, reste))
    out["credits_restants"] = [c for c in libres if c["id"] not in utilises]
    return out


def credits_libres(mouvements, liens, premier_debut=None):
    """Encaissements (montant > 0) du relevé dont une part n'est reliée à aucune facture ET qui ne sont pas déjà rangés dans un autre compte que les débiteurs.
    mouvements : [{id, date, montant_centimes, compte_classe}] ; liens : [{mouvement_id, montant_centimes}] (rapprochements actifs)."""
    pris = {}
    for l in liens: pris[l["mouvement_id"]] = pris.get(l["mouvement_id"], 0) + l["montant_centimes"]
    out = []
    for m in mouvements:
        if m["montant_centimes"] <= 0: continue
        if m.get("compte_classe") not in (None, "1100"): continue          # classé ailleurs (intérêts, remboursement…) : pas un paiement de facture
        reste = m["montant_centimes"] - pris.get(m["id"], 0)
        if reste > 0: out.append(dict(id=m["id"], date=m["date"], montant=reste))
    return out
