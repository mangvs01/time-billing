"""BILL-RC54-GL — le grand livre 2025 de la fiduciaire sous la forme « Extrait de compte » (colonne Contre-partie, soldes D/C, reports, totaux) et le bilan
« 9999 Libellé 99'999.99 D|C » : lecture, contrôles, soldes d'ouverture 2026, classement appris par tiers depuis les CONTRE-PARTIES des écritures bancaires
(compte le plus fréquent, appliqué d'office, visible dans « Tiers et règles »), incohérences ; corrections ESTV -> 2200 (TVA due) et IJM -> 5740.
PDF ENTIÈREMENT INVENTÉS (tests/fixtures_fin_annee_rc54_gl.py ; structure relevée par le superviseur, aucune valeur réelle), bases jetables.
Run:  python -m unittest tests.test_fin_annee_rc54_gl"""
import html, json, os, re, socket, sqlite3, unittest

from tests.test_fin_annee_rc54_classement import Base, m, AUJ
from app.fin_annee.comptabilite import categorisation as cat, service as cs
from app.fin_annee.grandlivre import service as gl
from app.fin_annee.importation import tiers as tierslib
try:
    from app.fin_annee.anterieur import comptes_annuels as calib, document, grand_livre as gllib, service as ant
    from app.fin_annee.comptabilite import classement as cl
except ImportError:            # code antérieur (preuve d'échec) : chaque test échoue alors séparément
    calib = document = gllib = ant = cl = None
from tests import fixtures_fin_annee_rc54 as f, fixtures_fin_annee_rc54_gl as g


def lire_gl(octets):
    return gllib.lire_grand_livre(document.lire_pdf(octets))


def lire_ca(octets):
    return calib.lire_comptes_annuels(document.lire_pdf(octets))


# ---------------------------------------------------------------------------------------------------------------------------------------- 1. grand livre « Extrait de compte »
class GrandLivreExtrait(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gl = lire_gl(g.pdf_grand_livre()) if gllib else None

    def test_forme_reconnue_tous_les_comptes_et_toutes_les_ecritures(self):
        x = self.gl
        self.assertEqual(x.forme, "extrait"); self.assertEqual(list(x.comptes), [k for k, _ in g.COMPTES])
        self.assertEqual(x.comptes["1300"].ecritures, []); self.assertEqual(x.comptes["1020"].libelle, "BANQUE")
        self.assertEqual(sum(len(k.ecritures) for k in x.comptes.values()), 2 * len(g.transactions())); self.assertEqual(x.non_comprises, [])
        self.assertEqual((x.date_debut, x.date_fin), ("2025-01-01", "2025-12-31")); self.assertEqual(x.total_debit, x.total_credit)
        self.assertEqual(x.lignes_report, 1); self.assertEqual(x.lignes_pied, 13); self.assertEqual(x.comptes["1020"].pages, [1, 2])

    def test_chaque_ecriture_bancaire_date_piece_libelle_recolle_contrepartie_et_sens(self):
        b = self.gl.comptes["1020"]; attendu = [t for t in g.transactions() if "1020" in (t[3], t[4])]
        self.assertEqual(len(b.ecritures), len(attendu))
        for e, (date, piece, lib, deb, cre, mt, suite) in zip(b.ecritures, attendu):
            self.assertEqual(e.date, date.isoformat()); self.assertEqual(e.cp, cre if deb == "1020" else deb)
            self.assertEqual((e.debit, e.credit), (mt, None) if deb == "1020" else (None, mt))
            self.assertEqual(e.libelle, [lib] + ([suite] if suite else [])); self.assertTrue(re.fullmatch(r"U CHF - %sA" % e.ref, e.piece), e.piece)

    def test_totaux_controles_et_soldes_finaux_justes(self):
        fin = g.soldes_finaux(); self.assertEqual(len(self.gl.comptes), 12)
        for k in self.gl.comptes.values():
            self.assertEqual(gllib.controle_compte(k), {"ok": True, "ecarts": []}, k.numero)
            self.assertEqual(k.solde_calcule, fin.get(k.numero, 0), k.numero)
            if k.ecritures: self.assertEqual(len(k.totaux), 1)

    def test_solde_d_ouverture_non_imprime_deduit_et_signale(self):
        b, d = self.gl.comptes["1020"], self.gl.comptes["1100"]
        self.assertEqual((b.ouverture, d.ouverture), (g.OUVERTURES["1020"], g.OUVERTURES["1100"])); self.assertEqual(self.gl.comptes["6000"].ouverture, None)
        self.assertIn("ouverture_deduite", [a[0] for a in b.anomalies]); self.assertNotIn("ouverture_deduite", [a[0] for a in self.gl.comptes["6000"].anomalies])

    def test_solde_a_nouveau_imprime_lu(self):
        pages = g.pages_grand_livre(); p = [x for x in pages if x[2][0][1] == "1100"][0]   # page du compte 1100 : ligne « Solde à nouveau » après les colonnes
        p.insert(4, [(g.L, "Solde à nouveau", "g")] + g._solde(g.OUVERTURES["1100"]))
        d = lire_gl(g.f53.pdf_courier(pages)).comptes["1100"]
        self.assertTrue(d.ouverture_vue); self.assertEqual(d.ouverture, g.OUVERTURES["1100"]); self.assertNotIn("ouverture_deduite", [a[0] for a in d.anomalies])
        self.assertTrue(gllib.controle_compte(d)["ok"])

    def test_ligne_de_total_fausse_signalee_jamais_corrigee(self):
        x = lire_gl(g.pdf_grand_livre(total_faux={"6000": 100}))
        r = gllib.controle_compte(x.comptes["6000"]); self.assertFalse(r["ok"]); self.assertEqual(r["ecarts"][0][0], "total_des_mouvements_different")
        self.assertEqual(x.comptes["6000"].solde_calcule, g.soldes_finaux()["6000"]); self.assertEqual(gllib.diagnostic(x)["comptes_en_ecart"], 1)

    def test_report_sans_en_tete_repete_et_report_faux_signale(self):
        x = lire_gl(g.pdf_grand_livre(entete_repete=False))
        self.assertEqual(len(x.comptes["1020"].ecritures), len(self.gl.comptes["1020"].ecritures)); self.assertEqual(x.comptes["1020"].anomalies[1:], [])
        y = lire_gl(g.pdf_grand_livre(report_faux=500)); self.assertEqual(y.reports_differents, 1)
        self.assertIn("report_different", [a[0] for a in y.comptes["1020"].anomalies]); self.assertTrue(gllib.controle_compte(y.comptes["1020"])["ok"])

    def test_diagnostic_comptages_seulement(self):
        d = gllib.diagnostic(self.gl)
        self.assertEqual((d["forme"], d["comptes"], d["ecritures"], d["comptes_en_ecart"], d["lignes_non_comprises"]), ("extrait", 12, 104, 0, 0))
        self.assertEqual(d["ecritures_avec_contrepartie"], 104); self.assertTrue(d["debit_egal_credit"])
        texte = json.dumps(d, ensure_ascii=False)
        for marque in ("Gérance", "Telecom", "BANQUE", "1020", "6000", "2400.00"): self.assertNotIn(marque, texte)

    def test_forme_d_origine_inchangee(self):
        x = lire_gl(f.pdf_grand_livre()); self.assertFalse(gllib.est_extrait(document.lire_pdf(f.pdf_grand_livre())))
        self.assertEqual(getattr(x, "forme", "compte"), "compte"); self.assertEqual(len(x.comptes), 8)
        self.assertTrue(all(gllib.controle_compte(k)["ok"] for k in x.comptes.values()))


class TiersDuLibelle(unittest.TestCase):
    def test_trois_formes(self):
        t = ant.tiers_libelle_gl
        self.assertEqual(t("Gérance Fictive SA/ Loyer bureaux 01.2025"), ("Gérance Fictive SA", False))
        self.assertEqual(t("Telecom Exemple AG - Abonnement 01.2025"), ("Telecom Exemple AG", False))
        self.assertEqual(t("FICTIVA/ F : 2025-3 - Client Alpha SA"), ("Client Alpha SA", True))
        self.assertEqual(t("FICTIVA/ F : 2025-12 - Client Beta Sàrl - 12A"), ("Client Beta Sàrl", True))
        self.assertEqual(t("Frais de tenue de compte 2025"), (None, False)); self.assertEqual(t("99/ 12"), (None, False))
        self.assertEqual(ant.tiers_gl("FICTIVA/ F : 2025-3 - Client Alpha SA"), tierslib.cle("Client Alpha SA"))
        self.assertEqual(ant.tiers_gl("Swisscom abonnement octobre"), "swisscom abonnement")          # aucune forme : les mots du libellé (lecture d'origine)


# ---------------------------------------------------------------------------------------------------------------------------------------- 2. bilan « 9999 Libellé 99'999.99 D|C »
class BilanDC(unittest.TestCase):
    def test_comptes_totaux_sous_totaux_resultat_et_date(self):
        ca = lire_ca(g.pdf_bilan())
        self.assertTrue(ca.forme_dc); self.assertEqual(ca.date_cloture, "2025-12-31"); self.assertEqual(ca.non_comprises, []); self.assertEqual(ca.sous_totaux, 9)
        self.assertEqual({l.numero: l.montant for l in ca.de("bilan", nature="compte")},
                         {"1020": 5234560, "1100": 825000, "1300": 45000, "2270": 312040, "2300": 250000, "2800": 4800000})
        self.assertEqual(calib.totaux(ca), (g.total_actif(), g.total_passif())); self.assertEqual(calib.resultat_du_bilan(ca), 742520)
        self.assertEqual(calib.controle_bilan(ca), ("ok", 0)); self.assertEqual({l.cote for l in ca.de("bilan", nature="compte")}, {"actif", "passif"})

    def test_ecart_signale_et_perte_lue_au_debit(self):
        self.assertEqual(calib.controle_bilan(lire_ca(g.pdf_bilan(ecart_total=1000))), ("ecart", 1000))
        ca = lire_ca(g.pdf_bilan(resultat=-100000, ecart_total=-842520))                    # perte 1'000.00 D : actif = passif − perte
        self.assertEqual(calib.resultat_du_bilan(ca), -100000); self.assertEqual(calib.controle_bilan(ca), ("ok", 0))

    def test_forme_d_origine_inchangee(self):
        ca = lire_ca(f.pdf_comptes_annuels()); self.assertFalse(ca.forme_dc); self.assertEqual(calib.controle_bilan(ca), ("ok", 0))


class BilanDCDepot(Base):
    def test_depot_controle_et_soldes_d_ouverture_2026(self):
        r = ant.deposer(self.fin, g.pdf_bilan())
        self.assertEqual((r["ok"], r["genre"], r["annee"], r["controle"], r["ecart"]), (True, "comptes_annuels", 2025, "ok", 0))
        self.assertEqual(ant.reprendre(self.fin, r["document_id"], {}), "ok")
        o = gl.construire(self.fin, self.db, 2026, AUJ)["ouverture"]
        self.assertEqual({k: v for k, v in o.items() if v}, {"1020": 5234560, "1100": 825000, "1300": 45000, "2270": 312040, "2300": 250000, "2800": 4800000,
                                                             "2970": 742520})                    # sens naturel : actif au débit, passif au crédit
        actif = sum(v for k, v in o.items() if k[0] == "1"); passif = sum(v for k, v in o.items() if k[0] == "2")
        self.assertEqual(actif, passif)                                                      # bilan d'ouverture 2026 équilibré (résultat 2025 au bénéfice reporté)

    def test_depot_d_un_bilan_faux(self):
        r = ant.deposer(self.fin, g.pdf_bilan(ecart_total=1000)); self.assertEqual((r["controle"], r["ecart"]), ("ecart", 1000))


# ---------------------------------------------------------------------------------------------------------------------------------------- 3. classement appris des contre-parties
def _ops_2026(mois=1):
    d = lambda j: f.dt.date(2026, mois, j)                                                  # noqa: E731
    return [
        (d(3), f._desc("Gérance Fictive SA", "Rue Inventée 1; 1201 Genève; Suisse", "Ordre e-banking", "Loyer bureaux %02d.2026" % mois, f.iban(21)), -240000, None),
        (d(10), f._desc("Telecom Exemple AG", "Rue 2; 3000 Bern; Suisse", "Ordre e-banking", "Abonnement %02d.2026" % mois, f.iban(22)), -8990, None),
        (d(12), f._desc("Client Alpha SA", "Rue 3; 1204 Genève; Suisse", "Crédit", "Facture 2026-%d" % mois, f.iban(23)), 1250000, None),
        (d(13), f._desc("Client Beta Sàrl", "Rue 4; 1000 Lausanne; Suisse", "Crédit", "Facture 2026-%d" % (mois + 20), f.iban(24)), 300000, None),
        (d(11), f._desc("Swissfictel (Schweiz) AG", "Rue 9; 3050 Bern; Suisse", "Ordre e-banking", "Mobile %02d.2026" % mois, f.iban(30)), -4500, None),
        (d(18), f._desc("Papeterie Delta", "Rue 5; 1700 Fribourg; Suisse", "Ordre e-banking", "fournitures", f.iban(25)), -5000, None),
        (d(20), f._desc("Assurance Fictive Maladie", "Rue 6; 1003 Lausanne; Suisse", "Ordre e-banking", "Prime 2026", f.iban(26)), -148000, None),
        (d(22), f._desc("Nouveau Tiers Inconnu Sàrl", "Rue 7; 1205 Genève; Suisse", "Ordre e-banking", "Facture 1", f.iban(27)), -10000, None),
        (d(25), f._desc("Jean Fictif", "Chemin 8; 1227 Carouge; Suisse", "Ordre e-banking", "Salaire %02d.2026" % mois, f.iban(28)), -580000, None),
        (d(28), f._desc("ESTV", "Schwarztorstrasse 50; 3003 Bern; Suisse", "Ordre e-banking", "Zahlung 2026-0042", f.iban(29)), -150000, None),
    ]


class ClassementGrandLivre(Base):
    ATTENDU = {("Gérance Fictive SA", "debit"): "6000", ("Telecom Exemple AG", "debit"): "6510", ("Client Alpha SA", "credit"): "1100",
               ("Client Beta Sàrl", "credit"): "1100", ("Assurance Fictive Maladie", "debit"): "5740", ("Jean Fictif", "debit"): "5000", ("ESTV", "debit"): "2200",
               ("Swissfictel (Schweiz) AG", "debit"): "6510"}

    def regles_gl(self):
        return {(x["nom"], x["sens"]): x["compte"] for x in cl.regles_tiers(self.fin) if x["source"] == "grand_livre"}

    def test_grand_livre_puis_releve_2026_classe_d_office(self):
        r = ant.deposer(self.fin, g.pdf_grand_livre())
        self.assertEqual((r["ok"], r["genre"], r["annee"], r["controle"], r["nb_non_comprises"]), (True, "grand_livre", 2025, "ok", 0)); self.assertEqual(r["regles"], 0)
        self.importe(f.csv_ubs(1, ops=_ops_2026(1))); n = cs.appliquer_tiers(self.fin)
        self.assertEqual(self.regles_gl(), self.ATTENDU); self.assertEqual(n, 8)
        for (nom, _), compte in self.ATTENDU.items():
            self.assertEqual(self.etat(self.mid(nom, 1))[:2], (compte, "regle"), nom)
        self.assertIsNone(self.etat(self.mid("Papeterie Delta", 1))); self.assertIsNone(self.etat(self.mid("Nouveau Tiers Inconnu Sàrl", 1)))
        # mois suivant : les mêmes tiers sont classés seuls, sans nouvelle règle
        self.importe(f.csv_ubs(2, ops=_ops_2026(2))); self.assertEqual(cs.appliquer_tiers(self.fin), 8); self.assertEqual(len(self.regles_gl()), 8)

    def test_compte_le_plus_frequent_avec_nombre_et_incoherences(self):
        ant.deposer(self.fin, g.pdf_grand_livre()); self.importe(f.csv_ubs(1, ops=_ops_2026(1))); cs.appliquer_tiers(self.fin)
        inc = {i["tiers"]: i for i in ant.incoherences(self.fin)}
        self.assertEqual(sorted(inc), ["papeterie delta", "telecom exemple"])
        self.assertEqual((inc["telecom exemple"]["nombres"], inc["telecom exemple"]["retenu"]), ({2025: {"6510": 11, "6570": 1}}, "6510"))
        self.assertEqual((inc["papeterie delta"]["nombres"], inc["papeterie delta"]["retenu"]), ({2025: {"6500": 1, "6570": 1}}, None))
        ap = ant.appuis(self.fin); cle = tierslib.cle("Telecom Exemple AG")
        self.assertEqual(ap[(cle, "debit")], dict(annee=2025, compte="6510", n=11, total=12))
        self.assertEqual(ap[(tierslib.cle("Gérance Fictive SA"), "debit")], dict(annee=2025, compte="6000", n=12, total=12))
        self.assertEqual(ap[(tierslib.cle("Swissfictel (Schweiz) AG"), "debit")], dict(annee=2025, compte="6510", n=2, total=2))       # nom court au grand livre

    def test_encaissement_passe_en_ventes_par_la_fiduciaire_va_aux_debiteurs(self):
        ant.deposer(self.fin, g.pdf_grand_livre())
        rows = self.sql("SELECT compte, contrepartie, tiers FROM fin_anterieur_ecriture WHERE compte='1020' AND tiers='client alpha'"); self.assertEqual(len(rows), 4)
        self.assertEqual({r[1] for r in rows}, {"3400"})
        self.importe(f.csv_ubs(1, ops=_ops_2026(1))); cs.appliquer_tiers(self.fin)
        self.assertEqual(self.etat(self.mid("Client Alpha SA", 1))[0], "1100"); self.assertNotIn("3400", {v for v in self.regles_gl().values()})

    def test_grand_livre_depose_apres_le_releve_classe_ce_qui_n_est_que_propose_jamais_l_humain(self):
        self.importe(f.csv_ubs(1, ops=_ops_2026(1))); cs.classer(self.fin)
        self.assertEqual(self.etat(self.mid("ESTV", 1))[3], "a_valider")                     # règle de base : ESTV seul -> 2200 proposé
        self.assertEqual(cs.valider(self.fin, self.mid("Gérance Fictive SA", 1), "6100"), "ok")
        r = ant.deposer(self.fin, g.pdf_grand_livre()); self.assertGreaterEqual(r["regles"], 5); self.assertGreaterEqual(r["classes"], 1)
        self.assertEqual(self.etat(self.mid("ESTV", 1))[:2], ("2200", "regle"))
        self.assertEqual(self.etat(self.mid("Gérance Fictive SA", 1))[0], "6100"); self.assertNotIn(("Gérance Fictive SA", "debit"), self.regles_gl())

    def test_les_regles_reprises_se_desactivent_et_le_journal_reste_sans_contenu(self):
        ant.deposer(self.fin, g.pdf_grand_livre()); self.importe(f.csv_ubs(1, ops=_ops_2026(1))); cs.appliquer_tiers(self.fin)
        rid = [x["id"] for x in cl.regles_tiers(self.fin) if x["nom"] == "Telecom Exemple AG"][0]
        self.assertIsNotNone(cl.desactiver_regle_tiers(self.fin, rid))
        e = self.etat(self.mid("Telecom Exemple AG", 1)); self.assertTrue(e is None or not (e[2] or "").startswith("tiers-"), e)
        texte = repr(self.sql("SELECT * FROM fin_journal"))
        for marque in ("Gérance", "Telecom", "Alpha", "6510", "ESTV"): self.assertNotIn(marque, texte)


class EcranTiersEtRegles(Base):
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        os.environ["FIN_ANNEE_DB_PATH"] = self.fin
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self):
        socket.socket.connect = self._sock; super().tearDown()

    def test_source_grand_livre_2025_avec_le_nombre_d_ecritures_et_incoherences(self):
        import io
        r = self.c.post("/fin-annee/exercices-precedents/deposer", data={"document": (io.BytesIO(g.pdf_grand_livre()), "gl.pdf")}, content_type="multipart/form-data",
                        follow_redirects=True)
        h = html.unescape(r.get_data(as_text=True)); self.assertIn("Grand livre 2025 lus", h); self.assertIn("contrôle OK", h)
        self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(f.csv_ubs(1, ops=_ops_2026(1))), "janv.csv")}, content_type="multipart/form-data")
        h = html.unescape(self.c.get("/fin-annee/tiers").get_data(as_text=True))
        self.assertIn("repris du grand livre 2025 de la fiduciaire", h); self.assertIn("11 écritures sur 12 dans ce compte", h)
        self.assertIn("6510 (11), 6570 (1)", h); self.assertIn("règle reprise : 6510", h); self.assertIn("aucune règle reprise", h)


class OutilEssai(unittest.TestCase):
    def test_comptages_sans_aucune_valeur(self):
        from outils import essai_anterieur as essai
        r = essai.essayer(g.pdf_grand_livre()); a = r["apprentissage"]
        self.assertEqual((r["genre"], r["lecture"]["comptes"], r["lecture"]["lignes_non_comprises"]), ("grand_livre", 12, 0))
        self.assertEqual((a["ecritures_bancaires"], a["tiers_distincts"], a["tiers_un_seul_compte"], a["tiers_compte_majoritaire"], a["tiers_sans_regle_egalite"]), (51, 10, 8, 1, 1))
        b = essai.essayer(g.pdf_bilan()); self.assertEqual((b["genre"], b["controle_bilan"], b["forme_d_c"]), ("comptes_annuels", "ok", True))
        texte = json.dumps([r, b], ensure_ascii=False)
        for marque in ("Gérance", "Telecom", "Client", "BANQUE", "Banque", "1020", "6000", "2400", "5234", "2025-"): self.assertNotIn(marque, texte)


# ---------------------------------------------------------------------------------------------------------------------------------------- 4. ESTV / AFC et IJM
class TVAEtIJM(Base):
    def regle(self, libelle, montant=-10000):
        c = sqlite3.connect(self.fin); c.row_factory = sqlite3.Row
        try: ens = cs._ensemble(c)
        finally: c.close()
        t = tierslib.pour_mouvement(libelle, None)
        r = cat.appliquer_regles(ens, cs.Mvt("1", libelle, None, None, montant, tiers_iban=t.iban, tiers_cle=t.cle)); return (r.categorie, r.a_confirmer) if r else None

    def test_estv_tva_classee_d_office_en_2200(self):
        for lib in ("ESTV Eidg. Steuerverwaltung;Schwarztorstrasse 50; 3003 Bern Ordre e-banking Raison du paiement: MWST Abrechnung 3. Quartal 2026",
                    "Eidgenössische Steuerverwaltung ESTV;3003 Bern Ordre e-banking Raison du paiement: Abrechnung 2026/3",
                    "Administration fédérale des contributions;3003 Berne Ordre e-banking Raison du paiement: décompte TVA 3e trimestre",
                    "AFC Division principale de la TVA;3003 Berne Ordre e-banking Raison du paiement: TVA 2026 T3",
                    "ESTV;3003 Bern Ordre e-banking Raison du paiement: Décompte TVA 2026-3"):
            self.assertEqual(self.regle(lib), ("2200", False), lib)

    def test_estv_sans_autre_indice_2200_propose_impot_anticipe_seulement_s_il_est_ecrit(self):
        self.assertEqual(self.regle("ESTV;Schwarztorstrasse 50; 3003 Bern Ordre e-banking Raison du paiement: Zahlung 2026-0042"), ("2200", True))
        self.assertEqual(self.regle("ESTV Eidg. Steuerverwaltung;Eigerstrasse 65; 3003 Bern Ordre e-banking Raison du paiement: Verrechnungssteuer"), ("2206", True))
        self.assertEqual(self.regle("ESTV;3003 Bern Ordre e-banking Raison du paiement: Abrechnung Verrechnungssteuer Dividende 2025"), ("2206", True))
        self.assertEqual(self.regle("Administration fédérale des contributions;3003 Berne Ordre e-banking Raison du paiement: impôt anticipé dividende 2025"), ("2206", True))
        self.assertEqual(self.regle("AFC Genève;Rue du Stand 26; 1204 Genève Ordre e-banking Raison du paiement: ICC acompte 2026"), ("2208", True))     # AFC cantonale

    def test_ijm_en_5740_laa_en_5730(self):
        for lib in ("Groupe Mutuel Entreprise;Rue 1; 1920 Martigny Ordre e-banking Raison du paiement: IJM 2026", "Assura Fictive;Rue 2 Ordre e-banking Raison du paiement: Krankentaggeld 2026",
                    "Assureur Fictif SA;Rue 3 Ordre e-banking Raison du paiement: perte de gain maladie collective", "Caisse Fictive;Rue 4 Ordre e-banking Raison du paiement: indemnités journalières maladie"):
            self.assertEqual(self.regle(lib), ("5740", False), lib)
        for lib in ("SUVA;Fluhmattstrasse 1; 6002 Luzern Ordre e-banking Raison du paiement: Prime LAA 2026", "Assureur Fictif SA;Rue 3 Ordre e-banking Raison du paiement: UVG Prämie 2026",
                    "Assureur Fictif SA;Rue 3 Ordre e-banking Raison du paiement: assurance-accidents 2026"):
            self.assertEqual(self.regle(lib), ("5730", False), lib)
        self.assertEqual(self.sql("SELECT libelle, utilise FROM fin_compte WHERE numero='5740'"), [("Assurance indemnités journalières maladie (IJM)", 1)])

    def test_base_existante_2200_devient_utilise_sauf_compte_modifie(self):
        self.sql_exec("UPDATE fin_compte SET utilise=0, note='Société non assujettie à la TVA (réponse du propriétaire, 18/11/2026) : x' WHERE numero IN ('2200','1170')")
        cs.initialiser(self.fin)
        notes = {k["numero"]: k["note"] for k in cs.plan.lire_plan_pme()["comptes"]}
        self.assertEqual(self.sql("SELECT numero, utilise, note FROM fin_compte WHERE numero IN ('1170','2200') ORDER BY numero"), [("1170", 0, notes["1170"]), ("2200", 1, notes["2200"])])
        self.sql_exec("UPDATE fin_compte SET utilise=0, origine='fiduciaire', note='non assujettie (fiduciaire)' WHERE numero='2200'"); cs.initialiser(self.fin)
        self.assertEqual(self.sql("SELECT utilise FROM fin_compte WHERE numero='2200'"), [(0,)])

    def sql_exec(self, q):
        c = sqlite3.connect(self.fin)
        try: c.execute(q); c.commit()
        finally: c.close()


if __name__ == "__main__":
    unittest.main()
