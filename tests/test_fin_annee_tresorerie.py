"""BFA-F6 : trésorerie et calendrier — prévision sur cas FICTIFS calculés à la main (normal et prudent, marge, point bas), réel / prévu, échéances fiscales saisies, intégration au calendrier
EXISTANT (lecture seule, drapeau éteint = rien ne change), écran, journal sans donnée, aucun réseau. Données SYNTHÉTIQUES, bases jetables.
Les valeurs attendues sont écrites à la main (commentaires), jamais calculées avec la fonction testée.  Run:  python -m unittest tests.test_fin_annee_tresorerie

Scénario (mêmes fixtures que F4/F5, date du jour 2026-11-18, délai de paiement 30 jours, dernier relevé au 31.10 : solde 38 724,00) :
  factures ouvertes : 1 300 + 1 950 + 4 800 + 4 800 + 1 500 + 1 000 + 2 000 + 1 000 + 1 500 (la dernière : 2 000 − avoir 500) = 19 850,00 − 1 500 (F8 : la facture 2026-31 est déjà payée au relevé, pas rapprochée : non comptée une seconde fois) = 18 350,00, toutes échues avant le 19.11 -> encaissées dès le 01.11 (lendemain du relevé) ou à leur échéance ;
  carnet (mandat A) : 8 450 réparti sur nov., déc., janv. = 2 816,67 chacun, facturé fin de mois, encaissé 30 jours après (30.12, 30.01) ; le mois de nov. s'encaisse le 30.12 ;
  assurance saisie : 150,00 le 15 de chaque mois dès le 15.11 ; charges fixes mensuelles = 150,00 ; marge = 3 × 150,00 = 450,00 ; horizon 3 mois : jusqu'au 28.02.2027.
  NORMAL : fin nov. 38 724 + 18 350 − 150 = 56 924,00 ; fin déc. + 2 816,67 − 150 = 61 090,67 ; fin janv. + 2 816,67 − 150 = 63 757,34 ; fin fév. − 150 = 63 607,34 ; point bas = 38 724,00 (le 31.10).
  PRUDENT (encaissements +30 jours, carnet 50 %, charges +10 %) : assurance 165,00 ; fin nov. 38 724 − 165 = 38 559,00 (point bas, le 15.11) ; déc. + 19 850 − 165 = 58 244,00 ;
  janv. + 1 408,34 (50 % de 2 816,67, arrondi) − 165 = 59 487,34 ; fév. − 165 = 59 322,34."""
import datetime, hashlib, html, io, os, re, shutil, socket, sqlite3, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-f6-boot.db"))
import app.app as m
from app.fin_annee import journal, schema
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.grandlivre import service as gl
from app.fin_annee.impot import service as imp
from app.fin_annee.importation import service as releves
from app.fin_annee.tresorerie import calendrier as tcal, graphique, prevision as pv, service as ts
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
from tests import test_fin_annee_grandlivre as t4
from tests.fixtures_fin_annee_impot_taux import SansBareme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANNEE = 2026
AUJ = "2026-11-18"


def chf(n): return int(round(n * 100))
def chiffres(t): return re.sub(r"[’'   ]", "", t).replace(",", ".")
def lire(chemin):
    with open(chemin, encoding="utf-8") as f: return f.read()
def F(date, montant, cat, lib="x"): return dict(date=date, montant=montant, categorie=cat, libelle=lib)


# ------------------------------------------------------------------------------------------------------------------------------------------ calcul pur
class Pur(unittest.TestCase):
    def test_courbe_a_la_main_les_sorties_d_un_jour_passent_avant_les_entrees(self):
        # solde 1 000,00 au 10.01 ; le 15.01 : +500 et −300 ; le 05.02 : −900 ; le 10.03 : +400
        flux = [F("2026-01-15", 50000, "facture"), F("2026-01-15", -30000, "charge"), F("2026-02-05", -90000, "sortie"), F("2026-03-10", 40000, "entree")]
        p = pv.projeter(100000, "2026-01-10", "2026-03-31", flux)
        self.assertEqual([x["mois"] for x in p["mois"]], ["2026-01", "2026-02", "2026-03"])
        self.assertEqual([(x["entrees"], x["sorties"], x["solde_fin"], x["plus_bas"]) for x in p["mois"]], [(50000, 30000, 120000, 70000), (0, 90000, 30000, 30000), (40000, 0, 70000, 30000)])
        self.assertEqual(p["mois"][0]["jour_plus_bas"], "2026-01-15"); self.assertEqual(p["mois"][2]["jour_plus_bas"], "2026-03-01")         # le solde reporté du mois compte aussi
        self.assertEqual((p["bas"], p["solde_fin"]), (dict(date="2026-02-05", solde=30000), 70000))

    def test_le_depart_est_un_fin_de_mois_pas_de_mois_vide(self):
        p = pv.projeter(500, "2026-10-31", "2026-12-31", [F("2026-11-05", -100, "charge")])
        self.assertEqual([x["mois"] for x in p["mois"]], ["2026-11", "2026-12"]); self.assertEqual([x["solde_fin"] for x in p["mois"]], [400, 400])

    def test_flux_avant_le_depart_ou_apres_l_horizon_ignores_et_le_depart_lui_meme_aussi(self):
        flux = [F("2026-01-10", -999, "charge"), F("2026-01-09", 999, "facture"), F("2026-04-01", -999, "charge"), F("2026-02-01", -100, "charge")]
        p = pv.projeter(1000, "2026-01-10", "2026-03-31", flux); self.assertEqual((p["solde_fin"], len(p["flux"])), (900, 1))

    def test_un_mois_sans_mouvement_garde_le_solde_precedent(self):
        p = pv.projeter(1000, "2026-01-10", "2026-04-30", [F("2026-01-20", -100, "charge")]); self.assertEqual([x["solde_fin"] for x in p["mois"]], [900, 900, 900, 900])
        self.assertEqual([x["plus_bas"] for x in p["mois"]], [900, 900, 900, 900])

    def test_scenario_prudent_a_la_main(self):
        flux = [F("2026-11-01", 100000, "facture"), F("2026-11-20", 200001, "carnet"), F("2026-11-15", -15000, "charge"), F("2026-11-16", -20000, "sortie"), F("2026-11-25", -300000, "impot"), F("2026-11-26", 7000, "entree")]
        copie = [dict(f) for f in flux]; pr = pv.prudent(flux, 30, 50, 10); self.assertEqual(flux, copie)          # les flux d'origine ne sont jamais modifiés
        par = {(f["categorie"]): f for f in pr}
        self.assertEqual((par["facture"]["date"], par["facture"]["montant"]), ("2026-12-01", 100000))                  # +30 jours
        self.assertEqual((par["carnet"]["date"], par["carnet"]["montant"]), ("2026-12-20", 100001))                    # 50 % de 2 000,01 = 1 000,005 -> arrondi au centime supérieur
        self.assertEqual(par["charge"]["montant"], -16500); self.assertEqual(par["sortie"]["montant"], -22000)         # +10 %
        self.assertEqual((par["impot"]["date"], par["impot"]["montant"]), ("2026-11-25", -300000))                     # un impôt n'est ni majoré ni retardé
        self.assertEqual((par["entree"]["date"], par["entree"]["montant"]), ("2026-12-26", 7000))

    def test_carnet_a_zero_pour_cent_disparait(self):
        self.assertEqual(pv.prudent([F("2026-11-20", 5000, "carnet")], 0, 0, 0), [])

    def test_un_encaissement_retarde_hors_horizon_n_est_plus_compte(self):
        flux = [F("2026-03-20", 100000, "facture")]
        n = pv.prevoir(0, "2026-01-10", "2026-03-31", flux, 30, 50, 10, 0); self.assertEqual((n["normal"]["solde_fin"], n["prudent"]["solde_fin"]), (100000, 0))

    def test_niveaux_aux_limites(self):
        self.assertEqual([pv.niveau(b, 45000) for b in (45000, 44999, 0, -1)], ["ok", "sous_marge", "sous_marge", "negatif"]); self.assertEqual(pv.niveau(0, 0), "ok")

    def test_point_bas_negatif_signale(self):
        r = pv.prevoir(10000, "2026-01-10", "2026-03-31", [F("2026-02-01", -30000, "impot"), F("2026-03-01", 50000, "facture")], 30, 50, 10, 45000)
        self.assertEqual((r["normal"]["bas"], r["normal"]["niveau"]), (dict(date="2026-02-01", solde=-20000), "negatif"))
        self.assertEqual(r["prudent"]["niveau"], "negatif")                                                           # le prudent retarde l'encaissement du 01.03 au 31.03 : toujours dans l'horizon, mais le bas reste le 01.02

    def test_equivalent_mensuel(self):
        self.assertEqual([pv.equivalent_mensuel(x, p) for x, p in ((9000, "mensuelle"), (30000, "trimestrielle"), (120000, "annuelle"), (1200, "hebdomadaire"), (5000, "unique"), (5000, "inconnue"))], [9000, 10000, 10000, 5200, 0, 0])

    def test_fins_de_mois_et_horizon(self):
        self.assertEqual(pv.horizon_fin("2026-11-18", 3), "2027-02-28"); self.assertEqual(pv.horizon_fin("2026-11-18", 6), "2027-05-31"); self.assertEqual(pv.horizon_fin("2027-11-30", 3), "2028-02-29")
        self.assertEqual(pv.fin_de_mois("2024-02-10"), "2024-02-29"); self.assertEqual(pv.ajouter_mois("2026-12-31", -1), "2026-11-30")

    def test_solde_passe(self):
        # relevé : clôture 9 733,00 au 31.10 ; mouvements après le 30.09 : −89 le 05.10 -> solde au 30.09 = 9 822,00
        self.assertEqual(pv.solde_a("2026-09-30", 973300, "2026-10-31", [("2026-08-05", -8900), ("2026-09-05", -8900), ("2026-10-05", -8900)]), 982200)

    def test_courbe_svg_sans_texte_libre_ni_script(self):
        s = str(graphique.svg([("2026-10-01", 100)], [("2026-10-31", 200), ("2026-11-30", 50)], [("2026-10-31", 200), ("2026-11-30", -20)], 30, "2026-12-31", 'Titre <b>"x"</b>'))
        self.assertNotIn("<b>", s); self.assertNotIn("<script", s); self.assertIn("&lt;b&gt;", s); self.assertNotRegex(s, r"https?://|<text")
        for ident in ("ligneReelle", "ligneNormale", "lignePrudente", "ligneMarge"): self.assertIn(ident, s)


# ------------------------------------------------------------------------------------------------------------------------------------------ réglages, échéances, schéma
class Saisies(t4.Base):
    def setUp(self): super().setUp(); schema.migrate(self.fin); cs.initialiser(self.fin)

    def test_reglages_par_defaut_puis_enregistres_avec_refus(self):
        self.assertEqual(ts.reglages(self.fin), dict(tres_horizon=3, tres_marge_mois=3, tres_prudent_retard=30, tres_prudent_charges=10, tres_prudent_carnet=50))
        self.assertEqual(ts.regler(self.fin, "tres_horizon", "6"), "ok"); self.assertEqual(ts.reglages(self.fin)["tres_horizon"], 6)
        for cle, v in (("tres_horizon", "2"), ("tres_horizon", "7"), ("tres_horizon", "abc"), ("tres_horizon", "-3"), ("tres_prudent_charges", "101"), ("tres_prudent_retard", "181"), ("tres_marge_mois", ""), ("tres_marge_mois", "1.5")):
            self.assertEqual(ts.regler(self.fin, cle, v), "valeur_invalide", (cle, v))
        self.assertEqual(ts.regler(self.fin, "inconnu", "3"), "cle_inconnue"); self.assertEqual(ts.reglages(self.fin)["tres_horizon"], 6)

    def test_reglage_corrompu_retombe_sur_le_defaut(self):
        c = sqlite3.connect(self.fin); c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES('tres_horizon','99')"); c.commit(); c.close(); self.assertEqual(ts.reglages(self.fin)["tres_horizon"], 3)

    def test_echeances_fiscales_validation(self):
        A = lambda *a, **k: ts.ajouter_echeance_fiscale(self.fin, *a, **k)
        self.assertEqual(A("acompte", 2026, "2026-12-15", chf(3000), "Acompte 1"), "ok"); self.assertEqual(A("solde", 2026, "2027-03-31", None, ""), "ok"); self.assertEqual(A("declaration", 2026, "2027-06-30", chf(99), ""), "ok")
        self.assertEqual(A("pilier3a", 2026, "2026-12-31", chf(7000), ""), "ok")
        e = {x["genre"]: x for x in ts.echeances_fiscales(self.fin)}
        self.assertEqual((e["acompte"]["sur_compte"], e["solde"]["sur_compte"], e["pilier3a"]["sur_compte"], e["declaration"]["sur_compte"]), (1, 1, 0, 0))          # valeurs par défaut
        self.assertIsNone(e["declaration"]["montant"]); self.assertIsNone(e["solde"]["montant"]); self.assertEqual(e["solde"]["libelle"], "Solde de l'impôt d'un exercice")
        for args, attendu in ((("inconnu", 2026, "2026-12-15", 100, ""), "genre_invalide"), (("acompte", 1999, "2026-12-15", 100, ""), "annee_invalide"), (("acompte", "2026", "2026-12-15", 100, ""), "annee_invalide"),
                              (("acompte", 2026, "15.12.2026", 100, ""), "date_invalide"), (("acompte", 2026, "2026-02-30", 100, ""), "date_invalide"), (("acompte", 2026, "2026-12-15", None, ""), "montant_invalide"),
                              (("acompte", 2026, "2026-12-15", 0, ""), "montant_invalide"), (("acompte", 2026, "2026-12-15", -5, ""), "montant_invalide"), (("pilier3a", 2026, "2026-12-15", None, ""), "montant_invalide"),
                              (("acompte", 2026, "2026-12-15", 10.5, ""), "montant_invalide"), (("acompte", 2026, "2026-12-15", 100, "x" * 81), "libelle_invalide")):
            self.assertEqual(A(*args), attendu, args)
        self.assertEqual(len(ts.echeances_fiscales(self.fin)), 4)
        self.assertTrue(ts.supprimer_echeance_fiscale(self.fin, e["acompte"]["id"])); self.assertFalse(ts.supprimer_echeance_fiscale(self.fin, e["acompte"]["id"])); self.assertEqual(len(ts.echeances_fiscales(self.fin)), 3)

    def test_le_schema_refuse_aussi_une_ligne_incoherente(self):
        c = sqlite3.connect(self.fin)
        for q in ("INSERT INTO fin_tresor_echeance(genre,annee,date,montant,libelle,sur_compte,cree_le) VALUES('declaration',2026,'2027-06-30',100,'x',0,'2026-11-18T00:00:00Z')",
                  "INSERT INTO fin_tresor_echeance(genre,annee,date,montant,libelle,sur_compte,cree_le) VALUES('declaration',2026,'2027-06-30',NULL,'x',1,'2026-11-18T00:00:00Z')",
                  "INSERT INTO fin_tresor_echeance(genre,annee,date,montant,libelle,sur_compte,cree_le) VALUES('acompte',2026,'2027-06-30',NULL,'x',1,'2026-11-18T00:00:00Z')",
                  "INSERT INTO fin_tresor_echeance(genre,annee,date,montant,libelle,sur_compte,cree_le) VALUES('tva',2026,'2027-06-30',100,'x',1,'2026-11-18T00:00:00Z')"):
            with self.assertRaises(sqlite3.IntegrityError): c.execute(q)
        c.close()

    def test_migration_additive_depuis_la_version_6_et_retour_arriere(self):
        os.remove(self.fin)
        c = sqlite3.connect(self.fin)
        for v, stmts in schema.MIGRATIONS[:6]:
            for s in stmts: c.execute(s)
            c.execute("INSERT INTO fin_meta(key,value) VALUES('schema_version',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (v,))
        c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES('cout_horaire','9000')"); c.commit(); c.close()
        self.assertEqual(schema.version(self.fin), 6); self.assertEqual(schema.migrate(self.fin), schema.VERSION); self.assertIn("fin_tresor_echeance", schema.tables(self.fin))
        self.assertEqual(self.sql("SELECT valeur FROM fin_reglage WHERE cle='cout_horaire'"), [("9000",)]); self.assertEqual(schema.migrate(self.fin), schema.VERSION)
        schema.rollback(self.fin); self.assertEqual(schema.tables(self.fin), []); self.assertEqual(schema.migrate(self.fin), schema.VERSION)


# ------------------------------------------------------------------------------------------------------------------------------------------ le scénario complet
class Scenario(SansBareme, t4.Base):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    def setUp(self):
        super().setUp(); self.prepare(); gl.regler_cout_horaire(self.fin, chf(90))
        gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")

    def t(self, **kw): return ts.construire(self.fin, self.db, AUJ, **kw)
    def mois(self, s): return {x["mois"]: x for x in s["mois"]}

    def test_depart_marge_et_horizon(self):
        t = self.t(); self.assertTrue(t["calculable"]); self.assertEqual((t["depart"], t["solde_depart"], t["fin"], t["horizon"]), ("2026-10-31", chf(38724), "2027-02-28", 3))
        self.assertEqual((t["charges_fixes"], t["marge"]), (chf(150), chf(450)))

    def test_scenario_normal_a_la_main(self):
        n = self.t()["prevision"]["normal"]; mo = self.mois(n)
        self.assertEqual([x["mois"] for x in n["mois"]], ["2026-11", "2026-12", "2027-01", "2027-02"])
        self.assertEqual([mo[k]["solde_fin"] for k in sorted(mo)], [chf(56924), chf(59590.67), chf(62257.34), chf(62107.34)])
        self.assertEqual((mo["2026-11"]["entrees"], mo["2026-11"]["sorties"]), (chf(18350), chf(150))); self.assertEqual((mo["2026-12"]["entrees"], mo["2027-02"]["entrees"]), (chf(2816.67), 0))
        self.assertEqual((n["bas"], n["niveau"], n["solde_fin"]), (dict(date="2026-10-31", solde=chf(38724)), "ok", chf(62107.34)))

    def test_scenario_prudent_a_la_main(self):
        p = self.t()["prevision"]["prudent"]; mo = self.mois(p)
        self.assertEqual([mo[k]["solde_fin"] for k in sorted(mo)], [chf(38559), chf(56744), chf(57987.34), chf(57822.34)])
        self.assertEqual((p["bas"], p["niveau"]), (dict(date="2026-11-15", solde=chf(38559)), "ok")); self.assertEqual((mo["2026-11"]["entrees"], mo["2026-11"]["sorties"]), (0, chf(165)))
        self.assertEqual(mo["2027-01"]["entrees"], chf(1408.34))

    def test_le_prudent_n_est_jamais_au_dessus_du_normal_ici(self):
        pr = self.t()["prevision"]; self.assertLessEqual(pr["prudent"]["bas"]["solde"], pr["normal"]["bas"]["solde"]); self.assertLess(pr["prudent"]["solde_fin"], pr["normal"]["solde_fin"])

    def test_les_reglages_changent_le_scenario_prudent_pas_le_normal(self):
        avant = self.t()["prevision"]["normal"]["solde_fin"]
        for cle, v in (("tres_prudent_retard", "0"), ("tres_prudent_charges", "0"), ("tres_prudent_carnet", "100")): self.assertEqual(ts.regler(self.fin, cle, v), "ok")
        pr = self.t()["prevision"]; self.assertEqual(pr["normal"]["solde_fin"], avant); self.assertEqual(pr["prudent"]["solde_fin"], avant)         # un prudent sans durcissement = le normal

    def test_horizon_de_3_a_6_mois_et_reglage_par_defaut(self):
        self.assertEqual([self.t(horizon=h)["fin"] for h in (3, 4, 5, 6)], ["2027-02-28", "2027-03-31", "2027-04-30", "2027-05-31"])
        self.assertEqual(self.t(horizon=2)["horizon"], 3); self.assertEqual(self.t(horizon=7)["horizon"], 3); ts.regler(self.fin, "tres_horizon", "5"); self.assertEqual(self.t()["fin"], "2027-04-30")
        t6 = self.t(horizon=6)["prevision"]["normal"]; self.assertEqual(len(t6["mois"]), 7); self.assertEqual(t6["mois"][-1]["solde_fin"], chf(64474.00))           # + 2 816,66 (3e part du carnet, encaissée le 02.03) − 3 × 150,00 (mars, avril, mai) = 63 607,34 + 2 816,66 − 450,00

    def test_marge_et_point_bas_signales(self):
        ts.regler(self.fin, "tres_marge_mois", "12"); pr = self.t()["prevision"]; self.assertEqual(pr["marge"], chf(1800)); self.assertEqual(pr["normal"]["niveau"], "ok")
        ts.ajouter_echeance_fiscale(self.fin, "acompte", 2026, "2026-11-20", chf(60000), "Acompte énorme fictif")
        t = self.t(); n, p = t["prevision"]["normal"], t["prevision"]["prudent"]
        self.assertEqual(n["bas"], dict(date="2026-12-15", solde=chf(38724 + 18350 - 150 - 60000 - 150)))          # 58 424 − 60 000 = −1 576,00 le 20.11, puis −150,00 le 15.12 (aucun encaissement avant le 30.12) : −1 726,00
        self.assertEqual((n["niveau"], p["niveau"]), ("negatif", "negatif"))

    def test_sous_la_marge_sans_etre_negatif(self):
        ts.ajouter_echeance_fiscale(self.fin, "acompte", 2026, "2026-11-20", chf(38000), "Acompte fictif")
        n = self.t()["prevision"]["normal"]; self.assertEqual(n["niveau"], "ok"); ts.regler(self.fin, "tres_marge_mois", "12")
        p = self.t()["prevision"]["prudent"]; self.assertEqual(p["bas"]["solde"], chf(38724 - 165 - 38000)); self.assertEqual(p["niveau"], "sous_marge")          # 559,00 : positif, mais sous 1 800,00

    def test_echeances_fiscales_comptees_ou_non_et_dites(self):
        A = lambda *a, **k: ts.ajouter_echeance_fiscale(self.fin, *a, **k)
        A("acompte", 2026, "2026-12-15", chf(3000), "Acompte 1"); A("acompte", 2026, "2026-10-15", chf(500), "Déjà passé"); A("acompte", 2027, "2027-06-15", chf(900), "Trop loin")
        A("pilier3a", 2026, "2026-12-30", chf(7000), "3a"); A("pilier3a", 2026, "2026-12-29", chf(4000), "3a payé de la société", True); A("declaration", 2026, "2027-06-30", None, ""); A("solde", 2026, "2027-01-31", None, "")
        t = self.t(); etat = {e["libelle"]: e["etat"] for e in t["fiscales"]}
        self.assertEqual(etat["Acompte 1"], "comptee"); self.assertEqual(etat["Déjà passé"], "passee"); self.assertEqual(etat["Trop loin"], "hors_horizon"); self.assertEqual(etat["3a"], "hors_compte")
        self.assertEqual(etat["3a payé de la société"], "comptee"); self.assertEqual(etat["Solde de l'impôt d'un exercice"], "montant_inconnu"); self.assertEqual(etat["Dépôt de la déclaration d'impôt"], "calendrier")
        self.assertEqual(t["fiscales_comptees"], 2); self.assertTrue(any(a["cle"] == "montant_inconnu" for a in t["alertes"]))
        mo = self.mois(t["prevision"]["normal"]); self.assertEqual(mo["2026-12"]["sorties"], chf(150 + 3000 + 4000))                       # assurance + acompte + 3a payé de la société
        self.assertEqual(mo["2026-12"]["solde_fin"], chf(59590.67 - 3000 - 4000)); self.assertEqual(mo["2027-01"]["sorties"], chf(150))        # le solde sans montant n'est pas compté
        pr = self.mois(t["prevision"]["prudent"]); self.assertEqual(pr["2026-12"]["sorties"], chf(165 + 3000 + 4000))                       # l'impôt (acompte, 3a payé de la société, solde) n'est jamais majoré : seule l'assurance l'est (+10 %)

    def test_solde_sans_montant_estime_d_apres_la_page_impot(self):
        # mêmes taux que F5 : reste à payer 3 020,72 avec l'acompte de 1 200,00 classé 2208
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5", "Avis fictif"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0.5"); imp.enregistrer(self.fin, ANNEE, "ge_base", "apres_impot")
        mid = self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-05'")[0][0]; self.assertEqual(cs.valider(self.fin, mid, "2208"), "ok")
        ts.ajouter_echeance_fiscale(self.fin, "solde", 2026, "2027-01-31", None, ""); t = self.t()
        e = [x for x in t["fiscales"] if x["genre"] == "solde"][0]; self.assertEqual((e["etat"], e["montant_effectif"], e["estime"]), ("comptee", chf(3020.72), True))
        self.assertEqual(self.mois(t["prevision"]["normal"])["2027-01"]["sorties"], chf(150 + 3020.72))
        self.assertEqual(self.mois(t["prevision"]["prudent"])["2027-01"]["sorties"], chf(165 + 3020.72))          # impôt non majoré

    def test_la_prevision_ne_touche_pas_la_facturation_et_ne_cree_pas_de_ligne_dans_le_journal_avec_donnees(self):
        h = self.sha(self.db); self.t(); self.t(horizon=6); self.assertEqual(self.sha(self.db), h)
        ts.ajouter_echeance_fiscale(self.fin, "acompte", 2026, "2026-12-15", chf(98765.43), "Libellé secret F6"); ts.regler(self.fin, "tres_marge_mois", "7")
        c = sqlite3.connect(self.fin); dump = "\n".join(str(r) for r in c.execute("SELECT * FROM fin_journal")); c.close()
        for interdit in ("98765", "secret", "Libellé", "2026-12-15"): self.assertNotIn(interdit, dump)
        self.assertIn("echeance_fiscale_ajoutee", dump); self.assertIn("tresorerie_reglage", dump)

    def test_rien_n_est_stocke_de_ce_qui_est_calcule(self):
        self.t(); noms = {r[0] for r in self.sql("SELECT name FROM sqlite_master WHERE type='table'")}; self.assertEqual({n for n in noms if "tres" in n}, {"fin_tresor_echeance"})
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_tresor_echeance"), [(0,)])


class Cas(t4.Base):
    def test_aucun_releve_rien_n_est_invente(self):
        schema.migrate(self.fin); t = ts.construire(self.fin, self.db, AUJ); self.assertFalse(t["calculable"]); self.assertEqual(t["motif"], "aucun_releve"); self.assertNotIn("prevision", t)

    def test_charges_recurrentes_reel_passe_et_marge(self):
        schema.migrate(self.fin); releves.configurer_iban(self.fin, fx.IBAN_ESPACES); self.assertEqual(releves.importer(self.fin, f4.camt_recurrent()).statut, "importe"); cs.initialiser(self.fin); cs.classer(self.fin)
        t = ts.construire(self.fin, self.db, AUJ)
        # relevé août-octobre : 3 × −89,00 (05.08, 05.09, 05.10), solde d'ouverture 10 000,00 -> clôture 9 733,00 ; charge fixe mensuelle 89,00, marge 3 × 89,00 = 267,00
        self.assertEqual((t["depart"], t["solde_depart"], t["charges_fixes"], t["marge"]), ("2026-10-31", chf(9733), chf(89), chf(267)))
        self.assertEqual([(r["date"], r["solde"]) for r in t["reel"]], [("2026-08-31", chf(9911)), ("2026-09-30", chf(9822)), ("2026-10-31", chf(9733))])
        charges = [(f["date"], f["montant"]) for f in t["prevision"]["normal"]["flux"] if f["categorie"] == "charge"]
        self.assertEqual(charges, [("2026-11-05", -chf(89)), ("2026-12-05", -chf(89)), ("2027-01-05", -chf(89)), ("2027-02-05", -chf(89))])
        self.assertEqual([f["montant"] for f in t["prevision"]["prudent"]["flux"] if f["categorie"] == "charge"], [-chf(97.90)] * 4)           # 89,00 + 10 %

    def test_recurrence_ignoree_n_est_plus_comptee_ni_dans_la_marge(self):
        schema.migrate(self.fin); releves.configurer_iban(self.fin, fx.IBAN_ESPACES); releves.importer(self.fin, f4.camt_recurrent()); cs.initialiser(self.fin); cs.classer(self.fin)
        r = ts.construire(self.fin, self.db, AUJ)["recurrences"][0]; self.assertTrue(gl.ignorer_recurrence(self.fin, r["cle"], r["compte"]))
        t = ts.construire(self.fin, self.db, AUJ); self.assertEqual((t["charges_fixes"], t["marge"]), (0, 0)); self.assertFalse([f for f in t["prevision"]["normal"]["flux"] if f["categorie"] == "charge"])
        self.assertTrue(any(a["cle"] == "sans_charges" for a in t["alertes"]))

    def test_les_encaissements_reguliers_ne_sont_pas_repetes(self):
        # un virement reçu chaque mois (3 occurrences classées en produit) ne doit pas devenir une entrée prévue : les factures et le carnet portent déjà les encaissements
        E = fx.ecriture
        mv = [E("2026-08-05", 100000, libelle="Honoraires fictifs", nom="Client Rente SA", ref_banque="F6-01"), E("2026-09-05", 100000, libelle="Honoraires fictifs", nom="Client Rente SA", ref_banque="F6-02"),
              E("2026-10-05", 100000, libelle="Honoraires fictifs", nom="Client Rente SA", ref_banque="F6-03")]
        schema.migrate(self.fin); releves.configurer_iban(self.fin, fx.IBAN_ESPACES); self.assertEqual(releves.importer(self.fin, fx.camt(fx.stmt(mv, 1000000, "2026-08-01", "2026-10-31"))).statut, "importe")
        cs.initialiser(self.fin); c = sqlite3.connect(self.fin)
        for (mid,) in c.execute("SELECT id FROM fin_mouvement").fetchall(): c.execute("INSERT INTO fin_categorisation(mouvement_id,compte,etat,source,maj_le) VALUES(?,?,?,?,?)", (mid, "3400", "validee", "humain", "2026-11-18T00:00:00Z"))
        c.commit(); c.close()
        t = ts.construire(self.fin, self.db, AUJ); self.assertFalse([f for f in t["prevision"]["normal"]["flux"] if f["categorie"] in ("entree", "charge")]); self.assertEqual(t["charges_fixes"], 0)


# ------------------------------------------------------------------------------------------------------------------------------------------ calendrier
class CalendrierIntegre(t4.Base):
    def setUp(self):
        super().setUp(); self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.patch = mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)); self.patch.start()
        self.pf = mock.patch.dict(os.environ, {"FIN_ANNEE_DB_PATH": self.fin}); self.pf.start()

    def tearDown(self): self.pf.stop(); self.patch.stop(); socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): return html.unescape(r.get_data(as_text=True))
    def page_cal(self, mois="2026-12"): return re.sub(r'nonce="[^"]*"', "", self.txt(self.c.get("/calendrier?mois=" + mois)))          # le nonce de sécurité change à chaque affichage
    def echeances(self):
        schema.migrate(self.fin); cs.initialiser(self.fin); A = lambda *a, **k: ts.ajouter_echeance_fiscale(self.fin, *a, **k)
        A("acompte", 2026, "2026-12-15", chf(3200), "Acompte provisionnel n° 1"); A("declaration", 2026, "2027-06-30", None, ""); A("pilier3a", 2026, "2026-12-31", chf(7000), ""); A("solde", 2026, "2027-01-31", None, "")

    def test_evenements_dans_la_fenetre_au_format_du_calendrier(self):
        self.echeances(); ev = tcal.evenements(self.fin, datetime.date(2026, 12, 1), datetime.date(2026, 12, 31))
        self.assertEqual([(e["date"].isoformat(), e["titre"]) for e in ev], [("2026-12-15", "Acompte d'impôt à payer"), ("2026-12-31", "Versement au 3e pilier A prévu")])
        a = ev[0]; self.assertEqual((a["genre"], a["lien"], a["public"], a["fin"]), ("echeance", "/fin-annee/tresorerie", False, None)); self.assertNotIn("3’200", a["detail"]); self.assertIn("Acompte provisionnel n° 1", a["detail"])      # rc51 (choix du propriétaire) : plus de montant dans le calendrier
        tout = tcal.evenements(self.fin, datetime.date(2026, 1, 1), datetime.date(2027, 12, 31))
        self.assertEqual(len(tout), 4); self.assertIn("sur la page Trésorerie", [e for e in tout if e["titre"].startswith("Solde")][0]["detail"])
        self.assertIn("exercice 2026", [e for e in tout if e["titre"].startswith("Dépôt")][0]["titre"])
        for e in tout:
            for cle in ("genre", "date", "fin", "titre", "detail", "source", "statut", "niveau", "lien", "public", "ident"): self.assertIn(cle, e)
            self.assertNotIn("TVA", e["titre"] + e["detail"])

    def test_lecture_seule_base_absente_ancienne_ou_illisible(self):
        d0, d1 = datetime.date(2026, 1, 1), datetime.date(2027, 12, 31)
        self.assertEqual(tcal.evenements(self.fin, d0, d1), []); self.assertFalse(os.path.exists(self.fin)); self.assertEqual(tcal.evenements(None, d0, d1), [])         # absente : rien, et rien n'est créé
        c = sqlite3.connect(self.fin); c.execute("CREATE TABLE fin_meta(key TEXT, value INTEGER)"); c.commit(); c.close(); self.assertEqual(tcal.evenements(self.fin, d0, d1), [])       # sans la table
        os.remove(self.fin); open(self.fin, "wb").write(b"pas une base sqlite" * 50); self.assertEqual(tcal.evenements(self.fin, d0, d1), [])
        os.remove(self.fin); self.echeances(); h = self.sha(self.fin); tcal.evenements(self.fin, d0, d1); self.assertEqual(self.sha(self.fin), h)

    def test_la_page_calendrier_montre_les_echeances_du_mois_et_les_prochains(self):
        self.echeances(); p = self.txt(self.c.get("/calendrier?mois=2026-12"))
        self.assertIn("Acompte d'impôt à payer", p); self.assertIn("Versement au 3e pilier A prévu", p); self.assertNotIn("Dépôt de la déclaration", p)
        self.assertIn("Acompte d'impôt à payer", self.txt(self.c.get("/calendrier?mois=2026-11")))          # « prochains 30 jours » depuis le 18.11 : le 15.12 est au-delà de 30 jours, mais le mois de décembre le montre ; novembre : liste des prochains
        self.assertIn("Dépôt de la déclaration d'impôt de la société", self.txt(self.c.get("/calendrier?mois=2027-06")))

    def test_le_calendrier_existant_est_identique_sans_echeance_et_drapeau_eteint(self):
        schema.migrate(self.fin); avec_module = self.page_cal()
        with mock.patch("app.fin_annee.tresorerie.calendrier.evenements", return_value=[]): sans_module = self.page_cal()
        self.assertEqual(avec_module, sans_module)          # drapeau allumé, aucune échéance saisie : exactement la page d'avant
        self.echeances(); self.assertNotEqual(self.page_cal(), sans_module)
        os.environ.pop("FIN_ANNEE_ENABLED", None); eteint = self.page_cal(); self.assertNotIn("Acompte d'impôt à payer", eteint)          # drapeau éteint : les échéances saisies ne sortent plus
        with mock.patch("app.fin_annee.tresorerie.calendrier.evenements", return_value=[]): self.assertEqual(self.page_cal(), eteint)

    def test_drapeau_eteint_n_ouvre_pas_le_fichier(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None); self.echeances()
        with mock.patch("app.fin_annee.tresorerie.calendrier.evenements", side_effect=AssertionError("ne doit pas être appelé")): self.assertEqual(self.c.get("/calendrier").status_code, 200)

    def test_une_panne_du_module_ne_casse_pas_le_calendrier(self):
        self.echeances()
        with mock.patch("app.fin_annee.tresorerie.calendrier.evenements", side_effect=RuntimeError("panne")): r = self.c.get("/calendrier?mois=2026-12")
        self.assertEqual(r.status_code, 200); self.assertNotIn("Acompte d'impôt à payer", self.txt(r))

    def test_le_flux_ics_connecte_les_contient_et_le_flux_public_jamais(self):
        self.echeances(); ics = self.txt(self.c.get("/calendrier.ics")); self.assertIn("Acompte d'impôt à payer", ics); self.assertIn("Versement au 3e pilier A prévu", ics)
        r = self.c.post("/calendrier/abonnement"); tok = re.findall(r"http://localhost/calendrier/abonnement/([A-Za-z0-9_-]{43})\.ics", r.get_data(as_text=True))[0]
        pub = self.txt(m.APP.test_client().get("/calendrier/abonnement/%s.ics" % tok)); self.assertIn("Jeûne genevois", pub)
        for secret in ("Acompte d'impôt à payer", "3e pilier A prévu", "Dépôt de la déclaration", "3’200", "Provisionnel", "Solde d'impôt"): self.assertNotIn(secret, pub)

    def test_aucune_echeance_de_tva_ajoutee(self):
        self.echeances()
        for e in tcal.evenements(self.fin, datetime.date(2000, 1, 1), datetime.date(2100, 1, 1)): self.assertNotRegex((e["titre"] + e["detail"]).lower(), r"tva|taxe sur la valeur")


# ------------------------------------------------------------------------------------------------------------------------------------------ écran
class Ecran(SansBareme, t4.Base):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    URLS_POST = ("/fin-annee/tresorerie/reglages", "/fin-annee/tresorerie/echeance", "/fin-annee/tresorerie/echeance/1/supprimer")

    def setUp(self):
        super().setUp(); self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.patch = mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)); self.patch.start()

    def tearDown(self): self.patch.stop(); socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): return html.unescape(r.get_data(as_text=True))
    def page(self, q=""): return self.txt(self.c.get("/fin-annee/tresorerie" + q))
    def depose(self):
        self.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "r.xml")}, content_type="multipart/form-data"); self.c.post("/fin-annee/comptes/classer", data={"annee": "2026"})
        for n, v in f4.OUVERTURE.items(): self.c.post("/fin-annee/grand-livre/ouverture", data={"compte": n, "montant": "%d.%02d" % (v // 100, v % 100), "annee": "2026"})
        self.c.post("/fin-annee/grand-livre/echeance", data={"libelle": "Assurance RC fictive", "compte": "6300", "sens": "debit", "montant": "150", "premiere": "2026-11-15", "periodicite": "mensuelle", "annee": "2026"})

    def test_drapeau_eteint_404_meme_hors_connexion_et_rien_cree(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None); anon = m.APP.test_client()
        self.assertEqual((self.c.get("/fin-annee/tresorerie").status_code, anon.get("/fin-annee/tresorerie").status_code), (404, 404))
        for u in self.URLS_POST: self.assertEqual((self.c.post(u).status_code, anon.post(u).status_code), (404, 404), u)
        self.assertFalse(os.path.exists(self.fin))

    def test_garde_d_acces_et_methodes(self):
        anon = m.APP.test_client(); self.assertEqual(anon.get("/fin-annee/tresorerie").status_code, 302)
        for u in self.URLS_POST: self.assertEqual(anon.post(u).status_code, 302, u); self.assertEqual(self.c.get(u).status_code, 405, u)
        self.assertEqual(self.c.post("/fin-annee/tresorerie").status_code, 405)

    def test_sans_releve_la_page_le_dit_et_n_invente_aucun_solde(self):
        t = self.page(); self.assertIn('id="tresoVide"', t); self.assertIn("Aucun relevé UBS importé", t); self.assertNotIn("Traceback", t); self.assertNotIn('id="tableMois"', t); self.assertNotIn("0.00", chiffres(t).replace("100.00", ""))

    def test_page_complete_chiffres_reel_prevu_point_bas_et_phrase(self):
        self.depose(); t = self.page(); n = chiffres(t)
        for attendu in ("38724.00", "62107.34", "57822.34", "56924.00", "59590.67", "38559.00", "450.00", "56744.00", "57987.34"): self.assertIn(attendu, n, attendu)
        self.assertIn("Réel", t); self.assertIn("Prévu", t); self.assertIn("Prévision, pas une promesse", t); self.assertIn('id="courbeTreso"', t); self.assertIn("Point bas", t)
        self.assertIn("Aucune TVA n'est comptée", t); self.assertNotIn("Décompte TVA", t); self.assertIn("Dans les deux scénarios, le compte reste au-dessus de la marge de sécurité", t)
        phrase = re.sub(r"<[^>]+>", "", re.search(r'id="tresoPhrase">(.*?)</p>', self.c.get("/fin-annee/tresorerie").get_data(as_text=True), re.S).group(1)); self.assertIn("devrait atteindre", phrase); self.assertIn("point le plus bas", phrase)
        tab = re.search(r'<table[^>]*id="tableMois".*?</table>', self.c.get("/fin-annee/tresorerie").get_data(as_text=True), re.S).group(0)
        for ligne in re.findall(r"<tr>.*?</tr>", tab, re.S)[1:]: self.assertRegex(ligne, r"Réel|Prévu")             # chaque ligne dit si elle est réelle ou prévue
        self.assertEqual(tab.count(">Réel<"), 1); self.assertEqual(tab.count(">Prévu<"), 4)

    def test_alerte_point_bas_sous_zero_visible(self):
        self.depose(); self.c.post("/fin-annee/tresorerie/echeance", data={"genre": "acompte", "date": "2026-11-20", "montant": "60000", "annee": "2026", "libelle": "Acompte énorme fictif"})
        t = self.page(); self.assertIn("passerait sous zéro", t); self.assertIn("Même dans le scénario normal", t); self.assertRegex(self.c.get("/fin-annee/tresorerie").get_data(as_text=True), r'class="k-value neg" id="tresoBas"')
        t2 = re.search(r'id="tresoBas">(.*?)<', self.c.get("/fin-annee/tresorerie").get_data(as_text=True)).group(1); self.assertTrue(chiffres(t2).startswith("\u2212"))          # signe moins typographique

    def test_horizon_choisi_par_lien_et_valeur_invalide_ignoree(self):
        self.depose(); self.assertIn("28.02.2027", self.page("?horizon=3")); self.assertIn("31.05.2027", self.page("?horizon=6")); self.assertIn("28.02.2027", self.page("?horizon=12")); self.assertIn("28.02.2027", self.page("?horizon=abc"))
        self.assertIn('href="/fin-annee/tresorerie?horizon=4"', self.page())

    def test_reglages_depuis_l_ecran(self):
        self.depose(); r = self.c.post("/fin-annee/tresorerie/reglages", data={"tres_horizon": "4", "tres_marge_mois": "2", "tres_prudent_retard": "45", "tres_prudent_charges": "20", "tres_prudent_carnet": "25"}, follow_redirects=True)
        self.assertIn("Réglages enregistrés", self.txt(r)); self.assertEqual(ts.reglages(self.fin), dict(tres_horizon=4, tres_marge_mois=2, tres_prudent_retard=45, tres_prudent_charges=20, tres_prudent_carnet=25))
        r = self.c.post("/fin-annee/tresorerie/reglages", data={"tres_horizon": "9"}, follow_redirects=True); self.assertIn("Réglage refusé", self.txt(r)); self.assertEqual(ts.reglages(self.fin)["tres_horizon"], 4)
        self.assertIn("Rien à enregistrer", self.txt(self.c.post("/fin-annee/tresorerie/reglages", data={}, follow_redirects=True)))

    def test_echeance_ajoutee_vue_dans_la_page_et_supprimee(self):
        self.depose(); r = self.c.post("/fin-annee/tresorerie/echeance", data={"genre": "acompte", "date": "2026-12-15", "montant": "3'000.00", "annee": "2026", "libelle": "Acompte n° 1", "sur_compte": ""}, follow_redirects=True)
        self.assertIn("Échéance ajoutée", self.txt(r)); t = self.page(); self.assertIn("Acompte n° 1", t); self.assertIn("oui, comptée", t); self.assertIn("3000.00", chiffres(t)); self.assertIn("calendrier", t)
        ident = self.sql("SELECT id FROM fin_tresor_echeance")[0][0]
        self.assertIn("Échéance supprimée", self.txt(self.c.post("/fin-annee/tresorerie/echeance/%d/supprimer" % ident, follow_redirects=True))); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_tresor_echeance"), [(0,)])
        self.assertIn("n'existe plus", self.txt(self.c.post("/fin-annee/tresorerie/echeance/%d/supprimer" % ident, follow_redirects=True)))

    def test_echeance_invalide_refusee_sans_rien_enregistrer(self):
        self.depose()
        for data in ({"genre": "acompte", "date": "2026-12-15", "montant": "abc", "annee": "2026"}, {"genre": "acompte", "date": "2026-12-15", "montant": "", "annee": "2026"}, {"genre": "acompte", "date": "n'importe quoi", "montant": "100", "annee": "2026"},
                     {"genre": "tva", "date": "2026-12-15", "montant": "100", "annee": "2026"}, {"genre": "acompte", "date": "2026-12-15", "montant": "100", "annee": "abc"}, {"genre": "declaration", "date": "2026-12-15", "montant": "-5", "annee": "2026"}):
            t = self.txt(self.c.post("/fin-annee/tresorerie/echeance", data=data, follow_redirects=True)); self.assertIn("refusée", t, data); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_tresor_echeance"), [(0,)], data)

    def test_la_page_montre_les_etats_de_chaque_echeance(self):
        self.depose()
        for g, d, mt in (("acompte", "2026-10-15", "500"), ("acompte", "2027-06-15", "900"), ("pilier3a", "2026-12-30", "7000"), ("declaration", "2027-06-30", ""), ("solde", "2027-01-31", "")):
            self.c.post("/fin-annee/tresorerie/echeance", data={"genre": g, "date": d, "montant": mt, "annee": "2026"})
        t = self.page()
        for attendu in ("date déjà passée", "après l'horizon", "ne part pas du compte de la société", "calendrier seulement", "montant inconnu"): self.assertIn(attendu, t)

    def test_la_page_ne_modifie_aucune_table_de_facturation(self):
        self.depose(); h = self.sha(self.db); self.page(); self.page("?horizon=6"); self.assertEqual(self.sha(self.db), h)

    def test_le_menu_porte_l_onglet_tresorerie(self):
        self.depose(); t = self.c.get("/fin-annee/tresorerie").get_data(as_text=True); self.assertIn('href="/fin-annee/tresorerie"', t); self.assertRegex(t, r'<a href="/fin-annee/tresorerie" class="active"')
        self.assertIn('href="/fin-annee/tresorerie"', self.c.get("/fin-annee/impot").get_data(as_text=True))

    def test_base_separee_indisponible_message_clair(self):
        self.depose()
        with mock.patch("app.fin_annee.tresorerie.service.construire", side_effect=sqlite3.OperationalError("disque")): t = self.page()
        self.assertIn('id="tresoErreur"', t); self.assertNotIn("Traceback", t); self.assertNotIn("disque", t)

    def test_journal_de_l_ecran_sans_donnee(self):
        self.depose(); self.page(); lignes = [r for r in journal.lire(self.fin, 50) if r[1] == "tresorerie_ouverte"]; self.assertTrue(lignes); self.assertEqual(lignes[0][2], 1)


class StatiqueReseau(unittest.TestCase):
    def test_le_paquet_tresorerie_n_importe_aucun_module_reseau_et_n_ouvre_pas_la_facturation_en_ecriture(self):
        for nom in ("prevision.py", "service.py", "calendrier.py", "graphique.py", "__init__.py"):
            t = lire(os.path.join(ROOT, "app", "fin_annee", "tresorerie", nom))
            for interdit in ("import socket", "import urllib", "import http", "import requests", "import smtplib", "subprocess", "os.system", "timebilling", "import app.app"): self.assertNotIn(interdit, t, "%s : %s" % (nom, interdit))
        t = lire(os.path.join(ROOT, "app", "fin_annee", "tresorerie", "service.py")); self.assertNotIn("sqlite3.connect(billing", t); self.assertEqual(len(re.findall(r"sqlite3\.connect\(", t)), 1)      # une seule ouverture : la base séparée
        self.assertRegex(lire(os.path.join(ROOT, "app", "fin_annee", "tresorerie", "calendrier.py")), r"mode=ro")

    def test_le_calcul_est_pur(self):
        t = lire(os.path.join(ROOT, "app", "fin_annee", "tresorerie", "prevision.py"))
        for interdit in ("import os", "import sqlite3", "open(", "date.today", "datetime.now", "environ"): self.assertNotIn(interdit, t)


if __name__ == "__main__":
    unittest.main()
