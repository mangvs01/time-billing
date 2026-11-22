"""BILL-AFFAIRES-PAIEMENTS (demande du propriétaire, 20/11) : clôture des affaires, suivi des paiements, rappel des impayés.

Tout est derrière le drapeau AFFAIRES_PAIEMENTS_ENABLED (éteint par défaut, lu à chaque appel). Migration ADDITIVE uniquement :
  - projects.affaire_closed_at / affaire_closed_by / affaire_closed_note (ALTER TABLE ... ADD COLUMN) ;
  - table invoice_payments (une ligne par facture émise : payée ou non, date, origine, qui l'a confirmé) — une table à part, car une facture
    émise est immuable (déclencheurs de la base) : on n'y écrit jamais ;
  - table warning_confirmations (quittances des messages rouges et orange, voir app/quittances.py) ;
  - projects.payment_days et invoice_payments.payment_days : délai de paiement (jours) saisi par l'utilisateur, par mandat ou par facture (prioritaire) ;
    sans l'un ni l'autre, DELAI_DEFAUT (30 jours) s'applique (BILL-AP-DELAI-30).
Rien n'est supprimé ni réécrit dans les tables existantes. Fonctions pures ou qui prennent une connexion ouverte ; aucune dépendance à Flask.
"""
import calendar, os
from datetime import date, datetime, timedelta, timezone

from app import billing_rules as rules

FLAG = "AFFAIRES_PAIEMENTS_ENABLED"
TRUTHY = ("1", "true", "yes", "oui", "on")

PRESUME_MONTHS = 6          # au LANCEMENT seulement : une facture émise il y a PLUS de 6 mois est présumée payée (rattrapage de l'historique)
LANCEMENT_VAR = "AFFAIRES_PAIEMENTS_LANCEMENT"   # date de lancement (AAAA-MM-JJ). Sans elle, ou hors fenêtre : AUCUNE présomption (régime normal)
LANCEMENT_FENETRE_JOURS = 14                     # la présomption n'est possible que du jour du lancement à ce nombre de jours après
DELAI_MAX = 365             # délai de paiement saisissable : 1 à 365 jours
DELAI_DEFAUT = 30           # BILL-AP-DELAI-30 (réponse du propriétaire du 22/11) : délai appliqué quand ni la facture ni le mandat n'en portent un. UN SEUL endroit.
RAPPEL_RYTHME_JOURS = 7     # au plus une fois par semaine et par utilisateur
REMINDER_PREFIX = "impayes_rappel_dernier:"     # clé de la table settings : + nom d'utilisateur (nettoyé)
MIGRATION_KEY = "paiements_migration_6_mois"    # clé de la table settings : la présomption du lancement n'est faite qu'une fois

PRESUMEE, CONFIRMEE, A_CONFIRMER = "presumee_6_mois", "confirmee_utilisateur", "a_confirmer"
ORIGINE_TEXTE = {PRESUMEE: "présumée payée (plus de 6 mois)", CONFIRMEE: "confirmée par l'utilisateur", A_CONFIRMER: "à confirmer"}

DDL = """
CREATE TABLE IF NOT EXISTS invoice_payments(
  invoice_id INTEGER PRIMARY KEY REFERENCES invoices(id),
  paid INTEGER NOT NULL DEFAULT 0 CHECK(paid IN (0,1)),
  paid_on TEXT,
  origin TEXT NOT NULL CHECK(origin IN ('presumee_6_mois','confirmee_utilisateur','a_confirmer')),
  confirmed_by TEXT,
  confirmed_at TEXT,
  updated_at TEXT NOT NULL,
  payment_days INTEGER);
CREATE TABLE IF NOT EXISTS warning_confirmations(
  key TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('num','str')),
  value TEXT NOT NULL,
  label TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  confirmed_by TEXT NOT NULL,
  confirmed_at TEXT NOT NULL);
"""
CLOSURE_COLUMNS = (("affaire_closed_at", "TEXT"), ("affaire_closed_by", "TEXT"), ("affaire_closed_note", "TEXT DEFAULT ''"))


def enabled():
    """Drapeau AFFAIRES_PAIEMENTS_ENABLED, lu à chaque appel (éteint s'il n'est pas posé)."""
    return (os.environ.get(FLAG) or "").strip().lower() in TRUTHY


def ensure_schema(c, ensure_column):
    """Migration additive et idempotente (appelée par init()). ensure_column : celle de app.py."""
    for name, d in CLOSURE_COLUMNS: ensure_column(c, "projects", name, f"{name} {d}")
    c.executescript(DDL)
    ensure_column(c, "invoice_payments", "payment_days", "payment_days INTEGER")      # bases créées avant cette version
    ensure_column(c, "projects", "payment_days", "payment_days INTEGER")


# --- dates -------------------------------------------------------------------------------------------------------------------
def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12); y += d.year; m += 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def as_date(v):
    try: return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError): return None


def launch_date():
    """Date de lancement posée par l'exploitant (variable AFFAIRES_PAIEMENTS_LANCEMENT, AAAA-MM-JJ) ; None si absente ou illisible."""
    return as_date((os.environ.get(LANCEMENT_VAR) or "").strip()) if (os.environ.get(LANCEMENT_VAR) or "").strip() else None


def in_launch_window(today):
    """Vrai seulement du jour du lancement à LANCEMENT_FENETRE_JOURS jours après. Sans date de lancement : jamais (régime normal)."""
    d = launch_date()
    return d is not None and d <= today <= d + timedelta(days=LANCEMENT_FENETRE_JOURS)


def presume_cutoff(ref):
    """Date-limite : une facture datée STRICTEMENT avant elle (plus de 6 mois avant `ref`, le jour du lancement) est présumée payée. Le jour anniversaire exact reste « à confirmer »."""
    return add_months(ref, -PRESUME_MONTHS)


def is_presumed_paid(invoice_date, ref):
    d = as_date(invoice_date)
    return d is not None and d < presume_cutoff(ref)


def age_days(invoice_date, today):
    d = as_date(invoice_date)
    return None if d is None else (today - d).days


def valid_delay(v):
    """Délai de paiement en jours (entier de 1 à 365) ou None ; accepte entier ou texte."""
    try: n = int(str(v).strip())
    except (TypeError, ValueError): return None
    return n if 1 <= n <= DELAI_MAX else None


def effective_delay(invoice_delay, project_delay):
    """Délai effectif (jours, toujours un entier) : celui de la facture, sinon celui du mandat, sinon DELAI_DEFAUT. Un délai vide, nul ou illisible compte comme « non saisi »."""
    return valid_delay(invoice_delay) or valid_delay(project_delay) or DELAI_DEFAUT


def delay_source(invoice_delay, project_delay):
    """D'où vient le délai effectif : « facture », « mandat » ou « defaut »."""
    return "facture" if valid_delay(invoice_delay) else ("mandat" if valid_delay(project_delay) else "defaut")


SOURCE_TEXTE = {"facture": "facture", "mandat": "mandat", "defaut": f"par défaut ({DELAI_DEFAUT} jours)"}


def due_date(invoice_date, delay):
    """Échéance = date de la facture + délai de paiement ; None sans date ou sans délai."""
    d = as_date(invoice_date)
    return None if d is None or not delay else d + timedelta(days=delay)


def days_late(invoice_date, delay, today):
    """Jours de retard par rapport à l'échéance (> 0 seulement si l'échéance est STRICTEMENT dépassée) ; None sans date de facture ou sans délai (l'appelant passe le délai effectif)."""
    due = due_date(invoice_date, delay)
    return None if due is None else (today - due).days


def is_overdue_for_reminder(invoice_date, today, delay):
    """Échéance dépassée (le lendemain de date + délai) ; sans date de facture lisible : jamais. `delay` = délai effectif (jamais vide : 30 jours par défaut)."""
    late = days_late(invoice_date, delay, today)
    return late is not None and late > 0


def _naive_utc(v):
    try: d = datetime.fromisoformat(str(v).strip().replace(" ", "T", 1))
    except (TypeError, ValueError): return None
    return d.astimezone(timezone.utc).replace(tzinfo=None) if d.tzinfo is not None else d


def reminder_due(last_iso, now, days=RAPPEL_RYTHME_JOURS):
    """Vrai si le pop-up n'a jamais été montré à cet utilisateur, si la valeur est illisible, ou si `days` jours au moins ont passé.
    Une valeur dans le futur (horloge reculée) compte comme échue : le rappel ne peut pas se taire pendant des mois."""
    last = _naive_utc(last_iso)
    if last is None or last > now: return True
    return now - last >= timedelta(days=days)


def user_key(user):
    """Clé settings du dernier affichage pour cet utilisateur (nom réduit à des caractères sûrs)."""
    clean = "".join(ch for ch in str(user or "").lower() if ch.isalnum() or ch in "._-@")[:60] or "inconnu"
    return REMINDER_PREFIX + clean


# --- clôture des affaires ---------------------------------------------------------------------------------------------------
def close_affaire(c, pid, by, now_iso, note=""):
    """Clôture l'affaire (marqueur seulement : saisies, factures, historique, mandat actif ou non, restent tels quels). False si déjà clôturée / inconnue."""
    n = c.execute("UPDATE projects SET affaire_closed_at=?,affaire_closed_by=?,affaire_closed_note=? WHERE id=? AND affaire_closed_at IS NULL", (now_iso, by, (note or "").strip()[:300], pid)).rowcount
    if n: c.execute("INSERT INTO audit(event,detail) VALUES(?,?)", ("affaire_cloturee", f"id={pid};by={by};note={(note or '').strip()[:300]}"))
    return bool(n)


def reopen_affaire(c, pid, by):
    n = c.execute("UPDATE projects SET affaire_closed_at=NULL,affaire_closed_by=NULL,affaire_closed_note='' WHERE id=? AND affaire_closed_at IS NOT NULL", (pid,)).rowcount
    if n: c.execute("INSERT INTO audit(event,detail) VALUES(?,?)", ("affaire_rouverte", f"id={pid};by={by}"))
    return bool(n)


def affaire_closed(p):
    return bool(p["affaire_closed_at"]) if "affaire_closed_at" in p.keys() else False


def split_affaires(projects, flag=None):
    """(en cours, clôturées). Drapeau éteint : tout est « en cours » (première page inchangée)."""
    if not (enabled() if flag is None else flag): return list(projects), []
    return [p for p in projects if not affaire_closed(p)], [p for p in projects if affaire_closed(p)]


# --- paiements -------------------------------------------------------------------------------------------------------------
def doc_date(row):
    """Date de la facture telle qu'imprimée (à défaut : jour d'émission, Zurich)."""
    return rules.doc_date(row)


def backfill(c, today, now_iso):
    """Rattrapage de l'HISTORIQUE, UNE seule fois (marqueur dans settings), et SEULEMENT dans la fenêtre de lancement (variable AFFAIRES_PAIEMENTS_LANCEMENT,
    voir in_launch_window) : parmi les factures émises au plus tard le jour du lancement et sans ligne de paiement, celles de plus de 6 mois avant le lancement sont
    présumées payées (origine notée, réversible) ; les autres → « à confirmer ». Hors fenêtre (régime normal) ou sans date de lancement : rien n'est écrit, aucune
    facture n'est jamais présumée payée, une facture ancienne impayée reste relançable. Retourne (présumées, à confirmer) ou None si rien n'a été fait."""
    if not in_launch_window(today): return None
    # BILL-AP-RELECTURE (R4) : le marqueur est POSÉ d'abord, par une écriture (elle prend le verrou de la base, ou attend celui de l'autre processus) : le serveur démarre
    # deux processus qui lancent chacun init() ; le second lisait « pas encore fait » avant la validation du premier puis réinsérait les mêmes lignes (erreur d'unicité,
    # processus qui ne démarre pas). Marqueur et lignes sont dans la même transaction : si elle échoue, rien n'est posé.
    if not c.execute("INSERT INTO settings(key,value,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) ON CONFLICT(key) DO NOTHING", (MIGRATION_KEY, now_iso)).rowcount: return None
    launch = launch_date(); pres = conf = 0
    for r in c.execute("SELECT i.id,i.invoice_date,i.issued_at FROM invoices i WHERE i.status='issued' AND NOT EXISTS(SELECT 1 FROM invoice_payments p WHERE p.invoice_id=i.id)").fetchall():
        d = as_date(doc_date(r)); emise = as_date(rules.local_date(r["issued_at"]))      # historique = émise au plus tard le jour du lancement (jour de Zurich, pas le jour UTC : BILL-AP-RELECTURE R7)
        if d is not None and emise is not None and emise <= launch and is_presumed_paid(d, launch):
            c.execute("INSERT INTO invoice_payments(invoice_id,paid,paid_on,origin,confirmed_by,confirmed_at,updated_at) VALUES(?,1,NULL,?,?,?,?)", (r["id"], PRESUMEE, "migration", now_iso, now_iso)); pres += 1
        else:
            c.execute("INSERT INTO invoice_payments(invoice_id,paid,paid_on,origin,updated_at) VALUES(?,0,NULL,?,?)", (r["id"], A_CONFIRMER, now_iso)); conf += 1
    c.execute("INSERT INTO audit(event,detail) VALUES(?,?)", ("paiements_migration", f"presumees_payees={pres};a_confirmer={conf};lancement={launch.isoformat()};limite={presume_cutoff(launch).isoformat()}"))
    return pres, conf


PAYMENT_SQL = """SELECT i.id,i.number,i.invoice_date,i.issued_at,i.project_id,i.qr_bill,p.name project,p.client,p.client_legal_name,
       COALESCE(y.paid,0) paid, y.paid_on, COALESCE(y.origin,'a_confirmer') origin, y.confirmed_by, y.confirmed_at,
       y.payment_days invoice_delay, p.payment_days project_delay
  FROM invoices i JOIN projects p ON p.id=i.project_id LEFT JOIN invoice_payments y ON y.invoice_id=i.id
 WHERE i.status='issued' ORDER BY COALESCE(i.invoice_date,substr(i.issued_at,1,10)),i.id"""


def payment_rows(c, today, amounts):
    """Toutes les factures émises avec leur état de paiement. amounts : {id facture: montant dû (Decimal)} fourni par l'appelant (il connaît les notes de crédit)."""
    out = []
    for r in c.execute(PAYMENT_SQL).fetchall():
        d = dict(r); d["date"] = doc_date(r); d["age"] = age_days(d["date"], today); d["due"] = amounts.get(r["id"])
        d["delay"] = effective_delay(r["invoice_delay"], r["project_delay"]); d["delay_from"] = delay_source(r["invoice_delay"], r["project_delay"]); d["delay_from_text"] = SOURCE_TEXTE[d["delay_from"]]
        d["due_date"] = due_date(d["date"], d["delay"]); d["days_late"] = days_late(d["date"], d["delay"], today)
        d["origin_text"] = ORIGINE_TEXTE.get(d["origin"], d["origin"])
        d["to_confirm"] = (not d["paid"]) and d["origin"] == A_CONFIRMER
        d["overdue"] = (not d["paid"]) and (d["due"] is None or d["due"] > 0) and is_overdue_for_reminder(d["date"], today, d["delay"])      # BILL-AP-RELECTURE (R6) : rien à réclamer si des notes de crédit couvrent tout
        out.append(d)
    return out


def set_paid(c, iid, paid_on, by, now_iso, today):
    """« Payée le … » : la date ne peut pas être future ni précéder la date de la facture. Lève ValueError (message en français)."""
    inv = c.execute("SELECT status,invoice_date,issued_at,number FROM invoices WHERE id=?", (iid,)).fetchone()
    if not inv or inv["status"] != "issued": raise ValueError("facture émise introuvable")
    d = as_date(paid_on)
    if d is None or str(paid_on).strip() != d.isoformat(): raise ValueError("date de paiement illisible : choisir une date (jour.mois.année)")
    if d > today: raise ValueError("la date de paiement ne peut pas être dans le futur")
    inv_d = as_date(doc_date(inv))
    if inv_d and d < inv_d: raise ValueError(f"la date de paiement précède la date de la facture ({inv_d.strftime('%d.%m.%Y')})")
    before = c.execute("SELECT paid,paid_on,origin FROM invoice_payments WHERE invoice_id=?", (iid,)).fetchone()
    c.execute("""INSERT INTO invoice_payments(invoice_id,paid,paid_on,origin,confirmed_by,confirmed_at,updated_at) VALUES(?,1,?,?,?,?,?)
                 ON CONFLICT(invoice_id) DO UPDATE SET paid=1,paid_on=excluded.paid_on,origin=excluded.origin,confirmed_by=excluded.confirmed_by,confirmed_at=excluded.confirmed_at,updated_at=excluded.updated_at""",
              (iid, d.isoformat(), CONFIRMEE, by, now_iso, now_iso))
    c.execute("INSERT INTO audit(event,detail) VALUES(?,?)", ("paiement_confirme", f"invoice={inv['number']};paid_on={d.isoformat()};by={by};before={tuple(before) if before else None}"))


def set_unpaid(c, iid, by, now_iso):
    """« Pas encore payée » (ou correction d'une présomption) : la facture reste impayée, mais sort de la file « à confirmer » (l'utilisateur a répondu)."""
    inv = c.execute("SELECT status,number FROM invoices WHERE id=?", (iid,)).fetchone()
    if not inv or inv["status"] != "issued": raise ValueError("facture émise introuvable")
    before = c.execute("SELECT paid,paid_on,origin FROM invoice_payments WHERE invoice_id=?", (iid,)).fetchone()
    c.execute("""INSERT INTO invoice_payments(invoice_id,paid,paid_on,origin,confirmed_by,confirmed_at,updated_at) VALUES(?,0,NULL,?,?,?,?)
                 ON CONFLICT(invoice_id) DO UPDATE SET paid=0,paid_on=NULL,origin=excluded.origin,confirmed_by=excluded.confirmed_by,confirmed_at=excluded.confirmed_at,updated_at=excluded.updated_at""",
              (iid, CONFIRMEE, by, now_iso, now_iso))
    c.execute("INSERT INTO audit(event,detail) VALUES(?,?)", ("paiement_non_recu", f"invoice={inv['number']};by={by};before={tuple(before) if before else None}"))


def set_delay(c, iid, days, by, scope_project=False):
    """Saisit le délai de paiement (jours) d'une facture émise ; scope_project=True : le pose aussi comme défaut du mandat. days vide → efface. Lève ValueError."""
    inv = c.execute("SELECT status,number,project_id FROM invoices WHERE id=?", (iid,)).fetchone()
    if not inv or inv["status"] != "issued": raise ValueError("facture émise introuvable")
    raw = str(days if days is not None else "").strip()
    n = None if raw == "" else valid_delay(raw)
    if raw != "" and n is None: raise ValueError(f"délai de paiement illisible : saisir un nombre entier de jours entre 1 et {DELAI_MAX}")
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")
    c.execute("""INSERT INTO invoice_payments(invoice_id,paid,paid_on,origin,updated_at,payment_days) VALUES(?,0,NULL,?,?,?)
                 ON CONFLICT(invoice_id) DO UPDATE SET payment_days=excluded.payment_days,updated_at=excluded.updated_at""", (iid, A_CONFIRMER, now, n))
    if scope_project: c.execute("UPDATE projects SET payment_days=? WHERE id=?", (n, inv["project_id"]))
    c.execute("INSERT INTO audit(event,detail) VALUES(?,?)", ("paiement_delai", f"invoice={inv['number']};jours={n};mandat={'oui' if scope_project else 'non'};by={by}"))


def unpaid_overdue(rows):
    """Factures du rappel : non payées dont l'échéance (date + délai de paiement effectif, 30 jours par défaut) est dépassée ; les plus anciennes d'abord."""
    return sorted((r for r in rows if r["overdue"]), key=lambda r: (r["date"] or "", r["id"]))


def decide_popup(c, user, now, today, amounts):
    """Appelé À LA CONNEXION (une écriture) : renvoie True et note l'affichage si des factures sont à relancer et que le pop-up n'a pas été montré à cet utilisateur
    depuis 7 jours ; sinon False et rien n'est écrit. Une consultation de page n'écrit jamais."""
    if not unpaid_overdue(payment_rows(c, today, amounts)): return False
    key = user_key(user)
    r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if not reminder_due(r[0] if r else None, now): return False
    snooze(c, user, now.isoformat(timespec="seconds"))
    c.execute("INSERT INTO audit(event,detail) VALUES(?,?)", ("impayes_rappel_affiche", f"user={user_key(user)[len(REMINDER_PREFIX):]}"))
    return True


def snooze(c, user, now_iso):
    c.execute("INSERT INTO settings(key,value,updated_at) VALUES(?,?,CURRENT_TIMESTAMP) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=CURRENT_TIMESTAMP", (user_key(user), now_iso))
