"""BFA-PERF : garde-fous de non-régression des optimisations de vitesse des écrans « Fin d'année » (année chargée fictive : outils/generer_annee_chargee.py ; mesure complète : outils/mesurer_perf_fin_annee.py, tableau dans docs/FIN-ANNEE-PERF.md).
Une optimisation ne doit rien changer aux résultats : chaque raccourci est comparé à l'ANCIENNE façon de calculer (réécrite ici), et les listes très longues sont coupées à l'écran sans rien perdre. Données fictives, aucun réseau.
Run:  python -m unittest tests.test_fin_annee_perf"""
import gc, hashlib, html, io, json, os, re, shutil, socket, sqlite3, tempfile, time, unittest
from unittest import mock

os.environ.setdefault("APP_PASSWORD", "mot-de-passe-de-test-123"); os.environ.setdefault("SECRET_KEY", "k" * 40); os.environ.setdefault("COOKIE_SECURE", "0")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), "bfa-perf-test-boot.db"))
import app.app as m
from app import billing_rules as rules
from app.fin_annee.comptabilite import categorisation as cat, plan
from app.fin_annee.grandlivre import export as gl_export
from app.fin_annee.paiements import regles as pay, facturation
from outils import generer_annee_chargee as gen
from tests import fixtures_fin_annee as fx, fixtures_fin_annee_f2 as f2


def _ancien_numero_dans_texte(numero, texte):
    """Le calcul d'AVANT l'optimisation, tel qu'il était dans paiements/regles.py (motif compilé pour chaque appel, recherche sur chaque couple numéro/texte)."""
    k = rules.number_key(numero)
    if re.fullmatch(r"[0-9]{1,6}(?:-[0-9]{1,6}){1,2}", k): corps = "-".join("0*%d" % int(g) for g in k.split("-"))
    else: corps = re.escape(k)
    t = str(texte or "").replace("–", "-").replace("—", "-")
    t = pay._plat(t).upper()
    return bool(re.search(r"(?<![0-9A-Z/-])" + corps + r"(?![0-9A-Z/-])", t))


class Generateur(unittest.TestCase):
    def test_volume_et_determinisme(self):
        a = gen.mouvements(); b = gen.mouvements()
        self.assertEqual(len(a), 5000); self.assertEqual(a, b)
        fa = gen.factures(); self.assertEqual(len(fa), 600); self.assertEqual(fa, gen.factures())
        self.assertEqual(len({x["numero"] for x in fa}), 600)
        self.assertEqual(len({x["_ref"] for x in a}), 5000)
        self.assertEqual(min(x["date"] for x in a)[:4], "2024"); self.assertLessEqual(max(x["date"] for x in a), "2026-10-31")      # trois ans d'historique, jusqu'au dernier relevé d'octobre 2026

    def test_releves_identiques_d_un_appel_a_l_autre_et_plan_de_80_comptes(self):
        r1 = gen.camt_mensuels(); r2 = gen.camt_mensuels()
        self.assertEqual(len(r1), 34); self.assertEqual(r1, r2)
        self.assertEqual(hashlib.sha256(b"".join(o for _, o in r1)).hexdigest(), hashlib.sha256(b"".join(o for _, o in r2)).hexdigest())
        lignes = gen.csv_plan_80().decode("utf-8").strip().split("\n")
        # BILL-RC54-GL : le plan de départ a 63 comptes (5740 « IJM » ajouté) -> 63 + 18 = 81 (le jeu chargé reste le même ; le nom du test date du plan à 62)
        self.assertEqual(len(lignes) - 1, len(plan.lire_plan_pme()["comptes"]) + len(gen.COMPTES_AJOUTES)); self.assertEqual(len(lignes) - 1, 81)

    def test_aucune_donnee_reelle(self):
        src = open(gen.__file__, encoding="utf-8").read()
        for mot in ("http://", "https://", "requests", "urllib", "socket"): self.assertNotIn(mot, src)
        for x in gen.mouvements()[:200]: self.assertNotRegex(x["libelle"] + x["nom"], r"@|https?:|IBAN|CH\d\d ")      # rien qui ressemble à une adresse, un lien ou un vrai IBAN


class Equivalences(unittest.TestCase):
    def test_numero_dans_texte_comme_avant(self):
        numeros = [f["numero"] for f in gen.factures()[::7]] + ["2026-3", "12/2026", "ABC-12", "F 2026-0003", "2026-03", "0042", "2024-1-2", "É-7"]
        textes = ["Paiement facture %s merci" % n for n in numeros] + ["FACT. %s" % n.replace("-", "–") for n in numeros] + ["ref12%s" % n for n in numeros] + ["%s9" % n for n in numeros] + ["%s-1" % n for n in numeros] \
            + ["n°%s/" % n for n in numeros] + ["fäcture %s" % n.upper() for n in numeros] + ["", None, "2026 3", "2026--3", "202603", "facture 2026-0003 et 2026-3", "FACTURE É-7", "facture e-7"]
        textes += ["%s %s" % (x["libelle"], x["nom"]) for x in gen.mouvements()[:300]]
        n = 0
        for num in numeros:
            for t in textes:
                self.assertEqual(pay.numero_dans_texte(num, t), _ancien_numero_dans_texte(num, t), (num, t)); n += 1
        self.assertGreater(n, 10000)

    def test_plier_en_cache_donne_les_memes_textes(self):
        for s in ("", None, "  Ça  VA\tbien ", "Épicerie  de l'Étoile", "ÀÉÎÕÜ ñ ß ﬁ", "Loyer bureau", "a" * 500):
            self.assertEqual(cat.plier(s), cat.plier.__wrapped__(s))
        self.assertEqual(cat.plier("  Épicerie  "), "epicerie")

    def test_regle_regex_insensible_a_la_casse_et_champ_par_champ(self):
        r = cat.regle_depuis_dict(dict(id="r", priorite=10, type="regex", motif="^loyer", compte="6000"))
        from app.fin_annee.comptabilite import service as cs
        self.assertTrue(cat.regle_applicable(r, cs.Mvt("1", "LOYER mars", None, None, -1000)))
        self.assertTrue(cat.regle_applicable(r, cs.Mvt("1", "autre", "Loyer bureau", None, -1000)))
        self.assertFalse(cat.regle_applicable(r, cs.Mvt("1", "mon loyer", None, None, -1000)))
        for _ in range(3): self.assertTrue(cat.regle_applicable(r, cs.Mvt("1", "LOYER mars", None, None, -1000)))      # 2e appel : motif en cache, même réponse

    def test_export_excel_remet_le_ramasse_miettes_meme_en_cas_d_erreur(self):
        self.assertTrue(gc.isenabled())
        with self.assertRaises(Exception): gl_export.classeur({})
        self.assertTrue(gc.isenabled())
        gc.disable()
        try:
            with self.assertRaises(Exception): gl_export.classeur({})
            self.assertFalse(gc.isenabled())            # il ne rallume pas ce que l'appelant avait éteint
        finally: gc.enable()

    def test_rapprochement_gros_volume_reste_rapide_et_identique_pour_les_numeros(self):
        """1 000 paiements x 600 factures : avant, ~8 s de calcul (motif recompilé à chaque couple) ; maintenant une fraction de seconde. Borne large (temps CPU, pas le temps réel) pour ne pas être fragile."""
        tmp = tempfile.mkdtemp()
        try:
            billing = os.path.join(tmp, "t.db"); old = m.DB; m.DB = billing; m.init(); gen.generer_facturation(billing)
            try:
                fs = facturation.factures(billing); self.assertEqual(len(fs), 600); delai = facturation.delai_paiement(billing)
                mv = [dict(id=i, date=x["date"], montant_centimes=x["montant"], libelle=x["libelle"], contrepartie=x["nom"], reference=x["ref"]) for i, x in enumerate(gen.mouvements()[:1000], 1)]
                t = time.process_time(); a = pay.analyser(mv, fs, [], set(), delai); cpu = time.process_time() - t
            finally: m.DB = old
            self.assertLess(cpu, 3.0, "analyser a pris %.1f s de CPU" % cpu)
            self.assertEqual(set(a), {"auto", "a_verifier", "sans_piste", "du", "restant"})
            payes = [x for x in gen.mouvements()[:1000] if x["famille"] == "paiement"]
            self.assertGreater(len(payes), 50); self.assertGreater(len(a["auto"]), 0)      # les paiements portant le numéro de la facture sont bien reconnus
        finally: shutil.rmtree(tmp, ignore_errors=True)


class Coupures(unittest.TestCase):
    """Un écran n'affiche que les premières lignes d'une très longue liste (la page entière pèse des dizaines de Mo) ; les chiffres, eux, comptent tout ; « tout afficher » redonne tout."""
    def setUp(self):
        self._env = {k: os.environ.pop(k, None) for k in ("FIN_ANNEE_ENABLED", "FIN_ANNEE_DB_PATH", "QR_BILL_ENABLED", "INVOICE_CHECK_WORDS")}
        os.environ["INVOICE_CHECK_WORDS"] = ""; os.environ["FIN_ANNEE_ENABLED"] = "1"
        self.tmp = tempfile.mkdtemp(); self.db = os.path.join(self.tmp, "timebilling.db"); self.fin = os.path.join(self.tmp, "fin-annee.db"); os.environ["FIN_ANNEE_DB_PATH"] = self.fin
        self._db = m.DB; m.DB = self.db; m.init(); m.APP.config["TESTING"] = True; f2.base_facturation(self.db)
        self._sock = socket.socket.connect
        def refuse(*a, **k): raise AssertionError("accès réseau interdit")
        socket.socket.connect = refuse
        self.c = m.APP.test_client(); self.assertEqual(self.c.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code, 302)

    def tearDown(self):
        socket.socket.connect = self._sock; m.DB = self._db; shutil.rmtree(self.tmp, ignore_errors=True)
        for k in ("FIN_ANNEE_DB_PATH", "FIN_ANNEE_ENABLED"): os.environ.pop(k, None)
        for k, v in self._env.items():
            if v is not None: os.environ[k] = v

    def importer(self, ecritures):
        self.c.post("/fin-annee/releves/compte", data={"iban": fx.IBAN_ESPACES})
        r = self.c.post("/fin-annee/releves/importer", data={"releve": (io.BytesIO(fx.camt(fx.stmt(ecritures, 100000, "2026-09-01", "2026-09-30"))), "r.xml")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200); self.assertNotIn("Relevé refusé", r.get_data(as_text=True))

    def lignes(self, page, table_id):
        bloc = page.split('id="%s"' % table_id, 1)[1].split("</table>", 1)[0]
        return len(re.findall(r'<tr><td class="nw" data-label="Date">', bloc))

    def sql(self, q, a=()):
        c = sqlite3.connect(self.fin)
        try: return c.execute(q, a).fetchall()
        finally: c.close()

    def test_paiements_50_premieres_lignes_puis_tout(self):
        n = 120; self.importer([fx.ecriture("2026-09-%02d" % (1 + i % 28), 10000 + i, "Virement inconnu %03d" % i, "Payeur Fictif %03d" % i, ref_banque="PQ-%03d" % i) for i in range(n)])
        a_relier = self.sql("SELECT COUNT(*) FROM fin_mouvement WHERE montant_centimes>0")[0][0]; self.assertEqual(a_relier, n)
        page = html.unescape(self.c.get("/fin-annee/paiements").get_data(as_text=True))
        self.assertEqual(self.lignes(page, "listeAFaire"), 50); self.assertIn('id="finListeCoupee"', page); self.assertIn("50 premiers paiements sur %d" % n, page)
        self.assertIn("tout=1", page)
        tout = html.unescape(self.c.get("/fin-annee/paiements?tout=1").get_data(as_text=True))
        self.assertEqual(self.lignes(tout, "listeAFaire"), n); self.assertNotIn('id="finListeCoupee"', tout)

    def test_paiements_liste_courte_non_coupee(self):
        self.importer([fx.ecriture("2026-09-%02d" % (1 + i), 10000 + i, "Virement inconnu %03d" % i, "Payeur Fictif %03d" % i, ref_banque="PC-%03d" % i) for i in range(5)])
        page = html.unescape(self.c.get("/fin-annee/paiements").get_data(as_text=True))
        self.assertEqual(self.lignes(page, "listeAFaire"), 5); self.assertNotIn('id="finListeCoupee"', page)

    def test_comptes_100_premiers_mouvements_puis_tout(self):
        n = 150; self.importer([fx.ecriture("2026-09-%02d" % (1 + i % 28), -(1500 + 7 * i), "Achat Zorglub %03d" % i, "Zorglub Fictif %03d" % i, ref_banque="CQ-%03d" % i) for i in range(n)])
        self.c.post("/fin-annee/comptes/classer"); att = self.sql("SELECT COUNT(*) FROM fin_categorisation WHERE etat='a_valider'")[0][0]; self.assertEqual(att, n)
        page = html.unescape(self.c.get("/fin-annee/comptes").get_data(as_text=True))
        self.assertEqual(self.lignes(page, "listeAValider"), 100); self.assertIn('id="finFileCoupee"', page); self.assertIn("À valider (%d)" % n, page)
        tout = html.unescape(self.c.get("/fin-annee/comptes?tout=1").get_data(as_text=True))
        self.assertEqual(self.lignes(tout, "listeAValider"), n); self.assertNotIn('id="finFileCoupee"', tout)

    def test_comptes_liste_des_comptes_inchangee_dans_les_listes_deroulantes(self):
        self.importer([fx.ecriture("2026-09-%02d" % (1 + i), -(1500 + i), "Achat Zorglub %03d" % i, "Zorglub Fictif %03d" % i, ref_banque="CL-%03d" % i) for i in range(3)])
        self.c.post("/fin-annee/comptes/classer")
        page = html.unescape(self.c.get("/fin-annee/comptes").get_data(as_text=True))
        selects = re.findall(r'<select id="cmpt\d+" name="compte">(.*?)</select>', page, re.S); self.assertEqual(len(selects), 3)
        self.assertEqual(len(set(selects)), 1); self.assertGreater(selects[0].count("<option"), 20); self.assertIn("— choisir —", selects[0])
        utilises = {r[0] for r in self.sql("SELECT numero FROM fin_compte WHERE utilise=1")}
        self.assertEqual(set(re.findall(r'<option value="(\d+)">', selects[0])), utilises)


if __name__ == "__main__":
    unittest.main()
