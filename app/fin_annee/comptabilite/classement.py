"""BILL-RC54 — écrans de classement en lot : page « À classer » (un formulaire, « Valider la page »), liste « Tiers et règles », changer le compte d'un tiers,
ventiler un mouvement, le rattacher à l'exercice précédent, annuler un lot. S'appuie sur `service` (moteur, plan) et `apprentissage` (règles par tiers, lots).
Rien n'est classé à la place de l'humain : une règle apprise ne touche jamais un classement fait à la main ; tout geste est annulable d'un coup."""
from collections import Counter

from .. import journal
from . import apprentissage as appr, categorisation as cat, service as svc

PAGE = appr.PAGE


def _ensemble(c):
    return svc._ensemble(c)


# ------------------------------------------------------------------------------------------------------------------------- réévaluer quelques mouvements
def _reevaluer(c, lot, ids, ens=None):
    """Classe de nouveau (moteur complet : règles, seuil, exercice précédent) les mouvements `ids` qui ne sont pas classés à la main. -> nombre de changements."""
    if not ids:
        return 0
    ens = ens or _ensemble(c)
    sd = svc.seuil_c(c)
    anterieur = svc._proposeur_anterieur(c)
    n = 0
    for mid in ids:
        r = c.execute("SELECT m.*, z.etat, z.source FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id WHERE m.id=?", (mid,)).fetchone()
        if r is None or r["etat"] == "validee" or r["source"] == "rapprochement":
            continue
        res = cat.categoriser([svc.mvt_de(r)], ens, sd)[0]
        if res.etat == "categorisee":
            nouvel = appr.par_regle(res.categorie, res.regle)
        elif res.categorie_proposee is None and anterieur(r):
            nouvel = dict(compte=None, propose=appr.compte_anterieur(r["montant_centimes"]), source=None, regle="reglement-anterieur", etat="a_valider", motif="confirmation_obligatoire")
        else:
            nouvel = dict(compte=None, propose=res.categorie_proposee, source=None, regle=res.regle, etat="a_valider", motif=res.motif)
        n += appr.poser(c, lot, mid, nouvel)
    return n


def classer_parties(path, ids):
    """BILL-RC56 — juste après un découpage (import neuf ou relevé redéposé) : chaque facture d'un ordre groupé passe par le MÊME classement qu'un mouvement
    (règles apprises par tiers — IBAN ou nom —, grands livres de la fiduciaire, même tiers que l'an dernier, règles de base ; sinon une proposition à valider).
    Une partie déjà classée à la main n'est jamais touchée. Hors lot : annuler le découpage retire les parties et leurs classements.
    -> dict(classees, proposees, a_examiner) sur les parties `ids` qui existent encore."""
    ids = [int(i) for i in ids or ()]
    if not ids:
        return dict(classees=0, proposees=0, a_examiner=0)
    svc.initialiser(path)
    c = svc._open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            _reevaluer(c, None, ids)
            n = dict(classees=0, proposees=0, a_examiner=0)
            for k in range(0, len(ids), 500):
                lot = ids[k:k + 500]
                for r in c.execute("SELECT z.etat, z.propose FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id WHERE m.id IN (%s)" % ",".join("?" * len(lot)), lot):
                    if r["etat"] in ("categorisee", "validee"):
                        n["classees"] += 1
                    elif r["propose"]:
                        n["proposees"] += 1
                    else:
                        n["a_examiner"] += 1
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "parties_classees", compteur=n["classees"] + n["proposees"])
    return n


# ------------------------------------------------------------------------------------------------------------------------- page « À classer »
SOURCES = {"humain": "confirmé par vous", "rapprochement": "relié à une facture"}


def _source(r):
    if r["etat"] == "validee":
        return "rattaché à l'exercice précédent" if r["regle"] == appr.REGLE_ANTERIEUR else "classé par vous"
    if r["etat"] == "categorisee":
        if r["source"] == "rapprochement":
            return "relié à une facture"
        g = r["regle"] or ""
        if g.startswith("tiers-"):
            return "appris (même tiers)"
        if g.startswith("historique-"):
            return "même tiers que l'an dernier"
        if g.startswith("apprise-"):
            return "règle apprise"
        return "règle de base"
    if r["regle"] == "reglement-anterieur":
        return "proposé : règlement de l'exercice précédent"
    return "proposé" if r["propose"] else "à examiner"


def page_classement(path, filtre="a_valider", page=1):
    """Une page de 100 lignes : chaque mouvement classable (pas les totaux d'ordres groupés découpés) avec son compte pré-rempli (proposition ou compte actuel).
    `filtre` : « a_valider » (à valider et pas encore examinés) ou « tous » (aussi ceux déjà classés, pour corriger en lot)."""
    c = svc._open(path)
    try:
        ventiles = appr.parents_ventiles(c)
        parties = appr.parties(c)
        cond = "" if filtre == "tous" else "WHERE (z.mouvement_id IS NULL OR z.etat='a_valider')"
        rows = [r for r in c.execute("""SELECT m.*, z.compte, z.propose, z.source, z.regle, z.etat, z.motif FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id %s""" % cond)
                if r["id"] not in ventiles]
        if filtre == "tous":
            rows.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
        else:
            rows.sort(key=lambda r: (r["propose"] is None, r["date"], r["id"]))
        total = len(rows)
        pages = max(1, (total + PAGE - 1) // PAGE)
        page = min(max(1, page), pages)
        lignes = []
        for r in rows[(page - 1) * PAGE: page * PAGE]:
            l = svc._ligne_mouvement(r)
            l.update(etat=r["etat"] or "pas_examine", compte=r["compte"], propose=r["propose"], choix=r["compte"] or r["propose"] or "", source=_source(r), regle=r["regle"],
                     motif=r["motif"], partie_de=parties.get(r["id"]), rapproche=r["source"] == "rapprochement")
            lignes.append(l)
        return dict(lignes=lignes, total=total, page=page, pages=pages, filtre="tous" if filtre == "tous" else "a_valider")
    finally:
        c.close()


def valider_page(path, decisions):
    """« Valider la page » : `decisions` = [(mouvement_id, compte choisi ('' = rien), aussi_les_suivantes)]. Un mouvement à valider (ou pas encore examiné) avec un
    compte est classé ; un mouvement déjà classé ne l'est de nouveau que si le compte a changé. Un seul lot : « Annuler » défait toute la page.
    -> dict(classes, propages, refus=[(id, code)], lot)."""
    c = svc._open(path)
    refus, classes, motifs = [], 0, set()
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            lot = appr.ouvrir_lot(c, "page")
            ventiles = appr.parents_ventiles(c)
            for mid, compte, suivantes in decisions:
                compte = (compte or "").strip()
                if not compte:
                    continue
                e = appr._etat(c, mid)
                if e and e["etat"] in ("categorisee", "validee") and e["compte"] == compte:
                    continue                                                    # rien de changé sur cette ligne
                code, m = appr.classer_a_la_main(c, lot, mid, compte, bool(suivantes), ventiles)
                if code != "ok":
                    refus.append((mid, code))
                    continue
                classes += 1
                motifs.update(m)
            propages = appr.propager(c, lot, _ensemble(c), motifs, ventiles) if motifs else 0
            n = appr.fermer_lot(c, lot)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "page_validee", compteur=classes)
    return dict(classes=classes, propages=propages, refus=refus, lot=lot if n else None)


# ------------------------------------------------------------------------------------------------------------------------- « Tiers et règles »
def liste_tiers(path):
    """Un tiers par ligne (et par sens) : nom, compte actuel (règle apprise, sinon le compte le plus fréquent), nombre de mouvements, classés à la main, pas classés."""
    c = svc._open(path)
    try:
        ventiles = appr.parents_ventiles(c)
        regles = {}
        for g in c.execute("SELECT * FROM fin_regle_tiers WHERE active=1 ORDER BY source='appris', id"):
            regles["%s:%s|%s" % (g["genre"], g["cle"], g["sens"])] = dict(g)           # la règle apprise par l'humain écrase celle du grand livre
        noms = {k["numero"]: k["libelle"] for k in c.execute("SELECT numero, libelle FROM fin_compte")}
        groupes = {}
        sans = 0
        for r in c.execute("SELECT m.id, m.libelle, m.contrepartie, m.montant_centimes, z.compte, z.etat, z.source FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id"):
            if r["id"] in ventiles:
                continue
            t = appr.tiers_de(r)
            cle = ("nom:" + t.cle) if t.cle else (("iban:" + t.iban) if t.iban else None)
            if cle is None:
                sans += 1
                continue
            s = appr.sens_de(r["montant_centimes"])
            g = groupes.setdefault((cle, s), dict(cle=cle, sens=s, noms=Counter(), n=0, humains=0, non_classes=0, comptes=Counter(), ibans=set(), total=0))
            g["noms"][t.nom or ("IBAN …" + (t.iban_fin or ""))] += 1
            g["n"] += 1
            g["total"] += r["montant_centimes"]
            if t.iban:
                g["ibans"].add(t.iban)
            if r["etat"] == "validee":
                g["humains"] += 1
            if r["etat"] in ("validee", "categorisee"):
                g["comptes"][r["compte"]] += 1
            else:
                g["non_classes"] += 1
        out = []
        for (cle, s), g in groupes.items():
            regle = regles.get("%s|%s" % (cle, s))
            actuel = regle["compte"] if regle else (g["comptes"].most_common(1)[0][0] if g["comptes"] else None)
            out.append(dict(cle=cle, sens=s, nom=g["noms"].most_common(1)[0][0], n=g["n"], humains=g["humains"], non_classes=g["non_classes"], total=g["total"],
                            compte=actuel, compte_libelle=noms.get(actuel, ""), regle=regle, plusieurs_comptes=len(g["comptes"]) > 1,
                            comptes=[(k, noms.get(k, ""), n) for k, n in g["comptes"].most_common()]))
        out.sort(key=lambda x: (-x["n"], x["nom"].casefold()))
        return dict(tiers=out, sans_tiers=sans)
    finally:
        c.close()


def mouvements_du_tiers(path, cle, sens):
    """Mouvements d'un tiers (clé « nom:… » ou « iban:… ») et d'un sens, avec leur classement : pour « aussi ceux déjà classés à la main ? »."""
    c = svc._open(path)
    try:
        ventiles = appr.parents_ventiles(c)
        out = []
        for r in c.execute("SELECT m.*, z.compte, z.etat, z.source, z.regle, z.propose, z.motif FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id ORDER BY m.date DESC, m.id DESC"):
            if r["id"] in ventiles or appr.sens_de(r["montant_centimes"]) != sens:
                continue
            if cle in cat.cles_tiers(svc.mvt_de(r)):
                l = svc._ligne_mouvement(r)
                l.update(compte=r["compte"], etat=r["etat"] or "pas_examine", source=_source(r))
                out.append(l)
        return out
    finally:
        c.close()


def changer_tiers(path, cle, sens, compte, aussi=()):
    """Le compte d'un tiers change : la règle apprise est posée (nom et IBAN connus du tiers), tous ses mouvements PAS classés à la main sont reclassés ; ceux classés
    à la main ne le sont que si leur identifiant est dans `aussi` (choix explicite de la personne). Un lot. -> dict(code, reclasses, humains, lot)."""
    if sens not in ("debit", "credit") or not cle or ":" not in cle:
        return dict(code="tiers_inconnu")
    genre, valeur = cle.split(":", 1)
    if genre not in ("nom", "iban"):
        return dict(code="tiers_inconnu")
    c = svc._open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            refus = appr.verifier_compte(c, -1 if sens == "debit" else 1, compte)
            if refus:
                c.execute("ROLLBACK")
                return dict(code=refus)
            ventiles = appr.parents_ventiles(c)
            membres = [r for r in c.execute("SELECT m.*, z.etat FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id").fetchall()
                       if r["id"] not in ventiles and appr.sens_de(r["montant_centimes"]) == sens and cle in cat.cles_tiers(svc.mvt_de(r))]
            if not membres:
                c.execute("ROLLBACK")
                return dict(code="tiers_inconnu")
            lot = appr.ouvrir_lot(c, "tiers")
            noms = Counter(appr.tiers_de(r).nom for r in membres if appr.tiers_de(r).nom)
            nom = noms.most_common(1)[0][0] if noms else valeur[:80]
            motifs = {cle}
            appr._poser_regle(c, lot, genre, valeur, sens, compte, nom)
            for iban in {appr.tiers_de(r).iban for r in membres if appr.tiers_de(r).iban}:     # l'IBAN passe avant le nom : ses règles suivent
                if genre == "nom":
                    appr._poser_regle(c, lot, "iban", iban, sens, compte, nom)
                    motifs.add("iban:" + iban)
            ens = _ensemble(c)
            reclasses = appr.propager(c, lot, ens, motifs, ventiles)
            humains = 0
            voulus = {int(x) for x in aussi}
            for r in membres:
                if r["id"] in voulus and r["etat"] == "validee":
                    humains += appr.poser(c, lot, r["id"], appr.humain(compte))
            n = appr.fermer_lot(c, lot)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "tiers_change", compteur=reclasses + humains)
    return dict(code="ok", reclasses=reclasses, humains=humains, lot=lot if n else None)


def regles_tiers(path):
    c = svc._open(path)
    try:
        return [dict(r) for r in c.execute("""SELECT g.*, k.libelle AS compte_libelle FROM fin_regle_tiers g JOIN fin_compte k ON k.numero=g.compte ORDER BY g.active DESC, g.nom, g.sens, g.source""")]
    finally:
        c.close()


def desactiver_regle_tiers(path, regle_id):
    """La règle ne s'applique plus ; les mouvements qu'elle avait classés sont réexaminés avec les règles restantes (jamais ceux classés à la main). Un lot."""
    c = svc._open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            g = c.execute("SELECT * FROM fin_regle_tiers WHERE id=? AND active=1", (regle_id,)).fetchone()
            if g is None:
                c.execute("ROLLBACK")
                return None
            lot = appr.ouvrir_lot(c, "regle")
            c.execute("UPDATE fin_regle_tiers SET active=0, maj_le=? WHERE id=?", (appr._now(), regle_id))
            appr._noter_regle(c, lot, regle_id, dict(compte=g["compte"], active=1), dict(compte=g["compte"], active=0))
            ids = [r[0] for r in c.execute("SELECT mouvement_id FROM fin_categorisation WHERE etat='categorisee' AND regle=?", ("tiers-%d" % regle_id,))]
            n = _reevaluer(c, lot, ids)
            appr.fermer_lot(c, lot)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "regle_tiers_desactivee", compteur=n)
    return n


# ------------------------------------------------------------------------------------------------------------------------- un mouvement : ventiler, rattacher
def detail(path, mouvement_id):
    c = svc._open(path)
    try:
        r = c.execute("SELECT m.*, z.compte, z.propose, z.source, z.regle, z.etat, z.motif FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id WHERE m.id=?",
                      (mouvement_id,)).fetchone()
        if r is None:
            return None
        l = svc._ligne_mouvement(r)
        l.update(compte=r["compte"], propose=r["propose"], etat=r["etat"] or "pas_examine", source=_source(r), regle=r["regle"])
        p = c.execute("SELECT parent_id, origine FROM fin_sous_mouvement WHERE mouvement_id=?", (mouvement_id,)).fetchone()
        l["parent"] = p["parent_id"] if p else None
        l["parties"] = []
        for q in c.execute("""SELECT m.*, s.origine, s.rang, z.compte, z.etat, z.source, z.regle, z.propose, z.motif FROM fin_sous_mouvement s JOIN fin_mouvement m ON m.id=s.mouvement_id
                              LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id WHERE s.parent_id=? ORDER BY s.rang""", (mouvement_id,)):
            x = svc._ligne_mouvement(q)
            x.update(compte=q["compte"], propose=q["propose"], etat=q["etat"] or "pas_examine", source=_source(q), origine=q["origine"])
            l["parties"].append(x)
        s = c.execute("SELECT motif, nb_lignes FROM fin_ordre_signale WHERE mouvement_id=?", (mouvement_id,)).fetchone()
        l["signale"] = dict(s) if s else None
        from ..importation.service import est_ordre_groupe                 # BILL-RC56 : « redéposez le CSV » plutôt que tout retaper
        l["ordre_groupe"] = r["montant_centimes"] < 0 and est_ordre_groupe(r["libelle"])
        try:
            l["rapproche"] = bool(c.execute("SELECT 1 FROM fin_rapprochement WHERE mouvement_id=? AND statut='actif' LIMIT 1", (mouvement_id,)).fetchone())
        except Exception:
            l["rapproche"] = False
        try:          # BILL-RAPPROCHER-HISTORIQUE : relié à une facture historique = rapproché aussi
            l["rapproche"] = l["rapproche"] or bool(c.execute("SELECT 1 FROM fin_rapprochement_historique WHERE mouvement_id=? AND statut='actif' LIMIT 1", (mouvement_id,)).fetchone())
        except Exception:
            pass
        return l
    finally:
        c.close()


def ventiler(path, mouvement_id, lignes):
    """Ventile un mouvement en parties (somme = total) ; une partie avec un compte est classée (et son tiers appris) ; les autres passent au moteur. Un lot.
    -> dict(code, lot)."""
    c = svc._open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            lot = appr.ouvrir_lot(c, "ventilation")
            code, ids = appr.ventiler(c, lot, mouvement_id, [(m, lib, k) for m, lib, k in lignes])
            if code != "ok":
                t = c.execute("SELECT montant_centimes FROM fin_mouvement WHERE id=?", (mouvement_id,)).fetchone()
                c.execute("ROLLBACK")
                return dict(code=code, total=abs(t[0]) if t else None)
            motifs = set()
            for nid, (_, _, compte) in zip(ids, lignes):
                if compte:
                    code, m = appr.classer_a_la_main(c, lot, nid, compte, True)
                    if code != "ok":
                        c.execute("ROLLBACK")
                        return dict(code=code)
                    motifs.update(m)
            ens = _ensemble(c)
            appr.propager(c, lot, ens, motifs)
            _reevaluer(c, lot, [nid for nid, l in zip(ids, lignes) if not l[2]], ens)
            appr.fermer_lot(c, lot)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "mouvement_ventile", compteur=len(lignes))
    return dict(code="ok", lot=lot)


def rattacher(path, mouvement_id, montant=None):
    """« Rattaché à l'exercice précédent » (tout le mouvement, ou la part `montant`). Un lot. -> dict(code, lot)."""
    c = svc._open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            lot = appr.ouvrir_lot(c, "anterieur")
            code = appr.rattacher(c, lot, mouvement_id, montant)
            if code != "ok":
                c.execute("ROLLBACK")
                return dict(code=code)
            reste = [r[0] for r in c.execute("SELECT mouvement_id FROM fin_sous_mouvement WHERE parent_id=? AND origine='manuel'", (mouvement_id,))]
            _reevaluer(c, lot, reste)
            appr.fermer_lot(c, lot)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "rattache_exercice_precedent", compteur=1)
    return dict(code="ok", lot=lot)


def annuler(path, lot_id):
    return appr.annuler_lot(path, lot_id)
