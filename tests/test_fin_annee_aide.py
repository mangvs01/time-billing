"""BFA-AIDE : l'aide contextuelle repliée « À quoi sert cet écran ? » est présente sur CHAQUE écran « Fin d'année », courte (2 à 3 phrases), en français simple, accessible (details/summary natifs),
et n'a touché ni les calculs ni la facturation (empreinte métier identique avant / après le rendu de tous les écrans). Contrôle à 390 et 1280 px dans un navigateur : outils/capture_fin_annee_aide.py.
Données fictives, aucun réseau.
Run:  python -m unittest tests.test_fin_annee_aide"""
import glob, os, re, shutil, sqlite3, subprocess, sys, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-aide-boot.db"))
import app.app as m
from tests import recette_fin_annee as rc, fixtures_fin_annee as fx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TPL = os.path.join(ROOT, "app", "templates")
# gabarit -> clé de l'aide ; la liste doit couvrir TOUS les gabarits fin_annee*.html
CLES = {"fin_annee.html": "releves", "fin_annee_ensemble.html": "ensemble", "fin_annee_paiements.html": "paiements", "fin_annee_comptes.html": "comptes", "fin_annee_comptes_apercu.html": "apercu",
        "fin_annee_grand_livre.html": "grand_livre", "fin_annee_impot.html": "impot", "fin_annee_tresorerie.html": "tresorerie", "fin_annee_et_si.html": "et_si",
        # BILL-RC54 : écrans ajoutés (À classer, Tiers et règles, un mouvement, Bilan de l'an dernier)
        "fin_annee_classement.html": "classement", "fin_annee_tiers.html": "tiers", "fin_annee_mouvement.html": "mouvement", "fin_annee_anterieur.html": "anterieur",
        "fin_annee_relecture.html": "relecture",                                                     # BILL-RC54-RELECTURE
        "fin_annee_categories.html": "categories",                                                   # BILL-CATEGORIES-COULEUR
        "fin_annee_arbitrage.html": "arbitrage"}                                                     # BILL-REVENUS-ENCAISSEMENT
ECRANS = {"ensemble": "/fin-annee/vue-ensemble?annee=2026", "releves": "/fin-annee", "paiements": "/fin-annee/paiements", "comptes": "/fin-annee/comptes", "grand_livre": "/fin-annee/grand-livre?annee=2026",
          "impot": "/fin-annee/impot?annee=2026", "tresorerie": "/fin-annee/tresorerie", "et_si": "/fin-annee/et-si?annee=2026",
          "classement": "/fin-annee/classement", "tiers": "/fin-annee/tiers", "anterieur": "/fin-annee/exercices-precedents",      # BILL-RC54
          "relecture": "/fin-annee/relecture",                                                                  # BILL-RC54-RELECTURE
          "categories": "/fin-annee/categories?genre=annee&p=2026",                                             # BILL-CATEGORIES-COULEUR
          "arbitrage": "/fin-annee/factures-a-arbitrer?annee=2026"}                                             # BILL-REVENUS-ENCAISSEMENT
# mots de jargon qui n'ont rien à faire dans une aide pour un non-spécialiste
JARGON = ("camt", "iban", "json", "csv", "xml", "api", "sql", "base de données", "algorithme", "token", "schéma", "migration", "empreinte", "[s]", "[e]", "bfa", "vt.")


def lire(chemin):
    with open(chemin, encoding="utf-8") as f: return f.read()


def textes_aide():
    s = lire(os.path.join(TPL, "_fin_annee_aide.html"))
    return dict(re.findall(r"'([a-z_]+)':\s*\"((?:[^\"\\]|\\.)*)\"", s))


class GabaritsStatiques(unittest.TestCase):
    def test_tous_les_gabarits_fin_annee_incluent_l_aide_avec_la_bonne_cle(self):
        trouves = {os.path.basename(f) for f in glob.glob(os.path.join(TPL, "fin_annee*.html"))}
        self.assertEqual(trouves, set(CLES), "un écran Fin d'année a été ajouté ou retiré : mettre à jour l'aide ET ce test")
        for f, cle in CLES.items():
            s = lire(os.path.join(TPL, f))
            self.assertEqual(s.count('{% include "_fin_annee_aide.html" %}'), 1, f)
            self.assertIn("{% with aide_cle='" + cle + "' %}", s, f)

    def test_un_texte_par_ecran_et_pas_un_de_plus(self):
        self.assertEqual(set(textes_aide()), set(CLES.values()))

    def test_chaque_texte_est_court_et_simple(self):
        for cle, t in textes_aide().items():
            phrases = re.findall(r"[^.!?]+[.!?]", t.replace("…", "").replace("31.12", "31/12"))
            self.assertTrue(2 <= len(phrases) <= 3, "%s : %d phrases" % (cle, len(phrases)))
            self.assertLessEqual(len(t.split()), 56, "%s : trop long pour une aide" % cle)
            bas = t.lower()
            for mot in JARGON: self.assertNotIn(mot, bas, "%s : jargon « %s »" % (cle, mot))

    def test_les_ecrans_estimes_le_disent_et_les_autres_disent_qu_il_n_y_a_pas_d_estimation(self):
        t = textes_aide()
        for cle in ("ensemble", "grand_livre", "impot", "tresorerie", "et_si"): self.assertRegex(t[cle].lower(), r"estim|projection|prévision", cle)
        for cle in ("ensemble", "impot", "et_si"): self.assertIn("estimation", t[cle].lower(), cle)
        for cle in ("releves", "paiements", "apercu"): self.assertIn("n'est estimé", t[cle], cle)
        self.assertIn("projections", t["grand_livre"]); self.assertIn("prévision", t["tresorerie"])

    def test_aide_accessible_details_summary_natifs_sans_script(self):
        a = lire(os.path.join(TPL, "_fin_annee_aide.html"))
        self.assertIn('<details class="fa-aide" id="finAide"', a); self.assertIn("<summary>À quoi sert cet écran ?</summary>", a)
        self.assertNotIn("<script", a); self.assertNotRegex(a, r"<details[^>]*\sopen")      # repliée par défaut
        css = lire(os.path.join(TPL, "_fin_annee_nav.html"))
        self.assertIn(".fa-aide>summary:focus-visible{outline", css)                             # focus clavier visible
        self.assertIn("main details>summary{display:list-item;min-height:44px", css)           # cible tactile >= 44 px sur téléphone (règle BFA-MOBILE, s'applique à l'aide)


class EcransRendus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        cls.work = tempfile.mkdtemp(); os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(cls.work, "fin-annee.db")
        m.DB = os.path.join(cls.work, "timebilling.db"); m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(m.DB)
        cls.c = m.APP.test_client(); assert cls.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI): rc.parcours(cls.work, cls.c, m.DB, os.environ["FIN_ANNEE_DB_PATH"], log=lambda *a: None)
        cls.avant = os.path.join(cls.work, "avant.db"); cls._copie(m.DB, cls.avant)

    @staticmethod
    def _copie(src, dst):
        a = sqlite3.connect(src); b = sqlite3.connect(dst); a.backup(b); a.close(); b.close()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)
        for k in ("FIN_ANNEE_DB_PATH", "FIN_ANNEE_ENABLED"): os.environ.pop(k, None)
        for k, v in cls._env.items():
            if v is not None: os.environ[k] = v

    def page(self, url):
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
            r = self.c.get(url); self.assertEqual(r.status_code, 200, url); return r.get_data(as_text=True)

    def controle(self, cle, h, url):
        self.assertEqual(h.count('id="finAide"'), 1, url)
        d = re.search(r'<details class="fa-aide" id="finAide" data-ecran="([a-z_]+)">(.*?)</details>', h, re.S)
        self.assertIsNotNone(d, url); self.assertEqual(d.group(1), cle, url)
        self.assertNotIn(" open", d.group(0).split(">")[0], url)                              # repliée par défaut
        self.assertIn("<summary>À quoi sert cet écran ?</summary>", d.group(2), url)
        corps = re.search(r"<p>(.*?)</p>", d.group(2), re.S).group(1)
        import html
        self.assertEqual(html.unescape(corps), textes_aide()[cle].replace('\\"', '"'), url)
        self.assertLess(h.index('id="finNav"'), h.index('id="finAide"'), "l'aide vient juste après le menu : " + url)

    def test_l_aide_est_sur_chaque_ecran_rendu(self):
        for cle, u in ECRANS.items(): self.controle(cle, self.page(u), u)

    def test_l_aide_est_aussi_sur_l_ecran_d_erreur_et_apres_un_import(self):
        # le résultat d'un import (POST) réaffiche l'écran « Relevés UBS » : l'aide doit y être aussi
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
            chemin = os.path.join(self.work, "faux.xml")
            with open(chemin, "wb") as w: w.write(b"pas un releve")
            with open(chemin, "rb") as f: r = self.c.post("/fin-annee/releves/importer", data={"releve": (f, "faux.xml")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200); self.controle("releves", r.get_data(as_text=True), "POST importer")

    def test_apercu_du_plan_de_la_fiduciaire_porte_l_aide(self):
        src = os.path.join(ROOT, "tests", "fixtures", "plan_fictifs", "abacus-fr-windows1252-classe-type-tva-pied.csv")
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI), open(src, "rb") as f:
            r = self.c.post("/fin-annee/comptes/plan/apercu", data={"plan": (f, "abacus.csv")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200); h = r.get_data(as_text=True); self.assertIn("Voici ce que j'ai compris", h); self.controle("apercu", h, "apercu")

    def test_empreinte_metier_identique_apres_le_rendu_de_tous_les_ecrans(self):
        for u in ECRANS.values(): self.page(u)
        apres = os.path.join(self.work, "apres.db"); self._copie(m.DB, apres)
        for f in (self.avant, apres):        # le seul mémo écrit par une visite : l'heure du dernier rappel QR, étranger à la facturation
            x = sqlite3.connect(f); x.execute("DELETE FROM settings WHERE key='qr_rappel_dernier'"); x.commit(); x.close()
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "outils", "empreinte_metier.py"), "comparer", self.avant, apres], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
