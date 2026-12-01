"""BILL-RC52-PREPARER : l'outil outils/repeter_migration_rc52.py (migration rc51 -> rc52 sur une base FICTIVE, code rc51 extrait de l'historique git) est lancé dans un processus neuf ;
il doit se terminer par « CONFORME » (code 0) avec les contrôles essentiels : un seul objet de schéma différent (le déclencheur credit_ops_within_note), aucune donnée modifiée,
écrans identiques à rc51 sauf l'aide sous le champ « AUTRES », PDF sans remise identiques, fin-annee.db intacte, brouillon avec remise dans l'ordre du propriétaire, retour à rc51.
Le code rc51 vient de `git archive` : quand la suite tourne dans une copie figée SANS dépôt git (outils/preparer_release.py), le test est ignoré, explicitement.
Run:  python -m unittest tests.test_rc52_repeter_migration"""
import os, re, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTIL = os.path.join(ROOT, "outils", "repeter_migration_rc52.py")
RC51 = "fa3370f"


def depot_avec_rc51():
    """Vrai seulement si ROOT est la racine d'un dépôt git qui contient le commit de rc51 (une copie figée n'a pas de .git ; un dépôt PARENT ne compte pas)."""
    try:
        top = subprocess.run(["git", "-C", ROOT, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=30)
        if top.returncode or os.path.realpath(top.stdout.strip()) != os.path.realpath(ROOT): return False
        return subprocess.run(["git", "-C", ROOT, "cat-file", "-e", RC51 + "^{commit}"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError): return False


@unittest.skipUnless(depot_avec_rc51(), "copie sans dépôt git (ou sans le commit fa3370f de rc51) : le code rc51 ne peut pas être extrait")
class RepeterMigrationRc52(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        cls.r = subprocess.run([sys.executable, "-I", OUTIL], env=env, capture_output=True, text=True, timeout=550, cwd=ROOT)

    # BILL-RC54-GL (01.12.2026) : ÉCHECS ATTENDUS, consignés en `expectedFailure` comme pour tests.test_rc51_repeter_migration. L'outil rc52 (non modifié : il documente
    # une release déjà relue et mise en ligne) compare PAR CONSTRUCTION le code de CE dépôt à la version littérale 9.2-rc52 (A2, B1, C1) et aux écrans / à la base de rc51 ;
    # depuis rc53 le dépôt porte une autre version, et depuis rc54 fin-annee.db migre en v9 (B6, B7) et Fin d'année a trois onglets de plus (C3, E4) : ces contrôles échouent,
    # c'est voulu (déjà le cas à 3eb06b6 = rc53). Le 3e test (aucune base réelle, aucun réseau) reste exigé. Une répétition de la migration en vigueur est à écrire pour la
    # release suivante (décision du superviseur).
    @unittest.expectedFailure
    def test_conforme_code_zero(self):
        self.assertEqual(self.r.returncode, 0, self.r.stdout[-2000:] + self.r.stderr[-500:])
        self.assertIn("CONFORME", self.r.stdout.splitlines()[-1]); self.assertNotIn("ÉCHEC", self.r.stdout)

    @unittest.expectedFailure
    def test_controles_essentiels_presents(self):
        for code in ("A1", "A3", "A4", "A5", "A7", "B2", "B3", "B4", "B5", "B6", "B7", "C1", "C2", "C3", "C4", "C5", "C6", "E1", "E2", "E3", "E4", "E5"):
            self.assertRegex(self.r.stdout, r"OK +%s " % code)
        self.assertIsNotNone(re.search(r"\d+ contrôles, 0 échec", self.r.stdout))
        # l'attendu EXACT : un seul objet de schéma différent, et c'est le déclencheur du plafond des notes de crédit
        self.assertIn("[('trigger', 'credit_ops_within_note')]", self.r.stdout.split("OK     B2 ")[1].splitlines()[0])

    def test_aucune_base_reelle_ni_reseau(self):
        src = open(OUTIL, encoding="utf-8").read()
        for mot in ("http://", "https://", "requests", "urllib", "socket", "docker ", "/opt/time-billing", ".env"): self.assertNotIn(mot, src)
        self.assertIn('startswith(("/opt/", "/data"))', src)          # le dossier de travail ne peut être ni dans le dépôt, ni sous /opt, ni sous /data


if __name__ == "__main__":
    unittest.main()
