"""BFA-F0 : fondations de « Fin d'année » — drapeau FIN_ANNEE_ENABLED éteint par défaut, base séparée fin-annee.db (tables fin_*), migration additive et retour arrière,
écran vide derrière la connexion, journal sans donnée financière, aucun appel réseau dans le module.
Données SYNTHÉTIQUES, bases jetables dans un dossier temporaire. Run:  python -m unittest tests.test_fin_annee
"""
import ast, glob, os, re, sqlite3, unittest

from app import fin_annee
from app.fin_annee import schema, journal
from tests.test_qr_bill_option import Option, m

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def octets(p):
    with open(p, "rb") as f: return f.read()


def texte(p):
    with open(p) as f: return f.read()


TABLES = ["fin_categorisation", "fin_compte", "fin_echeance", "fin_import", "fin_impot_acompte", "fin_impot_acompte_exclu", "fin_impot_correction", "fin_impot_parametre", "fin_journal", "fin_meta", "fin_mouvement", "fin_ouverture", "fin_rapprochement", "fin_recurrence_ignoree", "fin_reglage", "fin_regle", "fin_regle_refus", "fin_scenario", "fin_tresor_echeance"]
# BILL-RC54 (schéma v9) : tables AJOUTÉES (classement appris par tiers, parties de mouvements, lots annulables, exercices précédents)
TABLES = sorted(TABLES + ["fin_anterieur_document", "fin_anterieur_ecriture", "fin_anterieur_poste", "fin_lot", "fin_lot_ligne", "fin_lot_regle", "fin_ordre_signale", "fin_regle_tiers", "fin_sous_mouvement"])      # F0 : fin_journal, fin_meta ; F1 : fin_import, fin_mouvement, fin_reglage ; F2 : fin_rapprochement ; F3 : fin_compte, fin_regle, fin_regle_refus, fin_categorisation ; F4 : fin_ouverture, fin_echeance, fin_recurrence_ignoree ; F5 : fin_impot_* ; F6 : fin_tresor_echeance ; F7 : fin_scenario
# BILL-RAPPROCHER-HISTORIQUE (schéma v10) : rapprochements avec les factures historiques, « ce n'est pas elle », constats du propriétaire par exercice
TABLES = sorted(TABLES + ["fin_avis", "fin_rapprochement_historique", "fin_suivi_exclusion"])
# BILL-ALERTES-QUITTANCER (schéma v11) : alertes du grand livre marquées « vues »
TABLES = sorted(TABLES + ["fin_alerte_vue"])
# BILL-REVENUS-ENCAISSEMENT (schéma v12) : choix « Factures à arbitrer »
TABLES = sorted(TABLES + ["fin_facture_arbitrage"])
IBAN_MARQUEUR = "CH9300762011623852957"
MONTANT_MARQUEUR = "98765432.10"
NOM_MARQUEUR = "ContrepartieReconnaissableXYZ"


class Base(Option):
    def setUp(self):
        self._fin = os.environ.pop("FIN_ANNEE_ENABLED", None); self._finp = os.environ.pop("FIN_ANNEE_DB_PATH", None)
        super().setUp()
        self.fin = os.path.join(self.tmp, "fin-annee.db")

    def tearDown(self):
        super().tearDown()
        os.environ.pop("FIN_ANNEE_ENABLED", None); os.environ.pop("FIN_ANNEE_DB_PATH", None)
        if self._fin is not None: os.environ["FIN_ANNEE_ENABLED"] = self._fin
        if self._finp is not None: os.environ["FIN_ANNEE_DB_PATH"] = self._finp

    def on(self): os.environ["FIN_ANNEE_ENABLED"] = "1"
    def anon(self): return m.APP.test_client()


class Drapeau(Base):
    def test_eteint_par_defaut_et_valeurs_non_vraies(self):
        self.assertFalse(fin_annee.enabled())
        for v in ("", "0", "non", "false", "  ", "2"):
            os.environ["FIN_ANNEE_ENABLED"] = v; self.assertFalse(fin_annee.enabled(), v)
        for v in ("1", "true", "OUI", " yes "):
            os.environ["FIN_ANNEE_ENABLED"] = v; self.assertTrue(fin_annee.enabled(), v)

    def test_eteint_route_404_meme_connecte_ou_non_et_aucun_fichier(self):
        self.assertEqual(self.c.get("/fin-annee").status_code, 404)
        self.assertEqual(self.anon().get("/fin-annee").status_code, 404)           # un visiteur non connecté ne découvre pas l'existence de la page
        self.assertFalse(os.path.exists(self.fin))
        self.assertEqual(os.listdir(self.tmp).count("fin-annee.db"), 0)

    def test_eteint_aucun_onglet_dans_le_menu(self):
        for url in ("/", "/calendrier", "/?tab=settings"):
            self.assertNotIn("Fin d'année", self.c.get(url).get_data(as_text=True), url)
            self.assertNotIn("/fin-annee", self.c.get(url).get_data(as_text=True), url)

    def test_allume_onglet_visible_dans_le_menu(self):
        self.on()
        for url in ("/", "/calendrier"):
            h = self.c.get(url).get_data(as_text=True)
            self.assertIn('href="/fin-annee"', h, url)
        self.assertIn('class="active" aria-current="page">Fin d\'année', self.c.get("/fin-annee").get_data(as_text=True))

    def test_chemin_de_la_base_a_cote_de_la_base_de_facturation_ou_variable(self):
        self.assertEqual(fin_annee.db_path("/data/timebilling.db"), "/data/fin-annee.db")
        os.environ["FIN_ANNEE_DB_PATH"] = "/x/y.db"; self.assertEqual(fin_annee.db_path("/data/timebilling.db"), "/x/y.db")


class Ecran(Base):
    def test_page_vide_visible_drapeau_allume(self):
        self.on(); r = self.c.get("/fin-annee"); h = r.get_data(as_text=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Fin d'année", h); self.assertIn("Vue d'ensemble", h); self.assertIn("Aucune donnée importée", h)
        self.assertIn("pas une taxation", h)
        self.assertTrue(os.path.exists(self.fin)); self.assertEqual(oct(os.stat(self.fin).st_mode & 0o777), "0o600")

    def test_garde_d_acces_meme_connexion_que_l_administration(self):
        self.on(); a = self.anon()
        r = a.get("/fin-annee"); self.assertEqual(r.status_code, 302); self.assertIn("/login", r.headers["Location"])
        self.assertFalse(os.path.exists(self.fin))                  # refusé AVANT toute création de fichier
        # session invalidée côté serveur (déconnexion) : la page redevient inaccessible
        self.assertEqual(self.c.get("/fin-annee").status_code, 200)
        self.c.post("/logout"); self.assertEqual(self.c.get("/fin-annee").status_code, 302)

    def test_ecriture_refusee_la_route_n_accepte_que_get(self):
        self.on()
        for meth in ("post", "put", "delete"): self.assertEqual(getattr(self.c, meth)("/fin-annee").status_code, 405, meth)

    def test_base_indisponible_message_clair_sans_planter_la_facturation(self):
        self.on(); os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(self.tmp, "absent", "fin.db")
        r = self.c.get("/fin-annee"); self.assertEqual(r.status_code, 200); self.assertIn("Base indisponible", r.get_data(as_text=True))
        self.assertEqual(self.c.get("/").status_code, 200)

    def test_en_tetes_de_securite_et_pas_de_ressource_externe(self):
        self.on(); r = self.c.get("/fin-annee"); h = r.get_data(as_text=True)
        self.assertIn("Content-Security-Policy", r.headers)
        self.assertNotRegex(h, r'(?:src|href)="https?://'); self.assertNotIn("@import", h)


class Schema(Base):
    def test_migration_additive_idempotente_et_version(self):
        self.assertEqual(schema.version(self.fin), 0); self.assertFalse(os.path.exists(self.fin))     # lire la version ne crée rien
        self.assertEqual(schema.migrate(self.fin), schema.VERSION)
        self.assertEqual(schema.tables(self.fin), TABLES)
        for _ in range(2): self.assertEqual(schema.migrate(self.fin), schema.VERSION)
        self.assertEqual(schema.version(self.fin), schema.VERSION)
        self.assertEqual(schema.tables(self.fin), TABLES)

    def test_additive_les_lignes_existantes_survivent_a_une_nouvelle_migration(self):
        schema.migrate(self.fin); journal.log(self.fin, "schema_migre", compteur=1)
        avant = journal.lire(self.fin); schema.migrate(self.fin); self.assertEqual(journal.lire(self.fin), avant)

    def test_retour_arriere_supprime_les_objets_fin_et_rien_d_autre(self):
        c = sqlite3.connect(self.fin); c.execute("CREATE TABLE autre(x)"); c.execute("INSERT INTO autre VALUES(1)"); c.commit(); c.close()
        schema.migrate(self.fin); schema.rollback(self.fin)
        self.assertEqual(schema.tables(self.fin), []); self.assertEqual(schema.version(self.fin), 0)
        c = sqlite3.connect(self.fin)
        self.assertEqual(c.execute("SELECT x FROM autre").fetchall(), [(1,)])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'fin\\_%' ESCAPE '\\'").fetchone()[0], 0)   # triggers compris
        c.close()
        self.assertEqual(schema.migrate(self.fin), schema.VERSION)       # et on peut remigrer
        self.assertEqual(schema.tables(self.fin), TABLES)

    def test_retour_arriere_sans_fichier_ne_cree_rien(self):
        schema.rollback(self.fin); self.assertFalse(os.path.exists(self.fin))

    def test_migration_echouee_est_annulee_en_entier(self):
        orig = schema.MIGRATIONS
        try:
            schema.MIGRATIONS = ((1, schema.V1 + ("CREATE TABLE fin_casse(",)),)
            with self.assertRaises(sqlite3.Error): schema.migrate(self.fin)
        finally: schema.MIGRATIONS = orig
        self.assertEqual(schema.tables(self.fin), []); self.assertEqual(schema.version(self.fin), 0)

    def test_la_base_de_facturation_n_est_ni_ouverte_ni_modifiee_par_le_module(self):
        self.on()
        avant = sorted(r[0] for r in self.sql("SELECT name FROM sqlite_master"))
        self.c.get("/fin-annee"); self.c.get("/fin-annee")
        # (la connexion d'une session écrit dans web_sessions de la base de facturation : on contrôle donc le schéma et l'absence de tables fin_*, pas l'octet)
        self.assertEqual(sorted(r[0] for r in self.sql("SELECT name FROM sqlite_master")), avant)
        self.assertEqual([n for n in avant if n.startswith("fin_")], [])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit WHERE event LIKE '%fin%'")[0][0], 0)

    def test_demarrage_application_avec_drapeau_allume_cree_la_base_separee(self):
        self.on(); self.assertFalse(os.path.exists(self.fin))
        m.FIN_ENSURE(); self.assertEqual(schema.version(self.fin), schema.VERSION)


class Journal(Base):
    def setUp(self):
        super().setUp(); schema.migrate(self.fin)

    def test_n_accepte_que_codes_compteurs_et_empreintes(self):
        journal.log(self.fin, "ecran_ouvert"); journal.log(self.fin, "schema_migre", compteur=3, empreinte="a" * 64)
        for mauvais in (dict(action="Libellé loyer"), dict(action="ecran_ouvert", compteur=12.5), dict(action="ecran_ouvert", compteur="12 CHF"),
                        dict(action="ecran_ouvert", compteur=True), dict(action="ecran_ouvert", empreinte=IBAN_MARQUEUR), dict(action="ecran_ouvert", empreinte="A" * 64),
                        dict(action=IBAN_MARQUEUR.lower())):
            with self.subTest(mauvais=mauvais), self.assertRaises(ValueError): journal.log(self.fin, **mauvais)
        self.assertEqual(len(journal.lire(self.fin)), 2)

    def test_la_base_refuse_aussi_du_texte_libre_et_l_ajout_seul_est_garanti(self):
        c = sqlite3.connect(self.fin)
        for action, comp, emp in ((NOM_MARQUEUR, None, None), ("ok", None, IBAN_MARQUEUR), ("loyer 2026", None, None), ("ok", None, "g" * 64)):
            with self.subTest(action=action), self.assertRaises(sqlite3.IntegrityError):
                c.execute("INSERT INTO fin_journal(at,action,compteur,empreinte) VALUES('2026-11-18T10:00:00Z',?,?,?)", (action, comp, emp))
        c.execute("INSERT INTO fin_journal(at,action) VALUES('2026-11-18T10:00:00Z','ecran_ouvert')"); c.commit()
        with self.assertRaises(sqlite3.IntegrityError): c.execute("UPDATE fin_journal SET action='x'")
        with self.assertRaises(sqlite3.IntegrityError): c.execute("DELETE FROM fin_journal")
        c.close()

    def test_donnees_reconnaissables_absentes_du_journal_de_l_audit_et_des_fichiers(self):
        self.on()
        url = f"/fin-annee?iban={IBAN_MARQUEUR}&montant={MONTANT_MARQUEUR}&contrepartie={NOM_MARQUEUR}"
        for _ in range(2): self.assertEqual(self.c.get(url, headers={"Referer": "/x?" + NOM_MARQUEUR}).status_code, 200)
        for token in (IBAN_MARQUEUR, MONTANT_MARQUEUR, NOM_MARQUEUR):
            self.assertNotIn(token.encode(), octets(self.fin), token)
            self.assertEqual(self.sql("SELECT COUNT(*) FROM audit WHERE detail LIKE ? OR event LIKE ?", (f"%{token}%", f"%{token}%"))[0][0], 0, token)
        rows = journal.lire(self.fin, 100); self.assertTrue(rows)
        self.assertTrue(all(re.fullmatch(r"[a-z_]+", a) and (n is None or isinstance(n, int)) for _, a, n in rows))
        self.assertEqual({a for _, a, _ in rows}, {"ecran_ouvert"})      # (la base est déjà migrée par setUp : pas de nouvelle ligne de migration)
        # un message d'erreur de la page ne cite rien d'envoyé non plus
        os.environ["FIN_ANNEE_DB_PATH"] = os.path.join(self.tmp, "absent", "f.db")
        self.assertNotIn(NOM_MARQUEUR, self.c.get(url).get_data(as_text=True))


class AucunReseau(unittest.TestCase):
    """Test statique : aucun import ni appel réseau dans app/fin_annee/ ni dans son gabarit."""
    INTERDITS = {"socket", "ssl", "http", "urllib", "urllib2", "urllib3", "requests", "httpx", "aiohttp", "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc",
                 "websocket", "websockets", "paramiko", "asyncio", "subprocess", "webbrowser", "socketserver", "multiprocessing", "ctypes", "pycurl", "grpc", "boto3"}
    APPELS = {"urlopen", "create_connection", "getaddrinfo", "gethostbyname", "system", "popen", "Popen", "fetch", "eval", "exec", "__import__"}

    def fichiers(self): return sorted(glob.glob(os.path.join(ROOT, "app", "fin_annee", "**", "*.py"), recursive=True))      # F1 : sous-paquet importation compris

    def test_le_module_existe_et_est_lu(self):
        self.assertGreaterEqual(len(self.fichiers()), 18)      # F2 : sous-paquet paiements compris

    def test_aucun_import_reseau(self):
        for f in self.fichiers():
            for n in ast.walk(ast.parse(texte(f), f)):
                mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
                for mod in mods:
                    with self.subTest(fichier=os.path.basename(f), module=mod): self.assertNotIn(mod.split(".")[0], self.INTERDITS)

    def test_aucun_appel_reseau_ou_systeme(self):
        for f in self.fichiers():
            for n in ast.walk(ast.parse(texte(f), f)):
                if isinstance(n, ast.Call):
                    nom = n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id if isinstance(n.func, ast.Name) else ""
                    with self.subTest(fichier=os.path.basename(f), appel=nom): self.assertNotIn(nom, self.APPELS)

    def test_pas_d_url_externe_dans_le_code_ni_le_gabarit(self):
        for f in self.fichiers() + [os.path.join(ROOT, "app", "templates", n) for n in ("fin_annee.html", "fin_annee_paiements.html", "fin_annee_comptes.html", "fin_annee_grand_livre.html", "fin_annee_impot.html", "fin_annee_tresorerie.html", "fin_annee_et_si.html", "_fin_annee_nav.html")]:
            with self.subTest(fichier=os.path.basename(f)): self.assertNotRegex(texte(f), r"https?://|//cdn|@import")

    def test_le_module_n_ouvre_jamais_la_base_de_facturation(self):
        for f in self.fichiers():
            src = texte(f)
            with self.subTest(fichier=os.path.basename(f)):
                self.assertNotRegex(src, r"import app\.app|from app import app|from app\.app|timebilling")


if __name__ == "__main__":
    unittest.main()
