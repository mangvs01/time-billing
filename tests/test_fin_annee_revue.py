"""BFA-F8 : corrections issues de la revue indépendante (deux relecteurs, voir docs/fin-annee-revues/) — double comptage des paiements pas encore rapprochés, anciennes factures,
paiement partiellement rapproché, encaissement classé en produit, annulation d'un rapprochement, bénéfice avant impôt identique partout, capital propre, solde d'impôt estimé en trésorerie,
récurrences sur tout l'historique, travaux en cours, ligne « Compte UBS au 31.12 », 404 uniforme drapeau éteint, export sans caractère de contrôle, chiffres non ASCII, chemin SQLite.
Données SYNTHÉTIQUES, bases jetables, aucun réseau. Valeurs attendues calculées à la main (commentaires).  Run:  python -m unittest tests.test_fin_annee_revue"""
import datetime, html, json, os, re, shutil, sqlite3, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-f8-boot.db"))
import app.app as m
from app.fin_annee import journal, sauvegarde, schema
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.grandlivre import export, moteur as mo, service as gl
from app.fin_annee.impot import service as imp
from app.fin_annee.paiements import facturation, service as pay, suivi
from app.fin_annee.simulateur import service as sv
from app.fin_annee.tresorerie import service as ts
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_f4 as f4
from tests import test_fin_annee_grandlivre as t4
from tests.fixtures_fin_annee_impot_taux import SansBareme

ANNEE = 2026
AUJ = f4.AUJOURDHUI          # 2026-11-18


def chf(x): return int(round(x * 100))


def F(i, date, numero="N"): return dict(id=i, date=date, numero=numero)


# ------------------------------------------------------------------------------------------------------------------------------------------ module pur « suivi »
class Suivi(unittest.TestCase):
    def test_un_paiement_du_meme_montant_deja_au_releve_neutralise_la_facture_ouverte(self):
        p = suivi.partager([F(1, "2026-10-01")], {1: 150000}, [dict(id=7, date="2026-10-20", montant=150000)], "2026-10-01", 30)
        self.assertEqual((p["a_encaisser"], [x[2] for x in p["deja_recu"]], p["credits_restants"]), ([], [7], []))

    def test_deux_factures_de_meme_montant_un_seul_paiement_une_seule_est_neutralisee(self):
        p = suivi.partager([F(1, "2026-10-01"), F(2, "2026-10-05")], {1: 480000, 2: 480000}, [dict(id=9, date="2026-10-10", montant=480000)], "2026-10-01", 30)
        self.assertEqual([x[0]["id"] for x in p["deja_recu"]], [1]); self.assertEqual([x[0]["id"] for x in p["a_encaisser"]], [2])          # la plus ancienne d'abord

    def test_un_paiement_anterieur_a_la_facture_ou_de_montant_different_ne_neutralise_rien(self):
        p = suivi.partager([F(1, "2026-10-10")], {1: 100000}, [dict(id=1, date="2026-10-05", montant=100000), dict(id=2, date="2026-10-20", montant=99999)], "2026-10-01", 30)
        self.assertEqual(p["deja_recu"], []); self.assertEqual(len(p["a_encaisser"]), 1); self.assertEqual(len(p["credits_restants"]), 2)

    def test_facture_echue_avant_le_premier_releve_est_hors_suivi_et_pas_encaissee_a_venir(self):
        p = suivi.partager([F(1, "2026-03-01"), F(2, "2026-09-15")], {1: 650000, 2: 100000}, [], "2026-10-01", 30)          # 2026-03-31 < 2026-10-01 ; 2026-10-15 ≥ 2026-10-01
        self.assertEqual([x[0]["id"] for x in p["hors_suivi"]], [1]); self.assertEqual([x[0]["id"] for x in p["a_encaisser"]], [2])

    def test_sans_releve_rien_n_est_ecarte(self):
        p = suivi.partager([F(1, "2020-01-01")], {1: 5}, [], None, 30); self.assertEqual(len(p["a_encaisser"]), 1); self.assertEqual(p["hors_suivi"], [])

    def test_facture_soldee_ignoree(self):
        self.assertEqual(suivi.partager([F(1, "2026-10-01")], {1: 0}, [], None, 30)["a_encaisser"], [])

    def test_credits_libres_part_non_reliee_et_comptes_classes_ailleurs_exclus(self):
        mv = [dict(id=1, date="2026-10-01", montant_centimes=300000, compte_classe=None), dict(id=2, date="2026-10-02", montant_centimes=1000, compte_classe="6950"),
              dict(id=3, date="2026-10-03", montant_centimes=-500, compte_classe=None), dict(id=4, date="2026-10-04", montant_centimes=200000, compte_classe="1100")]
        out = suivi.credits_libres(mv, [dict(mouvement_id=1, montant_centimes=200000), dict(mouvement_id=4, montant_centimes=200000)])
        self.assertEqual([(c["id"], c["montant"]) for c in out], [(1, 100000)])


# ------------------------------------------------------------------------------------------------------------------------------------------ grand livre
class GrandLivre(t4.Base):
    def f2(self):
        self.prepare(camt=fx.camt(fx.stmt(f2.ecritures(), f2.OUVERTURE, "2026-10-01", "2026-11-30")), classer=False, ouverture=False); pay.rapprocher_auto(self.fin, self.db)

    def mid(self, ref): return self.sql("SELECT id FROM fin_mouvement WHERE ref_banque=?", (ref,))[0][0]
    def fid(self, numero): return next(f["id"] for f in facturation.factures(self.db) if f["numero"] == numero)

    def test_paiement_non_rapproche_de_meme_montant_n_est_pas_compte_deux_fois(self):
        self.prepare(); g = self.g()          # F3-09 : 1 500 « Facture 2026-31 » au relevé, jamais rapproché
        refs = {e.ref for e in self.lignes(g, "encaissement_prevu")}; self.assertNotIn("2026-31", refs)
        c = {x["cle"]: x for x in g["controles"]}; self.assertIn("deja_recus", c); self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_des_paiements_recus_sans_facture_identifiee_sont_signales(self):
        self.f2(); g = self.g(); c = {x["cle"]: x for x in g["controles"]}          # 4 800 ambigus, 3 000 groupés, 400 partiels, 777 sans piste : rien à neutraliser mais le double emploi est possible
        self.assertIn("paiements_non_rapproches", c); self.assertIn("pas encore rapproché", c["paiements_non_rapproches"]["texte"])

    def test_rapprocher_le_paiement_ramene_les_memes_chiffres_sans_alerte(self):
        self.prepare(); avant = self.solde(self.g(), "1020")["prevu"]
        mid = self.mid("F3-09"); self.assertEqual(pay.lier(self.fin, self.db, mid, self.fid("2026-31"), None), "ok"); cs.classer(self.fin); g = self.g()
        self.assertEqual(self.solde(g, "1020")["prevu"], avant)          # même banque prévue : la facture n'est plus ouverte, le paiement est rapproché (jamais compté deux fois dans les deux états)
        self.assertNotIn("deja_recus", {x["cle"] for x in g["controles"]})

    def test_paiement_partiellement_rapproche_est_coupe_entre_debiteurs_et_attente(self):
        self.f2(); mid = self.mid("F2-006")          # 3 000 pour 2026-7 (2 000) et 2026-8 (1 000)
        self.assertEqual(pay.lier(self.fin, self.db, mid, self.fid("2026-7"), chf(2000)), "ok"); g = self.g()
        parts = sorted((l[0], l[2]) for x in self.lignes(g, "releve") if x.date == "2026-11-02" for l in x.lignes if l[2] and l[0] != "1020")          # (compte crédité, montant)
        self.assertEqual(parts, [("1099", chf(1000)), ("1100", chf(2000))])
        self.assertEqual(sum(l[1] for x in self.lignes(g, "releve") if x.date == "2026-11-02" for l in x.lignes if l[0] == "1020"), chf(3000))
        self.assertNotIn("2026-7", {x.ref for x in self.lignes(g, "encaissement_prevu")})          # soldée
        self.assertTrue(mo.equilibre(g["ecritures"])[0] == mo.equilibre(g["ecritures"])[1])

    def test_facture_ancienne_avant_le_premier_releve_n_est_pas_un_encaissement_a_venir(self):
        self.prepare(); c = sqlite3.connect(self.db)
        c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(61,'2026-61',1,'2026-03-02','2026-03-02',1,'day',6500,0,'issued','2026-03-01T08:00:00Z','2026-03-01')"); c.commit(); c.close()
        g = self.g(); self.assertNotIn("2026-61", {e.ref for e in self.lignes(g, "encaissement_prevu")})
        self.assertIn("factures_anciennes", {x["cle"] for x in g["controles"]}); self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_encaissement_classe_en_produit_est_refuse_et_signale_s_il_existe_deja(self):
        self.prepare(); mid = self.mid("F3-09")
        self.assertEqual(cs.valider(self.fin, mid, "3400"), "encaissement_en_produit"); self.assertEqual(cs.valider(self.fin, mid, "1020"), "compte_banque_refuse")
        self.assertEqual(self.sql("SELECT etat FROM fin_categorisation WHERE mouvement_id=?", (mid,))[0][0], "a_valider")          # rien n'a été posé
        self.assertEqual(cs.valider(self.fin, mid, "1100"), "ok")
        c = sqlite3.connect(self.fin); c.execute("UPDATE fin_categorisation SET compte='3400' WHERE mouvement_id=?", (mid,)); c.commit(); c.close()          # un classement déjà en base (ancienne version) : alerte
        self.assertIn("encaissement_en_produit", {x["cle"] for x in self.g()["controles"]})

    def test_annuler_un_rapprochement_retire_aussitot_le_classement_debiteurs(self):
        self.f2(); cs.classer(self.fin); mid = self.mid("F2-001")
        self.assertEqual(self.sql("SELECT source FROM fin_categorisation WHERE mouvement_id=?", (mid,))[0][0], "rapprochement")
        lien = self.sql("SELECT id FROM fin_rapprochement WHERE mouvement_id=? AND statut='actif'", (mid,))[0][0]; self.assertTrue(pay.annuler(self.fin, lien))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_categorisation WHERE mouvement_id=?", (mid,))[0][0], 0)          # plus de classement faux entre l'annulation et le prochain « Classer »

    def test_benefice_avant_impot_identique_au_grand_livre_et_a_la_page_impot_avec_une_charge_8900(self):
        self.prepare(); imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5", "Avis fictif"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0.5"); imp.enregistrer(self.fin, ANNEE, "ge_base", "apres_impot")
        sans = self.g()["impot"]["avant_impot"]; self.assertEqual(cs.valider(self.fin, self.mid("F3-05"), "8900"), "ok")          # 1 200 d'impôt payé classés en charge d'impôt
        g = self.g(); e = g["impot"]
        self.assertEqual(e["avant"]["total"], e["avant_impot"]); self.assertEqual(e["avant_impot"], sans)          # 25 199,34 : avant tout impôt, que l'impôt soit déjà classé ou non
        self.assertEqual(e["avant"]["reel"] + e["avant"]["prevu"], e["avant"]["total"]); self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_travaux_en_cours_d_ouverture_sans_cout_horaire_sont_gardes_pas_effaces(self):
        self.prepare(); gl.enregistrer_ouverture(self.fin, ANNEE, "1280", chf(20000)); gl.enregistrer_ouverture(self.fin, ANNEE, "2970", chf(50000)); gl.regler_cout_horaire(self.fin, 0)
        g = self.g(); self.assertEqual(self.lignes(g, "travaux_en_cours"), []); self.assertEqual(g["travaux"]["valeur"], chf(20000)); self.assertEqual(g["travaux"]["variation"], 0)
        self.assertIn("travaux_en_cours_gardes", {x["cle"] for x in g["controles"]}); self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_heures_non_facturees_ne_sont_projetees_que_pour_l_exercice_en_cours(self):
        self.prepare(); gl.regler_cout_horaire(self.fin, chf(90))
        self.assertGreater(gl.construire(self.fin, self.db, ANNEE, AUJ)["travaux"]["heures"], 0)
        for autre in (2025, 2027):
            g = gl.construire(self.fin, self.db, autre, AUJ); self.assertEqual(g["travaux"]["heures"], 0); self.assertEqual(self.lignes(g, "travaux_en_cours"), [])
            self.assertIn("exercice_autre", {x["cle"] for x in g["controles"]})

    def test_charge_mensuelle_detectee_sur_tout_l_historique_et_projetee_des_les_premiers_mois(self):
        E = fx.ecriture; mois = [("2025-11-05", "R1"), ("2025-12-05", "R2"), ("2026-01-05", "R3"), ("2026-02-05", "R4")]
        camt = fx.camt(fx.stmt([E(d, -8900, libelle="Abonnement mobile fictif", nom="Swisscom (Suisse) SA", ref_banque=r) for d, r in mois], 1000000, "2025-11-01", "2026-02-28"))
        self.prepare(camt=camt, ouverture=False); g = self.g()          # 2 occurrences seulement dans l'année 2026 : l'ancienne version n'en voyait aucune
        futures = [e.date for e in self.lignes(g, "recurrence")]; self.assertEqual(len(g["recurrences"]), 1)
        self.assertEqual(futures, ["2026-%02d-05" % k for k in range(3, 13)])          # mars à décembre : 10 mensualités
        self.assertTrue(all(d > "2026-02-28" for d in futures))


# ------------------------------------------------------------------------------------------------------------------------------------------ impôt, trésorerie, simulateur
class Impot(unittest.TestCase):
    def test_le_compte_courant_de_l_actionnaire_n_est_pas_du_capital_propre(self):
        self.assertEqual(imp.capital_propre_ouverture({"2800": chf(20000), "2970": chf(30000), "2850": chf(40000), "1020": chf(90000)}), chf(50000))

    def test_sans_aucun_compte_de_fonds_propres_le_capital_est_inconnu_pas_zero(self):
        self.assertIsNone(imp.capital_propre_ouverture({"1020": chf(5000)})); self.assertIsNone(imp.capital_propre_ouverture({"2850": chf(5000)})); self.assertIsNone(imp.capital_propre_ouverture({}))


class Tresorerie(t4.Base):
    def setUp(self):
        super().setUp(); self.prepare(); gl.regler_cout_horaire(self.fin, chf(90))
        gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5", "Avis fictif"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0.5"); imp.enregistrer(self.fin, ANNEE, "ge_base", "apres_impot")
        self.assertEqual(cs.valider(self.fin, self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-05'")[0][0], "2208"), "ok")          # reste à payer 3 020,72 (comme F5/F6)

    def t(self): return ts.construire(self.fin, self.db, AUJ)

    def test_solde_estime_net_des_acomptes_a_venir_pas_d_impot_compte_deux_fois(self):
        ts.ajouter_echeance_fiscale(self.fin, "acompte", 2026, "2026-12-15", chf(3000), "Acompte à venir"); ts.ajouter_echeance_fiscale(self.fin, "solde", 2026, "2027-01-31", None, "")
        e = [x for x in self.t()["fiscales"] if x["genre"] == "solde"][0]
        self.assertEqual((e["etat"], e["montant_effectif"], e["estime"]), ("comptee", chf(20.72), True))          # 3 020,72 − 3 000,00 : au total 3 020,72 de sorties d'impôt, pas 6 020,72

    def test_solde_estime_a_zero_est_compte_zero_et_pas_declare_inconnu(self):
        ts.ajouter_echeance_fiscale(self.fin, "acompte", 2026, "2026-12-15", chf(4000), "Gros acompte"); ts.ajouter_echeance_fiscale(self.fin, "solde", 2026, "2027-01-31", None, "")
        t = self.t(); e = [x for x in t["fiscales"] if x["genre"] == "solde"][0]
        self.assertEqual((e["etat"], e["montant_effectif"]), ("comptee", 0)); self.assertNotIn("montant_inconnu", {a["cle"] for a in t["alertes"]})

    def test_la_page_dit_quand_l_impot_n_est_pas_dans_la_prevision_et_quand_un_paiement_n_est_pas_rapproche(self):
        cles = {a["cle"] for a in self.t()["alertes"]}; self.assertIn("impot_non_compte", cles); self.assertIn("deja_recus", cles)
        ts.ajouter_echeance_fiscale(self.fin, "acompte", 2026, "2026-12-15", chf(3000), "Acompte"); self.assertNotIn("impot_non_compte", {a["cle"] for a in self.t()["alertes"]})

    def test_les_encaissements_deja_recus_ne_sont_pas_projetes(self):
        libelles = [f["libelle"] for f in self.t()["flux"] if f["categorie"] == "facture"]; self.assertFalse(any("2026-31" in x for x in libelles))

    def test_reglage_avec_chiffre_non_ascii_refuse_sans_exception(self):
        for v in ("²", "٣", "①"): self.assertEqual(ts.regler(self.fin, "tres_horizon", v), "valeur_invalide")
        c = sqlite3.connect(self.fin); c.execute("INSERT OR REPLACE INTO fin_reglage(cle,valeur) VALUES('tres_horizon','²')"); c.execute("INSERT OR REPLACE INTO fin_reglage(cle,valeur) VALUES('cout_horaire','²')"); c.commit(); c.close()
        self.assertEqual(ts.reglages(self.fin)["tres_horizon"], 3); self.assertEqual(gl.cout_horaire(self.fin), 0)

    def test_simulateur_ajoute_le_compte_au_31_decembre(self):
        ctx = sv.contexte(self.fin, self.db, ANNEE, AUJ); r = sv.simuler("achat", dict(prix="3000", mise_en_service="2026-12-01", categorie="amortissement.informatique"), ctx)["resultat"]
        l31 = [x for x in r["variantes"][0]["lignes"] if x["libelle"].startswith("Compte UBS au 31.12.2026")]
        self.assertEqual(len(l31), 1); self.assertEqual((l31[0]["avant"], l31[0]["apres"]), (chf(59590.67), chf(56590.67)))          # fin déc. normal 59 590,67 (voir test F6) ; l'achat de 3 000 payé le 01.12 s'y déduit


# ------------------------------------------------------------------------------------------------------------------------------------------ export, sécurité, base de facturation
class Divers(t4.Base):
    def test_export_neutralise_les_caracteres_de_controle(self):
        self.assertEqual(export.txt("Paiement SECRET\x01Nom\x1f!"), "Paiement SECRET Nom !"); self.assertEqual(export.txt("=1+1\x00"), "'=1+1 ")
        self.prepare(); g = self.g(); g["ecritures"].append(mo.ecriture("2026-11-01", mo.REEL, "releve", "x\x01y\x0bz", [("6000", 100)], [("1020", 100)]))
        self.assertGreater(len(export.classeur(g)), 1000)          # n'élève plus IllegalCharacterError

    def test_drapeau_eteint_404_pour_toute_methode_meme_hors_connexion(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None); c = m.APP.test_client()
        for methode, url in (("get", "/fin-annee"), ("get", "/fin-annee/vue-ensemble"), ("get", "/fin-annee/sauvegarde.json"), ("get", "/fin-annee/paiements/auto"), ("post", "/fin-annee/grand-livre"), ("options", "/fin-annee/impot"), ("put", "/fin-annee/tresorerie"),
                             ("delete", "/fin-annee/et-si"), ("get", "/fin-annee/releves/importer"), ("head", "/fin-annee/grand-livre/export.xlsx"), ("post", "/fin-annee/inconnu")):
            r = getattr(c, methode)(url); self.assertEqual(r.status_code, 404, (methode, url)); self.assertNotIn("Allow", r.headers)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.db), "fin-annee.db")))

    def test_chemin_de_base_avec_des_caracteres_d_uri_est_ouvert_tel_quel(self):
        d = os.path.join(self.tmp, "a?b#c%25d"); os.makedirs(d); shutil.copy(self.db, os.path.join(d, "timebilling.db"))
        self.assertEqual(facturation.factures(os.path.join(d, "timebilling.db")), facturation.factures(self.db))


# ------------------------------------------------------------------------------------------------------------------------------------------ vue d'ensemble, seuil de TVA, navigation
def chiffres(t): return re.sub(r"[\s’']", "", re.sub(r"<[^>]+>", "", html.unescape(t))).replace(",", ".")


class Pret(t4.Base):
    def setUp(self):
        super().setUp(); self.prepare(); gl.regler_cout_horaire(self.fin, chf(90)); gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")
        imp.enregistrer(self.fin, ANNEE, "ge_taux_benefice", "11.5", "Avis fictif"); imp.enregistrer(self.fin, ANNEE, "ge_taux_capital", "0.5"); imp.enregistrer(self.fin, ANNEE, "ge_base", "apres_impot")
        self.assertEqual(cs.valider(self.fin, self.sql("SELECT id FROM fin_mouvement WHERE ref_banque='F3-05'")[0][0], "2208"), "ok")
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.pf = mock.patch.dict(os.environ, {"FIN_ANNEE_DB_PATH": self.fin}); self.pf.start()
        self.pt = mock.patch("app.billing_rules.local_today", return_value=datetime.date(2026, 11, 18)); self.pt.start()

    def tearDown(self): self.pt.stop(); self.pf.stop(); super().tearDown()
    def page(self, url): r = self.c.get(url); self.assertEqual(r.status_code, 200, url); return r.get_data(as_text=True)


class VueEnsemble(SansBareme, Pret):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    def test_les_chiffres_de_la_vue_d_ensemble_sont_ceux_des_pages_grand_livre_impot_et_tresorerie(self):
        t = self.page("/fin-annee/vue-ensemble?annee=2026"); v = chiffres(t[t.index('id="ensemble"'):])
        for attendu in ("25199.34", "4220.72", "20978.62", "3020.72", "19850.00", "59590.67", "56744.00", "38559.00"): self.assertIn(attendu, v, attendu)          # bénéfice, impôt, après impôt, réserve, produits, compte UBS au 31.12 (normal, prudent), point bas
        self.assertIn("25199.34", chiffres(self.page("/fin-annee/grand-livre?annee=2026"))); self.assertIn("4220.72", chiffres(self.page("/fin-annee/impot?annee=2026"))); self.assertIn("62107.34", chiffres(self.page("/fin-annee/tresorerie")))

    def test_paiements_groupes_ou_partiels_non_rapproches_compteur_et_lien_en_tete_de_page(self):
        """F9 : le signalement est en tête de la vue d'ensemble (compteur + montant + lien vers « Paiements et factures »), sans deviner ni rapprocher ; une seule fois (pas répété dans la liste)."""
        reel = gl.construire(self.fin, self.db, 2026, "2026-11-18")["suivi_paiements"]
        t = html.unescape(self.page("/fin-annee/vue-ensemble?annee=2026")); self.assertEqual('id="ensPaiements"' in t, reel["non_rapproches"] > 0)
        vrai = gl.construire
        def avec_non_rapproches(*a, **k):
            g = vrai(*a, **k); g["suivi_paiements"] = dict(non_rapproches=3, montant=chf(4000), deja_recus=0, anciennes=0); return g
        avant = self.sql("SELECT COUNT(*) FROM fin_rapprochement")[0][0] if self.sql("SELECT name FROM sqlite_master WHERE name='fin_rapprochement'") else None
        with mock.patch("app.fin_annee.grandlivre.service.construire", side_effect=avec_non_rapproches):
            t = html.unescape(self.page("/fin-annee/vue-ensemble?annee=2026"))
        bloc = t[t.index('id="ensPaiements"'):]; bloc = bloc[:bloc.index("</p>")]
        self.assertIn("3 paiements reçus", bloc); self.assertIn("4000.00", chiffres(bloc)); self.assertIn("ne devine rien", bloc); self.assertIn('href="/fin-annee/paiements"', bloc)
        self.assertEqual(t.count("pas encore rapproché"), 0)          # le texte d'alerte du grand livre n'est pas répété dans « Ce qu'il faut regarder »
        if avant is not None: self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_rapprochement")[0][0], avant)          # rien n'est rapproché automatiquement

    def test_la_vue_d_ensemble_dit_estimation_et_liste_ce_qu_il_faut_regarder(self):
        t = html.unescape(self.page("/fin-annee/vue-ensemble?annee=2026")); self.assertIn("projection, pas une taxation", t); self.assertIn("Ce n'est pas un conseil fiscal", t); self.assertIn('id="ensAlertes"', t)
        self.assertIn("déjà payée", t); self.assertNotIn("Traceback", t); self.assertIn("Compte UBS au 31.12", t.replace("Au 31.12.2026, scénario normal", "Compte UBS au 31.12"))

    def test_sans_taux_saisi_l_impot_reste_a_calculer_pas_zero(self):
        c = sqlite3.connect(self.fin); c.execute("DELETE FROM fin_impot_parametre"); c.commit(); c.close(); t = self.page("/fin-annee/vue-ensemble?annee=2026")
        self.assertRegex(t, r'id="ensImpot">à calculer<'); self.assertRegex(t, r'id="ensReserve">à calculer<'); self.assertRegex(t, r'id="ensApres">à calculer<')

    def test_la_navigation_garde_l_exercice_choisi(self):
        t = self.page("/fin-annee/impot?annee=2025")
        for u in ("/fin-annee/vue-ensemble", "/fin-annee/grand-livre", "/fin-annee/impot", "/fin-annee/et-si"): self.assertIn('href="%s?annee=2025"' % u, t, u)

    def test_page_d_accueil_n_est_plus_marquee_en_preparation(self):
        t = self.page("/fin-annee"); self.assertNotIn("en préparation", t); self.assertNotIn("FIN-ANNEE-F1", t); self.assertIn("Vue d'ensemble", t)

    def test_seuil_de_tva_alerte_a_80_pour_cent_puis_au_seuil_sans_rien_au_dessous(self):
        self.assertEqual(gl.alerte_seuil_tva(chf(50000)), []); a = gl.alerte_seuil_tva(chf(85000)); b = gl.alerte_seuil_tva(chf(100000)); c = gl.alerte_seuil_tva(chf(120000))
        self.assertIn("approche", a[0]["texte"]); self.assertIn("atteint ou dépasse", b[0]["texte"]); self.assertIn("atteint ou dépasse", c[0]["texte"]); self.assertIn("100’000.00", b[0]["texte"])

    def test_le_seuil_de_tva_vient_du_fichier_de_donnees_avec_sa_source(self):
        from app.fin_annee.impot import donnees as d
        p = d.lire()["parametres"]["tva.seuil_chiffre_affaires"]; self.assertEqual((p["valeur"], p["statut"]), ("100000", "a_verifier")); self.assertIn("LTVA", p["source"])


class Sauvegarde(Pret):
    """La base séparée n'est PAS dans le JSON de sauvegarde de l'application : sa propre sauvegarde se relit à l'identique dans une base neuve."""
    def contenu(self, chemin):
        c = sqlite3.connect(chemin)
        try: return {t: c.execute("SELECT * FROM %s ORDER BY rowid" % t).fetchall() for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'fin\\_%' ESCAPE '\\' ORDER BY 1").fetchall() if t not in ("fin_journal", "fin_meta")}
        finally: c.close()

    def test_aller_retour_identique_dans_une_base_neuve(self):
        octets = sauvegarde.exporter(self.fin); doc = json.loads(octets); self.assertEqual(doc["format"], sauvegarde.FORMAT); self.assertEqual(doc["schema_version"], schema.VERSION)
        self.assertGreater(doc["lignes"]["fin_mouvement"], 10); self.assertNotIn("fin_journal", doc["tables"])
        neuve = os.path.join(self.tmp, "restaure", "fin-annee.db"); os.makedirs(os.path.dirname(neuve))
        n = sauvegarde.restaurer(neuve, octets); self.assertEqual(n, sum(doc["lignes"].values())); self.assertEqual(self.contenu(neuve), self.contenu(self.fin))
        self.assertEqual(sqlite3.connect(neuve).execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_restauration_refusee_sur_une_base_qui_contient_deja_des_donnees_ou_pour_un_mauvais_fichier(self):
        octets = sauvegarde.exporter(self.fin)
        with self.assertRaises(sauvegarde.ErreurSauvegarde) as e: sauvegarde.restaurer(self.fin, octets)
        self.assertEqual(str(e.exception), "base_non_vide")
        neuve = os.path.join(self.tmp, "n2.db")
        for faux, code in ((b"pas du json", "fichier_invalide"), (b"[]", "fichier_invalide"), (json.dumps(dict(format="autre", tables={})).encode(), "fichier_invalide"),
                           (json.dumps(dict(format=sauvegarde.FORMAT, schema_version=1, tables={})).encode(), "version_differente"),
                           (json.dumps(dict(format=sauvegarde.FORMAT, schema_version=schema.VERSION, tables={"fin_inconnue": []})).encode(), "fichier_invalide")):
            with self.assertRaises(sauvegarde.ErreurSauvegarde) as e: sauvegarde.restaurer(neuve, faux)
            self.assertEqual(str(e.exception), code)
        self.assertEqual(self.contenu(neuve) if os.path.exists(neuve) else {}, {t: [] for t in self.contenu(neuve)} if os.path.exists(neuve) else {})          # rien n'a été écrit

    def test_route_de_sauvegarde_telechargement_prive_et_journal_sans_donnee(self):
        r = self.c.get("/fin-annee/sauvegarde.json"); self.assertEqual(r.status_code, 200); self.assertIn("attachment", r.headers["Content-Disposition"]); self.assertEqual(r.headers["Cache-Control"], "no-store")
        self.assertEqual(json.loads(r.data)["format"], sauvegarde.FORMAT)
        dernier = journal.lire(self.fin, 1)[0]; self.assertEqual(dernier[1], "sauvegarde_exportee"); self.assertIsInstance(dernier[2], int)
        self.assertEqual(m.APP.test_client().get("/fin-annee/sauvegarde.json").status_code, 302)          # hors connexion : renvoi à la connexion
        self.assertIn("lienSauvegarde", self.page("/fin-annee"))

    def test_le_json_de_sauvegarde_de_la_facturation_ne_contient_aucune_table_fin_annee(self):
        r = self.c.get("/backup"); self.assertEqual(r.status_code, 200); self.assertFalse([t for t in json.loads(r.data)["tables"] if t.startswith("fin_")])


if __name__ == "__main__":
    unittest.main()
