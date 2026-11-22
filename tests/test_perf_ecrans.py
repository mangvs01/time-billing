"""BILL-PERF (2026-11-20) : générateur de base fictive chargée, outil de mesure des écrans, index de performance.
Données synthétiques seulement ; rien n'est écrit hors du dossier jetable des tests."""
import hashlib, json, os, sqlite3, subprocess, sys, tempfile, unittest
from decimal import Decimal

from tests.test_import import Base
import app.app as m
from app import billing_rules as rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "outils"))
import generer_base_perf as gen, mesurer_ecrans as mes          # noqa: E402


def empreinte(chemin):
    """toutes les colonnes de toutes les tables sauf les horodatages que SQLite remplit avec l'horloge de la machine (created_at, updated_at) et le journal de session"""
    c = sqlite3.connect(chemin); out = {}
    try:
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('web_sessions','login_failures','kept_forms','auth_credentials','sqlite_sequence','audit') ORDER BY name").fetchall():
            cols = [r[1] for r in c.execute(f"PRAGMA table_info([{t}])") if r[1] not in ("created_at", "updated_at")]
            sel = ",".join(f"[{x}]" for x in cols); h = hashlib.sha256(); n = 0
            for r in c.execute(f"SELECT {sel} FROM [{t}] ORDER BY {sel}"):
                h.update(json.dumps([x.hex() if isinstance(x, bytes) else x for x in r], default=repr).encode()); n += 1
            out[t] = (n, h.hexdigest())
    finally: c.close()
    return out


class Plan(unittest.TestCase):
    def test_charge_demandee_a_l_echelle_1(self):
        p = gen.planifier(1.0, 20261120)
        self.assertEqual(len(p["mandats"]), 120); self.assertEqual(p["n_clients"], 30)
        self.assertEqual(len({mm["client"] for mm in p["mandats"]}), 30)
        self.assertEqual(sum(len(mm["saisies"]) for mm in p["mandats"]), 3000)
        em = p["emissions"]
        self.assertEqual(len(em), 600)
        self.assertEqual(sum(1 for e in em if e.get("brouillon")), 30)
        self.assertEqual(sum(1 for e in em if e.get("avoir")), 80)
        self.assertEqual(sum(1 for e in em if e.get("avoir_brouillon")), 8)
        debut = min(mm["start"] for mm in p["mandats"]); fin = max(e["date"] for e in em)
        self.assertGreaterEqual((fin - debut).days, 365 * 2.8)          # trois ans de données

    def test_meme_graine_meme_plan_graine_differente_autre_plan(self):
        def vue(p): return json.dumps([[mm["name"], mm["rate"], [(str(s["date"]), s["hours"], s["description"]) for s in mm["saisies"]]] for mm in p["mandats"]]
                                      + [[str(e["from"]), str(e["to"]), e["hours"], e.get("avoir"), e.get("brouillon")] for e in p["emissions"]], default=str)
        a, b, c = vue(gen.planifier(0.2, 7)), vue(gen.planifier(0.2, 7)), vue(gen.planifier(0.2, 8))
        self.assertEqual(a, b); self.assertNotEqual(a, c)

    def test_chaque_periode_facturee_porte_des_saisies_multiples_de_deux_heures(self):
        for mm in gen.planifier(0.2, 3)["mandats"]:
            for s in mm["saisies"]: self.assertEqual(s["hours"] % 2, 0)
            for e in [e for e in gen.planifier(0.2, 3)["emissions"] if e["mandat"] == mm["i"]]: self.assertGreater(e["hours"], 0)


class Generation(unittest.TestCase):
    """Génère deux fois une toute petite base (échelle 0,02 : 2 mandats, 60 saisies, 12 factures) dans deux dossiers neufs : mêmes lignes métier, mêmes octets de PDF figés ; toutes les factures passent par l'application."""
    def lancer(self, out, *extra):
        return subprocess.run([sys.executable, "-I", os.path.join(ROOT, "outils", "generer_base_perf.py"), "--out", out, "--echelle", "0.02", *extra], capture_output=True, text=True, timeout=300)

    def test_deterministe_et_valide(self):
        w = tempfile.mkdtemp(); a, b = os.path.join(w, "a"), os.path.join(w, "b")
        ra, rb = self.lancer(a), self.lancer(b)
        self.assertEqual(ra.returncode, 0, ra.stdout + ra.stderr); self.assertEqual(rb.returncode, 0, rb.stdout + rb.stderr)
        ea, eb = empreinte(os.path.join(a, "timebilling.db")), empreinte(os.path.join(b, "timebilling.db"))
        self.assertEqual(ea, eb)                                      # pdf_sha256 compris : rl_config.invariant=1 pendant la génération
        c = sqlite3.connect(os.path.join(a, "timebilling.db"))
        try:
            n = lambda q: c.execute(q).fetchone()[0]
            self.assertEqual(n("SELECT COUNT(*) FROM projects"), 2); self.assertEqual(n("SELECT COUNT(*) FROM entries"), 60)
            self.assertEqual(n("SELECT COUNT(*) FROM invoices WHERE status='issued'") + n("SELECT COUNT(*) FROM invoices WHERE status='draft'"), n("SELECT COUNT(*) FROM invoices"))
            self.assertEqual(n("SELECT COUNT(*) FROM invoice_snapshots"), n("SELECT COUNT(*) FROM invoices WHERE status='issued'"))       # chaque facture émise a son PDF figé
            self.assertGreater(n("SELECT COUNT(*) FROM credit_notes"), 0)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok"); self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(n("SELECT COUNT(*) FROM invoices WHERE status='issued' AND issued_at IS NULL"), 0)
        finally: c.close()

    def test_refuse_un_dossier_dans_le_depot_ou_non_vide(self):
        r = self.lancer(os.path.join(ROOT, "perf-sortie-interdite"))
        self.assertEqual(r.returncode, 2); self.assertIn("hors du dépôt", r.stderr); self.assertFalse(os.path.exists(os.path.join(ROOT, "perf-sortie-interdite")))
        w = tempfile.mkdtemp(); open(os.path.join(w, "x"), "w").close()
        r = self.lancer(w); self.assertEqual(r.returncode, 2); self.assertIn("pas vide", r.stderr)
        r = self.lancer("/opt/perf-interdit"); self.assertEqual(r.returncode, 2)


class Outil(unittest.TestCase):
    def test_normalisation_neutralise_nonce_et_pdf_mais_rien_d_autre(self):
        a = b'<script nonce="abc123">x</script><input name="new_uid" value="aaaaaaaaaaaa"><p>1 234,50</p>'
        b = b'<script nonce="zzz999">x</script><input name="new_uid" value="bbbbbbbbbbbb"><p>1 234,50</p>'
        self.assertEqual(mes.normaliser(a), mes.normaliser(b))
        self.assertNotEqual(mes.normaliser(a), mes.normaliser(b.replace(b"234,50", b"234,51")))
        p1 = b"%PDF-1.4\n/CreationDate (D:20261120100000+00'00') /ID [<AA11> <BB22>] body"
        p2 = b"%PDF-1.4\n/CreationDate (D:20250101000000+00'00') /ID [<CC33> <DD44>] body"
        self.assertEqual(mes.normaliser_pdf(p1), mes.normaliser_pdf(p2)); self.assertNotEqual(mes.normaliser_pdf(p1), mes.normaliser_pdf(p2 + b"x"))

    def test_comparer_signale_une_reponse_differente(self):
        d = tempfile.mkdtemp()
        def rapport(emp):
            return {"ecrans": [{"url": "/x", "libelle": "x", "statut": 200, "empreinte": emp, "mur_ms_med": 1, "cpu_ms_med": 1, "requetes": 1}], "empreinte_metier": {"t": [1, "a"]},
                    "empreinte_source": {"t": [1, "a"]}, "empreinte_apres_emissions": {"t": [1, "a"]}, "phase_ecriture": []}
        for nom, emp in (("a", "aaaa"), ("b", "aaaa"), ("c", "bbbb")): json.dump(rapport(emp), open(os.path.join(d, nom + ".json"), "w"))
        self.assertEqual(mes.comparer(os.path.join(d, "a.json"), os.path.join(d, "b.json")), 0)
        self.assertEqual(mes.comparer(os.path.join(d, "a.json"), os.path.join(d, "c.json")), 2)

    def test_la_mesure_refuse_un_chemin_dans_le_depot(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "outils", "mesurer_ecrans.py"), "--db", "/nulle/part.db", "--json", os.path.join(ROOT, "x.json")], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0); self.assertIn("refusé", r.stdout + r.stderr); self.assertFalse(os.path.exists(os.path.join(ROOT, "x.json")))


class Memo(unittest.TestCase):
    """Les fonctions d'affichage mémoïsées (rules.memo) rendent exactement ce que rend la fonction d'origine, pour toute valeur, même inattendue."""
    VALEURS = [None, "", 0, 1, 1.0, True, -3.14159, 1234567.891, 0.005, 0.015, "1234.5", "abc", Decimal("1.10"), Decimal("-0.004"), 10 ** 12, float("1e-7"),
               "2026-10-03", "2026-10-03T13:13:26", "2026-03-29 00:59:59", "2026-03-29T01:00:00", "2026-10-25T00:30:00", "2026-10-25T01:00:00", "2026-13-45", "  2026-01-01  ", ["2026-01-01"], {"a": 1}]

    def meme_resultat(self, f, *args):
        brut = f.__wrapped__
        for v in self.VALEURS:
            try: attendu = ("ok", brut(v, *args), type(brut(v, *args)))
            except Exception as e: attendu = ("err", type(e), None)
            for _ in range(2):                         # 1er appel : calcul ; 2e : cache
                try: obtenu = ("ok", f(v, *args), type(f(v, *args)))
                except Exception as e: obtenu = ("err", type(e), None)
                self.assertEqual(obtenu, attendu, (f.__name__, v))

    def test_fonctions_de_billing_rules(self):
        for f in (rules.fr_num, rules.fr_g, rules.fr_ts, rules.to_zurich): self.meme_resultat(f)
        self.meme_resultat(rules.fr_num, 4); self.meme_resultat(rules.fr_num, 0)

    def test_fonctions_de_l_application(self):
        for f in (m.ts_html, m.fr_days2, m.fr_exact): self.meme_resultat(f)
        self.meme_resultat(m.fr_exact, 4)
        self.assertEqual(str(m.ts_html("2026-10-03T13:13:26")), '<time datetime="2026-10-03T13:13:26Z" title="UTC 2026-10-03T13:13:26">03.10.2026 à 15:13:26</time>')

    def test_le_type_distingue_les_cles_et_le_cache_sert(self):
        rules.fr_num.cache_clear(); h0 = rules.fr_num.cache_info().hits
        rules.fr_num(1); rules.fr_num(1.0); rules.fr_num(Decimal("1")); self.assertEqual(rules.fr_num.cache_info().hits, h0)       # trois types, trois calculs
        rules.fr_num(1); rules.fr_num(1.0); self.assertEqual(rules.fr_num.cache_info().hits, h0 + 2)
        self.assertEqual(rules.fr_num(1234.5), "1\u202f234,50")

    def test_pas_de_cache_des_exceptions(self):
        with self.assertRaises(Exception): rules.fr_num("abc")
        with self.assertRaises(Exception): rules.fr_num("abc")
        rules.fr_num.cache_clear(); n0 = rules.fr_num.cache_info().currsize
        with self.assertRaises(Exception): rules.fr_num("abc")
        self.assertEqual(rules.fr_num.cache_info().currsize, n0)       # l'échec n'est pas mémorisé


class Index(Base):
    NOMS = ("idx_entries_project_date", "idx_invoices_project_status", "idx_audit_event")

    def noms(self): return {r["name"] for r in self.sql("SELECT name FROM sqlite_master WHERE type='index'")}

    def test_les_index_existent_apres_init_et_init_reste_idempotent(self):
        for n in self.NOMS: self.assertIn(n, self.noms())
        m.init(); m.init()
        self.assertEqual(sum(1 for r in self.sql("SELECT name FROM sqlite_master WHERE type='index'") if r["name"] in self.NOMS), 3)

    def test_une_base_ancienne_sans_les_index_les_recoit_au_demarrage_sans_toucher_aux_donnees(self):
        pid = self.project("Mandat index")
        self.c.post("/entry", data={"work_date": "2026-03-02", "project_id": str(pid), "entry_mode": "duration", "manual_hours": "3", "description": "x"})
        avant = {t: self.sql(f"SELECT * FROM {t}") for t in ("entries", "projects", "invoices")}
        cx = sqlite3.connect(self.db)
        for n in self.NOMS: cx.execute(f"DROP INDEX {n}")
        cx.commit(); cx.close()
        self.assertFalse(set(self.NOMS) & self.noms())
        m.init()
        for n in self.NOMS: self.assertIn(n, self.noms())
        for t, rows in avant.items(): self.assertEqual([tuple(r) for r in rows], [tuple(r) for r in self.sql(f"SELECT * FROM {t}")])

    def test_le_planificateur_utilise_les_index(self):
        plan = lambda q: " | ".join(r["detail"] for r in self.sql("EXPLAIN QUERY PLAN " + q))
        self.assertIn("idx_entries_project_date", plan("SELECT COALESCE(SUM(hours),0) FROM entries WHERE project_id=1 AND work_date<='2026-12-31'"))
        self.assertIn("idx_entries_project_date", plan("SELECT MIN(work_date) FROM entries WHERE project_id=1"))
        self.assertIn("idx_invoices_project_status", plan("SELECT MAX(period_to) FROM invoices WHERE project_id=1 AND status='issued'"))
        self.assertIn("idx_audit_event", plan("SELECT 1 FROM audit a WHERE a.event IN ('entry_row_updated','entry_row_deleted')"))

    def test_les_pages_donnent_la_meme_reponse_avec_et_sans_index(self):
        """Un index ne change aucun résultat : mandat, saisies, facture émise, tableau de bord identiques octet pour octet (nonce neutralisé), avec puis sans les index."""
        pid = self.project("Mandat comparaison")
        for d, h in (("2026-02-03", "4"), ("2026-02-10", "6"), ("2026-03-05", "2")):
            self.c.post("/entry", data={"work_date": d, "project_id": str(pid), "entry_mode": "duration", "manual_hours": h, "description": "travail " + d})
        self.issue_invoice(pid, "2026-02-01", "2026-02-28", qty="1.25")
        urls = ["/?tab=dashboard", "/?tab=archive", "/?tab=mandates", "/entries", f"/entries?project={pid}", "/calendrier"]
        def pages(): return {u: mes.normaliser(self.c.get(u).get_data()) for u in urls}
        pages()                                                       # consomme l'état de session de la saisie (date proposée, messages) : seules les passes suivantes se comparent
        avec = pages()
        cx = sqlite3.connect(self.db)
        for n in self.NOMS: cx.execute(f"DROP INDEX {n}")
        cx.commit(); cx.close()
        sans = pages()
        self.assertEqual(avec, sans)


if __name__ == "__main__":
    unittest.main()
