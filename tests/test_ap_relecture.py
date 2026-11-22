"""BILL-AP-RELECTURE : relecture adverse du lot « clôture d'affaires, paiements, relances, messages rouges ».
Un test par défaut trouvé (il échouait avant la correction). Données fictives, base jetable (voir tests.test_affaires_paiements.AP).
Lancer :  python -m unittest tests.test_ap_relecture
"""
import os, re, sqlite3, threading, time, unittest
from datetime import datetime, timedelta

import app.app as m
from app import affaires_paiements as ap, billing_rules as rules
from app import pdf_layout as P
from tests.test_affaires_paiements import AP, TODAY, iso
from tests.test_functional import pdf_text


def corps(html):
    """La page sans ses feuilles de style ni ses scripts (les règles CSS du lot sont toujours servies : seul le contenu compte ici)."""
    return re.sub(r"(?s)<(style|script)\b.*?</\1>", "", html)


def pdf_money(v): return P.money(v)


class RelanceFacturePayee(AP):
    """R1 — /facture/<id>/relance.pdf produisait une lettre de rappel pour une facture déjà marquée payée (page restée ouverte, lien gardé)."""

    def test_pas_de_relance_pour_une_facture_payee(self):
        iid = self.facture(45); self.remigrate()
        self.assertEqual(self.c.get(f"/facture/{iid}/relance.pdf").status_code, 200)             # impayée et échue : la lettre existe
        self.c.post(f"/paiement/{iid}/payee", data={"paid_on": iso(TODAY)})
        self.assertEqual(self.scalar("SELECT paid FROM invoice_payments WHERE invoice_id=?", (iid,)), 1)
        r = self.c.get(f"/facture/{iid}/relance.pdf")
        self.assertEqual(r.status_code, 409); self.assertIn("payée", r.get_data(as_text=True)); self.assertNotEqual(r.mimetype, "application/pdf")
        self.c.post(f"/paiement/{iid}/pas-payee")                                                # « finalement pas payée » : la relance redevient possible
        self.assertEqual(self.c.get(f"/facture/{iid}/relance.pdf").status_code, 200)

    def test_pas_de_relance_pour_une_facture_presumee_payee(self):
        iid = self.facture(400); self.remigrate()
        self.assertEqual(self.scalar("SELECT origin FROM invoice_payments WHERE invoice_id=?", (iid,)), ap.PRESUMEE)
        self.assertEqual(self.c.get(f"/facture/{iid}/relance.pdf").status_code, 409)


class QuittanceBrouillonSupprime(AP):
    """R2 — un brouillon créé sans date de facture puis supprimé libère son identifiant (le brouillon suivant le reprend) : la confirmation d'un message rouge
    de l'ancien brouillon (« po_emission:<id> », « ordre_chrono:<id> ») s'appliquait au nouveau, affiché gris « Confirmé » sans que personne ne l'ait confirmé."""

    def brouillon_en_depassement(self, nom, jours):
        pid = self.mandate(name=nom, start="2019-01-01", months="200", ordered="3")
        d = iso(TODAY - timedelta(days=3)); return self.draft(pid, d, d, jours)[0]      # sans date de facture saisie (date d'émission) : aucune trace de date, l'identifiant est réutilisable

    def test_la_confirmation_ne_passe_pas_au_brouillon_suivant(self):
        a = self.brouillon_en_depassement("Mandat A relecture", 5)
        self.c.post("/quittance/confirmer", data={"key": f"po_emission:{a}", "reason": "accord du client A"})
        self.assertIn('data-quittance="confirmed"', self.c.get(f"/issue/{a}").get_data(as_text=True))
        self.assertEqual(self.c.post(f"/invoice/{a}/delete").status_code, 302)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoices WHERE id=?", (a,)), 0)
        b = self.brouillon_en_depassement("Mandat B relecture", 4)                               # autre mandat, autre client, dépassement plus petit
        self.assertEqual(b, a, "le test suppose que SQLite réutilise l'identifiant libéré")
        h = self.c.get(f"/issue/{b}").get_data(as_text=True)
        self.assertIn("Dépassement du bon de commande", h)
        self.assertNotIn('data-quittance="confirmed"', h); self.assertNotIn("accord du client A", h); self.assertIn('data-quittance="red"', h)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM warning_confirmations WHERE key IN (?,?)", (f"po_emission:{a}", f"ordre_chrono:{a}")), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event='avertissement_confirmation_annulee' AND detail LIKE ?", (f"key=po_emission:{a};%",)), 1)

    def test_les_autres_confirmations_restent(self):
        a = self.brouillon_en_depassement("Mandat C relecture", 5); autre = self.brouillon_en_depassement("Mandat D relecture", 5)
        for k in (a, autre): self.c.post("/quittance/confirmer", data={"key": f"po_emission:{k}"})
        self.c.post(f"/invoice/{a}/delete")
        self.assertEqual([r for r in self.rowsq("SELECT key FROM warning_confirmations")], [f"po_emission:{autre}"])

    def rowsq(self, q):
        c = sqlite3.connect(self.db)
        try: return [r[0] for r in c.execute(q)]
        finally: c.close()


class DrapeauEteintAucuneTrace(AP):
    """R3 — drapeau éteint, le badge orange « Réalisé > commandé » était enveloppé dans un cadre « quittance-orange » (fond et bordure orange, pleine largeur) :
    la première page changeait d'aspect dès le déploiement, avant tout allumage."""

    def realise(self, jours=5):
        pid = self.mandate(name=f"Mandat orange relecture {os.urandom(2).hex()}", start="2019-01-01", months="200", ordered="3")
        self.sqlw("INSERT INTO entries(work_date,project_id,hours) VALUES(?,?,?)", (iso(TODAY - timedelta(days=2)), pid, jours * 8)); return pid

    def test_badge_orange_sans_cadre_drapeau_eteint(self):
        self.realise(5); os.environ.pop(ap.FLAG, None); h = corps(self.home())
        self.assertIn('<span class="badge b-over">Réalisé &gt; commandé', h)
        self.assertNotIn("quittance-orange", h); self.assertNotIn("quittance-ok", h); self.assertNotIn("data-quittance", h)
        self.assertEqual(h.count('<span class="badge b-over">Réalisé &gt; commandé'), 2)        # anneau de la première page + détail des mandats, comme avant

    def test_badge_orange_garde_son_alignement_d_origine(self):
        """La règle CSS d'origine du badge (rc33 : sur sa propre ligne, aligné à gauche, pas étiré) ne doit pas avoir changé pour le badge seul."""
        ds = open(os.path.join(os.path.dirname(m.__file__), "templates", "_ds.html"), encoding="utf-8").read()
        self.assertIn(".ringcard.over>.badge{grid-column:1/-1;justify-self:start;max-width:100%}", ds)

    def test_drapeau_allume_le_cadre_orange_est_toujours_la(self):
        self.realise(5); h = corps(self.home())
        self.assertIn('data-quittance="orange"', h); self.assertIn("quittance-orange", h)


class ColonneActions(AP):
    """R5 — la règle « colonne Actions collée à droite » (fond blanc) s'appliquait drapeau éteint, et en thème sombre (thème par défaut) la colonne était un bloc
    blanc avec un texte clair illisible. Constaté à l'écran (captures docs/captures-affaires-paiements/relecture/)."""

    def bloc(self):
        css = open(os.path.join(os.path.dirname(m.__file__), "templates", "_ds.html"), encoding="utf-8").read()
        a = css.index("BILL-AP-FIXES (1)"); return css[a:css.index("\n}", a) + 2]

    def test_drapeau_eteint_le_tableau_des_mandats_reste_comme_avant(self):
        os.environ.pop(ap.FLAG, None); h = corps(self.c.get("/?tab=mandates").get_data(as_text=True))
        self.assertIn('<section class="panel wide p-detail" data-panel="mandates">', h); self.assertNotIn("ap-suivi", h)
        regles = [r for r in self.bloc().split("@media (min-width:761px){", 1)[1].split("}") if "sticky" in r or ".actions" in r]
        self.assertTrue(regles)
        for r in regles:                                                                         # chaque sélecteur exige la classe posée drapeau allumé
            for sel in r.split("{")[0].split(","): self.assertIn(".p-detail.ap-suivi ", sel, r)

    def test_drapeau_allume_la_colonne_reste_collee(self):
        h = corps(self.c.get("/?tab=mandates").get_data(as_text=True))
        self.assertIn('<section class="panel wide p-detail ap-suivi" data-panel="mandates">', h)
        self.assertIn(".p-detail.ap-suivi table.cards td:last-child{position:sticky;right:0", self.bloc())

    def test_theme_sombre_fond_du_theme(self):
        sombre = [r for r in self.bloc().split("}") if "[data-theme=dark]" in r and "td:last-child" in r]
        self.assertEqual(len(sombre), 1); self.assertIn("background:var(--glass)", sombre[0]); self.assertNotIn("#fff", sombre[0])


class RattrapageConcurrent(AP):
    """R4 — le serveur démarre DEUX processus (gunicorn -w 2), chacun lance init() donc le rattrapage des 6 mois. Le second lisait « pas encore fait »
    avant la validation du premier, puis réinsérait les mêmes lignes : erreur d'unicité, processus qui ne démarre pas le jour de l'allumage."""

    def test_deux_rattrapages_en_meme_temps(self):
        vieux, recent = self.facture(400), self.facture(10)
        self.sqlw("DELETE FROM settings WHERE key=?", (ap.MIGRATION_KEY,)); self.sqlw("DELETE FROM invoice_payments")
        a, b = m.connect(self.db), sqlite3.connect(self.db, timeout=15, check_same_thread=False); b.row_factory = sqlite3.Row
        res = {}

        def second():
            try: res["retour"] = ap.backfill(b, rules.local_today(), rules.utc_now_iso()); b.commit()
            except Exception as e: res["erreur"] = e

        try:
            self.assertEqual(ap.backfill(a, rules.local_today(), rules.utc_now_iso()), (1, 1))   # le premier processus a écrit, pas encore validé
            t = threading.Thread(target=second); t.start(); time.sleep(0.6); a.commit(); t.join(20)
            self.assertFalse(t.is_alive())
        finally:
            a.close(); b.close()
        self.assertNotIn("erreur", res, f"le second rattrapage a échoué : {res.get('erreur')!r}")
        self.assertIsNone(res["retour"])                                                         # déjà fait par le premier : rien à refaire
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoice_payments"), 2)
        self.assertEqual(self.scalar("SELECT origin FROM invoice_payments WHERE invoice_id=?", (vieux,)), ap.PRESUMEE)
        self.assertEqual(self.scalar("SELECT origin FROM invoice_payments WHERE invoice_id=?", (recent,)), ap.A_CONFIRMER)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit WHERE event='paiements_migration'"), 1)

    def test_hors_fenetre_le_marqueur_n_est_toujours_pas_pose(self):
        self.facture(400); self.sqlw("DELETE FROM settings WHERE key=?", (ap.MIGRATION_KEY,)); self.sqlw("DELETE FROM invoice_payments")
        os.environ[ap.LANCEMENT_VAR] = iso(TODAY - timedelta(days=ap.LANCEMENT_FENETRE_JOURS + 1)); m.init()
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM settings WHERE key=?", (ap.MIGRATION_KEY,)), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoice_payments"), 0)


class SauvegardeRestauration(AP):
    """R6 — drapeau allumé, pendant la fenêtre de lancement (14 jours), TOUTE restauration d'une sauvegarde JSON était refusée (« le journal d'audit ne peut qu'être
    complété ») : init() faisait le rattrapage des 6 mois aussi sur le fichier vide que la restauration reconstruit, y écrivait une ligne d'audit, et la reconstruction
    (qui vide ce fichier avant d'y verser la sauvegarde) butait sur la protection du journal. Le point était marqué « non vérifié » dans la procédure d'allumage.
    Le test vérifie aussi l'aller-retour : paiements, délais, clôture d'affaire et confirmations reviennent tels qu'à la sauvegarde ; rien n'est présumé de nouveau."""

    def test_un_fichier_neuf_ne_recoit_ni_marqueur_ni_ligne_d_audit(self):
        autre = os.path.join(self.tmp, "reconstruction.db"); m.init(autre)
        c = sqlite3.connect(autre)
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM audit").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM settings WHERE key=?", (ap.MIGRATION_KEY,)).fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM invoice_payments").fetchone()[0], 0)      # la structure, elle, est bien créée
        finally: c.close()

    def etat(self):
        c = sqlite3.connect(self.db)
        try:
            return {"paiements": c.execute("SELECT invoice_id,paid,paid_on,origin,confirmed_by,payment_days FROM invoice_payments ORDER BY invoice_id").fetchall(),
                    "quittances": c.execute("SELECT key,kind,value,reason,confirmed_by FROM warning_confirmations ORDER BY key").fetchall(),
                    "affaires": c.execute("SELECT id,affaire_closed_at,affaire_closed_by,affaire_closed_note,payment_days FROM projects ORDER BY id").fetchall(),
                    "marqueur": c.execute("SELECT value FROM settings WHERE key=?", (ap.MIGRATION_KEY,)).fetchall()}
        finally: c.close()

    def test_aller_retour_sans_perte(self):
        import io, json
        vieux, payee, impayee = self.facture(400), self.facture(50), self.facture(45)
        self.remigrate()
        pid = self.scalar("SELECT project_id FROM invoices WHERE id=?", (payee,))
        self.c.post(f"/paiement/{payee}/payee", data={"paid_on": iso(TODAY - timedelta(days=5))})
        self.c.post(f"/paiement/{impayee}/pas-payee"); self.c.post(f"/paiement/{impayee}/delai", data={"delai": "20"})
        self.c.post(f"/affaire/{pid}/cloturer", data={"confirmer": "1", "note": "terminée (fictif)"})
        over = self.mandate(name="Mandat PO restauration", start="2019-01-01", months="200", ordered="3")
        d = iso(TODAY - timedelta(days=3)); self.issue(self.draft(over, d, d, 5, invoice_date=d)[0])
        self.c.post("/quittance/confirmer", data={"key": f"po_solde:{over}", "reason": "accord (fictif)"})
        avant = self.etat()
        self.assertEqual(len(avant["paiements"]), 3); self.assertEqual(len(avant["quittances"]), 1); self.assertEqual(len(avant["marqueur"]), 1)
        sauvegarde = json.loads(self.c.get("/backup").data)
        # tout est défait après la sauvegarde
        self.c.post(f"/paiement/{payee}/pas-payee"); self.c.post(f"/paiement/{vieux}/pas-payee"); self.c.post(f"/paiement/{impayee}/delai", data={"delai": ""})
        self.c.post(f"/affaire/{pid}/rouvrir"); self.c.post("/quittance/annuler", data={"key": f"po_solde:{over}"})
        self.assertNotEqual(self.etat(), avant)
        r = self.c.post("/restore", data={"backup": (io.BytesIO(json.dumps(sauvegarde).encode()), "sauvegarde.json")}, content_type="multipart/form-data")
        token = r.headers.get("Location", "").rsplit("/", 1)[-1]; self.flashes()
        self.c.post(f"/restore/{token}", data={"action": "restore", "confirm": "RESTAURER"})
        f = self.flashes(); self.assertTrue(any("Restauration effectuée" in x for x in f), f)
        self.assertEqual(self.etat(), avant)
        self.login()                                                                             # connexion suivante, fenêtre de lancement ouverte : rien n'est présumé de nouveau
        self.assertEqual(self.etat(), avant)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM invoices WHERE status='issued'"), 4)


class RelanceMontantApresImputation(AP):
    """R6 — le PDF de relance reprenait le « net à payer » FIGÉ à l'émission. Une note de crédit imputée (compensation) APRÈS l'émission (facture ultérieure à la note :
    c'est admis) réduit ce qui reste dû ; la page « Paiements » le sait (montant vivant), pas la lettre : elle réclamait le montant d'origine au client, voire une facture
    entièrement compensée."""

    def imputer(self, iid, montant):
        montant = float(montant)
        autre = self.facture(200)                                                                # facture d'origine de la note de crédit (même base, antérieure)
        c = m.db()
        try:
            c.execute("INSERT INTO credit_notes(reference,invoice_id,amount,reason,status,issued_at,qty,unit_rate,vat,treatment) VALUES(?,?,?,'test','issued',?,1,?,0,'compensation')",
                      (f"NC-REL-{iid}", autre, montant, (datetime.utcnow() - timedelta(days=60)).isoformat(timespec="seconds"), montant))
            cid = c.execute("SELECT id FROM credit_notes WHERE reference=?", (f"NC-REL-{iid}",)).fetchone()[0]
            c.execute("INSERT INTO credit_operations(credit_note_id,kind,amount,target_invoice_id,target_label,created_at) VALUES(?,?,?,?,?,?)", (cid, "offset", montant, iid, "test", rules.utc_now_iso()))
            c.commit()
        finally: c.close()

    def texte_pdf(self, iid):
        r = self.c.get(f"/facture/{iid}/relance.pdf"); self.assertEqual(r.status_code, 200)
        t = pdf_text(r.data); return "\n".join(t) if isinstance(t, (list, tuple)) else str(t)

    def test_le_montant_de_la_lettre_deduit_l_imputation(self):
        iid = self.facture(45, qty=2); self.remigrate()
        c = m.db()
        try: ttc = m.invoice_due_amounts(c)[iid]
        finally: c.close()
        self.assertIn(pdf_money(ttc), self.texte_pdf(iid))
        self.imputer(iid, 100)
        reste = ttc - 100; self.assertGreater(reste, 0)
        txt = self.texte_pdf(iid)
        self.assertIn(pdf_money(reste), txt); self.assertNotIn(pdf_money(ttc), txt)

    def test_facture_entierement_compensee_pas_de_relance(self):
        iid = self.facture(45, qty=1); self.remigrate()
        c = m.db()
        try: ttc = m.invoice_due_amounts(c)[iid]
        finally: c.close()
        self.imputer(iid, ttc)
        r = self.c.get(f"/facture/{iid}/relance.pdf"); self.assertEqual(r.status_code, 409); self.assertIn("rien", r.get_data(as_text=True))
        self.assertNotIn(iid, {x["id"] for x in ap.unpaid_overdue(list(self.rows().values()))})      # et plus de rappel hebdomadaire pour elle


class RattrapageFuseau(AP):
    """R7 — « émise au plus tard le jour du lancement » se lisait sur la date UTC d'émission (tranche de texte) : une facture émise à 00 h 30 à Zurich le lendemain du lancement
    (23 h 30 UTC la veille) comptait comme historique et, si sa date imprimée a plus de 6 mois, était présumée payée sans que personne ne l'ait confirmé."""

    def test_emise_apres_minuit_a_zurich_n_est_pas_de_l_historique(self):
        iid = self.facture(400)
        self.sqlw("DROP TRIGGER issued_invoice_no_update")                                       # la base jetable : on date l'émission (le déclencheur est recréé par init())
        self.sqlw("UPDATE invoices SET issued_at=? WHERE id=?", (iso(TODAY) + "T23:30:00", iid))      # = 00 h 30 le lendemain à Zurich (hiver, UTC+1) ou 01 h 30 (été)
        self.assertEqual(rules.local_date(iso(TODAY) + "T23:30:00"), iso(TODAY + timedelta(days=1)))
        self.remigrate()
        self.assertEqual(self.scalar("SELECT origin FROM invoice_payments WHERE invoice_id=?", (iid,)), ap.A_CONFIRMER)
        self.assertEqual(self.scalar("SELECT paid FROM invoice_payments WHERE invoice_id=?", (iid,)), 0)


if __name__ == "__main__":
    unittest.main()
