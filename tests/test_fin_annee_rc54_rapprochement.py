"""BILL-RC54-RAPPROCHEMENT — dans la Relecture, un tiers absent du grand livre qui partage au moins un mot SIGNIFICATIF avec un tiers du grand livre reçoit une
PROPOSITION « peut-être le même tiers » (jamais appliquée d'office) ; « C'est le même tiers » (lot annulable) relie le tiers et classe la ligne comme la fiduciaire ;
« Pas le même » écarte le couple (mémorisé, sans nom, « Proposer à nouveau »). Grand livre et relevés ENTIÈREMENT INVENTÉS (fixtures rc54 / rc54-GL / relecture),
bases jetables.
Run:  python -m unittest tests.test_fin_annee_rc54_rapprochement"""
import html, json, os, re, socket, unittest

from tests.test_fin_annee_rc54_classement import m
from tests.test_fin_annee_rc54_gl import _ops_2026
from tests.test_fin_annee_rc54_relecture import _Relecture
from app.fin_annee.comptabilite import service as cs
try:
    from app.fin_annee.anterieur import relecture as rl
    from app.fin_annee.comptabilite import apprentissage as appr
    rl.meme_tiers                                                                       # noqa: B018 — code antérieur (preuve d'échec) : chaque test échoue alors séparément
except (ImportError, AttributeError):
    rl = appr = None
from tests import fixtures_fin_annee_rc54 as f

# Tiers inventés de janvier 2026, absents du grand livre 2025 inventé (qui connaît « Telecom Exemple AG » 6510 ×11/12, « Gérance Fictive SA » 6000 ×12,
# « Assurance Fictive Maladie » 5740 ×1, « Banque Fictive » encaissements, « Client Alpha SA » encaissements, « Assureur Fictif » encaissements…)
EXEMPLE, BANQUE, CLIENT, ASSUREUR, MALADIE, CONSEIL = ("Exemple Mobile AG", "Banque Lointaine", "Client Omega Sàrl", "Assureur Lointain", "Maladie Fictive Conseil",
                                                      "Fictive Conseil")


def ops(mois=1):
    d = lambda j: f.dt.date(2026, mois, j)                                                  # noqa: E731
    return _ops_2026(mois) + [
        (d(5), f._desc(EXEMPLE, "Rue 40; 1201 Genève; Suisse", "Ordre e-banking", "Abonnement %02d.2026" % mois, f.iban(41)), -6000, None),      # « exemple » en commun
        (d(6), f._desc(BANQUE, "Rue 41; 1201 Genève; Suisse", "Crédit", "Intérêts", f.iban(42)), 500, None),                                     # « banque » : mot bancaire
        (d(7), f._desc(CLIENT, "Rue 42; 1201 Genève; Suisse", "Crédit", "Facture 2026-77", f.iban(43)), 100000, None),                          # « client » : mot générique
        (d(8), f._desc(ASSUREUR, "Rue 43; 1201 Genève; Suisse", "Ordre e-banking", "Prime", f.iban(44)), -2000, None),                           # autre sens qu'au grand livre
        (d(9), f._desc(MALADIE, "Rue 44; 1201 Genève; Suisse", "Ordre e-banking", "Conseil", f.iban(45)), -3000, None),                          # 2 mots communs / 1 mot commun
        (d(19), f._desc(CONSEIL, "Rue 45; 1201 Genève; Suisse", "Ordre e-banking", "Conseil", f.iban(46)), -3500, None)]                         # 1 mot, deux candidats


class _Base(_Relecture):
    def preparer(self):
        self.deposer(); self.importe(f.csv_ubs(1, ops=ops(1))); cs.appliquer_tiers(self.fin); cs.classer(self.fin)

    def regles(self):
        return self.sql("SELECT genre, cle, sens, compte, source, active FROM fin_regle_tiers ORDER BY id")


# ---------------------------------------------------------------------------------------------------------------------------------------- 1. mots significatifs
class MotsSignificatifs(unittest.TestCase):
    def test_mots_vides_bancaires_juridiques_et_courts_ne_comptent_pas(self):
        self.assertEqual(rl.mots_significatifs("telecom exemple"), {"telecom", "exemple"})
        self.assertEqual(rl.mots_significatifs("banque fictive"), {"fictive"})
        self.assertEqual(rl.mots_significatifs("client alpha"), {"alpha"})
        self.assertEqual(rl.mots_significatifs("sa ag gmbh sarl ltd bank banque paiement virement ordre carte twint ebanking"), frozenset())
        self.assertEqual(rl.mots_significatifs("abc gaz facture novembre salaire"), frozenset())        # moins de 4 lettres ; mots vides du grand livre
        self.assertEqual(rl.mots_significatifs(None), frozenset())
        for mot in ("sa", "ag", "gmbh", "sarl", "ltd", "bank", "paiement", "virement", "ordre", "carte", "twint", "ebanking"): self.assertIn(mot, rl.MOTS_COMMUNS)
        self.assertLessEqual(len(rl.MOTS_COMMUNS), 40)                                                 # liste courte

    def test_cle_d_un_couple_ecarte_sans_nom_et_acceptee_par_les_reglages(self):
        k = rl._cle_refus("exemple mobile", "debit", "telecom exemple")
        self.assertRegex(k, r"^[a-z_]{1,40}$"); self.assertNotIn("exemple", k)
        self.assertNotEqual(k, rl._cle_refus("exemple mobile", "credit", "telecom exemple"))


# ---------------------------------------------------------------------------------------------------------------------------------------- 2. propositions
class Propositions(_Base):
    def test_mot_commun_propose_jamais_d_office_mot_bancaire_ou_autre_sens_rien(self):
        self.preparer()
        mid = self.mid(EXEMPLE, 1); self.assertEqual(cs.valider(self.fin, mid, "6570"), "ok")        # le propriétaire a choisi 6570 ; la fiduciaire range « Telecom Exemple » en 6510
        regles, etat = self.regles(), self.etat(mid)
        d = rl.relecture(self.fin, 2026, "tous"); L = {l["tiers"]: l for l in d["lignes"]}
        p = L[EXEMPLE]["proposition"]
        self.assertEqual(L[EXEMPLE]["etat"], "nouveau"); self.assertIsNone(L[EXEMPLE]["fid"])
        self.assertEqual((p["cle"], p["nom"], p["communs"]), ("telecom exemple", "Telecom Exemple AG", ["exemple"]))
        self.assertEqual({k: p["fid"][k] for k in ("annee", "compte", "n", "total")}, dict(annee=2025, compte="6510", n=11, total=12))
        for nom in (BANQUE, CLIENT, ASSUREUR): self.assertIsNone(L[nom]["proposition"], nom)         # seul mot commun bancaire / générique, ou autre sens
        self.assertEqual(L[MALADIE]["proposition"]["cle"], "assurance fictive maladie")              # le plus de mots communs (2) avant le plus d'écritures
        self.assertEqual(L[CONSEIL]["proposition"]["cle"], "gerance fictive")                       # 1 mot chacun : le plus d'écritures (12 contre 1)
        self.assertIsNone(L["Jean Fictif"]["proposition"]); self.assertIsNone(L["Gérance Fictive SA"]["proposition"])     # tiers connus : jamais de proposition
        self.assertEqual((d["rapprochements"], d["rapprochements_tiers"]), (3, 3))
        self.assertEqual({l["tiers"] for l in rl.relecture(self.fin, 2026, "rapprochements")["lignes"]}, {EXEMPLE, MALADIE, CONSEIL})
        self.assertEqual((self.regles(), self.etat(mid)), (regles, etat))                            # rien n'a changé tout seul

    def test_sans_grand_livre_aucune_proposition(self):
        self.importe(f.csv_ubs(1, ops=ops(1))); cs.classer(self.fin)
        d = rl.relecture(self.fin, 2026, "tous")
        self.assertEqual(d["rapprochements"], 0); self.assertTrue(all(l["proposition"] is None for l in d["lignes"]))


# ---------------------------------------------------------------------------------------------------------------------------------------- 3. « C'est le même tiers »
class MemeTiers(_Base):
    def test_c_est_le_meme_classe_comme_la_fiduciaire_le_mois_suivant_suit_puis_annulation(self):
        self.preparer()
        mid = self.mid(EXEMPLE, 1); cs.valider(self.fin, mid, "6570"); regles = self.regles()
        self.assertEqual(rl.meme_tiers(self.fin, mid, "gerance fictive")["code"], "sans_proposition")     # pas la proposition affichée : rien
        self.assertEqual(self.regles(), regles)
        r = rl.meme_tiers(self.fin, mid, "telecom exemple")
        self.assertEqual((r["code"], r["compte"], r["classe"]), ("ok", "6510", True))
        self.assertEqual(self.etat(mid), ("6510", "humain", None, "validee"))
        self.assertIn(("nom", "exemple mobile", "debit", "6510", "grand_livre", 1), self.regles())         # le lien : règle « reprise du grand livre »
        self.assertEqual(self.sql("SELECT compte FROM fin_regle_tiers WHERE source='appris' AND genre='nom' AND cle='exemple mobile'"), [("6510",)])
        self.assertEqual(self.sql("SELECT genre FROM fin_lot WHERE id=?", (r["lot"],)), [("tiers",)])
        l = self.lignes()[EXEMPLE]
        self.assertEqual((l["etat"], l["relie_a"], l["proposition"], l["fid"]["compte"], l["cible"]), ("comme", "Telecom Exemple AG", None, "6510", None))
        self.assertEqual(rl.relecture(self.fin, 2026)["rapprochements"], 2)
        self.importe(f.csv_ubs(2, ops=ops(2))); cs.appliquer_tiers(self.fin)                             # le mois suivant suit le compte de la fiduciaire
        self.assertEqual(self.etat(self.mid(EXEMPLE, 2))[0], "6510")
        a = appr.annuler_lot(self.fin, r["lot"]); self.assertGreaterEqual(a["remis"], 3)                # « Annuler » : l'état d'avant revient
        self.assertEqual(self.etat(mid), ("6570", "humain", None, "validee"))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle_tiers WHERE source='grand_livre' AND cle='exemple mobile'"), [(0,)])
        self.assertEqual(self.sql("SELECT compte FROM fin_regle_tiers WHERE source='appris' AND genre='nom' AND cle='exemple mobile'"), [("6570",)])
        l = self.lignes()[EXEMPLE]; self.assertEqual((l["etat"], l["relie_a"], l["proposition"]["cle"]), ("nouveau", None, "telecom exemple"))
        texte = repr(self.sql("SELECT * FROM fin_journal"))
        for marque in ("Exemple", "exemple", "Telecom", "6510", "6570", "Mobile"): self.assertNotIn(marque, texte)
        self.assertIn("rapprochement_confirme", texte)

    def test_deja_dans_le_bon_compte_le_lien_seul_sans_reclasser(self):
        self.preparer()
        mid = self.mid(CONSEIL, 1); cs.valider(self.fin, mid, "6000", apprendre=False)
        r = rl.meme_tiers(self.fin, mid, "gerance fictive")
        self.assertEqual((r["code"], r["compte"], r["classe"], r["propages"]), ("ok", "6000", False, 0))
        self.assertEqual(self.etat(mid), ("6000", "humain", None, "validee"))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_lot_ligne WHERE lot_id=?", (r["lot"],)), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_lot_regle WHERE lot_id=?", (r["lot"],)), [(1,)])
        l = self.lignes()[CONSEIL]; self.assertEqual((l["etat"], l["relie_a"]), ("comme", "Gérance Fictive SA"))
        self.assertEqual(rl.meme_tiers(self.fin, mid, "gerance fictive")["code"], "sans_proposition")      # déjà relié : plus de proposition
        appr.annuler_lot(self.fin, r["lot"])
        self.assertEqual(self.lignes()[CONSEIL]["proposition"]["cle"], "gerance fictive")

    def test_a_classer_relie_et_classe(self):
        self.preparer()
        mid = self.mid(MALADIE, 1); avant = self.etat(mid)
        self.assertTrue(avant is None or avant[3] != "validee")
        r = rl.meme_tiers(self.fin, mid, "assurance fictive maladie"); self.assertEqual((r["code"], r["compte"], r["classe"]), ("ok", "5740", True))
        self.assertEqual(self.etat(mid)[:2], ("5740", "humain"))
        self.assertEqual(rl.meme_tiers(self.fin, 999999, "x")["code"], "mouvement_inconnu")


# ---------------------------------------------------------------------------------------------------------------------------------------- 4. « Pas le même »
class PasLeMeme(_Base):
    def test_pas_le_meme_memorise_sans_nom_puis_proposer_a_nouveau(self):
        self.preparer()
        mid = self.mid(EXEMPLE, 1); regles, etat = self.regles(), self.etat(mid)
        self.assertEqual(rl.pas_le_meme(self.fin, mid, "gerance fictive")["code"], "sans_proposition")
        self.assertEqual(rl.proposer_a_nouveau(self.fin, mid, "telecom exemple")["code"], "pas_ecarte")
        self.assertEqual(rl.pas_le_meme(self.fin, mid, "telecom exemple")["code"], "ok")
        d = rl.relecture(self.fin, 2026, "tous"); l = {x["tiers"]: x for x in d["lignes"]}[EXEMPLE]
        self.assertIsNone(l["proposition"]); self.assertEqual(d["rapprochements"], 2)
        self.assertEqual([(x["id"], x["tiers"], x["gl_cle"], x["gl_nom"]) for x in d["ecartes"]], [(mid, EXEMPLE, "telecom exemple", "Telecom Exemple AG")])
        self.assertEqual((self.regles(), self.etat(mid)), (regles, etat))                            # aucun classement ni règle touchés
        gardes = self.sql("SELECT cle, valeur FROM fin_reglage WHERE cle LIKE 'rapp%'"); self.assertEqual(len(gardes), 1)
        self.assertNotIn("exemple", repr(gardes).lower()); self.assertNotIn("telecom", repr(gardes).lower())
        self.importe(f.csv_ubs(2, ops=ops(2)))                                                          # le mois suivant : toujours écarté (même couple)
        self.assertIsNone(self.lignes()[EXEMPLE]["proposition"])
        self.assertTrue(all(x["proposition"] is None for x in rl.relecture(self.fin, 2026, "tous")["lignes"] if x["tiers"] == EXEMPLE))
        self.assertEqual(rl.proposer_a_nouveau(self.fin, mid, "telecom exemple")["code"], "ok")          # défait
        self.assertEqual(self.lignes()[EXEMPLE]["proposition"]["cle"], "telecom exemple")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_reglage WHERE cle LIKE 'rapp%'"), [(0,)])

    def test_pas_le_meme_laisse_venir_le_candidat_suivant(self):
        self.preparer()
        mid = self.mid(MALADIE, 1)
        self.assertEqual(rl.pas_le_meme(self.fin, mid, "assurance fictive maladie")["code"], "ok")
        self.assertEqual(self.lignes()[MALADIE]["proposition"]["cle"], "gerance fictive")


# ---------------------------------------------------------------------------------------------------------------------------------------- 5. comptages
class ComptagesRapprochements(_Base):
    def test_outil_sort_le_nombre_de_rapprochements_et_rien_d_autre(self):
        from outils import relecture_comptages as outil
        self.importe(f.csv_ubs(1, ops=ops(1))); cs.classer(self.fin); cs.valider(self.fin, self.mid(EXEMPLE, 1), "6570")
        chemin = os.path.join(self.tmp, "gl.pdf")
        with open(chemin, "wb") as x: x.write(self.pdf())
        r = outil.compter(self.fin, [chemin])
        self.assertEqual(r["avant"]["rapprochements_proposes"], 0)
        a = r["apres"]
        self.assertEqual((a["rapprochements_proposes"], a["rapprochements_proposes_tiers"], a["rapprochements_proposes_compte_different"],
                          a["rapprochements_relies"], a["rapprochements_ecartes"]), (3, 3, 1, 0, 0))
        texte = json.dumps(r, ensure_ascii=False)
        for marque in ("Exemple", "exemple", "Telecom", "Maladie", "Conseil", "Fictive", "6510", "6570", "gerance"): self.assertNotIn(marque, texte)


# ---------------------------------------------------------------------------------------------------------------------------------------- 6. écran
class EcranRapprochements(_Base):
    def setUp(self):
        super().setUp()
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        os.environ["FIN_ANNEE_DB_PATH"] = self.fin
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self):
        socket.socket.connect = self._sock; super().tearDown()

    def page(self, url="/fin-annee/relecture"):
        r = self.c.get(url); self.assertEqual(r.status_code, 200); return self.txt(r)

    def txt(self, r):
        return html.unescape(re.sub(r"<[^>]+>", "", r.get_data(as_text=True)))

    def test_proposition_c_est_le_meme_pas_le_meme_proposer_a_nouveau(self):
        self.preparer(); mid = self.mid(EXEMPLE, 1); cs.valider(self.fin, mid, "6570")
        h = self.page()
        self.assertIn("Rapprochements proposés", h); self.assertIn("Rapprochements proposés (3)", h)
        h = self.page("/fin-annee/relecture?filtre=rapprochements&annee=2026")
        self.assertIn("Peut-être le même tiers que « Telecom Exemple AG » au grand livre : compte 6510", h)
        self.assertIn("11 écritures sur 12 (2025)", h); self.assertIn("en commun : exemple", h)
        self.assertIn("C'est le même tiers", h); self.assertIn("Pas le même", h); self.assertNotIn("Jean Fictif", h)
        # formulaire forgé (autre tiers du grand livre) : rien
        r = self.c.post("/fin-annee/relecture/%d/meme-tiers" % mid, data={"gl": "jean fictif", "filtre": "rapprochements", "annee": "2026"}, follow_redirects=True)
        self.assertIn("Rien n'a été enregistré", self.txt(r)); self.assertEqual(self.etat(mid)[0], "6570")
        r = self.c.post("/fin-annee/relecture/%d/meme-tiers" % mid, data={"gl": "telecom exemple", "filtre": "rapprochements", "annee": "2026"})
        self.assertEqual(r.status_code, 302); self.assertTrue(r.headers["Location"].endswith("/fin-annee/relecture?filtre=rapprochements&annee=2026"))
        h = self.page("/fin-annee/relecture?filtre=tous&annee=2026")
        self.assertIn("Même tiers que chez la fiduciaire : ses prochains mouvements iront en 6510 ; ce mouvement est classé en 6510", h)
        self.assertIn("relié par vous à « Telecom Exemple AG » du grand livre", h); self.assertIn("Compte d'un tiers changé ou tiers relié", h)
        self.assertEqual(self.etat(mid)[0], "6510")
        lot = self.sql("SELECT MAX(id) FROM fin_lot")[0][0]
        self.c.post("/fin-annee/lot/%d/annuler" % lot, data={"retour": "/fin-annee/relecture"}); self.assertEqual(self.etat(mid)[0], "6570")
        # « Pas le même », puis « Proposer à nouveau »
        r = self.c.post("/fin-annee/relecture/%d/pas-le-meme" % mid, data={"gl": "telecom exemple", "filtre": "rapprochements", "annee": "2026"}, follow_redirects=True)
        h = self.txt(r)
        self.assertIn("ce rapprochement ne sera plus proposé", h); self.assertIn("Rapprochements écartés (1)", h)
        self.assertIn("« Exemple Mobile AG » n'est pas « Telecom Exemple AG » du grand livre", h); self.assertIn("Rapprochements proposés (2)", h)
        r = self.c.post("/fin-annee/relecture/%d/proposer-a-nouveau" % mid, data={"gl": "telecom exemple", "filtre": "rapprochements", "annee": "2026"}, follow_redirects=True)
        h = self.txt(r)
        self.assertIn("de nouveau proposé", h); self.assertNotIn("Rapprochements écartés", h); self.assertIn("Rapprochements proposés (3)", h)

    def test_aucun_ecart_mais_des_rapprochements_le_dit(self):
        self.preparer()
        h = self.page()
        self.assertIn("Aucun écart", h); self.assertIn("rapprochements à regarder", h)


if __name__ == "__main__":
    unittest.main()
