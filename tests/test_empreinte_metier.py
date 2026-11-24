"""G4 (Decision Center billing-g4-donnees-production, en attente) : outils/empreinte_metier.py, contrôles communs aux deux méthodes — production
vide avant la bascule, données métier production = staging après. Bases synthétiques jetables ; l'outil n'ouvre les bases qu'en lecture."""
import hashlib, os, re, shutil, sqlite3, tempfile, unittest

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-f0-boot.db"))
from outils import empreinte_metier as tool

SCHEMA = """
CREATE TABLE projects(id INTEGER PRIMARY KEY, name TEXT, closed_at TEXT);
CREATE TABLE entries(id INTEGER PRIMARY KEY, work_date TEXT, project_id INTEGER, hours REAL, description TEXT);
CREATE TABLE historical_invoices(id INTEGER PRIMARY KEY, project_id INTEGER, amount_ht REAL, status TEXT);
CREATE TABLE invoice_snapshots(invoice_id INTEGER, pdf BLOB);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE audit(id INTEGER PRIMARY KEY, action TEXT);
CREATE TABLE web_sessions(id TEXT PRIMARY KEY, data TEXT);
"""


class EmpreinteMetier(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.a = self.base('a.db', donnees=True)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def base(self, nom, donnees):
        p = os.path.join(self.d, nom)
        c = sqlite3.connect(p); c.executescript(SCHEMA)
        if donnees:
            c.execute("INSERT INTO projects VALUES(1,'EAU 2026',NULL),(2,'ASN 2025','2025-12-31')")
            c.executemany("INSERT INTO entries VALUES(?,?,?,?,?)", [(1, '2026-03-02', 1, 1.5, 'debrief'), (2, '2026-03-03', 2, 0.25, '')])
            c.execute("INSERT INTO historical_invoices VALUES(1,1,4550.0,'pending')")
            c.execute("INSERT INTO invoice_snapshots VALUES(1, ?)", (b'%PDF-1.4 fictif',))
            c.execute("INSERT INTO settings VALUES('issuer_iban','CH00 FICTIF')")
            c.execute("INSERT INTO audit VALUES(1,'login')"); c.execute("INSERT INTO web_sessions VALUES('s1','{}')")
        c.commit(); c.close()
        return p

    def copie(self, nom, sql=None):
        p = os.path.join(self.d, nom); shutil.copy(self.a, p)
        if sql:
            c = sqlite3.connect(p); c.executescript(sql); c.commit(); c.close()
        return p

    def sha(self, p):
        return hashlib.sha256(open(p, 'rb').read()).hexdigest()

    def test_une_base_sans_donnee_metier_est_vide_meme_avec_audit_et_sessions(self):
        v = self.base('v.db', donnees=False)
        c = sqlite3.connect(v); c.execute("INSERT INTO audit VALUES(1,'login')"); c.execute("INSERT INTO web_sessions VALUES('s','{}')"); c.commit(); c.close()
        self.assertEqual(tool.vide(v), [])
        self.assertEqual(tool.main(['x', 'vide', v]), 0)

    def test_la_moindre_ligne_metier_y_compris_un_parametre_rend_la_base_non_vide(self):
        v = self.base('v.db', donnees=False)
        c = sqlite3.connect(v); c.execute("INSERT INTO settings VALUES('issuer_name','X')"); c.commit(); c.close()
        self.assertEqual(tool.vide(v), [('settings', 1)])
        self.assertEqual(tool.main(['x', 'vide', v]), 1)
        self.assertEqual(dict(tool.vide(self.a)), {'projects': 2, 'entries': 2, 'historical_invoices': 1, 'invoice_snapshots': 1, 'settings': 1})

    def test_base_v90_sans_les_tables_ajoutees_par_les_migrations(self):
        p = os.path.join(self.d, 'v90.db'); c = sqlite3.connect(p)
        c.executescript("CREATE TABLE projects(id INTEGER PRIMARY KEY, name TEXT); CREATE TABLE entries(id INTEGER PRIMARY KEY, hours REAL);"
                        "CREATE TABLE audit(id INTEGER PRIMARY KEY)"); c.close()
        self.assertEqual(tool.vide(p), [])
        self.assertEqual(set(tool.empreinte(p)['tables_metier']), {'projects', 'entries'})

    def test_copie_identique_hors_sessions_et_audit(self):
        b = self.copie('b.db', "DELETE FROM web_sessions; INSERT INTO audit VALUES(2,'base promue depuis le staging');")
        self.assertEqual(tool.comparer(self.a, b), [])
        self.assertEqual(tool.main(['x', 'comparer', self.a, b]), 0)
        ea, eb = tool.empreinte(self.a), tool.empreinte(b)
        self.assertEqual(ea['tables_metier'], eb['tables_metier'])
        self.assertEqual((ea['hors_comparaison']['web_sessions'], eb['hors_comparaison']['web_sessions']), (1, 0))
        self.assertEqual(ea['chiffres']['saisies'], 2); self.assertEqual(ea['chiffres']['heures'], 1.75)
        self.assertEqual(ea['chiffres']['mandats_clotures'], 1)
        self.assertEqual(ea['chiffres']['historiques_par_statut'], {'pending': {'nombre': 1, 'montant_ht': 4550.0}})

    def test_ecarts_detectes_valeur_ligne_validation_parametre_et_pdf(self):
        cas = {"UPDATE entries SET description='debrief Anna' WHERE id=1": 'entries : 2 ligne(s) dans A, 2 dans B ; 1 ligne(s) seulement dans A, 1 seulement dans B',
               "UPDATE entries SET hours=1.5000001 WHERE id=1": 'entries :',
               "DELETE FROM entries WHERE id=2": 'entries : 2 ligne(s) dans A, 1 dans B ; 1 ligne(s) seulement dans A, 0 seulement dans B',
               "UPDATE historical_invoices SET status='validated'": 'historical_invoices :',
               "UPDATE settings SET value='CH99'": 'settings :',
               "UPDATE invoice_snapshots SET pdf=X'00'": 'invoice_snapshots :',
               "INSERT INTO invoice_snapshots VALUES(1, X'255044462D312E342066696374696966')": 'invoice_snapshots :'}
        for i, (sql, attendu) in enumerate(cas.items()):
            with self.subTest(sql=sql):
                b = self.copie(f'b{i}.db', sql)
                ec = tool.comparer(self.a, b)
                self.assertEqual(len(ec), 1, ec); self.assertTrue(ec[0].startswith(attendu), ec)
                self.assertEqual(tool.main(['x', 'comparer', self.a, b]), 1)
                self.assertNotEqual(tool.empreinte(self.a)['tables_metier'], tool.empreinte(b)['tables_metier'])

    def test_doublon_exact_detecte_malgre_except(self):
        c = sqlite3.connect(self.a); c.execute("CREATE TABLE credit_note_cancellations(credit_id INTEGER, reason TEXT)")
        c.execute("INSERT INTO credit_note_cancellations VALUES(1,'erreur')"); c.commit(); c.close()
        b = self.copie('b.db', "INSERT INTO credit_note_cancellations VALUES(1,'erreur')")
        self.assertEqual(tool.comparer(self.a, b), ['credit_note_cancellations : 1 ligne(s) dans A, 2 dans B ; 0 ligne(s) seulement dans A, 0 seulement dans B'])

    def test_schema_different_signale_sans_comparer_les_lignes(self):
        b = self.copie('b.db', "ALTER TABLE entries ADD COLUMN source_ref TEXT; DROP TABLE historical_invoices;")
        ec = tool.comparer(self.a, b)
        self.assertIn("entries : colonnes différentes (seulement A : - ; seulement B : ['source_ref'])", ec)
        self.assertIn('historical_invoices : table présente seulement dans A', ec)

    def test_empreinte_independante_de_l_ordre_physique_des_lignes(self):
        b = self.copie('b.db', "CREATE TABLE t AS SELECT * FROM entries ORDER BY id DESC; DELETE FROM entries; "
                               "INSERT INTO entries SELECT * FROM t; DROP TABLE t; VACUUM;")
        self.assertEqual(tool.empreinte(self.a)['tables_metier'], tool.empreinte(b)['tables_metier'])

    def test_lecture_seule_les_bases_ne_changent_pas(self):
        b = self.copie('b.db', "UPDATE entries SET hours=2 WHERE id=1")
        avant = (self.sha(self.a), self.sha(b))
        tool.vide(self.a); tool.empreinte(self.a); tool.comparer(self.a, b); tool.main(['x', 'comparer', b, self.a])
        self.assertEqual((self.sha(self.a), self.sha(b)), avant)
        self.assertFalse(os.path.exists(self.a + '-journal') or os.path.exists(self.a + '-wal'))

    def test_fichier_absent_erreur_sans_creer_de_base(self):
        p = os.path.join(self.d, 'absente.db')
        with self.assertRaises(sqlite3.OperationalError): tool.vide(p)
        self.assertFalse(os.path.exists(p))
        self.assertEqual(tool.main(['x']), 2)


class EmpreinteFinAnnee(unittest.TestCase):
    """BFA-F0 : le module « Fin d'année » est un AJOUT. Le même scénario de facturation (mandat, saisies, brouillon, émission, PDF, contrôles) est rejoué sur deux bases
    jetables, drapeau FIN_ANNEE_ENABLED éteint puis allumé : factures, PDF, contrôles, tables métier (empreinte G4) et mise en page de référence sont identiques ;
    seuls le menu (un lien) et le fichier séparé fin-annee.db différencient les deux. Données synthétiques."""
    TS = re.compile(r"(^|_)(at|date_time)$|^created_at$|^updated_at$")

    def setUp(self):
        from reportlab import rl_config
        self._inv = rl_config.invariant; rl_config.invariant = 1
        self._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""
        self.dirs = []

    def tearDown(self):
        from reportlab import rl_config
        rl_config.invariant = self._inv
        for k, v in self._env.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v
        for d in self.dirs: shutil.rmtree(d, ignore_errors=True)

    def scenario(self, drapeau):
        from tests.test_qr_bill_option import Option, VALID_IBAN
        from tests.test_import import FAKE_ISSUER
        from app import invoice_checks
        import app.app as m
        if drapeau: os.environ["FIN_ANNEE_ENABLED"] = "1"
        else: os.environ.pop("FIN_ANNEE_ENABLED", None)

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        try:
            iid = t.draft_()
            conn = m.db()      # contrôles d'émission, calculés sur le brouillon (une facture émise n'en a plus à passer)
            try: checks = [(x["n"], str(x)) for x in invoice_checks.run_checks(conn, iid)]
            finally: conn.close()
            self.assertEqual(t.issue(iid).status_code, 302)
            numero = t.scalar("SELECT number FROM invoices WHERE id=?", (iid,))
            self.assertTrue(numero)
            pdf = t.c.get(f"/invoice/{iid}.pdf").data
            html = {u: self.normaliser(t.c.get(u).get_data(as_text=True)) for u in ("/", "/calendrier", "/?tab=archive")}
            ecran = t.c.get("/fin-annee").status_code       # éteint : 404, rien créé ; allumé : 200, fichier séparé créé
            tables = self.tables_metier(t.db)
            fin = os.path.join(t.tmp, "fin-annee.db")
            noms = sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master"))
            return dict(pdf=pdf, checks=checks, html=html, tables=tables, db=t.db, fin_existe=os.path.exists(fin), noms=noms, numero=numero, ecran=ecran,
                        golden=(invoice_checks._golden(), invoice_checks.layout_fingerprint()))
        finally: pass

    @staticmethod
    def normaliser(h):      # le nonce de la CSP et les horodatages (secondes) changent d'une exécution à l'autre : sans rapport avec le module
        h = re.sub(r'nonce="[^"]*"', 'nonce=""', h)
        return re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d|\d\d:\d\d:\d\d", "HORODATAGE", h)

    def tables_metier(self, chemin):
        c = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True); out = {}
        try:
            for t in tool.TABLES_METIER:
                if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone(): continue
                cols = [r[1] for r in c.execute(f"PRAGMA table_info([{t}])") if not self.TS.search(r[1])]
                q = ",".join(f"[{x}]" for x in sorted(cols))
                out[t] = sorted(self.normaliser(repr(r)) for r in c.execute(f"SELECT {q} FROM [{t}]").fetchall())      # (les instantanés JSON portent des horodatages internes)
        finally: c.close()
        return out

    def test_factures_pdf_controles_identiques_drapeau_eteint_et_allume(self):
        off = self.scenario(False); on = self.scenario(True)
        self.assertEqual(off["numero"], on["numero"])
        self.assertEqual(off["pdf"], on["pdf"]); self.assertTrue(off["pdf"].startswith(b"%PDF"))
        self.assertEqual(off["checks"], on["checks"]); self.assertTrue(off["checks"])
        self.assertEqual(off["tables"], on["tables"]); self.assertTrue(off["tables"]["invoices"] and off["tables"]["invoice_snapshots"])
        self.assertEqual(off["golden"], on["golden"]); self.assertEqual(off["golden"][0], off["golden"][1])      # golden_layout.json = mise en page actuelle, dans les deux états

    def test_base_de_facturation_sans_aucune_table_fin_dans_les_deux_etats_et_fichier_separe(self):
        off = self.scenario(False); on = self.scenario(True)
        self.assertEqual(off["noms"], on["noms"]); self.assertFalse([n for n in on["noms"] if n.startswith("fin_")])
        self.assertFalse(off["fin_existe"]); self.assertTrue(on["fin_existe"]); self.assertEqual((off["ecran"], on["ecran"]), (404, 200))

    def test_empreinte_g4_des_deux_bases_identique_hors_horodatages(self):
        off = self.scenario(False); on = self.scenario(True)
        ea, eb = tool.empreinte(off["db"]), tool.empreinte(on["db"])
        self.assertEqual(set(ea["tables_metier"]), set(eb["tables_metier"]))
        self.assertEqual(ea["chiffres"]["saisies"], eb["chiffres"]["saisies"]); self.assertEqual(ea["chiffres"]["heures"], eb["chiffres"]["heures"])

    def test_seule_difference_des_pages_est_le_lien_du_menu(self):
        off = self.scenario(False); on = self.scenario(True)
        lien = re.compile(r"<a href=\"/fin-annee\"[^>]*>Fin d'année</a>")
        pictogramme = re.compile(r'<style id="finAnneeCss">.*?</style>', re.S)      # F2 : pictogramme du menu, présent SEULEMENT drapeau allumé (drapeau éteint : octet pour octet rc46)
        for url in off["html"]:
            with self.subTest(url=url):
                self.assertNotIn("fin-annee", off["html"][url]); self.assertNotIn("finAnneeCss", off["html"][url]); self.assertIn("/fin-annee", on["html"][url])
                self.assertEqual(len(pictogramme.findall(on["html"][url])), 1)
                self.assertEqual(pictogramme.sub("", lien.sub("", on["html"][url])), off["html"][url])

    def test_ouvrir_l_ecran_ne_modifie_aucune_table_metier(self):
        from tests.test_qr_bill_option import Option
        os.environ["FIN_ANNEE_ENABLED"] = "1"

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        t.issue(t.draft_())
        avant = self.tables_metier(t.db)
        for _ in range(3): self.assertEqual(t.c.get("/fin-annee").status_code, 200)
        self.assertEqual(self.tables_metier(t.db), avant)

    def test_importer_puis_supprimer_un_releve_ne_modifie_ni_facture_ni_pdf_ni_table_metier(self):
        """BFA-F1 : déposer un relevé (camt.053 puis CSV), le redéposer, le refuser, le supprimer : le PDF et toutes les tables de facturation restent identiques."""
        import io
        from tests import fixtures_fin_annee as fx
        from tests.test_qr_bill_option import Option
        os.environ["FIN_ANNEE_ENABLED"] = "1"

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        iid = t.draft_(); t.issue(iid)
        avant, pdf = self.tables_metier(t.db), t.c.get(f"/invoice/{iid}.pdf").data
        noms = sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master"))
        t.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        envoyer = lambda octets, nom: t.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(octets), nom)}, content_type="multipart/form-data")
        self.assertIn("Relevé importé", envoyer(fx.camt_octobre(), "a.xml").get_data(as_text=True))
        envoyer(fx.camt_octobre(), "a.xml"); envoyer(b"pas un releve", "b.xml")
        t.c.post("/fin-annee/releves/1/supprimer")
        self.assertIn("Relevé importé", envoyer(fx.csv_octobre("fr"), "c.csv").get_data(as_text=True))
        self.assertEqual(self.tables_metier(t.db), avant)
        self.assertEqual(t.c.get(f"/invoice/{iid}.pdf").data, pdf)
        self.assertEqual(sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master")), noms)

    def test_rapprochement_des_paiements_ne_modifie_ni_facture_ni_pdf_ni_table_metier(self):
        """BFA-F2 : importer un relevé, rapprocher automatiquement, confirmer, lier à la main, annuler, ouvrir l'écran « Paiements et factures » : le PDF et les tables métier de
        la facturation restent identiques ; la facturation n'est que LUE."""
        import io
        from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2
        from tests.test_qr_bill_option import Option
        from app.fin_annee.paiements import service as pay
        os.environ["FIN_ANNEE_ENABLED"] = "1"

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        iid = t.draft_(); t.issue(iid)
        avant, pdf, noms = self.tables_metier(t.db), t.c.get(f"/invoice/{iid}.pdf").data, sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master"))
        numero = t.scalar("SELECT number FROM invoices WHERE id=?", (iid,)); montant = int(round(t.scalar("SELECT qty*unit_rate FROM invoices WHERE id=?", (iid,)) * 100))
        t.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        e = fx.ecriture("2026-10-03", montant, libelle="Paiement facture %s" % numero, nom="Client SA", ref_banque="F2-EMP")
        t.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(fx.camt(fx.stmt([e], 100000, "2026-10-01", "2026-10-31"))), "a.xml")}, content_type="multipart/form-data")
        for _ in range(2): self.assertEqual(t.c.get("/fin-annee/paiements").status_code, 200)
        self.assertEqual(t.c.post("/fin-annee/paiements/auto").status_code, 302)
        fin = os.path.join(t.tmp, "fin-annee.db"); c = sqlite3.connect(fin)
        self.assertEqual(c.execute("SELECT facture_numero,methode,par FROM fin_rapprochement").fetchall(), [(numero, "numero_montant", "auto")]); lien = c.execute("SELECT id FROM fin_rapprochement").fetchone()[0]; c.close()
        self.assertEqual(t.c.post("/fin-annee/paiements/%d/annuler" % lien).status_code, 302); self.assertEqual(t.c.get("/fin-annee/paiements").status_code, 200)
        self.assertEqual(self.tables_metier(t.db), avant); self.assertEqual(t.c.get(f"/invoice/{iid}.pdf").data, pdf)
        self.assertEqual(sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master")), noms)
        # (l'identité OCTET POUR OCTET du fichier est vérifiée dans tests.test_fin_annee_rapprochement.LectureSeule : ici l'application elle-même écrit ses sessions)
        c = sqlite3.connect(f"file:{t.db}?mode=ro", uri=True)
        self.assertEqual([r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'fin\\_%' ESCAPE '\\'")], []); c.close()

    def test_plan_comptable_et_categorisation_ne_modifient_ni_facture_ni_pdf_ni_table_metier(self):
        """BFA-F3 : importer un relevé, classer, valider, accepter une règle apprise, importer un plan de fiduciaire, ouvrir l'écran « Plan comptable » : le PDF et les tables métier de
        la facturation restent identiques ; le module n'ouvre même pas la base de facturation."""
        import io
        from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3
        from tests.test_qr_bill_option import Option
        from app.fin_annee.comptabilite import service as cs
        os.environ["FIN_ANNEE_ENABLED"] = "1"

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        iid = t.draft_(); t.issue(iid)
        avant, pdf, noms = self.tables_metier(t.db), t.c.get(f"/invoice/{iid}.pdf").data, sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master"))
        t.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        t.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "a.xml")}, content_type="multipart/form-data")
        for _ in range(2): self.assertEqual(t.c.get("/fin-annee/comptes").status_code, 200)
        self.assertEqual(t.c.post("/fin-annee/comptes/classer").status_code, 302)
        fin = os.path.join(t.tmp, "fin-annee.db"); c = sqlite3.connect(fin)
        mid = c.execute("SELECT id FROM fin_mouvement WHERE ref_banque='F3-06'").fetchone()[0]; c.close()
        self.assertEqual(t.c.post("/fin-annee/comptes/valider", data={"mouvement_id": str(mid), "compte": "2850"}).status_code, 302)
        p = cs.propositions(fin)[0]
        self.assertEqual(t.c.post("/fin-annee/comptes/regle/accepter", data={"cle": p["cle"], "sens": p["sens"], "compte": p["compte"]}).status_code, 302)
        ap = t.c.post("/fin-annee/comptes/plan/apercu", data={"plan": (io.BytesIO(f3.CSV_FIDUCIAIRE), "p.csv")}, content_type="multipart/form-data"); self.assertEqual(ap.status_code, 200)
        champs = dict(re.findall(r'<input type="hidden" name="(donnees|empreinte)" value="([^"]*)"', ap.get_data(as_text=True)))
        self.assertEqual(t.c.post("/fin-annee/comptes/plan/importer", data=champs).status_code, 302)
        self.assertEqual(t.c.get("/fin-annee/comptes").status_code, 200)
        self.assertEqual(self.tables_metier(t.db), avant); self.assertEqual(t.c.get(f"/invoice/{iid}.pdf").data, pdf)
        self.assertEqual(sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master")), noms)
        c = sqlite3.connect(f"file:{t.db}?mode=ro", uri=True)
        self.assertEqual([r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'fin\\_%' ESCAPE '\\'")], []); c.close()

    def test_drapeau_eteint_l_ecran_plan_comptable_n_existe_pas(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        from tests.test_qr_bill_option import Option

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        for u in ("/fin-annee/comptes",): self.assertEqual(t.c.get(u).status_code, 404)
        self.assertEqual(t.c.post("/fin-annee/comptes/classer").status_code, 404); self.assertFalse(os.path.exists(os.path.join(t.tmp, "fin-annee.db")))

    def test_grand_livre_previsionnel_ne_modifie_ni_facture_ni_pdf_ni_table_metier(self):
        """BFA-F4 : importer un relevé, classer, saisir des soldes d'ouverture, une échéance, un coût horaire, ouvrir l'écran « Grand livre » et télécharger l'export Excel : le PDF et les tables
        métier de la facturation restent identiques ; le module ne crée rien dans la base de facturation (heures, factures, bons de commande lus seulement)."""
        import io
        from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
        from tests.test_qr_bill_option import Option
        os.environ["FIN_ANNEE_ENABLED"] = "1"

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        iid = t.draft_(); t.issue(iid); f4.base_f4(t.db)
        avant, pdf, noms = self.tables_metier(t.db), t.c.get(f"/invoice/{iid}.pdf").data, sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master"))
        t.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        t.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "a.xml")}, content_type="multipart/form-data")
        self.assertEqual(t.c.post("/fin-annee/comptes/classer").status_code, 302)
        for n, v in f4.OUVERTURE.items(): self.assertEqual(t.c.post("/fin-annee/grand-livre/ouverture", data={"compte": n, "montant": "%d.%02d" % (v // 100, v % 100), "annee": "2026"}).status_code, 302)
        self.assertEqual(t.c.post("/fin-annee/grand-livre/echeance", data={"libelle": "Assurance fictive", "compte": "6300", "sens": "debit", "montant": "150", "premiere": "2026-11-15", "periodicite": "mensuelle"}).status_code, 302)
        self.assertEqual(t.c.post("/fin-annee/grand-livre/cout-horaire", data={"cout": "90"}).status_code, 302)
        for _ in range(2): self.assertEqual(t.c.get("/fin-annee/grand-livre").status_code, 200)
        r = t.c.get("/fin-annee/grand-livre/export.xlsx"); self.assertEqual((r.status_code, r.data[:2]), (200, b"PK"))
        self.assertEqual(self.tables_metier(t.db), avant); self.assertEqual(t.c.get(f"/invoice/{iid}.pdf").data, pdf)
        self.assertEqual(sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master")), noms)
        c = sqlite3.connect(f"file:{t.db}?mode=ro", uri=True)
        self.assertEqual([r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'fin\\_%' ESCAPE '\\'")], []); c.close()

    def test_drapeau_eteint_l_ecran_grand_livre_n_existe_pas(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        from tests.test_qr_bill_option import Option

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        for u in ("/fin-annee/grand-livre", "/fin-annee/grand-livre/export.xlsx"): self.assertEqual(t.c.get(u).status_code, 404)
        self.assertEqual(t.c.post("/fin-annee/grand-livre/ouverture").status_code, 404); self.assertFalse(os.path.exists(os.path.join(t.tmp, "fin-annee.db")))

    def test_impot_estime_ne_modifie_ni_facture_ni_pdf_ni_table_metier(self):
        """BFA-F5 : saisir des taux, un acompte, une correction, ouvrir l'écran « Impôt » (et le grand livre qui reçoit la réserve d'impôt) : le PDF et les tables métier de la facturation restent
        identiques ; le module ne crée rien dans la base de facturation."""
        import io
        from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
        from tests.test_qr_bill_option import Option
        os.environ["FIN_ANNEE_ENABLED"] = "1"

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        iid = t.draft_(); t.issue(iid); f4.base_f4(t.db)
        avant, pdf, noms = self.tables_metier(t.db), t.c.get(f"/invoice/{iid}.pdf").data, sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master"))
        t.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        t.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "a.xml")}, content_type="multipart/form-data")
        self.assertEqual(t.c.post("/fin-annee/comptes/classer").status_code, 302)
        for n, v in f4.OUVERTURE.items(): self.assertEqual(t.c.post("/fin-annee/grand-livre/ouverture", data={"compte": n, "montant": "%d.%02d" % (v // 100, v % 100), "annee": "2026"}).status_code, 302)
        self.assertEqual(t.c.post("/fin-annee/impot/taux", data={"taux_benefice": "11.5", "taux_capital": "0.5", "base": "apres_impot", "source": "Avis fictif", "annee": "2026"}).status_code, 302)
        self.assertEqual(t.c.post("/fin-annee/impot/acompte", data={"libelle": "Acompte fictif", "montant": "1000", "date": "2026-03-01", "annee": "2026"}).status_code, 302)
        self.assertEqual(t.c.post("/fin-annee/impot/correction", data={"libelle": "Correction fictive", "montant": "500", "sens": "ajout", "annee": "2026"}).status_code, 302)
        for u in ("/fin-annee/impot?annee=2026", "/fin-annee/impot?annee=2026", "/fin-annee/grand-livre?annee=2026"): self.assertEqual(t.c.get(u).status_code, 200)
        r = t.c.get("/fin-annee/grand-livre/export.xlsx"); self.assertEqual((r.status_code, r.data[:2]), (200, b"PK"))
        self.assertEqual(self.tables_metier(t.db), avant); self.assertEqual(t.c.get(f"/invoice/{iid}.pdf").data, pdf)
        self.assertEqual(sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master")), noms)
        c = sqlite3.connect(f"file:{t.db}?mode=ro", uri=True)
        self.assertEqual([r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'fin\\_%' ESCAPE '\\'")], []); c.close()

    def test_drapeau_eteint_l_ecran_impot_n_existe_pas(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        from tests.test_qr_bill_option import Option

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        self.assertEqual(t.c.get("/fin-annee/impot").status_code, 404)
        for u in ("/fin-annee/impot/taux", "/fin-annee/impot/acompte", "/fin-annee/impot/correction", "/fin-annee/impot/parametre"): self.assertEqual(t.c.post(u).status_code, 404, u)
        self.assertFalse(os.path.exists(os.path.join(t.tmp, "fin-annee.db")))

    def test_tresorerie_et_calendrier_ne_modifient_ni_facture_ni_pdf_ni_table_metier(self):
        """BFA-F6 : ouvrir la page Trésorerie, saisir des échéances et des réglages, afficher le calendrier (qui reçoit ces échéances) et son flux iCal : le PDF et les tables métier de la facturation
        restent identiques ; le module ne crée rien dans la base de facturation."""
        import io
        from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
        from tests.test_qr_bill_option import Option
        os.environ["FIN_ANNEE_ENABLED"] = "1"

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        iid = t.draft_(); t.issue(iid); f4.base_f4(t.db)
        avant, pdf, noms = self.tables_metier(t.db), t.c.get(f"/invoice/{iid}.pdf").data, sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master"))
        t.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        t.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "a.xml")}, content_type="multipart/form-data")
        self.assertEqual(t.c.post("/fin-annee/comptes/classer").status_code, 302)
        for d in ({"genre": "acompte", "date": "2026-12-15", "montant": "3000", "annee": "2026"}, {"genre": "solde", "date": "2027-01-31", "montant": "", "annee": "2026"},
                  {"genre": "declaration", "date": "2027-06-30", "montant": "", "annee": "2026"}, {"genre": "pilier3a", "date": "2026-12-31", "montant": "7000", "annee": "2026"}):
            self.assertEqual(t.c.post("/fin-annee/tresorerie/echeance", data=d).status_code, 302)
        self.assertEqual(t.c.post("/fin-annee/tresorerie/reglages", data={"tres_horizon": "6", "tres_marge_mois": "2"}).status_code, 302)
        for u in ("/fin-annee/tresorerie", "/fin-annee/tresorerie?horizon=6", "/calendrier?mois=2026-12", "/calendrier.ics"): self.assertEqual(t.c.get(u).status_code, 200, u)
        self.assertIn(b"Acompte d'imp", t.c.get("/calendrier.ics").data)
        self.assertEqual(self.tables_metier(t.db), avant); self.assertEqual(t.c.get(f"/invoice/{iid}.pdf").data, pdf)
        self.assertEqual(sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master")), noms)
        c = sqlite3.connect(f"file:{t.db}?mode=ro", uri=True)
        self.assertEqual([r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'fin\\_%' ESCAPE '\\'")], []); c.close()

    def test_drapeau_eteint_la_tresorerie_n_existe_pas_et_le_calendrier_ne_cree_rien(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        from tests.test_qr_bill_option import Option

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        self.assertEqual(t.c.get("/fin-annee/tresorerie").status_code, 404)
        for u in ("/fin-annee/tresorerie/reglages", "/fin-annee/tresorerie/echeance", "/fin-annee/tresorerie/echeance/1/supprimer"): self.assertEqual(t.c.post(u).status_code, 404, u)
        self.assertEqual(t.c.get("/calendrier").status_code, 200); self.assertEqual(t.c.get("/calendrier.ics").status_code, 200)
        self.assertFalse(os.path.exists(os.path.join(t.tmp, "fin-annee.db")))


    def test_simulateur_et_si_ne_modifie_ni_facture_ni_pdf_ni_table_metier(self):
        """BFA-F7 : ouvrir « Et si ? », calculer les cinq fiches et garder un scénario : le PDF et les tables métier de la facturation restent identiques ; aucune table fin_* n'apparaît dans la base de facturation."""
        import io
        from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
        from tests.test_qr_bill_option import Option
        os.environ["FIN_ANNEE_ENABLED"] = "1"

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        iid = t.draft_(); t.issue(iid); f4.base_f4(t.db)
        avant, pdf, noms = self.tables_metier(t.db), t.c.get(f"/invoice/{iid}.pdf").data, sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master"))
        t.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        t.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "a.xml")}, content_type="multipart/form-data")
        self.assertEqual(t.c.post("/fin-annee/comptes/classer").status_code, 302)
        for q in ("fiche=lpp&montant=20000&employeur=oui&taux_marginal=30", "fiche=pilier3a&montant=6000&affilie=oui&taux_marginal=30", "fiche=salaire_dividende&montant=10000&cot_employeur=15&cot_employe=6&taux_marginal=30&quote_part=70",
                  "fiche=achat&prix=3000&mise_en_service=2026-12-01&taux=40", "fiche=report_facture&encaissement=x&nouvelle_date=2027-01-15"):
            self.assertEqual(t.c.post("/fin-annee/et-si", data=dict(__import__("urllib.parse").parse.parse_qsl("annee=2026&" + q))).status_code, 200, q)
        self.assertEqual(t.c.post("/fin-annee/et-si/enregistrer", data={"annee": "2026", "fiche": "lpp", "nom": "Essai", "montant": "20000"}).status_code, 302)
        self.assertEqual(t.c.get("/fin-annee/et-si").status_code, 200)
        self.assertEqual(self.tables_metier(t.db), avant); self.assertEqual(t.c.get(f"/invoice/{iid}.pdf").data, pdf)
        self.assertEqual(sorted(r[0] for r in t.sql("SELECT name FROM sqlite_master")), noms)
        c = sqlite3.connect(f"file:{t.db}?mode=ro", uri=True)
        self.assertEqual([r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'fin\\_%' ESCAPE '\\'")], []); c.close()

    def test_drapeau_eteint_le_simulateur_n_existe_pas(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        from tests.test_qr_bill_option import Option

        class Run(Option):
            def runTest(self): pass
        t = Run(); t.setUp(); self.dirs.append(t.tmp)
        self.assertEqual(t.c.get("/fin-annee/et-si").status_code, 404); self.assertEqual(t.c.get("/fin-annee/et-si?fiche=lpp&calculer=1&montant=1000").status_code, 404)
        for u in ("/fin-annee/et-si", "/fin-annee/et-si/enregistrer", "/fin-annee/et-si/1/supprimer"): self.assertEqual(t.c.post(u).status_code, 404, u)
        self.assertFalse(os.path.exists(os.path.join(t.tmp, "fin-annee.db")))


if __name__ == '__main__':
    unittest.main()
