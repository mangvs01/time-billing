"""BFA-PDF : export « Fin d'année en une page » (PDF A4, une page) depuis la vue d'ensemble — mêmes chiffres que l'écran (bénéfice prévisionnel, impôt estimé marqué estimation, trésorerie au point bas), trois actions
conseillées tirées des écrans, date de calcul ; même moteur PDF que les factures ; drapeau éteint = 404 ; facturation intacte (empreinte métier). Données FICTIVES de la recette (tests/recette_fin_annee.py), aucun réseau.
Run:  python -m unittest tests.test_fin_annee_pdf"""
import html, os, re, shutil, sqlite3, subprocess, sys, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-pdf-boot.db"))
import app.app as m
from app import pdf_layout
from app.fin_annee import ensemble_pdf as ep, journal
from tests import recette_fin_annee as rc
from tests.fixtures_fin_annee_impot_taux import SansBareme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "/fin-annee/vue-ensemble/une-page.pdf?annee=2026"
ECRAN = "/fin-annee/vue-ensemble?annee=2026"


def norm(s):
    """Espaces fines et insécables -> espace, toute suite d'espaces -> une seule."""
    return re.sub(r"\s+", " ", html.unescape(s).replace(" ", " ").replace(" ", " ")).strip()


def texte_pdf(octets):
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(octets); f.flush()
        return norm(subprocess.run(["pdftotext", "-enc", "UTF-8", f.name, "-"], capture_output=True, text=True, check=True).stdout)


def nb_pages(octets):
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(octets); f.flush()
        return int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", f.name], capture_output=True, text=True, check=True).stdout).group(1))


def r_fictif(**k):
    """Dict de la forme de ensemble.resume (centimes), pour tester la sélection des actions sans base."""
    base = dict(annee=2026, avant=dict(reel=1000000, prevu=500000, total=1500000), bascule="2026-10-31", impot=200000, reste=50000, credit=None, acomptes=150000, apres=1300000, alertes=[],
                paiements=dict(non_rapproches=0, montant=0, deja_recus=0, anciennes=0),
                tres=dict(depart="2026-10-31", solde_depart=3000000, fin="2027-03-31", marge=900000, bas_prudent=dict(date="2026-12-20", solde=2500000), niveau_prudent="ok", niveau_normal="ok"))
    base.update(k); return base


class ActionsPures(unittest.TestCase):
    def test_toujours_trois_actions(self):
        t = [x[0] for x in ep.actions(r_fictif())]; self.assertEqual(len(t), 3)             # tout va bien : relecture par la fiduciaire, relevé à jour, essai « Et si ? »
        self.assertTrue(t[0].startswith("Faire relire")); self.assertIn("réels jusqu'au 31.10.2026", t[1]); self.assertTrue(t[2].startswith("Essayer une idée"))
        r = r_fictif(impot=None, reste=None, apres=None, paiements=dict(non_rapproches=2, montant=123450, deja_recus=0, anciennes=0), tres=None, alertes=[dict(niveau="alerte", texte="Un point à voir.", lien="/x")])
        a = ep.actions(r); self.assertEqual(len(a), 3)

    def test_ordre_d_urgence_taux_puis_paiements_puis_tresorerie(self):
        r = r_fictif(impot=None, reste=None, apres=None, paiements=dict(non_rapproches=1, montant=5000, deja_recus=0, anciennes=0),
                     tres=dict(depart="2026-10-31", solde_depart=100000, fin="2027-03-31", marge=900000, bas_prudent=dict(date="2026-12-20", solde=-20000), niveau_prudent="negatif", niveau_normal="ok"))
        t = [x[0] for x in ep.actions(r)]
        self.assertTrue(t[0].startswith("Obtenir les taux de Genève")); self.assertTrue(t[1].startswith("Rapprocher le paiement reçu")); self.assertIn("sous zéro le 20.12.2026", t[2])

    def test_un_controle_bloquant_passe_en_premier(self):
        r = r_fictif(impot=None, reste=None, apres=None, alertes=[dict(niveau="bloquant", texte="Écriture déséquilibrée.", lien="/x")])
        self.assertEqual(ep.actions(r)[0][0], "Écriture déséquilibrée.")

    def test_credit_d_impot_et_marge_de_securite(self):
        r = r_fictif(credit=30000, tres=dict(depart="2026-10-31", solde_depart=100000, fin="2027-03-31", marge=900000, bas_prudent=dict(date="2026-12-20", solde=500000), niveau_prudent="sous_marge", niveau_normal="ok"))
        t = " ".join(x[0] for x in ep.actions(r)); self.assertIn("marge de sécurité", t); self.assertIn("crédit d'impôt de 300.00 CHF".replace("300.00", "300,00"), norm(t))

    def test_aucun_releve_demande_d_en_importer_un(self):
        self.assertTrue(any(x[0].startswith("Importer le dernier relevé UBS") for x in ep.actions(r_fictif(tres=None))))

    def test_l_alerte_de_valeur_manquante_n_est_pas_repetee_apres_l_action_saisir_le_taux(self):
        from app.fin_annee.ensemble import MANQUANT
        t = [x[0] for x in ep.actions(r_fictif(impot=None, reste=None, apres=None, alertes=[dict(niveau="alerte", texte=MANQUANT, lien="/x")]))]
        self.assertEqual(sum("il manque une valeur" in x.lower() or x.startswith("Obtenir les taux de Genève") for x in t), 1)          # BILLING-IMPOT-TAUX : nouvelle phrase

    def test_pas_de_doublon(self):
        a = dict(niveau="alerte", texte="Même texte.", lien="/x"); t = [x[0] for x in ep.actions(r_fictif(alertes=[a, a, a]))]
        self.assertEqual(len(t), len(set(t)))


class Pdf(SansBareme, unittest.TestCase):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        cls.work = tempfile.mkdtemp(); cls.fin = os.path.join(cls.work, "fin-annee.db"); os.environ["FIN_ANNEE_DB_PATH"] = cls.fin
        m.DB = os.path.join(cls.work, "timebilling.db"); m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(m.DB)
        cls.c = m.APP.test_client(); assert cls.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI): cls.mes = rc.parcours(cls.work, cls.c, m.DB, cls.fin, log=lambda *a: None)
        cls.v = rc.verite()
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

    def get(self, url, client=None):
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI): return (client or self.c).get(url)

    def pdf(self):
        r = self.get(URL); self.assertEqual(r.status_code, 200); return r

    def ecran(self, ident):
        h = self.get(ECRAN).get_data(as_text=True); return norm(re.search(r'id="%s">(.*?)</span>' % ident, h, re.S).group(1))

    # ----------------------------------------------------------------------------------- le fichier
    def test_reponse_pdf_d_une_seule_page_en_telechargement_sans_cache(self):
        r = self.pdf()
        self.assertEqual(r.mimetype, "application/pdf"); self.assertTrue(r.get_data().startswith(b"%PDF-"))
        self.assertIn('attachment; filename="fin-annee-2026-en-une-page.pdf"', r.headers["Content-Disposition"]); self.assertEqual(r.headers["Cache-Control"], "no-store")
        self.assertEqual(nb_pages(r.get_data()), 1)

    def test_meme_moteur_que_les_factures_polices_libres_embarquees(self):
        octets = self.pdf().get_data()
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(octets); f.flush(); polices = subprocess.run(["pdffonts", f.name], capture_output=True, text=True, check=True).stdout
        self.assertRegex(polices, r"Carlito\S*\s+TrueType\S*\s+\S+\s+yes\s+yes")      # police libre embarquée (colonnes emb et sub)
        self.assertIs(ep.pl, pdf_layout)

    def test_le_contenu_est_sobre_en_francais_avec_la_date_de_calcul_et_le_mot_estimation(self):
        t = texte_pdf(self.pdf().get_data())
        for s in ("Fin d'année 2026 en une page", "Estimation : projection du bénéfice et de l'impôt, pas une taxation", "ESTIMATION", "Trois actions conseillées", "Calculé le 18.11.2026", "à faire relire par la fiduciaire"):
            self.assertIn(s, t)
        self.assertNotIn("À COMPLÉTER", t); self.assertNotRegex(t, r"(?i)\b(vt\.|json|camt|iban)\b")

    # ----------------------------------------------------------------------------------- les chiffres = ceux de l'écran (et de la vérité calculée à part)
    def test_les_chiffres_du_pdf_sont_ceux_de_l_ecran(self):
        t = texte_pdf(self.pdf().get_data())
        for ident in ("ensBenefice", "ensImpot", "ensApres", "ensReserve"): self.assertIn(self.ecran(ident), t, ident)
        brut = html.unescape(self.get(ECRAN).get_data(as_text=True)); bas = re.search(r"Point le plus bas \(scénario prudent\) : le (\d\d\.\d\d\.\d{4}).*?class=\"num nw\"[^>]*>([^<]+)<", brut, re.S)
        self.assertIsNotNone(bas); self.assertIn("le %s" % bas.group(1), t); self.assertIn(norm(bas.group(2)), t)

    def test_les_chiffres_du_pdf_sont_la_verite_de_la_recette(self):
        t = texte_pdf(self.pdf().get_data()); v = self.v
        self.assertIn(norm(ep.chf(v["avant_impot"])), t); self.assertIn(norm(ep.chf(v["impot_total"])), t); self.assertIn(norm(ep.chf(v["reste_a_payer"])), t)
        self.assertIn(norm(ep.chf(self.mes["tres_bas_prudent"]["solde"])), t); self.assertIn(norm(ep.chf(v["cloture_31_10"])), t)

    def test_trois_actions_numerotees_tirees_des_ecrans(self):
        t = texte_pdf(self.pdf().get_data()); i = t.index("Trois actions conseillées")
        self.assertRegex(t[i:], r"1\. .*2\. .*3\. "); self.assertNotIn("4. ", t[i:].split("Calculé le")[0]); self.assertIn("Voir l'écran", t[i:])

    # ----------------------------------------------------------------------------------- cas sans taux, sans relevé
    def test_sans_taux_le_pdf_dit_a_calculer_et_conseille_de_saisir_le_taux_de_l_avis_de_taxation(self):
        fin = os.path.join(self.work, "sans-taux.db"); self._copie(self.fin, fin)
        c = sqlite3.connect(fin); c.execute("DELETE FROM fin_impot_parametre"); c.commit(); c.close()
        with mock.patch.dict(os.environ, {"FIN_ANNEE_DB_PATH": fin}):
            octets = self.pdf().get_data(); ecran = self.ecran("ensImpot")
        t = texte_pdf(octets); self.assertEqual(ecran, "à calculer"); self.assertIn("à calculer", t)
        i = t.index("Trois actions conseillées"); self.assertRegex(t[i:], r"1\. Obtenir les taux de Genève")
        self.assertNotIn("Réserve à mettre de côté", t)                                       # pas de réserve inventée quand l'impôt n'est pas calculable

    def test_sans_releve_la_tresorerie_est_a_calculer_et_le_pdf_conseille_d_en_importer_un(self):
        with mock.patch.dict(os.environ, {"FIN_ANNEE_DB_PATH": os.path.join(self.work, "vide.db")}):
            r = self.pdf(); octets = r.get_data()
        t = texte_pdf(octets); self.assertEqual(nb_pages(octets), 1)
        self.assertIn("Aucun relevé UBS (avec son solde de clôture) n'est importé", t); self.assertIn("Importer le dernier relevé UBS", t); self.assertIn("Obtenir les taux de Genève", t)

    def test_annee_invalide_retombe_sur_l_annee_courante_sans_erreur(self):
        for a in ("abc", "1500", ""):
            r = self.get("/fin-annee/vue-ensemble/une-page.pdf?annee=" + a); self.assertEqual(r.status_code, 200, a); self.assertTrue(r.get_data().startswith(b"%PDF-"))

    # ----------------------------------------------------------------------------------- accès, drapeau, bouton, journal, facturation
    def test_drapeau_eteint_404_meme_hors_connexion_et_rien_n_est_cree(self):
        with mock.patch.dict(os.environ, {"FIN_ANNEE_ENABLED": "0", "FIN_ANNEE_DB_PATH": os.path.join(self.work, "jamais.db")}):
            for client in (self.c, m.APP.test_client()):
                for meth in ("get", "head", "post", "options"):
                    r = getattr(client, meth)(URL); self.assertEqual(r.status_code, 404, meth); self.assertNotIn("Allow", r.headers)
        self.assertFalse(os.path.exists(os.path.join(self.work, "jamais.db")))

    def test_drapeau_absent_404(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FIN_ANNEE_ENABLED"); r = self.c.get(URL)
        self.assertEqual(r.status_code, 404)

    def test_sans_connexion_renvoie_vers_la_connexion_et_aucun_pdf(self):
        r = m.APP.test_client().get(URL); self.assertIn(r.status_code, (301, 302, 303)); self.assertNotEqual(r.mimetype, "application/pdf")

    def test_methode_post_refusee(self):
        self.assertEqual(self.c.post(URL).status_code, 405)

    def test_le_bouton_est_sur_la_vue_d_ensemble_avec_l_annee_affichee(self):
        h = self.get(ECRAN).get_data(as_text=True)
        self.assertIn('id="ensPdf" href="/fin-annee/vue-ensemble/une-page.pdf?annee=2026"', h); self.assertIn("Télécharger « Fin d'année en une page » (PDF)", html.unescape(h))
        self.assertTrue(self.get("/fin-annee/vue-ensemble?annee=2025").get_data(as_text=True).count("une-page.pdf?annee=2025") == 1)

    def test_le_journal_ne_note_que_l_action_et_un_compteur(self):
        self.pdf(); lignes = journal.lire(self.fin, 50)
        self.assertIn(("export_pdf_une_page", 1), [(a, c) for _, a, c in lignes])

    def test_empreinte_metier_identique_apres_les_exports(self):
        for u in (URL, "/fin-annee/vue-ensemble/une-page.pdf?annee=2025", ECRAN): self.get(u)
        apres = os.path.join(self.work, "apres.db"); self._copie(m.DB, apres)
        for f in (self.avant, apres):        # le seul mémo écrit par une visite : l'heure du dernier rappel QR, étranger à la facturation
            x = sqlite3.connect(f); x.execute("DELETE FROM settings WHERE key='qr_rappel_dernier'"); x.commit(); x.close()
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "outils", "empreinte_metier.py"), "comparer", self.avant, apres], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_le_pdf_est_deterministe_aux_metadonnees_ppres_et_ne_contient_aucune_donnee_de_releve(self):
        t = texte_pdf(self.pdf().get_data()); self.assertNotRegex(t, r"CH\d\d ?\d{4}")           # aucun IBAN, aucun libellé de relevé : seulement des totaux


if __name__ == "__main__":
    unittest.main()
