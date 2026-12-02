"""BILL-ALERTES-QUITTANCER (retour du propriétaire, 02/12/2026 : « on ne peut pas quittancer ces messages ») — Fin d'année, grand livre :
chaque alerte « À regarder » sans bouton propre reçoit « Vu, ne plus afficher », pour CET exercice et CETTE situation ; la situation change -> l'alerte revient ;
« Alertes quittancées (N) » repliée sous la liste, avec la date et « Réafficher » ; rien n'est jamais effacé ; schéma v11 additif avec retour_v10 exact.
Un test par type d'alerte : quittancer -> disparaît ; situation qui change -> revient ; Réafficher -> revient.
Données ENTIÈREMENT INVENTÉES (jeu du test BILL-RAPPROCHER-HISTORIQUE + quelques ajouts), bases jetables, aucun réseau.
Run:  python -m unittest tests.test_fin_annee_alertes_quittancer"""
import html, os, re, socket, sqlite3, unittest
from datetime import date
from decimal import Decimal
from unittest import mock

from tests import test_fin_annee_rapprocher_historique as rh
from tests import fixtures_fin_annee as fx
import app.app as m
from app.fin_annee import schema, ensemble, sauvegarde
from app.fin_annee.grandlivre import moteur as mo, service as gl, quittances as qt, export as gl_xlsx
from app.fin_annee.importation import service as releves
from app.fin_annee.impot import donnees as dfisc
from app.fin_annee.paiements import service as pay
from app.fin_annee.tresorerie import service as ts

AUJ = rh.AUJ
CLOTURE_S1 = 1000000 + sum(e["montant"] for e in rh.ecritures())          # solde de clôture du relevé inventé de base


class Base(rh.Base):
    def g(self, annee=2026): return gl.construire(self.fin, self.db, annee, AUJ)
    def visibles(self, cle, annee=2026): return [x for x in self.g(annee)["controles"] if x["cle"] == cle]
    def vues(self, cle, annee=2026): return [x for x in self.g(annee)["alertes_vues"] if x["cle"] == cle]

    def marquer(self, cle, annee=2026):
        x = self.visibles(cle, annee)
        self.assertEqual(len(x), 1, cle); self.assertTrue(x[0].get("vu"), cle); self.assertEqual(x[0]["niveau"], "alerte")
        return gl.marquer_vue(self.fin, self.db, annee, AUJ, cle, x[0]["vu"]["empreinte"])

    def cycle(self, cle, changer=None, annee=2026, revient=True):
        """quittancer -> disparaît (et passe dans « Alertes quittancées ») ; Réafficher -> revient ; requittancer ; puis la situation change -> revient."""
        texte = self.visibles(cle, annee)[0]["texte"]
        self.assertEqual(self.marquer(cle, annee), "ok")
        self.assertEqual(self.visibles(cle, annee), []); v = self.vues(cle, annee)
        self.assertEqual((len(v), v[0]["texte"]), (1, texte)); self.assertRegex(v[0]["vu_le"], r"^\d\d\.\d\d\.\d{4}$")
        self.assertEqual(gl.marquer_vue(self.fin, self.db, annee, AUJ, cle, "x"), "deja_vue")
        self.assertEqual(gl.reafficher_vue(self.fin, annee, cle), 1)
        self.assertEqual(len(self.visibles(cle, annee)), 1); self.assertEqual(self.vues(cle, annee), [])
        self.assertEqual(self.sql("SELECT statut FROM fin_alerte_vue WHERE annee=? AND cle=? ORDER BY id", (annee, cle)), [("reaffiche",)])      # rien n'est effacé
        self.assertEqual(self.marquer(cle, annee), "ok"); self.assertEqual(self.visibles(cle, annee), [])
        if changer:
            changer()
            self.assertEqual(len(self.visibles(cle, annee)), 1 if revient else 0, cle); self.assertEqual(self.vues(cle, annee), [])

    def importer_suite(self, *ecr):
        """Second relevé inventé (décembre) : de nouveaux mouvements arrivent."""
        s = fx.stmt(list(ecr), CLOTURE_S1, "2026-12-01", "2026-12-10", identifiant="S2")
        self.assertEqual(releves.importer(self.fin, fx.camt(s)).statut, "importe")

    def billing(self, q, a=()):
        c = sqlite3.connect(self.db)
        try: c.execute(q, a); c.commit()
        finally: c.close()

    def facture(self, iid, numero, jour, tarif, tva=0):
        self.billing("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(?,?,3,?,?,1,'day',?,?,'issued',?,?)",
                     (iid, numero, jour, jour, tarif, tva, jour + "T08:00:00Z", jour))


# --------------------------------------------------------------------------------------------------------------------------------------------- inventaire et règle
class Regle(unittest.TestCase):
    def test_situation_contenue_reste_vue_un_element_nouveau_la_fait_revenir(self):
        ctl = [dict(cle="non_classes", niveau="alerte", texte="t")]
        vues = {"non_classes": [dict(id=1, elements=frozenset({"m1", "m2", "m3"}), cree_le="2026-12-02T06:30:00Z")]}
        v, c = qt.appliquer(ctl, {"non_classes": ["m1", "m3"]}, vues); self.assertEqual((v, c[0]["vu_le"]), ([], "02.12.2026"))         # un de moins : rien de nouveau
        v, c = qt.appliquer(ctl, {"non_classes": ["m1", "m4"]}, vues); self.assertEqual((len(v), c), (1, []))                           # m4 est nouveau : revient
        self.assertEqual(v[0]["vu"]["empreinte"], qt.empreinte(["m4", "m1"]))

    def test_seules_les_alertes_sans_bouton_se_quittancent(self):
        ctl = [dict(cle="releves", niveau="alerte", texte="t", geste=dict(type="releves_normal", date="2026-01-09")), dict(cle="partie_double", niveau="ok", texte="ok"),
               dict(cle="actif_passif", niveau="bloquant", texte="b"), dict(cle="seuil_tva", niveau="info", texte="i", geste=dict(type="tva_annuler")),
               dict(cle="inconnue", niveau="alerte", texte="x")]
        v, c = qt.appliquer(ctl, {k: ["x"] for k in ("releves", "partie_double", "actif_passif", "seuil_tva", "inconnue")}, {})
        self.assertFalse(any(x.get("vu") for x in v)); self.assertEqual(len(v), 5)

    def test_journal_codes(self):
        from app.fin_annee import journal
        self.assertIn("alerte_vue", journal.ACTIONS); self.assertIn("alerte_reaffichee", journal.ACTIONS)


# --------------------------------------------------------------------------------------------------------------------------------------------- un test par type
class ParType(Base):
    def test_actif_passif_soldes_d_ouverture_absents(self):
        self.cycle("actif_passif")
        self.assertEqual(len([x for x in self.g(2025)["controles"] if x["cle"] == "actif_passif" and x.get("vu")]), 1)       # un autre exercice : pas quittancée
        self.assertEqual(gl.enregistrer_ouverture(self.fin, 2026, mo.BANQUE, 1000000), "ok")
        self.assertEqual(gl.enregistrer_ouverture(self.fin, 2026, "2800", 1000000), "ok")                                    # ouverture saisie et équilibrée : l'alerte n'a plus lieu d'être
        self.assertEqual(self.visibles("actif_passif")[0]["niveau"], "ok"); self.assertEqual(self.vues("actif_passif"), [])

    def test_banque_ecart_avec_le_dernier_releve(self):
        self.cycle("banque", lambda: gl.enregistrer_ouverture(self.fin, 2026, mo.BANQUE, 400000))                        # le solde calculé change : revient

    def test_releves_aucun_releve_importe(self):
        os.remove(self.fin); schema.migrate(self.fin)
        self.assertIn("Aucun relevé UBS importé", self.visibles("releves")[0]["texte"])
        self.cycle("releves")
        self.assertTrue(self.visibles("releves", 2025)[0].get("vu"))                                                        # un autre exercice : pas quittancée
        self.assertTrue(releves.configurer_iban(self.fin, fx.IBAN_ESPACES)); self.assertEqual(releves.importer(self.fin, rh.camt()).statut, "importe")
        r = self.visibles("releves")[0]; self.assertEqual(r["geste"]["type"], "releves_normal"); self.assertNotIn("vu", r)         # autre alerte (avec son propre bouton)

    def test_releves_premier_releve_tardif_garde_son_bouton(self):
        r = self.visibles("releves")[0]; self.assertEqual(r["geste"]["type"], "releves_normal"); self.assertNotIn("vu", r)
        self.assertEqual(gl.marquer_vue(self.fin, self.db, 2026, AUJ, "releves", "x"), "introuvable")

    def test_non_classes(self):
        self.cycle("non_classes", lambda: self.importer_suite(fx.ecriture("2026-12-03", -4500, libelle="Frais fictifs de décembre", ref_banque="Q-N1")))

    def test_non_classes_un_mouvement_classe_n_est_pas_nouveau(self):
        self.assertEqual(self.marquer("non_classes"), "ok")
        from app.fin_annee.comptabilite import service as cs
        self.assertEqual(cs.valider(self.fin, self.mvt("H-FR"), "6900", apprendre=False), "ok")
        self.assertEqual(self.visibles("non_classes"), []); self.assertIn("7 mouvements", self.vues("non_classes")[0]["texte"])   # un de moins : reste vue, texte à jour

    def test_tva_sur_une_facture(self):
        self.facture(20, "2026-20", "2026-06-10", 1000, tva=8.1)
        self.assertIn("1 facture ou avoir comporte de la TVA", self.visibles("tva")[0]["texte"])
        self.cycle("tva", lambda: self.facture(21, "2026-21", "2026-07-10", 500, tva=8.1))

    def test_debiteurs_negatifs(self):
        self.assertEqual(gl.enregistrer_ouverture(self.fin, 2026, mo.DEBITEURS, -5000000), "ok")
        self.cycle("debiteurs_negatifs", lambda: gl.enregistrer_ouverture(self.fin, 2026, mo.DEBITEURS, -6000000))          # le montant change : revient

    def test_paiements_non_rapproches(self):
        self.cycle("paiements_non_rapproches", lambda: self.importer_suite(fx.ecriture("2026-12-04", 55500, libelle="Virement", nom="Gamma Inventé SA", ref_banque="Q-P1")))

    def test_historiques_a_confirmer(self):
        def nouvelle_historique():          # une facture historique validée de même montant que le paiement libre P6 (4 000.00, 01.09) : nouvelle paire
            self.billing("""INSERT INTO historical_invoices(id,project_id,source_file,source_sheet,source_cell,invoice_date,qty_days,amount_ht,basis,status,created_at,validated_at,validated_by)
                            VALUES(9,3,'SUIVI-INVENTE.xlsx','Feuille','A9','2026-08-15',NULL,4000.0,'amount','validated','2026-08-15','2026-08-15','admin')""")
        self.cycle("historiques_a_confirmer", nouvelle_historique)
        self.assertEqual(gl.reafficher_vue(self.fin, 2026, "historiques_a_confirmer"), 1)
        self.assertEqual(self.marquer("historiques_a_confirmer"), "ok")
        self.assertEqual(pay.confirmer_historique(self.fin, self.db, self.mvt("H-P1"), 1), "ok")                         # une de moins (confirmée) : rien de nouveau, reste vue
        self.assertEqual(self.visibles("historiques_a_confirmer"), [])

    def test_factures_anciennes(self):
        self.facture(30, "2025-30", "2025-10-01", 700)                                                                      # échue avant le premier relevé (09.01.2026)
        self.assertIn("1 facture ouverte", self.visibles("factures_anciennes")[0]["texte"])
        self.cycle("factures_anciennes", lambda: self.facture(31, "2025-31", "2025-09-01", 650))

    def test_encaissement_en_produit(self):
        def en_produit(ref):
            self.sql_ecrire("INSERT INTO fin_categorisation(mouvement_id,compte,source,etat,maj_le) VALUES(?,?,'humain','validee','2026-11-18T08:00:00Z') "
                            "ON CONFLICT(mouvement_id) DO UPDATE SET compte=excluded.compte, source='humain', etat='validee', propose=NULL, motif=NULL", (self.mvt(ref), mo.HONORAIRES))
        en_produit("H-P6")
        self.assertIn("1 encaissement est classé en produit", self.visibles("encaissement_en_produit")[0]["texte"])
        self.cycle("encaissement_en_produit", lambda: en_produit("H-P5"))

    def test_travaux_en_cours_gardes(self):
        self.assertEqual(gl.enregistrer_ouverture(self.fin, 2026, mo.TRAVAUX_EN_COURS, 300000), "ok")
        self.cycle("travaux_en_cours_gardes", lambda: gl.enregistrer_ouverture(self.fin, 2026, mo.TRAVAUX_EN_COURS, 350000))

    def test_exercice_autre(self):
        self.cycle("exercice_autre", annee=2025)
        self.assertTrue(self.visibles("exercice_autre", 2024)[0].get("vu"))                                                 # quittancée pour 2025 seulement

    def test_seuil_tva_atteint(self):
        ca = self.g()["etats"]["resultat"]["produits"]["total"]; orig = dfisc.decimal; seuil = {"v": Decimal(ca) / 100}
        with mock.patch.object(gl.dfisc, "decimal", side_effect=lambda d, cle: seuil["v"] if cle == "tva.seuil_chiffre_affaires" else orig(d, cle)):
            x = self.visibles("seuil_tva")[0]; self.assertIsNone(x["geste"]); self.assertIn("atteint ou dépasse", x["texte"])
            self.cycle("seuil_tva", lambda: seuil.update(v=Decimal(ca) * 90 / 10000))           # le chiffre d'affaires passe une tranche de 5 % du seuil : revient
        gl.poser_avis(self.fin, "seuil_tva_volontaire", 2026)                                     # « volontaire » : la ligne garde son propre bouton
        with mock.patch.object(gl.dfisc, "decimal", side_effect=lambda d, cle: Decimal(ca) / 100 if cle == "tva.seuil_chiffre_affaires" else orig(d, cle)):
            x = self.visibles("seuil_tva")[0]; self.assertEqual(x["geste"]["type"], "tva_annuler"); self.assertNotIn("vu", x)

    def test_semble_deja_payee_garde_ses_boutons(self):
        x = self.visibles("deja_recus")[0]; self.assertEqual(x["geste"]["type"], "deja_recu"); self.assertNotIn("vu", x)

    def sql_ecrire(self, q, a=()):
        c = sqlite3.connect(self.fin)
        try: c.execute(q, a); c.commit()
        finally: c.close()


# --------------------------------------------------------------------------------------------------------------------------------------------- garde-fous
class GardeFous(Base):
    def test_situation_changee_entre_l_affichage_et_le_clic(self):
        e = self.visibles("paiements_non_rapproches")[0]["vu"]["empreinte"]
        self.importer_suite(fx.ecriture("2026-12-04", 55500, libelle="Virement", nom="Gamma Inventé SA", ref_banque="Q-P1"))
        self.assertEqual(gl.marquer_vue(self.fin, self.db, 2026, AUJ, "paiements_non_rapproches", e), "situation_changee")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_alerte_vue"), [(0,)])
        self.assertEqual(gl.marquer_vue(self.fin, self.db, 2026, AUJ, "partie_double", e), "cle_invalide")
        self.assertEqual(gl.marquer_vue(self.fin, self.db, 2026, AUJ, "tva", e), "introuvable")
        self.assertEqual(gl.reafficher_vue(self.fin, 2026, "tva"), 0); self.assertEqual(gl.reafficher_vue(self.fin, 2026, "pas_un_type"), 0)

    def test_rien_ne_s_efface_ni_ne_se_modifie(self):
        self.assertEqual(self.marquer("banque"), "ok")
        c = sqlite3.connect(self.fin)
        try:
            with self.assertRaises(sqlite3.DatabaseError): c.execute("DELETE FROM fin_alerte_vue")
            with self.assertRaises(sqlite3.DatabaseError): c.execute("UPDATE fin_alerte_vue SET situation='x'")
            with self.assertRaises(sqlite3.DatabaseError): c.execute("UPDATE fin_alerte_vue SET statut='reaffiche'")          # sans date : refusé (CHECK)
        finally: c.close()
        gl.reafficher_vue(self.fin, 2026, "banque")
        c = sqlite3.connect(self.fin)
        try:
            with self.assertRaises(sqlite3.DatabaseError): c.execute("UPDATE fin_alerte_vue SET statut='actif', reaffiche_le=NULL")      # une ligne réaffichée reste réaffichée
        finally: c.close()
        self.assertEqual(self.sql("SELECT cle, statut, reaffiche_le IS NOT NULL FROM fin_alerte_vue"), [("banque", "reaffiche", 1)])

    def test_journal_codes_et_compteurs_seulement(self):
        self.marquer("banque"); gl.reafficher_vue(self.fin, 2026, "banque")
        self.assertEqual(self.sql("SELECT action, compteur, empreinte FROM fin_journal WHERE action IN ('alerte_vue','alerte_reaffichee') ORDER BY id"),
                         [("alerte_vue", 1, None), ("alerte_reaffichee", 1, None)])

    def test_vue_d_ensemble_et_export(self):
        t = ts.construire(self.fin, self.db, AUJ); texte = self.visibles("banque")[0]["texte"]
        self.assertIn(texte, [a["texte"] for a in ensemble.resume(self.g(), t, 2026)["alertes"]])
        self.marquer("banque")
        self.assertNotIn(texte, [a["texte"] for a in ensemble.resume(self.g(), t, 2026)["alertes"]])                    # vue : plus dans la vue d'ensemble non plus
        import io, openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(gl_xlsx.classeur(self.g())))
        cellules = [str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value]
        self.assertTrue(any(v.startswith("Attention (marquée « vue » le ") and texte in v for v in cellules))            # la fiduciaire la voit toujours, dite « vue »

    def test_sauvegarde_relue_a_l_identique(self):
        self.marquer("banque"); octets = sauvegarde.exporter(self.fin)
        neuve = os.path.join(self.tmp, "neuve.db"); self.assertGreater(sauvegarde.restaurer(neuve, octets), 0)
        c = sqlite3.connect(neuve)
        try: self.assertEqual(c.execute("SELECT annee, cle, statut FROM fin_alerte_vue").fetchall(), [(2026, "banque", "actif")])
        finally: c.close()


# --------------------------------------------------------------------------------------------------------------------------------------------- base : v11 additive, retour v10 exact
class Migration(Base):
    def contenu(self, chemin):
        """Tout le schéma et toutes les lignes, table par table (sauf le journal, en ajout seul, qui reçoit les codes des gestes)."""
        c = sqlite3.connect(chemin)
        try:
            obj = sorted(c.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall())
            lignes = {t: sorted(map(repr, c.execute("SELECT * FROM %s" % t).fetchall())) for _, t, _ in obj if _ == "table" and t != "fin_journal"}
            return obj, lignes
        finally: c.close()

    def test_v11_additive_et_retour_v10_exact(self):
        pay.confirmer_historique(self.fin, self.db, self.mvt("H-P1"), 1); gl.poser_avis(self.fin, "seuil_tva_volontaire", 2026)
        self.assertEqual(schema.VERSION, 12); self.assertEqual(schema.version(self.fin), 12)          # BILL-REVENUS-ENCAISSEMENT : dernière version v12
        # même base remise en v10 « d'avant » : retour, puis photo
        self.assertEqual(schema.retour_v10(self.fin), 10); avant = self.contenu(self.fin)
        self.assertNotIn("fin_alerte_vue", schema.tables(self.fin)); self.assertEqual(schema.version(self.fin), 10)
        self.g(); self.tab()                                                                                              # l'application tourne sur une base v10
        self.assertEqual(schema.migrate(self.fin), 12)
        apres = self.contenu(self.fin)
        self.assertEqual({k: v for k, v in apres[1].items() if k not in ("fin_alerte_vue", "fin_facture_arbitrage", "fin_meta")}, {k: v for k, v in avant[1].items() if k != "fin_meta"})      # aucune ligne existante modifiée
        self.assertEqual(set(o for o in apres[0] if "fin_alerte_vue" not in o[1] and "fin_facture_arbitrage" not in o[1]) , set(avant[0]))                        # que des créations
        self.assertEqual(self.marquer("banque"), "ok"); self.assertEqual(self.marquer("non_classes"), "ok"); gl.reafficher_vue(self.fin, 2026, "banque")
        self.assertEqual(schema.retour_v10(self.fin), 10); self.assertEqual(schema.retour_v10(self.fin), 10)              # idempotent
        self.assertEqual(self.contenu(self.fin), avant)                                                                   # exactement la base d'avant
        self.assertEqual(len(self.visibles("non_classes")), 1)                                                            # sans la v11 : toutes les alertes reviennent
        self.assertEqual(schema.migrate(self.fin), 12); self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_alerte_vue"), [(0,)])

    def test_retours_plus_anciens_retirent_aussi_la_v11(self):
        self.marquer("banque")
        self.assertEqual(schema.retour_v9(self.fin), 9); self.assertFalse({"fin_alerte_vue", "fin_avis"} & set(schema.tables(self.fin)))
        self.assertEqual(schema.migrate(self.fin), 12); self.marquer("banque")
        self.assertEqual(schema.retour_v8(self.fin), 8); self.assertNotIn("fin_alerte_vue", schema.tables(self.fin))
        schema.migrate(self.fin); schema.rollback(self.fin); self.assertEqual(schema.tables(self.fin), [])


# --------------------------------------------------------------------------------------------------------------------------------------------- écran
class Ecran(Base):
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self._jour = mock.patch("app.billing_rules.local_today", return_value=date(2026, 11, 18)); self._jour.start()
        self.c = m.APP.test_client()
        self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self):
        self._jour.stop(); socket.socket.connect = self._sock; super().tearDown()

    def page(self): return html.unescape(self.c.get("/fin-annee/grand-livre?annee=2026").get_data(as_text=True))

    def test_bouton_vu_liste_repliee_et_reafficher(self):
        h = self.page()
        self.assertEqual(h.count("Vu, ne plus afficher"), 5)                       # bilan, compte UBS, non classés, paiements, historiques (les alertes avec leur propre bouton n'en ont pas)
        self.assertNotIn('id="alertesVues"', h)
        e = re.search(r'name="cle" value="banque"><input type="hidden" name="empreinte" value="([0-9a-f]{16})"', h).group(1)
        r = self.c.post("/fin-annee/grand-livre/vu", data=dict(cle="banque", empreinte=e, annee="2026"))
        self.assertEqual((r.status_code, r.headers["Location"].endswith("/fin-annee/grand-livre?annee=2026")), (302, True))
        h = self.page()
        self.assertIn("C'est noté : cette alerte n'est plus affichée pour l'exercice 2026", h)
        self.assertIn("<summary>Alertes quittancées (1)</summary>", h); self.assertIn("Réafficher", h); self.assertEqual(h.count("Vu, ne plus afficher"), 4)
        bloc = re.search(r'<details id="alertesVues".*?</details>', h, re.S).group(0)
        self.assertIn("Compte UBS du grand livre", bloc); self.assertRegex(bloc, r"Vue le \d\d\.\d\d\.\d{4}")
        self.assertNotIn("Compte UBS du grand livre", h.replace(bloc, ""))
        r = self.c.post("/fin-annee/grand-livre/vu", data=dict(cle="non_classes", empreinte="0" * 16, annee="2026"))
        self.assertIn("La situation a changé depuis l'affichage", self.page())
        self.c.post("/fin-annee/grand-livre/vu/reafficher", data=dict(cle="banque", annee="2026"))
        h = self.page(); self.assertIn("L'alerte est de nouveau dans la liste « À regarder »", h); self.assertNotIn('id="alertesVues"', h)
        self.assertEqual(h.count("Vu, ne plus afficher"), 5)

    def test_garde_d_acces_methodes_et_drapeau(self):
        anon = m.APP.test_client()
        for u in ("/fin-annee/grand-livre/vu", "/fin-annee/grand-livre/vu/reafficher"):
            self.assertEqual(anon.post(u).status_code, 302, u); self.assertEqual(self.c.get(u).status_code, 405, u)
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        for u in ("/fin-annee/grand-livre/vu", "/fin-annee/grand-livre/vu/reafficher"): self.assertEqual((self.c.post(u).status_code, anon.post(u).status_code), (404, 404), u)


if __name__ == "__main__":
    unittest.main()
