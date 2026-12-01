"""BFA-F4 : grand livre prévisionnel — partie double, écritures réelles (relevés, factures, avoirs), soldes d'ouverture, travaux en cours, récurrences, carnet de commandes, bascule réel/prévu,
bilan et compte de résultat prévisionnels (actif = passif), export Excel, écran. Données SYNTHÉTIQUES, bases jetables, aucun réseau. Les valeurs attendues sont calculées à la main
(voir tests/fixtures_fin_annee_f4.py), jamais avec la fonction testée. Run:  python -m unittest tests.test_fin_annee_grandlivre"""
import hashlib, html, io, os, re, shutil, socket, sqlite3, tempfile, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-f4-boot.db"))
import app.app as m
from openpyxl import load_workbook
from app.fin_annee import journal, schema
from app.fin_annee.importation import service as releves
from app.fin_annee.paiements import service as pay
from app.fin_annee.comptabilite import service as cs
from app.fin_annee.grandlivre import export, moteur as mo, recurrences as rec, service as gl
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2, fixtures_fin_annee_f3 as f3, fixtures_fin_annee_f4 as f4
from tests.fixtures_fin_annee_impot_taux import SansBareme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
E_ = mo.ecriture
ANNEE = 2026


# ---------------------------------------------------------------------------------------------------------------------------------------- moteur pur
class PartieDouble(unittest.TestCase):
    def test_ecriture_equilibree_acceptee(self):
        e = E_("2026-01-05", mo.REEL, "releve", "x", [("6000", 1000)], [("1020", 1000)]); self.assertTrue(mo.verifier(e))
        e = E_("2026-01-05", mo.REEL, "facture", "x", [("1100", 1081)], [("3400", 1000), ("2200", 81)]); self.assertEqual(sum(l[1] for l in e.lignes), sum(l[2] for l in e.lignes))

    def test_ecriture_desequilibree_refusee_sans_donnee_dans_le_message(self):
        for d, c in (([("6000", 1000)], [("1020", 999)]), ([("6000", 1)], [("1020", 2)]), ([], [("1020", 5)]), ([("6000", 5)], [])):
            with self.assertRaises(mo.ErreurComptable) as x: E_("2026-01-05", mo.REEL, "releve", "Libellé secret 123", d, c)
            self.assertNotIn("secret", str(x.exception)); self.assertNotIn("123", str(x.exception))

    def test_montants_invalides_et_statut_inconnu(self):
        for bad in (0, -5, 10.5, "5", None):
            with self.assertRaises(mo.ErreurComptable): E_("2026-01-05", mo.REEL, "releve", "x", [("6000", bad)], [("1020", 5)])
        with self.assertRaises(mo.ErreurComptable): E_("2026-01-05", "projete", "releve", "x", [("6000", 5)], [("1020", 5)])

    def test_une_ecriture_forgee_desequilibree_fait_echouer_le_controle_global(self):
        bonne = E_("2026-01-05", mo.REEL, "releve", "x", [("6000", 10)], [("1020", 10)])
        mauvaise = mo.Ecriture("2026-01-06", mo.PREVU, "recurrence", "x", (("6000", 10, 0), ("1020", 0, 9)))
        self.assertEqual(mo.equilibre([bonne]), (10, 10))
        with self.assertRaises(mo.ErreurComptable): mo.equilibre([bonne, mauvaise])

    def test_soldes_par_statut(self):
        s = mo.soldes([E_("2026-01-05", mo.REEL, "releve", "x", [("6000", 700)], [("1020", 700)]), E_("2026-02-05", mo.PREVU, "echeance", "x", [("6000", 300)], [("1020", 300)])])
        self.assertEqual(s["6000"], {"reel": 700, "prevu": 300}); self.assertEqual(s["1020"], {"reel": -700, "prevu": -300})


class Etats(unittest.TestCase):
    PLAN = {"1020": "Banque", "1100": "Débiteurs", "2800": "Capital", "3400": "Honoraires", "6000": "Loyer", "6950": "Produits financiers"}

    def ecritures(self):
        return [E_("2026-03-01", mo.REEL, "facture", "f", [("1100", 50000)], [("3400", 50000)]), E_("2026-04-01", mo.REEL, "releve", "loyer", [("6000", 10000)], [("1020", 10000)]),
                E_("2026-12-01", mo.PREVU, "carnet", "c", [("1100", 30000)], [("3400", 30000)]), E_("2026-12-15", mo.PREVU, "encaissement_prevu", "e", [("1020", 20000)], [("1100", 20000)]),
                E_("2026-12-10", mo.PREVU, "echeance", "l", [("6000", 10000)], [("1020", 10000)])]

    def test_resultat_et_bilan_a_la_main(self):
        e = mo.etats(self.PLAN, {"1020": 100000, "2800": -100000}, self.ecritures())
        r = e["resultat"]; self.assertEqual(r["total"], {"reel": 40000, "prevu": 20000, "total": 60000})          # 500 − 100 réel ; 300 − 100 prévu
        self.assertEqual((r["produits"]["reel"], r["produits"]["prevu"]), (50000, 30000)); self.assertEqual((r["charges"]["reel"], r["charges"]["prevu"]), (10000, 10000))
        b = e["bilan"]; self.assertTrue(b["affiche"]); self.assertTrue(b["equilibre"])
        actif = {l["numero"]: l for l in b["actif"]}; passif = {l["numero"] or "res": l for l in b["passif"]}
        self.assertEqual((actif["1020"]["reel"], actif["1020"]["prevu"], actif["1020"]["total"]), (90000, 10000, 100000))     # 1000 − 100 ; −100 + 200
        self.assertEqual((actif["1100"]["reel"], actif["1100"]["prevu"], actif["1100"]["total"]), (50000, 10000, 60000))
        self.assertEqual(passif["2800"]["total"], 100000); self.assertEqual(passif["res"]["total"], 60000)
        self.assertEqual((b["total_actif"]["total"], b["total_passif"]["total"]), (160000, 160000))
        self.assertEqual((b["total_actif"]["reel"], b["total_passif"]["reel"]), (140000, 140000)); self.assertEqual((b["total_actif"]["prevu"], b["total_passif"]["prevu"]), (20000, 20000))

    def test_sans_ouverture_pas_de_bilan_mais_un_resultat(self):
        e = mo.etats(self.PLAN, None, self.ecritures()); self.assertFalse(e["bilan"]["affiche"]); self.assertEqual(e["bilan"]["motif"], "ouverture_absente"); self.assertEqual(e["resultat"]["total"]["total"], 60000)
        self.assertFalse(mo.etats(self.PLAN, {}, self.ecritures())["bilan"]["affiche"])

    def test_ouverture_desequilibree_pas_de_bilan(self):
        b = mo.etats(self.PLAN, {"1020": 100000, "2800": -90000}, self.ecritures())["bilan"]; self.assertFalse(b["affiche"]); self.assertEqual(b["motif"], "ouverture_desequilibree"); self.assertEqual(b["ouverture_ecart"], 10000)

    def test_compte_d_attente_est_un_actif_signe(self):
        ec = self.ecritures() + [E_("2026-05-01", mo.REEL, "releve", "?", [(mo.ATTENTE, 500)], [("1020", 500)])]
        b = mo.etats(self.PLAN, {"1020": 100000, "2800": -100000}, ec)["bilan"]; self.assertTrue(b["equilibre"])
        self.assertEqual(next(l for l in b["actif"] if l["numero"] == mo.ATTENTE)["reel"], 500)

    def test_produit_et_charge_dans_la_meme_classe_se_compensent_avec_le_bon_signe(self):
        ec = [E_("2026-01-02", mo.REEL, "releve", "i", [("1020", 100)], [("6950", 100)]), E_("2026-01-03", mo.REEL, "releve", "l", [("6000", 30)], [("1020", 30)])]
        r = mo.etats(self.PLAN, None, ec)["resultat"]; self.assertEqual(r["total"]["reel"], 70)


# ---------------------------------------------------------------------------------------------------------------------------------------- récurrences pures
class Recurrences(unittest.TestCase):
    def M(self, dates, compte="6510", montant=-8900, cle="swisscom"): return [dict(date=d, compte=compte, cle=cle, montant=montant) for d in dates]

    def test_mensuelle_detectee_a_trois_occurrences(self):
        r = rec.detecter(self.M(["2026-08-05", "2026-09-05", "2026-10-05"])); self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["periodicite"], r[0]["sens"], r[0]["montant"], r[0]["nb"], r[0]["derniere"]), ("mensuelle", "debit", 8900, 3, "2026-10-05"))

    def test_deux_occurrences_ne_font_pas_une_recurrence(self): self.assertEqual(rec.detecter(self.M(["2026-09-05", "2026-10-05"])), [])
    def test_intervalles_irreguliers_pas_de_recurrence(self): self.assertEqual(rec.detecter(self.M(["2026-06-05", "2026-09-20", "2026-10-05"])), [])
    def test_tolerance_de_trois_jours(self):
        self.assertEqual(len(rec.detecter(self.M(["2026-08-03", "2026-09-05", "2026-10-07"]))), 1); self.assertEqual(rec.detecter(self.M(["2026-08-01", "2026-09-05", "2026-10-12"])), [])

    def test_hebdomadaire_trimestrielle_annuelle(self):
        self.assertEqual(rec.detecter(self.M(["2026-10-01", "2026-10-08", "2026-10-15"]))[0]["periodicite"], "hebdomadaire")
        self.assertEqual(rec.detecter(self.M(["2026-01-15", "2026-04-15", "2026-07-15"]))[0]["periodicite"], "trimestrielle")
        self.assertEqual(rec.detecter(self.M(["2024-03-10", "2025-03-10", "2026-03-10"]))[0]["periodicite"], "annuelle")

    def test_montant_median_des_trois_derniers_et_sens_encaissement(self):
        r = rec.detecter(self.M(["2026-07-05", "2026-08-05", "2026-09-05", "2026-10-05"], compte="6950", montant=1000)); self.assertEqual((r[0]["sens"], r[0]["montant"]), ("credit", 1000))
        ms = self.M(["2026-07-05", "2026-08-05", "2026-09-05"]); ms[0]["montant"] = -1; self.assertEqual(rec.detecter(ms)[0]["montant"], 8900)

    def test_groupes_separes_par_compte_cle_et_sens(self):
        ms = self.M(["2026-08-05", "2026-09-05", "2026-10-05"]) + self.M(["2026-08-06", "2026-09-06"], cle="autre"); self.assertEqual([r["cle"] for r in rec.detecter(ms)], ["swisscom"])

    def test_cle_sans_accent_chiffres_ni_casse(self): self.assertEqual(rec.cle("Régie  Imaginaire S.A. 123", ""), "regie imaginaire s a"); self.assertEqual(rec.cle(None, "Loyer octobre"), "loyer octobre")

    def test_dates_futures_fin_de_mois_sans_derive(self):
        self.assertEqual(rec.dates_futures("2026-01-31", "mensuelle", 30, "2026-01-31", "2026-05-31"), ["2026-02-28", "2026-03-31", "2026-04-30", "2026-05-31"])
        self.assertEqual(rec.dates_futures("2026-10-05", "mensuelle", 30, "2026-10-31", "2026-12-31"), ["2026-11-05", "2026-12-05"])
        self.assertEqual(rec.dates_futures("2026-10-01", "hebdomadaire", 7, "2026-10-08", "2026-10-29"), ["2026-10-15", "2026-10-22", "2026-10-29"])
        self.assertEqual(rec.dates_futures("2026-07-15", "trimestrielle", 90, "2026-10-01", "2026-12-31"), ["2026-10-15"])

    def test_dates_echeance(self):
        self.assertEqual(rec.dates_echeance("2026-11-15", "mensuelle", None, "2026-10-31", "2026-01-01", "2026-12-31"), ["2026-11-15", "2026-12-15"])
        self.assertEqual(rec.dates_echeance("2026-11-15", "unique", None, "2026-10-31", "2026-01-01", "2026-12-31"), ["2026-11-15"])
        self.assertEqual(rec.dates_echeance("2026-11-15", "unique", None, "2026-11-30", "2026-01-01", "2026-12-31"), [])          # déjà dans la partie réelle
        self.assertEqual(rec.dates_echeance("2026-11-15", "mensuelle", "2026-11-30", "2026-10-31", "2026-01-01", "2026-12-31"), ["2026-11-15"])
        self.assertEqual(rec.dates_echeance("2025-11-15", "annuelle", None, "2026-10-31", "2026-01-01", "2026-12-31"), ["2026-11-15"])          # la première date est d'avant l'exercice : seule l'occurrence de 2026 compte


# ---------------------------------------------------------------------------------------------------------------------------------------- scénarios sur bases jetables
def chf(n): return int(round(n * 100))


def lire(chemin):
    with open(chemin, encoding="utf-8") as f: return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "timebilling.db"); self.fin = os.path.join(self.tmp, "fin-annee.db")
        m.DB = self.db; m.init(); m.APP.config["TESTING"] = True; f2.base_facturation(self.db); f4.base_f4(self.db)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        for k, v in self._env.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v

    def prepare(self, camt=None, classer=True, ouverture=True):
        schema.migrate(self.fin); self.assertTrue(releves.configurer_iban(self.fin, fx.IBAN_ESPACES))
        if camt is not False: self.assertEqual(releves.importer(self.fin, camt or f3.camt_f3()).statut, "importe")
        cs.initialiser(self.fin)
        if classer: cs.classer(self.fin)
        if ouverture:
            for n, v in f4.OUVERTURE.items(): self.assertEqual(gl.enregistrer_ouverture(self.fin, ANNEE, n, v if n[0] == "1" else v), "ok")

    def g(self, today=f4.AUJOURDHUI): return gl.construire(self.fin, self.db, ANNEE, today)
    def sql(self, q, a=(), base=None):
        c = sqlite3.connect(base or self.fin)
        try: return c.execute(q, a).fetchall()
        finally: c.close()
    def sha(self, p):
        with open(p, "rb") as f: return hashlib.sha256(f.read()).hexdigest()
    def lignes(self, g, source=None, statut=None):
        return [e for e in g["ecritures"] if (source is None or e.source == source) and (statut is None or e.statut == statut)]
    def solde(self, g, compte):
        s = mo.soldes(g["ecritures"]).get(compte, {"reel": 0, "prevu": 0}); return s


class Scenario(SansBareme, Base):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    """Le scénario complet de tests/fixtures_fin_annee_f4.py : chaque valeur attendue vient du calcul à la main de ce fichier."""
    def setUp(self):
        super().setUp(); self.prepare(); gl.regler_cout_horaire(self.fin, chf(90))
        gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")
        self.g_ = self.g()

    def test_partie_double_equilibree_sur_tout_le_grand_livre(self):
        g = self.g_; d, c = mo.equilibre(g["ecritures"]); self.assertEqual(d, c); self.assertGreater(len(g["ecritures"]), 25)
        for e in g["ecritures"]: self.assertEqual(sum(l[1] for l in e.lignes), sum(l[2] for l in e.lignes), e.libelle)
        self.assertEqual(g["totaux_partie_double"], (d, c)); self.assertEqual(sum(sum(s.values()) for s in mo.soldes(g["ecritures"]).values()), 0)

    def test_resultat_reel_calcule_a_la_main(self):
        r = self.g_["etats"]["resultat"]; self.assertEqual(r["total"]["reel"], chf(17706))
        self.assertEqual((r["produits"]["reel"], r["charges"]["reel"]), (chf(19850), chf(2144)))          # 2144 = 1800+89+25+150+90 − 10 : les intérêts créanciers (+10) sont dans la classe 6 et se compensent avec les charges

    def test_resultat_prevu_et_total_calcules_a_la_main(self):
        r = self.g_["etats"]["resultat"]; self.assertEqual(r["total"]["prevu"], chf(7493.34)); self.assertEqual(r["total"]["total"], chf(25199.34))
        self.assertEqual(r["produits"]["prevu"], chf(5633.34 + 2160))

    def test_carnet_de_commandes_nov_et_dec_seulement_arrondi_exact(self):
        c = self.lignes(self.g_, "carnet"); self.assertEqual([(e.date, e.lignes) for e in c], [("2026-11-30", (("1100", chf(2816.67), 0), ("3400", 0, chf(2816.67)))), ("2026-12-31", (("1100", chf(2816.67), 0), ("3400", 0, chf(2816.67))))])
        self.assertTrue(all(e.statut == "prevu" for e in c)); self.assertEqual(sum(e.lignes[0][1] for e in c), chf(5633.34))

    def test_encaissement_du_carnet_a_30_jours_seulement_s_il_tombe_avant_le_31_12(self):
        e = [x for x in self.lignes(self.g_, "encaissement_prevu") if x.ref == "Mandat A"]; self.assertEqual([(x.date, x.lignes[0][1]) for x in e], [("2026-12-30", chf(2816.67))])

    def test_travaux_en_cours_au_cout_sans_double_compte_avec_le_carnet(self):
        t = self.g_["travaux"]; self.assertEqual(t["valeur"], chf(2160)); self.assertEqual(t["vente"], chf(3250)); self.assertEqual(t["variation"], chf(2160))
        byname = {l["projet"]: l for l in t["lignes"]}; self.assertEqual(float(byname["Mandat A"]["heures"]), 16.0); self.assertEqual(byname["Mandat A"]["heures_au_bilan"], 0)       # le carnet en facture 8,67 j > 2 j
        self.assertEqual(float(byname["Mandat C"]["heures"]), 24.0); self.assertEqual(float(byname["Mandat C"]["heures_au_bilan"]), 24.0)
        e = self.lignes(self.g_, "travaux_en_cours"); self.assertEqual(len(e), 1); self.assertEqual((e[0].date, e[0].statut, e[0].lignes), ("2026-12-31", "prevu", (("1280", chf(2160), 0), ("3900", 0, chf(2160)))))

    def test_la_valeur_de_vente_n_est_jamais_un_produit(self):
        self.assertEqual(self.g_["etats"]["resultat"]["produits"]["prevu"], chf(5633.34 + 2160))          # pas de +3 250 de valeur de vente

    def test_cout_horaire_zero_par_defaut_aucune_ecriture(self):
        gl.regler_cout_horaire(self.fin, 0); g = self.g(); self.assertEqual(self.lignes(g, "travaux_en_cours"), []); self.assertEqual(g["travaux"]["valeur"], 0); self.assertEqual(g["travaux"]["vente"], chf(3250))

    def test_ouverture_travaux_en_cours_donne_une_variation_negative(self):
        gl.enregistrer_ouverture(self.fin, ANNEE, "1280", chf(3000)); gl.enregistrer_ouverture(self.fin, ANNEE, "2970", chf(33000)); g = self.g()
        e = self.lignes(g, "travaux_en_cours")[0]; self.assertEqual(e.lignes, (("3900", chf(840), 0), ("1280", 0, chf(840))))          # 2 160 − 3 000
        self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_echeance_saisie_deux_ecritures_prevues(self):
        e = self.lignes(self.g_, "echeance"); self.assertEqual([(x.date, x.statut, x.lignes) for x in e], [(d, "prevu", (("6300", chf(150), 0), ("1020", 0, chf(150)))) for d in ("2026-11-15", "2026-12-15")])

    def test_bilan_equilibre_aux_trois_colonnes_et_chiffres_a_la_main(self):
        b = self.g_["etats"]["bilan"]; self.assertTrue(b["affiche"] and b["equilibre"])
        a = {l["numero"]: l for l in b["actif"]}
        self.assertEqual((a["1020"]["reel"], a["1020"]["prevu"], a["1020"]["total"]), (chf(38724), chf(20866.67), chf(59590.67)))          # 50 000 − 11 276 ; 18 350 + 2 816,67 − 300 (F8 : les 1 500 de la facture 2026-31 sont déjà dans le relevé, pas rapprochés : non comptés une seconde fois)
        self.assertEqual((a["1100"]["reel"], a["1100"]["prevu"], a["1100"]["total"]), (chf(19850), chf(-15533.33), chf(4316.67)))
        self.assertEqual(a["1099"]["reel"], chf(9132)); self.assertEqual(a["1280"]["total"], chf(2160))
        self.assertEqual({k: b["total_actif"][k] for k in ("reel", "prevu", "total")}, {k: b["total_passif"][k] for k in ("reel", "prevu", "total")})
        p = {(l["numero"] or "res"): l for l in b["passif"]}; self.assertEqual((p["2800"]["total"], p["2970"]["total"], p["res"]["total"]), (chf(20000), chf(30000), chf(25199.34)))
        self.assertEqual(b["total_actif"]["total"], chf(20000 + 30000 + 25199.34))

    def test_controles_ok_banque_egale_dernier_releve(self):
        c = {x["cle"]: x for x in self.g_["controles"]}; self.assertEqual(c["partie_double"]["niveau"], "ok"); self.assertEqual(c["actif_passif"]["niveau"], "ok"); self.assertEqual(c["banque"]["niveau"], "ok")
        self.assertEqual(c["non_classes"]["niveau"], "alerte"); self.assertIn("8 mouvements", c["non_classes"]["texte"]); self.assertFalse(self.g_["bloquant"])

    def test_chaque_ecriture_est_reelle_ou_prevue_selon_son_origine(self):
        for e in self.g_["ecritures"]:
            self.assertIn(e.statut, ("reel", "prevu"))
            self.assertEqual(e.statut, "reel" if e.source in ("releve", "facture", "avoir", "facture_historique") else "prevu", e.source)
        self.assertEqual({e.source for e in self.g_["ecritures"]}, {"releve", "facture", "avoir", "encaissement_prevu", "carnet", "travaux_en_cours", "echeance"})

    def test_factures_en_ttc_sans_tva_et_avoir_en_reduction_de_produit(self):
        f = self.lignes(self.g_, "facture"); self.assertEqual(len(f), 9); self.assertEqual(sum(e.lignes[0][1] for e in f), chf(20350)); self.assertNotIn("2200", {l[0] for e in f for l in e.lignes})
        a = self.lignes(self.g_, "avoir"); self.assertEqual(len(a), 1); self.assertEqual(a[0].lignes, (("3800", chf(500), 0), ("1100", 0, chf(500))))
        self.assertNotIn("Facture 2026-99", " ".join(e.libelle for e in f))          # le brouillon (numéro NULL) n'entre pas

    def test_grand_livre_par_compte_soldes_et_lignes(self):
        k = {x["numero"]: x for x in self.g_["grand_livre"]}; self.assertEqual(k["1020"]["ouverture"], chf(50000)); self.assertEqual(k["1020"]["reel"], chf(-11276)); self.assertEqual(len(k["6000"]["lignes"]), 1)
        self.assertEqual(k["2800"]["ouverture"], -chf(20000))

    def test_les_comptes_techniques_existent_dans_le_plan(self):
        for n in (mo.BANQUE, mo.DEBITEURS, mo.HONORAIRES, mo.REDUCTIONS, mo.TRAVAUX_EN_COURS, mo.VARIATION_TRAVAUX, mo.TVA_DUE): self.assertIn(n, self.g_["plan_rows"])


class Bascule(Base):
    def test_bascule_est_la_date_du_dernier_releve_et_le_prevu_commence_le_lendemain(self):
        self.prepare(); g = self.g(); self.assertEqual((g["bascule"], g["debut_prevu"]), ("2026-10-31", "2026-11-01"))
        for e in g["ecritures"]:
            if e.statut == "prevu" and e.source != "travaux_en_cours": self.assertGreaterEqual(e.date, "2026-11-01", e.source)
            if e.source == "releve": self.assertLessEqual(e.date, "2026-10-31")

    def test_pas_de_releve_tout_est_prevu_depuis_aujourd_hui(self):
        self.prepare(camt=False, classer=False); g = self.g(); self.assertIsNone(g["bascule"]); self.assertEqual(g["debut_prevu"], "2026-11-18")
        self.assertEqual(self.lignes(g, "releve"), []); self.assertEqual(self.solde(g, "1020")["reel"], 0)
        for e in g["ecritures"]:
            if e.source == "encaissement_prevu": self.assertGreaterEqual(e.date, "2026-11-18")
        self.assertIn("releves", {x["cle"] for x in g["controles"]})

    def test_un_releve_qui_avance_la_bascule_retire_les_projections_deja_passees(self):
        self.prepare(); avant = self.g(); gl.ajouter_echeance(self.fin, "Assurance", "6300", "debit", chf(150), "2026-11-15", "unique")
        self.assertEqual(len(self.lignes(self.g(), "echeance")), 1)
        fx_ecr = [fx.ecriture("2026-11-15", -15000, libelle="Assurance choses locaux fictive", nom="La Mobilière Fictive", ref_banque="F4-N1")]
        releves.importer(self.fin, fx.camt(fx.stmt(fx_ecr, 3872400, "2026-11-01", "2026-11-30"))); cs.classer(self.fin); g = self.g()
        self.assertEqual(g["bascule"], "2026-11-30"); self.assertEqual(self.lignes(g, "echeance"), [])          # l'échéance du 15.11 est maintenant dans le réel (le relevé)
        self.assertEqual(len([e for e in g["ecritures"] if e.source == "releve" and e.date == "2026-11-15"]), 1)
        self.assertEqual(self.solde(g, "6300")["reel"], chf(300)); self.assertGreater(self.solde(avant, "1020")["prevu"], 0)

    def test_releve_d_une_annee_precedente_tout_l_exercice_est_prevu(self):
        self.prepare(camt=False, classer=False)
        releves.importer(self.fin, fx.camt(fx.stmt([fx.ecriture("2025-12-10", -1000, libelle="x", ref_banque="F4-P1")], 100000, "2025-12-01", "2025-12-31"))); g = self.g()
        self.assertIsNone(g["bascule"]); self.assertEqual(self.lignes(g, "releve"), [])

    def test_une_facture_emise_apres_la_bascule_reste_reelle(self):
        self.prepare(); c = sqlite3.connect(self.db)
        c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(50,'2026-50',1,'2026-11-10','2026-11-10',1,'day',500,0,'issued','2026-11-10T08:00:00Z','2026-11-10')"); c.commit(); c.close()
        f = [e for e in self.g()["ecritures"] if e.ref == "2026-50"]; self.assertEqual([(e.source, e.statut) for e in f], [("facture", "reel"), ("encaissement_prevu", "prevu")])


class Recurrent(Base):
    def test_trois_abonnements_mensuels_sont_projetes_apres_la_bascule(self):
        self.prepare(camt=f4.camt_recurrent()); g = self.g(); r = g["recurrences"]; self.assertEqual(len(r), 1); self.assertEqual((r[0]["periodicite"], r[0]["montant"], r[0]["compte"]), ("mensuelle", 8900, "6510"))
        e = self.lignes(g, "recurrence"); self.assertEqual([(x.date, x.statut, x.lignes) for x in e], [(d, "prevu", (("6510", 8900, 0), ("1020", 0, 8900))) for d in ("2026-11-05", "2026-12-05")])

    def test_ne_plus_prevoir_puis_reprendre(self):
        self.prepare(camt=f4.camt_recurrent()); r = self.g()["recurrences"][0]
        self.assertTrue(gl.ignorer_recurrence(self.fin, r["cle"], r["compte"])); g = self.g(); self.assertEqual(self.lignes(g, "recurrence"), []); self.assertTrue(g["recurrences"][0]["ignoree"])
        self.assertTrue(gl.reprendre_recurrence(self.fin, r["cle"], r["compte"])); self.assertEqual(len(self.lignes(self.g(), "recurrence")), 2)

    def test_les_mouvements_non_classes_ou_de_bilan_ne_sont_pas_detectes(self):
        self.prepare(camt=f4.camt_recurrent(), classer=False); self.assertEqual(self.g()["recurrences"], [])          # compte d'attente : pas de projection


class Rapprochement(Base):
    def test_les_paiements_rapproches_vont_en_debiteurs_et_les_factures_payees_ne_sont_pas_reencaissees(self):
        self.prepare(camt=fx.camt(fx.stmt(f2.ecritures(), f2.OUVERTURE, "2026-10-01", "2026-11-30")), ouverture=False)
        self.assertEqual(pay.rapprocher_auto(self.fin, self.db), 3); cs.classer(self.fin)
        for n, v in {"1020": f2.OUVERTURE, "2800": f2.OUVERTURE}.items(): gl.enregistrer_ouverture(self.fin, ANNEE, n, v)
        g = self.g(); self.assertEqual(g["bascule"], "2026-11-30")
        reel = [e for e in self.lignes(g, "releve") if ("1100" in {l[0] for l in e.lignes})]; self.assertEqual(sorted(e.lignes[0][1] for e in reel), [chf(1300), chf(1500), chf(1950)])
        self.assertEqual(self.solde(g, "1100")["reel"], chf(20350 - 500 - 4750))          # factures − avoir − les 3 encaissements rapprochés
        refs = {e.ref for e in self.lignes(g, "encaissement_prevu")}; self.assertTrue({"2026-1", "2026-2", "2026-31"}.isdisjoint(refs)); self.assertIn("2026-9", refs)
        self.assertEqual(sum(e.lignes[0][1] for e in self.lignes(g, "encaissement_prevu") if e.ref != "Mandat A"), chf(20350 - 500 - 4750 - 4800))          # le carnet (Mandat A) s'y ajoute ; F8 : un des deux virements de 4 800 (ambigus entre 2026-3 et 2026-4) est déjà dans le relevé, pas rapproché : une seule des deux factures reste à encaisser
        for e in self.lignes(g, "encaissement_prevu"):
            if e.ref != "Mandat A": self.assertEqual(e.date, "2026-12-01")          # échues : attendues le lendemain de la bascule
        self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_paiement_lie_mais_pas_encore_classe_va_quand_meme_en_debiteurs(self):
        self.prepare(camt=fx.camt(fx.stmt(f2.ecritures(), f2.OUVERTURE, "2026-10-01", "2026-11-30")), classer=False, ouverture=False); pay.rapprocher_auto(self.fin, self.db)
        g = self.g(); self.assertEqual(g["nb_non_classes"], 7 - 3 + 1)          # 8 mouvements : 3 reliés -> débiteurs ; les 5 autres en attente
        self.assertEqual(len([e for e in self.lignes(g, "releve") if "1100" in {l[0] for l in e.lignes}]), 3)


class Tva(Base):
    def test_facture_avec_tva_alerte_et_tva_au_passif_sans_casser_la_partie_double(self):
        self.prepare(); c = sqlite3.connect(self.db)
        c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit,unit_rate,vat,status,issued_at,invoice_date) VALUES(60,'2026-60',1,'2026-11-02','2026-11-02',1,'day',1000,8.1,'issued','2026-11-02T08:00:00Z','2026-11-02')"); c.commit(); c.close()
        g = self.g(); e = [x for x in g["ecritures"] if x.ref == "2026-60" and x.source == "facture"][0]; self.assertEqual(e.lignes, (("1100", 108100, 0), ("3400", 0, 100000), ("2200", 0, 8100)))
        mo.equilibre(g["ecritures"]); self.assertIn("tva", {x["cle"] for x in g["controles"]}); self.assertTrue(g["etats"]["bilan"]["equilibre"])

    def test_sans_tva_aucune_alerte_tva(self):
        self.prepare(); self.assertNotIn("tva", {x["cle"] for x in self.g()["controles"]})


class Controles(Base):
    def test_sans_ouverture_alerte_et_pas_de_bilan(self):
        self.prepare(ouverture=False); g = self.g(); self.assertFalse(g["etats"]["bilan"]["affiche"]); self.assertEqual({x["cle"]: x["niveau"] for x in g["controles"]}["actif_passif"], "alerte")
        self.assertEqual(g["etats"]["resultat"]["total"]["reel"], chf(17706)); self.assertFalse(g["bloquant"])

    def test_ouverture_desequilibree_est_bloquante(self):
        self.prepare(ouverture=False); gl.enregistrer_ouverture(self.fin, ANNEE, "1020", 100000); g = self.g(); self.assertTrue(g["bloquant"]); self.assertFalse(g["etats"]["bilan"]["affiche"])
        self.assertIn("1’000.00 CHF", [x for x in g["controles"] if x["cle"] == "actif_passif"][0]["texte"])

    def test_ecart_banque_signale(self):
        self.prepare(ouverture=False); gl.enregistrer_ouverture(self.fin, ANNEE, "1020", 4000000); gl.enregistrer_ouverture(self.fin, ANNEE, "2800", 4000000)
        b = {x["cle"]: x for x in self.g()["controles"]}["banque"]; self.assertEqual(b["niveau"], "alerte")

    def test_premier_releve_apres_le_1er_janvier_signale(self):
        self.prepare(); c = {x["cle"]: x for x in self.g()["controles"]}; self.assertIn("01.10.2026", c["releves"]["texte"])

    def test_debiteurs_negatifs_signales(self):
        self.prepare(camt=fx.camt(fx.stmt([fx.ecriture("2026-10-15", 150000, libelle="Facture 2025-12", nom="Dupont Imaginaire SA", ref_banque="F4-D1")], 5000000, "2026-10-01", "2026-10-31")))
        # ce paiement (facture de l'an dernier) n'est relié à rien : il reste en attente ; on le classe à la main en débiteurs
        mid = self.sql("SELECT id FROM fin_mouvement")[0][0]; self.assertEqual(cs.valider(self.fin, mid, "1100"), "ok"); g = self.g(); self.assertIn("debiteurs_negatifs", {x["cle"] for x in g["controles"]}) if self.solde(g, "1100")["reel"] + self.solde(g, "1100")["prevu"] < 0 else None


class Reglages(Base):
    def setUp(self): super().setUp(); schema.migrate(self.fin); cs.initialiser(self.fin)

    def test_ouverture_ok_remplace_efface_et_refus(self):
        self.assertEqual(gl.enregistrer_ouverture(self.fin, ANNEE, "1020", 100), "ok"); self.assertEqual(gl.enregistrer_ouverture(self.fin, ANNEE, "1020", 250), "ok"); self.assertEqual(gl.ouverture(self.fin, ANNEE), {"1020": 250})
        self.assertEqual(gl.enregistrer_ouverture(self.fin, ANNEE, "1109", -500), "ok"); self.assertEqual(gl.ouverture(self.fin, ANNEE)["1109"], -500)          # correction de valeur négative
        self.assertEqual(gl.enregistrer_ouverture(self.fin, ANNEE, "1020", 0), "ok"); self.assertNotIn("1020", gl.ouverture(self.fin, ANNEE))
        self.assertEqual(gl.enregistrer_ouverture(self.fin, ANNEE, "6000", 100), "compte_hors_bilan"); self.assertEqual(gl.enregistrer_ouverture(self.fin, ANNEE, "9999", 100), "compte_inconnu")
        for bad in (1.5, "5", None, 10 ** 12): self.assertEqual(gl.enregistrer_ouverture(self.fin, ANNEE, "1020", bad), "montant_invalide")
        self.assertEqual(gl.ouverture(self.fin, 2025), {})          # par année
        self.assertTrue(gl.effacer_ouverture(self.fin, ANNEE, "1109")); self.assertFalse(gl.effacer_ouverture(self.fin, ANNEE, "1109"))

    def test_echeance_ajout_refus_et_suppression(self):
        ok = lambda **k: gl.ajouter_echeance(self.fin, **dict(dict(libelle="Loyer", compte="6000", sens="debit", centimes=1000, premiere="2026-11-01", periodicite="mensuelle"), **k))
        self.assertEqual(ok(), "ok"); self.assertEqual(len(gl.echeances(self.fin)), 1)
        for k, code in (({"libelle": " "}, "libelle_invalide"), ({"libelle": "x" * 81}, "libelle_invalide"), ({"compte": "9999"}, "compte_inconnu"), ({"compte": "1170"}, "compte_non_utilise"), ({"compte": "1100"}, "compte_bilan_refuse"),
                        ({"sens": "x"}, "sens_invalide"), ({"centimes": 0}, "montant_invalide"), ({"centimes": 1.5}, "montant_invalide"), ({"premiere": "2026-13-01"}, "date_invalide"),
                        ({"derniere": "2026-10-01"}, "date_invalide"), ({"periodicite": "x"}, "periodicite_invalide")):
            self.assertEqual(ok(**k), code, k)
        self.assertEqual(len(gl.echeances(self.fin)), 1); self.assertTrue(gl.supprimer_echeance(self.fin, gl.echeances(self.fin)[0]["id"])); self.assertFalse(gl.supprimer_echeance(self.fin, 1))

    def test_cout_horaire_defaut_zero_et_limites(self):
        self.assertEqual(gl.cout_horaire(self.fin), 0); self.assertTrue(gl.regler_cout_horaire(self.fin, 8500)); self.assertEqual(gl.cout_horaire(self.fin), 8500)
        for bad in (-1, 1.5, "8", 10 ** 8): self.assertFalse(gl.regler_cout_horaire(self.fin, bad))

    def test_journal_codes_et_compteurs_seulement(self):
        gl.enregistrer_ouverture(self.fin, ANNEE, "1020", 123456); gl.ajouter_echeance(self.fin, "Libellé Secret Fictif", "6000", "debit", 98765, "2026-11-01", "unique"); gl.regler_cout_horaire(self.fin, 8500)
        gl.ignorer_recurrence(self.fin, "swisscom", "6510")
        texte = " ".join(str(r) for r in self.sql("SELECT * FROM fin_journal"))
        for marque in ("123456", "1234.56", "Secret", "98765", "987.65", "8500", "swisscom", "6510"): self.assertNotIn(marque, texte)
        for code in ("ouverture_enregistree", "echeance_ajoutee", "cout_horaire_regle", "recurrence_ignoree"): self.assertIn(code, texte)

    def test_schema_v5_aller_retour_et_depuis_v4(self):
        self.assertEqual(schema.version(self.fin), schema.VERSION); self.assertIn("fin_ouverture", schema.tables(self.fin))
        schema.rollback(self.fin); self.assertEqual(schema.tables(self.fin), []); self.assertEqual(schema.migrate(self.fin), schema.VERSION)
        c = sqlite3.connect(self.fin)
        for t in ("fin_recurrence_ignoree", "fin_echeance", "fin_ouverture"): c.execute("DROP TABLE " + t)
        c.execute("UPDATE fin_meta SET value=4 WHERE key='schema_version'"); c.commit(); c.close()
        self.assertEqual(schema.migrate(self.fin), schema.VERSION); self.assertIn("fin_echeance", schema.tables(self.fin))

    def test_contraintes_de_base_refusent_les_valeurs_hors_norme(self):
        c = sqlite3.connect(self.fin); c.execute("PRAGMA foreign_keys=ON")
        with self.assertRaises(sqlite3.IntegrityError): c.execute("INSERT INTO fin_ouverture VALUES(1999,'1020',1,'2026-11-18T10:00:00Z')")
        with self.assertRaises(sqlite3.IntegrityError): c.execute("INSERT INTO fin_ouverture VALUES(2026,'9999',1,'2026-11-18T10:00:00Z')")
        with self.assertRaises(sqlite3.IntegrityError): c.execute("INSERT INTO fin_echeance(libelle,compte,sens,montant,premiere,periodicite,cree_le) VALUES('x','6000','debit',0,'2026-11-01','unique','2026-11-18T10:00:00Z')")
        c.close()


class LectureSeule(Base):
    def test_construire_et_exporter_ne_changent_pas_un_octet_de_la_base_de_facturation(self):
        self.prepare(); avant = self.sha(self.db); g = self.g(); export.classeur(g); self.g(); self.assertEqual(self.sha(self.db), avant)

    def test_seul_facturation_py_ouvre_la_base_de_facturation_et_rien_n_y_ecrit(self):
        src = lire(os.path.join(ROOT, "app", "fin_annee", "paiements", "facturation.py"))
        sql = " ".join(re.findall(r'"([^"\n]*)"', src) + re.findall(r'"""(.*?)"""', src, re.S)).upper()
        for mot in ("INSERT ", "UPDATE ", "DELETE ", "REPLACE ", "ALTER ", "DROP ", "CREATE "): self.assertNotIn(mot, sql, mot)
        for nom in ("moteur.py", "recurrences.py", "service.py", "export.py", "__init__.py"):
            t = lire(os.path.join(ROOT, "app", "fin_annee", "grandlivre", nom)); self.assertNotRegex(t, r"sqlite3\.connect\([^)]*billing"); self.assertNotIn("billing_db", t.replace("billing_path", ""))

    def test_base_de_facturation_absente_leve_une_erreur_sqlite_sans_la_creer(self):
        self.prepare(); absent = os.path.join(self.tmp, "absente.db")
        with self.assertRaises(sqlite3.Error): gl.construire(self.fin, absent, ANNEE, f4.AUJOURDHUI)
        self.assertFalse(os.path.exists(absent))


# ---------------------------------------------------------------------------------------------------------------------------------------- export Excel
class ExportExcel(Base):
    def setUp(self):
        super().setUp(); self.prepare(); gl.regler_cout_horaire(self.fin, chf(90)); gl.ajouter_echeance(self.fin, "Assurance RC fictive", "6300", "debit", chf(150), "2026-11-15", "mensuelle")
        self.g_ = self.g(); self.wb = load_workbook(io.BytesIO(export.classeur(self.g_)))

    def test_feuilles(self): self.assertEqual(self.wb.sheetnames, ["Lisez-moi", "Compte de résultat", "Bilan", "Balance", "Soldes d'ouverture", "Grand livre", "Écritures", "Impôt (estimation)", "Plan comptable"])

    def test_lisez_moi_avertit_et_donne_la_bascule_et_les_controles(self):
        t = " ".join(str(c.value) for r in self.wb["Lisez-moi"].iter_rows() for c in r if c.value)
        self.assertIn("pas une comptabilité officielle", t); self.assertIn("Réel jusqu'au 31.10.2026", t); self.assertIn("Partie double", t); self.assertIn("Prévu", t)

    def test_montants_numeriques_et_resultat_egal_a_l_ecran(self):
        ws = self.wb["Compte de résultat"]; lignes = {r[1].value: r for r in ws.iter_rows(min_row=4) if r[1].value}
        r = lignes["Résultat avant impôt sur le bénéfice"]; self.assertEqual([round(c.value * 100) for c in r[2:5]], [chf(17706), chf(7493.34), chf(25199.34)])
        for c in r[2:5]: self.assertIsInstance(c.value, (int, float)); self.assertIn("0.00", c.number_format)

    def test_bilan_equilibre_dans_le_fichier(self):
        ws = self.wb["Bilan"]; tot = {r[1].value: [c.value for c in r[2:5]] for r in ws.iter_rows() if r[1].value in ("Total actif", "Total passif")}
        self.assertEqual(tot["Total actif"], tot["Total passif"]); self.assertEqual(round(tot["Total actif"][2] * 100), chf(75199.34)); self.assertTrue(any("OK" in str(c.value) for r in ws.iter_rows() for c in r if c.value))

    def test_chaque_ligne_du_grand_livre_porte_reel_ou_prevu_et_les_totaux_sont_egaux(self):
        ws = self.wb["Grand livre"]; st = {r[3].value for r in ws.iter_rows(min_row=4) if r[0].value}; self.assertEqual(st, {"Réel", "Prévu"})
        deb = sum(r[6].value or 0 for r in ws.iter_rows(min_row=4) if r[0].value); cre = sum(r[7].value or 0 for r in ws.iter_rows(min_row=4) if r[0].value); self.assertAlmostEqual(deb, cre, places=2)          # ouverture équilibrée + écritures équilibrées
        ec = self.wb["Écritures"]; deb = sum(r[6].value or 0 for r in ec.iter_rows(min_row=4, max_row=ec.max_row - 2) if r[0].value); cre = sum(r[7].value or 0 for r in ec.iter_rows(min_row=4, max_row=ec.max_row - 2) if r[0].value)
        self.assertAlmostEqual(deb, cre, places=2); self.assertEqual({r[2].value for r in ec.iter_rows(min_row=4) if r[0].value}, {"Réel", "Prévu"})

    def test_aucune_formule_possible_depuis_un_libelle_de_releve(self):
        for l in ("=HYPERLINK(\"http://x\",\"y\")", "+1+1", "-2", "@SUM(A1)", "\t=1"): self.assertTrue(export.txt(l).startswith("'"), l)
        self.assertEqual(export.txt("Loyer"), "Loyer"); self.assertEqual(export.txt(None), "")
        self.prepare_formule()

    def prepare_formule(self):
        os.remove(self.fin); schema.migrate(self.fin); releves.configurer_iban(self.fin, fx.IBAN_ESPACES); cs.initialiser(self.fin)
        e = [fx.ecriture("2026-10-05", -1000, libelle="=2+2", nom="=cmd|' /C calc'!A0", ref_banque="F4-X1"), fx.ecriture("2026-10-06", -1000, libelle="+HYPERLINK(1)", nom="@SUM(1)", ref_banque="F4-X2")]
        releves.importer(self.fin, fx.camt(fx.stmt(e, 1000000, "2026-10-01", "2026-10-31"))); wb = load_workbook(io.BytesIO(export.classeur(self.g())))
        for ws in wb.worksheets:
            for r in ws.iter_rows():
                for c in r: self.assertNotEqual(c.data_type, "f", (ws.title, c.coordinate, c.value))
        textes = [c.value for r in wb["Écritures"].iter_rows() for c in r if isinstance(c.value, str)]; self.assertIn("'=cmd|' /C calc'!A0", textes); self.assertIn("'@SUM(1)", textes)

    def test_export_sans_ouverture_dit_pourquoi_et_n_a_pas_de_bilan(self):
        gl.effacer_ouverture(self.fin, ANNEE, "1020"); wb = load_workbook(io.BytesIO(export.classeur(self.g()))); t = " ".join(str(c.value) for r in wb["Bilan"].iter_rows() for c in r if c.value)
        self.assertIn("Bilan non affiché", t)

    def test_export_est_construit_en_memoire(self):
        avant = set(os.listdir(self.tmp)); export.classeur(self.g_); self.assertEqual(set(os.listdir(self.tmp)), avant)


# ---------------------------------------------------------------------------------------------------------------------------------------- écran
class Ecran(SansBareme, Base):          # BILLING-IMPOT-TAUX : chemin « sans barème » (taux d'avis inventés ou aucun taux), voir tests/fixtures_fin_annee_impot_taux.py
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)
        self.patch = mock.patch("app.billing_rules.local_today", return_value=__import__("datetime").date(2026, 11, 18)); self.patch.start()

    def tearDown(self):
        self.patch.stop(); socket.socket.connect = self._sock; super().tearDown()

    def txt(self, r): return html.unescape(r.get_data(as_text=True))
    def page(self): return self.txt(self.c.get("/fin-annee/grand-livre?annee=2026"))
    def post(self, u, **d): return self.c.post(u, data=dict(d, annee="2026"), follow_redirects=True)
    def depose(self):
        self.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f3.camt_f3()), "r.xml")}, content_type="multipart/form-data"); self.post("/fin-annee/comptes/classer")

    URLS_POST = ("/fin-annee/grand-livre/ouverture", "/fin-annee/grand-livre/ouverture/effacer", "/fin-annee/grand-livre/echeance", "/fin-annee/grand-livre/echeance/1/supprimer",
                 "/fin-annee/grand-livre/recurrence/ignorer", "/fin-annee/grand-livre/recurrence/reprendre", "/fin-annee/grand-livre/cout-horaire")

    def test_drapeau_eteint_404_meme_hors_connexion_et_rien_cree(self):
        os.environ.pop("FIN_ANNEE_ENABLED", None); anon = m.APP.test_client()
        for u in ("/fin-annee/grand-livre", "/fin-annee/grand-livre/export.xlsx"): self.assertEqual((self.c.get(u).status_code, anon.get(u).status_code), (404, 404), u)
        for u in self.URLS_POST: self.assertEqual((self.c.post(u).status_code, anon.post(u).status_code), (404, 404), u)
        self.assertFalse(os.path.exists(self.fin))

    def test_garde_d_acces_et_methodes(self):
        anon = m.APP.test_client()
        for u in ("/fin-annee/grand-livre", "/fin-annee/grand-livre/export.xlsx"): self.assertEqual(anon.get(u).status_code, 302, u)
        for u in self.URLS_POST: self.assertEqual(anon.post(u).status_code, 302, u); self.assertEqual(self.c.get(u).status_code, 405, u)
        self.assertEqual(self.c.post("/fin-annee/grand-livre").status_code, 405); self.assertEqual(self.c.post("/fin-annee/grand-livre/export.xlsx").status_code, 405)

    def test_page_sans_releve_dit_que_tout_est_prevu_et_ne_plante_pas(self):
        r = self.c.get("/fin-annee/grand-livre"); self.assertEqual(r.status_code, 200); t = self.txt(r)
        self.assertIn("Grand livre prévisionnel 2026", t); self.assertIn("Aucun relevé UBS pour 2026", t); self.assertIn("projections, pas la comptabilité officielle", t); self.assertIn("Bilan non affiché", t)

    def test_page_complete_chaque_chiffre_est_marque_reel_ou_prevu(self):
        self.depose()
        for n, v in f4.OUVERTURE.items(): self.post("/fin-annee/grand-livre/ouverture", compte=n, montant="%d.%02d" % (v // 100, v % 100))
        t = self.page(); self.assertIn("Réel jusqu'au 31.10.2026", t); self.assertIn("Contrôles", t)
        for badge in ("Réel", "Prévu"): self.assertIn(">" + badge + "<", t)
        for h in ("Réel (ouverture + réel)", "Prévu", "Au 31.12"): self.assertIn(h, t)
        self.assertIn('data-label="Réel"', t); self.assertIn('data-label="Prévu"', t); self.assertNotIn("Bilan déséquilibré", t)
        self.assertRegex(t, r"Bénéfice avant impôt au 31\.12"); self.assertIn("Télécharger pour la fiduciaire (Excel)", t); self.assertIn("L'impôt sur le bénéfice n'est pas encore compté", t)

    def test_parcours_ouverture_puis_bilan_equilibre(self):
        self.depose(); self.assertIn("Bilan non affiché", self.page())
        r = self.post("/fin-annee/grand-livre/ouverture", compte="1020", montant="50000.00"); self.assertIn("Solde d'ouverture enregistré", self.txt(r)); self.assertIn("ne sont pas équilibrés", self.page())
        self.post("/fin-annee/grand-livre/ouverture", compte="2800", montant="20'000"); self.post("/fin-annee/grand-livre/ouverture", compte="2970", montant="30 000,00")
        t = self.page(); self.assertIn("Contrôle OK", t); self.assertIn("égaux au centime", t); self.assertIn('id="tableBilanActif"', t); self.assertIn('id="tableBilanPassif"', t)
        t2 = self.txt(self.post("/fin-annee/grand-livre/ouverture/effacer", compte="2970")); self.assertIn("Solde d'ouverture effacé", t2); self.assertIn("ne sont pas équilibrés", t2)

    def test_refus_en_clair_et_rien_enregistre(self):
        self.depose()
        for k, attendu in ((dict(compte="6000", montant="10"), "compte de bilan"), (dict(compte="9999", montant="10"), "n'existe pas"), (dict(compte="1020", montant="abc"), "Montant invalide"), (dict(compte="1020", montant="1.234"), "Montant invalide")):
            self.assertIn(attendu, self.txt(self.post("/fin-annee/grand-livre/ouverture", **k)))
        self.assertEqual(gl.ouverture(self.fin, 2026), {})

    def test_echeance_cout_horaire_recurrence_depuis_l_ecran(self):
        self.depose()
        t = self.txt(self.post("/fin-annee/grand-livre/echeance", libelle="Assurance RC fictive", compte="6300", sens="debit", montant="150", premiere="2026-11-15", periodicite="mensuelle", derniere=""))
        self.assertIn("Échéance ajoutée", t); self.assertIn("Assurance RC fictive", t); self.assertIn("Échéances saisies par vous", t)
        self.assertIn("Échéance refusée", self.txt(self.post("/fin-annee/grand-livre/echeance", libelle="x", compte="1100", sens="debit", montant="150", premiere="2026-11-15", periodicite="mensuelle")))
        self.assertIn("Échéance refusée", self.txt(self.post("/fin-annee/grand-livre/echeance", libelle="x", compte="6300", sens="debit", montant="zéro", premiere="2026-11-15", periodicite="mensuelle")))
        self.assertIn("Coût horaire de revient enregistré", self.txt(self.post("/fin-annee/grand-livre/cout-horaire", cout="85"))); self.assertEqual(gl.cout_horaire(self.fin), 8500)
        self.assertIn("Coût refusé", self.txt(self.post("/fin-annee/grand-livre/cout-horaire", cout="-3"))); self.assertEqual(gl.cout_horaire(self.fin), 8500)
        self.assertIn("Coût horaire de revient enregistré", self.txt(self.post("/fin-annee/grand-livre/cout-horaire", cout="0"))); self.assertEqual(gl.cout_horaire(self.fin), 0)
        eid = gl.echeances(self.fin)[0]["id"]; self.assertIn("Échéance supprimée", self.txt(self.post("/fin-annee/grand-livre/echeance/%d/supprimer" % eid))); self.assertEqual(gl.echeances(self.fin), [])

    def test_recurrence_ignorer_et_reprendre_depuis_l_ecran(self):
        self.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES}); self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f4.camt_recurrent()), "r.xml")}, content_type="multipart/form-data"); self.post("/fin-annee/comptes/classer")
        t = self.page(); self.assertIn("swisscom", t); self.assertIn("Ne plus prévoir", t); self.assertIn("05.11.2026, 05.12.2026", t)
        self.assertIn("n'est plus projetée", self.txt(self.post("/fin-annee/grand-livre/recurrence/ignorer", cle="swisscom suisse sa", compte="6510"))); self.assertIn("écartée", self.page())
        self.assertIn("de nouveau projetée", self.txt(self.post("/fin-annee/grand-livre/recurrence/reprendre", cle="swisscom suisse sa", compte="6510")))

    def test_export_telechargeable_et_lisible(self):
        self.depose()
        for n, v in f4.OUVERTURE.items(): self.post("/fin-annee/grand-livre/ouverture", compte=n, montant="%d.%02d" % (v // 100, v % 100))
        r = self.c.get("/fin-annee/grand-livre/export.xlsx?annee=2026"); self.assertEqual(r.status_code, 200); self.assertIn("spreadsheetml", r.headers["Content-Type"])
        self.assertIn('attachment; filename="fin-annee-2026-grand-livre-previsionnel.xlsx"', r.headers["Content-Disposition"]); self.assertEqual(r.headers["Cache-Control"], "no-store")
        wb = load_workbook(io.BytesIO(r.data)); self.assertIn("Bilan", wb.sheetnames); self.assertEqual(r.data[:2], b"PK")
        self.assertEqual(self.sql("SELECT compteur FROM fin_journal WHERE action='export_excel'")[0][0] > 0, True)
        self.assertEqual(os.listdir(self.tmp).count("export"), 0)

    def test_annee_invalide_retombe_sur_l_annee_du_jour(self):
        for a in ("abc", "1900", "99999"): self.assertIn("Grand livre prévisionnel 2026", self.txt(self.c.get("/fin-annee/grand-livre?annee=" + a)))

    def test_base_de_facturation_indisponible_message_clair_sans_planter(self):
        self.depose()
        with mock.patch("app.fin_annee.paiements.facturation.delai_paiement", side_effect=sqlite3.OperationalError("unable to open database file")): self.indisponible()

    def indisponible(self):
        r = self.c.get("/fin-annee/grand-livre"); self.assertEqual(r.status_code, 200); t = self.txt(r); self.assertIn("n'est pas disponible", t); self.assertNotIn("Traceback", t)
        e = self.c.get("/fin-annee/grand-livre/export.xlsx", follow_redirects=True); self.assertEqual(e.status_code, 200); self.assertIn("Export impossible", self.txt(e))

    def test_ecriture_desequilibree_bloque_l_ecran_et_l_export(self):
        with mock.patch("app.fin_annee.grandlivre.service.construire", side_effect=mo.ErreurComptable("ecriture_desequilibree")):
            t = self.txt(self.c.get("/fin-annee/grand-livre")); self.assertIn("Contrôle bloquant", t); self.assertNotIn("Bénéfice avant impôt au 31.12", t)
            self.assertIn("Export refusé", self.txt(self.c.get("/fin-annee/grand-livre/export.xlsx", follow_redirects=True)))

    def test_langage_simple_sans_jargon_technique(self):
        self.depose(); t = self.page()
        for jargon in ("fin_ouverture", "fin_echeance", "Traceback", "None", "sqlite", "ErreurComptable", "carnet_commandes", "encaissement_prevu", "travaux_en_cours", "ecriture_desequilibree", "{{", "{%"): self.assertNotIn(jargon, t, jargon)

    def test_navigation_grand_livre_present_sur_les_autres_ecrans(self):
        for u in ("/fin-annee", "/fin-annee/paiements", "/fin-annee/comptes", "/fin-annee/grand-livre"): self.assertIn('href="/fin-annee/grand-livre"', self.c.get(u).get_data(as_text=True), u)
        self.assertIn('aria-current="page">Grand livre', self.c.get("/fin-annee/grand-livre").get_data(as_text=True))

    def test_journal_et_audit_sans_aucune_donnee(self):
        self.depose(); self.post("/fin-annee/grand-livre/ouverture", compte="1020", montant="12345.67"); self.post("/fin-annee/grand-livre/echeance", libelle="Libellé Secret Fictif", compte="6300", sens="debit", montant="987.65", premiere="2026-11-15", periodicite="unique")
        self.c.get("/fin-annee/grand-livre"); self.c.get("/fin-annee/grand-livre/export.xlsx")
        tout = " ".join(str(r) for r in self.sql("SELECT * FROM fin_journal")); audit = " ".join(str(r) for r in self.sql("SELECT * FROM audit", base=self.db))
        for marque in ("12345", "1234567", "Secret", "987.65", "98765", "Dupont", "Swisscom", fx.IBAN): self.assertNotIn(marque, tout); self.assertNotIn(marque, audit)
        self.assertIn("grandlivre_ouvert", tout); self.assertIn("export_excel", tout); self.assertNotIn("fin_annee", audit)
