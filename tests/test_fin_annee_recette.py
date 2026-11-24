"""BFA-F8 : recette de bout en bout sur une copie FICTIVE d'une année entière (voir tests/recette_fin_annee.py). Le parcours est joué UNE fois par l'application réelle (écrans, import camt.053,
rapprochement, classement, soldes d'ouverture, impôt, trésorerie, simulateur) ; chaque chiffre est comparé à la vérité calculée À PART dans le jeu de données (additions simples, fractions exactes).
Run:  python -m unittest tests.test_fin_annee_recette"""
import datetime, os, shutil, sqlite3, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-f8r-boot.db"))
import app.app as m
from tests import recette_fin_annee as rc


class Recette(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        cls.work = tempfile.mkdtemp(); cls.db = os.path.join(cls.work, "timebilling.db"); cls.fin = os.path.join(cls.work, "fin-annee.db"); os.environ["FIN_ANNEE_DB_PATH"] = cls.fin
        m.DB = cls.db; m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(cls.db)
        cls.avant_facturation = cls.sha_tables()
        c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI): cls.mes = rc.parcours(cls.work, c, cls.db, cls.fin)
        cls.v = rc.verite(); cls.apres_facturation = cls.sha_tables()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)
        for k in ("FIN_ANNEE_DB_PATH", "FIN_ANNEE_ENABLED"): os.environ.pop(k, None)
        for k, v in cls._env.items():
            if v is not None: os.environ[k] = v

    @classmethod
    def sha_tables(cls):
        c = sqlite3.connect(cls.db)
        try: return {t: c.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall() for t in ("projects", "entries", "invoices", "credit_notes", "historical_invoices", "invoice_snapshots")}   # tables de facturation (ni les sessions, ni les réglages que l'application met à jour toute seule, comme le dernier rappel QR)
        finally: c.close()

    # --- import
    def test_import_dix_releves_soldes_coherents_et_reimport_ne_cree_rien(self):
        self.assertEqual(self.mes["nb_releves"], 1)          # un fichier camt.053 contenant dix relevés mensuels chaînés = un seul import
        self.assertEqual(self.mes["nb_mouvements"], self.v["nb_mouvements"]); self.assertEqual(self.mes["cloture"], self.v["cloture_31_10"]); self.assertTrue(self.mes["reimport_deja_connu"])

    # --- rapprochement : aucun rapprochement ne s'écarte de la vérité
    def test_aucun_rapprochement_ne_s_ecarte_de_la_verite(self):
        verite = {x["_ref"]: x for x in rc.mouvements() if "_ref" in x}
        c = sqlite3.connect(self.fin); ref = {r[0]: r[1] for r in c.execute("SELECT id, ref_banque FROM fin_mouvement")}; c.close()
        self.assertGreater(len(self.mes["liens"]), 15)
        for mid, fid, montant, numero in self.mes["liens"]:
            x = verite[ref[mid]]; self.assertIn(numero, x["facture"].split("+"), (numero, x["facture"], x["libelle"]))
            if "+" not in x["facture"]: self.assertLessEqual(montant, x["montant"])

    def test_chaque_paiement_de_client_est_rapproche_et_les_factures_ouvertes_sont_les_bonnes(self):
        self.assertEqual(self.mes["factures_ouvertes"], self.v["ouvertes"]); self.assertEqual(sum(self.mes["factures_ouvertes"].values()), self.v["debiteurs"])

    # --- classement et résultat réel
    def test_rien_ne_reste_a_classer_et_les_mouvements_a_confirmer_etaient_les_bons(self):
        self.assertEqual(self.mes["non_classes"], 0)
        libelles = " ".join(x[0] for x in self.mes["a_traiter"]).lower()
        for attendu in ("salaire", "acompte impôt", "microsoft", "remboursement"): self.assertIn(attendu, libelles)

    def test_resultat_reel_au_31_octobre(self):
        self.assertEqual(self.mes["produits_reels"], self.v["produits_reels"]); self.assertEqual(self.mes["charges_reelles"], self.v["charges_reelles"]); self.assertEqual(self.mes["bascule"], "2026-10-31")

    # --- grand livre
    def test_partie_double_et_bilan_equilibres(self):
        self.assertTrue(self.mes["partie_double"]); self.assertTrue(self.mes["bilan_equilibre"]); self.assertEqual(self.mes["banque_reel_31_10"], self.v["cloture_31_10"])
        niveaux = dict(self.mes["controles"]); self.assertNotIn("bloquant", niveaux.values()); self.assertEqual(niveaux["banque"], "ok")

    def test_projection_carnet_travaux_en_cours_et_benefice_avant_impot(self):
        self.assertEqual(self.mes["carnet"], self.v["carnet"]); self.assertEqual(self.mes["travaux_en_cours"], self.v["travaux_en_cours"])
        self.assertEqual(self.mes["avant_impot"], self.v["avant_impot"]); self.assertEqual(self.mes["avant_total"], self.v["avant_impot"])

    # --- impôt
    def test_impot_aux_taux_saisis_et_reste_a_payer(self):
        self.assertEqual((self.mes["impot_ifd"], self.mes["impot_ge"], self.mes["impot_capital"], self.mes["impot_total"]), (self.v["impot_ifd"], self.v["impot_ge"], self.v["impot_capital"], self.v["impot_total"]))
        self.assertEqual(self.mes["acomptes"], self.v["acomptes"]); self.assertEqual(self.mes["reste"], self.v["reste_a_payer"])

    # --- trésorerie
    def test_tresorerie_depart_fin_d_annee_et_marge(self):
        self.assertEqual(self.mes["tres_depart"], self.v["cloture_31_10"]); self.assertEqual(self.mes["tres_31_12"], self.v["solde_31_12"]); self.assertEqual(self.mes["tres_marge"], self.v["marge"])
        self.assertNotIn("deja_recus", self.mes["tres_alertes"]); self.assertNotIn("paiements_non_rapproches", self.mes["tres_alertes"])

    # --- simulateur et sécurité
    def test_simulateur_report_de_facture_ne_change_pas_le_benefice(self):
        self.assertTrue(self.mes["simu_report_inchange"])
        self.assertEqual(self.mes["simu_rachat_prive"]["variantes"][0]["lignes"][0]["avant"], self.mes["simu_rachat_prive"]["variantes"][0]["lignes"][0]["apres"])          # rachat « personnel » : la société est inchangée

    def test_la_facturation_n_a_pas_bouge_d_un_octet(self):
        self.assertEqual(self.avant_facturation, self.apres_facturation)


if __name__ == "__main__":
    unittest.main()
