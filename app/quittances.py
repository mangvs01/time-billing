"""Quittance des messages rouges (ajout du propriétaire, 20/11) : un avertissement qui n'empêche rien peut être « confirmé » par l'utilisateur
(ex. « Confirmer le dépassement »). On enregistre qui, quand, le motif facultatif et la VALEUR au moment de la confirmation (table warning_confirmations,
créée par affaires_paiements.ensure_schema). Un message confirmé s'affiche en gris ; il redevient rouge si la valeur empire (nombre > valeur confirmée)
ou si la donnée change (texte différent). Pures fonctions, aucune dépendance à Flask.

Deux sortes de valeur :
  - « num »  : un montant ou un nombre de jours de dépassement (Decimal) ; confirmé tant que la valeur ACTUELLE ne dépasse pas la valeur confirmée ;
  - « str »  : une empreinte de la donnée (ex. n° de la facture plus récente) ; confirmé tant que le texte est identique.
"""
from decimal import Decimal, InvalidOperation

EPS = Decimal("0.00001")
MAX_REASON = 300


def norm(value, kind):
    """Texte stocké. num : décimal normalisé à 5 décimales ; str : texte tel quel (espaces rognés)."""
    if kind == "num":
        try: return str(Decimal(str(value)).quantize(EPS))
        except (InvalidOperation, ValueError): raise ValueError("valeur numérique illisible")
    return str(value if value is not None else "").strip()


def load_all(c):
    return {r["key"]: dict(r) for r in c.execute("SELECT * FROM warning_confirmations")}


def state(conf, value, kind):
    """conf : ligne enregistrée (dict) ou None ; value : valeur ACTUELLE. Retourne un dict :
    state 'red' | 'confirmed', worsened (True si une confirmation existe mais ne couvre plus la situation), conf, current, confirmed_value."""
    cur = norm(value, kind)
    out = {"state": "red", "worsened": False, "conf": conf, "current": cur, "confirmed_value": None}
    if not conf: return out
    out["confirmed_value"] = conf["value"]
    if conf["kind"] != kind: out["worsened"] = True; return out
    covered = (Decimal(cur) <= Decimal(conf["value"]) + EPS) if kind == "num" else (cur == conf["value"])
    if covered: out["state"] = "confirmed"
    else: out["worsened"] = True
    return out


def confirm(c, key, kind, value, label, reason, by, now_iso):
    """Enregistre (ou remplace) la quittance : la valeur est celle que le SERVEUR vient de calculer, jamais celle du navigateur."""
    reason = (reason or "").strip()
    if len(reason) > MAX_REASON: raise ValueError(f"motif trop long ({MAX_REASON} caractères au maximum)")
    v = norm(value, kind)
    c.execute("""INSERT INTO warning_confirmations(key,kind,value,label,reason,confirmed_by,confirmed_at) VALUES(?,?,?,?,?,?,?)
                 ON CONFLICT(key) DO UPDATE SET kind=excluded.kind,value=excluded.value,label=excluded.label,reason=excluded.reason,confirmed_by=excluded.confirmed_by,confirmed_at=excluded.confirmed_at""",
              (key, kind, v, label, reason, by, now_iso))
    c.execute("INSERT INTO audit(event,detail) VALUES(?,?)", ("avertissement_confirme", f"key={key};valeur={v};by={by};motif={reason}"))


DRAFT_KEYS = ("po_emission", "ordre_chrono")      # quittances attachées à un BROUILLON de facture (les autres le sont à un mandat ou à une note de crédit émise, jamais supprimés)


def forget_draft(c, iid, by):
    """BILL-AP-RELECTURE (R2) : à la suppression d'un brouillon, ses quittances partent avec lui. SQLite redonne l'identifiant libéré au brouillon suivant :
    sans cela, le message rouge d'une AUTRE facture s'afficherait gris « Confirmé le … par … » sans que personne ne l'ait confirmé. Retourne le nombre retiré."""
    n = 0
    for name in DRAFT_KEYS: n += int(cancel(c, f"{name}:{int(iid)}", by))
    return n


def cancel(c, key, by):
    """Annule la quittance : le message redevient rouge. False si elle n'existe pas."""
    n = c.execute("DELETE FROM warning_confirmations WHERE key=?", (key,)).rowcount
    if n: c.execute("INSERT INTO audit(event,detail) VALUES(?,?)", ("avertissement_confirmation_annulee", f"key={key};by={by}"))
    return bool(n)
