"""Jeux de test FICTIFS du lot F2 (rapprochement paiements <-> factures) : une société et des clients inventés, des factures émises insérées directement dans une base de
facturation jetable, et un relevé camt.053 fictif dont chaque paiement illustre UNE règle du plan § 2.4. Aucune donnée réelle."""
import sqlite3

from app import qr_bill
from tests import fixtures_fin_annee as fx

# (id mandat, nom du mandat, client court, nom légal)
MANDATS = ((1, "Mandat A", "Client Fictif SA", "Client Fictif SA"), (2, "Mandat B", "Autre Client Fictif Sàrl", "Autre Client Fictif Sàrl"), (3, "Mandat C", "Dupont Imaginaire SA", ""))
# (id, numéro, mandat, date de facture, quantité, tarif) — montants TTC (TVA 0 : société non assujettie) en CHF :
FACTURES = (
    (1, "2026-1", 1, "2026-09-01", 2, 650),      # 1 300,00 : payée par numéro dans le message (règle 2)
    (2, "2026-2", 1, "2026-09-15", 3, 650),      # 1 950,00 : payée par référence QR (règle 1)
    (3, "2026-3", 2, "2026-09-20", 6, 800),      # 4 800,00 } même montant, même client : ambiguïté (règle 3)
    (4, "2026-4", 2, "2026-09-25", 6, 800),      # 4 800,00 }
    (5, "2026-31", 3, "2026-10-05", 3, 500),     # 1 500,00 : « 2026-31 » ne doit pas être confondu avec « 2026-3 »
    (6, "2026-6", 1, "2026-10-10", 2, 500),      # 1 000,00 : paiement partiel (400) cité par son numéro
    (7, "2026-7", 2, "2026-10-12", 4, 500),      # 2 000,00 } un seul virement de 3 000 pour les deux (groupé)
    (8, "2026-8", 2, "2026-10-14", 2, 500),      # 1 000,00 }
    (9, "2026-9", 3, "2026-10-20", 5, 400),      # 2 000,00 : jamais payée (débiteur en retard)
)


def base_facturation(chemin, avoir=True):
    """Insère mandats et factures ÉMISES (et un brouillon, qui ne doit jamais apparaître) dans une base de facturation déjà créée par init()."""
    c = sqlite3.connect(chemin)
    try:
        for pid, nom, client, legal in MANDATS: c.execute("INSERT INTO projects(id,name,client,client_legal_name,rate,vat) VALUES(?,?,?,?,650,0)", (pid, nom, client, legal))
        for iid, numero, pid, jour, qte, tarif in FACTURES:
            c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(?,?,?,?,?,?,'day',?,0,'issued',?,?)",
                      (iid, numero, pid, jour, jour, qte, tarif, jour + "T08:00:00Z", jour))
        c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status) VALUES(99,NULL,1,'2026-10-01','2026-10-31',1,'day',650,0,'draft')")
        if avoir:       # facture 9 : un avoir émis de 500,00 (à rembourser) -> solde dû 1 500,00
            c.execute("INSERT INTO credit_notes(reference,invoice_id,amount,reason,status,issued_at,qty,unit_rate,vat,treatment) VALUES('NC-2026-9-1',9,500,'geste commercial','issued','2026-10-25T08:00:00Z',1,500,0,'compensation')")
        c.commit()
    finally:
        c.close()


def qrr(numero):
    return qr_bill.qrr_reference(numero)


def ecritures():
    E = fx.ecriture
    return [
        E("2026-10-03", 130000, libelle="Paiement facture 2026-1 merci", nom="Client Fictif SA", ref_banque="F2-001"),                      # règle 2 : numéro + montant exact
        E("2026-10-04", 195000, nom="Client Fictif SA", ref=qrr("2026-2"), ref_banque="F2-002"),                                         # règle 1 : référence QR
        E("2026-10-10", 480000, libelle="Virement", nom="Autre Client Fictif Sàrl", ref_banque="F2-003"),                                # règle 3 : 2 factures de 4 800 -> à vérifier
        E("2026-10-12", 150000, libelle="Facture 2026-31", nom="Dupont Imaginaire SA", ref_banque="F2-004"),                             # règle 2 : 2026-31 (pas 2026-3)
        E("2026-10-30", 40000, libelle="Acompte facture 2026-6", nom="Client Fictif SA", ref_banque="F2-005"),                           # règle 4 : paiement partiel
        E("2026-11-02", 300000, libelle="Factures 2026-7 et 2026-8", nom="Autre Client Fictif Sàrl", ref_banque="F2-006"),               # règle 4 : groupé
        E("2026-11-03", 77700, libelle="Remboursement divers", nom="Inconnu Imaginaire SA", ref_banque="F2-007"),                        # aucune piste
        E("2026-11-04", -15000, libelle="Frais de tenue de compte fictifs", ref_banque="F2-008"),                                        # sortie : jamais rapprochée
    ]


OUVERTURE = 1000000


def camt_f2():
    return fx.camt(fx.stmt(ecritures(), OUVERTURE, "2026-10-01", "2026-11-30"))
