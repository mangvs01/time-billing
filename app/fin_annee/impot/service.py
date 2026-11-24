"""Impôt estimé (lot F5) : réglages saisis, acomptes, estimation. Lit fin-annee.db (et le fichier de données fiscales versionné) ; n'écrit QUE les saisies (taux de l'avis de taxation, corrections,
acomptes manuels, mouvements écartés) : aucun montant calculé n'est stocké, donc rien n'est jamais périmé. N'ouvre jamais la base de facturation. Journal : codes et compteurs seulement.
Aucune constante fiscale ici : le taux fédéral et les règles de déduction viennent de donnees/donnees-fiscales.json, le taux cantonal et communal est saisi."""
import re, sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from .. import journal
from . import calcul, donnees

# comptes du plan (numérotation indicative [S] du plan de départ ; le plan de la fiduciaire s'y rattache) — ce sont des comptes, pas des constantes fiscales
ACOMPTES, IMPOTS_COURUS, CHARGE_IMPOT = "2208", "2300", "8900"
CLES = ("ge_taux_benefice", "ge_taux_capital", "ge_base", "capital_impose", "perte_reportee")
LIBELLE_MAX, SOURCE_MAX = 80, 80
PLAFOND = 10 ** 11


def _now(): return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def _iso(s):
    try: return date.fromisoformat(s).isoformat() == s
    except (TypeError, ValueError): return False


def parse_taux(texte, maximum=Decimal(100)):
    """« 14,5 » / « 14.5 % » -> Decimal (0 ≤ x < maximum, 4 décimales au plus) ; None si invalide."""
    t = (texte or "").strip().replace("%", "").replace("‰", "").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,3}(\.\d{1,4})?", t): return None
    v = Decimal(t)
    return v if v < maximum else None


def centimes(texte):
    """« 1'250.50 », « 1 250,5 », « 300 » -> centimes ; None si invalide. Positif ou nul."""
    t = (texte or "").strip().replace("'", "").replace("’", "").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,12}(\.\d{1,2})?", t): return None
    try: v = int((Decimal(t) * 100).to_integral_value())
    except InvalidOperation: return None
    return v if v <= PLAFOND else None


# ----------------------------------------------------------------------------------------------------------------------------------------------- paramètres saisis
def parametres(path, annee):
    """{cle: {valeur, source, maj_le, annee_saisie, repris}} pour l'exercice. Les taux et la base cantonale se REPRENNENT de la dernière année saisie avant (l'avis de taxation de l'an dernier
    sert tant que le nouveau n'est pas reçu : `repris` = vrai) ; le capital imposable forcé et les pertes reportées sont propres à l'exercice (jamais repris)."""
    c = _open(path)
    try:
        rows = c.execute("SELECT annee, cle, valeur, source, maj_le FROM fin_impot_parametre WHERE annee<=? ORDER BY annee", (annee,)).fetchall()
    finally: c.close()
    out = {}
    for r in rows:
        if r["annee"] != annee and r["cle"] not in ("ge_taux_benefice", "ge_taux_capital", "ge_base"): continue
        out[r["cle"]] = dict(valeur=r["valeur"], source=r["source"] or "", maj_le=r["maj_le"], annee_saisie=r["annee"], repris=r["annee"] != annee)
    return out


def enregistrer(path, annee, cle, valeur, source=""):
    """Pose (ou remplace) un réglage de l'exercice. valeur : texte saisi. -> 'ok' | 'cle_inconnue' | 'valeur_invalide' | 'source_invalide'."""
    if cle not in CLES: return "cle_inconnue"
    source = " ".join((source or "").split())
    if len(source) > SOURCE_MAX: return "source_invalide"
    if cle in ("ge_taux_benefice", "ge_taux_capital"):
        v = parse_taux(valeur, Decimal(100))
        if v is None: return "valeur_invalide"
        val = format(v.normalize(), "f")
    elif cle == "ge_base":
        if valeur not in calcul.BASES: return "valeur_invalide"
        val = valeur
    else:
        n = centimes(valeur)
        if n is None: return "valeur_invalide"
        val = str(n)
    c = _open(path)
    try: c.execute("INSERT INTO fin_impot_parametre(annee,cle,valeur,source,maj_le) VALUES(?,?,?,?,?) ON CONFLICT(annee,cle) DO UPDATE SET valeur=excluded.valeur, source=excluded.source, maj_le=excluded.maj_le",
                   (annee, cle, val, source or None, _now()))
    finally: c.close()
    journal.log(path, "impot_parametre_enregistre", compteur=1)
    return "ok"


def effacer(path, annee, cle):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_impot_parametre WHERE annee=? AND cle=?", (annee, cle)).rowcount
    finally: c.close()
    if n: journal.log(path, "impot_parametre_efface", compteur=n)
    return bool(n)


# ----------------------------------------------------------------------------------------------------------------------------------------------- corrections fiscales
def corrections(path, annee):
    c = _open(path)
    try: return [dict(r) for r in c.execute("SELECT id, libelle, montant FROM fin_impot_correction WHERE annee=? ORDER BY id", (annee,))]
    finally: c.close()


def ajouter_correction(path, annee, libelle, montant):
    """montant : centimes signés (positif = charge non admise, à ajouter au bénéfice ; négatif = déduction). -> 'ok' | 'libelle_invalide' | 'montant_invalide'."""
    libelle = " ".join((libelle or "").split())
    if not 1 <= len(libelle) <= LIBELLE_MAX: return "libelle_invalide"
    if type(montant) is not int or montant == 0 or abs(montant) > PLAFOND: return "montant_invalide"
    c = _open(path)
    try: c.execute("INSERT INTO fin_impot_correction(annee,libelle,montant,cree_le) VALUES(?,?,?,?)", (annee, libelle, montant, _now()))
    finally: c.close()
    journal.log(path, "correction_ajoutee", compteur=1)
    return "ok"


def supprimer_correction(path, annee, correction_id):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_impot_correction WHERE id=? AND annee=?", (correction_id, annee)).rowcount
    finally: c.close()
    if n: journal.log(path, "correction_supprimee", compteur=n)
    return bool(n)


# ----------------------------------------------------------------------------------------------------------------------------------------------- acomptes
def acomptes(path, annee):
    """Acomptes de l'exercice. detectes : mouvements UBS classés au compte 2208 (virements vers l'administration fiscale) dans l'année, avec leur état « compté / écarté » ; saisis : acomptes ajoutés
    à la main (paiements qui ne sont pas dans les relevés importés). Un paiement (débit) compte positivement ; un remboursement (crédit) négativement. -> dict."""
    debut, fin = "%04d-01-01" % annee, "%04d-12-31" % annee
    c = _open(path)
    try:
        det = [dict(r) for r in c.execute("""SELECT m.id, m.date, -m.montant_centimes AS montant, COALESCE(NULLIF(m.contrepartie,''), m.libelle) AS libelle, (x.mouvement_id IS NOT NULL) AS ecarte
                                              FROM fin_mouvement m JOIN fin_categorisation z ON z.mouvement_id=m.id AND z.etat IN ('categorisee','validee') AND z.compte=?
                                              LEFT JOIN fin_impot_acompte_exclu x ON x.mouvement_id=m.id WHERE m.date BETWEEN ? AND ? ORDER BY m.date, m.id""", (ACOMPTES, debut, fin))]
        sai = [dict(r) for r in c.execute("SELECT id, date, montant, libelle FROM fin_impot_acompte WHERE annee=? ORDER BY date, id", (annee,))]
    finally: c.close()
    for d in det: d["libelle"] = (d["libelle"] or "")[:LIBELLE_MAX]; d["ecarte"] = bool(d["ecarte"])
    t_det = sum(d["montant"] for d in det if not d["ecarte"]); t_sai = sum(s["montant"] for s in sai)
    return dict(detectes=det, saisis=sai, total_detecte=t_det, total_saisi=t_sai, total=t_det + t_sai)


def ajouter_acompte(path, annee, jour, montant, libelle):
    """-> 'ok' | 'date_invalide' | 'montant_invalide' | 'libelle_invalide'."""
    libelle = " ".join((libelle or "").split())
    if not _iso(jour): return "date_invalide"
    if type(montant) is not int or not 0 < montant <= PLAFOND: return "montant_invalide"
    if not 1 <= len(libelle) <= LIBELLE_MAX: return "libelle_invalide"
    c = _open(path)
    try: c.execute("INSERT INTO fin_impot_acompte(annee,date,montant,libelle,cree_le) VALUES(?,?,?,?,?)", (annee, jour, montant, libelle, _now()))
    finally: c.close()
    journal.log(path, "acompte_ajoute", compteur=1)
    return "ok"


def supprimer_acompte(path, annee, acompte_id):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_impot_acompte WHERE id=? AND annee=?", (acompte_id, annee)).rowcount
    finally: c.close()
    if n: journal.log(path, "acompte_supprime", compteur=n)
    return bool(n)


def ecarter_acompte(path, mouvement_id):
    """Un mouvement classé en acompte qui ne concerne pas cet exercice (par exemple le solde de l'an dernier) : écarté du calcul. -> False si ce n'est pas un acompte détecté."""
    c = _open(path)
    try:
        if not c.execute("SELECT 1 FROM fin_categorisation WHERE mouvement_id=? AND compte=? AND etat IN ('categorisee','validee')", (mouvement_id, ACOMPTES)).fetchone(): return False
        n = c.execute("INSERT OR IGNORE INTO fin_impot_acompte_exclu(mouvement_id, exclu_le) VALUES(?,?)", (mouvement_id, _now())).rowcount
    finally: c.close()
    if n: journal.log(path, "acompte_exclu", compteur=1)
    return True


def reprendre_acompte(path, mouvement_id):
    c = _open(path)
    try: n = c.execute("DELETE FROM fin_impot_acompte_exclu WHERE mouvement_id=?", (mouvement_id,)).rowcount
    finally: c.close()
    if n: journal.log(path, "acompte_repris", compteur=n)
    return bool(n)


# ----------------------------------------------------------------------------------------------------------------------------------------------- estimation
FONDS_PROPRES = ("2800", "2900", "2950", "2970", "2979")        # capital, réserves, bénéfice ou perte reporté : PAS le compte courant de l'actionnaire (2850), qui est une dette de la société


def capital_propre_ouverture(ouverture_naturelle):
    """Capital propre au 1er janvier d'après les soldes d'ouverture saisis, sur les seuls comptes de fonds propres (capital, réserves, bénéfice reporté ; sens naturel : crédit positif).
    None (inconnu) si aucun de ces comptes n'est saisi : jamais un 0 à la place d'une valeur manquante."""
    if not ouverture_naturelle: return None
    propres = [v for n, v in ouverture_naturelle.items() if n in FONDS_PROPRES]
    return sum(propres) if propres else None


def estimation(path, annee, avant_impot, ouverture_naturelle, charge_deja_comptee=0, chemin_donnees=None):
    """Tout ce que la page « Impôt » affiche. avant_impot : bénéfice du grand livre AVANT impôt sur le bénéfice (centimes) ; ouverture_naturelle : {compte: solde saisi} ;
    charge_deja_comptee : charge déjà portée au compte 8900 par le grand livre (par exemple une facture d'impôt classée à la main) : elle est incluse dans l'estimation, pas ajoutée.
    -> dict(erreur, donnees, parametres, calcul, acomptes, reste, credit, reserve, a_ecrire …). Si le fichier de données est illisible : erreur et rien n'est calculé."""
    try: d = donnees.lire(chemin_donnees)
    except donnees.ErreurDonnees as e:
        return dict(erreur=str(e), donnees=None, calculable=False, a_ecrire=0)
    par = parametres(path, annee); cor = corrections(path, annee); ac = acomptes(path, annee)
    def val(cle):
        v = par.get(cle); return v["valeur"] if v else None
    forcer = val("capital_impose")
    capital = int(forcer) if forcer is not None else capital_propre_ouverture(ouverture_naturelle)
    base = val("ge_base") or calcul.BASES[0]
    def effectif(cle_saisie, cle_fichier):
        """Taux effectif : la valeur SAISIE d'après l'avis de taxation passe toujours en premier ; à défaut, une valeur éventuelle du fichier de données (barème sourcé) ; sinon rien (à saisir)."""
        if val(cle_saisie) is not None: return dict(valeur=val(cle_saisie), origine="saisi")
        try: f = donnees.decimal(d, cle_fichier)
        except donnees.ErreurDonnees: f = None
        return dict(valeur=format(f.normalize(), "f"), origine="fichier") if f is not None else None
    t_ben, t_cap = effectif("ge_taux_benefice", "ge.taux_benefice"), effectif("ge_taux_capital", "ge.taux_capital")
    try:
        r = calcul.estimer(avant_impot=avant_impot, corrections=[(x["libelle"], x["montant"]) for x in cor], perte_reportee=int(val("perte_reportee") or 0), capital_propre=capital,
                           taux_ifd=donnees.exiger(d, "ifd.taux_benefice"), taux_benefice=t_ben["valeur"] if t_ben else None, taux_capital=t_cap["valeur"] if t_cap else None, base=base,
                           ifd_deductible=donnees.booleen(d, "ifd.impots_deductibles"), capital_deductible=donnees.booleen(d, "capital.impot_deductible"))
    except (donnees.ErreurDonnees, calcul.ErreurCalcul) as e:
        return dict(erreur=str(e), donnees=d, calculable=False, a_ecrire=0)
    out = dict(erreur="", donnees=d, parametres=par, corrections=cor, acomptes=ac, calcul=r, capital_source="saisi" if forcer is not None else ("ouverture" if capital is not None else ""),
               calculable=r["calculable"], taux_benefice=t_ben, taux_capital=t_cap, taux_ifd=donnees.exiger(d, "ifd.taux_benefice"), a_ecrire=0, reste=None, credit=None, reserve=None, charge_deja_comptee=charge_deja_comptee)
    if r["calculable"]:
        out["a_ecrire"] = r["impot_total"] - charge_deja_comptee        # écriture ajoutée au grand livre : 8900 / 2300 (impôts courus)
        rp = calcul.reste_a_payer(r["impot_total"], ac["total"]); out["reste"], out["credit"] = rp["reste"], rp["credit"]; out["reserve"] = rp["reste"]
    return out
