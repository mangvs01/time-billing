"""BFA-RECETTE2 — suite de la recette de bout en bout sur l'année FICTIVE (tests/recette_fin_annee.py) : tout ce qui a été ajouté depuis la recette F8, joué par les écrans de l'application
(client HTTP), chaque chiffre comparé à une vérité calculée À PART (additions et fractions exactes, jamais avec les fonctions de l'application) :
  - aide courte « À quoi sert cet écran ? » présente sur chacun des neuf écrans ;
  - plan comptable d'une fiduciaire au format Abacus (titres, groupes, numéros « 10 200 », colonnes en plus, pied de page) : aperçu, puis application ;
  - export Excel pour la fiduciaire (téléchargé par la route) relu cellule par cellule (outils/audit_export_fiduciaire.py) ;
  - simulateur « Et si ? » en POST : rien dans l'adresse, chiffres avant / après recalculés à part, scénario gardé puis supprimé, aucun effet sur les chiffres réels ;
  - PDF « Fin d'année en une page » : une page, mêmes chiffres que la vérité, trois actions.
(L'import UBS en CSV est joué dans tests/recette_fin_annee.py : parcours(source="csv"). Le rendu téléphone est joué par outils/recette_fin_annee.py.)
Aucune donnée réelle, aucune base de production, aucun réseau."""
import html, io, json, os, re, subprocess, tempfile
from decimal import Decimal
from fractions import Fraction

from tests import recette_fin_annee as rc

ECRANS = (("releves", "/fin-annee"), ("ensemble", "/fin-annee/vue-ensemble?annee=2026"), ("paiements", "/fin-annee/paiements"), ("comptes", "/fin-annee/comptes"), ("grand_livre", "/fin-annee/grand-livre?annee=2026"),
          ("impot", "/fin-annee/impot?annee=2026"), ("tresorerie", "/fin-annee/tresorerie"), ("et_si", "/fin-annee/et-si?annee=2026"))


def texte(reponse):
    """Texte lisible d'une page (sans scripts, styles, balises) : ce que voit le propriétaire."""
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", reponse.get_data(as_text=True), flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))


def chf(n):
    """Écriture des montants sur les écrans de simulation et dans le PDF : 24 581,40 (espace des milliers, virgule ; l'espace est normalisé par texte())."""
    return "%s%s,%02d" % ("-" if n < 0 else "", "{:,}".format(abs(n) // 100).replace(",", " "), abs(n) % 100)


def impot_pour(avant_impot):
    """Impôt total estimé pour un bénéfice avant impôt donné, aux taux fictifs de la recette (fractions exactes, comme verite()) : IFD 8,5 % et Genève 11,5 % du bénéfice après impôt, capital 0,5 ‰."""
    capital_tax = rc._arrondi(Fraction(rc.CAPITAL + rc.REPORT) * Fraction(5, 10000))
    n = (Fraction(avant_impot) - capital_tax) / (1 + Fraction(85, 1000) + Fraction(115, 1000))
    return rc._arrondi(n * Fraction(85, 1000)) + rc._arrondi(n * Fraction(115, 1000)) + capital_tax


# ------------------------------------------------------------------------------------------------------------------------------------------ plan Abacus fictif
def plan_abacus():
    """Le plan de la fiduciaire fictive (outils/audit_export_fiduciaire.py : 19 comptes, colonne PME) écrit comme un export Abacus : Windows-1252, « ; », titres au-dessus, lignes de groupe, numéros « 10 200 »,
    colonnes classe / type / TVA en plus, lignes vides, total et pied de page."""
    from outils.audit_export_fiduciaire import PLAN_FIDUCIAIRE_FICTIF, SANS_NUMERO
    lignes = ["Plan comptable — Société Test SA;;;;;", "Mandant 4711 — état au 18.11.2026;;;;;", ";;;;;", "N° compte;Désignation du compte;Classe;Type de compte;Code TVA;PME", "1;Actifs;;Groupe;;", "10;Actifs circulants;;Groupe;;"]
    n = 0
    for l in PLAN_FIDUCIAIRE_FICTIF.decode("utf-8").splitlines()[1:]:
        num, lib, pme = l.split(";"); n += 1
        lignes.append(";".join([num[:-3] + " " + num[-3:], lib, num[0], "Bilan" if num[0] in "12" else "Résultat", "" if num[0] in "12" else "USt81", pme]))
    lignes += [";;;;;", "Total des comptes;%d;;;;" % n, "Imprimé le 18.11.2026;;;;;"]
    return "\r\n".join(lignes).encode("cp1252"), n, SANS_NUMERO


# ------------------------------------------------------------------------------------------------------------------------------------------ parcours
def parcours_nouveautes(work, c, billing_db, fin_db, v, aujourd=None):
    """À jouer APRÈS rc.parcours() sur le même client HTTP connecté. Retourne un dict de mesures `n`, à comparer à la vérité `v` (rc.verite())."""
    from openpyxl import load_workbook
    from app.fin_annee.grandlivre import service as gl
    from outils.audit_export_fiduciaire import controles
    aujourd = aujourd or rc.AUJOURDHUI.isoformat(); n = {}
    # --- 1. aide courte sur chaque écran (repliée, 2 à 3 phrases, une seule par écran)
    n["aides"] = {}
    for cle, url in ECRANS:
        h = c.get(url).get_data(as_text=True); blocs = re.findall(r'<details class="fa-aide" id="finAide" data-ecran="(\w+)"(?: open)?><summary>À quoi sert cet écran \?</summary><p>(.*?)</p></details>', h, flags=re.S)
        phrases = re.split(r"(?<=[.!?])\s+", html.unescape(blocs[0][1]).strip()) if blocs else []
        n["aides"][cle] = dict(nb=len(blocs), ecran=blocs[0][0] if blocs else None, phrases=len(phrases), repliee=bool(blocs) and '<details class="fa-aide" id="finAide" data-ecran="%s" open' % cle not in h)
    # --- 2. plan de la fiduciaire (Abacus) : aperçu SANS rien écrire, puis application
    octets, nb, sans_numero = plan_abacus()
    avant = _lire_plan(fin_db)
    r = c.post("/fin-annee/comptes/plan/apercu", data={"plan": (io.BytesIO(octets), "plan-abacus.csv")}, content_type="multipart/form-data"); t = texte(r); h = r.get_data(as_text=True)
    n["plan_apercu"] = dict(statut=r.status_code, comptes_lus="Comptes lus %d" % nb in t, rien_enregistre="Rien n'est encore enregistré" in t, ecrit=_lire_plan(fin_db) != avant, nb=nb,
                            ecartees=bool(re.search(r"Lignes écartées", t)), renumerotes="Numéros réécrits" in t, windows1252="Windows-1252" in t, aide='data-ecran="apercu"' in h)
    donnees = re.search(r'name="donnees"[^>]*value="([^"]*)"', h) or re.search(r'name="donnees"[^>]*>(.*?)</textarea>', h, flags=re.S); emp = re.search(r'name="empreinte"[^>]*value="([^"]*)"', h)
    assert donnees and emp, "aperçu du plan sans formulaire de confirmation"
    r = c.post("/fin-annee/comptes/plan/importer", data={"donnees": html.unescape(donnees.group(1)), "empreinte": emp.group(1)}, follow_redirects=True); t = texte(r)
    m = re.search(r"Plan de la fiduciaire importé : (\d+) comptes lus, (\d+) reliés au plan de départ, (\d+) ajoutés?", t)
    n["plan_applique"] = tuple(int(x) for x in m.groups()) if m else None
    # --- refus clair d'un fichier qui n'est pas un plan (un relevé de banque), rien d'écrit
    avant = _lire_plan(fin_db)
    r = c.post("/fin-annee/comptes/plan/apercu", data={"plan": (io.BytesIO("Date;Libellé;Débit;Crédit;Solde\r\n01.10.2026;Loyer;1200.00;;5000.00\r\n".encode("cp1252")), "releve.csv")}, content_type="multipart/form-data")
    n["plan_refus"] = ("Ce fichier n'a pas pu être lu" in texte(r), _lire_plan(fin_db) == avant)
    # --- 3. export Excel pour la fiduciaire, téléchargé par la route puis relu : les 9 feuilles, les numéros de la fiduciaire, la vérité
    r = c.get("/fin-annee/grand-livre/export.xlsx?annee=2026"); n["export_statut"] = (r.status_code, r.mimetype, 'filename="fin-annee-2026-grand-livre-previsionnel.xlsx"' in r.headers.get("Content-Disposition", ""))
    wb = load_workbook(io.BytesIO(r.get_data())); g = gl.construire(fin_db, billing_db, rc.ANNEE, aujourd)
    n["export_controles"] = controles(wb, g, v)
    plan = {row[0].value: row[2].value for row in wb["Plan comptable"].iter_rows(min_row=4) if row[0].value}
    n["export_numeros"] = {k: plan.get(k) for k in ("1020", "1100", "2800", "5700", "6000")}; n["export_sans_numero"] = [k for k in sans_numero if "À rattacher" in str(wb["Plan comptable"].cell(list(plan).index(k) + 4, 5).value or "")]
    # --- 4. simulateur « Et si ? » en POST : aucune saisie dans l'adresse ; chiffres avant / après recalculés à part
    n["simu"] = _simulateur(c, fin_db, v)
    # --- 5. PDF « Fin d'année en une page »
    n["pdf"] = _pdf(c, v, work)
    return n


def _lire_plan(fin_db):
    import sqlite3
    cnx = sqlite3.connect(fin_db)
    try: return cnx.execute("SELECT * FROM fin_compte ORDER BY 1").fetchall()
    finally: cnx.close()


def _tables(fin_db):
    """Photographie des chiffres réels de la base séparée (mouvements, rapprochements, classements, soldes, taux, échéances) : le simulateur ne doit y changer ni un octet."""
    import sqlite3
    cnx = sqlite3.connect(fin_db)
    try: return {t: cnx.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall() for t in ("fin_mouvement", "fin_rapprochement", "fin_categorisation", "fin_import")}
    finally: cnx.close()


def _simulateur(c, fin_db, v):
    s = {}; B = v["avant_impot"]; reel_avant = _tables(fin_db)
    # a) en GET, les saisies privées de l'adresse sont ignorées : ni écho, ni calcul
    t = texte(c.get("/fin-annee/et-si?annee=2026&fiche=lpp&montant=12345&taux_marginal=33&lacune=99999&calculer=1"))
    s["get_ignore_saisies"] = ("12345" not in t and "99999" not in t and "Économie d'impôt privé" not in t)
    # b) rachat de caisse de pension financé par la société (cas particulier) : bénéfice et impôt avant / après
    saisie = dict(fiche="lpp", annee="2026", montant="10000", lacune="50000", taux_marginal="30", employeur="oui", date="2026-12-10")
    r = c.post("/fin-annee/et-si", data=saisie); t = texte(r); B1 = B - 1000000
    s["lpp_societe"] = dict(statut=r.status_code, benefice=(chf(B) in t and chf(B1) in t), impot=(chf(v["impot_total"]) in t and chf(impot_pour(B1)) in t), apres_impot=chf(B1 - impot_pour(B1)) in t,
                            economie_privee=chf(1000000 * 30 // 100) in t, adresse_propre=r.request.full_path.rstrip("?") == "/fin-annee/et-si")
    s["lpp_societe"]["economie_attendue"] = impot_pour(B) - impot_pour(B1)
    # c) rachat « cas général » : société inchangée, économie privée = 30 % de la lacune retenue
    r = c.post("/fin-annee/et-si", data=dict(saisie, employeur="")); t = texte(r)
    s["lpp_general"] = ("inchangés" in t or "La société n'est pas touchée" in t) and chf(300000) in t
    # d) achat : amortissement du mois de mise en service seulement (taux du fichier : 40 % l'an, 1 mois sur 12)
    amort = rc._arrondi(Fraction(300000) * Fraction(40, 100) * Fraction(1, 12)); B2 = B - amort
    r = c.post("/fin-annee/et-si", data=dict(fiche="achat", annee="2026", prix="3000", mise_en_service="2026-12-01", categorie="amortissement.informatique")); t = texte(r)
    s["achat"] = dict(statut=r.status_code, benefice=chf(B2) in t, impot=chf(impot_pour(B2)) in t, amortissement=chf(amort) in t, attendu=(amort, B2, impot_pour(B2)))
    # e) 3e pilier A (affilié à une caisse de pension) : plafond du fichier, économie = plafond × 30 %
    plafond = 725800; r = c.post("/fin-annee/et-si", data=dict(fiche="pilier3a", annee="2026", montant="10000", affilie="oui", taux_marginal="30")); t = texte(r)
    s["pilier3a"] = dict(plafond=chf(plafond) in t, economie=chf(plafond * 30 // 100 + (1 if plafond * 30 % 100 >= 50 else 0)) in t, societe_inchangee=chf(B) in t)
    # f) salaire ou dividende : net salaire / net dividende recalculés à part (cotisations 12 % / 6 %, marginal 30 %, dividende imposé à 50 %)
    M = 1000000; brut = rc._arrondi(Fraction(M) / Fraction(112, 100)); cot = rc._arrondi(Fraction(brut) * Fraction(6, 100)); net_sal = (brut - cot) - rc._arrondi(Fraction(brut - cot) * Fraction(30, 100))
    economie = impot_pour(B) - impot_pour(B - M); D = M - economie; net_div = D - rc._arrondi(Fraction(D) * Fraction(50, 100) * Fraction(30, 100))
    r = c.post("/fin-annee/et-si", data=dict(fiche="salaire_dividende", annee="2026", montant="10000", cot_employeur="12", cot_employe="6", taux_marginal="30", quote_part="50")); t = texte(r)
    s["salaire_dividende"] = dict(statut=r.status_code, net_salaire=chf(net_sal) in t, net_dividende=chf(net_div) in t, attendu=(net_sal, net_div))
    # g) report de facture : bénéfice et impôt inchangés (la facture reportée est choisie parmi celles que la trésorerie attend)
    h = c.get("/fin-annee/et-si?annee=2026&fiche=report_facture").get_data(as_text=True); choix = re.findall(r'<option value="([^"]+\|[^"]+)"', html.unescape(h))
    if choix:
        r = c.post("/fin-annee/et-si", data=dict(fiche="report_facture", annee="2026", encaissement=choix[0], nouvelle_date="2027-03-15")); t = texte(r)
        s["report"] = dict(statut=r.status_code, benefice_inchange=chf(B) in t and "Reporter une facture ne réduit PAS le bénéfice" in t)
    # h) garder un scénario (seules les saisies sont enregistrées), le retrouver, le supprimer ; rien de réel ne bouge
    c.post("/fin-annee/et-si/enregistrer", data=dict(saisie, nom="Rachat décembre (fictif)")); t = texte(c.get("/fin-annee/et-si?annee=2026"))
    gardé = "Rachat décembre (fictif)" in t
    import sqlite3
    cnx = sqlite3.connect(fin_db); lignes = cnx.execute("SELECT * FROM fin_scenario").fetchall() if _a_table(cnx, "fin_scenario") else []; cnx.close()
    s["scenario"] = dict(garde=gardé, aucun_resultat_stocke=not any(str(x) in json.dumps(lignes, default=str) for x in (chf(B1), B1, impot_pour(B1))), nb=len(lignes))
    m = re.search(r'/fin-annee/et-si/(\d+)/supprimer', c.get("/fin-annee/et-si?annee=2026").get_data(as_text=True))
    if m: c.post("/fin-annee/et-si/%s/supprimer" % m.group(1))
    cnx = sqlite3.connect(fin_db); s["scenario"]["apres_suppression"] = cnx.execute("SELECT COUNT(*) FROM fin_scenario").fetchone()[0] if _a_table(cnx, "fin_scenario") else None; cnx.close()
    s["reel_inchange"] = _tables(fin_db) == reel_avant
    # i) les chiffres réels de la vue d'ensemble n'ont pas bougé après toutes ces simulations
    t = texte(c.get("/fin-annee/vue-ensemble?annee=2026")); s["ensemble_apres"] = chf(B) in t and chf(v["impot_total"]) in t
    return s


def _a_table(cnx, nom): return cnx.execute("SELECT 1 FROM sqlite_master WHERE name=?", (nom,)).fetchone() is not None


def _pdf(c, v, work):
    r = c.get("/fin-annee/vue-ensemble/une-page.pdf?annee=2026"); p = {"statut": r.status_code, "type": r.mimetype, "entete": 'filename="fin-annee-2026-en-une-page.pdf"' in r.headers.get("Content-Disposition", "")}
    chemin = os.path.join(work, "une-page.pdf")
    with open(chemin, "wb") as f: f.write(r.get_data())
    p["octets"] = len(r.get_data()); p["pages"] = int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", chemin], capture_output=True, text=True).stdout).group(1))
    t = subprocess.run(["pdftotext", "-layout", chemin, "-"], capture_output=True, text=True).stdout; t = re.sub(r"\s+", " ", t.replace("’", "’")); p["texte"] = t
    p["benefice"] = chf(v["avant_impot"]) in t; p["impot"] = chf(v["impot_total"]) in t; p["reserve"] = chf(v["reste_a_payer"]) in t
    p["estimation"] = "Estimation" in t and "pas une taxation" in t; p["actions"] = len(re.findall(r"\d\. .*?Voir l'écran", t)); p["point_bas"] = "Trésorerie au point bas" in t
    os.remove(chemin)
    return p
