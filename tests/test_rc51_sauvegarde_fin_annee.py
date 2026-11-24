"""rc51 — choix n° 2 du propriétaire (24/11/2026, page « fin-annee-activation ») : la copie de chaque nuit (procedure/backup-quotidien.sh) copie AUSSI la base séparée de
Fin d'année, /data/fin-annee.db, SI elle existe : même API de sauvegarde SQLite, mêmes contrôles (integrity_check, foreign_key_check), droits 600, empreintes SHA256SUMS, même rétention
(30 quotidiennes, 12 mensuelles), dans un dossier À PART ($BACKUP_BASE/fin-annee/…) ; choix n° 1 : rien n'est envoyé hors du serveur (backup-offsite.sh inchangé).

Le script est joué pour de vrai sur une COPIE de procedure/ dans un dossier temporaire (mêmes réglages que tests/test_procedure_guard.py : fichier d'approbation de test, configuration
fictive), avec un FAUX `docker` qui exécute le code Python du script sur un dossier de données jetable (« /data » remplacé par ce dossier) : aucun conteneur, aucun /opt, aucun /etc
réel, aucune base réelle (bases fictives créées ici), aucun réseau.   Run:  python -m unittest tests.test_rc51_sauvegarde_fin_annee"""
import hashlib, os, re, sqlite3, stat, sys, time, unittest

from tests import test_procedure_guard as G

REPO = G.REPO

FAUX_DOCKER = r'''#!/bin/bash
# faux docker : journalise, puis joue « exec … python - » et « cp » sur le dossier $FAKE_DATA (à la place du volume /data du conteneur)
echo "docker $*" >> "$FAKE_DOCKER_LOG"
case "$1" in
  exec) shift; while [ "${1:0:1}" = - ]; do shift; done; shift          # options (-i, -u …) puis le nom du conteneur
    case "$1" in
      python) sed "s#/data/#$FAKE_DATA/#g" | "$FAKE_PYTHON" -I -; exit $? ;;
      rm) shift; for a in "$@"; do case "$a" in /data/*) rm -f -- "$FAKE_DATA/${a#/data/}" ;; esac; done; exit 0 ;;
    esac; exit 0 ;;
  cp) src=${2#*:}; cp -- "$FAKE_DATA/${src#/data/}" "$3"; exit $? ;;
esac
exit 0
'''
FAUX_DATE_PREMIER = '#!/bin/bash\n[ "$*" = "-u +%d" ] && { echo 01; exit 0; }\nexec /bin/date "$@"\n'      # « date -u +%d » répond 01 (premier du mois) ; le reste = vrai date


def sha(p):
    with open(p, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


def contenu(p):
    """Toutes les lignes de toutes les tables (copie fidèle = même contenu)."""
    c = sqlite3.connect("file:%s?mode=ro" % p, uri=True)
    try: return list(c.iterdump())
    finally: c.close()


class SauvegardeFinAnnee(G.Base):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.bin, "docker"), "w") as f: f.write(FAUX_DOCKER)
        os.chmod(os.path.join(self.bin, "docker"), 0o755)
        self.data = os.path.join(self.td, "data"); os.makedirs(self.data, mode=0o700)
        c = sqlite3.connect(os.path.join(self.data, "timebilling.db")); c.execute("CREATE TABLE invoices(id INTEGER PRIMARY KEY, number TEXT)"); c.execute("INSERT INTO invoices(number) VALUES('F-FICTIVE-1')"); c.commit(); c.close()
        self.fin = os.path.join(self.data, "fin-annee.db")
        self.fd = os.path.join(self.backups, "fin-annee", "quotidiennes"); self.fm = os.path.join(self.backups, "fin-annee", "mensuelles")
        self.approve()

    def lancer(self):
        return self.run_script("backup-quotidien.sh", self.prod, env={"FAKE_DATA": self.data, "FAKE_PYTHON": sys.executable})

    def base_fin_fictive(self):
        from app.fin_annee import schema
        from app.fin_annee.grandlivre import service as gl
        from app.fin_annee.tresorerie import service as ts
        schema.migrate(self.fin); gl.regler_cout_horaire(self.fin, 0)
        self.assertEqual(ts.ajouter_echeance_fiscale(self.fin, "acompte", 2026, "2026-12-15", 320000, "Acompte fictif n° 1"), "ok")

    def fichiers(self, d, motif=r"\.db$"): return sorted(f for f in os.listdir(d) if re.search(motif, f)) if os.path.isdir(d) else []

    # -------------------------------------------------------------------------------------------------------------------------------------------------
    def test_sans_fin_annee_db_rien_n_est_copie_ni_cree(self):
        r = self.lancer(); self.ran(r)
        self.assertIn("fin-annee.db absente du volume", r.stdout + r.stderr)
        self.assertEqual(len(self.fichiers(os.path.join(self.backups, "quotidiennes"), r"^timebilling-.*\.db$")), 1)          # la sauvegarde de facturation, comme avant
        self.assertFalse(os.path.exists(os.path.join(self.backups, "fin-annee")), "aucun dossier Fin d'année tant que le module n'a jamais été allumé")
        self.assertFalse(os.path.exists(self.fin), "le script ne crée jamais fin-annee.db")
        self.assertEqual(sorted(os.listdir(self.data)), ["timebilling.db"], "aucun fichier temporaire laissé dans le volume")

    def test_fin_annee_db_copiee_verifiee_dans_un_dossier_a_part(self):
        self.base_fin_fictive(); avant = sha(self.fin)
        r = self.lancer(); self.ran(r)
        copies = self.fichiers(self.fd)
        self.assertEqual(len(copies), 1, r.stdout + r.stderr); self.assertRegex(copies[0], r"^fin-annee-\d{8}T\d{6}Z\.db$")
        copie = os.path.join(self.fd, copies[0])
        self.assertEqual(contenu(copie), contenu(self.fin), "copie fidèle (toutes les tables)")
        self.assertIn("Acompte fictif n° 1", "\n".join(contenu(copie)))
        self.assertEqual(stat.S_IMODE(os.stat(copie).st_mode), 0o600)
        for d in (os.path.join(self.backups, "fin-annee"), self.fd, self.fm): self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700, d)
        sums = open(os.path.join(self.fd, "SHA256SUMS")).read().split()
        self.assertEqual(sums, [sha(copie), copies[0]]); self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.fd, "SHA256SUMS")).st_mode), 0o600)
        self.assertEqual(sha(self.fin), avant, "la base d'origine n'est pas modifiée")
        self.assertIn("sauvegarde Fin d'année", r.stdout + r.stderr)
        q = os.listdir(os.path.join(self.backups, "quotidiennes"))
        self.assertEqual([f for f in q if f.endswith(".db")], self.fichiers(os.path.join(self.backups, "quotidiennes"), r"^timebilling-.*\.db$"))   # rien de Fin d'année parmi les copies de facturation
        self.assertFalse([f for f in q if "fin" in f], q)                                                                                       # (00-prerequis, verifier-sauvegarde, cron, offsite les lisent)
        self.assertEqual(sorted(os.listdir(self.data)), ["fin-annee.db", "timebilling.db"], "fichiers temporaires du volume supprimés")
        self.assertTrue(any("rm -f /data/.backup-auto.db /data/.backup-fin-auto.db" in c for c in self.calls()))

    def test_retention_30_quotidiennes_et_12_mensuelles_et_empreintes_propres(self):
        self.base_fin_fictive(); os.makedirs(self.fd); os.makedirs(self.fm); t0 = time.time() - 90 * 86400; lignes = []
        for i in range(35):                                                       # 35 anciennes copies quotidiennes, de la plus vieille à la plus récente
            n = "fin-annee-202608%02dT021700Z.db" % (i % 28 + 1) if i < 28 else "fin-annee-202609%02dT021700Z.db" % (i - 27)
            p = os.path.join(self.fd, n); open(p, "wb").write(b"ancienne copie %d" % i); os.utime(p, (t0 + i * 3600, t0 + i * 3600)); lignes.append("%s  %s\n" % (sha(p), n))
        open(os.path.join(self.fd, "SHA256SUMS"), "w").write("".join(lignes))
        for i in range(14):
            p = os.path.join(self.fm, "fin-annee-20%02d%02d.db" % (24 + i // 12, i % 12 + 1)); open(p, "wb").write(b"mensuelle %d" % i); os.utime(p, (t0 + i * 60, t0 + i * 60))
        r = self.lancer(); self.ran(r)
        rest = self.fichiers(self.fd); self.assertEqual(len(rest), 30, r.stdout + r.stderr)
        self.assertEqual(len([f for f in rest if f.startswith("fin-annee-2026") and not f.startswith(("fin-annee-202608", "fin-annee-202609"))]), 1, "la copie du jour est gardée")
        self.assertFalse(os.path.exists(os.path.join(self.fd, "fin-annee-20260801T021700Z.db")), "les plus vieilles sont effacées")
        self.assertEqual(len(self.fichiers(self.fm)), 12)
        sums = [l.split()[1] for l in open(os.path.join(self.fd, "SHA256SUMS")) if l.strip()]
        self.assertEqual(sorted(sums), rest, "SHA256SUMS : seulement les copies restantes, lignes d'origine conservées")
        self.assertEqual(len(self.fichiers(os.path.join(self.backups, "quotidiennes"), r"^timebilling-.*\.db$")), 1, "la rétention de facturation ne voit pas les copies Fin d'année")

    def test_copie_mensuelle_le_premier_du_mois(self):
        self.base_fin_fictive()
        with open(os.path.join(self.bin, "date"), "w") as f: f.write(FAUX_DATE_PREMIER)
        os.chmod(os.path.join(self.bin, "date"), 0o755)
        r = self.lancer(); self.ran(r)
        mens = self.fichiers(self.fm); self.assertEqual(len(mens), 1, r.stdout + r.stderr); self.assertRegex(mens[0], r"^fin-annee-\d{6}\.db$")
        self.assertEqual(contenu(os.path.join(self.fm, mens[0])), contenu(self.fin))
        self.assertEqual(len(self.fichiers(os.path.join(self.backups, "mensuelles"), r"^timebilling-")), 1, "la copie mensuelle de facturation, comme avant")

    def test_controles_d_integrite_un_echec_garde_la_sauvegarde_de_facturation(self):
        cas = {"fichier illisible": lambda: open(self.fin, "wb").write(b"pas une base sqlite" * 64)}
        def cle_orpheline():
            self.base_fin_fictive(); c = sqlite3.connect(self.fin); c.execute("PRAGMA foreign_keys=OFF")
            c.execute("INSERT INTO fin_mouvement(import_id,position,date,valeur,montant_centimes,devise,libelle,cle_dedup,rang) VALUES(999,1,'2026-01-05','2026-01-05',100,'CHF','fictif','k',1)"); c.commit(); c.close()
        cas["clé étrangère orpheline"] = cle_orpheline
        for nom, abimer in cas.items():
            with self.subTest(nom):
                for d in (self.backups,):
                    if os.path.isdir(d): __import__("shutil").rmtree(d)
                if os.path.exists(self.fin): os.remove(self.fin)
                abimer(); self.reset_calls(); r = self.lancer()
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn("fin-annee.db impossible", r.stdout + r.stderr)
                q = os.path.join(self.backups, "quotidiennes"); billing = self.fichiers(q, r"^timebilling-.*\.db$")
                self.assertEqual(len(billing), 1, "la sauvegarde de facturation du jour, déjà vérifiée, est conservée")
                self.assertEqual(open(os.path.join(q, "SHA256SUMS")).read().split()[0], sha(os.path.join(q, billing[0])))
                self.assertEqual(self.fichiers(self.fd), [], "aucune copie Fin d'année non vérifiée laissée")
                self.assertEqual(sorted(os.listdir(self.data)), ["fin-annee.db", "timebilling.db"], "fichier temporaire du volume supprimé")

    def test_rien_n_est_envoye_hors_du_serveur(self):
        """Choix n° 1 : le disque du serveur n'est pas chiffré -> fin-annee.db ne part PAS dans la copie distante. backup-offsite.sh n'accepte que quotidiennes/timebilling-*.db."""
        off = open(os.path.join(REPO, "procedure", "backup-offsite.sh"), encoding="utf-8").read()
        self.assertNotIn("fin-annee", off); self.assertNotIn("fin_annee", off)
        self.assertIn("EXPECTED_DIR=/root/backups/time-billing-v9-prod/quotidiennes", off)
        for nom in ("cron-sauvegarde.example", "backup-offsite.example.conf", "verifier-sauvegarde.sh"):
            self.assertNotIn("fin-annee", open(os.path.join(REPO, "procedure", nom), encoding="utf-8").read(), nom)

    def test_le_script_modifie_doit_etre_re_approuve(self):
        """La garde lie l'exception « sauvegarde » au CONTENU du script : la version rc51 ne tourne sans CONFIRM_PROD qu'après une nouvelle approbation (approuver-sauvegarde.sh)."""
        lignes = open(self.approvals).read().splitlines()
        with open(self.approvals, "w") as f: f.write("\n".join(("0" * 64 + "  backup-quotidien.sh") if l.endswith("  backup-quotidien.sh") else l for l in lignes) + "\n")    # empreinte de l'ancienne version
        self.blocked(self.lancer())


if __name__ == "__main__":
    unittest.main()
