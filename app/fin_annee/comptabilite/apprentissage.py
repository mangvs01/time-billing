"""BILL-RC54 — classement APPRIS par tiers, propagation, lots annulables, ventilation et rattachement à l'exercice précédent (fin-annee.db seulement).

Pourquoi (propriétaire, 30/11 et 01/12) : « il ne reconnaît pas les mêmes charges, et on doit les classer les mêmes salaires etc. à chaque fois » ; « des ordres globaux
de paiements … composés de plusieurs factures différentes, chacune étant à classer » ; « je dois pouvoir [modifier les classements] facilement ».

- Quand la personne classe un mouvement, une règle « même tiers -> même compte » est posée SANS clic de plus (clé : empreinte de l'IBAN du tiers s'il est connu, ET
  son nom normalisé ; même sens débit/crédit), puis appliquée tout de suite aux mouvements du même tiers qui ne sont pas classés À LA MAIN (et ne sont pas des
  encaissements reliés à une facture). Un classement humain n'est jamais écrasé par une règle.
- Chaque geste (page validée, tiers changé, ventilation, rattachement) forme un LOT : l'état avant/après de chaque classement et de chaque règle touchés est gardé ;
  « Annuler » remet l'état d'avant (une ligne modifiée depuis par un autre geste est laissée telle quelle, et comptée).
- Ventiler : un mouvement (ordre groupé sans détail dans le fichier, relevé PDF…) est coupé en parties dont la somme égale le total ; le total reste la ligne de la
  banque (trésorerie, rapprochement), le grand livre compte les parties.
- Rattaché à l'exercice précédent : un encaissement (un paiement) qui solde une créance (une dette) déjà comptée l'an dernier va au compte du bilan (1100 / 2000) :
  aucun effet sur le résultat de l'année.
Aucune IA, aucun réseau. Journal : codes et compteurs seulement."""
import json
import re
import sqlite3
from datetime import datetime, timezone

from .. import journal
from ..importation import tiers as tierslib
from . import categorisation as cat

PRIO_IBAN, PRIO_NOM = 2, 3                 # règles apprises par l'humain : avant tout le reste (le nom après l'IBAN)
PRIO_GL = 4                                # reprises des grands livres de la fiduciaire : juste après
PRIO_HISTORIQUE = 8                        # « même tiers que l'an dernier » (classements humains des années précédentes) : après les règles apprises, avant les règles de base
PAGE = 100
COMPTE_DEBITEURS, COMPTE_CREANCIERS, COMPTE_BANQUE = "1100", "2000", "1020"
REGLE_ANTERIEUR = "anterieur"              # marque d'un classement « rattaché à l'exercice précédent » (colonne regle, 40 caractères au plus)
LIGNES_VENTILATION_MAX = 50


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def sens_de(montant):
    return "debit" if montant < 0 else "credit"


def tiers_de(r):
    """Tiers d'un mouvement en base (ligne avec libelle, contrepartie)."""
    return tierslib.pour_mouvement(r["libelle"] or "", r["contrepartie"])


# ------------------------------------------------------------------------------------------------------------------------- mouvements « parents »
def parents_ventiles(c):
    """Identifiants des mouvements découpés en parties (ordre groupé, ventilation) : ils ne se classent plus, leurs parties oui."""
    return {r[0] for r in c.execute("SELECT DISTINCT parent_id FROM fin_sous_mouvement")}


def parties(c):
    return {r[0]: r[1] for r in c.execute("SELECT mouvement_id, parent_id FROM fin_sous_mouvement")}


# ------------------------------------------------------------------------------------------------------------------------- règles « tiers »
def _regle_vers_moteur(r):
    prio = PRIO_GL if r["source"] == "grand_livre" else (PRIO_IBAN if r["genre"] == "iban" else PRIO_NOM)
    return cat.Regle(id="tiers-%d" % r["id"], priorite=prio, type="tiers", motif="%s:%s" % (r["genre"], r["cle"]), categorie=r["compte"], sens=r["sens"],
                     active=bool(r["active"]), commentaire="appris" if r["source"] == "appris" else "grand livre", sans_seuil=True)


def regles_moteur(c, comptes):
    """Règles « tiers » pour le moteur : apprises et reprises des grands livres (actives), puis « même tiers que l'an dernier » calculées à la volée.
    `comptes` : numéros du plan (une règle vers un compte absent est ignorée)."""
    sortie = [_regle_vers_moteur(r) for r in c.execute("SELECT * FROM fin_regle_tiers WHERE active=1 ORDER BY id") if r["compte"] in comptes]
    deja = {r.motif + "|" + (r.sens or "") for r in sortie}
    sortie += [r for r in historiques(c) if r.motif + "|" + (r.sens or "") not in deja and r.categorie in comptes]
    return sortie


def historiques(c):
    """« Même tiers que l'an dernier » : classements CONFIRMÉS PAR L'HUMAIN de mouvements des années précédant la plus récente du fichier, groupés par tiers et sens ;
    une règle seulement si l'humain a toujours choisi le même compte pour ce tiers (sinon rien : l'humain n'a pas tranché)."""
    r = c.execute("SELECT MAX(date) FROM fin_mouvement").fetchone()
    if not r or not r[0]:
        return []
    annee = r[0][:4]
    groupes = {}
    for m in c.execute("""SELECT m.libelle, m.contrepartie, m.montant_centimes, z.compte FROM fin_categorisation z JOIN fin_mouvement m ON m.id=z.mouvement_id
                          WHERE z.etat='validee' AND m.date < ? AND (z.regle IS NULL OR z.regle<>?)""", (annee + "-01-01", REGLE_ANTERIEUR)):
        t = tiers_de(m)
        for k in cat.cles_tiers(_vue(t)):
            groupes.setdefault((k, sens_de(m["montant_centimes"])), set()).add(m["compte"])
    out = []
    for n, ((motif, sens), comptes) in enumerate(sorted(groupes.items()), 1):
        if len(comptes) == 1:
            out.append(cat.Regle(id="historique-%d" % n, priorite=PRIO_HISTORIQUE, type="tiers", motif=motif, categorie=next(iter(comptes)), sens=sens,
                                 commentaire="même tiers que l'an dernier", sans_seuil=True))
    return out


class _Vue:
    __slots__ = ("tiers_iban", "tiers_cle")

    def __init__(self, iban, cle):
        self.tiers_iban, self.tiers_cle = iban, cle


def _vue(t):
    return _Vue(t.iban, t.cle)


def _poser_regle(c, lot, genre, cle, sens, compte, nom, source="appris"):
    """Crée ou corrige la règle (genre, cle, sens, source) -> compte, active. Le changement est noté dans le lot. -> identifiant."""
    maintenant = _now()
    r = c.execute("SELECT * FROM fin_regle_tiers WHERE genre=? AND cle=? AND sens=? AND source=?", (genre, cle, sens, source)).fetchone()
    nom = (nom or cle)[:80] or cle[:80]
    if r is None:
        rid = c.execute("INSERT INTO fin_regle_tiers(genre,cle,sens,compte,source,nom,active,cree_le,maj_le) VALUES(?,?,?,?,?,?,1,?,?)",
                        (genre, cle, sens, compte, source, nom, maintenant, maintenant)).lastrowid
        _noter_regle(c, lot, rid, None, dict(compte=compte, active=1))
        return rid
    if r["compte"] == compte and r["active"]:
        return r["id"]
    c.execute("UPDATE fin_regle_tiers SET compte=?, active=1, maj_le=? WHERE id=?", (compte, maintenant, r["id"]))
    _noter_regle(c, lot, r["id"], dict(compte=r["compte"], active=r["active"]), dict(compte=compte, active=1))
    return r["id"]


def apprendre(c, lot, t, sens, compte):
    """Règles apprises pour le tiers `t` (IBAN s'il existe, et nom). -> motifs touchés (« iban:… », « nom:… »)."""
    touches = []
    nom = t.nom or (("IBAN …" + t.iban_fin) if t.iban_fin else "")
    if t.iban:
        _poser_regle(c, lot, "iban", t.iban, sens, compte, nom)
        touches.append("iban:" + t.iban)
    if t.cle:
        _poser_regle(c, lot, "nom", t.cle, sens, compte, nom)
        touches.append("nom:" + t.cle)
    return touches


# ------------------------------------------------------------------------------------------------------------------------- lots
def _etat(c, mid):
    r = c.execute("SELECT compte, propose, source, regle, etat, motif FROM fin_categorisation WHERE mouvement_id=?", (mid,)).fetchone()
    return None if r is None else {k: r[k] for k in ("compte", "propose", "source", "regle", "etat", "motif")}


def _ecrire(c, mid, e):
    if e is None:
        c.execute("DELETE FROM fin_categorisation WHERE mouvement_id=?", (mid,))
    else:
        c.execute("INSERT OR REPLACE INTO fin_categorisation(mouvement_id,compte,propose,source,regle,etat,motif,maj_le) VALUES(?,?,?,?,?,?,?,?)",
                  (mid, e["compte"], e["propose"], e["source"], e["regle"], e["etat"], e["motif"], _now()))


def _j(d):
    return None if d is None else json.dumps(d, separators=(",", ":"), sort_keys=True)


def ouvrir_lot(c, genre):
    return c.execute("INSERT INTO fin_lot(genre,nb,cree_le) VALUES(?,0,?)", (genre, _now())).lastrowid


def _noter(c, lot, mid, avant, apres):
    if lot is None:
        return
    r = c.execute("SELECT avant FROM fin_lot_ligne WHERE lot_id=? AND mouvement_id=?", (lot, mid)).fetchone()
    if r is None:
        c.execute("INSERT INTO fin_lot_ligne(lot_id,mouvement_id,avant,apres) VALUES(?,?,?,?)", (lot, mid, _j(avant), _j(apres)))
    else:                                                                       # déjà touché par ce lot : l'état « avant » reste le tout premier
        c.execute("UPDATE fin_lot_ligne SET apres=? WHERE lot_id=? AND mouvement_id=?", (_j(apres), lot, mid))


def _noter_regle(c, lot, rid, avant, apres):
    if lot is None:
        return
    r = c.execute("SELECT 1 FROM fin_lot_regle WHERE lot_id=? AND regle_id=?", (lot, rid)).fetchone()
    if r is None:
        c.execute("INSERT INTO fin_lot_regle(lot_id,regle_id,avant,apres) VALUES(?,?,?,?)", (lot, rid, _j(avant), _j(apres)))
    else:
        c.execute("UPDATE fin_lot_regle SET apres=? WHERE lot_id=? AND regle_id=?", (_j(apres), lot, rid))


def poser(c, lot, mid, nouvel):
    """Écrit le classement `nouvel` (dict ou None) du mouvement et le note dans le lot. -> vrai si quelque chose a changé."""
    avant = _etat(c, mid)
    if avant == nouvel:
        return False
    _ecrire(c, mid, nouvel)
    _noter(c, lot, mid, avant, nouvel)
    return True


def humain(compte, regle=None):
    return dict(compte=compte, propose=None, source="humain", regle=regle, etat="validee", motif=None)


def par_regle(compte, regle_id):
    return dict(compte=compte, propose=None, source="regle", regle=regle_id, etat="categorisee", motif=None)


def fermer_lot(c, lot):
    n = c.execute("SELECT (SELECT COUNT(*) FROM fin_lot_ligne WHERE lot_id=?) + (SELECT COUNT(*) FROM fin_lot_regle WHERE lot_id=?)", (lot, lot)).fetchone()[0]
    if n == 0:
        c.execute("DELETE FROM fin_lot WHERE id=?", (lot,))
        return 0
    c.execute("UPDATE fin_lot SET nb=? WHERE id=?", (c.execute("SELECT COUNT(*) FROM fin_lot_ligne WHERE lot_id=?", (lot,)).fetchone()[0], lot))
    return n


def lots(path, limite=20):
    c = _open(path)
    try:
        return [dict(r) for r in c.execute("""SELECT l.*, (SELECT COUNT(*) FROM fin_lot_regle g WHERE g.lot_id=l.id) AS regles FROM fin_lot l ORDER BY l.id DESC LIMIT ?""", (limite,))]
    finally:
        c.close()


def annuler_lot(path, lot_id):
    """Remet l'état d'avant le lot. Une ligne qui a changé depuis (autre geste) n'est pas touchée. -> dict(remis, laisses) ou None (lot inconnu ou déjà annulé)."""
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            l = c.execute("SELECT * FROM fin_lot WHERE id=?", (lot_id,)).fetchone()
            if l is None or l["annule_le"]:
                c.execute("ROLLBACK")
                return None
            remis = laisses = 0
            touchees = []
            for g in c.execute("SELECT * FROM fin_lot_regle WHERE lot_id=? ORDER BY regle_id DESC", (lot_id,)).fetchall():
                touchees.append("tiers-%d" % g["regle_id"])
                r = c.execute("SELECT compte, active FROM fin_regle_tiers WHERE id=?", (g["regle_id"],)).fetchone()
                apres = json.loads(g["apres"]) if g["apres"] else None
                if r is None or apres is None or (r["compte"], r["active"]) != (apres["compte"], apres["active"]):
                    laisses += 1
                    continue
                avant = json.loads(g["avant"]) if g["avant"] else None
                if avant is None:
                    c.execute("DELETE FROM fin_regle_tiers WHERE id=?", (g["regle_id"],))
                else:
                    c.execute("UPDATE fin_regle_tiers SET compte=?, active=?, maj_le=? WHERE id=?", (avant["compte"], avant["active"], _now(), g["regle_id"]))
                remis += 1
            crees = []
            for ligne in c.execute("SELECT * FROM fin_lot_ligne WHERE lot_id=? ORDER BY mouvement_id DESC", (lot_id,)).fetchall():
                avant = json.loads(ligne["avant"]) if ligne["avant"] else None
                apres = json.loads(ligne["apres"]) if ligne["apres"] else None
                if isinstance(avant, dict) and avant.get("partie"):
                    crees.append(ligne["mouvement_id"])
                    continue
                if not c.execute("SELECT 1 FROM fin_mouvement WHERE id=?", (ligne["mouvement_id"],)).fetchone():
                    continue
                if _etat(c, ligne["mouvement_id"]) != apres:
                    laisses += 1
                    continue
                _ecrire(c, ligne["mouvement_id"], avant)
                remis += 1
            if crees:                                                           # parties créées par une ventilation : retirées avec leurs classements
                c.execute("DELETE FROM fin_mouvement WHERE id IN (%s)" % ",".join("?" * len(crees)), crees)
                remis += len(crees)
            if touchees:                                                        # mouvements classés depuis (relevés suivants) par une règle défaite : réexaminés
                from .classement import _reevaluer
                ids = [r[0] for r in c.execute("SELECT mouvement_id FROM fin_categorisation WHERE etat='categorisee' AND regle IN (%s)" % ",".join("?" * len(touchees)), touchees)]
                remis += _reevaluer(c, None, ids)
            c.execute("UPDATE fin_lot SET annule_le=? WHERE id=?", (_now(), lot_id))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "lot_annule", compteur=remis)
    return dict(remis=remis, laisses=laisses)


# ------------------------------------------------------------------------------------------------------------------------- classement humain et propagation
def verifier_compte(c, montant, compte):
    """-> None si le compte peut recevoir ce mouvement, sinon le code de refus (mêmes règles que `service.valider`)."""
    k = c.execute("SELECT utilise FROM fin_compte WHERE numero=?", (compte,)).fetchone()
    if k is None:
        return "compte_inconnu"
    if not k["utilise"]:
        return "compte_non_utilise"
    if compte == COMPTE_BANQUE:
        return "compte_banque_refuse"
    if montant > 0 and compte[0] == "3":
        return "encaissement_en_produit"
    return None


def classer_a_la_main(c, lot, mid, compte, apprendre_tiers=True, ventiles=None):
    """Dans la transaction ouverte : classe le mouvement (humain) et, si demandé, apprend son tiers. -> (code | 'ok', motifs touchés)."""
    r = c.execute("SELECT id, libelle, contrepartie, montant_centimes FROM fin_mouvement WHERE id=?", (mid,)).fetchone()
    if r is None:
        return "mouvement_inconnu", []
    if mid in (parents_ventiles(c) if ventiles is None else ventiles):
        return "mouvement_ventile", []
    refus = verifier_compte(c, r["montant_centimes"], compte)
    if refus:
        return refus, []
    poser(c, lot, mid, humain(compte))
    if not apprendre_tiers:
        return "ok", []
    return "ok", apprendre(c, lot, tiers_de(r), sens_de(r["montant_centimes"]), compte)


def propager(c, lot, ens, motifs, ventiles=None):
    """Applique les règles « tiers » aux mouvements dont le tiers porte l'un des `motifs`, sauf ceux classés à la main, reliés à une facture, ou découpés.
    -> nombre de mouvements reclassés."""
    if not motifs:
        return 0
    motifs = set(motifs)
    ventiles = parents_ventiles(c) if ventiles is None else ventiles
    n = 0
    from .service import mvt_de                                            # import tardif : service importe ce module
    for r in c.execute("""SELECT m.*, z.etat, z.source FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id
                          WHERE z.mouvement_id IS NULL OR (z.etat<>'validee' AND z.source IS NOT 'rapprochement')""").fetchall():
        if r["id"] in ventiles:
            continue
        t = mvt_de(r)
        if not motifs.intersection(cat.cles_tiers(t)):
            continue
        g = cat.appliquer_regles(ens, t)
        if g is None or g.type != "tiers" or g.a_confirmer:
            continue
        if poser(c, lot, r["id"], par_regle(g.categorie, g.id)):
            n += 1
    return n


# ------------------------------------------------------------------------------------------------------------------------- ventilation
def ventiler(c, lot, mid, lignes, origine="manuel"):
    """Dans la transaction ouverte. `lignes` : [(montant en centimes > 0, libellé (tiers ou motif), compte | None)] ; la somme doit égaler le total (au signe près).
    -> (code, [identifiants des parties créées]). Codes : ok, mouvement_inconnu, deja_ventile, est_une_partie, rapproche, lignes_invalides, somme_differente."""
    r = c.execute("SELECT * FROM fin_mouvement WHERE id=?", (mid,)).fetchone()
    if r is None:
        return "mouvement_inconnu", []
    if c.execute("SELECT 1 FROM fin_sous_mouvement WHERE parent_id=? LIMIT 1", (mid,)).fetchone():
        return "deja_ventile", []
    if c.execute("SELECT 1 FROM fin_sous_mouvement WHERE mouvement_id=?", (mid,)).fetchone():
        return "est_une_partie", []
    for table in ("fin_rapprochement", "fin_rapprochement_historique"):          # BILL-RAPPROCHER-HISTORIQUE : facture historique comprise
        try:
            if c.execute("SELECT 1 FROM %s WHERE mouvement_id=? AND statut='actif' LIMIT 1" % table, (mid,)).fetchone():
                return "rapproche", []
        except sqlite3.Error:
            pass
    if not 1 <= len(lignes) <= LIGNES_VENTILATION_MAX or any(type(m) is not int or m <= 0 or not (lib or "").strip() or len(lib) > 120 for m, lib, _ in lignes):
        return "lignes_invalides", []
    if sum(m for m, _, _ in lignes) != abs(r["montant_centimes"]):
        return "somme_differente", []
    signe = -1 if r["montant_centimes"] < 0 else 1
    maintenant = _now()
    ids = []
    for k, (m, lib, _) in enumerate(lignes, 1):
        lib = " ".join(lib.split())
        cle = "%s|ventilation|%d|%d" % (r["cle_dedup"], lot or 0, k)
        nid = c.execute("""INSERT INTO fin_mouvement(import_id,position,date,valeur,montant_centimes,devise,libelle,contrepartie,reference,type_reference,mode,ref_banque,cle_dedup,rang)
                           VALUES(?,?,?,?,?,?,?,?,NULL,NULL,?,?,?,1)""",
                        (r["import_id"], r["position"], r["date"], r["valeur"], signe * m, r["devise"], lib, lib[:80], r["mode"], r["ref_banque"], cle)).lastrowid
        c.execute("INSERT INTO fin_sous_mouvement(mouvement_id,parent_id,rang,origine,cree_le) VALUES(?,?,?,?,?)", (nid, mid, k, origine, maintenant))
        _noter(c, lot, nid, {"partie": 1}, None)                          # « avant » = la partie n'existait pas : l'annulation la retire
        ids.append(nid)
    poser(c, lot, mid, None)                                                # le total n'est plus à classer
    return "ok", ids


# ------------------------------------------------------------------------------------------------------------------------- « rattaché à l'exercice précédent »
def compte_anterieur(montant):
    """Encaissement -> débiteurs (1100) ; paiement -> créanciers (2000)."""
    return COMPTE_DEBITEURS if montant > 0 else COMPTE_CREANCIERS


def rattacher(c, lot, mid, montant=None):
    """Dans la transaction ouverte : le mouvement (ou la part `montant` de lui) solde une créance / une dette de l'exercice précédent : classé au compte du bilan,
    sans effet sur le résultat. Une part : le mouvement est ventilé (la part rattachée, et le reste à classer). -> code."""
    r = c.execute("SELECT * FROM fin_mouvement WHERE id=?", (mid,)).fetchone()
    if r is None:
        return "mouvement_inconnu"
    if mid in parents_ventiles(c):
        return "mouvement_ventile"
    total = abs(r["montant_centimes"])
    compte = compte_anterieur(r["montant_centimes"])
    if not c.execute("SELECT 1 FROM fin_compte WHERE numero=?", (compte,)).fetchone():
        return "compte_inconnu"
    if montant is None or montant == total:
        poser(c, lot, mid, humain(compte, REGLE_ANTERIEUR))
        return "ok"
    if type(montant) is not int or not 0 < montant < total:
        return "montant_invalide"
    code, ids = ventiler(c, lot, mid, [(montant, "Règlement de l'exercice précédent", None), (total - montant, tiers_de(r).nom or (r["libelle"] or "")[:80] or "Reste", None)],
                         origine="anterieur")
    if code != "ok":
        return code
    c.execute("UPDATE fin_sous_mouvement SET origine='manuel' WHERE mouvement_id=?", (ids[1],))
    poser(c, lot, ids[0], humain(compte, REGLE_ANTERIEUR))
    return "ok"


RE_MONNAIE = re.compile(r"(?i)\b(chf|sfr|fr)\b\.?")


def montant_saisi(texte):
    """BILL-RC56 — montant tapé dans « Ventiler », tel qu'on le recopie d'un relevé ou d'une facture -> centimes (> 0) ou None. Acceptés : 1'234.50, 1’234,50,
    1 234.50, 1,234.50, 1.234,50, 420, CHF 420.–, et un signe (−800.00 recopié d'un débit) : seul le montant compte, le sens est celui du mouvement."""
    t = RE_MONNAIE.sub("", str(texte or ""))
    t = re.sub(r"[\s'’ʼ\u00a0\u202f]", "", t).replace("\u2212", "-").replace("–", "").replace("—", "")
    if t.endswith(".") or t.endswith(","):
        t = t[:-1]                                                            # « 420.– » : le tiret est retiré plus haut, le point reste
    t = t.strip("+")
    if t.startswith("-") or t.endswith("-"):
        t = t.strip("-")
    if "," in t and "." in t:                                                  # le dernier séparateur est celui des décimales, l'autre sépare les milliers
        dec = "," if t.rfind(",") > t.rfind(".") else "."
        mil = "." if dec == "," else ","
        if not re.fullmatch(r"\d{1,3}(\%s\d{3})*\%s\d{1,2}" % (mil, dec), t):
            return None
        t = t.replace(mil, "").replace(dec, ".")
    else:
        t = t.replace(",", ".")
    if not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", t):
        return None
    e, _, f = t.partition(".")
    n = int(e) * 100 + int((f + "00")[:2])
    return n if n > 0 else None


def lire_lignes_ventilation(form):
    """Formulaire « Ventiler » (montant_k, libelle_k, compte_k pour k = 1..LIGNES_VENTILATION_MAX) -> (lignes, saisie, erreurs). `lignes` : [(centimes, libellé,
    compte | None)] des lignes remplies ; `saisie` : {k: (montant tapé, libellé, compte)} pour réafficher le formulaire tel quel si la ventilation est refusée ;
    `erreurs` : {k: 'montant' | 'libelle' | 'compte'}. Une ligne entièrement vide est ignorée."""
    lignes, saisie, erreurs = [], {}, {}
    for k in range(1, LIGNES_VENTILATION_MAX + 1):
        mt, lib, cpt = (form.get("montant_%d" % k) or "").strip(), " ".join((form.get("libelle_%d" % k) or "").split()), (form.get("compte_%d" % k) or "").strip()
        if not mt and not lib and not cpt:
            continue
        saisie[k] = (mt[:40], lib[:120], cpt[:12])
        m = montant_saisi(mt)
        if m is None:
            erreurs[k] = "montant"
        elif not lib or len(lib) > 120:
            erreurs[k] = "libelle"
        elif cpt and not re.fullmatch(r"[0-9.]{3,12}", cpt):
            erreurs[k] = "compte"
        else:
            lignes.append((m, lib, cpt or None))
    return lignes, saisie, erreurs


def parse_lignes_ventilation(form):
    """Formulaire « Ventiler » -> [(centimes, libellé, compte | None)] ou None si une ligne commencée est invalide (voir `lire_lignes_ventilation`)."""
    lignes, _, erreurs = lire_lignes_ventilation(form)
    return None if erreurs else lignes
