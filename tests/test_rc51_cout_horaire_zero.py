"""rc51 — choix n° 4 du propriétaire (24/11/2026, page « fin-annee-activation ») : une heure travaillée mais pas encore facturée vaut ZÉRO au bilan tant que personne n'a saisi de coût
horaire. On vérifie la valeur PAR DÉFAUT, sans jamais appeler regler_cout_horaire : base neuve (migration seule, puis première ouverture par l'application), grand livre avec des heures
non facturées (le scénario fictif en compte 40 : sans elles, le contrôle ne prouverait rien), écran Grand livre. Données SYNTHÉTIQUES, bases jetables, aucun réseau.
Run:  python -m unittest tests.test_rc51_cout_horaire_zero"""
import html, os, re, unittest

from tests import test_fin_annee_grandlivre as t4
from tests.test_fin_annee_grandlivre import m, schema, gl, chf

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CoutHoraireZeroParDefaut(t4.Base):
    def reglage(self): return self.sql("SELECT valeur FROM fin_reglage WHERE cle='cout_horaire'")

    def test_base_neuve_aucun_reglage_et_valeur_zero(self):
        schema.migrate(self.fin)
        self.assertEqual(self.reglage(), [], "la migration ne pose aucune valeur"); self.assertEqual(gl.cout_horaire(self.fin), 0)

    def test_premiere_ouverture_par_l_application_ne_pose_aucune_valeur(self):
        os.environ["FIN_ANNEE_DB_PATH"] = self.fin
        c = m.APP.test_client(); self.assertEqual(c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        for u in ("/fin-annee", "/fin-annee/vue-ensemble", "/fin-annee/grand-livre", "/fin-annee/impot", "/fin-annee/tresorerie"): self.assertEqual(c.get(u).status_code, 200, u)
        self.assertTrue(os.path.exists(self.fin)); self.assertEqual(self.reglage(), []); self.assertEqual(gl.cout_horaire(self.fin), 0)

    def test_heures_non_facturees_valent_zero_au_bilan_sans_reglage(self):
        self.prepare(); g = self.g(); t = g["travaux"]
        self.assertEqual(float(t["heures"]), 40.0, "le scénario a bien des heures non facturées (16 h mandat A + 24 h mandat C)")
        self.assertEqual(t["vente"], chf(3250), "leur valeur de vente existe, mais à titre d'information seulement")
        self.assertEqual((t["cout_horaire"], t["valeur"], t["variation"]), (0, 0, 0))
        self.assertEqual(self.lignes(g, "travaux_en_cours"), [], "aucune écriture de travaux en cours : aucun bénéfice latent")
        self.assertEqual(self.solde(g, "1280"), {"reel": 0, "prevu": 0}, "compte 1280 (travaux en cours) à zéro")

    def test_l_ecran_grand_livre_montre_zero_et_un_champ_vide(self):
        self.prepare(); os.environ["FIN_ANNEE_DB_PATH"] = self.fin
        c = m.APP.test_client(); self.assertEqual(c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        r = c.get("/fin-annee/grand-livre?annee=2026"); self.assertEqual(r.status_code, 200); t = html.unescape(r.get_data(as_text=True))
        champ = re.search(r'<input id="coutHoraire"[^>]*>', t).group(0)
        self.assertIn('placeholder="0"', champ); self.assertIn('value=""', champ)
        self.assertIn("Par défaut le coût horaire est 0", t)
        self.assertRegex(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", t)), r"au coût : 0,00 CHF par heure × heures restant à facturer au 31\.12 = 0,00 CHF \(compte 1280\)")
        self.assertEqual(self.reglage(), [])

    def test_aucun_code_ne_pose_une_autre_valeur_par_defaut(self):
        """Seul l'écran Grand livre (une saisie de la personne) appelle regler_cout_horaire ; la valeur lue vaut 0 quand rien n'est saisi ou quand la valeur stockée est illisible."""
        appels = []
        for d, _, fs in os.walk(os.path.join(ROOT, "app")):
            for f in fs:
                if f.endswith(".py"):
                    p = os.path.join(d, f); src = open(p, encoding="utf-8").read()
                    appels += [os.path.relpath(p, ROOT) for _ in re.findall(r"regler_cout_horaire\(", src)]
        self.assertEqual(sorted(appels), ["app/fin_annee/grandlivre/service.py", "app/fin_annee/web.py"])          # la définition, et la route POST de l'écran
        schema.migrate(self.fin)
        c = __import__("sqlite3").connect(self.fin); c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES('cout_horaire','abc')"); c.commit(); c.close()
        self.assertEqual(gl.cout_horaire(self.fin), 0)


if __name__ == "__main__":
    unittest.main()
