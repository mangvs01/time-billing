"""BFA-FIDU : l'export Excel envoyé à la fiduciaire contient ce qu'une fiduciaire suisse attend — feuille « Lisez-moi » en français simple, plan de comptes avec les numéros de la fiduciaire s'ils sont
importés, soldes d'ouverture, écritures datées avec pièce, balance avant et après clôture, estimation d'impôt marquée estimation. Deux niveaux : (1) cas écrits à la main sur les jeux du lot F4/F5 ;
(2) la copie FICTIVE de la recette (tests/recette_fin_annee.py), contrôlée par outils/audit_export_fiduciaire.py. Données SYNTHÉTIQUES, bases jetables, aucun réseau.
Run:  python -m unittest tests.test_fin_annee_fiduciaire"""
import datetime, io, os, re, shutil, socket, sqlite3, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-fidu-boot.db"))
import app.app as m
from openpyxl import load_workbook
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.grandlivre import export, moteur as mo, service as gl
from app.fin_annee.impot import service as imp
from outils import audit_export_fiduciaire as audit
from tests import fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4, recette_fin_annee as rc
from tests import test_fin_annee_grandlivre as t4
from tests.fixtures_fin_annee_impot_taux import SansBareme

ANNEE = 2026
PLAN_CSV = "Numéro;Libellé;PME\n10200;Banque UBS CHF (fiduciaire);1020\n61000;Loyer et charges (fiduciaire);6000\n".encode("utf-8")


def chf(n): return int(round(n * 100))


def lignes(ws, depuis=1): return [tuple(c.value for c in r) for r in ws.iter_rows(min_row=depuis)]


def tout_le_texte(ws): return " ".join(str(c.value) for r in ws.iter_rows() for c in r if c.value is not None)


class Export(SansBareme, t4.Base):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    """Jeu du lot F4 (bénéfice avant impôt 25 199,34 calculé à la main, voir tests/fixtures_fin_annee_f4.py) + taux de TEST du lot F5 : impôt total 4 220,72 (IFD 1 783,18 + Genève 2 412,54 + capital 25,00),
    acompte 1 200,00, reste à payer 3 020,72."""
    def setUp(self):
        super().setUp(); self.prepare(); gl.regler_cout_horaire(self.fin, chf(90)); gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")

    def taux(self):
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5", "Avis de taxation fictif"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0.5"); imp.enregistrer(self.fin, ANNEE, "ge_base", "apres_impot")
        mid = self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-05'")[0][0]; self.assertEqual(cs.valider(self.fin, mid, "2208"), "ok")

    def wb(self, g=None): return load_workbook(io.BytesIO(export.classeur(g or self.g())))

    # --- Lisez-moi
    def test_les_neuf_feuilles_dans_l_ordre_lisez_moi_en_premier(self):
        self.assertEqual(self.wb().sheetnames, audit.FEUILLES)

    def test_lisez_moi_en_francais_simple_decrit_chaque_feuille_et_dit_ce_qu_on_demande(self):
        self.taux(); t = tout_le_texte(self.wb()["Lisez-moi"])
        for attendu in ("Établi le 18.11.2026", "pas une comptabilité officielle", "Réel jusqu'au 31.10.2026", "Réel et Prévu", "Mots utilisés", "Où en est le dossier", "Ce que nous vous demandons de confirmer", "Partie double", "Écritures de clôture"):
            self.assertIn(attendu, t, attendu)
        for feuille in audit.FEUILLES[1:]: self.assertIn(feuille, t, feuille)
        self.assertIn("estimé à 4’220.72 CHF (estimation)", t); self.assertIn("saisis pour 3 comptes, équilibrés", t)
        self.assertNotRegex(t, r"fin_[a-z]+|mouvement_id|sqlite|Traceback|\bNone\b")

    def test_lisez_moi_dit_quand_le_plan_de_la_fiduciaire_n_est_pas_importe_puis_quand_il_l_est(self):
        t = tout_le_texte(self.wb()["Lisez-moi"]); self.assertIn("PAS ENCORE IMPORTÉ", t); self.assertIn("pas ceux de la fiduciaire", t)
        self.assertTrue(cs.importer_plan(self.fin, PLAN_CSV)["ok"]); t = tout_le_texte(self.wb()["Lisez-moi"]); self.assertNotIn("PAS ENCORE IMPORTÉ", t); self.assertRegex(t, r"importé : 2 des \d+ comptes utilisés portent un numéro")

    def test_lisez_moi_dit_ce_qui_manque_sans_ouverture_ni_taux(self):
        gl.effacer_ouverture(self.fin, ANNEE, "1020"); gl.effacer_ouverture(self.fin, ANNEE, "2800"); gl.effacer_ouverture(self.fin, ANNEE, "2970"); t = tout_le_texte(self.wb()["Lisez-moi"])
        self.assertIn("PAS SAISIS", t); self.assertIn("NON CALCULÉ", t); self.assertIn("Aucun impôt n'est compté", t)

    def test_lisez_moi_signale_les_mouvements_pas_classes(self):
        os.remove(self.fin); self.prepare(classer=False); t = tout_le_texte(self.wb()["Lisez-moi"]); self.assertRegex(t, r"\d+ mouvements? pas encore classés?, placés? au compte d'attente 1099")

    # --- plan de comptes et numéros de la fiduciaire
    def test_numeros_de_la_fiduciaire_dans_toutes_les_feuilles_a_comptes(self):
        self.assertTrue(cs.importer_plan(self.fin, PLAN_CSV)["ok"]); w = self.wb()
        plan = {r[0]: r for r in lignes(w["Plan comptable"], 4) if r[0]}; self.assertEqual((plan["1020"][2], plan["6000"][2], plan["1020"][3]), ("10200", "61000", "Banque UBS CHF (fiduciaire)"))
        self.assertIn("Rattaché", plan["1020"][4]); self.assertIn("À rattacher", plan["1100"][4]); self.assertIn("est importé", w["Plan comptable"]["A2"].value)
        banque = [r for r in lignes(w["Balance"], 4) if r[0] == "1020"][0]; self.assertEqual(banque[14], "10200")
        loyer = [r for r in lignes(w["Grand livre"], 4) if r[0] == "6000"]; self.assertTrue(loyer); self.assertEqual({r[9] for r in loyer}, {"61000"})
        ec = [r for r in lignes(w["Écritures"], 4) if r[5] == "6000"]; self.assertTrue(ec); self.assertEqual({r[9] for r in ec}, {"61000"})
        self.assertEqual([r[5] for r in lignes(w["Compte de résultat"], 4) if r[0] == "6000"], ["61000"]); self.assertEqual([r[5] for r in lignes(w["Bilan"], 3) if r[0] == "1020"], ["10200"])
        self.assertEqual([r[5] for r in lignes(w["Compte de résultat"], 4) if r[0] == "6300"], [None])           # pas de numéro : cellule vide, jamais un numéro inventé

    def test_sans_plan_fiduciaire_la_colonne_est_vide_et_le_plan_comptable_le_dit(self):
        w = self.wb(); plan = lignes(w["Plan comptable"], 4); self.assertTrue(all(not r[2] for r in plan if r[0])); self.assertTrue(all("pas encore importé" in r[4] for r in plan if r[0] and r[0] != "1099"))
        self.assertEqual({r[9] for r in lignes(w["Écritures"], 4) if r[0]}, {None})

    def test_le_compte_d_attente_est_explique_dans_le_plan_comptable(self):
        os.remove(self.fin); self.prepare(classer=False); plan = {r[0]: r for r in lignes(self.wb()["Plan comptable"], 4) if r[0]}
        self.assertIn("Compte d'attente", plan["1099"][4]); self.assertIn("à classer avant l'envoi", plan["1099"][4])

    # --- soldes d'ouverture
    def test_soldes_d_ouverture_au_bon_cote_et_equilibres(self):
        ws = self.wb()["Soldes d'ouverture"]; r = {x[0]: x for x in lignes(ws, 4) if x[0]}
        self.assertEqual({n: (x[2], x[3]) for n, x in r.items()}, {"1020": (50000, None), "2800": (None, 20000), "2970": (None, 30000)})
        tot = [x for x in lignes(ws, 4) if x[1] == "Totaux"][0]; self.assertEqual((tot[2], tot[3]), (50000, 50000)); self.assertIn("Contrôle débit = crédit : OK", tout_le_texte(ws)); self.assertIn("À CONFIRMER par la fiduciaire", ws["A2"].value)

    def test_soldes_d_ouverture_absents_ou_desequilibres_le_disent(self):
        gl.enregistrer_ouverture(self.fin, ANNEE, "2970", 2500000); ws = self.wb()["Soldes d'ouverture"]; self.assertIn("ÉCART de 5’000.00 CHF", tout_le_texte(ws))          # actif 50 000 ≠ passif 45 000
        b = self.wb()["Balance"]; self.assertIn("ÉCART", tout_le_texte(b))
        for n in ("1020", "2800", "2970"): gl.effacer_ouverture(self.fin, ANNEE, n)
        w = self.wb(); self.assertIn("Aucun solde d'ouverture", tout_le_texte(w["Soldes d'ouverture"])); self.assertIn("soldes d'ouverture ne sont pas saisis", tout_le_texte(w["Balance"]))

    # --- écritures datées avec pièce
    def test_chaque_ecriture_reelle_a_sa_piece_et_chaque_ecriture_prevue_dit_qu_elle_n_en_a_pas(self):
        w = self.wb(); ec = [r for r in lignes(w["Écritures"], 4) if isinstance(r[0], int)]; self.assertTrue(ec)
        for r in ec:
            self.assertRegex(r[1], r"^2026-\d\d-\d\d$")
            if r[2] == "Réel": self.assertTrue(r[8] and not r[8].startswith("Aucune"), r)
            else: self.assertEqual(r[8], export.PIECE_PREVUE)
        pieces = {r[8] for r in ec if r[2] == "Réel"}
        self.assertIn("Facture 2026-1", pieces); self.assertIn("Avoir NC-2026-9-1", pieces)                 # facture et avoir : leur propre numéro
        self.assertTrue(any(re.fullmatch(r"Relevé UBS du \d\d\.\d\d\.2026, réf\. banque F3-\d+", p) for p in pieces))      # mouvement UBS : date + référence de la banque

    def test_la_piece_n_est_jamais_un_identifiant_interne(self):
        w = self.wb(); pieces = " ".join(str(r[8]) for r in lignes(w["Écritures"], 4) if r[8]); self.assertNotRegex(pieces, r"\bid\b|mouvement|rapprochement|#\d")

    def test_une_piece_de_releve_ne_peut_pas_devenir_une_formule(self):
        os.remove(self.fin); self.prepare(camt=False); from tests import fixtures_fin_annee as fx
        from app.fin_annee.importation import service as releves
        e = [fx.ecriture("2026-10-05", -1000, libelle="x", nom="=cmd|' /C calc'!A0", ref_banque="=1+1"), fx.ecriture("2026-10-06", -1000, libelle="+HYPERLINK(1)", nom="@SUM(1)", ref_banque="@A1")]
        releves.importer(self.fin, fx.camt(fx.stmt(e, 1000000, "2026-10-01", "2026-10-31")))
        self.assertTrue(cs.importer_plan(self.fin, "Numéro;Libellé;PME\n10200;=HYPERLINK(1);1020\n".encode("utf-8"))["ok"]); w = self.wb()
        for ws in w.worksheets:
            for r in ws.iter_rows():
                for c in r: self.assertNotEqual(c.data_type, "f", (ws.title, c.coordinate, c.value))
        self.assertIn("=HYPERLINK(1)", [r[3] for r in lignes(w["Plan comptable"], 4) if r[0] == "1020"][0].replace("'", ""))

    # --- balance avant / après clôture
    def test_balance_equilibree_a_chaque_etape(self):
        self.taux(); b = lignes(self.wb()["Balance"], 4); t = [r for r in b if r[1] == "Totaux"][0]
        for j in range(6): self.assertAlmostEqual(t[2 + 2 * j], t[3 + 2 * j], places=2, msg=j)
        self.assertEqual((t[2], t[3]), (50000, 50000))          # ouverture : actif 50 000 = capital 20 000 + report 30 000

    def test_cloture_estimee_contient_l_impot_et_les_travaux_en_cours_et_rien_d_autre(self):
        self.taux(); g = self.g(); b = {r[0]: r for r in lignes(self.wb(g)["Balance"], 4) if r[0] and re.fullmatch(r"\d{4}", str(r[0]))}
        self.assertEqual((b["8900"][10], b["8900"][8], b["8900"][9], b["8900"][12]), (4220.72, None, None, 4220.72))           # impôt estimé : charge 8900 au débit, seulement APRÈS clôture
        self.assertEqual((b["2300"][11], b["2300"][13]), (4220.72, 4220.72))                                                      # impôts courus au crédit
        sources = {e.source for e in g["ecritures"] if e.source in export.CLOTURE}; self.assertEqual(sources, {"travaux_en_cours", "impot"})
        for n, r in b.items():
            if r[10] or r[11]: self.assertIn(n, ("1280", "3900", "8900", "2300"), n)
        self.assertEqual(b["6000"][8] and b["6000"][12], b["6000"][8])          # un compte hors clôture (le loyer) est identique avant et après

    def test_balance_avant_cloture_ne_contient_pas_l_impot_estime_et_le_resultat_apres_cloture_est_celui_du_compte_de_resultat(self):
        self.taux(); g = self.g(); b = [r for r in lignes(self.wb(g)["Balance"], 4) if r[0] and re.fullmatch(r"\d{4}", str(r[0]))]
        def net(r, i): return chf((r[i] or 0) - (r[i + 1] or 0))
        avant = -sum(net(r, 8) for r in b if r[0][0] in "3456789"); apres = -sum(net(r, 12) for r in b if r[0][0] in "3456789")
        self.assertEqual(apres, chf(25199.34) - chf(4220.72)); self.assertEqual(apres, chf(20978.62)); self.assertEqual(apres, g["etats"]["resultat"]["total"]["total"])          # après clôture : 25 199,34 − 4 220,72, calculé à la main
        self.assertEqual(avant, chf(25199.34) - g["travaux"]["variation"])          # avant clôture : sans l'impôt estimé et sans la variation des travaux en cours (qui est une écriture de clôture)

    def test_sans_taux_aucune_ecriture_d_impot_dans_la_balance(self):
        g = self.g(); b = {r[0]: r for r in lignes(self.wb(g)["Balance"], 4) if r[0] and re.fullmatch(r"\d{4}", str(r[0]))}; self.assertNotIn("8900", b); self.assertNotIn("2300", b)

    # --- estimation d'impôt
    def test_feuille_impot_marquee_estimation_avec_les_chiffres_calcules_a_la_main(self):
        self.taux(); ws = self.wb()["Impôt (estimation)"]; r = {x[0]: x for x in lignes(ws) if x[0]}
        self.assertIn("ESTIMATION", ws["A1"].value); self.assertIn("ni taxation", ws["A2"].value); self.assertIn("à vérifier", ws["A2"].value)
        self.assertEqual(r["État"][1], "Estimation calculée"); self.assertEqual(r["Taux sur le bénéfice (canton et commune)"][1], "11.5 %"); self.assertEqual(r["Taux sur le capital"][1], "0.5 ‰")
        for libelle, attendu in (("Impôt fédéral direct (estimation)", 1783.18), ("Impôt cantonal et communal sur le bénéfice (estimation)", 2412.54), ("Impôt sur le capital (estimation)", 25.00), ("Impôt total estimé", 4220.72),
                                 ("Acomptes versés (relevés UBS classés au compte 2208 + saisis à la main)", 1200.00), ("Reste à payer (estimation)", 3020.72), ("Bénéfice comptable avant impôt (estimation de l'exercice complet)", 25199.34)):
            self.assertEqual(r[libelle][1], attendu, libelle)

    def test_feuille_impot_sans_taux_dit_non_calcule_et_ne_donne_aucun_total(self):
        ws = self.wb()["Impôt (estimation)"]; r = {x[0]: x for x in lignes(ws) if x[0]}
        self.assertEqual(r["État"][1], "NON CALCULÉ"); self.assertIn("taux sur le bénéfice", r["État"][2]); self.assertNotIn("Impôt total estimé", r); self.assertNotIn("Reste à payer (estimation)", r)
        self.assertIn("ne pas utiliser comme estimation", tout_le_texte(ws))

    def test_l_impot_est_marque_estimation_dans_les_autres_feuilles_et_jamais_dans_la_colonne_reel(self):
        self.taux(); w = self.wb(); cr = {x[0]: x for x in lignes(w["Compte de résultat"], 4) if x[0]}
        self.assertEqual((cr["8900"][2], cr["8900"][3]), (0, -4220.72)); self.assertIn("impôt estimé", cr["8900"][1]); self.assertIn("après impôt estimé", w["Compte de résultat"]["A1"].value)
        self.assertIn("ESTIMATION", tout_le_texte(w["Compte de résultat"])); bil = {x[0]: x for x in lignes(w["Bilan"], 3) if x[0]}; self.assertIn("impôt estimé", bil["2300"][1])
        orig = [r for r in lignes(w["Écritures"], 4) if r[3] == "Impôt estimé (page Impôt)"]; self.assertEqual({r[2] for r in orig}, {"Prévu"}); self.assertEqual({r[8] for r in orig}, {export.PIECE_PREVUE})

    # --- lecture seule
    def test_l_export_ne_change_pas_un_octet_de_la_base_de_facturation_ni_ne_cree_de_fichier(self):
        self.taux(); avant = self.sha(self.db); fichiers = set(os.listdir(self.tmp)); self.wb(); self.assertEqual(self.sha(self.db), avant); self.assertEqual(set(os.listdir(self.tmp)), fichiers)


class RecetteFictive(unittest.TestCase):
    """Le parcours complet du propriétaire sur la copie fictive d'une année entière, un plan de fiduciaire FICTIF importé, puis l'export relu par outils/audit_export_fiduciaire.controles."""
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        cls.work = tempfile.mkdtemp(); cls.db = os.path.join(cls.work, "timebilling.db"); cls.fin = os.path.join(cls.work, "fin-annee.db"); os.environ["FIN_ANNEE_DB_PATH"] = cls.fin
        m.DB = cls.db; m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(cls.db)
        c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
            rc.parcours(cls.work, c, cls.db, cls.fin); cls.v = rc.verite()
            assert cs.importer_plan(cls.fin, audit.PLAN_FIDUCIAIRE_FICTIF)["ok"]
            cls.g = gl.construire(cls.fin, cls.db, rc.ANNEE, rc.AUJOURDHUI.isoformat())
        cls.octets = export.classeur(cls.g); cls.wb = load_workbook(io.BytesIO(cls.octets))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)
        for k in ("FIN_ANNEE_DB_PATH", "FIN_ANNEE_ENABLED"): os.environ.pop(k, None)
        for k, v in cls._env.items():
            if v is not None: os.environ[k] = v

    def test_tous_les_controles_de_l_outil_d_audit_passent_sur_la_copie_fictive(self):
        res = audit.controles(self.wb, self.g, self.v); self.assertGreaterEqual(len(res), 28)
        self.assertEqual([(lib, det) for lib, bon, det in res if not bon], [])

    def test_l_outil_d_audit_detecte_un_manque(self):
        """Garde-fou : le contrôle n'est pas complaisant. Un classeur sans pièces, sans numéros de fiduciaire ou sans la feuille Balance est refusé."""
        wb = load_workbook(io.BytesIO(self.octets)); ws = wb["Écritures"]
        for r in ws.iter_rows(min_row=4):
            r[8].value = None
        echecs = [lib for lib, bon, det in audit.controles(wb, self.g, self.v) if not bon]; self.assertTrue(any("pièce" in x for x in echecs), echecs)
        wb = load_workbook(io.BytesIO(self.octets)); del wb["Balance"]; self.assertTrue([lib for lib, bon, det in audit.controles(wb, self.g, None) if not bon])           # (la feuille manque : échec attendu, pas d'exception masquée)

    def test_verite_de_la_recette_reprise_dans_le_fichier(self):
        cr = {r[0]: r for r in lignes(self.wb["Compte de résultat"], 4) if r[0]}
        produits = sum(r[2] for n, r in cr.items() if n[0] == "3"); charges = -sum(r[2] for n, r in cr.items() if n[0] in "4567")
        self.assertEqual((chf(produits), chf(charges)), (self.v["produits_reels"], self.v["charges_reelles"]))
        imp_ = {r[0]: r for r in lignes(self.wb["Impôt (estimation)"]) if r[0]}; self.assertEqual(chf(imp_["Impôt total estimé"][1]), self.v["impot_total"]); self.assertEqual(chf(imp_["Reste à payer (estimation)"][1]), self.v["reste_a_payer"])

    def test_aucune_donnee_privee_dans_le_fichier_fictif(self):
        t = " ".join(tout_le_texte(ws) for ws in self.wb.worksheets); self.assertNotRegex(t, r"CH\d\d ?\d{4}"); self.assertIn("Fictif", t)


class AucunReseau(unittest.TestCase):
    def test_l_export_et_l_outil_d_audit_n_ouvrent_aucune_connexion(self):
        for nom in ("app/fin_annee/grandlivre/export.py", "outils/audit_export_fiduciaire.py"):
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), nom), encoding="utf-8") as f: src = f.read()
            for interdit in ("import requests", "urllib", "http.client", "socket", "smtplib", "subprocess"): self.assertNotIn(interdit, src, (nom, interdit))


if __name__ == "__main__":
    unittest.main()
