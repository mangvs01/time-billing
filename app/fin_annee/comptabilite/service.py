"""Plan comptable et catégorisation (lot F3) sur fin-annee.db : comptes, import du plan de la fiduciaire, classement des mouvements en comptes, file « à valider », règles apprises.
N'ouvre JAMAIS la base de facturation. Journal : codes et compteurs seulement (aucun libellé, montant, nom, numéro de compte)."""
import hashlib
import os
import re
import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Optional

from .. import journal
from ..importation import tiers as tierslib
from ..importation.modele import ErreurFormat
from . import apprentissage as appr, categorisation as cat, plan

SEUIL_DEFAUT = 300000          # centimes : un débit de charge de 3 000 CHF ou plus n'est jamais classé seul (charge ou investissement ?) — valeur par défaut, réglable
COMPTE_DEBITEURS = "1100"
COMPTE_BANQUE = "1020"
PRIORITE_APPRISE = 5           # une règle apprise est PLUS précise que les règles de base : elle passe avant elles
FICHIER_REGLES = os.path.join(plan.DONNEES, "regles-societe.json")


@dataclass(frozen=True)
class Mvt:
    """Mouvement vu par le moteur (mêmes noms de champs que la Transaction d'Akin)."""
    identifiant: str
    libelle: str
    contrepartie: Optional[str]
    reference: Optional[str]
    montant_centimes: int
    compte: str = ""
    tiers_iban: Optional[str] = None     # BILL-RC54 : empreinte de l'IBAN du tiers (règles « même tiers »)
    tiers_cle: Optional[str] = None      # BILL-RC54 : nom du tiers normalisé


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def mvt_de(r):
    """Ligne de fin_mouvement -> Mvt, avec son tiers (BILL-RC54 : nom isolé du libellé UBS, IBAN du tiers en empreinte)."""
    t = tierslib.pour_mouvement(r["libelle"] or "", r["contrepartie"])
    return Mvt(str(r["id"]), r["libelle"] or "", r["contrepartie"], r["reference"], r["montant_centimes"], tiers_iban=t.iban, tiers_cle=t.cle)


_mvt = mvt_de


# ------------------------------------------------------------------------------------------------------------------------------- plan comptable
def initialiser(path):
    """Installe le jeu de départ (plan PME) s'il manque : INSERT OR IGNORE, idempotent. Retourne le nombre de comptes ajoutés."""
    doc = plan.lire_plan_pme()
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        n = 0
        for d in doc["comptes"]:
            n += c.execute("INSERT OR IGNORE INTO fin_compte(numero,libelle,classe,nature,origine,utilise,note) VALUES(?,?,?,?,'pme',?,?)",
                           (d["numero"], d["libelle"], d["classe"], d["nature"], d["utilise"], d["note"])).rowcount
        # BILL-RC54-GL (01/12/2026) : société assujettie à la TVA (superviseur) -> le compte 2200 du plan de départ, encore « non utilisé » avec la note d'origine, devient
        # utilisé (les paiements à l'ESTV y vont). Seulement la ligne d'origine intacte : un compte modifié ou importé de la fiduciaire n'est pas touché.
        tva = next((d for d in doc["comptes"] if d["numero"] == "2200"), None)
        if tva is not None and tva["utilise"]:
            c.execute("UPDATE fin_compte SET utilise=1, note=? WHERE numero='2200' AND origine='pme' AND utilise=0 AND note LIKE '%non assujettie%'", (tva["note"],))
        prealable = next((d for d in doc["comptes"] if d["numero"] == "1170"), None)        # 1170 reste non utilisé : seule sa note (« non assujettie ») est mise à jour
        if prealable is not None and prealable["note"] and "non assujettie" not in prealable["note"]:
            c.execute("UPDATE fin_compte SET note=? WHERE numero='1170' AND origine='pme' AND note LIKE '%non assujettie%'", (prealable["note"],))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK"); raise
    finally: c.close()
    if n: journal.log(path, "plan_initialise", compteur=n)
    return n


def comptes(path):
    """Tous les comptes avec leur usage (nombre de mouvements classés)."""
    c = _open(path)
    try:
        return [dict(r) for r in c.execute("""SELECT k.*, (SELECT COUNT(*) FROM fin_categorisation z WHERE z.compte=k.numero) AS usages,
                 (SELECT COUNT(*) FROM fin_regle g WHERE g.compte=k.numero) AS regles_apprises FROM fin_compte k ORDER BY k.numero""")]
    finally: c.close()


def _plan(c):
    return {r["numero"]: cat.Compte(r["numero"], r["libelle"], r["nature"]) for r in c.execute("SELECT numero,libelle,nature FROM fin_compte")}


ATTENDU = ("Ce que j'attends : un fichier texte (CSV) avec une ligne de titres et au moins deux colonnes, le numéro du compte et son libellé "
           "(« Numéro » / « Konto » / « Account » et « Libellé » / « Bezeichnung » / « Name »…). Dans Excel : Enregistrer sous → CSV UTF-8.")


def message_plan(code, detail=None):
    """Texte clair en français d'un refus (code de plan.py). `detail` (numéro de ligne, titres trouvés…) vient du lecteur ; il n'est jamais écrit au journal."""
    d = detail or {}
    ligne = " (ligne %d)" % d["ligne"] if d.get("ligne") else ""
    if code == "format_non_csv": return "Ce fichier est %s, pas un fichier texte (CSV). Ouvrez-le dans Excel puis enregistrez-le en « CSV UTF-8 », ou demandez à la fiduciaire un export CSV du plan comptable." % d.get("quoi", "d'un autre format")
    if code == "colonne_absente":
        trouvees = d.get("trouvees") or []
        vu = " Les titres trouvés sont : %s." % ", ".join("« %s »" % t[:30] for t in trouvees) if trouvees else ""
        return "Je ne reconnais pas ce format : je ne trouve pas à la fois une colonne « numéro de compte » et une colonne « libellé ».%s %s" % (vu, ATTENDU)
    if code == "entete_absent": return "Je ne reconnais pas ce format : aucune ligne de titres séparés par « ; », une virgule ou une tabulation. %s" % ATTENDU
    if code == "colonne_ambigue":
        cols = d.get("colonnes") or []
        role = {"numero": "« numéro »", "libelle": "« libellé »", "pme": "« équivalent PME »"}.get(d.get("role"), "le même rôle")
        return "Deux colonnes pourraient être la colonne %s (%s)%s : gardez-en une seule dans le fichier, puis recommencez." % (role, " et ".join("« %s »" % c[:30] for c in cols), ligne)
    if code == "numero_invalide":
        v = " « %s »" % d["valeur"] if d.get("valeur") else ""
        return "Le numéro de compte%s%s n'est pas valide (3 à 8 chiffres, ne commençant pas par 0, avec éventuellement un suffixe de sous-compte comme « .1 »). Rien n'a été enregistré : corrigez cette ligne dans le fichier." % (v, ligne)
    if code == "numero_en_double":
        return "Le numéro de compte %s apparaît deux fois (lignes %s et %s) : un numéro ne peut désigner qu'un seul compte." % (d.get("valeur", ""), d.get("premiere", "?"), d.get("ligne", "?"))
    if code == "libelle_invalide": return "Un libellé est vide ou trop long (160 caractères au plus)%s." % ligne
    if code == "ligne_trop_courte": return "Une ligne a moins de colonnes que la ligne de titres%s." % ligne
    if code == "numero_pme_invalide": return "Un numéro de compte PME équivalent n'est pas valide%s." % ligne
    return {"fichier_vide": "Le fichier est vide.", "fichier_trop_volumineux": "Le fichier dépasse 1 Mo.", "octets_nuls": "Ce fichier n'est pas un fichier texte (CSV).",
            "encodage_incorrect": "Le fichier n'est ni en UTF-8, ni en UTF-16, ni en Windows-1252 : enregistrez-le en « CSV UTF-8 » depuis Excel.",
            "csv_mal_forme": "Le fichier CSV est mal formé (guillemets non fermés ou mal placés).", "trop_de_lignes": "Trop de lignes (3 000 au plus).",
            "aucune_ligne": "Le fichier ne contient aucun compte (que des titres ou des lignes vides).", "formulaire_invalide": "La confirmation ne contient plus le fichier lu : recommencez en choisissant à nouveau le fichier."}.get(code, "Fichier refusé.")


def _cibler(c, lignes):
    """Dans la transaction ouverte : relie ou ajoute chaque ligne du plan fiduciaire. -> (relies, ajoutes, sans_equivalent, détail par ligne [(numéro, libellé, statut, compte PME relié)]).
    Lève ErreurFormat('numero_pme_inconnu') si un équivalent PME indiqué n'existe pas."""
    pme = {r["numero"]: r["libelle"] for r in c.execute("SELECT numero,libelle FROM fin_compte WHERE origine='pme'")}
    c.execute("UPDATE fin_compte SET numero_fiduciaire=NULL, libelle_fiduciaire=NULL WHERE origine='pme'")
    relies = ajoutes = 0
    detail = []
    for l in lignes:
        cible = l["pme"] if l["pme"] else (l["numero"] if l["numero"] in pme else None)
        if l["pme"] and l["pme"] not in pme: raise ErreurFormat("numero_pme_inconnu")
        if cible and cible in pme:
            c.execute("UPDATE fin_compte SET numero_fiduciaire=?, libelle_fiduciaire=? WHERE numero=?", (l["numero"], l["libelle"], cible)); relies += 1
            detail.append((l["numero"], l["libelle"], "relie", cible, pme[cible]))
        else:
            ex = c.execute("SELECT origine FROM fin_compte WHERE numero=?", (l["numero"],)).fetchone()
            if ex is None:
                c.execute("INSERT INTO fin_compte(numero,libelle,classe,nature,origine,numero_fiduciaire,libelle_fiduciaire,utilise) VALUES(?,?,?,?, 'fiduciaire',?,?,1)",
                          (l["numero"], l["libelle"], l["classe"], l["nature"], l["numero"], l["libelle"])); ajoutes += 1
                detail.append((l["numero"], l["libelle"], "ajoute", None, None))
            else:
                c.execute("UPDATE fin_compte SET libelle=?, numero_fiduciaire=?, libelle_fiduciaire=? WHERE numero=?", (l["libelle"], l["numero"], l["libelle"], l["numero"]))
                detail.append((l["numero"], l["libelle"], "deja", None, None))
    sans = c.execute("SELECT COUNT(*) FROM fin_compte WHERE origine='pme' AND numero_fiduciaire IS NULL AND utilise=1").fetchone()[0]
    return relies, ajoutes, sans, detail


def _refus_import(path, e, sha):
    journal.log(path, "plan_import_rejete", compteur=1, empreinte=sha)
    code = str(e)
    if code == "numero_pme_inconnu": return dict(ok=False, motif=code, texte="Un numéro PME indiqué n'existe pas dans le plan de départ : aucun compte n'a été modifié.")
    return dict(ok=False, motif=code, texte=message_plan(code, getattr(e, "detail", None)))


def apercu_plan(path, octets):
    """« Voici ce que j'ai compris » : lit le CSV et simule l'import SANS RIEN ÉCRIRE (la transaction est annulée). -> dict(ok=True, analyse=…, relies, ajoutes, sans_equivalent, lignes=[…], empreinte)
    ou dict(ok=False, motif, texte). Journal : « plan_apercu » (compteur, SHA-256) ; refus : « plan_import_rejete »."""
    initialiser(path)
    sha = hashlib.sha256(octets or b"").hexdigest()
    try: a = plan.analyser_csv_fiduciaire(octets)
    except ErreurFormat as e: return _refus_import(path, e, sha)
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try: relies, ajoutes, sans, detail = _cibler(c, a["comptes"])
        except ErreurFormat as e:
            c.execute("ROLLBACK"); return _refus_import(path, e, sha)
        finally:
            if c.in_transaction: c.execute("ROLLBACK")          # un aperçu n'écrit jamais
    finally: c.close()
    journal.log(path, "plan_apercu", compteur=len(a["comptes"]), empreinte=sha)
    return dict(ok=True, analyse=a, relies=relies, ajoutes=ajoutes, sans_equivalent=sans, lignes=detail, empreinte=sha)


def importer_plan(path, octets, empreinte=None):
    """Importe le plan de la fiduciaire (CSV). Tout ou rien. -> dict(ok, motif, nb, relies, ajoutes, sans_equivalent). Journal : compteur + empreinte SHA-256 (celle du fichier d'origine si l'écran la
    transmet après l'aperçu, sinon celle des octets reçus)."""
    initialiser(path)
    sha = empreinte if isinstance(empreinte, str) and re.fullmatch(r"[0-9a-f]{64}", empreinte) else hashlib.sha256(octets or b"").hexdigest()
    try: lignes = plan.lire_csv_fiduciaire(octets)
    except ErreurFormat as e: return _refus_import(path, e, sha)
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            relies, ajoutes, sans, _ = _cibler(c, lignes)
            c.execute("COMMIT")
        except ErreurFormat as e:
            c.execute("ROLLBACK"); return _refus_import(path, e, sha)
        except Exception:
            c.execute("ROLLBACK"); raise
    finally: c.close()
    journal.log(path, "plan_importe", compteur=len(lignes), empreinte=sha)
    return dict(ok=True, nb=len(lignes), relies=relies, ajoutes=ajoutes, sans_equivalent=sans)


def retirer_plan_fiduciaire(path):
    """Défait l'import : efface les numéros fiduciaires et les comptes ajoutés par l'import. Refusé (None) si un compte ajouté sert déjà. -> nombre de comptes retirés."""
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            pris = c.execute("""SELECT COUNT(*) FROM fin_compte k WHERE k.origine='fiduciaire' AND (EXISTS(SELECT 1 FROM fin_categorisation z WHERE z.compte=k.numero OR z.propose=k.numero)
                                OR EXISTS(SELECT 1 FROM fin_regle g WHERE g.compte=k.numero) OR EXISTS(SELECT 1 FROM fin_regle_tiers t WHERE t.compte=k.numero)
                                OR EXISTS(SELECT 1 FROM fin_anterieur_poste p WHERE p.compte=k.numero))""").fetchone()[0]
            if pris: c.execute("ROLLBACK"); return None
            n = c.execute("DELETE FROM fin_compte WHERE origine='fiduciaire'").rowcount
            c.execute("UPDATE fin_compte SET numero_fiduciaire=NULL, libelle_fiduciaire=NULL")
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally: c.close()
    journal.log(path, "plan_fiduciaire_retire", compteur=n)
    return n


# ------------------------------------------------------------------------------------------------------------------------------- règles
def _regles_apprises(c):
    return [cat.Regle(id="apprise-%d" % r["id"], priorite=r["priorite"], type=r["type"], motif=r["motif"], categorie=r["compte"], sens=r["sens"], a_confirmer=bool(r["a_confirmer"]),
                      active=bool(r["active"]), commentaire="apprise") for r in c.execute("SELECT * FROM fin_regle ORDER BY id")]


def _ensemble(c):
    with open(FICHIER_REGLES, "rb") as f: donnees = f.read()
    plan_c = _plan(c)
    ens = cat.charger_regles(donnees, plan_c, tuple(_regles_apprises(c)) + tuple(appr.regles_moteur(c, plan_c)))
    return _aligner_base(c, ens)


def _base(r):
    return not r.id.startswith(("apprise-", "historique-")) and r.type != "tiers"


def _aligner_base(c, ens):
    """BILL-RC54-RELECTURE : une règle de base suit le compte habituel de la fiduciaire pour les mêmes mots (voir anterieur.alignement_base) ; l'identifiant ne change
    pas, le commentaire le dit. Sans grand livre déposé : l'ensemble est rendu tel quel."""
    try:
        from ..anterieur import service as ant
        al = ant.alignement_base(c, [r for r in ens.regles if _base(r)], ens.categories)
    except (ImportError, sqlite3.Error):
        return ens
    if not al:
        return ens
    regles = tuple(replace(r, categorie=al[r.id]["compte"], commentaire="règle « %s » ; compte habituel de votre fiduciaire (%d écriture%s sur %d en %d)" % (
        ant.nom_regle(r.id), al[r.id]["n"], "s" if al[r.id]["n"] > 1 else "", al[r.id]["total"], al[r.id]["annee"])) if r.id in al else r for r in ens.regles)
    return replace(ens, regles=regles)


def alignements(path):
    """{identifiant de règle de base: dict(compte, initial, n, total, annee)} des règles qui suivent la fiduciaire (écran Relecture)."""
    c = _open(path)
    try:
        with open(FICHIER_REGLES, "rb") as f: donnees = f.read()
        plan_c = _plan(c)
        ens = cat.charger_regles(donnees, plan_c, tuple(_regles_apprises(c)))
        from ..anterieur import service as ant
        return ant.alignement_base(c, [r for r in ens.regles if _base(r)], ens.categories)
    except (ImportError, sqlite3.Error):
        return {}
    finally: c.close()


def regles(path):
    """-> (liste de dict pour l'écran, empreinte du fichier de base)."""
    c = _open(path)
    try:
        ens = _ensemble(c)
        libelles = {n: k.libelle for n, k in ens.categories.items()}
        sortie = [dict(id=r.id, priorite=r.priorite, type=r.type, motif=r.motif, compte=r.categorie, compte_libelle=libelles[r.categorie], sens=r.sens, a_confirmer=r.a_confirmer,
                       active=r.active, apprise=r.id.startswith("apprise-"), commentaire=r.commentaire, base_id=int(r.id[8:]) if r.id.startswith("apprise-") else None) for r in ens.regles]
        return sortie, ens.empreinte
    finally: c.close()


def seuil(path):
    c = _open(path)
    try:
        r = c.execute("SELECT valeur FROM fin_reglage WHERE cle='seuil_grosse_depense'").fetchone()
        return int(r[0]) if r and re.fullmatch("[0-9]{1,12}", r[0]) else SEUIL_DEFAUT
    finally: c.close()


def regler_seuil(path, centimes):
    if type(centimes) is not int or centimes < 0 or centimes > 10 ** 10: return False
    c = _open(path)
    try: c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES('seuil_grosse_depense',?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (str(centimes),))
    finally: c.close()
    return True


def desactiver_regle(path, regle_id):
    c = _open(path)
    try: n = c.execute("UPDATE fin_regle SET active=0 WHERE id=? AND active=1", (regle_id,)).rowcount
    finally: c.close()
    if n: journal.log(path, "regle_desactivee", compteur=1)
    return bool(n)


# ------------------------------------------------------------------------------------------------------------------------------- classement
def _liens_actifs(c):
    """Montant relié à des factures par mouvement (rapprochement F2 ; BILL-RAPPROCHER-HISTORIQUE : factures historiques comprises). Table absente (schéma plus ancien) : rien."""
    try: return {r[0]: r[1] for r in c.execute("""SELECT mouvement_id, SUM(montant_centimes) FROM (SELECT mouvement_id, montant_centimes FROM fin_rapprochement WHERE statut='actif'
                                                  UNION ALL SELECT mouvement_id, montant_centimes FROM fin_rapprochement_historique WHERE statut='actif') GROUP BY mouvement_id""")}
    except sqlite3.Error: pass
    try: return {r[0]: r[1] for r in c.execute("SELECT mouvement_id, SUM(montant_centimes) FROM fin_rapprochement WHERE statut='actif' GROUP BY mouvement_id")}
    except sqlite3.Error: return {}


def classer(path):
    """Classe les mouvements pas encore traités et reconsidère ceux « à valider » ; ne touche JAMAIS un classement confirmé par l'humain ni un classement par règle déjà posé.
    Un encaissement entièrement relié à des factures (F2) va en 1100 (débiteurs) : source « rapprochement » ; si le rapprochement est annulé depuis, il est de nouveau examiné.
    -> dict de compteurs."""
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            _aligner_grands_livres(c)                       # BILL-RC54 : tiers nouveaux reconnus dans les grands livres de la fiduciaire (règles « grand livre »)
            ens = _ensemble(c); sd = seuil_c(c); liens = _liens_actifs(c); maintenant = _now()
            if COMPTE_DEBITEURS not in ens.categories: raise ErreurFormat("compte_debiteurs_absent")
            # un classement « rapprochement » qui n'est plus couvert redevient à examiner
            for r in c.execute("SELECT z.mouvement_id, m.montant_centimes FROM fin_categorisation z JOIN fin_mouvement m ON m.id=z.mouvement_id WHERE z.source='rapprochement'").fetchall():
                if liens.get(r[0], 0) != r[1]: c.execute("DELETE FROM fin_categorisation WHERE mouvement_id=?", (r[0],))
            # BILL-RC54 : un mouvement découpé en parties (ordre groupé, ventilation) ne se classe plus : ce sont ses parties qui se classent
            c.execute("DELETE FROM fin_categorisation WHERE mouvement_id IN (SELECT DISTINCT parent_id FROM fin_sous_mouvement)")
            a_faire = c.execute("""SELECT m.* FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id WHERE (z.mouvement_id IS NULL OR z.etat='a_valider')
                                   AND m.id NOT IN (SELECT parent_id FROM fin_sous_mouvement) ORDER BY m.date, m.id""").fetchall()
            anterieur = _proposeur_anterieur(c)
            n = dict(traites=len(a_faire), rapproches=0, regle=0, a_valider=0)
            sans_lien = []; rows_rapproche = []; rows_regle = []; rows_valider = []        # BFA-PERF : insertions groupées (executemany), mêmes lignes qu'avant
            for r in a_faire:
                if r["montant_centimes"] > 0 and liens.get(r["id"], 0) == r["montant_centimes"]:
                    rows_rapproche.append((r["id"], COMPTE_DEBITEURS, maintenant)); n["rapproches"] += 1
                else: sans_lien.append(r)
            for r, res in zip(sans_lien, cat.categoriser([_mvt(r) for r in sans_lien], ens, sd)):
                if res.etat == "categorisee": rows_regle.append((r["id"], res.categorie, res.regle, maintenant)); n["regle"] += 1
                elif res.categorie_proposee is None and anterieur(r):                 # BILL-RC54 : règlement d'une créance / d'une dette de l'exercice précédent
                    rows_valider.append((r["id"], appr.compte_anterieur(r["montant_centimes"]), "reglement-anterieur", "confirmation_obligatoire", maintenant)); n["a_valider"] += 1
                else: rows_valider.append((r["id"], res.categorie_proposee, res.regle, res.motif, maintenant)); n["a_valider"] += 1
            c.executemany("INSERT OR REPLACE INTO fin_categorisation(mouvement_id,compte,propose,source,regle,etat,motif,maj_le) VALUES(?,?,NULL,'rapprochement',NULL,'categorisee',NULL,?)", rows_rapproche)
            c.executemany("INSERT OR REPLACE INTO fin_categorisation(mouvement_id,compte,propose,source,regle,etat,motif,maj_le) VALUES(?,?,NULL,'regle',?,'categorisee',NULL,?)", rows_regle)
            c.executemany("INSERT OR REPLACE INTO fin_categorisation(mouvement_id,compte,propose,source,regle,etat,motif,maj_le) VALUES(?,NULL,?,NULL,?,'a_valider',?,?)", rows_valider)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally: c.close()
    journal.log(path, "categorisation_lancee", compteur=n["traites"])
    return n


def appliquer_tiers(path, aussi_a_valider=False):
    """BILL-RC54 — juste après un import : les mouvements PAS ENCORE EXAMINÉS dont le tiers a une règle (apprise par vos classements, reprise des grands livres, ou
    « même tiers que l'an dernier ») sont classés tout de suite ; les autres attendent le bouton « Classer » (règles de base) comme avant. -> nombre classés.
    Rien à apprendre (aucune règle de tiers, aucun classement humain, aucun grand livre déposé) : rien n'est touché, pas même le plan.
    BILL-RC54-GL : `aussi_a_valider` (dépôt d'un grand livre) : les mouvements seulement PROPOSÉS (« à valider ») suivent aussi une règle de tiers qui classe d'office."""
    c = _open(path)
    try:
        rien = not (c.execute("SELECT 1 FROM fin_regle_tiers WHERE active=1 LIMIT 1").fetchone() or c.execute("SELECT 1 FROM fin_categorisation WHERE etat='validee' LIMIT 1").fetchone()
                    or c.execute("SELECT 1 FROM fin_anterieur_document WHERE genre='grand_livre' LIMIT 1").fetchone())
    finally: c.close()
    if rien: return 0
    initialiser(path)
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            _aligner_grands_livres(c)
            ens = _ensemble(c); maintenant = _now(); rows = []
            if ens.tiers:
                for r in c.execute("""SELECT m.* FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id WHERE (z.mouvement_id IS NULL OR (? AND z.etat='a_valider'))
                                      AND m.id NOT IN (SELECT parent_id FROM fin_sous_mouvement)""", (1 if aussi_a_valider else 0,)).fetchall():
                    g = cat.appliquer_regles(ens, mvt_de(r))
                    if g is not None and g.type == "tiers" and not g.a_confirmer:
                        rows.append((r["id"], g.categorie, g.id, maintenant))
            c.executemany("INSERT OR REPLACE INTO fin_categorisation(mouvement_id,compte,propose,source,regle,etat,motif,maj_le) VALUES(?,?,NULL,'regle',?,'categorisee',NULL,?)", rows)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally: c.close()
    if rows: journal.log(path, "tiers_propage", compteur=len(rows))
    return len(rows)


def _proposeur_anterieur(c):
    """BILL-RC54 : fonction (ligne de mouvement -> vrai) qui reconnaît un règlement de l'exercice précédent (voir anterieur.proposeur) ; rien si le module manque."""
    try:
        from ..anterieur import service as ant
        return ant.proposeur(c)
    except (ImportError, sqlite3.Error):
        return lambda r: False


def _aligner_grands_livres(c):
    try:
        from ..anterieur import service as ant
        return ant.aligner(c)
    except (ImportError, sqlite3.Error):
        return 0


def seuil_c(c):
    r = c.execute("SELECT valeur FROM fin_reglage WHERE cle='seuil_grosse_depense'").fetchone()
    return int(r[0]) if r and re.fullmatch("[0-9]{1,12}", r[0]) else SEUIL_DEFAUT


def _ligne_mouvement(r):
    t = tierslib.pour_mouvement(r["libelle"] or "", r["contrepartie"])
    return dict(id=r["id"], date=r["date"], montant=r["montant_centimes"], libelle=r["libelle"], contrepartie=r["contrepartie"], sens="debit" if r["montant_centimes"] < 0 else "credit",
                affiche=tierslib.libelle_affiche(r["libelle"], r["contrepartie"]), tiers=t.nom, tiers_cle=t.cle, tiers_iban_fin=t.iban_fin, motif_court=t.motif)


def file(path):
    """Mouvements « à valider », ordonnés comme le moteur (propositions d'abord)."""
    c = _open(path)
    try:
        rows = c.execute("""SELECT m.*, z.propose, z.motif, z.regle FROM fin_categorisation z JOIN fin_mouvement m ON m.id=z.mouvement_id WHERE z.etat='a_valider'""").fetchall()
        res = {str(r["id"]): cat.Categorisation(str(r["id"]), regle=r["regle"], categorie_proposee=r["propose"], motif=r["motif"], priorite_file="confirmation" if r["propose"] else "examen") for r in rows}
        par_id = {str(r["id"]): r for r in rows}
        return [dict(_ligne_mouvement(par_id[x.transaction]), propose=x.categorie_proposee, motif=x.motif, regle=x.regle) for x in cat.file_a_valider(list(res.values()))]
    finally: c.close()


def valider(path, mouvement_id, compte=None, apprendre=True):
    """L'humain tranche : `compte` donné = correction/choix ; absent = accepte la proposition. Fonctionne aussi pour changer un classement posé par une règle.
    BILL-RC54 : `apprendre` (par défaut) = une règle « même tiers -> même compte » est posée sans clic de plus et appliquée tout de suite aux mouvements du même tiers
    qui ne sont pas classés à la main ; le tout forme un lot annulable.
    -> 'ok' | 'mouvement_inconnu' | 'mouvement_ventile' | 'compte_inconnu' | 'compte_non_utilise' | 'compte_banque_refuse' | 'encaissement_en_produit' | 'sans_proposition'."""
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT m.id, m.montant_centimes, z.propose FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id WHERE m.id=?", (mouvement_id,)).fetchone()
            if r is None: c.execute("ROLLBACK"); return "mouvement_inconnu"
            choix = compte or r["propose"]
            if not choix: c.execute("ROLLBACK"); return "sans_proposition"
            lot = appr.ouvrir_lot(c, "mouvement")
            code, motifs = appr.classer_a_la_main(c, lot, mouvement_id, choix, apprendre)       # le compte UBS est refusé ; un encaissement ne va jamais en produit (3…)
            if code != "ok": c.execute("ROLLBACK"); return code
            n = appr.propager(c, lot, _ensemble(c), motifs)
            appr.fermer_lot(c, lot)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally: c.close()
    journal.log(path, "categorisation_validee", compteur=1)
    if n: journal.log(path, "tiers_propage", compteur=n)
    return "ok"


def classes(path, limite=200):
    """Mouvements déjà classés (récents d'abord) pour contrôle et correction."""
    c = _open(path)
    try:
        rows = c.execute("""SELECT m.*, z.compte, z.source, z.regle, z.etat, k.libelle AS compte_libelle FROM fin_categorisation z JOIN fin_mouvement m ON m.id=z.mouvement_id JOIN fin_compte k ON k.numero=z.compte
                            WHERE z.etat<>'a_valider' ORDER BY m.date DESC, m.id DESC LIMIT ?""", (limite,)).fetchall()
        return [dict(_ligne_mouvement(r), compte=r["compte"], compte_libelle=r["compte_libelle"], source=r["source"], regle=r["regle"], etat=r["etat"]) for r in rows]
    finally: c.close()


# ------------------------------------------------------------------------------------------------------------------------------- apprentissage
def _propositions(c, ens):
    """Règles à PROPOSER, déduites des classements confirmés par l'humain : même contrepartie (sinon même libellé) + même sens -> même compte. Jamais appliquées seules.
    Écartées : celles déjà couvertes par une règle active qui classe sans confirmation au même compte, celles déjà refusées, et celles contredites par d'autres corrections."""
    refus = {(r[0], r[1], r[2]) for r in c.execute("SELECT cle,sens,compte FROM fin_regle_refus")}
    groupes = {}
    for r in c.execute("""SELECT m.*, z.compte FROM fin_categorisation z JOIN fin_mouvement m ON m.id=z.mouvement_id WHERE z.etat='validee' ORDER BY m.date, m.id"""):
        t = _mvt(r); motif = cat.motif_de_regle(t)
        sens = "debit" if r["montant_centimes"] < 0 else "credit"
        g = groupes.setdefault((cat.plier(motif), sens), {}).setdefault(r["compte"], dict(n=0, motif=motif, exemple=t))
        g["n"] += 1; g["motif"] = motif; g["exemple"] = t
    sortie = []
    for (cle, sens), par_compte in groupes.items():
        for compte, g in par_compte.items():
            if (cle, sens, compte) in refus: continue
            if any(o["n"] >= g["n"] for k2, o in par_compte.items() if k2 != compte): continue      # contredit ou à égalité : l'humain n'a pas tranché
            regle = cat.appliquer_regles(ens, g["exemple"])
            if regle is not None and regle.categorie == compte and not regle.a_confirmer: continue   # déjà couvert
            sortie.append(dict(cle=cle, sens=sens, compte=compte, compte_libelle=ens.categories[compte].libelle, motif=g["motif"], n=g["n"],
                               remplace=regle.id if regle is not None else None))
    return sorted(sortie, key=lambda p: (-p["n"], p["cle"], p["sens"], p["compte"]))


def propositions(path):
    c = _open(path)
    try: return _propositions(c, _ensemble(c))
    finally: c.close()


def accepter_regle(path, cle, sens, compte):
    """L'humain accepte une règle proposée : elle est recalculée ICI (jamais confirmée si elle n'est plus valable), enregistrée, puis les mouvements « à valider » sont reclassés.
    -> nombre de mouvements classés par la nouvelle règle, ou None si la proposition n'est plus valable."""
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            ens = _ensemble(c)
            p = next((x for x in _propositions(c, ens) if x["cle"] == cle and x["sens"] == sens and x["compte"] == compte), None)
            if p is None: c.execute("ROLLBACK"); return None
            c.execute("INSERT INTO fin_regle(type,motif,compte,sens,priorite,a_confirmer,active,cree_le) VALUES('marchand',?,?,?,?,0,1,?)", (p["motif"], compte, sens, PRIORITE_APPRISE, _now()))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally: c.close()
    journal.log(path, "regle_acceptee", compteur=1)
    return classer(path)["regle"]


def refuser_regle(path, cle, sens, compte):
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            p = next((x for x in _propositions(c, _ensemble(c)) if x["cle"] == cle and x["sens"] == sens and x["compte"] == compte), None)
            if p is None: c.execute("ROLLBACK"); return False
            c.execute("INSERT OR IGNORE INTO fin_regle_refus(cle,sens,compte) VALUES(?,?,?)", (cle, sens, compte))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
    finally: c.close()
    journal.log(path, "regle_refusee", compteur=1)
    return True


# ------------------------------------------------------------------------------------------------------------------------------- écran
def tableau_resume(path):
    """BILL-RC54 : compteurs de la page « À classer » (les totaux d'ordres groupés découpés ne comptent pas : leurs parties oui)."""
    c = _open(path)
    try:
        r = c.execute("""SELECT COUNT(*) AS total, SUM(z.etat='categorisee') AS cat, SUM(z.etat='validee') AS val, SUM(z.etat='a_valider') AS att, SUM(z.mouvement_id IS NULL) AS sans,
                         SUM(z.etat='categorisee' AND z.regle LIKE 'tiers-%') AS appris FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id
                         WHERE m.id NOT IN (SELECT parent_id FROM fin_sous_mouvement)""").fetchone()
        g = c.execute("SELECT COUNT(DISTINCT parent_id) FROM fin_sous_mouvement").fetchone()[0]
        s = c.execute("SELECT COUNT(*) FROM fin_ordre_signale").fetchone()[0]
        return dict(total=r["total"], classes=(r["cat"] or 0), valides=(r["val"] or 0), a_valider=(r["att"] or 0), pas_traites=(r["sans"] or 0), appris=(r["appris"] or 0),
                    decoupes=g, signales=s)
    finally: c.close()


def tableau(path):
    initialiser(path)
    cs = comptes(path)
    c = _open(path)
    try:
        r = c.execute("SELECT COUNT(*) AS total, SUM(z.etat='categorisee') AS cat, SUM(z.etat='validee') AS val, SUM(z.etat='a_valider') AS att FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id").fetchone()
        sans = c.execute("SELECT COUNT(*) FROM fin_mouvement m LEFT JOIN fin_categorisation z ON z.mouvement_id=m.id WHERE z.mouvement_id IS NULL").fetchone()[0]
        doc = plan.lire_plan_pme()
        fid = c.execute("SELECT COUNT(*) FROM fin_compte WHERE numero_fiduciaire IS NOT NULL").fetchone()[0]
    finally: c.close()
    reg, emp = regles(path)
    return dict(comptes=cs, noms={k["numero"]: k for k in cs}, plan_source=doc["source"], plan_statut=doc["statut"], plan_avertissement=doc.get("avertissement", ""), fiduciaire=fid,
                resume=dict(total=r["total"], classes=(r["cat"] or 0), valides=(r["val"] or 0), a_valider=(r["att"] or 0), pas_traites=sans),
                file=file(path), classes=classes(path), propositions=propositions(path), regles=reg, empreinte_regles=emp[:16], seuil=seuil(path))
