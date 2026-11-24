"""BFA-FIDU — contrôle de l'export Excel destiné à la fiduciaire, sur la copie FICTIVE de la recette (tests/recette_fin_annee.py : « Société Test SA », vingt factures inventées, relevé UBS inventé).
Le parcours du propriétaire est rejoué par les écrans de l'application, puis un plan de comptes de fiduciaire FICTIF est importé (la plupart des comptes rattachés, trois laissés sans numéro exprès),
puis l'export du grand livre est construit en mémoire et relu cellule par cellule : ce qu'une fiduciaire suisse attend y est-il ? (plan de comptes et numéros de la fiduciaire, soldes d'ouverture, écritures
datées avec pièce, balance avant et après clôture, estimation d'impôt marquée comme telle, feuille « Lisez-moi »). Aucune donnée réelle, aucune base de production, aucun réseau, un seul processus au premier plan.
Usage : /root/venvs/rc25-test-venv/bin/python -I outils/audit_export_fiduciaire.py [dossier_pour_garder_le_fichier_xlsx_fictif]
Le module expose `controles(wb, g, v)` (liste de (libellé, ok, détail)) et `PLAN_FIDUCIAIRE_FICTIF`, réutilisés par tests/test_fin_annee_fiduciaire.py."""
import datetime, io, os, re, shutil, sys, tempfile
from unittest import mock

PLAN_FIDUCIAIRE_FICTIF = ("Numéro;Libellé;PME\n10200;Banque UBS CHF (fiduciaire);1020\n11000;Clients;1100\n12800;Travaux en cours;1280\n22080;Impôts à payer;2208\n23000;Passifs transitoires;2300\n"
                          "28000;Capital-actions;2800\n29700;Bénéfice reporté;2970\n34000;Honoraires;3400\n38000;Rabais et pertes;3800\n39000;Variation des travaux en cours;3900\n50000;Salaires;5000\n"
                          "57000;AVS AI APG AC;5700\n57200;LPP;5720\n60000;Loyer;6000\n63000;Assurances;6300\n65100;Téléphone;6510\n65300;Fiduciaire et conseil;6530\n89000;Impôts directs;8900\n").encode("utf-8")
SANS_NUMERO = ("6570", "6940", "6950")          # laissés sans numéro de la fiduciaire, pour vérifier qu'ils sont signalés « à rattacher »
FEUILLES = ["Lisez-moi", "Compte de résultat", "Bilan", "Balance", "Soldes d'ouverture", "Grand livre", "Écritures", "Impôt (estimation)", "Plan comptable"]


def _lignes(ws, depuis=1): return [tuple(c.value for c in r) for r in ws.iter_rows(min_row=depuis)]


def _montant(c): return round(c * 100) if isinstance(c, (int, float)) else 0


def controles(wb, g, v=None):
    """-> [(libellé, ok, détail)]. wb : classeur relu avec openpyxl ; g : résultat de service.construire() ; v : vérité de la recette (tests.recette_fin_annee.verite()) ou None."""
    out = []
    def ok(libelle, cond, detail=""): out.append((libelle, bool(cond), detail))
    ok("Feuilles attendues, dans l'ordre, « Lisez-moi » en premier", wb.sheetnames == FEUILLES, ", ".join(wb.sheetnames))
    if wb.sheetnames != FEUILLES: return out          # une feuille manque ou est en trop : inutile de lire les autres
    lm = " ".join(str(x) for r in _lignes(wb["Lisez-moi"]) for x in r if x)
    ok("Lisez-moi : décrit chaque feuille, dit qu'il s'agit d'une estimation, donne l'état du dossier et ce qu'on demande à la fiduciaire", all(f in lm for f in FEUILLES[1:]) and "pas une comptabilité officielle" in lm
       and "Où en est le dossier" in lm and "Ce que nous vous demandons de confirmer" in lm)
    ok("Lisez-moi : aucun nom technique interne (tables, identifiants)", not re.search(r"fin_[a-z]+|mouvement_id|sqlite|\bNone\b", lm))

    # --- plan de comptes et numéros de la fiduciaire
    plan = {r[0]: r for r in _lignes(wb["Plan comptable"], 4) if r[0]}
    utilises = {k["numero"] for k in g["grand_livre"]}
    ok("Plan comptable : tous les comptes utilisés du grand livre y figurent", set(plan) == utilises, "%d comptes" % len(plan))
    rattaches = {n: r[2] for n, r in plan.items() if r[2]}
    ok("Plan comptable : les comptes rattachés portent le numéro de la fiduciaire", all(g["plan_rows"][n]["numero_fiduciaire"] == num for n, num in rattaches.items()) and len(rattaches) >= 15, "%d rattachés" % len(rattaches))
    ok("Plan comptable : les comptes sans numéro sont signalés « à rattacher » (et le compte d'attente expliqué)", all("À rattacher" in plan[n][4] for n in SANS_NUMERO if n in plan) and all(n in plan for n in SANS_NUMERO))
    ok("Numéro de la fiduciaire repris dans Compte de résultat, Bilan, Balance, Grand livre, Écritures", all(
        (wb[f].cell(r, col).value or "") == rattaches.get(wb[f].cell(r, 1 if f != "Écritures" else 6).value, "")
        for f, col, depuis in (("Compte de résultat", 6, 4), ("Bilan", 6, 4), ("Balance", 15, 4), ("Grand livre", 10, 4), ("Écritures", 10, 4)) for r in range(depuis, wb[f].max_row + 1)
        if re.fullmatch(r"\d{4}", str(wb[f].cell(r, 1 if f != "Écritures" else 6).value or ""))))

    # --- soldes d'ouverture
    ouv = {r[0]: r for r in _lignes(wb["Soldes d'ouverture"], 4) if r[0]}
    attendu = {"1020": ("D", 4125000), "2800": ("C", 2000000), "2970": ("C", 2125000)}
    ok("Soldes d'ouverture : les trois comptes saisis, au bon côté et au centime", set(ouv) == set(attendu) and all(_montant(ouv[n][2 if s == "D" else 3]) == m for n, (s, m) in attendu.items()), ", ".join(sorted(ouv)))
    tot = [r for r in _lignes(wb["Soldes d'ouverture"], 4) if r[1] == "Totaux"][0]
    ok("Soldes d'ouverture : total des débits = total des crédits, contrôle « OK »", tot[2] == tot[3] and any("Contrôle débit = crédit : OK" == str(r[1]) for r in _lignes(wb["Soldes d'ouverture"])))

    # --- écritures datées avec pièce
    ec = [r for r in _lignes(wb["Écritures"], 4) if isinstance(r[0], int)]
    debut, fin = "%d-01-01" % g["annee"], "%d-12-31" % g["annee"]
    ok("Écritures : chaque ligne a une date ISO dans l'exercice", all(re.fullmatch(r"\d{4}-\d\d-\d\d", str(r[1])) and debut <= r[1] <= fin for r in ec), "%d lignes" % len(ec))
    reelles = [r for r in ec if r[2] == "Réel"]; prevues = [r for r in ec if r[2] == "Prévu"]
    ok("Écritures réelles : toutes ont une pièce (facture, avoir ou relevé UBS avec sa référence)", reelles and all(r[8] and not r[8].startswith("Aucune") for r in reelles), "%d lignes réelles" % len(reelles))
    ok("Écritures prévues : marquées « Aucune : projection », jamais une fausse pièce", prevues and all(str(r[8]).startswith("Aucune") for r in prevues), "%d lignes prévues" % len(prevues))
    pieces = " | ".join(str(r[8]) for r in reelles)
    factures_citees = {str(r[8])[len("Facture "):] for r in reelles if str(r[8]).startswith("Facture ") and r[3] == "Facture émise"}
    attendues = {"2026-%d" % i for i in range(1, 21)}          # la recette émet vingt factures numérotées 2026-1 à 2026-20 (tests/recette_fin_annee.py)
    ok("Pièces : chacune des vingt factures émises est citée comme pièce, exactement", factures_citees == attendues, "%d citées" % len(factures_citees))
    ok("Pièces : un paiement relevé UBS porte sa date, la référence de la banque et la facture réglée", re.search(r"Relevé UBS du \d\d\.\d\d\.\d{4}, réf\. banque \S+ ; facture", pieces) is not None)
    ok("Écritures : débits = crédits (partie double)", sum(_montant(r[6]) for r in ec) == sum(_montant(r[7]) for r in ec))
    ok("Grand livre : chaque ligne porte Réel ou Prévu et une pièce", all(r[3] in ("Réel", "Prévu") and r[8] for r in _lignes(wb["Grand livre"], 4) if r[0]))

    # --- balance avant / après clôture
    bal = _lignes(wb["Balance"], 4); lignes = [r for r in bal if r[0] and re.fullmatch(r"\d{4}", str(r[0]))]; total = [r for r in bal if r[1] == "Totaux"][0]
    paires = [(total[2 + 2 * j], total[3 + 2 * j]) for j in range(6)]
    ok("Balance : débits = crédits à l'ouverture, au réel, au prévu, avant clôture, à la clôture, après clôture", all(_montant(d) == _montant(c) for d, c in paires), "; ".join("%s/%s" % p for p in paires))
    ok("Balance : contrôle « OK » écrit dans la feuille", any("OK" in str(r[1]) and "Contrôle" in str(r[1]) for r in bal))
    def net(r, i): return _montant(r[i]) - _montant(r[i + 1])
    ok("Balance : solde après = solde avant + clôture, pour chaque compte", all(net(r, 12) == net(r, 8) + net(r, 10) for r in lignes))
    ok("Balance : solde avant = ouverture + réel + prévu, pour chaque compte", all(net(r, 8) == net(r, 2) + net(r, 4) + net(r, 6) for r in lignes))
    cl = {r[0]: net(r, 10) for r in lignes if net(r, 10)}
    ok("Balance : les écritures de clôture sont les écritures estimées (variation des travaux en cours, impôt)", set(cl) <= {"1280", "3900", "8900", "2300"} and "8900" in cl, str(sorted(cl)))
    resultat_apres = -sum(net(r, 12) for r in lignes if r[0][0] in "3456789")
    ok("Balance : résultat après clôture = résultat du compte de résultat (après impôt estimé)", resultat_apres == g["etats"]["resultat"]["total"]["total"], "%d" % resultat_apres)
    b = [r for r in lignes if r[0] == "1020"][0]
    ok("Balance : banque 1020 = solde du dernier relevé UBS à la bascule (réel)", _montant(b[2]) + _montant(b[4]) - _montant(b[5]) == (v["cloture_31_10"] if v else _montant(b[2]) + _montant(b[4]) - _montant(b[5])))

    # --- estimation d'impôt
    imp = _lignes(wb["Impôt (estimation)"]); texte = " ".join(str(x) for r in imp for x in r if x)
    ok("Impôt : la feuille dit « ESTIMATION », ni taxation ni conseil fiscal, règles à vérifier", "ESTIMATION" in texte and "ni taxation" in texte and "à vérifier" in texte)
    total_imp = [r for r in imp if r[0] == "Impôt total estimé"]
    ok("Impôt : le total estimé est celui de l'application et de la vérité de la recette", total_imp and _montant(total_imp[0][1]) == g["impot"]["calcul"]["impot_total"] and (v is None or _montant(total_imp[0][1]) == v["impot_total"]))
    cr = {r[0]: r for r in _lignes(wb["Compte de résultat"], 4) if r[0]}
    ok("Compte de résultat : l'impôt est dans la colonne « Prévu » seulement, avec la mention estimation", "8900" in cr and cr["8900"][2] == 0 and cr["8900"][3] and "estimé" in cr["8900"][1])
    ok("Compte de résultat : titre « après impôt estimé »", "après impôt estimé" in str(wb["Compte de résultat"]["A1"].value))

    # --- sécurité du fichier
    ok("Aucune cellule n'est une formule", all(c.data_type != "f" for ws in wb.worksheets for r in ws.iter_rows() for c in r))
    ok("Montants numériques (jamais du texte) dans Écritures", all(isinstance(r[6], (int, float, type(None))) and isinstance(r[7], (int, float, type(None))) for r in ec))
    return out


def main():
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.dont_write_bytecode = True; sys.path.insert(0, ROOT)
    sortie = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else None
    work = tempfile.mkdtemp(prefix="fin-annee-fidu-")
    os.environ.update({"SECRET_KEY": "0" * 64, "COOKIE_SECURE": "0", "INVOICE_CHECK_WORDS": "", "APP_PASSWORD": "synthetic-test-password", "DB_PATH": os.path.join(work, "t.db"),
                       "FIN_ANNEE_ENABLED": "1", "FIN_ANNEE_DB_PATH": os.path.join(work, "fin-annee.db")})
    for k in ("APP_USER", "APP_PASSWORD_HASH", "TRUST_PROXY"): os.environ.pop(k, None)
    import app.app as m
    from openpyxl import load_workbook
    from tests import recette_fin_annee as rc
    from app.fin_annee.comptabilite import service as cs
    from app.fin_annee.grandlivre import service as gl, export
    m.DB = os.environ["DB_PATH"]; m.init(); m.APP.config["TESTING"] = True; rc.base_facturation(m.DB)
    c = m.APP.test_client(); assert c.post("/login", data={"username": m.SEC["user"], "password": "synthetic-test-password"}).status_code == 302
    code = 0
    try:
        with mock.patch("app.billing_rules.local_today", return_value=rc.AUJOURDHUI):
            rc.parcours(work, c, m.DB, os.environ["FIN_ANNEE_DB_PATH"]); v = rc.verite()
            r = cs.importer_plan(os.environ["FIN_ANNEE_DB_PATH"], PLAN_FIDUCIAIRE_FICTIF); assert r["ok"], r
            g = gl.construire(os.environ["FIN_ANNEE_DB_PATH"], m.DB, rc.ANNEE, rc.AUJOURDHUI.isoformat())
            octets = export.classeur(g); wb = load_workbook(io.BytesIO(octets))
            res = controles(wb, g, v)
        print("| # | Contrôle de l'export fiduciaire (copie fictive) | Résultat | Détail |\n|---:|---|---|---|")
        for i, (lib, bon, det) in enumerate(res, 1): print("| %d | %s | %s | %s |" % (i, lib, "OK" if bon else "**ÉCHEC**", det)); code = code or (0 if bon else 1)
        print("\n%d contrôles, %d échec(s). Feuilles : %s" % (len(res), sum(1 for x in res if not x[1]), ", ".join("%s (%d lignes)" % (ws.title, ws.max_row) for ws in wb.worksheets)))
        if sortie:
            os.makedirs(sortie, exist_ok=True); chemin = os.path.join(sortie, "fin-annee-2026-FICTIF-pour-la-fiduciaire.xlsx")
            with open(chemin, "wb") as f: f.write(octets)
            print("Fichier FICTIF écrit : " + chemin)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    sys.exit(code)


if __name__ == "__main__":
    main()
