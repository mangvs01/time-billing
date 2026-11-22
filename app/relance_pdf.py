"""PDF de relance (rappel de paiement) d'une facture émise, produit automatiquement à partir de la copie figée de la facture :
en-tête et coordonnées de l'émetteur comme sur la facture, client, numéro et date de la facture, montant dû, délai de paiement et échéance, texte de rappel courtois en
français et, si la QR-facture est active pour la facture, le bulletin de paiement. Rien n'est enregistré : le PDF est refait à chaque demande."""
from datetime import date
from decimal import Decimal

from app import invoice_service, pdf_layout as P, qr_bill, billing_rules as rules, affaires_paiements as ap, credit_service

TITLE = "RAPPEL DE PAIEMENT"


def header_of(conn, iid):
    """Copie figée de la facture émise (émetteur, adresse de facturation, montants tels qu'imprimés) ; à défaut de copie, les données courantes."""
    h = invoice_service.frozen_header(conn, iid)
    if h is None: h, _ = invoice_service.live_data(conn, iid)
    return h


def amount_due(h):
    """Montant dû : net à payer s'il y a des imputations de notes de crédit, sinon le total TTC imprimé."""
    if h.get("net_due") is not None: return Decimal(str(h["net_due"]))
    return Decimal(str(h["amounts"]["ttc"]))


def _date(h): return rules.doc_date({"invoice_date": h.get("invoice_date"), "issued_at": h.get("issued_at")})


def payment_delay(conn, iid):
    """Délai de paiement effectif (jours) : celui de la facture, sinon celui de son mandat, sinon 30 jours par défaut (BILL-AP-DELAI-30)."""
    r = conn.execute("SELECT y.payment_days a, p.payment_days b FROM invoices i JOIN projects p ON p.id=i.project_id LEFT JOIN invoice_payments y ON y.invoice_id=i.id WHERE i.id=?", (iid,)).fetchone()
    return ap.effective_delay(r["a"], r["b"]) if r else ap.DELAI_DEFAUT


def due_lines(h, today):
    """Les lignes de la fiche (libellé, valeur). Aucun nombre de jours de retard : seulement le délai accordé et l'échéance."""
    d = _date(h); due = ap.due_date(d, h.get("payment_days"))
    rows = [("Facture N° :", str(h.get("number") or "")), ("Date de la facture :", P.dmy(d) if d else ""), ("Montant dû :", P.money(amount_due(h)))]
    if h.get("po"): rows.append(("PO :", h["po"]))
    rows.append(("Délai de paiement :", f"{h['payment_days']} jours"))
    if due: rows.append(("Échéance :", P.dmy(due.isoformat())))
    rows.append(("Date du rappel :", today.strftime("%d.%m.%Y")))
    return rows


def body_paragraphs(h, today):
    """Texte de rappel courtois (vouvoiement). Le délai de paiement est dépassé ; le nombre de jours de retard n'est jamais écrit."""
    num, amount = h.get("number"), P.money(amount_due(h))
    return [
        f"Objet : rappel de paiement — facture N° {num}",
        "Madame, Monsieur,",
        f"Sauf erreur de notre part, le délai de paiement de la facture N° {num} du {P.dmy(_date(h))}, d'un montant de {amount}, est dépassé "
        "et nous n'avons pas enregistré son règlement.",
        "Nous vous remercions de bien vouloir y procéder dans les meilleurs délais, en indiquant le numéro de la facture comme référence. "
        "Si votre paiement a été effectué entre-temps, nous vous prions de ne pas tenir compte de ce rappel et de nous en excuser.",
        "Pour toute question ou si cette facture appelle une remarque de votre part, nous restons volontiers à votre disposition.",
        "Avec nos meilleures salutations,",
    ]


def render(conn, iid, today):
    """Octets du PDF de relance de la facture émise `iid`. Lève ValueError si la facture n'est pas émise."""
    row = conn.execute("SELECT status FROM invoices WHERE id=?", (iid,)).fetchone()
    if not row or row["status"] != "issued": raise ValueError("seule une facture émise peut être relancée")
    paid = conn.execute("SELECT paid FROM invoice_payments WHERE invoice_id=?", (iid,)).fetchone()      # BILL-AP-RELECTURE (R1) : lien gardé d'une page restée ouverte
    if paid and paid["paid"]: raise ValueError("cette facture est marquée payée : pas de relance (la corriger sur la page « Paiements des factures » si elle ne l'est pas)")
    delay = payment_delay(conn, iid)
    h = dict(header_of(conn, iid), payment_days=delay)
    if not ap.is_overdue_for_reminder(_date(h), today, delay): raise ValueError("le délai de paiement de cette facture n'est pas encore dépassé : pas de relance")
    # BILL-AP-RELECTURE (R6) : le net à payer figé à l'émission ignore les notes de crédit imputées ENSUITE ; on réclame ce qui reste dû maintenant (comme la page « Paiements »)
    offs = credit_service.active_offsets_on(conn, iid)
    due = Decimal(str(h["amounts"]["ttc"])) - sum((credit_service.dec(o["amount"]) for o in offs), Decimal("0"))
    if due <= 0: raise ValueError("il ne reste rien à payer sur cette facture (notes de crédit imputées) : pas de relance")
    h["net_due"] = str(due)
    if offs: h["offsets"] = [{"op_id": o["id"], "reference": o["reference"], "amount": str(credit_service.dec(o["amount"]))} for o in offs]      # le bulletin QR réclame ce même montant
    s = h["issuer"]
    d = P.Doc(placeholders=False)
    P._logo(d, s.get("logo_png_b64"))
    d.text(554.3, 74.5, TITLE, size=18, align="right")
    d.block(50.3, 185.4, [(s.get("issuer_name"), None), (s.get("issuer_address"), None)], P.ISSUER_WIDTH, P.BLOCK_BOTTOM)
    d.text(390.7, 171.4, "Adresse de facturation :")      # au-dessus de l'adresse, même abscisse (BILL-AP-FIXES 6)
    d.block(390.7, 185.4, [(h.get("billing_contact"), None), (h.get("billing_address"), None)] + [(x, None) for x in P.legal_identity_lines(h)], P.BILLING_WIDTH, P.BLOCK_BOTTOM)
    top = 300.0
    rows = due_lines(h, today)
    for label, value in rows:
        d.text(50.3, top, label); d.text(230, top, value); top += 14
    top += 14
    for para in body_paragraphs(h, today):
        for part in d.wrap(para, 500, 9):
            d.text(50.3, top, part, size=9); top += 12.5
        top += 5
    top = max(top + 10, 640)      # coordonnées de paiement, comme au pied de la facture
    for label, key in (("Titulaire: ", "account_holder"), ("IBAN: ", "iban"), ("BIC: ", "bic")):
        if s.get(key): d.text(50.3, top, label + s[key]); top += 14
    foot = []
    if s.get("issuer_rc"): foot.append(f"N° registre commerce: {s['issuer_rc']}")
    if s.get("issuer_vat_number"): foot.append(f"N° TVA: {s['issuer_vat_number']}")
    if s.get("iban"): foot.append(f"IBAN: {s['iban']}")
    d.text(P.W / 2, 816.4, "   ".join(foot), size=7.5, color=P.GREY, align="center")
    if h.get("qr_bill") and qr_bill.wanted(h): qr_bill.page_for_header(d.c, h, issued=True)
    return d.finish()
