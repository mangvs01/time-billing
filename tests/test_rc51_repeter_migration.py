"""BILL-RC51-PREPARER : l'outil outils/repeter_migration_rc51.py (migration rc50 -> rc51 sur une base FICTIVE, code rc50 extrait de l'historique git) est lancé dans un processus neuf ;
il doit se terminer par « CONFORME » (code 0) avec les contrôles essentiels : aucune différence de schéma de la base de facturation, drapeau éteint = rc50 (pages, PDF, 404, aucun
fin-annee.db), drapeau allumé = fin-annee.db créée et migrée au démarrage, retour au code rc50.
Le code rc50 vient de `git archive` : quand la suite tourne dans une copie figée SANS dépôt git (outils/preparer_release.py), le test est ignoré, explicitement.
Run:  python -m unittest tests.test_rc51_repeter_migration"""
import os, re, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTIL = os.path.join(ROOT, "outils", "repeter_migration_rc51.py")


def depot_avec_rc50():
    """Vrai seulement si ROOT est la racine d'un dépôt git qui contient le commit de rc50 (une copie figée n'a pas de .git ; un dépôt PARENT ne compte pas)."""
    try:
        top = subprocess.run(["git", "-C", ROOT, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=30)
        if top.returncode or os.path.realpath(top.stdout.strip()) != os.path.realpath(ROOT): return False
        return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", "be77084^{commit}"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError): return False


@unittest.skipUnless(depot_avec_rc50(), "copie sans dépôt git (ou sans le commit be77084 de rc50) : le code rc50 ne peut pas être extrait")
class RepeterMigrationRc51(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        cls.r = subprocess.run([sys.executable, "-I", OUTIL], env=env, capture_output=True, text=True, timeout=550, cwd=ROOT)

    # BILL-RC52-PREPARER (28.11.2026) : ÉCHECS ATTENDUS, consignés en `expectedFailure` comme les 5 échecs attendus du projet. L'outil rc51 (non modifié : il documente une release
    # déjà relue et mise en ligne) compare PAR CONSTRUCTION le code de CE dépôt à rc50 (be77084) et exige « aucune différence » ; depuis rc52 le dépôt porte la version 9.2-rc52 (A2,
    # B1, C1), le déclencheur credit_ops_within_note réécrit (A3, B4, D6, E5) et l'aide « AUTRES » des écrans de l'accueil (C2) : ces contrôles échouent, c'est voulu. La migration
    # en vigueur (rc51 -> rc52) est répétée par outils/repeter_migration_rc52.py (tests.test_rc52_repeter_migration). Le 3e test (aucune base réelle, aucun réseau) reste exigé.
    @unittest.expectedFailure
    def test_conforme_code_zero(self):
        self.assertEqual(self.r.returncode, 0, self.r.stdout[-2000:] + self.r.stderr[-500:])
        self.assertIn("CONFORME", self.r.stdout.splitlines()[-1]); self.assertNotIn("ÉCHEC", self.r.stdout)

    @unittest.expectedFailure
    def test_controles_essentiels_presents(self):
        for code in ("A1", "A3", "A6", "B2", "B3", "B4", "B5", "B6", "C1", "C2", "C3", "D2", "D3", "D6", "D8", "E1", "E3", "E4", "E5", "E6"):
            self.assertRegex(self.r.stdout, r"OK +%s " % code)
        self.assertIsNotNone(re.search(r"\d+ contrôles, 0 échec", self.r.stdout))

    def test_aucune_base_reelle_ni_reseau(self):
        src = open(OUTIL, encoding="utf-8").read()
        for mot in ("http://", "https://", "requests", "urllib", "socket", "docker ", "/opt/time-billing", ".env"): self.assertNotIn(mot, src)
        self.assertIn('startswith(("/opt/", "/data"))', src)          # le dossier de travail ne peut être ni dans le dépôt, ni sous /opt, ni sous /data


if __name__ == "__main__":
    unittest.main()
