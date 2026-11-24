"""Sauvegarde JSON de la base Fin d'année (lot F8). Le JSON de sauvegarde de l'application (/backup) ne contient QUE la base de facturation ; fin-annee.db est une base séparée (relevés bancaires) : sa
sauvegarde est un fichier à part, jamais mélangé à celui de la facturation (la restauration existante ne peut donc pas écraser ni mélanger des données bancaires).
exporter(chemin) -> octets JSON (toutes les tables fin_*, sauf le journal qui reste local) ; restaurer(chemin, octets) -> relit ce JSON dans une base fin-annee.db NEUVE (refus si elle contient
déjà des données, si le fichier n'est pas de ce format ou d'une autre version du schéma ; tout ou rien). Aucun réseau, rien n'est écrit hors de la base visée. Le fichier exporté CONTIENT des
données bancaires : à garder comme un relevé de banque."""
import json, sqlite3
from datetime import datetime, timezone

from . import journal, schema

FORMAT = "time-billing-fin-annee-sauvegarde-1"
SAUF_EXPORT = ("fin_journal", "fin_meta")           # le journal est local (codes et compteurs) ; fin_meta (version du schéma) est refaite par la migration
SAUF_RESTAURATION = ("fin_journal", "fin_meta")


class ErreurSauvegarde(ValueError):
    """Code seulement (jamais une donnée) : fichier_invalide | version_differente | base_non_vide | ecriture_refusee."""


def _tables(c): return sorted(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'fin\\_%' ESCAPE '\\'"))


def exporter(path):
    c = sqlite3.connect("file:%s?mode=ro" % str(path).replace("%", "%25").replace("?", "%3f").replace("#", "%23"), uri=True, timeout=15); c.row_factory = sqlite3.Row
    try:
        noms = [t for t in _tables(c) if t not in SAUF_EXPORT]
        tables = {t: [dict(r) for r in c.execute("SELECT * FROM %s ORDER BY rowid" % t)] for t in noms}
    finally: c.close()
    doc = dict(format=FORMAT, schema_version=schema.version(path), genere_le=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), lignes={t: len(v) for t, v in tables.items()}, tables=tables)
    journal.log(path, "sauvegarde_exportee", compteur=sum(len(v) for v in tables.values()))
    return json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")


def restaurer(path, octets):
    """-> nombre de lignes relues. La base `path` doit être neuve (migrée, sans aucune donnée de saisie ni de relevé)."""
    try:
        doc = json.loads(octets.decode("utf-8"))
        assert isinstance(doc, dict) and doc.get("format") == FORMAT and isinstance(doc.get("tables"), dict)
    except (ValueError, UnicodeDecodeError, AssertionError): raise ErreurSauvegarde("fichier_invalide") from None
    if doc.get("schema_version") != schema.VERSION: raise ErreurSauvegarde("version_differente")
    schema.migrate(path)
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    try:
        existantes = [t for t in _tables(c) if t not in SAUF_RESTAURATION]
        if any(c.execute("SELECT 1 FROM %s LIMIT 1" % t).fetchone() for t in existantes): raise ErreurSauvegarde("base_non_vide")
        if set(doc["tables"]) - set(existantes): raise ErreurSauvegarde("fichier_invalide")
        n = 0
        c.execute("PRAGMA foreign_keys=OFF"); c.execute("BEGIN IMMEDIATE")
        try:
            for t, lignes in doc["tables"].items():
                for l in lignes:
                    cols = list(l)
                    if not all(isinstance(k, str) and k.replace("_", "").isalnum() for k in cols): raise ErreurSauvegarde("fichier_invalide")
                    c.execute("INSERT INTO %s(%s) VALUES(%s)" % (t, ",".join(cols), ",".join("?" * len(cols))), [l[k] for k in cols]); n += 1
            if c.execute("PRAGMA foreign_key_check").fetchall(): raise ErreurSauvegarde("fichier_invalide")
            c.execute("COMMIT")
        except sqlite3.Error: c.execute("ROLLBACK"); raise ErreurSauvegarde("ecriture_refusee") from None
        except Exception: c.execute("ROLLBACK"); raise
    finally: c.close()
    journal.log(path, "sauvegarde_restauree", compteur=n)
    return n
