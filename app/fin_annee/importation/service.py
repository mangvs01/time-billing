"""Service d'import des relevés UBS dans fin-annee.db : réglage du compte attendu, import idempotent en UNE transaction (tout ou rien), liste, suppression.

Garanties : le fichier d'origine n'est jamais écrit ; si on le reçoit par chemin il est SUPPRIMÉ après lecture (même refusé) ; seule l'empreinte SHA-256 reste dans
fin_journal ; l'IBAN n'est conservé que sous forme d'empreinte et de 4 derniers caractères ; messages et journal = codes seulement. Aucun réseau."""
import hashlib
import os
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace

from .. import journal
from . import iban as ibanlib
from .dedup import dedoublonner
from .lecture import Refus, lire

MESSAGES = {
    "fichier_vide": "Le fichier est vide.",
    "fichier_trop_volumineux": "Le fichier est trop volumineux (10 Mo au plus).",
    "format_inconnu": "Ce type de fichier n'est pas pris en charge : déposer un camt.053 (.xml) ou un export CSV de l'e-banking UBS.",
    "format_illisible": "Le fichier n'a pas pu être lu : il ne correspond ni à un camt.053 ni à l'export CSV UBS attendu.",
    "xml_mal_forme": "Le fichier XML est mal formé (peut-être coupé ou modifié).",
    "xml_entite_refusee": "Le fichier XML contient une déclaration interdite (DOCTYPE ou entité) : refusé par sécurité.",
    "pas_camt053": "Ce fichier XML n'est pas un relevé camt.053.",
    "aucun_releve": "Le fichier ne contient aucun relevé de compte.",
    "compte_absent": "Le fichier n'indique pas de numéro de compte.",
    "montant_illisible": "Un montant du fichier est illisible.",
    "date_illisible": "Une date du fichier est illisible.",
    "sens_absent": "Le sens (crédit ou débit) d'une écriture est absent.",
    "plusieurs_comptes": "Le fichier contient plusieurs comptes : indiquer d'abord le compte UBS attendu (IBAN) ci-dessus, ou exporter un seul compte à la fois.",
    "encodage_utf16": "Le fichier est enregistré en UTF-16 (« Unicode ») : il n'est pas lu. Refaire l'export depuis l'e-banking UBS sans l'ouvrir ni l'enregistrer dans un tableur.",
    "ligne_trop_longue": "Une ligne du CSV a plus de cellules que de titres (un montant contient peut-être le séparateur) : refusé plutôt que décalé.",
    "profil_ubs_non_reconnu": "Les colonnes du CSV ne correspondent à aucun modèle UBS connu (français, anglais, allemand).",
    "colonne_absente": "Une colonne attendue manque dans le CSV.",
    "colonne_ambigue": "Une colonne du CSV apparaît deux fois.",
    "entete_absent": "La ligne des titres de colonnes est introuvable dans le CSV.",
    "encodage_incorrect": "Les accents du fichier n'ont pas pu être lus (encodage inattendu).",
    "octets_nuls": "Le fichier contient des caractères illisibles.",
    "csv_mal_forme": "Le CSV est mal formé.",
    "trop_de_lignes": "Le fichier contient trop de lignes.",
    "aucune_ligne": "Le CSV ne contient aucun mouvement.",
    "ligne_trop_courte": "Une ligne du CSV est incomplète.",
    "date_absente": "Une ligne du CSV n'a pas de date.", "date_hors_plage": "Une date du CSV est hors des années admises.",
    "montant_absent": "Une ligne du CSV n'a pas de montant.", "montant_trop_grand": "Un montant du CSV est démesuré.",
    "signe_contradictoire": "Une ligne du CSV a un crédit négatif : refusé plutôt que corrigé en silence.",
    "debit_et_credit": "Une ligne du CSV a à la fois un débit et un crédit.",
    "libelle_absent": "Une ligne du CSV n'a pas de libellé.", "devise_invalide": "Une devise du CSV est invalide.",
    "iban_absent": "Le CSV n'indique pas l'IBAN du compte : impossible de vérifier que c'est le bon compte.",
    "solde_preambule_illisible": "Le solde de début ou de fin indiqué en tête du CSV est illisible.",
    "devise_incoherente": "Les devises du fichier se mélangent ou ne sont pas en francs suisses (CHF).",
    "devise_non_chf": "Le compte n'est pas en francs suisses (CHF) : refusé.",
    "ecart_solde": "Les soldes ne tombent pas juste : le solde d'ouverture plus les mouvements ne donne pas le solde de clôture.",
    "solde_ligne_incoherent": "Le solde affiché après un mouvement ne correspond pas au calcul.",
    "ouverture_differente_precedent": "Le solde d'ouverture d'un relevé ne reprend pas la clôture du précédent.",
    "date_hors_periode": "Un mouvement est daté hors de la période du relevé.",
    "ecriture_groupee_incoherente": "Le détail d'une écriture groupée ne correspond pas à son total.",
    "autre_format_meme_periode": "Cette période a déjà été importée dans l'autre format (camt.053 ou CSV) : les libellés diffèrent, les mouvements seraient comptés deux fois. Supprimer d'abord l'ancien relevé, ou rester dans un seul format.",
    "iban_non_configure": "Indiquer d'abord le numéro du compte UBS attendu (IBAN) ci-dessus.",
    "iban_inattendu": "Ce relevé concerne un autre compte que celui attendu.",
}


# Avertissements d'un import ACCEPTÉ (ADAPTATION BFA-UBS-CSV) : une phrase par code, jamais de contenu du fichier.
AVERTISSEMENTS = {
    "iban_forme_inhabituelle": "l'IBAN du fichier a une forme inhabituelle.",
    "autres_comptes_ecartes": "le fichier contenait d'autres comptes que le compte UBS attendu : seuls les mouvements du compte attendu ont été importés.",
    "lignes_de_pied_ignorees": "des lignes de solde ou de bas de page du CSV ont été laissées de côté (ce ne sont pas des mouvements).",
    "libelles_sur_plusieurs_lignes": "des libellés écrits sur plusieurs lignes ont été recollés en un seul.",
    "soldes_partiels": "le CSV ne donne pas tous les soldes : l'ordre exact des opérations d'une même journée n'a pas pu être contrôlé.",
}


def message(code):
    return MESSAGES.get(code, "Fichier refusé (code %s)." % code)


def avertissement(code):
    return AVERTISSEMENTS.get(code, "remarque sur le fichier (code %s)." % code)


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.execute("PRAGMA foreign_keys=ON")
    return c


# ---------------------------------------------------------------- compte attendu
def configurer_iban(path, texte):
    """Enregistre le compte attendu (empreinte + 4 derniers caractères). False si l'IBAN est invalide ou n'est pas suisse (rien n'est écrit)."""
    if not ibanlib.valide(texte) or ibanlib.normaliser(texte)[:2] not in ("CH", "LI"):
        return False
    c = _open(path)
    try:
        for cle, val in (("iban_empreinte", ibanlib.empreinte(texte)), ("iban_fin", ibanlib.fin(texte))):
            c.execute("INSERT INTO fin_reglage(cle,valeur) VALUES(?,?) ON CONFLICT(cle) DO UPDATE SET valeur=excluded.valeur", (cle, val))
    finally:
        c.close()
    journal.log(path, "compte_configure")
    return True


def compte_attendu(path):
    """-> (empreinte, 4 derniers caractères) ou (None, None)."""
    c = _open(path)
    try:
        r = dict(c.execute("SELECT cle,valeur FROM fin_reglage WHERE cle IN ('iban_empreinte','iban_fin')").fetchall())
    finally:
        c.close()
    return r.get("iban_empreinte"), r.get("iban_fin")


# ---------------------------------------------------------------- import
def _resultat(statut, **kw):
    base = dict(statut=statut, format="", nb_lus=0, nb_nouveaux=0, nb_doublons=0, nb_ignorees=0, controle="", ouverture=None, cloture=None, periode=("", ""),
                rejets=[], avertissements=[], sha256="")
    base.update(kw)
    return SimpleNamespace(**base)


def importer(path, octets):
    """Lit et importe un relevé. -> résultat (statut « importe », « deja_importe » ou « rejete ») ; ne lève pas pour un fichier refusé. Tout ou rien."""
    attendu, _ = compte_attendu(path)
    try:
        lu = lire(octets, attendu)
    except Refus as r:
        return _rejet(path, octets, r.codes)
    if attendu is None:
        return _rejet(path, octets, [("iban_non_configure", 1)], lu.sha256)
    if lu.iban_empreinte != attendu:
        return _rejet(path, octets, [("iban_inattendu", 1)], lu.sha256)
    if lu.devise != "CHF" or any(t.devise != "CHF" for t in lu.transactions):
        return _rejet(path, octets, [("devise_non_chf", 1)], lu.sha256)
    _, fin = compte_attendu(path)
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        if lu.periode_debut and lu.periode_fin and c.execute(
                "SELECT 1 FROM fin_import WHERE format<>? AND sha256<>? AND periode_debut<=? AND periode_fin>=? LIMIT 1", (lu.format, lu.sha256, lu.periode_fin, lu.periode_debut)).fetchone():
            c.execute("ROLLBACK")
            return _rejet(path, octets, [("autre_format_meme_periode", 1)], lu.sha256)
        try:
            if c.execute("SELECT 1 FROM fin_import WHERE sha256=?", (lu.sha256,)).fetchone():
                c.execute("COMMIT")
                res = _resultat("deja_importe", format=lu.format, nb_lus=len(lu.transactions), nb_doublons=len(lu.transactions), sha256=lu.sha256)
                evt, n = "import_deja_connu", 0
            else:
                res = _ecrire(c, lu, fin)
                c.execute("COMMIT")
                evt, n = "import_ok", res.nb_nouveaux
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, evt, compteur=n, empreinte=lu.sha256)
    return res


def _rejet(path, octets, codes, sha=None):

    sha = sha or hashlib.sha256(octets or b"").hexdigest()
    journal.log(path, "import_rejete", compteur=sum(n for _, n in codes), empreinte=sha)
    return _resultat("rejete", rejets=[(c, n, message(c)) for c, n in codes], sha256=sha)


def _ecrire(c, lu, fin):
    txs = lu.transactions
    if txs:
        bas, haut = min(t.date for t in txs), max(t.date for t in txs)
        connues = [SimpleNamespace(identifiant="%s#%d" % (cle, rang)) for cle, rang in
                   c.execute("SELECT cle_dedup,rang FROM fin_mouvement WHERE date BETWEEN ? AND ?", (bas, haut))]
    else:
        connues = []
    d = dedoublonner(connues, txs)
    cur = c.execute("""INSERT INTO fin_import(sha256,format,version,compte_fin,devise,periode_debut,periode_fin,solde_ouverture,solde_cloture,controle,nb_lus,nb_nouveaux,
                       nb_doublons,nb_ignorees,importe_le) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (lu.sha256, lu.format, lu.version[:20], fin, lu.devise, lu.periode_debut, lu.periode_fin, lu.solde_ouverture, lu.solde_cloture, lu.controle,
                     len(txs), len(d.nouvelles), len(d.deja_connues), lu.ignorees, _now()))
    iid = cur.lastrowid
    for t in d.nouvelles:
        c.execute("""INSERT INTO fin_mouvement(import_id,position,date,valeur,montant_centimes,devise,libelle,contrepartie,reference,type_reference,mode,ref_banque,cle_dedup,rang)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (iid, t.position, t.date, t.valeur, t.montant_centimes, t.devise, t.libelle, t.contrepartie, t.reference, t.type_reference, t.mode, t.ref_banque,
                   t.cle_dedup, t.rang_jour))
    return _resultat("importe", format=lu.format, nb_lus=len(txs), nb_nouveaux=len(d.nouvelles), nb_doublons=len(d.deja_connues), nb_ignorees=lu.ignorees,
                     controle=lu.controle, ouverture=lu.solde_ouverture, cloture=lu.solde_cloture, periode=(lu.periode_debut or "", lu.periode_fin or ""),
                     avertissements=list(lu.avertissements), sha256=lu.sha256)


def importer_depuis_fichier(path, chemin):
    """Dépôt par chemin (répertoire de transit) : lecture, import, puis SUPPRESSION du fichier d'origine, que le relevé soit accepté ou refusé."""
    try:
        with open(chemin, "rb") as f:
            octets = f.read(11 * 1024 * 1024)
    except OSError:
        return _rejet(path, b"", [("fichier_vide", 1)])
    finally:
        try:
            os.remove(chemin)
        except OSError:
            pass
    return importer(path, octets)


# ---------------------------------------------------------------- liste et suppression
def lister(path):
    c = _open(path)
    try:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM fin_import ORDER BY COALESCE(periode_fin,'') DESC, id DESC")]
    finally:
        c.close()


def totaux(path):
    c = _open(path)
    try:
        return c.execute("SELECT COUNT(*) FROM fin_mouvement").fetchone()[0]
    finally:
        c.close()


def supprimer(path, import_id):
    """Supprime un import et ses mouvements (cascade). -> nombre de mouvements retirés, ou None si l'import n'existe pas. Le journal garde l'empreinte."""
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT sha256 FROM fin_import WHERE id=?", (import_id,)).fetchone()
            if not r:
                c.execute("ROLLBACK")
                return None
            n = c.execute("SELECT COUNT(*) FROM fin_mouvement WHERE import_id=?", (import_id,)).fetchone()[0]
            c.execute("DELETE FROM fin_import WHERE id=?", (import_id,))
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK")
            raise
    finally:
        c.close()
    journal.log(path, "import_supprime", compteur=n, empreinte=r[0])
    return n
