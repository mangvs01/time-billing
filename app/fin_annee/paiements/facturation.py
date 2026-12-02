"""Lecture SEULE de la base de facturation pour le rapprochement (lot F2). C'est le seul fichier du module qui ouvre cette base : en mode « mode=ro » (SQLite refuse toute
écriture) et PRAGMA query_only. Les montants viennent des mêmes fonctions que le PDF (billing_rules.invoice_amounts, credit_service.credited_on) : la facture vue ici est
identique au centime à celle du PDF. Aucune écriture, aucun réseau.

Une facture n'entre ici que si elle est ÉMISE et porte un numéro (un brouillon n'est pas une créance). Les factures historiques (importées d'un ancien tableau, sans PDF
ni numéro de l'application) sont lues à part (historiques()) : elles ne sont jamais des créances, seulement des factures qu'un paiement peut régler (BILL-RAPPROCHER-HISTORIQUE)."""
import sqlite3
from datetime import date as _date
from decimal import Decimal

from app import billing_rules as rules
from app import credit_service as credits



def _uri(chemin):
    """Chemin protégé pour une URI SQLite « file: » : %, ? et # ne doivent pas être pris pour de la syntaxe (le module urllib est interdit ici : aucun import réseau)."""
    return chemin.replace("%", "%25").replace("?", "%3f").replace("#", "%23")

def centimes(d):
    """Decimal (CHF, 2 décimales) -> centimes entiers, sans flottant."""
    return int((Decimal(d) * 100).to_integral_value())


def delai_paiement(billing_path):
    """Délai de paiement (jours) réglé dans l'application (réglage « cal_paiement_jours », 30 par défaut) ; valeur invalide -> 30."""
    c = _ouvrir(billing_path)
    try:
        r = c.execute("SELECT value FROM settings WHERE key='cal_paiement_jours'").fetchone()
    except sqlite3.Error:
        r = None
    finally:
        c.close()
    try:
        n = int((r["value"] if r else "") or 30)
    except (TypeError, ValueError):
        n = 30
    return n if 1 <= n <= 365 else 30


def _ouvrir(chemin):
    c = sqlite3.connect("file:%s?mode=ro" % _uri(chemin), uri=True, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA query_only=ON")
    return c


def factures(billing_path):
    """Factures émises et numérotées, de la plus ancienne à la plus récente :
    {id, numero, date, client, noms (noms du client à comparer), ttc, avoirs, compensations, du} — montants en centimes.
    du = TTC − avoirs émis non annulés − compensations imputées : ce que le client doit encore verser avant tout paiement (jamais négatif)."""
    c = _ouvrir(billing_path)
    try:
        par_facture = rules.invoice_lines_by_id(c)
        out = []
        for i in c.execute("""SELECT i.*, p.name AS projet, p.client AS p_client, p.client_legal_name AS p_legal FROM invoices i JOIN projects p ON p.id=i.project_id
                              WHERE i.status='issued' AND i.number IS NOT NULL AND TRIM(i.number)<>'' ORDER BY COALESCE(i.invoice_date, substr(i.issued_at,1,10)), i.id"""):
            a = rules.invoice_amounts(i, par_facture.get(i["id"], []))
            ttc = centimes(a["ttc"])
            avoirs = centimes(credits.credited_on(c, i["id"], statuses=("issued",))["ttc"])
            comp = centimes(credits.offsets_total_on(c, i["id"]))
            noms = [n.strip() for n in (i["p_legal"], i["p_client"], i["bill_label"] if "bill_label" in i.keys() else "") if n and n.strip()]
            out.append(dict(id=i["id"], numero=i["number"].strip(), date=rules.doc_date(i), client=(noms[0] if noms else i["projet"]), noms=tuple(dict.fromkeys(noms)), projet=i["projet"] or "",
                            ttc=ttc, avoirs=avoirs, compensations=comp, du=max(0, ttc - avoirs - comp)))
        return out
    finally:
        c.close()


def historiques(billing_path):
    """BILL-RAPPROCHER-HISTORIQUE — factures historiques VALIDÉES, datées et chiffrées (exactement celles que le grand livre compte en produit), de la plus ancienne à la plus
    récente : [{id, date, montant, mandat, ref}] — montant en centimes, TTC = HT (une facture historique ne porte pas de TVA : société non assujettie). Pas de numéro de
    l'application : on ne l'invente pas (ref = référence lue dans l'ancien tableau, souvent vide). Table absente (base ancienne) : []."""
    c = _ouvrir(billing_path)
    try:
        try:
            rows = c.execute("""SELECT h.id, h.invoice_date, h.invoice_ref, h.amount_ht, p.name AS projet FROM historical_invoices h JOIN projects p ON p.id=h.project_id
                                WHERE h.status='validated' AND h.invoice_date IS NOT NULL AND h.amount_ht IS NOT NULL ORDER BY h.invoice_date, h.id""").fetchall()
        except sqlite3.Error:
            return []
        out = []
        for h in rows:
            montant = centimes(rules.amounts(1, h["amount_ht"], 0)["ht"]); jour = str(h["invoice_date"])[:10]
            try: _date.fromisoformat(jour)
            except ValueError: continue                      # date illisible : rien à comparer (le grand livre la garde telle quelle)
            if montant > 0: out.append(dict(id=h["id"], date=jour, montant=montant, mandat=(h["projet"] or "").strip(), ref=(h["invoice_ref"] or "").strip()))
        return out
    finally:
        c.close()


# ----------------------------------------------------------------------------------------------------------------------------------- lot F4 : grand livre (lecture seule aussi)
def ecritures_factures(billing_path):
    """Matière des écritures de produits, en centimes : {factures: [{id, numero, date, ht, tva, ttc, remise}], avoirs: [{date, ht, tva, ttc, facture, reference}], historiques: [{date, ht, ref}]}.
    Mêmes fonctions de calcul que le PDF. Factures émises et numérotées seulement ; avoirs émis non annulés ; factures historiques VALIDÉES, datées et chiffrées."""
    c = _ouvrir(billing_path)
    try:
        par_facture = rules.invoice_lines_by_id(c)
        factures, numeros = [], {}
        for i in c.execute("SELECT * FROM invoices WHERE status='issued' AND number IS NOT NULL AND TRIM(number)<>'' ORDER BY COALESCE(invoice_date, substr(issued_at,1,10)), id"):
            a = rules.invoice_amounts(i, par_facture.get(i["id"], []))
            ttc, tva = centimes(a["ttc"]), centimes(a["tva"])
            # BILLING-AUTRES-NEGATIF: remise = the rebate (negative « AUTRES ») of the invoice, in positive centimes (0 without): ht stays the net HT after it
            factures.append(dict(id=i["id"], numero=i["number"].strip(), date=rules.doc_date(i), ht=ttc - tva, tva=tva, ttc=ttc, remise=-centimes(rules.rebate(a["other"]))))
            numeros[i["id"]] = i["number"].strip()
        avoirs = []
        for cn in c.execute("""SELECT * FROM credit_notes WHERE status='issued' AND id NOT IN (SELECT credit_note_id FROM credit_note_cancellations) ORDER BY COALESCE(issued_at,''), id"""):
            a = credits.credit_amounts(cn)
            ttc, tva = centimes(a["ttc"]), centimes(a["tva"])
            avoirs.append(dict(date=rules.doc_date(cn), ht=ttc - tva, tva=tva, ttc=ttc, facture=numeros.get(cn["invoice_id"], ""), reference=(cn["reference"] if "reference" in cn.keys() and cn["reference"] else "")))
        hist = []
        try:
            for h in c.execute("SELECT invoice_date, invoice_ref, amount_ht FROM historical_invoices WHERE status='validated' AND invoice_date IS NOT NULL AND amount_ht IS NOT NULL ORDER BY invoice_date, id"):
                hist.append(dict(date=h["invoice_date"], ht=centimes(rules.amounts(1, h["amount_ht"], 0)["ht"]), ref=(h["invoice_ref"] or "").strip()))
        except sqlite3.Error:
            hist = []
        return dict(factures=factures, avoirs=avoirs, historiques=hist)
    finally:
        c.close()


def travaux_en_cours(billing_path):
    """Heures pas encore facturées par mandat : [{projet, jours, heures, heures_par_jour, taux}] (taux = tarif journalier en centimes ; heures = jours × heures par jour).
    jours = consommé − facturé − offert (billing_rules.contract) ; les mandats sans solde positif sont omis. Un brouillon n'est pas une facture : ses heures restent à facturer."""
    c = _ouvrir(billing_path)
    try:
        out = []
        for p in c.execute("SELECT * FROM projects ORDER BY name"):
            pos = rules.contract(c, p)
            jours = Decimal(str(pos["unbilled_days"]))
            if jours <= Decimal("0.00001"): continue
            hpj = Decimal(str(p["day_hours"] or 8))
            out.append(dict(projet=p["name"], jours=jours, heures=jours * hpj, heures_par_jour=hpj, taux=centimes(Decimal(str(p["rate"] or 0)))))
        return out
    finally:
        c.close()


def carnet_commandes(billing_path, aujourd_hui, annee):
    """Carnet de commandes (app.forecast : solde de bon de commande réparti sur les mois restants, HT) pour l'année : {mois: [{mois 'AAAA-MM', projet, montant}], echus: [{projet, montant}],
    sans_date: [projet]} — montants en centimes."""
    from datetime import date as _date
    from app import forecast
    c = _ouvrir(billing_path)
    try:
        f = forecast.build(c, _date.fromisoformat(aujourd_hui))
    finally:
        c.close()
    lignes = []
    for y in f["years"]:
        if y["year"] != str(annee): continue
        for mois in y["months"]:
            for nom, montant in mois["detail"]: lignes.append(dict(mois=mois["month"], projet=nom, montant=centimes(montant)))
    echus = [dict(projet=e["project"], montant=centimes(e["balance"])) for e in f["expired"]]
    return dict(lignes=lignes, echus=echus, sans_date=list(f["undated"]))
