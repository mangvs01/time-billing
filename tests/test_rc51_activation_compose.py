"""rc51 — choix n° 6 du propriétaire (24/11/2026, page « fin-annee-activation ») : allumage préparé. Le service ne reçoit que les variables listées une à une dans le fichier
compose : sans la ligne FIN_ANNEE_ENABLED, un FIN_ANNEE_ENABLED=1 écrit dans le .env n'arriverait jamais à l'application. Les fichiers compose de PRODUCTION et de STAGING transmettent
donc la variable, avec une valeur vide par défaut (variable absente ou vide = ÉTEINT) ; aucun fichier du dépôt ne l'allume. Lecture des fichiers et de l'application seulement :
aucun conteneur, aucun .env réel, aucun réseau.   Run:  python -m unittest tests.test_rc51_activation_compose"""
import os, re, shutil, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COMPOSE = (os.path.join("procedure", "docker-compose.prod.yml"), os.path.join("procedure", "docker-compose.staging.yml"))


def lire(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f: return f.read()


def sans_commentaires(texte): return "\n".join(l.split("#", 1)[0] for l in texte.splitlines())


def valeur_compose(gabarit, env):
    """Interpolation de compose pour la forme ${VAR:-défaut} (seule forme utilisée ici) : défaut si VAR est absente OU vide."""
    def rempl(mt): return env.get(mt.group(1)) or mt.group(2)
    return re.sub(r"\$\{([A-Z_]+):-([^}]*)\}", rempl, gabarit)


class TransmissionDuDrapeau(unittest.TestCase):
    def test_production_et_staging_transmettent_la_variable_vide_par_defaut(self):
        for rel in COMPOSE:
            texte = lire(rel)
            lignes = [l for l in texte.splitlines() if l.strip().startswith("FIN_ANNEE_ENABLED:")]
            self.assertEqual(len(lignes), 1, "%s : FIN_ANNEE_ENABLED doit figurer une seule fois" % rel)
            self.assertRegex(lignes[0], r"^      FIN_ANNEE_ENABLED: \$\{FIN_ANNEE_ENABLED:-\}(\s|$)", rel)              # 6 espaces (sous « environment: »), valeur par défaut vide
            self.assertEqual(texte.count("\n    environment:\n"), 1, rel)
            env = texte.split("\n    environment:\n", 1)[1].split("\n    volumes:", 1)[0]
            self.assertIn("FIN_ANNEE_ENABLED:", env, "%s : la ligne est DANS le bloc environment du service" % rel)
            self.assertIn("DB_PATH: /data/timebilling.db", env, rel)
            self.assertNotIn("FIN_ANNEE_DB_PATH", texte, "%s : la base séparée reste à côté de DB_PATH, dans le volume ./data:/data" % rel)
            self.assertIn("- ./data:/data", texte, rel)

    def test_valeur_recue_selon_le_env(self):
        from app import fin_annee
        ligne = [l for l in lire(COMPOSE[0]).splitlines() if l.strip().startswith("FIN_ANNEE_ENABLED:")][0].split("#")[0]
        gabarit = ligne.split(":", 1)[1].strip()
        for env_fichier, allume in (({}, False), ({"FIN_ANNEE_ENABLED": ""}, False), ({"FIN_ANNEE_ENABLED": "1"}, True), ({"FIN_ANNEE_ENABLED": "0"}, False), ({"FIN_ANNEE_ENABLED": "non"}, False)):
            recu = valeur_compose(gabarit, env_fichier)
            with self.subTest(env=env_fichier), mock.patch.dict(os.environ, {"FIN_ANNEE_ENABLED": recu}):
                self.assertEqual(fin_annee.enabled(), allume, "valeur reçue par le conteneur : %r" % recu)

    def test_aucun_fichier_du_depot_n_allume_le_module(self):
        for rel in ("Dockerfile", "docker-compose.yml") + COMPOSE:
            self.assertNotRegex(sans_commentaires(lire(rel)), r"FIN_ANNEE_ENABLED\s*[:=]\s*['\"]?(1|true|oui|yes)", rel)
        self.assertNotIn("FIN_ANNEE_ENABLED", lire("Dockerfile")); self.assertNotIn("FIN_ANNEE_ENABLED", lire("docker-compose.yml"))       # fichier compose de développement : inchangé (contrôle B4 de outils/repeter_migration_rc50.py)
        for nom in os.listdir(os.path.join(ROOT, "procedure")):
            if nom.endswith((".conf", ".example", ".sh")): self.assertNotRegex(sans_commentaires(lire(os.path.join("procedure", nom))), r"FIN_ANNEE_ENABLED\s*=\s*['\"]?1", nom)

    def test_variable_vide_application_eteinte_et_aucun_fichier_cree(self):
        """Ce que reçoit le conteneur quand le .env ne dit rien : FIN_ANNEE_ENABLED="" -> /fin-annee répond 404 partout, aucun fichier fin-annee.db."""
        import app.app as m
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.dict(os.environ, {"FIN_ANNEE_ENABLED": "", "FIN_ANNEE_DB_PATH": os.path.join(d, "fin-annee.db")}):
            c = m.APP.test_client()
            for meth, u in (("get", "/fin-annee"), ("get", "/fin-annee/vue-ensemble"), ("post", "/fin-annee/releves/importer"), ("get", "/fin-annee/sauvegarde.json")):
                self.assertEqual(getattr(c, meth)(u).status_code, 404, u)
            self.assertFalse(os.path.exists(os.path.join(d, "fin-annee.db")))


if __name__ == "__main__":
    unittest.main()
