"""Jeux de test FICTIFS du lot F4 (grand livre prévisionnel). S'appuie sur les factures de F2 (neuf factures émises + un brouillon + un avoir) et le relevé de F3 ; ajoute un bon de
commande (carnet), des heures non facturées (travaux en cours) et un relevé de trois mois de loyer/abonnements pour les récurrences. Aucune donnée réelle.
Vérité calculée À LA MAIN (en francs) pour la date du jour 2026-11-18 :
  factures 2026 (TTC = HT, TVA 0) : 1300 + 1950 + 4800 + 4800 + 1500 + 1000 + 2000 + 1000 + 2000 = 20 350 ; avoir 500 -> produits 19 850
  mouvements F3 classés par règle : loyer 1800, télécom 89, frais bancaires 25, assurance 150, AVS 90 ; intérêts créanciers +10 ; le reste = compte d'attente
  résultat RÉEL = 19 850 + 10 − (1800 + 89 + 25 + 150 + 90) = 17 706
  carnet : mandat A, 20 jours commandés − 7 facturés = 13 j × 650 = 8 450 ; réparti sur nov., déc., janv. = 2 816,67 + 2 816,67 + 2 816,66 -> 5 633,34 avant le 31.12
  travaux en cours : mandat A 2 j non facturés, mais le carnet en facture 8,67 j avant le 31.12 -> 0 ; mandat C : 10 j saisis − 8 facturés + 1 j crédité par l'avoir fictif de F2 = 3 j = 24 h × 90 = 2 160 au coût ;
  valeur de vente (2 + 3) j × 650 = 3 250 (information seulement)
  échéance saisie : assurance 150 / mois dès le 15.11 -> 2 écritures (300)
  résultat PRÉVU = 5 633,34 + 2 160 − 300 = 7 493,34 ; total 25 199,34 ; charges réelles 2 144 (= 2 154 − 10 d'intérêts créanciers de la classe 6)"""
import sqlite3

from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3

AUJOURDHUI = "2026-11-18"
OUVERTURE_BANQUE = 5000000          # = solde d'ouverture du relevé F3 (1er octobre) : aucun mouvement de janvier à septembre
OUVERTURE = {"1020": OUVERTURE_BANQUE, "2800": 2000000, "2970": 3000000}      # actif 50 000 = capital 20 000 + report 30 000


def base_f4(chemin):
    """À appeler APRÈS tests.fixtures_fin_annee_f2.base_facturation : bon de commande du mandat A et heures saisies."""
    c = sqlite3.connect(chemin)
    try:
        c.execute("UPDATE projects SET ordered_days=20, start_date='2026-10-01', duration_months=4 WHERE id=1")
        for pid, heures in ((1, 72), (3, 80)):
            c.execute("INSERT INTO entries(work_date,project_id,hours,description) VALUES('2026-10-20',?,?,'travail fictif')", (pid, heures))
        c.commit()
    finally:
        c.close()


def ecritures_recurrentes():
    E = fx.ecriture
    return [E("2026-08-05", -8900, libelle="Abonnement mobile fictif", nom="Swisscom (Suisse) SA", ref_banque="F4-01"),
            E("2026-09-05", -8900, libelle="Abonnement mobile fictif", nom="Swisscom (Suisse) SA", ref_banque="F4-02"),
            E("2026-10-05", -8900, libelle="Abonnement mobile fictif", nom="Swisscom (Suisse) SA", ref_banque="F4-03")]


def camt_recurrent():
    return fx.camt(fx.stmt(ecritures_recurrentes(), 1000000, "2026-08-01", "2026-10-31"))
