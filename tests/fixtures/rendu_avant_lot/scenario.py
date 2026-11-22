#!/usr/bin/env python3
"""BILL-RC49-FINAL : rendu des écrans principaux sur un jeu de données FICTIF, horloge figée au 20/11/2026.

Usage : python -I scenario.py RACINE_DU_CODE DOSSIER_DE_SORTIE
  RACINE_DU_CODE : dossier qui contient « app/ » (ce dépôt, ou un export de `git archive <commit>` : c'est ainsi que les fichiers de référence ont été produits avec le code d'AVANT le lot
                   « affaires / paiements », commit 5daeed2 = 9.2-rc49 sans le lot).
  DOSSIER_DE_SORTIE : nouveau ou vide ; reçoit une page normalisée par écran (.html), l'empreinte SHA-256 des PDF (.pdf.sha256) et la liste des fichiers.
Les variables AFFAIRES_PAIEMENTS_* sont laissées telles que l'appelant les a posées (absentes = drapeau éteint). La base est créée dans un dossier temporaire jetable ; aucune donnée réelle.
Normalisation : nonce de sécurité et identifiants de formulaire neutralisés ; numéro de version remplacé par « 9.2-rcNN » (le rendu doit être le même « à la version près »)."""
import hashlib, os, re, shutil, sqlite3, sys, tempfile
from datetime import date, datetime

CODE, OUT = os.path.realpath(sys.argv[1]), sys.argv[2]
os.makedirs(OUT, exist_ok=True)
if os.listdir(OUT): sys.exit("dossier de sortie non vide : " + OUT)
work = tempfile.mkdtemp(prefix="rendu-avant-lot-")
DB = os.path.join(work, "timebilling.db")
os.environ.update({"SECRET_KEY": "2" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": DB})
for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY", "SESSION_HOURS", "EXTERNAL_INVOICE_NUMBERS", "LICENSED_FONT_DIR", "BASE_DB", "QR_BILL_ENABLED", "ENV_LABEL"): os.environ.pop(k, None)
sys.dont_write_bytecode = True; sys.path.insert(0, CODE)
import warnings; warnings.filterwarnings("ignore")
from reportlab import rl_config; rl_config.invariant = 1
import app.app as m
from app import billing_rules as rules
assert os.path.realpath(m.__file__).startswith(CODE + os.sep), "mauvais code chargé : " + m.__file__
JOUR = date(2026, 11, 20)
rules.utc_now = lambda: datetime(2026, 11, 20, 11, 0, 0); rules.local_today = lambda: JOUR
m.DB = DB; m.init()

ISSUER = {"issuer_name": "Émetteur Fictif Sàrl", "issuer_address": "Rue de Test 2\n1200 Genève", "account_holder": "Émetteur Fictif Sàrl", "iban": "CH00 0000 0000 0000 0000 0",
          "payment_terms": "Paiement à 30 jours sur le compte:", "issuer_vat_number": "CHE-000.000.000 TVA (fictif)"}
c = sqlite3.connect(DB)
for k, v in ISSUER.items(): c.execute("INSERT INTO settings(key,value,updated_at) VALUES(?,?,'2026-11-01T00:00:00') ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
# Mandat A : une vieille facture (> 6 mois), une récente, un brouillon ; mandat B : facturé au-delà de la commande (message rouge) ; mandat C : réalisé au-delà de la commande, rien de facturé (message orange)
for pid, nom, client, po, days, start in ((1, "Mandat A fictif", "Client fictif A", "PO-A", 12, "2026-01-01"), (2, "Mandat B fictif", "Client fictif B", "PO-B", 3, "2026-02-01"), (3, "Mandat C fictif", "Client fictif C", "PO-C", 3, "2026-03-01")):
    c.execute("INSERT INTO projects(id,name,client,po,rate,vat,ordered_days,start_date,duration_months,active) VALUES(?,?,?,?,650,8.1,?,?,12,1)", (pid, nom, client, po, days, start))
for i, (d, h) in enumerate([("2026-03-10", 8), ("2026-03-11", 8), ("2026-09-15", 8), ("2026-10-12", 8), ("2026-10-13", 8), ("2026-11-02", 4)]):
    c.execute("INSERT INTO entries(work_date,project_id,hours,description,created_at) VALUES(?,?,?,?, '2026-11-01T00:00:00')", (d, 1, h, f"Saisie fictive {i + 1}"))
for d in ("2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"): c.execute("INSERT INTO entries(work_date,project_id,hours,description,created_at) VALUES(?,?,8,'Travail fictif C','2026-11-07T00:00:00')", (d, 3))
for iid, pid, a, b, qty in ((1, 1, "2026-03-01", "2026-03-31", 2), (2, 1, "2026-10-01", "2026-10-31", 2), (3, 2, "2026-10-01", "2026-10-31", 5), (4, 1, "2026-11-01", "2026-11-30", 0.5)):
    c.execute("INSERT INTO invoices(id,number,project_id,period_from,period_to,qty,unit_rate,vat,status,created_at) VALUES(?,NULL,?,?,?,?,650,8.1,'draft','2026-11-01T00:00:00')", (iid, pid, a, b, qty))
c.execute("INSERT INTO invoice_lines(invoice_id,position,description,qty,unit,unit_rate,vat_mode,created_at) VALUES(4,1,'Frais fictifs',1,'flat',100,'soumis','2026-11-02T00:00:00')")
for iid, num, em in ((1, "2026-001", "2026-04-02"), (2, "2026-002", "2026-11-02"), (3, "2026-003", "2026-11-03")):
    c.execute("UPDATE invoices SET number=?, status='issued', issued_at=? WHERE id=?", (num, em, iid))
c.commit(); c.close()
m.init()      # 2e démarrage : gel des instantanés (PDF) des factures émises, comme en exploitation

m.APP.config["TESTING"] = True
cl = m.APP.test_client()
assert cl.post("/login", data={"username": m.SEC["user"], "password": os.environ["APP_PASSWORD"]}).status_code == 302


def normaliser(b):
    t = b.decode("utf-8", "replace")
    t = re.sub(r'nonce="[^"]*"', 'nonce="N"', t); t = re.sub(r"nonce-[A-Za-z0-9_\-]+", "nonce-N", t)
    t = re.sub(r'(name="(?:uid|new_uid|csrf[^"]*|_token|form_token)"[^>]*value=")[^"]*"', r'\1X"', t)
    t = re.sub(r'(value=")[A-Za-z0-9_\-]{12}(" name="(?:uid|new_uid)")', r'\1X\2', t)
    return re.sub(r"9\.2-rc\d+", "9.2-rcNN", t).encode("utf-8")


def normaliser_pdf(b):
    b = re.sub(rb"/(CreationDate|ModDate) \(D:[^)]*\)", b"/\\1 (D:X)", re.sub(rb"/ID \[<[0-9A-Fa-f]+> <[0-9A-Fa-f]+>\]", b"/ID [<X> <X>]", b))
    return re.sub(rb"9\.2-rc\d+", b"9.2-rcNN", b)


ECRANS = [("01-premiere-page", "/?tab=dashboard"), ("02-saisie", "/?tab=time"), ("03-mandats", "/?tab=mandates"), ("04-edition-des-factures", "/?tab=billing"), ("05-liste-des-factures", "/?tab=archive"),
          ("06-parametres", "/?tab=settings"), ("07-fiche-du-mandat-A", "/project/1/edit"), ("08-fiche-du-mandat-B-depassement", "/project/2/edit"), ("09-brouillon-editeur", "/invoice/4/edit"),
          ("10-brouillon-confirmation-emission", "/issue/4"), ("11-facture-emise-avoir", "/invoice/2/credit"), ("12-facture-emise-depassement-avoir", "/invoice/3/credit"), ("13-historique", "/historique"),
          ("14-adresses", "/adresses"), ("15-liste-des-saisies", "/entries"), ("16-calendrier", "/calendrier"), ("17-health", "/health")]
PDFS = [("20-pdf-facture-emise-ancienne", "/invoice/1.pdf"), ("21-pdf-facture-emise-recente", "/invoice/2.pdf"), ("22-pdf-facture-emise-depassement", "/invoice/3.pdf"), ("23-pdf-brouillon", "/invoice/4.pdf")]
liste = []
for nom, url in ECRANS:
    r = cl.get(url); assert r.status_code == 200, (url, r.status_code)
    open(os.path.join(OUT, nom + ".html"), "wb").write(normaliser(r.get_data())); liste.append(nom + ".html")
for nom, url in PDFS:
    r = cl.get(url); assert r.status_code == 200 and r.data[:4] == b"%PDF", (url, r.status_code)
    open(os.path.join(OUT, nom + ".pdf.sha256"), "w").write(hashlib.sha256(normaliser_pdf(r.data)).hexdigest() + "\n"); liste.append(nom + ".pdf.sha256")
shutil.rmtree(work, ignore_errors=True)
print(len(liste), "fichiers écrits dans", OUT)
