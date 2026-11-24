"""BFA-RECETTE2 : suite de la recette de bout en bout (tests/recette_fin_annee.py) avec tout ce qui a été ajouté depuis F8, sur l'année FICTIVE :
  - A. le parcours complet joué avec DIX EXPORTS CSV de l'e-banking (une forme différente par mois) au lieu du camt.053 : mêmes chiffres, à l'écart zéro, que la vérité calculée à part ;
  - B. les nouveautés (tests/recette_fin_annee_nouveautes.py) : aide courte, plan Abacus de la fiduciaire, export Excel relu, simulateur en POST, PDF « en une page ».
Aucune donnée réelle, aucun réseau. Run:  python -m unittest tests.test_fin_annee_recette2"""
import os, shutil, sqlite3, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-r2-boot.db"))
import app.app as m
from tests import recette_fin_annee as rc, recette_fin_annee_nouveautes as nv


class Recette2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        cls.work = tempfile.mkdtemp(); cls.db = os.path.join(cls.work, "timebilling.db"); cls.fin = os.path.join(cls.work, "fin-annee.db"); os.environ["FIN_ANNEE_DB_PATH"] = cls.fin
        m.DB = cls.db; m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(cls.db)
        cls.v = rc.verite(); cls.avant = cls.sha_tables()
        c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
            cls.mes = rc.parcours(cls.work, c, cls.db, cls.fin)                                  # camt.053 (référence)
            cls.n = nv.parcours_nouveautes(cls.work, c, cls.db, cls.fin, cls.v)                  # nouveautés
            os.makedirs(os.path.join(cls.work, "csv")); fin2 = os.path.join(cls.work, "csv", "fin-annee.db")
            with mock.patch.dict(os.environ, {"FIN_ANNEE_DB_PATH": fin2}):
                c2 = m.APP.test_client(); assert c2.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
                cls.csv = rc.parcours(os.path.join(cls.work, "csv"), c2, cls.db, fin2, source="csv")   # dix exports CSV
        cls.apres = cls.sha_tables()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)
        for k in ("FIN_ANNEE_DB_PATH", "FIN_ANNEE_ENABLED"): os.environ.pop(k, None)
        for k, v in cls._env.items():
            if v is not None: os.environ[k] = v

    @classmethod
    def sha_tables(cls):
        c = sqlite3.connect(cls.db)
        try: return {t: c.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall() for t in ("projects", "entries", "invoices", "credit_notes", "historical_invoices", "invoice_snapshots")}
        finally: c.close()

    # --- A. dix exports CSV = même année, mêmes chiffres
    def test_csv_dix_formes_donnent_les_memes_chiffres_que_le_camt(self):
        a, b = self.csv, self.mes
        self.assertEqual(a["csv_cumul"][9], self.v["nb_mouvements"]); self.assertEqual(a["csv_cumul"][10], self.v["nb_mouvements"])       # le onzième export (mars + avril) ne crée aucun doublon
        self.assertEqual(a["csv_cumul"], sorted(a["csv_cumul"])); self.assertEqual(a["csv_refus"], (True, True))                          # format inconnu : refusé en clair, rien d'écrit
        for cle in ("nb_mouvements", "cloture", "produits_reels", "charges_reelles", "avant_impot", "impot_total", "impot_ifd", "impot_ge", "impot_capital", "acomptes", "reste", "tres_31_12", "tres_marge", "carnet", "travaux_en_cours"):
            self.assertEqual(a[cle], b[cle], cle)
        self.assertEqual((a["avant_impot"], a["impot_total"], a["reste"], a["tres_31_12"]), (self.v["avant_impot"], self.v["impot_total"], self.v["reste_a_payer"], self.v["solde_31_12"]))
        self.assertEqual(a["factures_ouvertes"], self.v["ouvertes"]); self.assertEqual(a["non_classes"], 0); self.assertTrue(a["partie_double"] and a["bilan_equilibre"])
        self.assertEqual((a["rapproches"], a["auto"], a["confirmes"]), (b["rapproches"], b["auto"], b["confirmes"]))

    # --- B. nouveautés
    def test_aide_courte_sur_chaque_ecran(self):
        self.assertEqual(len(self.n["aides"]), 8)
        for cle, a in self.n["aides"].items(): self.assertEqual((a["nb"], a["ecran"], a["phrases"], a["repliee"]), (1, cle, 3, True), cle)
        self.assertTrue(self.n["plan_apercu"]["aide"])

    def test_plan_abacus_apercu_sans_ecriture_puis_application_et_refus(self):
        p = self.n["plan_apercu"]; self.assertTrue(p["comptes_lus"] and p["rien_enregistre"] and p["ecartees"] and p["renumerotes"] and p["windows1252"]); self.assertFalse(p["ecrit"])
        self.assertEqual(self.n["plan_applique"], (p["nb"], p["nb"], 0)); self.assertEqual(self.n["plan_refus"], (True, True))

    def test_export_fiduciaire_relu(self):
        self.assertEqual(self.n["export_statut"], (200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", True))
        echecs = [x for x in self.n["export_controles"] if not x[1]]; self.assertEqual(echecs, []); self.assertGreaterEqual(len(self.n["export_controles"]), 29)
        self.assertEqual(self.n["export_numeros"], {"1020": "10200", "1100": "11000", "2800": "28000", "5700": "57000", "6000": "60000"}); self.assertEqual(sorted(self.n["export_sans_numero"]), ["6570", "6940", "6950"])

    def test_simulateur_en_post_chiffres_recalcules_a_part(self):
        s = self.n["simu"]; self.assertTrue(s["get_ignore_saisies"])
        for k in ("benefice", "impot", "apres_impot", "economie_privee", "adresse_propre"): self.assertTrue(s["lpp_societe"][k], k)
        self.assertTrue(s["lpp_general"]); self.assertEqual((s["achat"]["benefice"], s["achat"]["impot"], s["achat"]["amortissement"]), (True, True, True))
        self.assertTrue(all(s["pilier3a"].values())); self.assertTrue(s["salaire_dividende"]["net_salaire"] and s["salaire_dividende"]["net_dividende"]); self.assertTrue(s["report"]["benefice_inchange"])

    def test_scenario_garde_sans_resultat_et_aucun_effet_sur_le_reel(self):
        s = self.n["simu"]; self.assertTrue(s["scenario"]["garde"] and s["scenario"]["aucun_resultat_stocke"]); self.assertEqual((s["scenario"]["nb"], s["scenario"]["apres_suppression"]), (1, 0))
        self.assertTrue(s["reel_inchange"] and s["ensemble_apres"])

    def test_pdf_une_page_memes_chiffres_que_la_verite(self):
        p = self.n["pdf"]; self.assertEqual((p["statut"], p["type"], p["pages"], p["entete"]), (200, "application/pdf", 1, True))
        self.assertTrue(p["benefice"] and p["impot"] and p["reserve"] and p["point_bas"] and p["estimation"]); self.assertEqual(p["actions"], 3)
        self.assertNotIn("Pour la fiduciaire", p["texte"])          # ce n'est pas un écran : l'action renvoie au Grand livre, où se télécharge l'Excel

    def test_la_facturation_n_a_pas_bouge_d_un_octet(self):
        self.assertEqual(self.avant, self.apres)


if __name__ == "__main__":
    unittest.main()
