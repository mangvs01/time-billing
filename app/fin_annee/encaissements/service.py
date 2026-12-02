"""BILL-REVENUS-ENCAISSEMENT (retour du propriétaire, 02/12/2026 : « un revenu compte à la date d'encaissement seulement ; pour faire une projection du bilan, tu dois me
permettre d'arbitrer si les factures ont été payées ou pas, si elles doivent être comptabilisées ou pas »).

1) encaissements() : chaque paiement de client reçu sur le compte UBS, à sa DATE DE BANQUE, avec la facture qu'il règle :
   - paiement rapproché d'une facture émise (une facture payée en plusieurs fois = un encaissement par versement, chacun à sa date) ;
   - paiement relié à une facture historique ;
   - paiement classé « Débiteurs » (1100) sans facture reliée : compté, dit « pas encore relié à une facture » (un remboursement à un client compte en moins).
   Mêmes règles que le grand livre pour savoir si un paiement est un paiement de client (un mouvement classé ailleurs, par exemple en produit 3…, n'est pas repris ici :
   il est déjà compté par son classement). Lecture seule des deux bases.
2) ecran() : « Factures à arbitrer » d'un exercice = ses factures émises PAS ou PAS ENTIÈREMENT encaissées, les choix du propriétaire, et le bénéfice projeté
   (grand livre, puis revenus à l'encaissement avant et après ses choix). Les choix ne changent JAMAIS la facture ni le grand livre : seulement cette projection.
3) choisir() / remettre() : enregistrent un choix (table fin_facture_arbitrage, v12 ; rien ne s'efface). Journal : codes et compteurs seulement."""
import sqlite3
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

from .. import journal
from ..grandlivre import moteur as mo, service as gl
from ..impot import service as impot
from ..paiements import facturation, service as paiements_service
from . import calcul

SOURCES_FACTURE = ("facture", "avoir", "facture_historique")          # écritures du grand livre qui comptent le revenu à la date de la FACTURE
FACTURE, HISTORIQUE, NON_RELIE = "facture", "historique", "non_relie"


def _now(): return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def _jj(iso): return "%s.%s.%s" % (iso[8:10], iso[5:7], iso[:4])


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def _table(c, nom): return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nom,)).fetchone() is not None


# --------------------------------------------------------------------------------------------------------------------------------------- 1. encaissements
def _lire_fin(fin_path):
    c = _open(fin_path)
    try:
        # comme le grand livre : un mouvement découpé (ordre groupé, ventilation) compte par SES PARTIES
        mouvements = [dict(r) for r in c.execute("""SELECT m.id, m.date, m.montant_centimes, m.libelle, m.contrepartie, m.ref_banque, z.compte AS compte_classe FROM fin_mouvement m
                                                    LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id AND z.etat IN ('categorisee','validee')
                                                    WHERE m.id NOT IN (SELECT parent_id FROM fin_sous_mouvement) ORDER BY m.date, m.id""")]
        liens = [dict(r) for r in c.execute("SELECT id, mouvement_id, facture_id, facture_numero, montant_centimes FROM fin_rapprochement WHERE statut='actif' ORDER BY id")]
        lh = paiements_service.liens_historiques(c)
    finally: c.close()
    return mouvements, liens, lh


def _piece(m, quoi):
    p = "Relevé UBS du %s" % _jj(m["date"])
    if m.get("ref_banque"): p += ", réf. banque " + m["ref_banque"][:40]
    return p + (" ; " + quoi if quoi else "")


def encaissements(fin_path, billing_path):
    """[{date (de banque), mouvement_id, genre, facture_id, numero, facture_date, client, montant (TTC reçu), honoraires, reduction, revenu, rang, nombre, libelle, piece}],
    du plus ancien au plus récent. Montants en centimes ; revenu = honoraires − réduction (la part de TVA éventuelle n'est pas un revenu)."""
    mouvements, liens, lh = _lire_fin(fin_path)
    mat = {f["id"]: f for f in facturation.ecritures_factures(billing_path)["factures"]}
    infos = {f["id"]: f for f in facturation.factures(billing_path)}
    hist = {h["id"]: h for h in facturation.historiques(billing_path)}
    par_mvt, par_mvt_h = {}, {}
    for l in liens: par_mvt.setdefault(l["mouvement_id"], []).append(l)
    for l in lh: par_mvt_h.setdefault(l["mouvement_id"], []).append(l)
    bruts = []          # (mouvement, lien numéroté | lien historique | None, montant)
    for m in mouvements:
        montant, classe = m["montant_centimes"], m["compte_classe"]
        if montant == 0 or classe not in (None, mo.DEBITEURS): continue          # classé ailleurs : pas un paiement de client (ou déjà compté par son classement)
        ls, lsh = par_mvt.get(m["id"], []), par_mvt_h.get(m["id"], [])
        lie = sum(l["montant_centimes"] for l in ls + lsh)
        if classe is None and not (montant > 0 and 0 < lie <= montant): continue          # pas classé et pas (correctement) relié : compte d'attente, comme au grand livre
        for l in ls: bruts.append((m, ("f", l), l["montant_centimes"]))
        for l in lsh: bruts.append((m, ("h", l), l["montant_centimes"]))
        if classe == mo.DEBITEURS and montant - lie != 0 and (montant < 0 or montant > lie): bruts.append((m, None, montant - lie if montant > 0 else montant))
    # parts de revenu par CUMUL, facture par facture, dans l'ordre des dates de banque
    par_facture = {}
    for i, (m, l, mt) in enumerate(bruts):
        if l and l[0] == "f": par_facture.setdefault(l[1]["facture_id"], []).append(i)
    parts = {}
    for fid, idx in par_facture.items():
        idx.sort(key=lambda i: (bruts[i][0]["date"], bruts[i][1][1]["id"]))
        f = mat.get(fid) or dict(ht=0, remise=0, ttc=0)
        for k, (i, (h, r)) in enumerate(zip(idx, calcul.versements(f, [bruts[i][2] for i in idx]))): parts[i] = (h, r, k + 1, len(idx))
    out = []
    for i, (m, l, mt) in enumerate(bruts):
        if l is None:
            out.append(dict(date=m["date"], mouvement_id=m["id"], genre=NON_RELIE, facture_id=None, numero="", facture_date=None, client="", montant=mt, honoraires=mt, reduction=0,
                            revenu=mt, rang=1, nombre=1, libelle=("Paiement de client pas encore relié à une facture" if mt > 0 else "Remboursement à un client")
                            + ((" — " + (m["contrepartie"] or m["libelle"] or "").strip()[:60]) if (m["contrepartie"] or m["libelle"]) else ""),
                            piece=_piece(m, "à relier dans « Paiements et factures »" if mt > 0 else "")))
        elif l[0] == "h":
            h = hist.get(l[1]["historique_id"]) or {}
            quoi = "facture historique du %s%s" % (_jj(l[1]["facture_date"]), (" (réf. %s)" % h["ref"]) if h.get("ref") else "")
            out.append(dict(date=m["date"], mouvement_id=m["id"], genre=HISTORIQUE, facture_id=None, numero=h.get("ref") or "", facture_date=l[1]["facture_date"], client=h.get("mandat") or "",
                            montant=mt, honoraires=mt, reduction=0, revenu=mt, rang=1, nombre=1, libelle="Encaissement d'une " + quoi, piece=_piece(m, quoi)))
        else:
            ln = l[1]; f = infos.get(ln["facture_id"]) or {}; h, r, k, n = parts[i]
            fd = f.get("date") or (mat.get(ln["facture_id"]) or {}).get("date")
            quoi = "facture %s%s" % (ln["facture_numero"], (" du %s" % _jj(fd)) if fd else "")
            out.append(dict(date=m["date"], mouvement_id=m["id"], genre=FACTURE, facture_id=ln["facture_id"], numero=ln["facture_numero"], facture_date=fd, client=f.get("client") or "",
                            montant=mt, honoraires=h, reduction=r, revenu=h - r, rang=k, nombre=n,
                            libelle="Encaissement de la " + quoi + ((" — " + f["client"][:60]) if f.get("client") else "") + ((" (versement %d sur %d)" % (k, n)) if n > 1 else ""),
                            piece=_piece(m, quoi)))
    out.sort(key=lambda x: (x["date"], x["mouvement_id"], x["numero"]))
    return out


def lignes_categories(encs, plan, debut, fin, Ligne, revenu):
    """Lignes de revenus pour l'écran « Catégories » (module categories/calcul : Ligne et côté « revenu » passés en paramètre pour ne pas en dépendre ici) :
    honoraires (3400) et rabais (3800, en moins) de chaque encaissement daté entre debut et fin (dates de banque)."""
    out = []
    for x in encs:
        if not debut <= x["date"] <= fin: continue
        if x["honoraires"]:
            out.append(Ligne(date=x["date"], categorie=calcul.HONORAIRES, libelle_categorie=plan.get(calcul.HONORAIRES, calcul.HONORAIRES), cote=revenu, montant=x["honoraires"],
                             libelle=x["libelle"], piece=x["piece"]))
        if x["reduction"]:
            out.append(Ligne(date=x["date"], categorie=calcul.REDUCTIONS, libelle_categorie=plan.get(calcul.REDUCTIONS, calcul.REDUCTIONS), cote=revenu, montant=-x["reduction"],
                             libelle="Rabais de la facture — " + x["libelle"], piece=x["piece"]))
    return out


# --------------------------------------------------------------------------------------------------------------------------------------- 2. choix du propriétaire
def choix(fin_path):
    """{facture_id: dict(id, numero, payee, compter, cree_le)} des choix ACTIFS. Table absente (base v11) : {}."""
    c = _open(fin_path)
    try:
        if not _table(c, "fin_facture_arbitrage"): return {}
        return {r["facture_id"]: dict(id=r["id"], numero=r["facture_numero"], payee=r["payee"], compter=r["compter"], cree_le=r["cree_le"])
                for r in c.execute("SELECT * FROM fin_facture_arbitrage WHERE statut='actif'")}
    finally: c.close()


def _facture(billing_path, facture_id):
    return next((f for f in facturation.factures(billing_path) if f["id"] == facture_id), None)


def choisir(fin_path, billing_path, facture_id, champ, valeur):
    """Un clic : champ 'payee' (1 payée / 0 pas encore payée) ou 'compter' (1 à compter / 0 à ne pas compter).
    -> 'ok' | 'deja' (rien ne change) | 'facture_inconnue' | 'choix_invalide'. Ne touche ni la facture ni le grand livre."""
    try: valeur = int(valeur)
    except (TypeError, ValueError): return "choix_invalide"
    if champ not in ("payee", "compter") or valeur not in (0, 1): return "choix_invalide"
    f = _facture(billing_path, facture_id) if isinstance(facture_id, int) and facture_id > 0 else None
    if f is None: return "facture_inconnue"
    c = _open(fin_path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT id, facture_numero, payee, compter FROM fin_facture_arbitrage WHERE facture_id=? AND statut='actif'", (facture_id,)).fetchone()
            actuel = (r["payee"], r["compter"]) if r and r["facture_numero"] == f["numero"] else calcul.DEFAUT
            nouveau = calcul.etat_suivant(actuel, champ, valeur)
            if nouveau == actuel and (r is None or r["facture_numero"] == f["numero"]):
                c.execute("ROLLBACK"); return "deja"
            now = _now()
            if r: c.execute("UPDATE fin_facture_arbitrage SET statut=?, fin_le=? WHERE id=?", ("remis" if nouveau == calcul.DEFAUT else "remplace", now, r["id"]))
            if nouveau != calcul.DEFAUT:
                c.execute("INSERT INTO fin_facture_arbitrage(facture_id,facture_numero,payee,compter,statut,cree_le) VALUES(?,?,?,?,'actif',?)",
                          (facture_id, f["numero"][:40], nouveau[0], nouveau[1], now))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally: c.close()
    journal.log(fin_path, "arbitrage_choisi", compteur=1)
    return "ok"


def remettre(fin_path, facture_id):
    """« Remettre comme avant » : le choix actif passe à « remis » (rien ne s'efface) ; la facture revient au réglage par défaut. -> vrai si un choix a été remis."""
    c = _open(fin_path)
    try: n = c.execute("UPDATE fin_facture_arbitrage SET statut='remis', fin_le=? WHERE facture_id=? AND statut='actif'", (_now(), facture_id)).rowcount
    finally: c.close()
    if n: journal.log(fin_path, "arbitrage_remis", compteur=n)
    return bool(n)


# --------------------------------------------------------------------------------------------------------------------------------------- 3. écran « Factures à arbitrer »
def annees(billing_path, aujourd_hui):
    an = int(aujourd_hui[:4])
    vus = {int(f["date"][:4]) for f in facturation.factures(billing_path) if (f.get("date") or "")[:4].isdigit()} | {an}
    return sorted(a for a in vus if 2000 <= a <= an)


def _fin_mois(iso):
    d = date.fromisoformat(iso); return date(d.year, d.month, monthrange(d.year, d.month)[1]).isoformat()


def ecran(fin_path, billing_path, annee, aujourd_hui):
    """Tout ce que l'écran affiche. Lève mo.ErreurComptable (contrôle bloquant du grand livre), sqlite3.Error / OSError si une base est indisponible."""
    g = gl.construire(fin_path, billing_path, annee, aujourd_hui)
    debut, fin = "%04d-01-01" % annee, "%04d-12-31" % annee
    encs = encaissements(fin_path, billing_path)
    mat = {f["id"]: f for f in facturation.ecritures_factures(billing_path)["factures"]}
    ch = choix(fin_path)
    paye, recus = {}, {}
    for x in encs:
        if x["genre"] == FACTURE:
            paye[x["facture_id"]] = paye.get(x["facture_id"], 0) + x["montant"]; recus.setdefault(x["facture_id"], []).append((x["date"], x["montant"]))
    liste = []
    for f in facturation.factures(billing_path):
        if not debut <= f["date"] <= fin: continue
        p = paye.get(f["id"], 0); reste = max(0, f["du"] - p)
        if reste <= 0: continue
        c = ch.get(f["id"])
        if c and c["numero"] != f["numero"]: c = None          # numéro changé (base restaurée…) : l'ancien choix ne s'applique plus
        payee, compter = (c["payee"], c["compter"]) if c else calcul.DEFAUT
        revenu = calcul.revenu_entre(mat.get(f["id"]) or dict(ht=reste, remise=0, ttc=reste), p, p + reste)
        liste.append(dict(id=f["id"], numero=f["numero"], date=f["date"], client=f["client"], projet=f.get("projet") or "", ttc=f["ttc"], avoirs=f["avoirs"] + f["compensations"],
                          paye=p, recus=recus.get(f["id"], []), reste=reste, revenu=revenu, payee=payee, compter=compter, choisi=c is not None,
                          comptee=calcul.comptee(payee, compter), raison=calcul.raison(payee, compter), partielle=p > 0))
    comptees = [x for x in liste if x["comptee"]]; autres = [x for x in liste if not x["comptee"]]
    # --- bénéfice projeté de l'exercice (avant tout impôt sur le bénéfice)
    b_gl = g["impot"]["avant"]["total"]
    r_factures = sum(c - d for e in g["ecritures"] if e.statut == mo.REEL and e.source in SOURCES_FACTURE for compte, d, c in e.lignes if compte[:1] == "3")
    r_encaisse = sum(x["revenu"] for x in encs if debut <= x["date"] <= fin)
    delai = g["delai"]
    carnet_apres = sum(l["montant"] for l in g["carnet"]["lignes"] if l["montant"] > 0 and (date.fromisoformat(_fin_mois(l["mois"] + "-01")) + timedelta(days=delai)).isoformat() > fin)
    b_avant = b_gl - r_factures + r_encaisse - carnet_apres
    ajout = sum(x["revenu"] for x in comptees)
    b_apres = b_avant + ajout

    def impot_sur(b):
        try:
            est = impot.estimation(fin_path, annee, b, g["ouverture"], charge_deja_comptee=g["impot"].get("charge_deja_comptee", 0))
        except (sqlite3.Error, OSError): return None
        return est["calcul"]["impot_total"] if est.get("calculable") else None
    nb_marquees = sum(1 for x in liste if x["payee"])
    return dict(annee=annee, liste=liste, comptees=dict(nombre=len(comptees), reste=sum(x["reste"] for x in comptees), revenu=ajout),
                pas_comptees=dict(nombre=len(autres), reste=sum(x["reste"] for x in autres), revenu=sum(x["revenu"] for x in autres)), nb_marquees=nb_marquees,
                benefice=dict(grand_livre=b_gl, factures=r_factures, encaisse=r_encaisse, carnet_apres=carnet_apres, avant=b_avant, apres=b_apres, effet=b_apres - b_avant,
                              impot_avant=impot_sur(b_avant), impot_apres=impot_sur(b_apres)),
                bascule=g["bascule"], annees=annees(billing_path, aujourd_hui), delai=delai)
