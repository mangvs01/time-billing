"""BILL-RC50-REPETITION : l'outil outils/repeter_migration_rc50.py est lancé (processus neuf) sur une base de test GÉNÉRÉE (facturation fictive, aucune donnée réelle, aucun réseau) ;
il doit se terminer par « CONFORME » (code 0) avec les contrôles essentiels : schéma de facturation inchangé, comptes de lignes identiques, drapeau éteint par défaut (404), montée de
chaque état antérieur, retour arrière.  Run:  python -m unittest tests.test_fin_annee_repeter_migration_rc50"""
import os, re, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTIL = os.path.join(ROOT, "outils", "repeter_migration_rc50.py")


class RepeterMigrationRc50(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        cls.r = subprocess.run([sys.executable, "-I", OUTIL], env=env, capture_output=True, text=True, timeout=550, cwd=ROOT)

    def test_conforme_code_zero(self):
        self.assertEqual(self.r.returncode, 0, self.r.stdout[-1500:] + self.r.stderr[-500:])
        self.assertIn("CONFORME", self.r.stdout.splitlines()[-1]); self.assertNotIn("ÉCHEC", self.r.stdout)

    def test_controles_essentiels_presents(self):
        for code in ("A1", "B2", "B3", "C3", "D1", "D2", "D3", "D4", "E1", "E3", "E5", "F1", "F3", "F4"):
            self.assertRegex(self.r.stdout, r"OK +%s " % code)
        self.assertIsNotNone(re.search(r"\d+ contrôles, 0 échec", self.r.stdout))

    def test_aucune_base_reelle_ni_reseau(self):
        src = open(OUTIL, encoding="utf-8").read()
        for mot in ("http://", "https://", "requests", "urllib", "socket", "docker"): self.assertNotIn(mot, src.replace("docker-compose.yml", "").replace("Dockerfile", "").replace("conteneur", ""))
        self.assertNotIn("/opt/", src.replace('startswith(("/opt/"', "")) 


if __name__ == "__main__":
    unittest.main()
