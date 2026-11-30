"""Écran « Fin d'année » (F0 : page d'accueil ; F1 : relevés UBS ; F2 : paiements et factures ; F3 : plan comptable et catégorisation ; F4 : grand livre prévisionnel). Branché par app.app.register(...) avec LA garde d'accès existante (login_required) : mêmes droits que le reste de
l'administration. Drapeau éteint : la route répond 404 comme si elle n'existait pas (même pour un visiteur non connecté) et rien n'est créé sur le disque."""
import sqlite3
from flask import Blueprint, abort, flash, redirect, render_template, request

from app import billing_rules as rules
from app.fin_annee import enabled, db_path, schema, journal
from app.fin_annee.importation import service as releves
from app.fin_annee.paiements import service as paiements
from app.fin_annee.comptabilite import service as compta
from app.fin_annee.grandlivre import service as gl, export as gl_xlsx, moteur as gl_moteur
from app.fin_annee.impot import service as imp
from app.fin_annee.tresorerie import service as tres, graphique as tres_graphique
from app.fin_annee.simulateur import service as simu, fiches as simu_fiches
from app.fin_annee.impot import donnees as impot_donnees
from app.fin_annee.importation.lecture import TAILLE_MAX
from app.fin_annee import ensemble as vue, ensemble_pdf, sauvegarde

bp = Blueprint("fin_annee", __name__)


def register(flask_app, login_required, billing_db_path, version, env_label):
    """billing_db_path : appelable (le chemin de la base de facturation peut changer en test)."""
    def ensure():
        p = db_path(billing_db_path()); before = schema.version(p)
        if before < schema.VERSION:
            schema.migrate(p); journal.log(p, "schema_migre", compteur=schema.VERSION)
        return p

    flask_app.jinja_env.globals["fin_annee_on"] = enabled      # appelé par le menu : « faux » tant que le drapeau est éteint

    @flask_app.before_request
    def _fin_annee_eteint():
        """Drapeau éteint : TOUT ce qui est sous /fin-annee répond 404, quelle que soit la méthode (une mauvaise méthode ne doit pas révéler que la route existe : ni 405, ni OPTIONS)."""
        if (request.path == "/fin-annee" or request.path.startswith("/fin-annee/")) and not enabled(): abort(404)

    def ecran():
        if not enabled(): abort(404)
        return _ecran()

    def contexte(resultat=None):
        """Données de l'écran. La base séparée peut être indisponible : l'écran le dit sans toucher au reste de l'application."""
        try:
            p = ensure(); journal.log(p, "ecran_ouvert"); v = schema.version(p)
            _, fin = releves.compte_attendu(p)
            return dict(erreur="", schema_version=v, imports=releves.lister(p), nb_mouvements=releves.totaux(p), compte_fin=fin, resultat=resultat,
                        association_active=releves.association_gardee(p) is not None)
        except (sqlite3.Error, OSError):
            return dict(erreur="La base séparée de Fin d'année n'est pas disponible (fichier fin-annee.db). Rien d'autre n'est touché dans l'application.",
                        schema_version=0, imports=[], nb_mouvements=0, compte_fin=None, resultat=None, association_active=False)

    def page(resultat=None, analyse=None, choix=None):
        """`analyse` (BILL-RC53) : titres des colonnes d'un CSV non reconnu (« Associer les colonnes ») ou lignes anonymisées ; jamais une valeur du fichier."""
        return render_template("fin_annee.html", version=version, env_label=env_label, active_tab="fin_annee", analyse=analyse, choix=choix or {}, **contexte(resultat))

    CODES_ASSOCIER = ("profil_ubs_non_reconnu", "pdf_tableau_introuvable", "association_invalide", "association_incomplete", "association_sans_montant",
                      "association_montant_ambigu", "association_colonne_repetee")

    def analyse_si_besoin(res, octets):
        """Refus parce que les colonnes (CSV) ou le tableau (PDF) ne sont pas reconnus -> de quoi afficher « Associer les colonnes » ou le diagnostic anonymisé."""
        if res.statut == "rejete" and any(c in CODES_ASSOCIER for c, _, _ in res.rejets):
            return releves.analyser_colonnes(octets)
        return None

    @login_required
    def _ecran():
        return page()

    def garde(fn):
        """Drapeau éteint : 404 comme si la route n'existait pas (même hors connexion) ; sinon la même connexion que le reste de l'application."""
        def inner(*a, **k):
            if not enabled(): abort(404)
            return login_required(fn)(*a, **k)
        inner.__name__ = fn.__name__
        return inner

    def importer():
        f = request.files.get("releve")
        if not f or not f.filename:
            flash("Choisir d'abord un fichier de relevé (export CSV ou relevé PDF de l'e-banking UBS)."); return redirect("/fin-annee#releves")
        octets = f.read(TAILLE_MAX + 1)               # lu en mémoire par l'application ; au-delà de 500 Ko, Werkzeug garde le dépôt dans un fichier temporaire privé (0600) effacé à la fermeture de la requête : jamais conservé
        try:
            res = releves.importer(ensure(), octets, compte_confirme=request.form.get("compte_confirme") == "1")
        except (sqlite3.Error, OSError):
            flash("Import impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été enregistré."); return redirect("/fin-annee#releves")
        return page(res, analyse_si_besoin(res, octets))

    def associer():
        """BILL-RC53 « Associer les colonnes » : la personne redonne le MÊME fichier (il n'est jamais gardé) et ses choix ; import, puis choix gardé pour le compte."""
        f = request.files.get("releve")
        choix = {k: request.form.get(k, "") for k in ("date", "libelle", "libelle2", "libelle3", "montant", "debit", "credit", "solde")}
        if not f or not f.filename:
            flash("Pour associer les colonnes, choisir de nouveau le même fichier (il n'est jamais gardé sur le serveur)."); return redirect("/fin-annee#releves")
        octets = f.read(TAILLE_MAX + 1)
        try:
            res = releves.associer_et_importer(ensure(), octets, choix, request.form.get("empreinte", ""), compte_confirme=request.form.get("compte_confirme") == "1")
        except (sqlite3.Error, OSError):
            flash("Import impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été enregistré."); return redirect("/fin-annee#releves")
        return page(res, analyse_si_besoin(res, octets), choix)

    def associer_oublier():
        try:
            ok = releves.oublier_association(ensure())
        except (sqlite3.Error, OSError):
            ok = None
        if ok is None: flash("Réglage impossible : la base séparée de Fin d'année n'est pas disponible.")
        else: flash("Les colonnes associées ont été oubliées : le prochain fichier de cette forme vous les redemandera." if ok else "Aucune association de colonnes n'était gardée.")
        return redirect("/fin-annee#releves")

    def compte():
        txt = request.form.get("iban", "")
        try:
            ok = releves.configurer_iban(ensure(), txt)
        except (sqlite3.Error, OSError):
            ok = None
        if ok is None: flash("Réglage impossible : la base séparée de Fin d'année n'est pas disponible.")
        elif ok: flash("Compte attendu enregistré (seuls les 4 derniers caractères sont conservés pour l'affichage).")
        else: flash("Ce numéro n'est pas un IBAN suisse valide (21 caractères, par exemple CH93 0076 2011 6238 5295 7). Rien n'a été enregistré.")
        return redirect("/fin-annee#releves")

    def supprimer(import_id):
        try:
            n = releves.supprimer(ensure(), import_id)
        except (sqlite3.Error, OSError):
            n = None
        if n is None: flash("Ce relevé n'existe plus : rien n'a été supprimé.")
        else: flash("Relevé supprimé avec ses %d mouvements. Le fichier d'origine n'était pas conservé." % n)
        return redirect("/fin-annee#releves")

    # ---------------------------------------------------------------- lot F2 : paiements et factures (rapprochement)
    REFUS = {"mouvement_inconnu": "Ce paiement n'existe plus.", "facture_inconnue": "Cette facture n'existe plus ou n'est pas émise.",
             "montant_invalide": "Montant invalide : indiquer un montant positif, par exemple 1250.00 (ou laisser vide pour le maximum).",
             "deja_lie": "Ce paiement est déjà rapproché de cette facture : annuler d'abord ce rapprochement pour le modifier.",
             "rien_a_affecter": "Rien à rapprocher : ce paiement est déjà entièrement affecté, ou cette facture est déjà soldée.",
             "depasse_paiement": "Ce montant dépasse ce qu'il reste de ce paiement à affecter.", "depasse_facture": "Ce montant dépasse le solde encore dû sur cette facture."}

    def paiements_ecran():
        try:
            p = ensure(); journal.log(p, "ecran_ouvert")
            data = paiements.tableau(p, billing_db_path(), rules.local_today().isoformat()); erreur = ""
        except (sqlite3.Error, OSError):
            data, erreur = None, "Impossible de lire les paiements ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_paiements.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, d=data, tout=request.args.get("tout") == "1")

    def paiements_action(fn):
        """Exécute une action d'écriture sur fin-annee.db -> (réussi, valeur). Une base indisponible est dite en clair, sans rien modifier."""
        try: return True, fn()
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."); return False, None

    def paiements_auto():
        ok, n = paiements_action(lambda: paiements.rapprocher_auto(ensure(), billing_db_path()))
        if ok: flash("%d paiement%s rapproché%s automatiquement." % (n, "s" if n > 1 else "", "s" if n > 1 else "") if n else "Aucun paiement de plus à rapprocher automatiquement.")
        return redirect("/fin-annee/paiements")

    def paiements_confirmer():
        try: mid = int(request.form.get("mouvement_id", ""))
        except ValueError: mid = 0
        ok, n = paiements_action(lambda: paiements.confirmer(ensure(), billing_db_path(), mid, request.form.get("cle", "")))
        if ok and n: flash("Rapprochement confirmé (%d facture%s)." % (n, "s" if n > 1 else ""))
        elif ok: flash("Cette proposition n'est plus valable : la situation a changé. Rien n'a été enregistré.")
        return redirect("/fin-annee/paiements")

    def paiements_lier():
        try: mid, fid = int(request.form.get("mouvement_id", "")), int(request.form.get("facture_id", ""))
        except ValueError:
            flash("Choisir d'abord la facture à rapprocher de ce paiement."); return redirect("/fin-annee/paiements")
        txt = (request.form.get("montant") or "").strip()
        montant = paiements.parse_montant(txt) if txt else None
        if txt and montant is None:
            flash("Rapprochement refusé : " + REFUS["montant_invalide"] + " Rien n'a été enregistré."); return redirect("/fin-annee/paiements")
        ok, r = paiements_action(lambda: paiements.lier(ensure(), billing_db_path(), mid, fid, montant))
        if ok and r == "ok": flash("Rapprochement enregistré à la main.")
        elif ok: flash("Rapprochement refusé : " + REFUS.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/paiements")

    def paiements_annuler(lien_id):
        ok, r = paiements_action(lambda: paiements.annuler(ensure(), lien_id))
        if ok and r: flash("Rapprochement annulé. Le paiement et la facture redeviennent à rapprocher ; cette association ne sera plus proposée toute seule.")
        elif ok: flash("Ce rapprochement n'existe plus ou est déjà annulé : rien n'a été modifié.")
        return redirect("/fin-annee/paiements")

    # ---------------------------------------------------------------- lot F3 : plan comptable et catégorisation
    REFUS_COMPTE = {"mouvement_inconnu": "Ce mouvement n'existe plus.", "compte_inconnu": "Ce compte n'existe pas dans le plan.",
                    "compte_non_utilise": "Ce compte est marqué « non utilisé » (société non assujettie à la TVA) : choisir un autre compte.", "sans_proposition": "Aucune proposition pour ce mouvement : choisir un compte.",
                    "compte_banque_refuse": "Le compte UBS ne peut pas être choisi : c'est lui qui reçoit ou paie le mouvement. Choisir le compte de la charge, du produit ou de la dette concernée.",
                    "encaissement_en_produit": "Un paiement de client se classe en « Débiteurs » (1100), jamais en honoraires : la facture compte déjà le produit, le compter encore ici le doublerait. Choisir 1100."}

    def comptes_ecran():
        try:
            p = ensure(); journal.log(p, "ecran_ouvert"); data = compta.tableau(p); erreur = ""
        except (sqlite3.Error, OSError):
            data, erreur = None, "La base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_comptes.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, d=data, tout=request.args.get("tout") == "1")

    def comptes_action(fn):
        try: return True, fn()
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return False, None

    def comptes_classer():
        ok, n = comptes_action(lambda: (compta.initialiser(ensure()), compta.classer(ensure()))[1])
        if ok: flash("%d mouvement%s examiné%s : %d classé%s par une règle, %d relié%s à une facture, %d à valider." % (n["traites"], "s" if n["traites"] > 1 else "", "s" if n["traites"] > 1 else "",
                     n["regle"], "s" if n["regle"] > 1 else "", n["rapproches"], "s" if n["rapproches"] > 1 else "", n["a_valider"]))
        return redirect("/fin-annee/comptes")

    def comptes_valider():
        try: mid = int(request.form.get("mouvement_id", ""))
        except ValueError: mid = 0
        ok, r = comptes_action(lambda: compta.valider(ensure(), mid, (request.form.get("compte") or "").strip() or None))
        if ok and r == "ok": flash("Classement enregistré (confirmé par vous).")
        elif ok: flash("Classement refusé : " + REFUS_COMPTE.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/comptes#propositions" if ok and r == "ok" else "/fin-annee/comptes")

    def comptes_regle(action):
        def inner():
            cle, sens, compte = request.form.get("cle", ""), request.form.get("sens", ""), request.form.get("compte", "")
            if action == "accepter":
                ok, n = comptes_action(lambda: compta.accepter_regle(ensure(), cle, sens, compte))
                if ok and n is None: flash("Cette proposition n'est plus valable : rien n'a été enregistré.")
                elif ok: flash("Règle enregistrée : %d mouvement%s en attente %s été classé%s avec elle." % (n, "s" if n > 1 else "", "ont" if n > 1 else "a", "s" if n > 1 else ""))
            else:
                ok, r = comptes_action(lambda: compta.refuser_regle(ensure(), cle, sens, compte))
                if ok and r: flash("Proposition écartée : elle ne sera plus proposée.")
                elif ok: flash("Cette proposition n'est plus valable.")
            return redirect("/fin-annee/comptes#propositions")
        inner.__name__ = "comptes_regle_" + action
        return inner

    def comptes_desactiver(regle_id):
        ok, r = comptes_action(lambda: compta.desactiver_regle(ensure(), regle_id))
        if ok: flash("Règle désactivée." if r else "Cette règle n'existe plus ou est déjà désactivée.")
        return redirect("/fin-annee/comptes#regles")

    def comptes_plan_apercu():
        """Étape 1 : lit le CSV de la fiduciaire et montre « voici ce que j'ai compris », sans rien écrire. Le fichier n'est pas conservé : la confirmation reçoit une copie propre dans le formulaire."""
        f = request.files.get("plan")
        if not f or not f.filename:
            flash("Choisir d'abord le fichier CSV du plan comptable de la fiduciaire."); return redirect("/fin-annee/comptes#plan")
        octets = f.read(plan_taille_max + 1)
        ok, r = comptes_action(lambda: compta.apercu_plan(ensure(), octets))
        if not ok: return redirect("/fin-annee/comptes#plan")
        return render_template("fin_annee_comptes_apercu.html", version=version, env_label=env_label, active_tab="fin_annee", r=r, nom=(f.filename or "")[:80],
                               donnees=plan_mod.vers_formulaire(r["analyse"]["normalise"]) if r["ok"] else "", taille_max=plan_taille_max)

    def comptes_plan_importer():
        """Étape 2 : applique ce que l'aperçu a montré (le CSV propre revient du formulaire et est relu entièrement avant toute écriture)."""
        octets = plan_mod.depuis_formulaire(request.form.get("donnees", ""))
        if not octets:
            flash("Plan non importé : %s" % ("passez d'abord par « Voir ce que j'ai compris » après avoir choisi le fichier." if request.files.get("plan") else compta.message_plan("formulaire_invalide"))); return redirect("/fin-annee/comptes#plan")
        ok, r = comptes_action(lambda: compta.importer_plan(ensure(), octets, request.form.get("empreinte", "")))
        if ok and r["ok"]: flash("Plan de la fiduciaire importé : %d comptes lus, %d reliés au plan de départ, %d ajouté%s. Le fichier n'est pas conservé." % (r["nb"], r["relies"], r["ajoutes"], "s" if r["ajoutes"] > 1 else ""))
        elif ok: flash("Plan refusé : %s Rien n'a été enregistré." % r["texte"])
        return redirect("/fin-annee/comptes#plan")

    def comptes_plan_retirer():
        ok, n = comptes_action(lambda: compta.retirer_plan_fiduciaire(ensure()))
        if ok and n is None: flash("Impossible : un compte venant de la fiduciaire sert déjà à classer des mouvements ou dans une règle.")
        elif ok: flash("Plan de la fiduciaire retiré (%d compte%s ajouté%s supprimé%s)." % (n, "s" if n > 1 else "", "s" if n > 1 else "", "s" if n > 1 else ""))
        return redirect("/fin-annee/comptes#plan")

    def comptes_seuil():
        m = paiements.parse_montant(request.form.get("seuil", ""))
        if m is None: flash("Seuil invalide : indiquer un montant positif en francs, par exemple 3000. Rien n'a été enregistré.")
        else:
            ok, r = comptes_action(lambda: compta.regler_seuil(ensure(), m))
            if ok: flash("Seuil enregistré : un paiement de charge de %s CHF ou plus sera toujours proposé à valider." % ("%d.%02d" % (m // 100, m % 100)))
        return redirect("/fin-annee/comptes#seuil")

    # ---------------------------------------------------------------- lot F4 : grand livre prévisionnel (bilan et résultat au 31/12)
    REFUS_GL = {"compte_inconnu": "Ce compte n'existe pas dans le plan.", "compte_hors_bilan": "Un solde d'ouverture se saisit sur un compte de bilan (actif ou passif : numéros commençant par 1 ou 2).",
                "montant_invalide": "Montant invalide : indiquer par exemple 12500.00 (négatif accepté pour une correction de valeur).", "libelle_invalide": "Donner un libellé (80 caractères au plus).",
                "compte_non_utilise": "Ce compte est marqué « non utilisé » : choisir un autre compte.", "compte_bilan_refuse": "Une échéance prévoit une charge ou un produit : choisir un compte de résultat (numéro commençant par 3 à 8).",
                "sens_invalide": "Choisir « paiement » ou « encaissement ».", "date_invalide": "Date invalide (la dernière date ne peut pas précéder la première).", "periodicite_invalide": "Choisir la fréquence."}

    def annee_choisie():
        try: a = int(request.values.get("annee", ""))
        except ValueError: a = rules.local_today().year
        return a if 2000 <= a <= 2100 else rules.local_today().year

    def signe(texte):
        """« -1'250.50 » -> -125050 ; positif via parse_montant ; « 0 » -> 0 ; None si invalide."""
        t = (texte or "").strip()
        if t.lstrip("-").replace(" ", "") in ("0", "0.0", "0.00", "0,0", "0,00"): return 0
        neg = t.startswith("-")
        n = paiements.parse_montant(t[1:] if neg else t)
        return None if n is None else -n if neg else n

    def gl_donnees(annee):
        p = ensure(); g = gl.construire(p, billing_db_path(), annee, rules.local_today().isoformat())
        return p, g

    def gl_ecran():
        annee = annee_choisie(); g = None
        try:
            p, g = gl_donnees(annee); journal.log(p, "grandlivre_ouvert", compteur=len(g["ecritures"])); erreur = ""
        except gl_moteur.ErreurComptable:
            erreur = "Contrôle bloquant : une écriture comptable n'est pas équilibrée. Les chiffres ne sont pas affichés. Rien n'a été modifié."
        except (sqlite3.Error, OSError):
            erreur = "Impossible de lire les relevés ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_grand_livre.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, g=g, annee=annee)

    def gl_action(fn):
        try: return True, fn()
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return False, None

    def gl_retour(ancre=""):
        return redirect("/fin-annee/grand-livre?annee=%d%s" % (annee_choisie(), ancre))

    def gl_ouverture():
        m = signe(request.form.get("montant", ""))
        if m is None: flash("Solde refusé : " + REFUS_GL["montant_invalide"] + " Rien n'a été enregistré."); return gl_retour("#ouverture")
        ok, r = gl_action(lambda: gl.enregistrer_ouverture(ensure(), annee_choisie(), (request.form.get("compte") or "").strip(), m))
        if ok and r == "ok": flash("Solde d'ouverture enregistré." if m else "Solde d'ouverture effacé.")
        elif ok: flash("Solde refusé : " + REFUS_GL.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return gl_retour("#ouverture")

    def gl_ouverture_effacer():
        ok, r = gl_action(lambda: gl.effacer_ouverture(ensure(), annee_choisie(), (request.form.get("compte") or "").strip()))
        if ok: flash("Solde d'ouverture effacé." if r else "Ce solde n'existe plus.")
        return gl_retour("#ouverture")

    def gl_echeance():
        m = paiements.parse_montant(request.form.get("montant", ""))
        if m is None: flash("Échéance refusée : indiquer un montant positif, par exemple 1800. Rien n'a été enregistré."); return gl_retour("#recurrences")
        ok, r = gl_action(lambda: gl.ajouter_echeance(ensure(), request.form.get("libelle", ""), (request.form.get("compte") or "").strip(), request.form.get("sens", ""), m, request.form.get("premiere", ""),
                                                      request.form.get("periodicite", ""), (request.form.get("derniere") or "").strip() or None))
        if ok and r == "ok": flash("Échéance ajoutée : elle sera comptée comme prévue dès la fin des relevés importés.")
        elif ok: flash("Échéance refusée : " + REFUS_GL.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return gl_retour("#recurrences")

    def gl_echeance_supprimer(echeance_id):
        ok, r = gl_action(lambda: gl.supprimer_echeance(ensure(), echeance_id))
        if ok: flash("Échéance supprimée." if r else "Cette échéance n'existe plus.")
        return gl_retour("#recurrences")

    def gl_recurrence(action):
        def inner():
            cle, compte = request.form.get("cle", ""), request.form.get("compte", "")
            fn = gl.ignorer_recurrence if action == "ignorer" else gl.reprendre_recurrence
            ok, r = gl_action(lambda: fn(ensure(), cle, compte))
            if ok: flash("Cette récurrence n'est plus projetée." if action == "ignorer" else "Cette récurrence est de nouveau projetée.")
            return gl_retour("#recurrences")
        inner.__name__ = "gl_recurrence_" + action
        return inner

    def gl_cout():
        m = paiements.parse_montant(request.form.get("cout", "")) if (request.form.get("cout") or "").strip() not in ("0", "") else 0
        if m is None: flash("Coût refusé : indiquer un montant par heure, par exemple 85 (ou 0). Rien n'a été enregistré."); return gl_retour("#travaux")
        ok, r = gl_action(lambda: gl.regler_cout_horaire(ensure(), m))
        if ok: flash("Coût horaire de revient enregistré.")
        return gl_retour("#travaux")

    def gl_export():
        annee = annee_choisie()
        try:
            p, g = gl_donnees(annee); octets = gl_xlsx.classeur(g); journal.log(p, "export_excel", compteur=len(g["ecritures"]))
        except gl_moteur.ErreurComptable:
            flash("Export refusé : une écriture comptable n'est pas équilibrée. Rien n'a été exporté."); return gl_retour()
        except (sqlite3.Error, OSError):
            flash("Export impossible : la base séparée de Fin d'année ou la base de facturation n'est pas disponible."); return gl_retour()
        except Exception:                      # p. ex. une cellule refusée par la bibliothèque Excel : message sans aucune donnée (le détail de l'erreur contiendrait un libellé de relevé)
            flash("Export impossible : un texte du relevé n'a pas pu être écrit dans le fichier Excel. Rien n'a été exporté."); return gl_retour()
        from flask import Response
        return Response(octets, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="fin-annee-%d-grand-livre-previsionnel.xlsx"' % annee, "Cache-Control": "no-store"})


    # ---------------------------------------------------------------- lot F8 : vue d'ensemble (les mêmes chiffres que le grand livre, l'impôt et la trésorerie)
    def ensemble_ecran():
        annee = annee_choisie(); r = None; erreur = ""
        try:
            p = ensure(); aujourd = rules.local_today().isoformat()
            g = gl.construire(p, billing_db_path(), annee, aujourd); t = tres.construire(p, billing_db_path(), aujourd)
            r = vue.resume(g, t, annee); journal.log(p, "ensemble_ouvert", compteur=1)
        except gl_moteur.ErreurComptable:
            erreur = "Contrôle bloquant : une écriture comptable n'est pas équilibrée. Les chiffres ne sont pas affichés. Rien n'a été modifié."
        except (sqlite3.Error, OSError):
            erreur = "Impossible de lire les relevés ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_ensemble.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, r=r, annee=annee)

    def ensemble_pdf_une_page():
        """PDF « Fin d'année en une page » : les mêmes chiffres que la vue d'ensemble (même fonction resume), rien n'est enregistré."""
        from flask import Response
        annee = annee_choisie()
        try:
            p = ensure(); aujourd = rules.local_today().isoformat()
            g = gl.construire(p, billing_db_path(), annee, aujourd); t = tres.construire(p, billing_db_path(), aujourd)
            octets = ensemble_pdf.pdf(vue.resume(g, t, annee), aujourd); journal.log(p, "export_pdf_une_page", compteur=1)
        except gl_moteur.ErreurComptable:
            flash("PDF refusé : une écriture comptable n'est pas équilibrée. Rien n'a été exporté."); return redirect("/fin-annee/vue-ensemble?annee=%d" % annee)
        except (sqlite3.Error, OSError):
            flash("PDF impossible : la base séparée de Fin d'année ou la base de facturation n'est pas disponible."); return redirect("/fin-annee/vue-ensemble?annee=%d" % annee)
        return Response(octets, mimetype="application/pdf", headers={"Content-Disposition": 'attachment; filename="fin-annee-%d-en-une-page.pdf"' % annee, "Cache-Control": "no-store"})

    def sauvegarde_json():
        from flask import Response
        try: octets = sauvegarde.exporter(ensure())
        except (sqlite3.Error, OSError):
            flash("Sauvegarde impossible : la base séparée de Fin d'année n'est pas disponible."); return redirect("/fin-annee")
        stamp = rules.utc_now().strftime("%Y%m%dT%H%M%SZ")
        return Response(octets, mimetype="application/json", headers={"Content-Disposition": 'attachment; filename="time-billing-fin-annee-sauvegarde-%s.json"' % stamp, "Cache-Control": "no-store"})

    # ---------------------------------------------------------------- lot F5 : impôt estimé (estimation, jamais une taxation)
    REFUS_IMPOT = {"valeur_invalide": "Valeur invalide : indiquer un nombre positif (par exemple 14.5 pour un taux, 250000 pour un montant en francs).", "source_invalide": "La source est trop longue (80 caractères au plus).",
                   "cle_inconnue": "Réglage inconnu.", "libelle_invalide": "Donner un libellé (80 caractères au plus).", "montant_invalide": "Montant invalide : indiquer un montant en francs, par exemple 1200.",
                   "date_invalide": "Date invalide."}

    def impot_ecran():
        annee = annee_choisie(); g = None; erreur = ""
        try:
            p, g = gl_donnees(annee); journal.log(p, "impot_ouvert", compteur=1)
        except gl_moteur.ErreurComptable:
            erreur = "Contrôle bloquant : une écriture comptable n'est pas équilibrée. Les chiffres ne sont pas affichés. Rien n'a été modifié."
        except (sqlite3.Error, OSError):
            erreur = "Impossible de lire les relevés ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_impot.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, g=g, annee=annee)

    def impot_retour(ancre=""):
        return redirect("/fin-annee/impot?annee=%d%s" % (annee_choisie(), ancre))

    def impot_action(fn):
        try: return True, fn()
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return False, None

    def impot_taux():
        """Taux de l'avis de taxation (cantonal et communal) : chaque champ rempli est enregistré ; un champ vide est laissé tel quel."""
        champs = (("ge_taux_benefice", request.form.get("taux_benefice", "")), ("ge_taux_capital", request.form.get("taux_capital", "")), ("ge_base", request.form.get("base", "")))
        source = request.form.get("source", ""); fait = 0
        for cle, v in champs:
            if not (v or "").strip(): continue
            ok, r = impot_action(lambda: imp.enregistrer(ensure(), annee_choisie(), cle, v.strip(), source))
            if not ok: return impot_retour("#reglages")
            if r != "ok": flash("Réglage refusé : " + REFUS_IMPOT.get(r, "demande invalide.") + " Rien n'a été enregistré pour ce champ."); return impot_retour("#reglages")
            fait += 1
        flash("Réglages enregistrés (%d)." % fait if fait else "Rien à enregistrer : remplir au moins un champ.")
        return impot_retour("#reglages")

    def impot_parametre():
        ok, r = impot_action(lambda: imp.enregistrer(ensure(), annee_choisie(), request.form.get("cle", ""), (request.form.get("valeur") or "").strip(), request.form.get("source", "")))
        if ok and r == "ok": flash("Réglage enregistré.")
        elif ok: flash("Réglage refusé : " + REFUS_IMPOT.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return impot_retour("#reglages")

    def impot_parametre_effacer():
        ok, r = impot_action(lambda: imp.effacer(ensure(), annee_choisie(), request.form.get("cle", "")))
        if ok: flash("Réglage effacé." if r else "Ce réglage n'existe plus.")
        return impot_retour("#reglages")

    def impot_correction():
        n = imp.centimes(request.form.get("montant", "")); sens = request.form.get("sens", "")
        if not n or sens not in ("ajout", "deduction"): flash("Correction refusée : " + REFUS_IMPOT["montant_invalide"] + " Choisir aussi si elle augmente ou diminue le bénéfice. Rien n'a été enregistré."); return impot_retour("#corrections")
        ok, r = impot_action(lambda: imp.ajouter_correction(ensure(), annee_choisie(), request.form.get("libelle", ""), n if sens == "ajout" else -n))
        if ok and r == "ok": flash("Correction ajoutée.")
        elif ok: flash("Correction refusée : " + REFUS_IMPOT.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return impot_retour("#corrections")

    def impot_correction_supprimer(correction_id):
        ok, r = impot_action(lambda: imp.supprimer_correction(ensure(), annee_choisie(), correction_id))
        if ok: flash("Correction supprimée." if r else "Cette correction n'existe plus.")
        return impot_retour("#corrections")

    def impot_acompte():
        n = imp.centimes(request.form.get("montant", ""))
        if not n: flash("Acompte refusé : " + REFUS_IMPOT["montant_invalide"] + " Rien n'a été enregistré."); return impot_retour("#acomptes")
        ok, r = impot_action(lambda: imp.ajouter_acompte(ensure(), annee_choisie(), request.form.get("date", ""), n, request.form.get("libelle", "")))
        if ok and r == "ok": flash("Acompte ajouté.")
        elif ok: flash("Acompte refusé : " + REFUS_IMPOT.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return impot_retour("#acomptes")

    def impot_acompte_supprimer(acompte_id):
        ok, r = impot_action(lambda: imp.supprimer_acompte(ensure(), annee_choisie(), acompte_id))
        if ok: flash("Acompte supprimé." if r else "Cet acompte n'existe plus.")
        return impot_retour("#acomptes")

    def impot_acompte_ecarter(action):
        def inner():
            try: mid = int(request.form.get("mouvement_id", ""))
            except ValueError: mid = 0
            ok, r = impot_action(lambda: imp.ecarter_acompte(ensure(), mid) if action == "exclure" else imp.reprendre_acompte(ensure(), mid))
            if ok and action == "exclure": flash("Ce paiement n'est plus compté dans les acomptes de cet exercice." if r else "Ce mouvement n'est pas classé en acompte d'impôt : rien n'a été modifié.")
            elif ok: flash("Ce paiement est de nouveau compté dans les acomptes de cet exercice." if r else "Ce paiement était déjà compté.")
            return impot_retour("#acomptes")
        inner.__name__ = "impot_acompte_" + action
        return inner

    # ---------------------------------------------------------------- lot F6 : trésorerie (prévision du compte UBS) et échéances fiscales du calendrier
    MOIS_FR = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")
    TYPES_FLUX = {"facture": "Facture à encaisser", "carnet": "Travail à facturer puis encaisser", "entree": "Encaissement saisi", "charge": "Paiement récurrent", "sortie": "Paiement saisi", "impot": "Impôt"}
    REFUS_TRESO = {"genre_invalide": "Choisir l'échéance.", "annee_invalide": "Exercice invalide (une année entre 2000 et 2100).", "date_invalide": "Date invalide.",
                   "montant_invalide": "Montant invalide : indiquer un montant en francs, par exemple 3200 (obligatoire pour un acompte et le 3e pilier).", "libelle_invalide": "La précision est trop longue (80 caractères au plus).",
                   "valeur_invalide": "Valeur invalide : un nombre entier dans la plage indiquée."}

    def tresorerie_ecran():
        erreur = ""; tr = courbe = None; noms = {}
        try: h = int(request.args.get("horizon", ""))
        except ValueError: h = None
        try:
            p = ensure(); tr = tres.construire(p, billing_db_path(), rules.local_today().isoformat(), h); journal.log(p, "tresorerie_ouverte", compteur=1)
            if tr["calculable"]:
                pr = tr["prevision"]
                for s in pr["normal"]["mois"]: y, mo = s["mois"].split("-"); noms[s["mois"]] = "%s %s" % (MOIS_FR[int(mo) - 1], y)
                courbe = tres_graphique.svg([(x["date"], x["solde"]) for x in tr["reel"]], pr["normal"]["jours"] + [(tr["fin"], pr["normal"]["solde_fin"])], pr["prudent"]["jours"] + [(tr["fin"], pr["prudent"]["solde_fin"])], tr["marge"], tr["fin"],
                                            "Courbe du solde du compte UBS : réel puis prévu, scénarios normal et prudent")
        except (sqlite3.Error, OSError):
            erreur = "Impossible de lire les relevés ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_tresorerie.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, tr=tr, courbe=courbe, mois_noms=noms, types_flux=TYPES_FLUX,
                               genres=tres.GENRES, reglages_def=tres.REGLAGES)

    def tresorerie_retour(ancre=""):
        return redirect("/fin-annee/tresorerie%s" % ancre)

    def tresorerie_reglages():
        fait = 0
        for cle in tres.REGLAGES:
            v = (request.form.get(cle) or "").strip()
            if not v: continue
            try: r = tres.regler(ensure(), cle, v)
            except (sqlite3.Error, OSError):
                flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return tresorerie_retour("#reglages")
            if r != "ok": flash("Réglage refusé (« %s ») : %s Rien n'a été enregistré pour ce champ." % (tres.REGLAGES[cle][0], REFUS_TRESO.get(r, "demande invalide."))); return tresorerie_retour("#reglages")
            fait += 1
        flash("Réglages enregistrés." if fait else "Rien à enregistrer.")
        return tresorerie_retour("#reglages")

    def tresorerie_echeance():
        genre = request.form.get("genre", ""); brut = (request.form.get("montant") or "").strip()
        montant = imp.centimes(brut) if brut else None
        if brut and not montant: flash("Échéance refusée : " + REFUS_TRESO["montant_invalide"] + " Rien n'a été enregistré."); return tresorerie_retour("#echeances")
        try: annee = int((request.form.get("annee") or "").strip())
        except ValueError: annee = 0
        sc = (request.form.get("sur_compte") or "").strip()
        try: r = tres.ajouter_echeance_fiscale(ensure(), genre, annee, (request.form.get("date") or "").strip(), montant, request.form.get("libelle", ""), None if sc == "" else sc == "1")
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return tresorerie_retour("#echeances")
        flash("Échéance ajoutée : elle figure dans le calendrier et, si elle part du compte UBS, dans la prévision." if r == "ok" else "Échéance refusée : " + REFUS_TRESO.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return tresorerie_retour("#echeances")

    def tresorerie_echeance_supprimer(ident):
        try: ok = tres.supprimer_echeance_fiscale(ensure(), ident)
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return tresorerie_retour("#echeances")
        flash("Échéance supprimée." if ok else "Cette échéance n'existe plus.")
        return tresorerie_retour("#echeances")

    # ---------------------------------------------------------------- lot F7 : « Et si ? » (simulateur : calcule sans toucher aux données réelles)
    REFUS_ETSI = {"fiche_inconnue": "Fiche inconnue.", "nom_invalide": "Donnez un nom au scénario (80 caractères au plus).", "annee_invalide": "Exercice invalide.",
                  "trop_de_scenarios": "Trop de scénarios gardés (%d au plus) : en supprimer un d'abord." % simu.MAX_SCENARIOS}

    def etsi_ecran():
        # Saisies privées : jamais dans l'adresse. Le calcul se fait par POST (corps de la requête, protégé comme les autres formulaires : cookie SameSite et refus des requêtes d'un autre site) ;
        # en GET, seuls l'exercice et la fiche à ouvrir sont lus, toute autre valeur de l'adresse est ignorée.
        post = request.method == "POST"; saisies = request.form if post else {}
        annee = annee_choisie(); fiche = (request.form if post else request.args).get("fiche", ""); erreur = ""; ctx = sim = None; scenarios = []
        try:
            p = ensure(); ctx = simu.contexte(p, billing_db_path(), annee, rules.local_today().isoformat()); journal.log(p, "simulation_ouverte", compteur=1)
            scenarios = simu.lister(p)
            if post and fiche in simu_fiches.CALCULS: sim = simu.simuler(fiche, saisies, ctx)
        except gl_moteur.ErreurComptable:
            erreur = "Contrôle bloquant : une écriture comptable n'est pas équilibrée. Les chiffres ne sont pas affichés. Rien n'a été modifié."
        except (sqlite3.Error, OSError):
            erreur = "Impossible de lire les relevés ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        except impot_donnees.ErreurDonnees:
            erreur = "Le fichier des données fiscales est absent ou incohérent : rien n'est calculé. Rien n'a été modifié."
        champs = {k: simu.champs(k, ctx) for k in simu_fiches.CHAMPS} if ctx else {}
        return render_template("fin_annee_et_si.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, ctx=ctx, annee=annee, fiche=fiche, sim=sim, champs=champs, fiches=simu_fiches.FICHES,
                               manquants=simu.donnees_manquantes(ctx, sim["resultat"] if sim else None) if ctx else [], utilisees=simu.donnees_utilisees(ctx) if ctx else None, scenarios=scenarios,
                               valeurs=saisies, phrase=simu_fiches.PHRASE)

    def etsi_enregistrer():
        fiche = request.form.get("fiche", ""); annee = annee_choisie()
        try: r = simu.enregistrer(ensure(), fiche, annee, request.form.get("nom", ""), request.form)
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return redirect("/fin-annee/et-si?annee=%d" % annee)
        flash("Scénario gardé : seules vos saisies sont enregistrées, jamais un résultat ; il n'a aucun effet sur vos chiffres réels." if r == "ok" else "Scénario refusé : " + REFUS_ETSI.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/et-si?annee=%d#scenarios" % annee)

    def etsi_supprimer(ident):
        try: ok = simu.supprimer(ensure(), ident)
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return redirect("/fin-annee/et-si")
        flash("Scénario supprimé (vos chiffres réels ne changent pas)." if ok else "Ce scénario n'existe plus.")
        return redirect("/fin-annee/et-si?annee=%d#scenarios" % annee_choisie())

    from app.fin_annee.comptabilite import plan as plan_mod
    plan_taille_max = plan_mod.TAILLE_MAX_CSV

    flask_app.jinja_env.filters["avert_import"] = releves.avertissement
    flask_app.jinja_env.filters["centimes"] = lambda n: None if n is None else "%s%d.%02d" % ("-" if n < 0 else "", abs(n) // 100, abs(n) % 100)
    flask_app.add_url_rule("/fin-annee/releves/importer", "fin_annee_importer", garde(importer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/releves/compte", "fin_annee_compte", garde(compte), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/releves/associer", "fin_annee_associer", garde(associer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/releves/associer/oublier", "fin_annee_associer_oublier", garde(associer_oublier), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/releves/<int:import_id>/supprimer", "fin_annee_supprimer", garde(supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/paiements", "fin_annee_paiements", garde(paiements_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/paiements/auto", "fin_annee_paiements_auto", garde(paiements_auto), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/paiements/confirmer", "fin_annee_paiements_confirmer", garde(paiements_confirmer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/paiements/lier", "fin_annee_paiements_lier", garde(paiements_lier), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/paiements/<int:lien_id>/annuler", "fin_annee_paiements_annuler", garde(paiements_annuler), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/comptes", "fin_annee_comptes", garde(comptes_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/comptes/classer", "fin_annee_comptes_classer", garde(comptes_classer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/comptes/valider", "fin_annee_comptes_valider", garde(comptes_valider), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/comptes/regle/accepter", "fin_annee_comptes_regle_accepter", garde(comptes_regle("accepter")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/comptes/regle/refuser", "fin_annee_comptes_regle_refuser", garde(comptes_regle("refuser")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/comptes/regle/<int:regle_id>/desactiver", "fin_annee_comptes_desactiver", garde(comptes_desactiver), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/comptes/plan/apercu", "fin_annee_comptes_plan_apercu", garde(comptes_plan_apercu), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/comptes/plan/importer", "fin_annee_comptes_plan_importer", garde(comptes_plan_importer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/comptes/plan/retirer", "fin_annee_comptes_plan_retirer", garde(comptes_plan_retirer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/comptes/seuil", "fin_annee_comptes_seuil", garde(comptes_seuil), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre", "fin_annee_grand_livre", garde(gl_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/grand-livre/export.xlsx", "fin_annee_grand_livre_export", garde(gl_export), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/grand-livre/ouverture", "fin_annee_gl_ouverture", garde(gl_ouverture), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/ouverture/effacer", "fin_annee_gl_ouverture_effacer", garde(gl_ouverture_effacer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/echeance", "fin_annee_gl_echeance", garde(gl_echeance), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/echeance/<int:echeance_id>/supprimer", "fin_annee_gl_echeance_supprimer", garde(gl_echeance_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/recurrence/ignorer", "fin_annee_gl_recurrence_ignorer", garde(gl_recurrence("ignorer")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/recurrence/reprendre", "fin_annee_gl_recurrence_reprendre", garde(gl_recurrence("reprendre")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/cout-horaire", "fin_annee_gl_cout", garde(gl_cout), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot", "fin_annee_impot", garde(impot_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/impot/taux", "fin_annee_impot_taux", garde(impot_taux), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/parametre", "fin_annee_impot_parametre", garde(impot_parametre), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/parametre/effacer", "fin_annee_impot_parametre_effacer", garde(impot_parametre_effacer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/correction", "fin_annee_impot_correction", garde(impot_correction), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/correction/<int:correction_id>/supprimer", "fin_annee_impot_correction_supprimer", garde(impot_correction_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/acompte", "fin_annee_impot_acompte", garde(impot_acompte), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/acompte/<int:acompte_id>/supprimer", "fin_annee_impot_acompte_supprimer", garde(impot_acompte_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/acompte/ecarter", "fin_annee_impot_acompte_ecarter", garde(impot_acompte_ecarter("exclure")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/acompte/reprendre", "fin_annee_impot_acompte_reprendre", garde(impot_acompte_ecarter("reprendre")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/tresorerie", "fin_annee_tresorerie", garde(tresorerie_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/tresorerie/reglages", "fin_annee_tresorerie_reglages", garde(tresorerie_reglages), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/tresorerie/echeance", "fin_annee_tresorerie_echeance", garde(tresorerie_echeance), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/tresorerie/echeance/<int:ident>/supprimer", "fin_annee_tresorerie_echeance_supprimer", garde(tresorerie_echeance_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/et-si", "fin_annee_et_si", garde(etsi_ecran), methods=["GET", "POST"])
    flask_app.add_url_rule("/fin-annee/et-si/enregistrer", "fin_annee_et_si_enregistrer", garde(etsi_enregistrer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/et-si/<int:ident>/supprimer", "fin_annee_et_si_supprimer", garde(etsi_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/sauvegarde.json", "fin_annee_sauvegarde", garde(sauvegarde_json), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/vue-ensemble", "fin_annee_ensemble", garde(ensemble_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/vue-ensemble/une-page.pdf", "fin_annee_ensemble_pdf", garde(ensemble_pdf_une_page), methods=["GET"])
    flask_app.add_url_rule("/fin-annee", "fin_annee_ecran", ecran, methods=["GET"])
    return ensure
