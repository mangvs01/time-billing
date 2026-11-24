"""BFA-MOBILE : garde-fous de non-régression du passage téléphone / accessibilité des écrans « Fin d'année » (sans navigateur ; le contrôle complet à 390 et 1280 px, en clair et en sombre,
avec axe-core, est outils/audit_mobile_fin_annee.py). Données fictives, aucun réseau.
Run:  python -m unittest tests.test_fin_annee_mobile"""
import glob, os, re, shutil, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-mobile-boot.db"))
import app.app as m
from tests import recette_fin_annee as rc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GABARITS = sorted(glob.glob(os.path.join(ROOT, "app", "templates", "fin_annee*.html")))
ECRANS = ["/fin-annee/vue-ensemble?annee=2026", "/fin-annee", "/fin-annee/paiements", "/fin-annee/comptes", "/fin-annee/grand-livre?annee=2026", "/fin-annee/impot?annee=2026", "/fin-annee/tresorerie", "/fin-annee/et-si?annee=2026"]


def lire(chemin):
    with open(chemin, encoding="utf-8") as f: return f.read()


class GabaritsStatiques(unittest.TestCase):
    def test_chaque_en_tete_de_tableau_porte_scope_col(self):
        for f in GABARITS:
            for tab in re.findall(r"<table\b[^>]*>.*?</table>", lire(f), re.S):
                ligne = re.search(r"<tr(?:\s[^>]*)?>.*?</tr>", tab, re.S).group(0)
                for th in re.findall(r"<th\b[^>]*>", ligne):
                    self.assertIn('scope="col"', th, "%s : %s" % (os.path.basename(f), th))

    def test_aucun_select_sans_etiquette(self):
        for f in GABARITS:
            s = lire(f)
            for sel in re.findall(r"<select\b[^>]*>", s):
                if "{{id}}" in sel:        # macro de choix de compte : l'étiquette est un paramètre
                    self.assertIn("aria-label", sel, os.path.basename(f))

    def test_le_selecteur_de_correction_des_classements_a_un_nom_accessible(self):
        s = lire(os.path.join(ROOT, "app", "templates", "fin_annee_comptes.html"))
        self.assertIn("'Autre compte pour le mouvement du '", s)

    def test_menu_fin_annee_regles_mobiles(self):
        css = lire(os.path.join(ROOT, "app", "templates", "_fin_annee_nav.html"))
        for motif in ("min-height:44px", "font-variant-numeric:tabular-nums", "table.cards tr:first-child{display:block;position:absolute", "overflow-x:auto", "td.num"):
            self.assertIn(motif, css)
        # l'en-tête de colonne n'est plus retiré de l'arbre d'accessibilité en mode cartes
        self.assertNotIn("table.cards tr:first-child{display:none", css)


class EcransRendus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        cls.work = tempfile.mkdtemp(); os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(cls.work, "fin-annee.db")
        m.DB = os.path.join(cls.work, "timebilling.db"); m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(m.DB)
        cls.c = m.APP.test_client(); assert cls.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI): rc.parcours(cls.work, cls.c, m.DB, os.environ["FIN_ANNEE_DB_PATH"], log=lambda *a: None)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)
        for k in ("FIN_ANNEE_DB_PATH", "FIN_ANNEE_ENABLED"): os.environ.pop(k, None)
        for k, v in cls._env.items():
            if v is not None: os.environ[k] = v

    def page(self, url):
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
            r = self.c.get(url); self.assertEqual(r.status_code, 200, url); return r.get_data(as_text=True)

    def test_toutes_les_pages_ont_des_en_tetes_avec_scope_et_le_menu_mobile(self):
        for u in ECRANS:
            h = self.page(u)
            self.assertIn('id="finNav"', h, u)
            for th in re.findall(r"<table\b[^>]*>\s*<tr[^>]*>(.*?)</tr>", h, re.S):
                for t in re.findall(r"<th\b[^>]*>", th): self.assertIn("scope=", t, u)

    def test_colonnes_de_montants_marquees_pour_l_alignement_a_droite(self):
        h = self.page("/fin-annee/grand-livre?annee=2026")
        self.assertRegex(h, r'<th scope="col" class="num">Réel')
        self.assertRegex(h, r'<td class="num nw" data-label="Réel">')
        h = self.page("/fin-annee/paiements")
        self.assertRegex(h, r'<th scope="col" class="num">Reste à payer')


if __name__ == "__main__":
    unittest.main()
