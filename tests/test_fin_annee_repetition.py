"""BFA-REPET : les constats de la répétition de la procédure de mise en production (docs/FIN-ANNEE-REPETITION.md) verrouillés en tests rapides :
  1. drapeau allumé, la base fin-annee.db est créée ET migrée au DÉMARRAGE de l'application (pas à la première ouverture d'un écran) ; drapeau absent : aucun fichier ;
  2. la restauration du JSON crée un fichier lisible par tous (0644) si on ne pose pas « umask 077 » ; avec umask 077 : 0600 ;
  3. schema.rollback() supprime les tables mais, sans effacement sécurisé des pages libres, les libellés restent lisibles dans le fichier : un VACUUM les efface ;
  4. la procédure écrite dit ces trois choses.
Bases jetables dans le dossier temporaire (aucune donnée réelle, aucun réseau).  Run:  python -m unittest tests.test_fin_annee_repetition
La répétition complète (serveur gunicorn local, sauvegardes, retours arrière, volume) est l'outil outils/repetition_fin_annee.py, qui n'est pas dans la suite."""
import os, shutil, sqlite3, subprocess, sys, tempfile, unittest

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-repet-boot.db"))
from app.fin_annee import sauvegarde, schema

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROCEDURE = os.path.join(ROOT, "docs", "FIN-ANNEE-MISE-EN-PRODUCTION.md")
MARQUEUR = "ZZ-MARQUEUR-FICTIF-ZZ"


def lire(chemin):
    with open(chemin, "rb") as f: return f.read()


def importer_application(dossier, drapeau):
    """Importe app.app dans un processus neuf (comme le démarrage du serveur), base de facturation dans `dossier`."""
    env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "SECRET_KEY": "k" * 40, "APP_PASSWORD": "mot-de-passe-de-test-123", "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "",
           "DB_PATH": os.path.join(dossier, "timebilling.db")}
    if drapeau: env["FIN_ANNEE_ENABLED"] = "1"
    return subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); import app.app" % ROOT], env=env, capture_output=True, text=True, timeout=120)


class Repetition(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); os.chmod(self.d, 0o700)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_drapeau_allume_la_base_est_creee_et_migree_au_demarrage(self):
        r = importer_application(self.d, True); self.assertEqual(r.returncode, 0, r.stderr[-300:])
        fin = os.path.join(self.d, "fin-annee.db")
        self.assertTrue(os.path.exists(fin), "fin-annee.db doit exister dès le démarrage, sans qu'aucun écran ne soit ouvert")
        self.assertEqual(schema.version(fin), schema.VERSION)
        self.assertEqual(oct(os.stat(fin).st_mode & 0o777), "0o600")

    def test_drapeau_absent_aucun_fichier(self):
        r = importer_application(self.d, False); self.assertEqual(r.returncode, 0, r.stderr[-300:])
        self.assertEqual(sorted(os.listdir(self.d)), ["timebilling.db"])

    def _json_fictif(self):
        src = os.path.join(self.d, "source.db"); schema.migrate(src)
        c = sqlite3.connect(src); c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES('marqueur',?)", (MARQUEUR,)); c.commit(); c.close()
        return sauvegarde.exporter(src)

    def test_restauration_sans_umask_lisible_par_tous_avec_umask_privee(self):
        js = self._json_fictif()
        for prefixe, attendu in (("umask 022", "0o644"), ("umask 077", "0o600")):
            cible = os.path.join(self.d, prefixe.replace(" ", ""), "fin-annee.db"); os.makedirs(os.path.dirname(cible))
            cmd = "%s; %s -c 'import sys; from app.fin_annee import sauvegarde; sauvegarde.restaurer(sys.argv[1], sys.stdin.buffer.read())' %s" % (prefixe, sys.executable, cible)     # comme dans le conteneur : répertoire de travail = code
            r = subprocess.run(["sh", "-c", cmd], input=js, capture_output=True, cwd=ROOT, env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr[-300:])
            with self.subTest(prefixe=prefixe): self.assertEqual(oct(os.stat(cible).st_mode & 0o777), attendu)
            c = sqlite3.connect("file:%s?mode=ro" % cible, uri=True); self.assertEqual(c.execute("SELECT valeur FROM fin_reglage WHERE cle='marqueur'").fetchone()[0], MARQUEUR); c.close()

    def test_rollback_sans_effacement_securise_laisse_les_libelles_puis_vacuum_les_efface(self):
        f = os.path.join(self.d, "fin-annee.db"); schema.migrate(f)
        c = sqlite3.connect(f); c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES('marqueur',?)", (MARQUEUR,)); c.commit(); c.close()
        c = sqlite3.connect(f, isolation_level=None); c.execute("PRAGMA secure_delete=0"); c.execute("BEGIN IMMEDIATE")      # SQLite sans effacement des pages libres (réglage de la bibliothèque de l'image)
        for x in schema.ROLLBACK_V12 + schema.ROLLBACK_V11 + schema.ROLLBACK_V10 + schema.ROLLBACK_V9 + schema.ROLLBACK_V8 + schema.ROLLBACK_V7 + schema.ROLLBACK_V6 + schema.ROLLBACK_V5 + schema.ROLLBACK_V4 + schema.ROLLBACK_V3 + schema.ROLLBACK_V2 + schema.ROLLBACK_V1: c.execute(x)
        c.execute("COMMIT"); c.close()
        self.assertEqual(schema.tables(f), [])
        self.assertIn(MARQUEUR.encode(), lire(f), "sans effacement sécurisé, le contenu des tables supprimées reste dans les pages libres")
        c = sqlite3.connect(f); c.execute("VACUUM"); c.close()
        self.assertNotIn(MARQUEUR.encode(), lire(f))

    def test_la_procedure_ecrite_dit_ces_trois_choses(self):
        with open(PROCEDURE, encoding="utf-8") as f: t = f.read()
        self.assertIn("au démarrage", t); self.assertIn("umask 077", t); self.assertIn("VACUUM", t)
        self.assertNotIn("créée à la **première ouverture**", t)


if __name__ == "__main__":
    unittest.main()
