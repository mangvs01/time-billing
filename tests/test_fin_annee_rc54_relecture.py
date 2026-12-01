"""BILL-RC54-RELECTURE — relecture de TOUTES les saisies de l'exercice face au grand livre précédent de la fiduciaire (ordre du propriétaire, 01/12/2026 : « Faut que
ce soit consistant avec les saisies précédentes des fiduciaires ») : états « comme / différent / tiers nouveau / à classer », bouton « Classer comme la fiduciaire »
(un lot annulable), règles de base alignées sur l'habitude de la fiduciaire pour les tiers nouveaux, comptages sans valeur pour le superviseur.
Grand livre et relevés ENTIÈREMENT INVENTÉS (fixtures rc54 / rc54-GL + quelques écritures ajoutées ici), bases jetables.
Run:  python -m unittest tests.test_fin_annee_rc54_relecture"""
import hashlib, html, json, os, re, socket, subprocess, sys, unittest
from unittest import mock

from tests.test_fin_annee_rc54_classement import Base, m
from tests.test_fin_annee_rc54_gl import _ops_2026
from app.fin_annee.comptabilite import service as cs
try:
    from app.fin_annee.anterieur import relecture as rl, service as ant
    from app.fin_annee.comptabilite import apprentissage as appr
except ImportError:            # code antérieur (preuve d'échec) : chaque test échoue alors séparément
    rl = ant = appr = None
from tests import fixtures_fin_annee_rc54 as f, fixtures_fin_annee_rc54_gl as g

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TRANSACTIONS = g.transactions
COMPTES_PLUS = sorted(g.COMPTES + [("1500", "MACHINES ET APPAREILS"), ("3600", "AUTRES PRODUITS D'EXPLOITATION"), ("6850", "PRODUITS FINANCIERS")])


def transactions_plus(fournitures="6570", interets="6850"):
    """Le grand livre 2025 inventé de rc54-GL + des écritures inventées : « fournitures » chez trois fournisseurs (compte `fournitures`), intérêts créditeurs d'une
    banque (compte `interets`), remboursements d'un assureur passés en 3600 (autre produit) par la fiduciaire."""
    def t(annee=2025):
        x = _TRANSACTIONS(annee)
        d = lambda mo, j: g.dt.date(annee, mo, j)                                                       # noqa: E731
        x += [(d(3, 19), "U CHF", "Bureau Fictif SA/ fournitures", fournitures, "1020", 3000, None),
              (d(6, 19), "U CHF", "Bureau Fictif SA/ fournitures", fournitures, "1020", 3500, None),
              (d(10, 19), "U CHF", "Office Fictif/ fournitures", fournitures, "1020", 4000, None),
              (d(6, 30), "U CHF", "Banque Fictive/ intérêts créditeurs", "1020", interets, 1200, None),
              (d(12, 30), "U CHF", "Banque Fictive/ intérêts créditeurs", "1020", interets, 1500, None),
              (d(5, 5), "U CHF", "Assureur Fictif/ remboursement sinistre", "1020", "3600", 50000, None),
              (d(9, 5), "U CHF", "Assureur Fictif/ remboursement sinistre", "1020", "3600", 20000, None)]
        x.sort(key=lambda e: e[0])
        return x
    return t


def pdf_gl_plus(**kw):
    with mock.patch.object(g, "transactions", transactions_plus(**kw)), mock.patch.object(g, "COMPTES", COMPTES_PLUS):
        return g.pdf_grand_livre()


def ops_janvier():
    d = lambda j: f.dt.date(2026, 1, j)                                                                 # noqa: E731
    return _ops_2026(1) + [
        (d(14), f._desc("Magasin Nouveau Sàrl", "Rue 10; 1201 Genève; Suisse", "Ordre e-banking", "fournitures de bureau", f.iban(31)), -6000, None),
        (d(15), f._desc("Caisse Nouvelle", "Rue 11; 1201 Genève; Suisse", "Crédit", "Intérêts créditeurs 2025", f.iban(32)), 800, None),
        (d(16), f._desc("Assureur Fictif SA", "Rue 12; 1003 Lausanne; Suisse", "Crédit", "Remboursement sinistre", f.iban(33)), 30000, None)]


def ops_fevrier_ordre_groupe():
    d = lambda j: f.dt.date(2026, 2, j)                                                                 # noqa: E731
    sous = [(-8990, f._desc("Telecom Exemple AG", "Rue 2; 3000 Bern", "", "Abonnement 02.2026", f.iban(22))),
            (-12000, f._desc("Fournisseur Zeta Sàrl", "Rue 13; 1000 Lausanne", "", "Facture Z-1", f.iban(34)))]
    return [(d(15), ("Ordre groupé e-banking", "", "Total: 2 x-ordres e-banking (*1); 15.02.2026"), sum(v for v, _ in sous), sous)]


class _Relecture(Base):
    PDF = {}

    def pdf(self, **kw):
        k = tuple(sorted(kw.items()))
        if k not in self.PDF:
            self.PDF[k] = pdf_gl_plus(**kw)
        return self.PDF[k]

    def deposer(self, **kw):
        r = ant.deposer(self.fin, self.pdf(**kw)); self.assertTrue(r["ok"], r); self.assertEqual((r["controle"], r["nb_non_comprises"]), ("ok", 0)); return r

    def lignes(self, filtre="tous"):
        return {l["tiers"] or l["affiche"]: l for l in rl.relecture(self.fin, 2026, filtre)["lignes"]}


# ---------------------------------------------------------------------------------------------------------------------------------------- 1. relecture
class Relecture(_Relecture):
    def test_saisie_manuelle_differente_de_la_fiduciaire_puis_classee_comme_elle_et_annulee(self):
        self.importe(f.csv_ubs(1, ops=ops_janvier())); cs.classer(self.fin)
        gerance = self.mid("Gérance Fictive SA", 1)
        self.assertEqual(cs.valider(self.fin, gerance, "6100"), "ok")                     # le propriétaire a choisi 6100 (entretien) ; la fiduciaire range ce tiers en 6000
        self.deposer()
        d = rl.relecture(self.fin, 2026)                                                    # filtre par défaut : écarts seulement
        self.assertEqual(d["filtre"], "ecarts"); self.assertEqual(d["grands_livres"], [2025])
        ecarts = {l["tiers"]: l for l in d["lignes"]}
        self.assertIn("Gérance Fictive SA", ecarts); self.assertTrue(all(l["etat"] == "different" for l in d["lignes"]))
        l = ecarts["Gérance Fictive SA"]
        self.assertEqual((l["compte"], l["humain"], l["cible"]), ("6100", True, "6000"))
        self.assertEqual({k: l["fid"][k] for k in ("annee", "compte", "n", "total")}, dict(annee=2025, compte="6000", n=12, total=12))
        self.assertEqual(self.etat(gerance), ("6100", "humain", None, "validee"))           # rien n'a changé tout seul
        r = rl.classer_comme_fiduciaire(self.fin, gerance)
        self.assertEqual((r["code"], r["compte"]), ("ok", "6000")); self.assertIsNotNone(r["lot"])
        self.assertEqual(self.etat(gerance), ("6000", "humain", None, "validee"))
        self.assertEqual(self.lignes()["Gérance Fictive SA"]["etat"], "comme")
        self.assertEqual(self.sql("SELECT compte FROM fin_regle_tiers WHERE source='appris' AND genre='nom' AND cle LIKE 'gerance%' AND sens='debit'"), [("6000",)])
        self.assertEqual(self.sql("SELECT genre FROM fin_lot WHERE id=?", (r["lot"],)), [("mouvement",)])
        self.importe(f.csv_ubs(2, ops=_ops_2026(2))); cs.appliquer_tiers(self.fin)          # le mois suivant suit le compte de la fiduciaire
        self.assertEqual(self.etat(self.mid("Gérance Fictive SA", 2))[0], "6000")
        a = appr.annuler_lot(self.fin, r["lot"]); self.assertGreaterEqual(a["remis"], 2)    # « Annuler » : l'état d'avant revient
        self.assertEqual(self.etat(gerance), ("6100", "humain", None, "validee"))
        self.assertEqual(self.sql("SELECT compte FROM fin_regle_tiers WHERE source='appris' AND genre='nom' AND cle LIKE 'gerance%' AND sens='debit'"), [("6100",)])
        texte = repr(self.sql("SELECT * FROM fin_journal"))
        for marque in ("Gérance", "6000", "6100", "Fictive"): self.assertNotIn(marque, texte)

    def test_toutes_les_saisies_y_compris_parties_d_ordre_groupe_avec_leur_etat(self):
        self.deposer()
        self.importe(f.csv_ubs(1, ops=ops_janvier())); self.importe(f.csv_ubs(2, ops=ops_fevrier_ordre_groupe(), avec_ordre=False))
        cs.appliquer_tiers(self.fin); cs.classer(self.fin)
        d = rl.relecture(self.fin, 2026, "tous"); L = {l["tiers"] or l["affiche"]: l for l in d["lignes"]}
        parents = self.sql("SELECT DISTINCT parent_id FROM fin_sous_mouvement"); self.assertEqual(len(parents), 1)
        n2026 = self.sql("SELECT COUNT(*) FROM fin_mouvement WHERE date LIKE '2026-%'")[0][0]
        self.assertEqual(d["total"], n2026 - 1); self.assertNotIn(parents[0][0], {l["id"] for l in d["lignes"]})     # jamais le total d'un ordre découpé
        self.assertEqual(sum(d["compteurs"].values()), d["total"])
        # tiers connus de la fiduciaire, classés d'office
        for nom, compte in (("Jean Fictif", "5000"), ("ESTV", "2200"), ("Swissfictel (Schweiz) AG", "6510"), ("Assurance Fictive Maladie", "5740")):
            self.assertEqual((L[nom]["etat"], L[nom]["compte"], L[nom]["fid"]["compte"], L[nom]["cible"]), ("comme", compte, compte, None), nom)
        # encaissement de facture : 3400 (ventes) chez la fiduciaire = 1100 (débiteurs) ici
        a = L["Client Alpha SA"]; self.assertEqual((a["etat"], a["compte"], a["fid"]["compte"], a["fid"]["bruts"]), ("comme", "1100", "1100", {"1100": ["3400"]}))
        # partie d'un ordre groupé : relue comme les autres
        t = [l for l in d["lignes"] if l["partie_de"] and l["tiers"] == "Telecom Exemple AG"]
        self.assertEqual(len(t), 1); self.assertEqual((t[0]["etat"], t[0]["compte"]), ("comme", "6510"))
        z = [l for l in d["lignes"] if l["partie_de"] and l["tiers"] == "Fournisseur Zeta Sàrl"]; self.assertEqual(z[0]["etat"], "a_classer")
        # la fiduciaire elle-même a dispersé ce tiers (6500 / 6570) : pas de compte habituel, « comme » si l'un des siens, jamais de bouton
        p = L["Papeterie Delta"]; self.assertEqual((p["fid"]["compte"], p["etat"], p["cible"]), (None, "comme", None)); self.assertEqual(p["compte"], "6570")
        # tiers nouveaux : la règle est dite
        self.assertEqual((L["Magasin Nouveau Sàrl"]["etat"], L["Magasin Nouveau Sàrl"]["compte"]), ("nouveau", "6570"))
        self.assertEqual(L["Magasin Nouveau Sàrl"]["source"], "règle « fournitures » ; compte habituel de votre fiduciaire")
        self.assertEqual((L["Caisse Nouvelle"]["etat"], L["Caisse Nouvelle"]["compte"]), ("nouveau", "6850"))
        self.assertEqual((L["Nouveau Tiers Inconnu Sàrl"]["etat"], L["Nouveau Tiers Inconnu Sàrl"]["fid"]), ("a_classer", None))
        self.assertEqual(self.lignes("nouveaux").keys(), {k for k, l in L.items() if l["etat"] == "nouveau"})
        self.assertEqual(self.lignes("a_classer").keys(), {k for k, l in L.items() if l["etat"] == "a_classer"})

    def test_produit_chez_la_fiduciaire_jamais_repris_pour_un_encaissement(self):
        """La fiduciaire a passé les remboursements de l'assureur en 3600 (autre produit) : ici un encaissement ne va jamais en produit. La ligne est « différente »,
        expliquée, SANS bouton ; aucune règle ne la range en 3600."""
        self.deposer(); self.importe(f.csv_ubs(1, ops=ops_janvier())); cs.appliquer_tiers(self.fin); cs.classer(self.fin)
        a = self.lignes()["Assureur Fictif SA"]
        self.assertEqual((a["etat"], a["fid"]["compte"], a["fid"]["sans_equivalent"], a["cible"]), ("a_classer", "3600", {"3600"}, None))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM fin_regle_tiers WHERE compte='3600'"), [(0,)])
        self.assertEqual(cs.valider(self.fin, self.mid("Assureur Fictif SA", 1), "6300", apprendre=False), "ok")
        a = self.lignes()["Assureur Fictif SA"]; self.assertEqual((a["etat"], a["cible"]), ("different", None))
        self.assertEqual(rl.relecture(self.fin, 2026)["ecarts_par_classes"], {"6→3": 1})
        self.assertEqual(rl.classer_comme_fiduciaire(self.fin, a["id"])["code"], "sans_compte_fiduciaire")
        self.assertEqual(self.etat(a["id"])[:2], ("6300", "humain"))

    def test_incoherences_du_grand_livre_en_bas_de_la_relecture(self):
        self.deposer(); self.importe(f.csv_ubs(1, ops=ops_janvier()))
        inc = {i["tiers"]: i for i in rl.relecture(self.fin, 2026)["incoherences"]}
        self.assertEqual(inc["telecom exemple"]["nombres"], {2025: {"6510": 11, "6570": 1}}); self.assertIsNone(inc["papeterie delta"]["retenu"])

    def test_sans_grand_livre_rien_n_est_compare(self):
        self.importe(f.csv_ubs(1, ops=ops_janvier())); cs.classer(self.fin)
        d = rl.relecture(self.fin, 2026, "tous")
        self.assertEqual(d["grands_livres"], []); self.assertEqual(d["compteurs"]["comme"] + d["compteurs"]["different"], 0)
        self.assertTrue(all(l["fid"] is None and l["cible"] is None for l in d["lignes"]))


# ---------------------------------------------------------------------------------------------------------------------------------------- 2. règles de base alignées
class ReglesDeBaseAlignees(_Relecture):
    def base(self, rid):
        import sqlite3
        c = sqlite3.connect(self.fin); c.row_factory = sqlite3.Row
        try: ens = cs._ensemble(c)
        finally: c.close()
        return next(r for r in ens.regles if r.id == rid)

    def test_sans_grand_livre_inchange(self):
        self.assertEqual(cs.alignements(self.fin), {})
        self.assertEqual((self.base("b-fournitures").categorie, self.base("b-interets-crediteurs").categorie), ("6500", "6950"))

    def test_regle_de_base_suit_le_compte_habituel_de_la_fiduciaire_de_meme_nature(self):
        self.deposer()
        self.assertEqual(cs.alignements(self.fin), {"b-fournitures": dict(compte="6570", initial="6500", n=3, total=4, annee=2025),
                                                    "b-interets-crediteurs": dict(compte="6850", initial="6950", n=2, total=2, annee=2025)})
        r = self.base("b-fournitures"); self.assertEqual(r.categorie, "6570")
        self.assertEqual(r.commentaire, "règle « fournitures » ; compte habituel de votre fiduciaire (3 écritures sur 4 en 2025)")
        self.assertEqual(self.base("b-loyer").categorie, "6000")                                  # même compte que la fiduciaire : inchangée
        self.importe(f.csv_ubs(1, ops=ops_janvier())); cs.appliquer_tiers(self.fin); cs.classer(self.fin)
        self.assertEqual(self.etat(self.mid("Magasin Nouveau Sàrl", 1))[:3], ("6570", "regle", "b-fournitures"))
        self.assertEqual(self.etat(self.mid("Caisse Nouvelle", 1))[:3], ("6850", "regle", "b-interets-crediteurs"))
        h = {x["regle"]: x for x in rl.relecture(self.fin, 2026)["alignements"]}
        self.assertEqual((h["fournitures"]["compte"], h["fournitures"]["initial"]), ("6570", "6500"))

    def test_jamais_vers_un_compte_d_une_autre_nature_ni_un_produit_pour_un_encaissement(self):
        self.deposer(fournitures="1500", interets="3600")                                          # fournitures en actif, intérêts en autre produit (3600)
        self.assertEqual(cs.alignements(self.fin), {})
        self.assertEqual((self.base("b-fournitures").categorie, self.base("b-interets-crediteurs").categorie), ("6500", "6950"))

    def test_mouvement_deja_classe_par_l_ancienne_regle_signale_avec_bouton(self):
        self.importe(f.csv_ubs(1, ops=ops_janvier())); cs.classer(self.fin)
        mid = self.mid("Magasin Nouveau Sàrl", 1); self.assertEqual(self.etat(mid)[:3], ("6500", "regle", "b-fournitures"))
        self.deposer()
        self.assertEqual(self.etat(mid)[:3], ("6500", "regle", "b-fournitures"))                    # jamais d'écriture silencieuse
        l = self.lignes()["Magasin Nouveau Sàrl"]; self.assertEqual((l["etat"], l["cible"]), ("nouveau", "6570"))
        self.assertEqual(l["source"], "règle « fournitures » (avant le grand livre ; votre fiduciaire range ces écritures en 6570)")
        r = rl.classer_comme_fiduciaire(self.fin, mid); self.assertEqual((r["code"], r["compte"]), ("ok", "6570"))
        self.assertEqual(self.etat(mid)[:2], ("6570", "humain"))


# ---------------------------------------------------------------------------------------------------------------------------------------- 3. comptages pour le superviseur
class Comptages(_Relecture):
    MARQUES = ("Gérance", "Fictive", "Fictif", "Alpha", "Telecom", "ESTV", "Magasin", "6000", "6100", "6570", "5000", "1100", "2025", "2026", "gl.pdf", "fin-annee", "CHF")

    def empreinte(self):
        with open(self.fin, "rb") as x: return hashlib.sha256(x.read()).hexdigest()

    def test_nombres_seulement_et_base_donnee_jamais_modifiee(self):
        from outils import relecture_comptages as outil
        self.importe(f.csv_ubs(1, ops=ops_janvier())); cs.classer(self.fin); cs.valider(self.fin, self.mid("Gérance Fictive SA", 1), "6100")
        chemin = os.path.join(self.tmp, "gl.pdf")
        with open(chemin, "wb") as x: x.write(self.pdf())
        avant = self.empreinte()
        r = outil.compter(self.fin, [chemin])
        self.assertEqual(self.empreinte(), avant)
        self.assertFalse(r["avant"]["grand_livre_precedent"]); self.assertEqual(r["avant"]["comme"] + r["avant"]["different"], 0)
        a = r["apres"]; self.assertTrue(a["grand_livre_precedent"]); self.assertEqual(r["depot"][0]["lu"], True)
        self.assertEqual(a["mouvements"], a["comme"] + a["different"] + a["nouveau"] + a["a_classer"])
        self.assertEqual((a["different"], a["different_par_classes"], a["different_par_origine"]), (1, {"6→6": 1}, {"vous": 1}))
        self.assertEqual(a["regles_de_base_alignees"], 2); self.assertGreaterEqual(a["boutons_classer_comme_la_fiduciaire"], 1)
        texte = json.dumps(r, ensure_ascii=False)
        for marque in self.MARQUES: self.assertNotIn(marque, texte)
        p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "outils", "relecture_comptages.py"), self.fin, chemin], capture_output=True, text=True, timeout=300, cwd=self.tmp)
        self.assertEqual(p.returncode, 0, p.stderr); self.assertEqual(json.loads(p.stdout)["apres"], a)
        for marque in self.MARQUES: self.assertNotIn(marque, p.stdout)
        self.assertEqual(self.empreinte(), avant)


# ---------------------------------------------------------------------------------------------------------------------------------------- 4. écran
class EcranRelecture(_Relecture):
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
        r = self.c.get(url); self.assertEqual(r.status_code, 200); return html.unescape(r.get_data(as_text=True))

    def test_ecarts_par_defaut_bouton_classer_comme_la_fiduciaire_puis_annuler(self):
        self.importe(f.csv_ubs(1, ops=ops_janvier())); cs.classer(self.fin)
        gerance = self.mid("Gérance Fictive SA", 1); cs.valider(self.fin, gerance, "6100"); self.deposer()
        h = self.page()
        self.assertIn('href="/fin-annee/relecture" class="active"', h); self.assertIn("Écarts seulement (1)", h)
        self.assertIn("différent de la fiduciaire", h); self.assertIn("12 écritures sur 12 (2025)", h); self.assertIn("Classer comme la fiduciaire (6000)", h)
        self.assertNotIn("Jean Fictif", h)                                                       # filtre « écarts » : les lignes « comme » n'y sont pas
        self.assertIn("Jean Fictif", self.page("/fin-annee/relecture?filtre=tous")); self.assertIn("Règles de base qui suivent votre fiduciaire (2)", h)
        self.assertIn("un tiers dans plusieurs comptes", h)
        # une ligne « comme » ne se reprend pas (formulaire forgé) : rien ne change
        jean = self.mid("Jean Fictif", 1); e = self.etat(jean)
        r = self.c.post("/fin-annee/relecture/%d/fiduciaire" % jean, data={"filtre": "ecarts"}, follow_redirects=True)
        self.assertIn("Classement refusé", html.unescape(r.get_data(as_text=True))); self.assertEqual(self.etat(jean), e)
        r = self.c.post("/fin-annee/relecture/%d/fiduciaire" % gerance, data={"filtre": "ecarts", "annee": "2026"})
        self.assertEqual(r.status_code, 302); self.assertTrue(r.headers["Location"].endswith("/fin-annee/relecture?filtre=ecarts&annee=2026"), r.headers["Location"])
        h = self.page("/fin-annee/relecture?filtre=ecarts&annee=2026")
        self.assertIn("Classé comme la fiduciaire : compte 6000", h); self.assertIn("Aucun écart", h); self.assertEqual(self.etat(gerance)[0], "6000")
        lot = self.sql("SELECT MAX(id) FROM fin_lot")[0][0]
        self.assertIn("Un mouvement classé (1)", h)
        r = self.c.post("/fin-annee/lot/%d/annuler" % lot, data={"retour": "/fin-annee/relecture"})
        self.assertTrue(r.headers["Location"].endswith("/fin-annee/relecture")); self.assertEqual(self.etat(gerance)[0], "6100")

    def test_ecran_sans_mouvement_et_sans_grand_livre(self):
        self.assertIn("importez d'abord un relevé UBS", self.page())
        self.importe(f.csv_ubs(1, ops=ops_janvier()))
        self.assertIn("Aucun grand livre d'une année précédente", self.page())


if __name__ == "__main__":
    unittest.main()
