"""BILL-AFFAIRES-PAIEMENTS : clôture des affaires, suivi des paiements, rappel hebdomadaire des impayés (échéance = date + délai de paiement : facture, sinon mandat, sinon 30 jours par défaut) avec PDF de relance,
et quittance des messages rouges. Données fictives, base jetable créée par init() dans un dossier temporaire (voir tests.test_qr_bill_option.Option).
Lancer :  python -m unittest tests.test_affaires_paiements
"""
import os, re, sqlite3, unittest
from datetime import date, datetime, timedelta

import app.app as m
from app import affaires_paiements as ap, calendar_service as cal, quittances, relance_pdf, billing_rules as rules
from tests.test_functional import pdf_text
from tests.test_qr_bill_option import Option, VALID_IBAN

TODAY = rules.local_today()


def iso(d): return d.isoformat()


# --- règles pures ----------------------------------------------------------------------------------------------------------------------------------
class Regles(unittest.TestCase):
    T = date(2026, 11, 21)

    def test_six_mois_limites(self):
        self.assertEqual(ap.presume_cutoff(self.T), date(2026, 5, 21))
        self.assertTrue(ap.is_presumed_paid("2026-05-20", self.T))        # la veille de la limite : plus de 6 mois
        self.assertFalse(ap.is_presumed_paid("2026-05-21", self.T))       # pile 6 mois : encore « à confirmer »
        self.assertFalse(ap.is_presumed_paid("2026-05-22", self.T))
        self.assertTrue(ap.is_presumed_paid("2025-01-01", self.T))
        self.assertFalse(ap.is_presumed_paid(None, self.T)); self.assertFalse(ap.is_presumed_paid("pas une date", self.T))

    def test_six_mois_fin_de_mois(self):
        self.assertEqual(ap.presume_cutoff(date(2026, 8, 31)), date(2026, 2, 28))      # février court
        self.assertEqual(ap.presume_cutoff(date(2024, 8, 31)), date(2024, 2, 29))      # année bissextile

    def test_echeance_et_retard_a_partir_du_delai_saisi(self):
        d = lambda n: iso(self.T - timedelta(days=n))
        self.assertFalse(ap.is_overdue_for_reminder(d(29), self.T, 30))
        self.assertFalse(ap.is_overdue_for_reminder(d(30), self.T, 30))      # le jour de l'échéance : pas encore en retard
        self.assertTrue(ap.is_overdue_for_reminder(d(31), self.T, 30))       # le lendemain : échéance dépassée
        self.assertEqual(ap.due_date(d(31), 30), self.T - timedelta(days=1)); self.assertEqual(ap.days_late(d(35), 30, self.T), 5)
        self.assertTrue(ap.is_overdue_for_reminder(d(400), self.T, ap.effective_delay(None, None)))      # BILL-AP-DELAI-30 : sans délai saisi, 30 jours par défaut : une facture très ancienne est relançable
        self.assertIsNone(ap.days_late(d(400), None, self.T)); self.assertIsNone(ap.due_date(d(400), None))      # la fonction pure, appelée sans aucun délai, ne calcule rien (l'appelant passe le délai effectif)
        self.assertFalse(ap.is_overdue_for_reminder(None, self.T, 30)); self.assertFalse(ap.is_overdue_for_reminder(iso(self.T + timedelta(days=3)), self.T, 30))
        for bad in (None, "", "abc", 0, -3, 366, "12.5"): self.assertIsNone(ap.valid_delay(bad), bad)
        self.assertEqual(ap.valid_delay(" 45 "), 45)
        self.assertEqual(ap.effective_delay(10, 30), 10); self.assertEqual(ap.effective_delay(None, 30), 30); self.assertEqual(ap.effective_delay(None, None), ap.DELAI_DEFAUT)

    # --- BILL-AP-DELAI-30 (réponse du propriétaire du 22/11) : 30 jours par défaut -----------------------------------------------------------------
    def test_delai_defaut_une_seule_constante(self):
        self.assertEqual(ap.DELAI_DEFAUT, 30)
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "affaires_paiements.py"), encoding="utf-8").read()
        self.assertEqual(len(re.findall(r"^DELAI_DEFAUT\s*=", src, re.M)), 1)                                   # définie à un seul endroit
        self.assertEqual(ap.effective_delay(None, None), 30)

    def test_delai_defaut_30e_jour_pas_en_retard_31e_jour_en_retard(self):
        d = lambda n: iso(self.T - timedelta(days=n)); delay = ap.effective_delay(None, None)
        self.assertFalse(ap.is_overdue_for_reminder(d(29), self.T, delay))
        self.assertFalse(ap.is_overdue_for_reminder(d(30), self.T, delay))      # 30e jour : l'échéance est aujourd'hui, pas encore en retard
        self.assertEqual(ap.days_late(d(30), delay, self.T), 0)
        self.assertTrue(ap.is_overdue_for_reminder(d(31), self.T, delay))       # 31e jour : en retard
        self.assertEqual(ap.days_late(d(31), delay, self.T), 1); self.assertEqual(ap.due_date(d(31), delay), self.T - timedelta(days=1))

    def test_delai_de_la_facture_prime_sur_le_mandat_et_sur_le_defaut(self):
        self.assertEqual(ap.effective_delay(10, 45), 10); self.assertEqual(ap.effective_delay(10, None), 10); self.assertEqual(ap.effective_delay("90", 45), 90)
        self.assertEqual(ap.delay_source(10, 45), "facture"); self.assertEqual(ap.delay_source(10, None), "facture")
        d = lambda n: iso(self.T - timedelta(days=n))
        self.assertTrue(ap.is_overdue_for_reminder(d(15), self.T, ap.effective_delay(10, None)))        # 10 j de la facture < 30 j par défaut
        self.assertFalse(ap.is_overdue_for_reminder(d(50), self.T, ap.effective_delay(90, None)))       # 90 j de la facture > 30 j par défaut

    def test_delai_du_mandat_prime_sur_le_defaut(self):
        self.assertEqual(ap.effective_delay(None, 45), 45); self.assertEqual(ap.delay_source(None, 45), "mandat")
        d = lambda n: iso(self.T - timedelta(days=n))
        self.assertFalse(ap.is_overdue_for_reminder(d(40), self.T, ap.effective_delay(None, 45)))       # 40 j < 45 j du mandat (alors que > 30 j par défaut)
        self.assertTrue(ap.is_overdue_for_reminder(d(46), self.T, ap.effective_delay(None, 45)))

    def test_delai_vide_nul_ou_illisible_donne_le_defaut(self):
        for bad in (None, "", "  ", 0, "0", -3, "-3", 366, "abc", "12.5", "1e1", float("nan")):
            self.assertEqual(ap.effective_delay(bad, bad), 30, repr(bad)); self.assertEqual(ap.delay_source(bad, bad), "defaut", repr(bad))
            self.assertEqual(ap.effective_delay(bad, 45), 45, repr(bad)); self.assertEqual(ap.delay_source(bad, 45), "mandat", repr(bad))      # un délai de facture illisible laisse la main au mandat
            self.assertEqual(ap.effective_delay(10, bad), 10, repr(bad))

    def test_fenetre_de_lancement(self):
        old = os.environ.pop(ap.LANCEMENT_VAR, None)
        try:
            self.assertFalse(ap.in_launch_window(self.T))                                  # pas de date de lancement : régime normal
            os.environ[ap.LANCEMENT_VAR] = "pas une date"; self.assertFalse(ap.in_launch_window(self.T))
            os.environ[ap.LANCEMENT_VAR] = self.T.isoformat()
            self.assertTrue(ap.in_launch_window(self.T)); self.assertTrue(ap.in_launch_window(self.T + timedelta(days=ap.LANCEMENT_FENETRE_JOURS)))
            self.assertFalse(ap.in_launch_window(self.T + timedelta(days=ap.LANCEMENT_FENETRE_JOURS + 1))); self.assertFalse(ap.in_launch_window(self.T - timedelta(days=1)))
        finally:
            os.environ.pop(ap.LANCEMENT_VAR, None)
            if old is not None: os.environ[ap.LANCEMENT_VAR] = old

    def test_rythme_hebdomadaire(self):
        now = datetime(2026, 11, 21, 9, 0, 0)
        for v in (None, "", "illisible", 12): self.assertTrue(ap.reminder_due(v, now), v)
        self.assertFalse(ap.reminder_due((now - timedelta(days=6, hours=23)).isoformat(), now))
        self.assertTrue(ap.reminder_due((now - timedelta(days=7)).isoformat(), now))
        self.assertTrue(ap.reminder_due((now + timedelta(days=30)).isoformat(), now))        # horloge reculée : pas de silence de plusieurs mois

    def test_cle_utilisateur_nettoyee(self):
        self.assertEqual(ap.user_key("Admin"), "impayes_rappel_dernier:admin")
        self.assertEqual(ap.user_key("a b;'c"), "impayes_rappel_dernier:abc")
        self.assertEqual(ap.user_key(""), "impayes_rappel_dernier:inconnu")
        self.assertNotEqual(ap.user_key("alice"), ap.user_key("bob"))

    def test_quittance_etats(self):
        conf = {"kind": "num", "value": "2.00000", "key": "k"}
        self.assertEqual(quittances.state(None, 2, "num")["state"], "red")
        self.assertEqual(quittances.state(conf, 2, "num")["state"], "confirmed")
        self.assertEqual(quittances.state(conf, 1.5, "num")["state"], "confirmed")           # le dépassement diminue : reste confirmé
        s = quittances.state(conf, 2.25, "num"); self.assertEqual(s["state"], "red"); self.assertTrue(s["worsened"])
        cs = {"kind": "str", "value": "2026-0007", "key": "k"}
        self.assertEqual(quittances.state(cs, "2026-0007", "str")["state"], "confirmed")
        self.assertTrue(quittances.state(cs, "2026-0008", "str")["worsened"])
        self.assertTrue(quittances.state(cs, 3, "num")["worsened"])                         # la nature de la valeur a changé : rouge
        with self.assertRaises(ValueError): quittances.norm("abc", "num")


# --- base ------------------------------------------------------------------------------------------------------------------------------------------
class AP(Option):
    FLAG = True
    LANCEMENT = True

    def setUp(self):
        super().setUp()
        self._ap = os.environ.pop(ap.FLAG, None); self._lanc = os.environ.pop(ap.LANCEMENT_VAR, None)
        if self.FLAG: os.environ[ap.FLAG] = "1"
        if self.LANCEMENT: os.environ[ap.LANCEMENT_VAR] = iso(TODAY)       # fenêtre de lancement ouverte aujourd'hui (les tests du régime normal la ferment)
        self.n = 0
        self.silence_other_popups()

    def silence_other_popups(self):
        """Les rappels de la QR-facture et de la sauvegarde passent avant celui des impayés (un seul pop-up par connexion) : on les rend muets ici."""
        from app import qr_bill, sauvegarde_rappel
        now = rules.utc_now_iso()
        for k in (qr_bill.REMINDER_KEY, sauvegarde_rappel.REMINDER_KEY):
            self.sqlw("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, now))

    def tearDown(self):
        os.environ.pop(ap.FLAG, None); os.environ.pop(ap.LANCEMENT_VAR, None)
        if self._ap is not None: os.environ[ap.FLAG] = self._ap
        if self._lanc is not None: os.environ[ap.LANCEMENT_VAR] = self._lanc
        super().tearDown()

    def affaire(self, name=None):
        self.n += 1
        return self.mandate(name=name or f"Affaire fictive {self.n}", start="2019-01-01", months="200", ordered="900")

    def facture(self, age, pid=None, qty=1, qr=False, delay=30):
        """Facture ÉMISE datée d'il y a `age` jours (un mandat à part par facture : pas de chevauchement de période). `delay` : délai de paiement du mandat (None = non saisi)."""
        pid = pid or self.affaire(); d = iso(TODAY - timedelta(days=age))
        self.sqlw("UPDATE projects SET payment_days=? WHERE id=?", (delay, pid))
        iid = self.draft(pid, d, d, qty, invoice_date=d)[0]
        if qr: self.edit(iid, period_from=d, period_to=d, qty=str(qty), qr_bill_present="1", qr_bill="1", invoice_date=d)
        r = self.issue(iid); self.assertEqual(r.status_code, 302)
        self.assertEqual(self.scalar("SELECT status FROM invoices WHERE id=?", (iid,)), "issued")
        return iid

    def login(self):
        self.c.post("/logout"); return self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]})

    def rows(self):
        c = m.db()
        try: return {r["id"]: r for r in ap.payment_rows(c, rules.local_today(), m.invoice_due_amounts(c))}
        finally: c.close()

    def remigrate(self):
        self.sqlw("DELETE FROM settings WHERE key=?", (ap.MIGRATION_KEY,)); self.sqlw("DELETE FROM invoice_payments"); m.init()

    def home(self, q=""): return self.c.get("/" + q).get_data(as_text=True)


def synth(html):
    a = html.index("Situation synthétique des mandats"); return html[a:html.index("</details>", a)]


def rings(html):
    a = html.find('class="rings"'); return html[a:html.index("</section>", a)] if a >= 0 else ""


# --- migration (additive) ---------------------------------------------------------------------------------------------------------------------
class Migration(AP):
    def test_additive_sans_toucher_aux_donnees_existantes(self):
        self.facture(100)
        before = {t: [tuple(r) for r in self.sql(f"SELECT * FROM {t} ORDER BY 1")] for t in ("invoices", "entries", "invoice_snapshots", "settings")}
        pb = [r[1] for r in self.sql("PRAGMA table_info(projects)")]
        self.sqlw("ALTER TABLE projects DROP COLUMN affaire_closed_at"); self.sqlw("ALTER TABLE projects DROP COLUMN affaire_closed_by"); self.sqlw("ALTER TABLE projects DROP COLUMN affaire_closed_note")
        self.sqlw("DROP TABLE invoice_payments"); self.sqlw("DROP TABLE warning_confirmations"); self.sqlw("DELETE FROM settings WHERE key=?", (ap.MIGRATION_KEY,))
        m.init()
        self.assertEqual(sorted(r[1] for r in self.sql("PRAGMA table_info(projects)")), sorted(pb))
        for c in ("affaire_closed_at", "affaire_closed_by", "affaire_closed_note"): self.assertIn(c, pb)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM sqlite_master WHERE name IN ('invoice_payments','warning_confirmations')"), 2)
        for t, rows in before.items():
            now = [tuple(r) for r in self.sql(f"SELECT * FROM {t} ORDER BY 1")]
            if t == "settings": now = [r for r in now if r[0] != ap.MIGRATION_KEY]; rows = [r for r in rows if r[0] != ap.MIGRATION_KEY]
            self.assertEqual(now, rows, t)          # rien d'existant n'a bougé
        m.init(); m.init()                          # idempotent
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoice_payments"), 1)

    def test_drapeau_eteint_cree_les_structures_mais_ne_presume_rien(self):
        os.environ.pop(ap.FLAG, None)
        self.facture(300); self.sqlw("DELETE FROM settings WHERE key=?", (ap.MIGRATION_KEY,)); m.init()
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoice_payments"), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM settings WHERE key=?", (ap.MIGRATION_KEY,)), 0)

    def test_regle_des_six_mois_aux_limites_et_reversible(self):
        cutoff = ap.presume_cutoff(TODAY)
        ages = {"veille": (TODAY - (cutoff - timedelta(days=1))).days, "pile": (TODAY - cutoff).days, "lendemain": (TODAY - (cutoff + timedelta(days=1))).days, "vieille": 400, "recente": 10}
        ids = {k: self.facture(v) for k, v in ages.items()}
        self.remigrate()
        r = self.rows()
        for k in ("veille", "vieille"):
            self.assertEqual((r[ids[k]]["paid"], r[ids[k]]["origin"]), (1, ap.PRESUMEE), k)
            self.assertIsNone(r[ids[k]]["paid_on"])                 # date de paiement inconnue : jamais inventée
            self.assertEqual(r[ids[k]]["origin_text"], "présumée payée (plus de 6 mois)")
        for k in ("pile", "lendemain", "recente"):
            self.assertEqual((r[ids[k]]["paid"], r[ids[k]]["origin"], r[ids[k]]["to_confirm"]), (0, ap.A_CONFIRMER, True), k)
        # marqueur : une 2e migration ne refait rien, même si le temps passe
        self.sqlw("UPDATE invoice_payments SET paid=0,origin='a_confirmer'"); m.init()
        self.assertEqual(self.scalar("SELECT SUM(paid) FROM invoice_payments"), 0)
        # réversible : une présomption se corrige
        self.remigrate()
        c = m.db()
        try: ap.set_unpaid(c, ids["vieille"], "test", rules.utc_now_iso()); c.commit()
        finally: c.close()
        self.assertEqual((self.rows()[ids["vieille"]]["paid"], self.rows()[ids["vieille"]]["origin"]), (0, ap.CONFIRMEE))

    def test_une_facture_emise_apres_la_migration_est_a_confirmer(self):
        self.remigrate(); iid = self.facture(5)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoice_payments WHERE invoice_id=?", (iid,)), 0)
        r = self.rows()[iid]; self.assertTrue(r["to_confirm"]); self.assertEqual(r["paid"], 0)

    def test_annulation_de_la_migration_ne_touche_pas_les_factures(self):
        iid = self.facture(10); snap = [tuple(x) for x in self.sql("SELECT * FROM invoices")]
        self.sqlw("DROP TABLE invoice_payments"); self.sqlw("DROP TABLE warning_confirmations")
        self.sqlw("ALTER TABLE projects DROP COLUMN affaire_closed_at"); self.sqlw("ALTER TABLE projects DROP COLUMN affaire_closed_by"); self.sqlw("ALTER TABLE projects DROP COLUMN affaire_closed_note")
        self.assertEqual([tuple(x) for x in self.sql("SELECT * FROM invoices")], snap)
        m.init()

    def test_sauvegarde_json_contient_les_nouvelles_tables(self):
        iid = self.facture(10); self.c.post(f"/paiement/{iid}/payee", data={"paid_on": iso(TODAY)})
        c = m.db()
        try: names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        finally: c.close()
        self.assertIn("invoice_payments", names); self.assertIn("warning_confirmations", names)


# --- clôture des affaires ---------------------------------------------------------------------------------------------------------------------
class Cloture(AP):
    def test_cloture_masque_la_premiere_page_mais_reste_consultable(self):
        pid = self.affaire("Affaire STC GEM test"); iid = self.facture(60, pid=pid)
        self.assertIn("Affaire STC GEM test", rings(self.home())); self.assertIn("Affaire STC GEM test", synth(self.home()))
        r = self.c.post(f"/affaire/{pid}/cloturer", data={"confirmer": "1", "note": "affaire terminée"}); self.assertEqual(r.status_code, 302)
        self.assertIn("clôturée", " ".join(self.flashes()))
        h = self.home()
        self.assertNotIn("Affaire STC GEM test", rings(h)); self.assertNotIn("Affaire STC GEM test", synth(h))
        # consultable : filtre « Affaires clôturées »
        hc = self.home("?tab=mandates&aff=cloturees")
        self.assertIn("Affaires clôturées (1)", hc); self.assertRegex(hc, r'id="affairesFiltre"')
        det = hc[hc.index("Détail des mandats"):]; self.assertIn("Affaire STC GEM test", det.split("</table>")[0]); self.assertIn("Rouvrir l'affaire", det)
        self.assertNotIn("Affaire STC GEM test", self.home("?tab=mandates").split("Détail des mandats")[1].split("</table>")[0])      # par défaut : en cours
        self.assertIn("Affaire STC GEM test", self.home("?tab=mandates&aff=toutes").split("Détail des mandats")[1].split("</table>")[0])
        # date et auteur enregistrés ; facture et historique intacts
        row = self.sql("SELECT affaire_closed_at,affaire_closed_by,affaire_closed_note,active FROM projects WHERE id=?", (pid,))[0]
        self.assertTrue(row[0]); self.assertEqual(row[1], m.SEC["user"]); self.assertEqual(row[2], "affaire terminée"); self.assertEqual(row[3], 1)
        self.assertEqual(self.scalar("SELECT status FROM invoices WHERE id=?", (iid,)), "issued")
        self.assertEqual(self.c.get(f"/invoice/{iid}.pdf").status_code, 200)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event='affaire_cloturee'"), 1)

    def test_reouverture(self):
        pid = self.affaire("Affaire rouverte test"); self.c.post(f"/affaire/{pid}/cloturer", data={"confirmer": "1"})
        self.assertNotIn("Affaire rouverte test", synth(self.home()))
        self.assertEqual(self.c.post(f"/affaire/{pid}/rouvrir").status_code, 302)
        self.assertIn("Affaire rouverte test", synth(self.home())); self.assertIn("Affaire rouverte test", rings(self.home()))
        self.assertIsNone(self.scalar("SELECT affaire_closed_at FROM projects WHERE id=?", (pid,)))
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event='affaire_rouverte'"), 1)
        self.flashes(); self.c.post(f"/affaire/{pid}/rouvrir"); self.assertIn("n'était pas clôturée", " ".join(self.flashes()))

    def test_sans_confirmation_rien_ne_change(self):
        pid = self.affaire("Affaire sans confirmation"); self.c.post(f"/affaire/{pid}/cloturer", data={})
        self.assertIn("refusée", " ".join(self.flashes())); self.assertIsNone(self.scalar("SELECT affaire_closed_at FROM projects WHERE id=?", (pid,)))

    def test_confirmation_dans_la_page_sans_fenetre_du_navigateur(self):
        pid = self.affaire("Affaire page"); h = self.home("?tab=mandates")
        self.assertIn(f'id="aff-close-{pid}"', h); self.assertIn("Oui, clôturer l'affaire", h)
        self.assertNotIn("data-confirm", h[h.index(f'id="aff-close-{pid}"'):][:900])

    def test_clotures_n_efface_pas_le_mandat_actif_ni_les_saisies(self):
        pid = self.affaire(); self.entry(pid, iso(TODAY), 4); self.c.post(f"/affaire/{pid}/cloturer", data={"confirmer": "1"})
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM entries WHERE project_id=?", (pid,)), 1)
        self.assertEqual(self.scalar("SELECT active FROM projects WHERE id=?", (pid,)), 1)

    def test_drapeau_eteint_premiere_page_inchangee_et_routes_absentes(self):
        os.environ.pop(ap.FLAG, None); pid = self.affaire("Affaire drapeau eteint")
        self.assertEqual(self.c.post(f"/affaire/{pid}/cloturer", data={"confirmer": "1"}).status_code, 404)
        self.assertEqual(self.c.get("/paiements").status_code, 404); self.assertEqual(self.c.post("/quittance/confirmer", data={"key": "po_solde:1"}).status_code, 404)
        h = self.home(); self.assertIn("Affaire drapeau eteint", rings(h)); self.assertNotIn("affairesFiltre", h); self.assertNotIn("Clôturer l'affaire", h); self.assertNotIn("lienPaiements", h)
        self.assertEqual(self.c.get(f"/facture/1/relance.pdf").status_code, 404)

    def test_routes_demandent_une_connexion(self):
        pid = self.affaire(); self.c.post("/logout")
        for meth, url in (("post", f"/affaire/{pid}/cloturer"), ("get", "/paiements"), ("post", "/paiement/1/payee"), ("get", "/facture/1/relance.pdf"), ("post", "/quittance/confirmer")):
            r = getattr(self.c, meth)(url); self.assertIn(r.status_code, (302, 401), url); self.assertIn("/login", r.headers.get("Location", "/login"))


# --- paiements ---------------------------------------------------------------------------------------------------------------------------------
class Paiements(AP):
    def test_file_une_par_une_puis_correction(self):
        a, b, c3 = self.facture(90), self.facture(60), self.facture(20); self.remigrate()
        h = self.c.get("/paiements").get_data(as_text=True)
        self.assertIn('data-facture="%d"' % a, h.split('id="impayees"')[0])         # la plus ancienne d'abord, seule affichée dans la file
        self.assertNotIn('data-facture="%d"' % b, h.split('id="impayees"')[0]); self.assertIn("facture 1 sur 3", h)
        for need in ("Marquer payée", "Pas encore payée", self.scalar("SELECT number FROM invoices WHERE id=?", (a,)), "Client Fictif SA"): self.assertIn(need, h)
        self.c.post(f"/paiement/{a}/payee", data={"paid_on": iso(TODAY - timedelta(days=50))}); self.assertIn("enregistré", " ".join(self.flashes()))
        h = self.c.get("/paiements").get_data(as_text=True); self.assertIn("facture 1 sur 2", h); self.assertIn('data-facture="%d"' % b, h.split('id="impayees"')[0])
        self.c.post(f"/paiement/{b}/pas-payee")
        r = self.rows(); self.assertEqual((r[a]["paid"], r[a]["paid_on"], r[a]["origin"], r[a]["confirmed_by"]), (1, iso(TODAY - timedelta(days=50)), ap.CONFIRMEE, m.SEC["user"]))
        self.assertEqual((r[b]["paid"], r[b]["to_confirm"], r[b]["origin"]), (0, False, ap.CONFIRMEE))         # a répondu : sort de la file, reste impayée
        self.assertTrue(r[c3]["to_confirm"])
        # corriger plus tard : nouvelle date, puis « finalement pas payée »
        self.c.post(f"/paiement/{a}/payee", data={"paid_on": iso(TODAY - timedelta(days=45))}); self.assertEqual(self.rows()[a]["paid_on"], iso(TODAY - timedelta(days=45)))
        self.c.post(f"/paiement/{a}/pas-payee"); self.assertEqual(self.rows()[a]["paid"], 0)
        self.assertGreaterEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event IN ('paiement_confirme','paiement_non_recu')"), 4)

    def test_dates_de_paiement_controlees(self):
        iid = self.facture(30)
        for bad, why in ((iso(TODAY + timedelta(days=1)), "futur"), (iso(TODAY - timedelta(days=31)), "précède"), ("", "illisible"), ("31.12.2026", "illisible"), ("2026-02-30", "illisible")):
            self.c.post(f"/paiement/{iid}/payee", data={"paid_on": bad}); self.assertIn(why, " ".join(self.flashes()), bad)
            self.assertEqual(self.rows()[iid]["paid"], 0)
        self.c.post(f"/paiement/{iid}/payee", data={"paid_on": iso(TODAY - timedelta(days=30))}); self.assertEqual(self.rows()[iid]["paid"], 1)     # le jour de la facture : admis
        self.assertEqual(self.c.post("/paiement/99999/payee", data={"paid_on": iso(TODAY)}).status_code, 302); self.assertIn("introuvable", " ".join(self.flashes()))

    def test_un_brouillon_n_a_pas_de_paiement(self):
        pid = self.affaire(); did = self.draft(pid, iso(TODAY), iso(TODAY), 1)[0]
        self.c.post(f"/paiement/{did}/payee", data={"paid_on": iso(TODAY)}); self.assertIn("introuvable", " ".join(self.flashes()))
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoice_payments"), 0); self.assertNotIn(did, self.rows())

    def test_montant_du_deduit_les_notes_de_credit_imputees(self):
        iid = self.facture(10); c = m.db()
        try: amounts = m.invoice_due_amounts(c); ttc = rules.invoice_amounts_full(c, c.execute("SELECT * FROM invoices WHERE id=?", (iid,)).fetchone())["ttc"]
        finally: c.close()
        self.assertEqual(amounts[iid], ttc)

    def test_ecran_signale_les_retards_et_propose_la_relance(self):
        old, young = self.facture(55), self.facture(12); self.remigrate()
        h = self.c.get("/paiements").get_data(as_text=True); imp = h.split('id="impayees"')[1].split('id="payees"')[0]
        self.assertIn(f"/facture/{old}/relance.pdf", imp); self.assertNotIn(f"/facture/{young}/relance.pdf", imp); self.assertIn("1 facture à relancer", h)

    def test_tableau_de_bord_signale_a_confirmer_et_impayes(self):
        self.facture(55); self.remigrate(); h = self.home()
        self.assertIn('data-todo="paiements_a_confirmer"', h); self.assertIn('data-todo="impayes"', h); self.assertIn("Paiements des factures", h)


# --- règle des 40 jours et pop-up -------------------------------------------------------------------------------------------------------------
class Rappel(AP):
    def popup(self, html): return 'id="imp-rappel"' in html

    def test_regle_de_l_echeance_sur_la_base(self):
        a30, a31, a29 = self.facture(30), self.facture(31), self.facture(29); self.remigrate()
        over = {r["id"] for r in ap.unpaid_overdue(list(self.rows().values()))}
        self.assertEqual(over, {a31})
        self.assertEqual(self.rows()[a31]["days_late"], 1); self.assertEqual(self.rows()[a31]["due_date"], TODAY - timedelta(days=1))
        paid = self.facture(90); self.c.post(f"/paiement/{paid}/payee", data={"paid_on": iso(TODAY - timedelta(days=60))})
        self.assertNotIn(paid, {r["id"] for r in ap.unpaid_overdue(list(self.rows().values()))})
        old = self.facture(500); self.remigrate()
        self.assertNotIn(old, {r["id"] for r in ap.unpaid_overdue(list(self.rows().values()))})      # présumée payée au lancement : pas de rappel

    def test_sans_delai_saisi_30_jours_par_defaut_et_message_clair(self):
        sans = self.facture(120, delay=None); self.remigrate(); r = self.rows()[sans]
        self.assertTrue(r["overdue"]); self.assertEqual((r["delay"], r["delay_from"]), (30, "defaut")); self.assertNotIn("no_delay", r)
        self.assertEqual([x["id"] for x in ap.unpaid_overdue(list(self.rows().values()))], [sans])
        self.login(); h0 = self.home(); self.assertTrue(self.popup(h0))                                    # BILL-AP-DELAI-30 : relancée, rien n'est plus « non saisi »
        h = self.c.get("/paiements").get_data(as_text=True)
        for old in ("sans délai de paiement saisi", "délai de paiement non saisi", "pas de relance", "Sans délai saisi, aucune relance"): self.assertNotIn(old, h, old)
        self.assertIn("par défaut (30 jours)", h); self.assertIn(f"/facture/{sans}/relance.pdf", h)
        self.assertEqual(self.c.get(f"/facture/{sans}/relance.pdf").status_code, 200)

    def test_defaut_30e_et_31e_jour_sur_la_base(self):
        a30, a31, a29 = (self.facture(n, delay=None) for n in (30, 31, 29)); self.remigrate(); rows = self.rows()
        self.assertEqual({r["id"] for r in ap.unpaid_overdue(list(rows.values()))}, {a31})
        self.assertEqual((rows[a30]["days_late"], rows[a31]["days_late"], rows[a29]["days_late"]), (0, 1, -1))
        self.assertEqual(rows[a31]["due_date"], TODAY - timedelta(days=1)); self.assertEqual(rows[a31]["delay_from"], "defaut")
        self.assertEqual(self.c.get(f"/facture/{a30}/relance.pdf").status_code, 409); self.assertEqual(self.c.get(f"/facture/{a31}/relance.pdf").status_code, 200)
        h = self.c.get("/paiements").get_data(as_text=True); imp = h.split('id="impayees"')[1].split('id="payees"')[0]
        self.assertIn(f"/facture/{a31}/relance.pdf", imp); self.assertNotIn(f"/facture/{a30}/relance.pdf", imp)
        self.assertIn("par défaut (30 jours)", imp); self.assertIn("1 facture à relancer", h)

    def test_defaut_jamais_de_relance_pour_payee_presumee_compensee(self):
        paid = self.facture(90, delay=None); pres = self.facture(400, delay=None); comp = self.facture(60, delay=None, qty=1); self.remigrate()
        self.c.post(f"/paiement/{paid}/payee", data={"paid_on": iso(TODAY - timedelta(days=10))})
        self.assertEqual(self.scalar("SELECT origin FROM invoice_payments WHERE invoice_id=?", (pres,)), ap.PRESUMEE)
        c = m.db()
        try: ttc = m.invoice_due_amounts(c)[comp]
        finally: c.close()
        autre = self.facture(200); c = m.db()
        try:
            c.execute("INSERT INTO credit_notes(reference,invoice_id,amount,reason,status,issued_at,qty,unit_rate,vat,treatment) VALUES('NC-D30',?,?,'test','issued',?,1,?,0,'compensation')",
                      (autre, float(ttc), (datetime.utcnow() - timedelta(days=60)).isoformat(timespec="seconds"), float(ttc)))
            cid = c.execute("SELECT id FROM credit_notes WHERE reference='NC-D30'").fetchone()[0]
            c.execute("INSERT INTO credit_operations(credit_note_id,kind,amount,target_invoice_id,target_label,created_at) VALUES(?,?,?,?,?,?)", (cid, "offset", float(ttc), comp, "test", rules.utc_now_iso())); c.commit()
        finally: c.close()
        over = {r["id"] for r in ap.unpaid_overdue(list(self.rows().values()))}
        for iid, why in ((paid, "payée"), (pres, "présumée payée"), (comp, "entièrement couverte par une note de crédit")): self.assertNotIn(iid, over, why)
        for iid in (paid, pres, comp): self.assertEqual(self.c.get(f"/facture/{iid}/relance.pdf").status_code, 409, iid)
        self.login(); self.assertNotIn(f'data-facture="{pres}"', self.home())

    def test_defaut_affaire_cloturee(self):
        """Une affaire clôturée n'efface pas ses factures : une facture impayée de plus de 30 jours reste suivie et relançable (la clôture ne change rien aux paiements)."""
        pid = self.affaire(); iid = self.facture(45, pid=pid, delay=None); self.remigrate()
        self.assertEqual(self.c.post(f"/affaire/{pid}/cloturer", data={"confirmer": "1"}).status_code, 302)
        self.assertIn(iid, {r["id"] for r in ap.unpaid_overdue(list(self.rows().values()))})
        self.assertEqual(self.c.get(f"/facture/{iid}/relance.pdf").status_code, 200)

    def test_defaut_premier_jour_chez_le_proprietaire(self):
        """Sa base : 2 factures émises, l'une d'il y a ~7 mois (présumée payée), l'autre d'il y a 41 jours (à confirmer, en retard dès l'allumage). Aucun délai saisi."""
        avril = self.facture(228, delay=None); octobre = self.facture(41, delay=None); self.remigrate()
        self.assertEqual(self.scalar("SELECT origin FROM invoice_payments WHERE invoice_id=?", (avril,)), ap.PRESUMEE)
        r = self.rows(); self.assertTrue(r[avril]["paid"] and not r[avril]["overdue"]); self.assertTrue(r[octobre]["to_confirm"] and r[octobre]["overdue"])
        self.assertEqual((r[octobre]["delay_from"], r[octobre]["days_late"]), ("defaut", 11))
        self.login(); h = self.home(); self.assertTrue(self.popup(h))
        pop = h[h.index('id="imp-rappel"'):h.index("</dialog>", h.index('id="imp-rappel"'))]
        self.assertIn(f'data-facture="{octobre}"', pop); self.assertNotIn(f'data-facture="{avril}"', pop)
        self.assertIn('data-todo="impayes"', h); self.assertIn("1 facture dont le délai de paiement est dépassé", h); self.assertIn("1 facture à confirmer", h)

    def test_defaut_a_confirmer_et_en_retard_deux_messages_qui_ne_se_contredisent_pas(self):
        iid = self.facture(45, delay=None); self.remigrate(); r = self.rows()[iid]; self.assertTrue(r["to_confirm"] and r["overdue"])
        self.login(); h = self.home(); pop = h[h.index('id="imp-rappel"'):h.index("</dialog>", h.index('id="imp-rappel"'))]
        self.assertIn("à confirmer : a-t-elle déjà été payée", pop)
        todo = h.split('data-todo="paiements_a_confirmer"')[1].split('data-todo="impayes"')[0]; late = h.split('data-todo="impayes"')[1][:900]
        self.assertIn("a déjà dépassé le délai de paiement", todo); self.assertIn("dites d'abord si le client a payé", todo)
        self.assertIn("pas marquée comme payée", late); self.assertNotIn("non payée", late); self.assertIn("aussi « à confirmer »", late)
        pa = self.c.get("/paiements").get_data(as_text=True); imp = pa.split('id="impayees"')[1].split('id="payees"')[0]
        self.assertIn("dites d'abord si elle a été payée", imp); self.assertNotIn("à relancer : échéance", imp)
        self.c.post(f"/paiement/{iid}/pas-payee")                                                         # réponse « pas encore payée » : plus à confirmer, vraiment à relancer
        imp = self.c.get("/paiements").get_data(as_text=True).split('id="impayees"')[1].split('id="payees"')[0]
        self.assertIn("à relancer : échéance", imp); self.assertNotIn("dites d'abord", imp)
        late = self.home().split('data-todo="impayes"')[1][:900]; self.assertNotIn("aussi « à confirmer »", late)

    def test_saisir_le_delai_par_facture_puis_par_mandat(self):
        pid = self.affaire(); iid = self.facture(50, pid=pid, delay=None); self.remigrate()
        r = self.rows()[iid]; self.assertEqual((r["delay"], r["delay_from"], r["overdue"]), (30, "defaut", True))      # BILL-AP-DELAI-30 : 50 j > 30 j par défaut
        self.c.post(f"/paiement/{iid}/delai", data={"delai": "60", "next": "/paiements"})                 # 60 j > 50 j d'âge : pas encore en retard
        r = self.rows()[iid]; self.assertEqual((r["delay"], r["delay_from"], r["overdue"]), (60, "facture", False))
        self.assertEqual(self.scalar("SELECT payment_days FROM projects WHERE id=?", (pid,)), None)
        self.c.post(f"/paiement/{iid}/delai", data={"delai": "40"}); self.assertTrue(self.rows()[iid]["overdue"])      # échéance il y a 10 j
        self.c.post(f"/paiement/{iid}/delai", data={"delai": "45", "mandat": "1"})
        self.assertEqual(self.scalar("SELECT payment_days FROM projects WHERE id=?", (pid,)), 45)
        for bad in ("0", "366", "abc", "12,5"):
            self.flashes(); self.c.post(f"/paiement/{iid}/delai", data={"delai": bad}); self.assertIn("non enregistré", " ".join(self.flashes()), bad)
        self.assertEqual(self.rows()[iid]["delay"], 45)
        self.c.post(f"/paiement/{iid}/delai", data={"delai": ""}); r = self.rows()[iid]                       # effacé : le délai du mandat s'applique
        self.assertEqual((r["delay"], r["delay_from"]), (45, "mandat"))
        self.sqlw("UPDATE projects SET payment_days=NULL WHERE id=?", (pid,)); r = self.rows()[iid]                       # ni facture ni mandat : retour au défaut
        self.assertEqual((r["delay"], r["delay_from"], r["overdue"]), (30, "defaut", True))
        self.assertEqual(self.rows()[iid]["origin"], ap.A_CONFIRMER); self.assertGreaterEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event='paiement_delai'"), 3)
        self.assertIn("introuvable", (self.flashes(), self.c.post("/paiement/99999/delai", data={"delai": "30"}), " ".join(self.flashes()))[2])

    def test_popup_a_la_connexion_une_fois_par_semaine(self):
        a = self.facture(60); b = self.facture(45); self.remigrate()
        self.assertEqual(self.login().status_code, 302); h = self.home()
        self.assertTrue(self.popup(h)); pop = h[h.index('id="imp-rappel"'):h.index("</dialog>", h.index('id="imp-rappel"'))]
        for n in (a, b):
            self.assertIn(f'data-facture="{n}"', pop); self.assertIn(f"/facture/{n}/relance.pdf", pop); self.assertIn(f"/paiement/{n}/payee", pop)
        for need in ("Marquer payée", "Télécharger la relance (PDF)", "Me le rappeler dans une semaine", "délai de paiement est dépassé", "échéance le"): self.assertIn(need, pop)
        self.assertIn(self.scalar("SELECT number FROM invoices WHERE id=?", (a,)), pop)
        self.assertLess(pop.index(f'data-facture="{a}"'), pop.index(f'data-facture="{b}"'))      # la plus ancienne d'abord
        self.assertFalse(self.popup(self.home()))                                                  # pas deux fois dans la même connexion
        self.login(); self.assertFalse(self.popup(self.home()))                                    # ni à la connexion suivante dans la semaine
        key = ap.user_key(m.SEC["user"]); stored = self.scalar("SELECT value FROM settings WHERE key=?", (key,))
        self.sqlw("UPDATE settings SET value=? WHERE key=?", ((rules.utc_now() - timedelta(days=6, hours=23)).isoformat(timespec="seconds"), key))
        self.login(); self.assertFalse(self.popup(self.home()))                                    # 6 j 23 h : pas encore
        self.sqlw("UPDATE settings SET value=? WHERE key=?", ((rules.utc_now() - timedelta(days=8)).isoformat(timespec="seconds"), key))
        self.login(); self.assertTrue(self.popup(self.home()))                                     # 8 jours : revient
        self.assertGreater(self.scalar("SELECT value FROM settings WHERE key=?", (key,)), stored[:10])      # la date avance
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event='impayes_rappel_affiche'"), 2)

    def test_une_consultation_n_ecrit_rien(self):
        self.facture(60); self.remigrate(); self.login()
        def snap(): return (self.sql("SELECT * FROM settings"), self.scalar("SELECT COUNT(*) FROM audit"), self.sql("SELECT * FROM invoice_payments"))
        self.home(); s1 = snap()
        for _ in range(3): self.home(); self.c.get("/paiements")
        self.assertEqual(snap(), s1)

    def test_silence_sans_impaye_ou_drapeau_eteint_ou_mauvais_mot_de_passe(self):
        self.facture(10); self.remigrate(); self.login(); self.assertFalse(self.popup(self.home()))
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM settings WHERE key LIKE 'impayes_rappel_dernier:%'"), 0)
        self.facture(80); self.remigrate(); self.c.post("/logout")
        self.c.post("/login", data={"username": m.SEC["user"], "password": "mauvais"})
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM settings WHERE key LIKE 'impayes_rappel_dernier:%'"), 0)     # un échec n'arme rien
        os.environ.pop(ap.FLAG, None); self.login(); h = self.home(); self.assertFalse(self.popup(h)); self.assertNotIn('data-todo="impayes"', h)

    def test_marquer_payee_depuis_le_popup_garde_le_popup_sur_le_reste(self):
        a = self.facture(60); b = self.facture(50); self.remigrate(); self.login(); self.home()
        self.c.post(f"/paiement/{a}/payee", data={"paid_on": iso(TODAY - timedelta(days=5)), "popup": "1", "next": "/"})
        h = self.home(); self.assertTrue(self.popup(h)); pop = h[h.index('id="imp-rappel"'):]
        self.assertNotIn(f'data-facture="{a}"', pop.split("</dialog>")[0]); self.assertIn(f'data-facture="{b}"', pop.split("</dialog>")[0])
        self.c.post(f"/paiement/{b}/payee", data={"paid_on": iso(TODAY - timedelta(days=5)), "popup": "1", "next": "/"}); self.assertFalse(self.popup(self.home()))

    def test_me_le_rappeler_dans_une_semaine(self):
        self.facture(60); self.remigrate(); self.login()
        key = ap.user_key(m.SEC["user"]); self.sqlw("DELETE FROM settings WHERE key=?", (key,))
        self.assertEqual(self.c.post("/impayes/rappel-plus-tard", data={"next": "/"}).status_code, 302)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM settings WHERE key=?", (key,)), 1); self.login(); self.assertFalse(self.popup(self.home()))

    def test_un_autre_utilisateur_a_son_propre_rythme(self):
        self.facture(60); self.remigrate(); c = m.db()
        try:
            now = rules.utc_now(); today = rules.local_today(); amounts = m.invoice_due_amounts(c)
            self.assertTrue(ap.decide_popup(c, "alice", now, today, amounts)); self.assertFalse(ap.decide_popup(c, "alice", now, today, amounts))
            self.assertTrue(ap.decide_popup(c, "bob", now, today, amounts)); c.commit()
        finally: c.close()

    def test_le_popup_de_la_qr_facture_a_la_priorite(self):
        from app import qr_bill
        self.facture(60); self.remigrate(); self.sqlw("DELETE FROM settings WHERE key=?", (qr_bill.REMINDER_KEY,))
        self.login(); h = self.home()
        self.assertIn('id="qr-rappel"', h); self.assertFalse(self.popup(h))          # un seul pop-up par connexion : celui de la QR-facture
        self.login(); self.assertTrue(self.popup(self.home()))                       # la date des impayés n'avait pas été écrite : il vient à la connexion suivante


# --- PDF de relance -----------------------------------------------------------------------------------------------------------------------------
class Relance(AP):
    def pdf_of(self, iid): return self.c.get(f"/facture/{iid}/relance.pdf")

    def test_contenu_du_pdf(self):
        iid = self.facture(61); self.remigrate(); r = self.pdf_of(iid)
        self.assertEqual((r.status_code, r.mimetype), (200, "application/pdf")); self.assertIn("relance-", r.headers["Content-Disposition"])
        txt = pdf_text(r.data); full = "\n".join(txt) if isinstance(txt, (list, tuple)) else str(txt)
        number = self.scalar("SELECT number FROM invoices WHERE id=?", (iid,)); inv_date = (TODAY - timedelta(days=61)).strftime("%d.%m.%Y")
        c = m.db()
        try: due = relance_pdf.amount_due(relance_pdf.header_of(c, iid))
        finally: c.close()
        for need in ("RAPPEL DE PAIEMENT", number, inv_date, "Client Fictif SA", "Rue Imaginaire 1", "Emetteur SA", "Rue du Lac 1", f"IBAN: {VALID_IBAN}",
                     "Montant dû", "Délai de paiement", "30 jours", "Échéance", (TODAY - timedelta(days=31)).strftime("%d.%m.%Y"), TODAY.strftime("%d.%m.%Y"), "Sauf erreur de notre part", "le délai de paiement de la facture", "Madame, Monsieur", "meilleures salutations",
                     "ne pas tenir compte de ce rappel"):
            self.assertIn(need, full, need)
        self.assertIn(re.sub(r"[  ]", " ", f"{due:,.2f}".replace(",", " ").replace(".", ",")) + " CHF", full.replace("\xa0", " ").replace(" ", " "))
        self.assertEqual(self.pages(r.data), 1)
        self.assertIn("est\ndépassé", full.replace(", est\n", ", est\n"))      # « le délai de paiement ... est dépassé » (retour à la ligne du PDF)
        for banned in ("Jours écoulés", "jours après", "61 jours", "jours de retard", "retard de"): self.assertNotIn(banned, full, banned)       # jamais le nombre de jours de retard

    def test_pas_de_relance_si_l_echeance_n_est_pas_depassee(self):
        iid = self.facture(20); self.remigrate(); r = self.pdf_of(iid)
        self.assertEqual(r.status_code, 409); self.assertIn("pas encore dépassé", r.get_data(as_text=True))

    def test_le_montant_est_celui_de_la_facture_emise(self):
        iid = self.facture(61, qty=2); h = relance_pdf.header_of(m.db(), iid)
        self.assertEqual(relance_pdf.amount_due(h), __import__("decimal").Decimal(str(h["amounts"]["ttc"])))

    def test_qr_facture_ajoutee_quand_active_pour_la_facture(self):
        os.environ["QR_BILL_ENABLED"] = "1"; self.structure()
        sans = self.facture(61); avec = self.facture(62, pid=self.pid, qr=True)       # self.pid : le mandat dont l'adresse structurée est vérifiée
        self.assertEqual(self.scalar("SELECT qr_bill FROM invoices WHERE id=?", (avec,)), 1)
        self.assertEqual(self.pages(self.pdf_of(sans).data), 1)
        r = self.pdf_of(avec).data; self.assertEqual(self.pages(r), 2)
        os.environ.pop("QR_BILL_ENABLED", None); self.assertEqual(self.pages(self.pdf_of(avec).data), 1)       # option générale éteinte : pas de bulletin

    def test_refus_pour_un_brouillon_ou_une_facture_inconnue(self):
        pid = self.affaire(); did = self.draft(pid, iso(TODAY), iso(TODAY), 1)[0]
        self.assertEqual(self.pdf_of(did).status_code, 409); self.assertEqual(self.pdf_of(99999).status_code, 409)

    def test_la_facture_emise_et_son_pdf_fige_ne_changent_pas(self):
        iid = self.facture(61); before = self.scalar("SELECT pdf_sha256 FROM invoice_snapshots WHERE invoice_id=?", (iid,))
        self.pdf_of(iid); self.c.post(f"/paiement/{iid}/payee", data={"paid_on": iso(TODAY)})
        self.assertEqual(self.scalar("SELECT pdf_sha256 FROM invoice_snapshots WHERE invoice_id=?", (iid,)), before)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE detail LIKE '%relance%'"), 0)      # rien n'est enregistré par la génération


# --- quittance des messages rouges -----------------------------------------------------------------------------------------------------------------
class Quittance(AP):
    def depassement(self, pid=None, ordered="3", days=5):
        """Mandat à 3 j commandés, `days` j facturés (émission : le dépassement est un avertissement, il ne bloque pas)."""
        pid = pid or self.mandate(name=f"Mandat PO {os.urandom(2).hex()}", start="2019-01-01", months="200", ordered=ordered)
        d = iso(TODAY - timedelta(days=3)); iid = self.draft(pid, d, d, days, invoice_date=d)[0]; self.issue(iid); return pid, iid

    def balance_card(self, html, pid):
        a = html.index(f'id="mandat-{pid}"'); return html[a:html.index('class="bal"', a + 10) if 'class="bal"' in html[a + 10:] else a + 3000]

    def test_rouge_puis_confirme_en_gris(self):
        pid, _ = self.depassement(); card = self.balance_card(self.home(), pid)
        self.assertIn('data-quittance="red"', card); self.assertIn("Dépassement à examiner", card); self.assertIn("Confirmer le dépassement", card)
        r = self.c.post("/quittance/confirmer", data={"key": f"po_solde:{pid}", "reason": "bon de commande complémentaire signé", "next": "/?tab=billing"}); self.assertEqual(r.status_code, 302)
        self.assertIn("/?tab=billing", r.headers["Location"])
        row = self.sql("SELECT * FROM warning_confirmations WHERE key=?", (f"po_solde:{pid}",))[0]
        self.assertEqual((row["kind"], float(row["value"]), row["reason"], row["confirmed_by"]), ("num", 2.0, "bon de commande complémentaire signé", m.SEC["user"]))     # valeur au moment de la confirmation
        self.assertTrue(row["confirmed_at"])
        card = self.balance_card(self.home(), pid)
        self.assertIn('data-quittance="confirmed"', card); self.assertNotIn('data-quittance="red"', card); self.assertNotIn('class="warnbox"', card)
        self.assertIn(f"par {m.SEC['user']}", card); self.assertIn("bon de commande complémentaire signé", card); self.assertIn("Annuler la confirmation", card)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event='avertissement_confirme'"), 1)
        h = self.home(); self.assertNotIn('data-quittance="red"', synth(h))      # même quittance au tableau de bord

    def test_redevient_rouge_si_le_depassement_grandit(self):
        pid, _ = self.depassement(days=5); self.c.post("/quittance/confirmer", data={"key": f"po_solde:{pid}"})
        self.assertIn('data-quittance="confirmed"', self.balance_card(self.home(), pid))
        d = iso(TODAY - timedelta(days=2)); j2 = self.draft(pid, d, d, 1, invoice_date=d)[0]; self.issue(j2)      # +1 j : 3 j de dépassement
        card = self.balance_card(self.home(), pid)
        self.assertIn('data-quittance="red"', card); self.assertIn("Aggravé depuis la confirmation", card); self.assertIn("2,00 j confirmés, 3,00 j maintenant", card)
        self.c.post("/quittance/confirmer", data={"key": f"po_solde:{pid}", "reason": "nouveau dépassement vu"})        # on peut confirmer à nouveau
        self.assertAlmostEqual(float(self.scalar("SELECT value FROM warning_confirmations WHERE key=?", (f"po_solde:{pid}",))), 3.0)
        self.assertIn('data-quittance="confirmed"', self.balance_card(self.home(), pid))

    def test_annulation_de_la_confirmation(self):
        pid, _ = self.depassement(); self.c.post("/quittance/confirmer", data={"key": f"po_solde:{pid}"})
        self.assertEqual(self.c.post("/quittance/annuler", data={"key": f"po_solde:{pid}"}).status_code, 302)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM warning_confirmations"), 0); self.assertIn('data-quittance="red"', self.balance_card(self.home(), pid))
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event='avertissement_confirmation_annulee'"), 1)
        self.flashes(); self.c.post("/quittance/annuler", data={"key": f"po_solde:{pid}"}); self.assertIn("Aucune confirmation", " ".join(self.flashes()))

    def test_la_valeur_vient_du_serveur_et_les_cles_sont_controlees(self):
        pid, _ = self.depassement(days=5)
        self.c.post("/quittance/confirmer", data={"key": f"po_solde:{pid}", "value": "999", "kind": "str"})
        self.assertEqual(float(self.scalar("SELECT value FROM warning_confirmations")), 2.0)           # un chiffre envoyé par le navigateur est ignoré
        for bad in ("", "po_solde:abc", "po_solde:99999", "autre:1", "po_solde", "'; DROP TABLE x;--"):
            self.flashes(); self.c.post("/quittance/confirmer", data={"key": bad}); self.assertIn("non enregistrée", " ".join(self.flashes()), bad)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM warning_confirmations"), 1)
        ok = self.affaire(); self.flashes(); self.c.post("/quittance/confirmer", data={"key": f"po_solde:{ok}"}); self.assertIn("plus de dépassement", " ".join(self.flashes()))
        self.flashes(); self.c.post("/quittance/confirmer", data={"key": f"po_solde:{pid}", "reason": "x" * 301}); self.assertIn("trop long", " ".join(self.flashes()))

    def test_redirection_limitee_au_site(self):
        pid, _ = self.depassement()
        for nxt in ("https://exemple.org/", "//exemple.org", "/\\exemple", "/autre"):
            r = self.c.post("/quittance/confirmer", data={"key": f"po_solde:{pid}", "next": nxt}); self.assertEqual(r.headers["Location"].split("?")[0].rstrip("/"), "", nxt)

    def test_page_d_emission_depassement_confirmable(self):
        pid = self.mandate(name="Mandat PO emission", start="2019-01-01", months="200", ordered="3")
        d = iso(TODAY - timedelta(days=3)); did = self.draft(pid, d, d, 5, invoice_date=d)[0]
        h = self.c.get(f"/issue/{did}").get_data(as_text=True); self.assertIn("Dépassement du bon de commande", h); self.assertIn('data-key="po_emission:%d"' % did, h)
        self.c.post("/quittance/confirmer", data={"key": f"po_emission:{did}", "reason": "accord du client", "next": f"/issue/{did}"})
        h = self.c.get(f"/issue/{did}").get_data(as_text=True); self.assertIn('data-quittance="confirmed"', h); self.assertIn("accord du client", h)
        self.c.post(f"/invoice/{did}/edit", data={"period_from": d, "period_to": d, "qty": "6", "unit": "day", "invoice_date": d})
        h = self.c.get(f"/issue/{did}").get_data(as_text=True); self.assertIn("Aggravé", h)

    def test_ordre_chronologique_se_confirme_et_revient_si_la_donnee_change(self):
        pid = self.mandate(name="Mandat ordre", start="2019-01-01", months="200", ordered="900")
        d1, d2, d3 = (iso(TODAY - timedelta(days=n)) for n in (9, 8, 7))
        late = self.draft(pid, d3, d3, 1, invoice_date=d3)[0]; self.issue(late)
        early = self.draft(pid, d1, d1, 1, invoice_date=d1)[0]
        h = self.c.get(f"/issue/{early}").get_data(as_text=True); self.assertIn("Émission hors ordre chronologique", h)
        self.c.post("/quittance/confirmer", data={"key": f"ordre_chrono:{early}"}); h = self.c.get(f"/issue/{early}").get_data(as_text=True)
        self.assertIn('data-quittance="confirmed"', h)
        self.sqlw("UPDATE warning_confirmations SET value='AUTRE-NUMERO' WHERE key=?", (f"ordre_chrono:{early}",))      # la donnée change : rouge
        h = self.c.get(f"/issue/{early}").get_data(as_text=True); self.assertIn("la donnée a changé", h)

    def test_echeance_de_note_de_credit_confirmable(self):
        key_prefix = "credit_echeance:"
        pid = self.affaire(); iid = self.facture(60, pid=pid)
        m_ = m.db()
        try:
            m_.execute("INSERT INTO credit_notes(reference,invoice_id,amount,reason,status,issued_at,qty,unit_rate,vat,treatment,refund_due_on) VALUES('NC-T',?,100,'test','issued',?, 1,100,0,'remboursement',?)",
                       (iid, rules.utc_now_iso(), iso(TODAY - timedelta(days=5)))); cid = m_.execute("SELECT id FROM credit_notes WHERE reference='NC-T'").fetchone()[0]; m_.commit()
        finally: m_.close()
        h = self.home(); li = h[h.index('data-todo="credit"'):][:2500]; self.assertIn("lv-err", h[h.index('data-todo="credit"') - 40:h.index('data-todo="credit"')]); self.assertIn("Confirmer le dépassement", li)
        self.c.post("/quittance/confirmer", data={"key": key_prefix + str(cid)}); h = self.home()
        self.assertIn("lv-todo", h[h.index('data-todo="credit"') - 40:h.index('data-todo="credit"')]); self.assertIn('data-quittance="confirmed"', h)

    def test_drapeau_eteint_message_rouge_inchange(self):
        pid, _ = self.depassement(); os.environ.pop(ap.FLAG, None); card = self.balance_card(self.home(), pid)
        self.assertIn('class="warnbox"', card); self.assertNotIn("Confirmer le dépassement", card); self.assertNotIn("data-quittance", card)
        self.assertIn("Dépassement à examiner", card)


class CorrectionsCaptures(AP):
    """BILL-AP-FIXES : défauts relevés pendant les captures (docs/captures-affaires-paiements/LISEZMOI.md)."""

    def alertes(self):
        c = m.db()
        try: return cal.alertes(c, rules.local_today(), cal.reglages(rules.get_settings(c)))
        finally: c.close()

    def test_1_colonne_actions_visible_a_1280_sans_toucher_au_mobile(self):
        css = open(os.path.join(os.path.dirname(m.__file__), "templates", "_ds.html"), encoding="utf-8").read()
        a = css.index("BILL-AP-FIXES (1)"); bloc = css[a:css.index("\n}", a) + 2]
        self.assertIn("@media (min-width:761px)", bloc)
        for need in ("position:sticky;right:0", "flex-wrap:wrap", ".aff-confirm", "white-space:normal"): self.assertIn(need, bloc)
        sans_media = bloc.split("@media (min-width:761px)")[0]; self.assertNotIn("sticky", sans_media)      # rien hors de la requête >= 761 px
        self.assertIn("BILL-AP-FIXES (1)", self.home())                                                      # la règle est bien servie dans la page

    def test_2_affaire_cloturee_hors_position_et_hors_alertes_po(self):
        pid = self.affaire("Affaire PO cent pour cent"); self.sqlw("UPDATE projects SET ordered_days=2 WHERE id=?", (pid,))
        d = iso(TODAY - timedelta(days=3)); self.draft(pid, d, d, 2, invoice_date=d)
        c = m.db()
        try: ids = [x["id"] for x in cal.chiffres_mandats(c, TODAY)]
        finally: c.close()
        self.assertIn(pid, ids)
        self.assertIn("Affaire PO cent pour cent", self.home().split("Position des mandats actifs")[1])
        self.assertEqual(self.c.post(f"/affaire/{pid}/cloturer", data={"confirmer": "1"}).status_code, 302)
        c = m.db()
        try: ids = [x["id"] for x in cal.chiffres_mandats(c, TODAY)]
        finally: c.close()
        self.assertNotIn(pid, ids)
        h = self.home(); self.assertNotIn("Affaire PO cent pour cent", h.split("Position des mandats actifs")[1].split("</section>")[0])
        self.assertFalse([a for a in self.alertes() if a["cle"] == f"po-{pid}"])
        self.c.post(f"/affaire/{pid}/rouvrir"); c = m.db()
        try: self.assertIn(pid, [x["id"] for x in cal.chiffres_mandats(c, TODAY)])                           # rouverte : de retour
        finally: c.close()

    def test_2b_drapeau_eteint_une_affaire_reste_dans_la_position(self):
        pid = self.affaire("Affaire drapeau 2b"); self.sqlw("UPDATE projects SET affaire_closed_at='2026-01-01T00:00:00' WHERE id=?", (pid,))
        os.environ.pop(ap.FLAG, None); self.assertIn("Affaire drapeau 2b", self.home().split("Position des mandats actifs")[1])

    def test_3_texte_de_l_echeance_de_paiement(self):
        iid = self.facture(35); self.remigrate(); cle = f"pay-{iid}"
        self.assertFalse([a for a in self.alertes() if a["cle"] == cle])                                     # « à confirmer » : pas d'alerte
        c = m.db()
        try: ap.set_unpaid(c, iid, "admin", rules.utc_now_iso()); c.commit()
        finally: c.close()
        a = [x for x in self.alertes() if x["cle"] == cle]; self.assertEqual(len(a), 1)
        self.assertNotIn("n'est pas suivi dans l'application", a[0]["detail"]); self.assertIn("pas encore payée", a[0]["detail"]); self.assertEqual(a[0]["lien"], "/paiements")
        c = m.db()
        try: ap.set_paid(c, iid, iso(TODAY), "admin", rules.utc_now_iso(), TODAY); c.commit()
        finally: c.close()
        self.assertFalse([x for x in self.alertes() if x["cle"] == cle])                                     # payée : plus d'alerte
        os.environ.pop(ap.FLAG, None)
        a = [x for x in self.alertes() if x["cle"] == cle]; self.assertEqual(len(a), 1); self.assertIn("n'est pas suivi dans l'application", a[0]["detail"])   # drapeau éteint : inchangé

    def test_4_heure_de_la_quittance_en_heure_de_zurich(self):
        self.assertEqual(rules.fr_ts("2026-11-21T09:28:12"), "21.11.2026 à 10:28:12")                        # hiver : UTC+1
        self.assertEqual(rules.fr_ts("2026-07-21 08:28:12"), "21.07.2026 à 10:28:12")                        # été : UTC+2
        pid = self.mandate(name="Mandat quittance heure", start="2019-01-01", months="200", ordered="3")
        d = iso(TODAY - timedelta(days=3)); iid = self.draft(pid, d, d, 5, invoice_date=d)[0]; self.issue(iid)
        self.c.post("/quittance/confirmer", data={"key": f"po_solde:{pid}", "reason": "", "next": "/?tab=billing"})
        self.sqlw("UPDATE warning_confirmations SET confirmed_at='2026-11-21T09:28:12' WHERE key=?", (f"po_solde:{pid}",))
        a = self.home(); a = a[a.index(f'id="mandat-{pid}"'):]
        self.assertIn("21.11.2026 à 10:28:12", a); self.assertNotIn("09:28:12", a)

    def test_5_bouton_marquer_payee(self):
        self.facture(60); self.remigrate(); h = self.c.get("/paiements").get_data(as_text=True)
        self.assertIn("Marquer payée", h); self.assertNotIn("Payée le …", h); self.assertIn("Date du paiement", h)

    def test_6_pdf_relance_etiquette_alignee_et_delai_defaut_30_jours(self):
        iid = self.facture(61); self.remigrate(); from app import pdf_layout as P
        calls = []; orig = P.Doc.text
        P.Doc.text = lambda self_, x, y, t, *a, **k: (calls.append((x, y, t)), orig(self_, x, y, t, *a, **k))[1]
        try: data = self.c.get(f"/facture/{iid}/relance.pdf").data
        finally: P.Doc.text = orig
        lab = [c for c in calls if c[2] == "Adresse de facturation :"]; self.assertEqual(len(lab), 1)
        self.assertEqual(lab[0][0], 390.7); self.assertLess(lab[0][1], 185.4)                                # même colonne que l'adresse, juste au-dessus
        txt = pdf_text(data); full = "\n".join(txt) if isinstance(txt, (list, tuple)) else str(txt)
        self.assertIn("Délai de paiement", full); self.assertIn("30 jours", full)                            # délai saisi pour le mandat (facture() le pose)
        self.assertNotIn("Jours écoulés", full)
        self.sqlw("UPDATE projects SET payment_days=NULL"); self.sqlw("INSERT INTO settings(key,value) VALUES('cal_paiement_jours','45') ON CONFLICT(key) DO UPDATE SET value=excluded.value")
        r = self.c.get(f"/facture/{iid}/relance.pdf"); self.assertEqual(r.status_code, 200)                  # BILL-AP-DELAI-30 : sans délai saisi, 30 jours par défaut (le réglage du calendrier n'est pas le délai de la relance)
        txt = pdf_text(r.data); full = "\n".join(txt) if isinstance(txt, (list, tuple)) else str(txt)
        self.assertIn("30 jours", full); self.assertNotIn("45 jours", full)
        for banned in ("jours de retard", "retard de", "Jours écoulés", "61 jours", "31 jours"): self.assertNotIn(banned, full, banned)      # la lettre ne dit toujours PAS le nombre de jours de retard


class RegimeNormal(AP):
    """Règle 1 : la présomption « plus de 6 mois = payée » n'existe que dans la fenêtre de lancement."""
    LANCEMENT = False

    def test_sans_date_de_lancement_rien_n_est_presume(self):
        old = self.facture(500); self.remigrate()
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoice_payments"), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM settings WHERE key=?", (ap.MIGRATION_KEY,)), 0)
        r = self.rows()[old]; self.assertEqual((r["paid"], r["origin"], r["to_confirm"]), (0, ap.A_CONFIRMER, True))
        self.assertTrue(r["overdue"]); self.assertIn(old, [x["id"] for x in ap.unpaid_overdue(list(self.rows().values()))])      # ancienne impayée : reste relançable
        self.assertEqual(self.c.get(f"/facture/{old}/relance.pdf").status_code, 200)

    def test_fenetre_fermee_ou_facture_emise_apres_le_lancement(self):
        os.environ[ap.LANCEMENT_VAR] = iso(TODAY - timedelta(days=ap.LANCEMENT_FENETRE_JOURS + 5))       # lancement passé depuis plus de la fenêtre
        old = self.facture(500); self.remigrate()
        self.assertEqual((self.rows()[old]["paid"], self.rows()[old]["origin"]), (0, ap.A_CONFIRMER)); self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoice_payments"), 0)
        os.environ[ap.LANCEMENT_VAR] = iso(TODAY - timedelta(days=3)); self.remigrate()                  # fenêtre ouverte, mais facture émise APRÈS le lancement
        self.assertEqual((self.rows()[old]["paid"], self.rows()[old]["origin"]), (0, ap.A_CONFIRMER))
        os.environ[ap.LANCEMENT_VAR] = iso(TODAY); self.remigrate()                                      # émise le jour du lancement : historique
        self.assertEqual((self.rows()[old]["paid"], self.rows()[old]["origin"]), (1, ap.PRESUMEE))
        self.sqlw("UPDATE invoice_payments SET paid=0,origin='a_confirmer'"); os.environ.pop(ap.LANCEMENT_VAR); m.init()
        self.assertEqual(self.scalar("SELECT SUM(paid) FROM invoice_payments"), 0)                        # une fois le marqueur posé / la fenêtre close : plus jamais


# --- règle 7 : messages orange confirmables -----------------------------------------------------------------------------------------------------
class Orange(AP):
    def realise(self, jours=5, ordered="3"):
        pid = self.mandate(name=f"Mandat orange {os.urandom(2).hex()}", start="2019-01-01", months="200", ordered=ordered)
        self.sqlw("INSERT INTO entries(work_date,project_id,hours) VALUES(?,?,?)", (iso(TODAY - timedelta(days=2)), pid, jours * 8)); return pid

    def card(self, html, pid):
        a = html.index(f'id="mandat-{pid}"'); return html[a:a + 4000]

    def test_orange_puis_confirme_en_gris_et_revient_si_ca_grandit(self):
        pid = self.realise(5); h = self.home(); card = self.card(h, pid)
        self.assertIn('data-quittance="orange"', card); self.assertIn("Réalisé &gt; commandé", card); self.assertIn('class="quittance-orange"', card)
        self.assertIn(f'data-key="realise_depasse:{pid}"', rings(h))                                        # aussi sur l'anneau de la première page
        r = self.c.post("/quittance/confirmer", data={"key": f"realise_depasse:{pid}", "reason": "avenant en cours de signature", "next": "/?tab=billing"}); self.assertEqual(r.status_code, 302)
        row = self.sql("SELECT * FROM warning_confirmations WHERE key=?", (f"realise_depasse:{pid}",))[0]
        self.assertEqual((row["kind"], float(row["value"]), row["reason"], row["confirmed_by"]), ("num", 2.0, "avenant en cours de signature", m.SEC["user"]))
        h = self.home(); card = self.card(h, pid)
        self.assertIn('data-quittance="confirmed"', card); self.assertNotIn('data-quittance="orange"', card); self.assertIn("avenant en cours de signature", card); self.assertIn("Annuler la confirmation", card)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event='avertissement_confirme'"), 1)      # même quittance que les rouges
        self.sqlw("INSERT INTO entries(work_date,project_id,hours) VALUES(?,?,?)", (iso(TODAY - timedelta(days=1)), pid, 8))      # +1 j
        card = self.card(self.home(), pid); self.assertIn('data-quittance="orange"', card); self.assertIn("Aggravé depuis la confirmation", card); self.assertIn("2,00 j confirmés, 3,00 j maintenant", card)
        self.c.post("/quittance/annuler", data={"key": f"realise_depasse:{pid}"}); self.assertEqual(self.scalar("SELECT COUNT(*) FROM warning_confirmations"), 0)

    def test_valeur_serveur_et_refus_sans_depassement(self):
        pid = self.realise(5); self.c.post("/quittance/confirmer", data={"key": f"realise_depasse:{pid}", "value": "999"})
        self.assertEqual(float(self.scalar("SELECT value FROM warning_confirmations")), 2.0)
        ok = self.realise(2); self.flashes(); self.c.post("/quittance/confirmer", data={"key": f"realise_depasse:{ok}"}); self.assertIn("plus de dépassement", " ".join(self.flashes()))
        self.flashes(); self.c.post("/quittance/confirmer", data={"key": "realise_depasse:99999"}); self.assertIn("non enregistrée", " ".join(self.flashes()))

    def test_drapeau_eteint_badge_orange_inchange(self):
        pid = self.realise(5); os.environ.pop(ap.FLAG, None); card = self.card(self.home(), pid)
        self.assertIn('<span class="badge b-over">Réalisé &gt; commandé', card); self.assertNotIn("data-quittance", card); self.assertNotIn("Confirmer", card)


if __name__ == "__main__":
    unittest.main()
