"""BILL-CATEGORIES-COULEUR (demande du propriétaire, 02/12/2026) — Fin d'année, écran « Catégories » : principales catégories de revenus et de dépenses, en couleur,
par année, semestre ou mois ; comparaison avec la période d'avant ; clic = écritures de la catégorie ; couleur stable ; module de calcul pur réutilisable.
1) Module pur (app/fin_annee/categories/calcul.py) : périodes, parts (somme = 100,0 %), top N + « Autres », couleurs stables, remboursements, comparaison, aucune dépendance.
2) Jeu INVENTÉ sur trois ans (tests/fixtures_fin_annee_categories.py) : chaque montant de chaque mois, semestre et année est recalculé ici indépendamment.
3) Écran : sélecteur, navigation, détail, mode sombre, protection d'accès, lecture seule.
Données ENTIÈREMENT INVENTÉES, bases jetables, aucun réseau.
Run:  python -m unittest tests.test_fin_annee_categories"""
import ast, hashlib, html, importlib.util, os, re, shutil, socket, sqlite3, tempfile, unittest
from datetime import date
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-categories-boot.db"))
import app.app as m
from app import billing_rules as rules
from app.fin_annee import schema
from app.fin_annee.categories import calcul as C, service as S
from tests import fixtures_fin_annee_categories as fc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALCUL = os.path.join(ROOT, "app", "fin_annee", "categories", "calcul.py")
L = C.Ligne


def chf(centimes):
    """Montant tel que l'écran l'écrit (séparateurs insécables de l'application)."""
    return rules.fr_chf("%s%d.%02d" % ("-" if centimes < 0 else "", abs(centimes) // 100, abs(centimes) % 100))


def lg(d, cat, montant, cote=C.DEPENSE, lib=None):
    return L(date=d, categorie=cat, libelle_categorie=lib or "Catégorie " + cat, cote=cote, montant=montant, libelle="écriture " + cat)


# ============================================================================================================================================ 1. module pur
class Periodes(unittest.TestCase):
    def test_cles_titres_et_bornes(self):
        p = C.periode("mois", "2024-02"); self.assertEqual((p.debut, p.fin, p.titre), ("2024-02-01", "2024-02-29", "février 2024"))      # année bissextile
        p = C.periode("semestre", "2025-S2"); self.assertEqual((p.debut, p.fin, p.titre, p.titre_court), ("2025-07-01", "2025-12-31", "2e semestre 2025", "S2 2025"))
        p = C.periode("semestre", "2025-S1"); self.assertEqual((p.fin, p.titre), ("2025-06-30", "1er semestre 2025"))
        p = C.periode("annee", "2026"); self.assertEqual((p.debut, p.fin, p.titre), ("2026-01-01", "2026-12-31", "2026"))
        for g, k in (("mois", "2026-13"), ("mois", "2026-1"), ("semestre", "2026-S3"), ("annee", "26"), ("annee", "abcd"), ("jour", "2026"), ("mois", None), ("annee", "0999")):
            with self.assertRaises(C.PeriodeInvalide, msg=(g, k)): C.periode(g, k)

    def test_precedente_suivante_passent_l_annee(self):
        self.assertEqual(C.precedente(C.periode("mois", "2026-01")).cle, "2025-12")
        self.assertEqual(C.suivante(C.periode("mois", "2025-12")).cle, "2026-01")
        self.assertEqual(C.precedente(C.periode("semestre", "2026-S1")).cle, "2025-S2")
        self.assertEqual(C.suivante(C.periode("semestre", "2025-S2")).cle, "2026-S1")
        self.assertEqual(C.decaler(C.periode("annee", "2026"), -2).cle, "2024")
        self.assertEqual(C.decaler(C.periode("mois", "2026-03"), -15).cle, "2024-12")
        self.assertEqual(C.periode_de("semestre", "2026-07-01").cle, "2026-S2"); self.assertEqual(C.periode_de("mois", "2026-07-31").cle, "2026-07")


class Parts(unittest.TestCase):
    def test_plus_fort_reste_somme_exacte(self):
        self.assertEqual(C.parts_dixiemes([1, 1, 1]), [334, 333, 333])
        self.assertEqual(C.parts_dixiemes([500, 300, 200]), [500, 300, 200])
        for ms in ([7, 7, 7, 7, 7, 7], [1, 2, 3, 5, 8, 13, 21, 34], [999999, 1], [123457, 98765, 4321]):
            self.assertEqual(sum(C.parts_dixiemes(ms)), 1000, ms)
        self.assertEqual(C.parts_dixiemes([]), []); self.assertEqual(C.parts_dixiemes([0, 0]), [0, 0])
        self.assertEqual(C.texte_part(234), "23,4 %"); self.assertEqual(C.texte_part(1000), "100,0 %"); self.assertEqual(C.texte_part(5), "0,5 %")


class Repartition(unittest.TestCase):
    P = C.periode("mois", "2026-03")

    def neuf(self):
        return [lg("2026-03-%02d" % (i + 1), "6%03d" % i, (9 - i) * 10000) for i in range(9)]       # 9 catégories : 90 000 … 10 000

    def test_top_7_et_autres_parts_100(self):
        b = C.repartition(self.neuf(), self.P, C.DEPENSE)
        self.assertEqual([x["cle"] for x in b["categories"]], ["6000", "6001", "6002", "6003", "6004", "6005", "6006"])
        self.assertEqual((b["autres"]["montant"], b["autres"]["cles"], b["autres"]["libelle"]), (30000, ["6007", "6008"], "Autres (2 catégories)"))
        self.assertEqual(sum(x["part"] for x in b["categories"]) + b["autres"]["part"], 1000)
        self.assertEqual(b["total"], 450000); self.assertEqual(b["categories"][0]["part_texte"], "20,0 %")

    def test_huit_categories_toutes_montrees_pas_d_autres_d_une_seule(self):
        b = C.repartition(self.neuf()[:8], self.P, C.DEPENSE)
        self.assertEqual((len(b["categories"]), b["autres"]), (8, None))
        b = C.repartition(self.neuf(), self.P, C.DEPENSE, n_max=6)
        self.assertEqual((len(b["categories"]), len(b["autres"]["cles"])), (6, 3))

    def test_remboursement_plus_eleve_liste_a_part_hors_parts(self):
        ls = [lg("2026-03-02", "6000", 100000), lg("2026-03-03", "6640", 20000), lg("2026-03-20", "6640", -50000), lg("2026-03-21", "6200", 30000), lg("2026-03-22", "6200", -10000)]
        b = C.repartition(ls, self.P, C.DEPENSE)
        self.assertEqual([(x["cle"], x["montant"]) for x in b["categories"]], [("6000", 100000), ("6200", 20000)])      # remboursement partiel : net positif, dans les parts
        self.assertEqual([(x["cle"], x["montant"]) for x in b["negatives"]], [("6640", -30000)])
        self.assertEqual((b["total"], b["total_net"]), (120000, 90000)); self.assertEqual(sum(x["part"] for x in b["categories"]), 1000)

    def test_couleur_suit_la_categorie_pas_son_rang_dans_la_periode(self):
        ls = [lg("2026-01-05", "6000", 500000), lg("2026-01-06", "6100", 1000), lg("2026-03-05", "6000", 1000), lg("2026-03-06", "6100", 9000)]
        rangs = C.couleurs(ls, C.DEPENSE)
        self.assertEqual(rangs, {"6000": 0, "6100": 1})                       # importance sur TOUT l'historique
        jan = C.repartition(ls, C.periode("mois", "2026-01"), C.DEPENSE, rangs=rangs); mar = C.repartition(ls, self.P, C.DEPENSE, rangs=rangs)
        self.assertEqual([x["cle"] for x in mar["categories"]], ["6100", "6000"])          # en mars, 6100 passe devant…
        coul = lambda b: {x["cle"]: x["teinte"]["clair"] for x in b["categories"]}
        self.assertEqual(coul(jan), coul(mar))                                   # … mais garde sa couleur
        self.assertEqual(coul(mar), {"6000": C.PALETTE_CLAIR[0], "6100": C.PALETTE_CLAIR[1]})

    def test_huit_couleurs_puis_gris_et_autres_gris_clair(self):
        ls = [lg("2026-03-01", "6%03d" % i, (20 - i) * 1000) for i in range(10)]
        rangs = C.couleurs(ls, C.DEPENSE)
        self.assertEqual([rangs["6%03d" % i] for i in range(10)], [0, 1, 2, 3, 4, 5, 6, 7, None, None])
        self.assertEqual(len(set(C.PALETTE_CLAIR)), 8); self.assertEqual(len(set(C.PALETTE_SOMBRE)), 8)
        self.assertEqual(C.teinte(None)["clair"], C.GRIS_CLAIR); self.assertEqual(C.teinte(None, autres=True)["sombre"], C.AUTRES_SOMBRE)
        b = C.repartition(ls, self.P, C.DEPENSE, rangs=rangs)
        self.assertEqual(b["autres"]["teinte"]["clair"], C.AUTRES_CLAIR)
        self.assertEqual(C.couleurs(ls, C.REVENU), {})                              # un côté ne colore pas l'autre

    def test_comparaison_hausse_baisse_egal_nouveau_disparue(self):
        ls = [lg("2026-02-01", "6000", 1000), lg("2026-02-01", "6100", 5000), lg("2026-02-01", "6200", 700), lg("2026-02-01", "6300", 400),
              lg("2026-03-01", "6000", 1500), lg("2026-03-01", "6100", 2000), lg("2026-03-01", "6200", 700), lg("2026-03-01", "6400", 900)]
        b = C.repartition(ls, self.P, C.DEPENSE, avant=C.periode("mois", "2026-02"))
        ev = {x["cle"]: (x["sens"], x["ecart"], x["avant"]) for x in b["categories"]}
        self.assertEqual(ev, {"6000": ("hausse", 500, 1000), "6100": ("baisse", -3000, 5000), "6200": ("egal", 0, 700), "6400": ("nouveau", None, None)})
        self.assertEqual([(x["cle"], x["avant"]) for x in b["disparues"]], [("6300", 400)])
        self.assertEqual((b["total"], b["total_avant"], b["ecart"], b["sens"]), (5100, 7100, -2000, "baisse"))
        self.assertIsNone(C.repartition(ls, self.P, C.DEPENSE)["total_avant"])           # sans période d'avant : pas de comparaison

    def test_composantes_d_une_categorie_et_d_autres(self):
        ls = self.neuf() + [lg("2026-03-28", "6008", -500), lg("2026-04-01", "6008", 99999)]
        b = C.repartition(ls, self.P, C.DEPENSE)
        self.assertEqual([x.montant for x in C.composantes(ls, self.P, C.DEPENSE, "6008")], [-500, 10000])          # la plus récente d'abord ; avril exclu
        self.assertEqual({x.categorie for x in C.composantes(ls, self.P, C.DEPENSE, C.AUTRES, b)}, {"6007", "6008"})
        self.assertEqual(C.composantes(ls, self.P, C.DEPENSE, C.AUTRES), [])

    def test_periode_vide(self):
        b = C.repartition([], self.P, C.REVENU, avant=C.periode("mois", "2026-02"))
        self.assertEqual((b["vide"], b["total"], b["categories"], b["autres"], b["total_avant"]), (True, 0, [], None, 0))


class SansDependance(unittest.TestCase):
    def test_bibliotheque_standard_seulement(self):
        with open(CALCUL, encoding="utf-8") as f: arbre = ast.parse(f.read())
        mods = {n.module.split(".")[0] if isinstance(n, ast.ImportFrom) else a.name.split(".")[0]
                for n in ast.walk(arbre) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in (n.names if isinstance(n, ast.Import) else [None])}
        self.assertEqual(mods, {"dataclasses", "datetime"})
        self.assertFalse(any(isinstance(n, ast.ImportFrom) and n.level for n in ast.walk(arbre)))          # aucun import relatif

    def test_se_charge_seul_hors_du_paquet(self):
        spec = importlib.util.spec_from_file_location("categories_autonome", CALCUL); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        p = mod.periode("annee", "2026")
        a = mod.analyse([mod.Ligne("2026-05-01", "x", "X", mod.REVENU, 100)], p)
        self.assertEqual(a["blocs"]["revenu"]["categories"][0]["part_texte"], "100,0 %")


# ============================================================================================================================================ 2. jeu inventé sur 3 ans
def attendu():
    """Montants attendus par (date, côté, catégorie), recalculés depuis le jeu SANS passer par le grand livre."""
    out = []
    for d, compte, montant, _ in fc.operations():
        if compte is None: continue
        cote = C.REVENU if compte in ("6950", "8100") else C.DEPENSE
        out.append((d, cote, compte, montant if cote == C.REVENU else -montant))
    # BILL-REVENUS-ENCAISSEMENT : les revenus comptent à la date d'ENCAISSEMENT (date de banque), jamais à la date de la facture ; pas de TVA ni de rabais dans ce jeu :
    # le revenu d'un paiement = son montant (l'avoir est déjà déduit de ce que le client a payé)
    for jour, _, montant in fc.paiements(): out.append((jour, C.REVENU, "3400", montant))
    return out


def somme(att, p, cote):
    t = {}
    for d, c, k, mt in att:
        if c == cote and p.debut <= d <= p.fin: t[k] = t.get(k, 0) + mt
    return t


class _Jeu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        cls._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        cls.tmp = tempfile.mkdtemp(); cls.db = os.path.join(cls.tmp, "timebilling.db"); cls.fin = os.path.join(cls.tmp, "fin-annee.db")
        m.DB = cls.db; m.init(); m.APP.config["TESTING"] = True
        schema.migrate(cls.fin); fc.construire(cls.db, cls.fin)
        cls.ls, cls.attente, _ = S.lignes(cls.fin, cls.db, [2024, 2025, 2026], fc.AUJ)
        cls.att = attendu()

    @classmethod
    def tearDownClass(cls):
        socket.socket.connect = cls._sock
        shutil.rmtree(cls.tmp, ignore_errors=True)
        for k, v in cls._env.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v

    def ecran(self, genre, cle, voir=None): return S.ecran(self.fin, self.db, genre, cle, fc.AUJ, voir=voir)

    def montants(self, bloc):
        return {x["cle"]: x["montant"] for x in bloc["categories"] + bloc["negatives"] + ([dict(cle=k, montant=None) for k in bloc["autres"]["cles"]] if bloc["autres"] else [])}



class JeuTroisAns(_Jeu):
    def test_annees_disponibles(self):
        self.assertEqual(S.annees_disponibles(self.fin, self.db, fc.AUJ), [2024, 2025, 2026])

    def test_chaque_mois_semestre_annee_au_centime(self):
        """34 mois, 6 semestres, 3 ans, deux côtés : chaque catégorie = la somme recalculée depuis le jeu ; total = somme des positives ; parts = 100,0 %."""
        periodes = [C.periode("mois", "%04d-%02d" % am) for am in fc.MOIS] + [C.periode("semestre", "%d-S%d" % (a, s)) for a in (2024, 2025, 2026) for s in (1, 2)] + \
                   [C.periode("annee", str(a)) for a in (2024, 2025, 2026)]
        n = 0
        for p in periodes:
            for cote in C.COTES:
                b = C.repartition(self.ls, p, cote)
                att = somme(self.att, p, cote)
                self.assertEqual({k: v[0] for k, v in C.totaux(self.ls, p, cote).items()}, att, (p.cle, cote))
                self.assertEqual(b["total"], sum(v for v in att.values() if v > 0), (p.cle, cote))
                self.assertEqual(b["total_net"], sum(att.values()), (p.cle, cote))
                if b["categories"]: self.assertEqual(sum(x["part"] for x in b["categories"]) + (b["autres"]["part"] if b["autres"] else 0), 1000, (p.cle, cote))
                n += 1
        self.assertEqual(n, (34 + 6 + 3) * 2)

    def test_mois_creux_et_mois_sans_revenu(self):
        e = self.ecran("mois", "2025-08")
        self.assertEqual({c: b["vide"] for c, b in e["analyse"]["blocs"].items()}, {"revenu": True, "depense": True})
        e = self.ecran("mois", "2024-08"); b = e["analyse"]["blocs"]
        self.assertTrue(b["revenu"]["vide"]); self.assertFalse(b["depense"]["vide"])
        self.assertEqual(b["revenu"]["total_avant"], somme(self.att, C.periode("mois", "2024-07"), C.REVENU)["3400"])
        e = self.ecran("mois", "2025-09"); b = e["analyse"]["blocs"]["depense"]
        self.assertTrue(all(x["sens"] == "nouveau" for x in b["categories"]))           # après le mois creux, tout est « nouveau » par rapport à août
        self.assertEqual(b["total_avant"], 0)

    def test_categorie_qui_disparait_et_qui_apparait(self):
        b = self.ecran("annee", "2025")["analyse"]["blocs"]["depense"]
        self.assertEqual([(x["cle"], x["avant"]) for x in b["disparues"]], [("4400", 900000)])
        self.assertNotIn("4400", self.montants(b))
        s2 = self.ecran("semestre", "2025-S2")["analyse"]["blocs"]["depense"]
        pub = [x for x in s2["categories"] if x["cle"] == "6600"]
        self.assertEqual((len(pub), pub[0]["sens"], pub[0]["montant"]), (1, "nouveau", 140000))          # septembre et novembre 2025

    def test_remboursements_et_avoir_negatifs(self):
        b = self.ecran("mois", "2025-04")["analyse"]["blocs"]["depense"]
        self.assertEqual([(x["cle"], x["montant"]) for x in b["negatives"]], [("6640", -100000)])
        self.assertEqual(b["total_net"], b["total"] - 100000)
        b = self.ecran("mois", "2026-02")["analyse"]["blocs"]["depense"]
        self.assertEqual(self.montants(b)["6200"], 20000)                               # 300 − 100 : remboursement partiel, reste dans les parts
        r = self.ecran("mois", "2025-06")["analyse"]["blocs"]["revenu"]          # BILL-REVENUS-ENCAISSEMENT : l'avoir n'est plus une ligne à part, il est déduit du paiement reçu
        self.assertEqual(r["negatives"], []); self.assertEqual(self.montants(r)["3400"], sum(mt for d, _, mt in fc.paiements() if d[:7] == "2025-06"))
        jours = next(j for _, n, _, j in fc.factures() if n == "F-2025-05")
        self.assertIn(("2025-06-27", "F-2025-05", jours * fc.TARIF * 100 - 50000), fc.paiements())          # payée nette de l'avoir de 500 CHF
        a = self.ecran("annee", "2026")["analyse"]["blocs"]["revenu"]
        self.assertEqual({k: v for k, v in self.montants(a).items() if k != "3400"}, {"8100": 200000})          # vente d'un ancien ordinateur : produit hors exploitation

    def test_produits_financiers_comptes_en_revenus(self):
        r = self.ecran("annee", "2025")["analyse"]["blocs"]["revenu"]
        self.assertEqual(self.montants(r)["6950"], 1250)
        self.assertNotIn("6950", self.montants(self.ecran("annee", "2025")["analyse"]["blocs"]["depense"]))

    def test_non_classes_dits_et_hors_categories(self):
        e = self.ecran("mois", "2026-10")
        self.assertEqual(e["non_classes"], dict(nombre=1, montant=4500))
        self.assertEqual(self.ecran("mois", "2026-09")["non_classes"], dict(nombre=0, montant=0))
        self.assertNotIn("1099", {x.categorie for x in self.ls})
        self.assertTrue(all(x.categorie[0] in "345678" for x in self.ls))

    def test_couleur_stable_partout(self):
        vus = {}
        for genre, cles in (("mois", ["%04d-%02d" % am for am in fc.MOIS]), ("semestre", ["2024-S1", "2025-S2", "2026-S1"]), ("annee", ["2024", "2025", "2026"])):
            for k in cles:
                for b in self.ecran(genre, k)["analyse"]["blocs"].values():
                    for x in b["categories"] + b["negatives"] + b["disparues"]:
                        vus.setdefault((b["cote"], x["cle"]), set()).add(x["teinte"]["clair"])
        self.assertTrue(all(len(v) == 1 for v in vus.values()), {k: v for k, v in vus.items() if len(v) > 1})
        self.assertEqual(vus[("depense", "5000")], {C.PALETTE_CLAIR[0]}); self.assertEqual(vus[("depense", "6000")], {C.PALETTE_CLAIR[1]})
        self.assertEqual(vus[("revenu", "3400")], {C.PALETTE_CLAIR[0]})

    def test_premiere_periode_sans_comparaison_et_navigation_bornee(self):
        e = self.ecran("annee", "2024")
        self.assertIsNone(e["precedente"]); self.assertIsNone(e["precedente_nav"]); self.assertEqual(e["suivante"].cle, "2025")
        self.assertIsNone(e["analyse"]["blocs"]["depense"]["total_avant"])
        e = self.ecran("mois", "2026-11"); self.assertIsNone(e["suivante"])                # mois en cours : pas d'après
        self.assertEqual(self.ecran("mois", "2030-01")["periode"].cle, "2026-11")           # au-delà d'aujourd'hui : ramené au mois en cours
        self.assertEqual(self.ecran("annee", "2010")["periode"].cle, "2024")               # avant les données : ramené à la première année
        self.assertEqual(self.ecran("x", "zz")["periode"].cle, "2026"); self.assertEqual(self.ecran("mois", "zz")["periode"].cle, "2026-11")
        self.assertEqual(self.ecran("mois", "2025-05")["bascules"], {"annee": "2025", "semestre": "2025-S1", "mois": "2025-05"})

    def test_detail_d_une_categorie_et_d_autres(self):
        e = self.ecran("annee", "2024", voir="depense:6000")
        d = e["detail"]; self.assertEqual((d["cle"], d["montant"], len(d["lignes"])), ("6000", 2160000, 12))
        self.assertEqual(d["lignes"][0].date, "2024-12-01"); self.assertEqual(d["lignes"][0].libelle[:17], "Loyer bureau fict")
        e = self.ecran("annee", "2024", voir="depense:autres")
        self.assertEqual({x.categorie for x in e["detail"]["lignes"]}, set(e["analyse"]["blocs"]["depense"]["autres"]["cles"]))
        self.assertEqual(sum(x.montant for x in e["detail"]["lignes"]), e["analyse"]["blocs"]["depense"]["autres"]["montant"])
        self.assertIsNone(self.ecran("annee", "2024", voir="depense:9999")["detail"]); self.assertIsNone(self.ecran("annee", "2024", voir="n'importe quoi")["detail"])
        d = self.ecran("mois", "2026-04", voir="revenu:3400")["detail"]          # BILL-REVENUS-ENCAISSEMENT : l'encaissement (date de banque) et la facture qu'il règle
        x = next(x for x in d["lignes"] if "F-2026-03" in x.libelle)
        self.assertEqual((x.date, x.montant), ("2026-04-20", 600000)); self.assertIn("(versement 1 sur 2)", x.libelle)
        self.assertRegex(x.piece, r"^Relevé UBS du 20\.04\.2026, réf\. banque PAY-\d{4} ; facture F-2026-03 du 26\.03\.2026$")

    def test_lecture_seule_rien_n_est_ecrit_sauf_le_journal(self):
        def empreinte(p, sauf=()):
            c = sqlite3.connect(p)
            try:
                tables = [t for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name") if t not in sauf]
                return {t: hashlib.sha256(repr(c.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall()).encode()).hexdigest() for t in tables}
            finally: c.close()
        avant_fin, avant_bill = empreinte(self.fin, ("fin_journal",)), empreinte(self.db, ("audit", "web_sessions"))
        for g, k in (("annee", "2025"), ("mois", "2025-04"), ("semestre", "2026-S1")): self.ecran(g, k, voir="depense:autres")
        self.assertEqual(empreinte(self.fin, ("fin_journal",)), avant_fin); self.assertEqual(empreinte(self.db, ("audit", "web_sessions")), avant_bill)


# ============================================================================================================================================ 3. écran
class Ecran(_Jeu):
    def setUp(self):
        self._jour = mock.patch("app.billing_rules.local_today", return_value=date(2026, 11, 18)); self._jour.start()
        os.environ["FIN_ANNEE_ENABLED"] = "1"
        self.c = m.APP.test_client()
        self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self): self._jour.stop()

    def page(self, q=""):
        r = self.c.get("/fin-annee/categories" + q); self.assertEqual(r.status_code, 200)
        return html.unescape(r.get_data(as_text=True))

    def test_page_par_defaut_annee_en_cours_deux_blocs(self):
        h = self.page()
        for t in ("Revenus et dépenses par catégorie", "Revenus principaux", "Dépenses principales", 'id="catTitre">2026<', "Salaires", "Loyer"):
            self.assertIn(t, h)
        self.assertIn('<b aria-current="true">Année</b>', h); self.assertIn('href="/fin-annee/categories?genre=mois&p=2026-11"', h)
        self.assertIn('id="catPrec" aria-label="Période précédente : 2025"', h); self.assertNotIn('id="catSuiv"', h)
        self.assertIn('class="active" aria-current="page">Catégories</a>', h)
        self.assertIn('data-ecran="categories"', h)                                              # aide repliée de l'écran
        self.assertIn("1 mouvement UBS de cette période n'est pas encore classé", h)

    def test_valeurs_et_etiquettes_toujours_ecrites_a_cote_des_couleurs(self):
        h = self.page("?genre=annee&p=2024")
        tab = re.search(r'<table class="cat-t" id="catDepensesTable">.*?</table>', h, re.S).group(0)
        lignes = re.findall(r"<tr class=\"[^\"]*\" data-cle=\"([^\"]+)\">(.*?)</tr>", tab, re.S)
        self.assertEqual(len(lignes), 8)                                                          # 7 catégories + « Autres »
        for cle, ligne in lignes:
            self.assertRegex(ligne, r"--clair:#[0-9a-f]{6};--sombre:#[0-9a-f]{6}", cle)            # la couleur…
            self.assertRegex(ligne, "\\d[\\d\u202f]*,\\d\\d\u00a0CHF", cle); self.assertRegex(ligne, r"\d+,\d %", cle)      # … jamais seule : montant et part écrits
        self.assertIn("Autres (2 catégories)", tab); self.assertIn("Assurances-choses", tab)
        self.assertIn("Pas de comparaison : aucune donnée avant 2024.", h)
        self.assertRegex(h, r'role="img" aria-label="Répartition des dépenses en 2024 : Salaires 61,1 %')

    def test_mode_sombre_teintes_propres(self):
        h = self.page("?genre=mois&p=2025-04")
        self.assertIn(":where([data-theme=dark]) .cat-sw{background:var(--sombre)", h)
        self.assertIn("--sombre:%s" % C.PALETTE_SOMBRE[1], h)                                   # loyer, teinte sombre
        self.assertIn("Remboursements plus élevés que les dépenses", h)

    def test_comparaison_affichee(self):
        h = self.page("?genre=annee&p=2025")
        self.assertIn("par rapport à 2024", h); self.assertIn("Présentes en 2024 mais pas en 2025", h); self.assertIn("Prestations de tiers (sous-traitance) (%s)" % chf(900000), h)
        self.assertRegex(h, "↑</span> \\+[\\d\u202f]+,\\d\\d\u00a0CHF|↓</span> −[\\d\u202f]+,\\d\\d\u00a0CHF")

    def test_clic_categorie_detail_et_fermer(self):
        h = self.page("?genre=annee&p=2024")
        lien = re.search(r'href="(/fin-annee/categories\?genre=annee&p=2024&voir=depense:6000#catDetail)"', h)
        self.assertIsNotNone(lien)
        h = self.page("?genre=annee&p=2024&voir=depense:6000")
        det = re.search(r'<div id="catDetail".*?</div>\s*<p class="cat-sous">Un montant', h, re.S).group(0)
        self.assertIn("Loyer — 2024 : %s" % chf(2160000), det); self.assertEqual(det.count("Loyer bureau fictif"), 12); self.assertIn("Fermer le détail", det)
        h = self.page("?genre=mois&p=2024-01&voir=revenu:3400")
        self.assertIn("Encaissement d'une facture historique du 10.01.2024", h)

    def test_navigation_mois_semestre(self):
        h = self.page("?genre=semestre&p=2025-S1")
        self.assertIn('id="catTitre">1er semestre 2025<', h); self.assertIn("p=2024-S2", h); self.assertIn("p=2025-S2", h)
        h = self.page("?genre=mois&p=2025-08")
        self.assertIn("Aucun revenu en août 2025", h); self.assertIn("Aucune dépense en août 2025", h)
        h = self.page("?genre=mois&p=2026-03")
        self.assertIn('href="/fin-annee/categories?genre=mois&p=2025-03"', h)                    # années : même mois
        h = self.page("?genre=<script>&p=<b>")
        self.assertNotIn("<script>&", h)

    def test_journal_compteur_seulement(self):
        self.page("?genre=annee&p=2025")
        c = sqlite3.connect(self.fin)
        try: r = c.execute("SELECT action, compteur, empreinte FROM fin_journal ORDER BY id DESC LIMIT 1").fetchone()
        finally: c.close()
        self.assertEqual((r[0], r[1] > 0, r[2]), ("categories_ouvert", True, None))

    def test_garde_d_acces_et_drapeau(self):
        anon = m.APP.test_client()
        self.assertEqual(anon.get("/fin-annee/categories").status_code, 302)
        self.assertEqual(self.c.post("/fin-annee/categories").status_code, 405)
        os.environ.pop("FIN_ANNEE_ENABLED", None)
        try: self.assertEqual((self.c.get("/fin-annee/categories").status_code, anon.get("/fin-annee/categories").status_code), (404, 404))
        finally: os.environ["FIN_ANNEE_ENABLED"] = "1"

    def test_base_indisponible_message_clair(self):
        with mock.patch("app.fin_annee.categories.service.ecran", side_effect=sqlite3.OperationalError("x")):
            h = self.page()
        self.assertIn("Écran indisponible.", h); self.assertNotIn("Revenus principaux", h)


if __name__ == "__main__":
    unittest.main()
