"""Écran « Fin d'année » (F0 : page d'accueil ; F1 : relevés UBS ; F2 : paiements et factures ; F3 : plan comptable et catégorisation ; F4 : grand livre prévisionnel). Branché par app.app.register(...) avec LA garde d'accès existante (login_required) : mêmes droits que le reste de
l'administration. Drapeau éteint : la route répond 404 comme si elle n'existait pas (même pour un visiteur non connecté) et rien n'est créé sur le disque."""
import sqlite3
from flask import Blueprint, abort, flash, redirect, render_template, request

from app import billing_rules as rules
from app.fin_annee import enabled, db_path, schema, journal
from app.fin_annee.importation import service as releves
from app.fin_annee.paiements import service as paiements
from app.fin_annee.comptabilite import service as compta, classement as classt, apprentissage as appr
from app.fin_annee.anterieur import service as ant, relecture as relec
from app.fin_annee.grandlivre import service as gl, export as gl_xlsx, moteur as gl_moteur
from app.fin_annee.impot import service as imp
from app.fin_annee.tresorerie import service as tres, graphique as tres_graphique
from app.fin_annee.simulateur import service as simu, fiches as simu_fiches, estimations as simu_est
from app.fin_annee.impot import donnees as impot_donnees
from app.fin_annee.importation.lecture import TAILLE_MAX
from app.fin_annee.importation.modele import ErreurFormat as ErreurFormatImport
from app.fin_annee import ensemble as vue, ensemble_pdf, sauvegarde
from app.fin_annee.categories import service as cats, calcul as cats_calcul
from app.fin_annee.encaissements import service as arb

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
                        association_active=releves.association_gardee(p) is not None, ordres=releves.ordres_entiers(p))
        except (sqlite3.Error, OSError):
            return dict(erreur="La base séparée de Fin d'année n'est pas disponible (fichier fin-annee.db). Rien d'autre n'est touché dans l'application.",
                        schema_version=0, imports=[], nb_mouvements=0, compte_fin=None, resultat=None, association_active=False, ordres=None)

    def page(resultat=None, analyse=None, choix=None, autres=None):
        """`analyse` (BILL-RC53) : titres des colonnes d'un CSV non reconnu (« Associer les colonnes ») ou lignes anonymisées ; jamais une valeur du fichier.
        BILL-RC54 : après un import réussi, les mouvements dont le tiers est déjà connu (règle apprise) sont classés aussitôt.
        BILL-RC56 : les factures des ordres groupés qui viennent d'être découpées passent aussitôt par le classement (compte appris, ou proposé) ; `autres` :
        résultats des fichiers suivants quand plusieurs relevés sont déposés d'un coup (le premier est `resultat`)."""
        tous = [r for r in [resultat] + list(autres or ()) if r is not None]
        classes_tiers, parties = 0, None
        ids = [i for r in tous for i in r.parties_ids]
        if ids:                                                               # d'abord les factures découpées (moteur complet), comptées à part
            try: parties = classt.classer_parties(ensure(), ids)
            except (sqlite3.Error, OSError, ErreurFormatImport): parties = None
        if any(r.statut == "importe" or (r.statut == "deja_importe" and r.completes.get("decoupes")) for r in tous):
            try: classes_tiers = compta.appliquer_tiers(ensure())
            except (sqlite3.Error, OSError, ErreurFormatImport): classes_tiers = 0
        bilan = None
        if len(tous) > 1:                                                     # plusieurs fichiers déposés d'un coup : un bilan, puis une ligne par fichier
            bilan = dict(fichiers=len(tous), importes=sum(r.statut == "importe" for r in tous), deja=sum(r.statut == "deja_importe" for r in tous),
                         rejetes=sum(r.statut == "rejete" for r in tous), nouveaux=sum(r.nb_nouveaux for r in tous),
                         **{k: sum(r.completes[k] + (r.groupes.get(k, 0) if r.statut == "importe" and k in r.groupes else 0) for r in tous) for k in ("decoupes", "parties", "signales")},
                         classes_entiers=sum(r.completes["classes_entiers"] for r in tous), rapproches=sum(r.completes["rapproches"] for r in tous))
        return render_template("fin_annee.html", version=version, env_label=env_label, active_tab="fin_annee", analyse=analyse, choix=choix or {}, classes_tiers=classes_tiers,
                               parties_classees=parties, resultats=tous if len(tous) > 1 else [], bilan=bilan, **contexte(resultat if len(tous) <= 1 else None))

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

    FICHIERS_MAX = 24                                 # BILL-RC56 : plusieurs relevés d'un coup (les 12 mois, en CSV et en PDF)

    def importer():
        fichiers = [f for f in request.files.getlist("releve") if f and f.filename]
        if not fichiers:
            flash("Choisir d'abord un fichier de relevé (export CSV ou relevé PDF de l'e-banking UBS)."); return redirect("/fin-annee")
        if len(fichiers) > FICHIERS_MAX:
            flash("Trop de fichiers d'un coup : %d au plus. Rien n'a été enregistré." % FICHIERS_MAX); return redirect("/fin-annee")
        confirme = request.form.get("compte_confirme") == "1"
        decouper_classes = request.form.get("decouper_classes") == "1"     # BILL-RC56 : découper aussi les ordres groupés classés à la main en entier
        resultats = []
        for f in fichiers:
            octets = f.read(TAILLE_MAX + 1)               # lu en mémoire par l'application ; au-delà de 500 Ko, Werkzeug garde le dépôt dans un fichier temporaire privé (0600) effacé à la fermeture de la requête : jamais conservé
            try:
                res = releves.importer(ensure(), octets, compte_confirme=confirme, decouper_classes=decouper_classes)
            except (sqlite3.Error, OSError):
                flash("Import impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été enregistré%s." % (" pour ce fichier ni les suivants" if resultats else ""))
                if not resultats: return redirect("/fin-annee")
                break
            res.nom_fichier = (f.filename or "")[-80:]
            resultats.append((res, octets))
        if len(resultats) == 1:
            res, octets = resultats[0]
            return page(res, analyse_si_besoin(res, octets))
        return page(resultats[0][0], None, None, [r for r, _ in resultats[1:]])

    def associer():
        """BILL-RC53 « Associer les colonnes » : la personne redonne le MÊME fichier (il n'est jamais gardé) et ses choix ; import, puis choix gardé pour le compte."""
        f = request.files.get("releve")
        choix = {k: request.form.get(k, "") for k in ("date", "libelle", "libelle2", "libelle3", "montant", "debit", "credit", "solde")}
        if not f or not f.filename:
            flash("Pour associer les colonnes, choisir de nouveau le même fichier (il n'est jamais gardé sur le serveur)."); return redirect("/fin-annee")
        octets = f.read(TAILLE_MAX + 1)
        try:
            res = releves.associer_et_importer(ensure(), octets, choix, request.form.get("empreinte", ""), compte_confirme=request.form.get("compte_confirme") == "1")
        except (sqlite3.Error, OSError):
            flash("Import impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été enregistré."); return redirect("/fin-annee")
        return page(res, analyse_si_besoin(res, octets), choix)

    def associer_oublier():
        try:
            ok = releves.oublier_association(ensure())
        except (sqlite3.Error, OSError):
            ok = None
        if ok is None: flash("Réglage impossible : la base séparée de Fin d'année n'est pas disponible.")
        else: flash("Les colonnes associées ont été oubliées : le prochain fichier de cette forme vous les redemandera." if ok else "Aucune association de colonnes n'était gardée.")
        return redirect("/fin-annee")

    def compte():
        txt = request.form.get("iban", "")
        try:
            ok = releves.configurer_iban(ensure(), txt)
        except (sqlite3.Error, OSError):
            ok = None
        if ok is None: flash("Réglage impossible : la base séparée de Fin d'année n'est pas disponible.")
        elif ok: flash("Compte attendu enregistré (seuls les 4 derniers caractères sont conservés pour l'affichage).")
        else: flash("Ce numéro n'est pas un IBAN suisse valide (21 caractères, par exemple CH93 0076 2011 6238 5295 7). Rien n'a été enregistré.")
        return redirect("/fin-annee")

    def supprimer(import_id):
        try:
            n = releves.supprimer(ensure(), import_id)
        except (sqlite3.Error, OSError):
            n = None
        if n is None: flash("Ce relevé n'existe plus : rien n'a été supprimé.")
        else: flash("Relevé supprimé avec ses %d mouvements. Le fichier d'origine n'était pas conservé." % n)
        return redirect("/fin-annee")

    # ---------------------------------------------------------------- lot F2 : paiements et factures (rapprochement)
    REFUS = {"mouvement_inconnu": "Ce paiement n'existe plus.", "facture_inconnue": "Cette facture n'existe plus ou n'est pas émise.",
             "montant_invalide": "Montant invalide : indiquer un montant positif, par exemple 1250.00 (ou laisser vide pour le maximum).",
             "deja_lie": "Ce paiement est déjà rapproché de cette facture : annuler d'abord ce rapprochement pour le modifier.",
             "rien_a_affecter": "Rien à rapprocher : ce paiement est déjà entièrement affecté, ou cette facture est déjà soldée.",
             "depasse_paiement": "Ce montant dépasse ce qu'il reste de ce paiement à affecter.", "depasse_facture": "Ce montant dépasse le solde encore dû sur cette facture.",
             # BILL-RAPPROCHER-HISTORIQUE
             "deja_historique": "Ce paiement est déjà relié à une facture historique : annuler d'abord ce rapprochement (section « Rapprochements enregistrés »).",
             "historique_inconnue": "Cette facture historique n'existe plus ou n'est plus validée.", "deja_reliee": "Cette facture historique est déjà reliée à un autre paiement.",
             "montant_different": "Le montant de ce paiement n'est pas exactement celui de la facture historique.", "date_posterieure": "La facture historique est datée après ce paiement."}

    def retour_paiements():
        """Après un geste lancé depuis le grand livre (alerte « semble déjà payée »), on y revient ; sinon l'écran Paiements."""
        if request.form.get("retour") == "grand-livre": return redirect("/fin-annee/grand-livre?annee=%d" % annee_choisie())
        return redirect("/fin-annee/paiements")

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
        return retour_paiements()

    def paiements_historique_confirmer():
        try: mid, hid = int(request.form.get("mouvement_id", "")), int(request.form.get("historique_id", ""))
        except ValueError:
            flash("Choisir d'abord la facture historique à rapprocher de ce paiement."); return redirect("/fin-annee/paiements")
        ok, r = paiements_action(lambda: paiements.confirmer_historique(ensure(), billing_db_path(), mid, hid))
        if ok and r == "ok": flash("Rapprochement confirmé avec la facture historique. « Annuler » dans « Rapprochements enregistrés » le défait.")
        elif ok: flash("Rapprochement refusé : " + REFUS.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/paiements")

    def paiements_historique_annuler(lien_id):
        ok, r = paiements_action(lambda: paiements.annuler_historique(ensure(), lien_id))
        if ok and r: flash("Rapprochement annulé. Le paiement redevient à rapprocher ; cette facture historique ne lui sera plus proposée.")
        elif ok: flash("Ce rapprochement n'existe plus ou est déjà annulé : rien n'a été modifié.")
        return redirect("/fin-annee/paiements")

    def paiements_annuler(lien_id):
        ok, r = paiements_action(lambda: paiements.annuler(ensure(), lien_id))
        if ok and r: flash("Rapprochement annulé. Le paiement et la facture redeviennent à rapprocher ; cette association ne sera plus proposée toute seule.")
        elif ok: flash("Ce rapprochement n'existe plus ou est déjà annulé : rien n'a été modifié.")
        return redirect("/fin-annee/paiements")

    # ---------------------------------------------------------------- lot F3 : plan comptable et catégorisation
    REFUS_COMPTE = {"mouvement_inconnu": "Ce mouvement n'existe plus.", "compte_inconnu": "Ce compte n'existe pas dans le plan.",
                    "compte_non_utilise": "Ce compte est marqué « non utilisé » dans le plan comptable : choisir un autre compte.", "sans_proposition": "Aucune proposition pour ce mouvement : choisir un compte.",
                    "compte_banque_refuse": "Le compte UBS ne peut pas être choisi : c'est lui qui reçoit ou paie le mouvement. Choisir le compte de la charge, du produit ou de la dette concernée.",
                    "encaissement_en_produit": "Un paiement de client se classe en « Débiteurs » (1100), jamais en honoraires : la facture compte déjà le produit, le compter encore ici le doublerait. Choisir 1100.",
                    "mouvement_ventile": "Ce mouvement est découpé en parties (ordre groupé ou ventilation) : ce sont ses parties qui se classent."}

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
        # BILL-RC54 : case « aussi les suivantes (même tiers) » cochée d'office dans l'écran : la règle du tiers est apprise et appliquée sans autre clic
        apprendre = request.form.get("suivantes") == "1"
        ok, r = comptes_action(lambda: compta.valider(ensure(), mid, (request.form.get("compte") or "").strip() or None, apprendre=apprendre))
        if ok and r == "ok": flash("Classement enregistré (confirmé par vous)." + (" Les mouvements du même tiers suivent ce choix (règle apprise, modifiable dans « Tiers et règles »)." if apprendre else ""))
        elif ok: flash("Classement refusé : " + REFUS_COMPTE.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/comptes")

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
            return redirect("/fin-annee/comptes")
        inner.__name__ = "comptes_regle_" + action
        return inner

    def comptes_desactiver(regle_id):
        ok, r = comptes_action(lambda: compta.desactiver_regle(ensure(), regle_id))
        if ok: flash("Règle désactivée." if r else "Cette règle n'existe plus ou est déjà désactivée.")
        return redirect("/fin-annee/comptes")

    def comptes_plan_apercu():
        """Étape 1 : lit le CSV de la fiduciaire et montre « voici ce que j'ai compris », sans rien écrire. Le fichier n'est pas conservé : la confirmation reçoit une copie propre dans le formulaire."""
        f = request.files.get("plan")
        if not f or not f.filename:
            flash("Choisir d'abord le fichier CSV du plan comptable de la fiduciaire."); return redirect("/fin-annee/comptes")
        octets = f.read(plan_taille_max + 1)
        ok, r = comptes_action(lambda: compta.apercu_plan(ensure(), octets))
        if not ok: return redirect("/fin-annee/comptes")
        return render_template("fin_annee_comptes_apercu.html", version=version, env_label=env_label, active_tab="fin_annee", r=r, nom=(f.filename or "")[:80],
                               donnees=plan_mod.vers_formulaire(r["analyse"]["normalise"]) if r["ok"] else "", taille_max=plan_taille_max)

    def comptes_plan_importer():
        """Étape 2 : applique ce que l'aperçu a montré (le CSV propre revient du formulaire et est relu entièrement avant toute écriture)."""
        octets = plan_mod.depuis_formulaire(request.form.get("donnees", ""))
        if not octets:
            flash("Plan non importé : %s" % ("passez d'abord par « Voir ce que j'ai compris » après avoir choisi le fichier." if request.files.get("plan") else compta.message_plan("formulaire_invalide"))); return redirect("/fin-annee/comptes")
        ok, r = comptes_action(lambda: compta.importer_plan(ensure(), octets, request.form.get("empreinte", "")))
        if ok and r["ok"]: flash("Plan de la fiduciaire importé : %d comptes lus, %d reliés au plan de départ, %d ajouté%s. Le fichier n'est pas conservé." % (r["nb"], r["relies"], r["ajoutes"], "s" if r["ajoutes"] > 1 else ""))
        elif ok: flash("Plan refusé : %s Rien n'a été enregistré." % r["texte"])
        return redirect("/fin-annee/comptes")

    def comptes_plan_retirer():
        ok, n = comptes_action(lambda: compta.retirer_plan_fiduciaire(ensure()))
        if ok and n is None: flash("Impossible : un compte venant de la fiduciaire sert déjà à classer des mouvements ou dans une règle.")
        elif ok: flash("Plan de la fiduciaire retiré (%d compte%s ajouté%s supprimé%s)." % (n, "s" if n > 1 else "", "s" if n > 1 else "", "s" if n > 1 else ""))
        return redirect("/fin-annee/comptes")

    def comptes_seuil():
        m = paiements.parse_montant(request.form.get("seuil", ""))
        if m is None: flash("Seuil invalide : indiquer un montant positif en francs, par exemple 3000. Rien n'a été enregistré.")
        else:
            ok, r = comptes_action(lambda: compta.regler_seuil(ensure(), m))
            if ok: flash("Seuil enregistré : un paiement de charge de %s CHF ou plus sera toujours proposé à valider." % ("%d.%02d" % (m // 100, m % 100)))
        return redirect("/fin-annee/comptes")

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

    def comparaison_gl(p, g, annee):
        """BILL-RC54 : colonnes N-1 et N-2 (documents de la fiduciaire déposés) à côté du chiffre prévu au 31.12 de l'année affichée ; charges en négatif comme le compte de résultat."""
        cmp = ant.comparaison(p, annee)
        if not cmp: return []
        actuel = {}
        for grp in g["etats"]["resultat"]["groupes"]:
            for l in grp["lignes"]: actuel[l["numero"]] = l["total"]
        if g["etats"]["bilan"].get("affiche"):
            for cote in ("actif", "passif"):
                for l in g["etats"]["bilan"][cote]: actuel[l["numero"]] = l["total"]
        out = []
        for n in sorted(cmp):
            charge = n[0] in "45678" and (g["plan_rows"].get(n) or {}).get("nature") in ("charge", "mixte")
            sg = -1 if charge else 1
            out.append(dict(numero=n, libelle=g["plan"].get(n, ""), actuel=actuel.get(n), n1=None if cmp[n].get(annee - 1) is None else sg * cmp[n][annee - 1],
                            n2=None if cmp[n].get(annee - 2) is None else sg * cmp[n][annee - 2]))
        return out

    def gl_ecran():
        annee = annee_choisie(); g = None; cmp = []
        try:
            p, g = gl_donnees(annee); journal.log(p, "grandlivre_ouvert", compteur=len(g["ecritures"])); erreur = ""
            cmp = comparaison_gl(p, g, annee)
        except gl_moteur.ErreurComptable:
            erreur = "Contrôle bloquant : une écriture comptable n'est pas équilibrée. Les chiffres ne sont pas affichés. Rien n'a été modifié."
        except (sqlite3.Error, OSError):
            erreur = "Impossible de lire les relevés ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_grand_livre.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, g=g, annee=annee, comparaison=cmp)

    def gl_action(fn):
        try: return True, fn()
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return False, None

    def gl_retour():
        return redirect("/fin-annee/grand-livre?annee=%d" % annee_choisie())

    # BILL-RAPPROCHER-HISTORIQUE : constats du propriétaire (mémorisés par exercice, annulables) et « ce n'est pas elle »
    def gl_avis():
        genre = request.form.get("genre", "")
        ok, r = gl_action(lambda: gl.poser_avis(ensure(), genre, annee_choisie(), request.form.get("valeur", "oui")))
        if ok and r == "ok":
            flash({"releves_debut_normal": "C'est noté : pas de mouvements avant le premier relevé. L'alerte devient une ligne « OK » (bouton « Annuler » sur cette ligne).",
                   "seuil_tva_volontaire": "C'est noté : rester sous le seuil de TVA est volontaire. Une ligne d'information montre la marge ; nouvelle alerte si elle passe sous 5 % du seuil ou au seuil."}[genre])
        elif ok: flash("Rien n'a été enregistré : demande invalide.")
        return gl_retour()

    def gl_avis_retirer():
        ok, r = gl_action(lambda: gl.retirer_avis(ensure(), request.form.get("genre", ""), annee_choisie()))
        if ok: flash("Annulé : l'alerte d'origine revient." if r else "Rien à annuler.")
        return gl_retour()

    def gl_pas_ce_paiement():
        try: fid, mid = int(request.form.get("facture_id", "")), int(request.form.get("mouvement_id", ""))
        except ValueError:
            flash("Demande invalide : rien n'a été enregistré."); return gl_retour()
        ok, r = gl_action(lambda: paiements.pas_ce_paiement(ensure(), billing_db_path(), fid, mid))
        if ok and r == "ok": flash("C'est noté : ce paiement ne règle pas cette facture. Elle est comptée à encaisser (bouton « Annuler » sur sa ligne).")
        elif ok: flash("Rien n'a été enregistré : " + REFUS.get(r, "demande invalide."))
        return gl_retour()

    def gl_pas_ce_paiement_annuler():
        try: fid, mid = int(request.form.get("facture_id", "")), int(request.form.get("mouvement_id", ""))
        except ValueError:
            flash("Demande invalide : rien n'a été modifié."); return gl_retour()
        ok, r = gl_action(lambda: paiements.reprendre_ce_paiement(ensure(), fid, mid))
        if ok: flash("Annulé : l'application peut de nouveau supposer que ce paiement règle cette facture." if r else "Rien à annuler.")
        return gl_retour()

    # BILL-ALERTES-QUITTANCER : « Vu, ne plus afficher » sur une alerte « À regarder » (pour cet exercice et cette situation) ; « Réafficher » (rien n'est effacé)
    def gl_vu():
        try: ok, r = gl_action(lambda: gl.marquer_vue(ensure(), billing_db_path(), annee_choisie(), rules.local_today().isoformat(),
                                                      request.form.get("cle", ""), request.form.get("empreinte", "")))
        except gl_moteur.ErreurComptable:
            flash("Contrôle bloquant : une écriture comptable n'est pas équilibrée. Rien n'a été enregistré."); return gl_retour()
        if ok: flash({"ok": "C'est noté : cette alerte n'est plus affichée pour l'exercice %d. Elle revient d'elle-même si la situation change ; "
                            "« Alertes quittancées », sous la liste, permet de la réafficher." % annee_choisie(),
                      "deja_vue": "Cette alerte était déjà marquée comme vue.",
                      "introuvable": "Cette alerte n'est plus dans la liste : rien n'a été enregistré.",
                      "situation_changee": "La situation a changé depuis l'affichage de la page : rien n'a été enregistré. Relisez l'alerte à jour avant de la marquer comme vue."
                      }.get(r, "Rien n'a été enregistré : demande invalide."))
        return gl_retour()

    def gl_vu_reafficher():
        ok, r = gl_action(lambda: gl.reafficher_vue(ensure(), annee_choisie(), request.form.get("cle", "")))
        if ok: flash("L'alerte est de nouveau dans la liste « À regarder »." if r else "Rien à réafficher.")
        return gl_retour()

    def gl_ouverture():
        m = signe(request.form.get("montant", ""))
        if m is None: flash("Solde refusé : " + REFUS_GL["montant_invalide"] + " Rien n'a été enregistré."); return gl_retour()
        ok, r = gl_action(lambda: gl.enregistrer_ouverture(ensure(), annee_choisie(), (request.form.get("compte") or "").strip(), m))
        if ok and r == "ok": flash("Solde d'ouverture enregistré." if m else "Solde d'ouverture effacé.")
        elif ok: flash("Solde refusé : " + REFUS_GL.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return gl_retour()

    def gl_ouverture_effacer():
        ok, r = gl_action(lambda: gl.effacer_ouverture(ensure(), annee_choisie(), (request.form.get("compte") or "").strip()))
        if ok: flash("Solde d'ouverture effacé." if r else "Ce solde n'existe plus.")
        return gl_retour()

    def gl_echeance():
        m = paiements.parse_montant(request.form.get("montant", ""))
        if m is None: flash("Échéance refusée : indiquer un montant positif, par exemple 1800. Rien n'a été enregistré."); return gl_retour()
        ok, r = gl_action(lambda: gl.ajouter_echeance(ensure(), request.form.get("libelle", ""), (request.form.get("compte") or "").strip(), request.form.get("sens", ""), m, request.form.get("premiere", ""),
                                                      request.form.get("periodicite", ""), (request.form.get("derniere") or "").strip() or None))
        if ok and r == "ok": flash("Échéance ajoutée : elle sera comptée comme prévue dès la fin des relevés importés.")
        elif ok: flash("Échéance refusée : " + REFUS_GL.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return gl_retour()

    def gl_echeance_supprimer(echeance_id):
        ok, r = gl_action(lambda: gl.supprimer_echeance(ensure(), echeance_id))
        if ok: flash("Échéance supprimée." if r else "Cette échéance n'existe plus.")
        return gl_retour()

    def gl_recurrence(action):
        def inner():
            cle, compte = request.form.get("cle", ""), request.form.get("compte", "")
            fn = gl.ignorer_recurrence if action == "ignorer" else gl.reprendre_recurrence
            ok, r = gl_action(lambda: fn(ensure(), cle, compte))
            if ok: flash("Cette récurrence n'est plus projetée." if action == "ignorer" else "Cette récurrence est de nouveau projetée.")
            return gl_retour()
        inner.__name__ = "gl_recurrence_" + action
        return inner

    def gl_cout():
        m = paiements.parse_montant(request.form.get("cout", "")) if (request.form.get("cout") or "").strip() not in ("0", "") else 0
        if m is None: flash("Coût refusé : indiquer un montant par heure, par exemple 85 (ou 0). Rien n'a été enregistré."); return gl_retour()
        ok, r = gl_action(lambda: gl.regler_cout_horaire(ensure(), m))
        if ok: flash("Coût horaire de revient enregistré.")
        return gl_retour()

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
        annee = annee_choisie(); g = None; erreur = ""; proposition = None
        try:
            p, g = gl_donnees(annee); journal.log(p, "impot_ouvert", compteur=1)
            proposition = imp.an_dernier(p, annee)                       # BILLING-IMPOT-TAUX : estimation d'après l'an dernier, PROPOSÉE (jamais appliquée d'office)
        except gl_moteur.ErreurComptable:
            erreur = "Contrôle bloquant : une écriture comptable n'est pas équilibrée. Les chiffres ne sont pas affichés. Rien n'a été modifié."
        except (sqlite3.Error, OSError):
            erreur = "Impossible de lire les relevés ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        projection = None
        if not erreur and proposition and proposition["ok"] and g["impot"].get("calcul"):
            projection = imp.projeter(g["impot"]["calcul"], proposition["taux"])      # ce que donnerait l'estimation (affiché, rien n'est enregistré)
        communes = impot_donnees.communes(g["impot"]["donnees"]) if g and g["impot"].get("donnees") else []
        return render_template("fin_annee_impot.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, g=g, annee=annee, proposition=proposition,
                               projection=projection, communes=communes, plages=imp.PLAGES)

    def impot_retour():
        return redirect("/fin-annee/impot?annee=%d" % annee_choisie())

    def impot_action(fn):
        try: return True, fn()
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return False, None

    def impot_taux():
        """Taux de l'avis de taxation (cantonal et communal) : chaque champ rempli est enregistré ; un champ vide est laissé tel quel. BILLING-IMPOT-TAUX : un taux peut aussi venir
        de DEUX montants lus sur l'avis (impôt et bénéfice imposable, impôt et capital imposable) : le programme fait la division. Un taux hors de la plage habituelle est gardé,
        avec un avertissement (jamais un refus). Des taux saisis remplacent une « estimation d'après l'an dernier » choisie : l'avis prévaut."""
        f = request.form
        def taux_de(champ, impot, base_m, par):
            v = (f.get(champ) or "").strip()
            if v: return v, ""
            i, b = (f.get(impot) or "").strip(), (f.get(base_m) or "").strip()
            if not i and not b: return "", ""
            t = imp.taux_depuis_montants(i, b, par)
            return (t, "") if t is not None else ("", "Les deux montants de l'avis sont nécessaires (en francs, par exemple 3480 et 40000).")
        tb, eb = taux_de("taux_benefice", "avis_impot_benefice", "avis_benefice_imposable", 100)
        tc, ec = taux_de("taux_capital", "avis_impot_capital", "avis_capital_imposable", 1000)
        if eb or ec: flash("Réglage refusé : " + (eb or ec) + " Rien n'a été enregistré."); return impot_retour()
        champs = [("ge_taux_benefice", tb), ("ge_taux_capital", tc)]
        if tb or tc: champs.append(("ge_base", f.get("base", "")))
        source = f.get("source", ""); fait = 0; notes = []
        for cle, v in champs:
            if not (v or "").strip(): continue
            ok, r = impot_action(lambda: imp.enregistrer(ensure(), annee_choisie(), cle, v.strip(), source))
            if not ok: return impot_retour()
            if r != "ok": flash("Réglage refusé : " + REFUS_IMPOT.get(r, "demande invalide.") + " Rien n'a été enregistré pour ce champ."); return impot_retour()
            fait += 1; notes.append(imp.plausibilite(cle, v.strip().replace(",", ".").replace("%", "").replace("‰", "")))
        if tb or tc: impot_action(lambda: imp.annuler_estimation(ensure()))
        msg = ("Taux enregistrés : %s. Ils remplacent le barème officiel et toute estimation." % " ; ".join(x for x in (
            ("bénéfice %s %%" % tb.replace(".", ",")) if tb else "", ("capital %s ‰" % tc.replace(".", ",")) if tc else "") if x)) if (tb or tc) else "Rien à enregistrer : remplir au moins un taux, ou les deux montants de l'avis."
        flash(" ".join([msg] + [n for n in notes if n]))
        return impot_retour()

    def impot_taux_effacer():
        ok, n = impot_action(lambda: imp.effacer_taux(ensure(), annee_choisie()))
        if ok: flash("Taux de l'avis effacés pour cet exercice : le calcul revient au barème officiel (ou aux taux d'une année précédente, s'il y en a)." if n else "Aucun taux saisi pour cet exercice : rien n'a été effacé.")
        return impot_retour()

    def impot_commune():
        ok, r = impot_action(lambda: imp.choisir_commune(ensure(), request.form.get("commune", "")))
        if ok: flash("Commune enregistrée : %s. Le barème de cette commune est utilisé quand aucun taux de l'avis n'est saisi." % request.form.get("commune", "") if r == "ok" else "Commune refusée : choisir une commune de la liste. Rien n'a été modifié.")
        return impot_retour()

    def impot_estimation_utiliser():
        ok, r = impot_action(lambda: imp.utiliser_estimation(ensure(), annee_choisie()))
        if ok: flash("Estimation d'après l'an dernier utilisée pour cet exercice (à confirmer par la fiduciaire). Bouton « Ne plus utiliser l'estimation » pour revenir en arrière." if r == "ok"
                     else "Estimation impossible : " + imp.MOTIFS_AN_DERNIER.get(r, "données de l'an dernier manquantes.") + " Rien n'a été modifié.")
        return impot_retour()

    def impot_estimation_annuler():
        ok, r = impot_action(lambda: imp.annuler_estimation(ensure()))
        if ok: flash("L'estimation d'après l'an dernier n'est plus utilisée." if r else "Aucune estimation n'était utilisée : rien n'a été modifié.")
        return impot_retour()

    def impot_parametre():
        ok, r = impot_action(lambda: imp.enregistrer(ensure(), annee_choisie(), request.form.get("cle", ""), (request.form.get("valeur") or "").strip(), request.form.get("source", "")))
        if ok and r == "ok": flash("Réglage enregistré.")
        elif ok: flash("Réglage refusé : " + REFUS_IMPOT.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return impot_retour()

    def impot_parametre_effacer():
        ok, r = impot_action(lambda: imp.effacer(ensure(), annee_choisie(), request.form.get("cle", "")))
        if ok: flash("Réglage effacé." if r else "Ce réglage n'existe plus.")
        return impot_retour()

    def impot_correction():
        n = imp.centimes(request.form.get("montant", "")); sens = request.form.get("sens", "")
        if not n or sens not in ("ajout", "deduction"): flash("Correction refusée : " + REFUS_IMPOT["montant_invalide"] + " Choisir aussi si elle augmente ou diminue le bénéfice. Rien n'a été enregistré."); return impot_retour()
        ok, r = impot_action(lambda: imp.ajouter_correction(ensure(), annee_choisie(), request.form.get("libelle", ""), n if sens == "ajout" else -n))
        if ok and r == "ok": flash("Correction ajoutée.")
        elif ok: flash("Correction refusée : " + REFUS_IMPOT.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return impot_retour()

    def impot_correction_supprimer(correction_id):
        ok, r = impot_action(lambda: imp.supprimer_correction(ensure(), annee_choisie(), correction_id))
        if ok: flash("Correction supprimée." if r else "Cette correction n'existe plus.")
        return impot_retour()

    def impot_acompte():
        n = imp.centimes(request.form.get("montant", ""))
        if not n: flash("Acompte refusé : " + REFUS_IMPOT["montant_invalide"] + " Rien n'a été enregistré."); return impot_retour()
        ok, r = impot_action(lambda: imp.ajouter_acompte(ensure(), annee_choisie(), request.form.get("date", ""), n, request.form.get("libelle", "")))
        if ok and r == "ok": flash("Acompte ajouté.")
        elif ok: flash("Acompte refusé : " + REFUS_IMPOT.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return impot_retour()

    def impot_acompte_supprimer(acompte_id):
        ok, r = impot_action(lambda: imp.supprimer_acompte(ensure(), annee_choisie(), acompte_id))
        if ok: flash("Acompte supprimé." if r else "Cet acompte n'existe plus.")
        return impot_retour()

    def impot_acompte_ecarter(action):
        def inner():
            try: mid = int(request.form.get("mouvement_id", ""))
            except ValueError: mid = 0
            ok, r = impot_action(lambda: imp.ecarter_acompte(ensure(), mid) if action == "exclure" else imp.reprendre_acompte(ensure(), mid))
            if ok and action == "exclure": flash("Ce paiement n'est plus compté dans les acomptes de cet exercice." if r else "Ce mouvement n'est pas classé en acompte d'impôt : rien n'a été modifié.")
            elif ok: flash("Ce paiement est de nouveau compté dans les acomptes de cet exercice." if r else "Ce paiement était déjà compté.")
            return impot_retour()
        inner.__name__ = "impot_acompte_" + action
        return inner

    # ---------------------------------------------------------------- lot F6 : trésorerie (prévision du compte UBS) et échéances fiscales du calendrier
    MOIS_FR = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")
    TYPES_FLUX = {"facture": "Facture à encaisser", "carnet": "Travail à facturer puis encaisser", "entree": "Encaissement saisi", "charge": "Paiement récurrent", "sortie": "Paiement saisi", "impot": "Impôt"}
    REFUS_TRESO = {"genre_invalide": "Choisir l'échéance.", "annee_invalide": "Exercice invalide (une année entre 2000 et 2100).", "date_invalide": "Date invalide.",
                   "montant_invalide": "Montant invalide : indiquer un montant en francs, par exemple 3200 (obligatoire pour un acompte et le 3e pilier).", "libelle_invalide": "La précision est trop longue (80 caractères au plus).",
                   "valeur_invalide": "Valeur invalide : un nombre entier dans la plage indiquée."}

    def categories_ecran():
        """BILL-CATEGORIES-COULEUR : principales catégories de revenus et de dépenses par année, semestre ou mois (lecture seule, réel seulement)."""
        erreur = ""; e = None
        genre = request.args.get("genre", "annee"); cle = request.args.get("p", ""); voir = request.args.get("voir") or None
        try:
            p = ensure(); e = cats.ecran(p, billing_db_path(), genre, cle, rules.local_today().isoformat(), voir=voir)
            journal.log(p, "categories_ouvert", compteur=e["nb_lignes"])
        except gl_moteur.ErreurComptable:
            erreur = "Contrôle bloquant : une écriture comptable n'est pas équilibrée. Les chiffres ne sont pas affichés. Rien n'a été modifié."
        except (sqlite3.Error, OSError):
            erreur = "Impossible de lire les relevés ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_categories.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, e=e,
                               genres=(("annee", "Année"), ("semestre", "Semestre"), ("mois", "Mois")), periode_de=cats_calcul.periode_de)

    # ---------------------------------------------------------------- BILL-REVENUS-ENCAISSEMENT : factures pas encore encaissées, arbitrées pour la projection du bénéfice
    def arbitrage_ecran():
        erreur = ""; e = None; annee = annee_choisie()
        try:
            p = ensure(); e = arb.ecran(p, billing_db_path(), annee, rules.local_today().isoformat())
            journal.log(p, "arbitrage_ouvert", compteur=len(e["liste"]))
        except gl_moteur.ErreurComptable:
            erreur = "Contrôle bloquant : une écriture comptable n'est pas équilibrée. Les chiffres ne sont pas affichés. Rien n'a été modifié."
        except (sqlite3.Error, OSError):
            erreur = "Impossible de lire les relevés ou les factures : la base séparée de Fin d'année ou la base de facturation n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_arbitrage.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, e=e, annee=annee)

    def arbitrage_retour(facture_id=None):          # BILL-RC55-HAUT (règle du propriétaire, 01/12) : après un clic, retour EN HAUT avec le message, jamais d'ancre
        return redirect("/fin-annee/factures-a-arbitrer?annee=%d" % annee_choisie())

    def _facture_id():
        try: return int(request.form.get("facture_id", ""))
        except ValueError: return 0

    def arbitrage_choisir():
        fid = _facture_id(); champ = request.form.get("champ", "")
        ok, r = gl_action(lambda: arb.choisir(ensure(), billing_db_path(), fid, champ, request.form.get("valeur", "")))
        if ok: flash({"ok": "C'est noté. La facture n'est pas modifiée : seule la projection du bénéfice tient compte de votre choix.",
                      "deja": "C'était déjà votre choix : rien n'a changé.",
                      "facture_inconnue": "Cette facture n'existe plus (ou n'est pas émise) : rien n'a été enregistré."}.get(r, "Rien n'a été enregistré : demande invalide."))
        return arbitrage_retour(fid)

    def arbitrage_remettre():
        fid = _facture_id()
        ok, r = gl_action(lambda: arb.remettre(ensure(), fid))
        if ok: flash("Remis comme avant : cette facture suit de nouveau le réglage par défaut (pas encore payée, pas comptée)." if r else "Rien à remettre : aucun choix n'était posé.")
        return arbitrage_retour(fid)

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

    def tresorerie_retour():
        return redirect("/fin-annee/tresorerie")

    def tresorerie_reglages():
        fait = 0
        for cle in tres.REGLAGES:
            v = (request.form.get(cle) or "").strip()
            if not v: continue
            try: r = tres.regler(ensure(), cle, v)
            except (sqlite3.Error, OSError):
                flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return tresorerie_retour()
            if r != "ok": flash("Réglage refusé (« %s ») : %s Rien n'a été enregistré pour ce champ." % (tres.REGLAGES[cle][0], REFUS_TRESO.get(r, "demande invalide."))); return tresorerie_retour()
            fait += 1
        flash("Réglages enregistrés." if fait else "Rien à enregistrer.")
        return tresorerie_retour()

    def tresorerie_echeance():
        genre = request.form.get("genre", ""); brut = (request.form.get("montant") or "").strip()
        montant = imp.centimes(brut) if brut else None
        if brut and not montant: flash("Échéance refusée : " + REFUS_TRESO["montant_invalide"] + " Rien n'a été enregistré."); return tresorerie_retour()
        try: annee = int((request.form.get("annee") or "").strip())
        except ValueError: annee = 0
        sc = (request.form.get("sur_compte") or "").strip()
        try: r = tres.ajouter_echeance_fiscale(ensure(), genre, annee, (request.form.get("date") or "").strip(), montant, request.form.get("libelle", ""), None if sc == "" else sc == "1")
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return tresorerie_retour()
        flash("Échéance ajoutée : elle figure dans le calendrier et, si elle part du compte UBS, dans la prévision." if r == "ok" else "Échéance refusée : " + REFUS_TRESO.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return tresorerie_retour()

    def tresorerie_echeance_supprimer(ident):
        try: ok = tres.supprimer_echeance_fiscale(ensure(), ident)
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return tresorerie_retour()
        flash("Échéance supprimée." if ok else "Cette échéance n'existe plus.")
        return tresorerie_retour()

    # ---------------------------------------------------------------- lot F7 : « Et si ? » (simulateur : calcule sans toucher aux données réelles)
    REFUS_ETSI = {"fiche_inconnue": "Fiche inconnue.", "nom_invalide": "Donnez un nom au scénario (80 caractères au plus).", "annee_invalide": "Exercice invalide.",
                  "trop_de_scenarios": "Trop de scénarios gardés (%d au plus) : en supprimer un d'abord." % simu.MAX_SCENARIOS}

    def etsi_ecran(message="", remplace=None):
        # Saisies privées : jamais dans l'adresse. Le calcul se fait par POST (corps de la requête, protégé comme les autres formulaires : cookie SameSite et refus des requêtes d'un autre site) ;
        # en GET, seuls l'exercice et la fiche à ouvrir sont lus, toute autre valeur de l'adresse est ignorée.
        # BILL-SIMU-PREREMPLI : à l'ouverture, chaque champ porte la valeur PROPOSÉE (estimation dérivée des documents ou du fichier de données) ; après un calcul, le champ
        # garde ce que la personne a envoyé (sa saisie passe toujours avant). Un bouton d'aide (« Salaire de l'an dernier… ») envoie aide_<champ> : il remplace ce champ.
        post = request.method == "POST"; saisies = request.form.to_dict() if post else {}
        for k in [x for x in saisies if x.startswith("aide_")]:
            v = saisies.pop(k)
            if k[5:] in ("montant",): saisies[k[5:]] = v
        saisies.update(remplace or {})
        annee = annee_choisie(); fiche = (request.form if post else request.args).get("fiche", ""); erreur = ""; ctx = sim = None; scenarios = []; pre = None
        try:
            p = ensure(); ctx = simu.contexte(p, billing_db_path(), annee, rules.local_today().isoformat()); journal.log(p, "simulation_ouverte", compteur=1)
            scenarios = simu.lister(p); pre = simu_est.construire(p, ctx)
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
                               valeurs=saisies, phrase=simu_fiches.PHRASE, pre=pre, poste=post, message=message)

    def etsi_mon_taux():
        """« Garder ce taux pour les trois fiches » (bouton du formulaire d'une fiche) : garde le taux marginal saisi, puis recalcule la fiche avec les mêmes saisies."""
        try: r = simu_est.garder_taux(ensure(), request.form.get("taux_marginal", ""))
        except (sqlite3.Error, OSError): return etsi_ecran("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié.")
        return etsi_ecran({"ok": "Taux gardé : il est proposé dans les trois fiches (rachat de caisse de pension, 3e pilier A, salaire ou dividende). « Oublier mon taux » revient à l'estimation générale.",
                           "taux_vide": "Indiquez d'abord votre taux marginal, puis « Garder ce taux ». Rien n'a été enregistré.",
                           "taux_invalide": "Taux invalide : un pourcentage entre 0 et 100, par exemple 31,5. Rien n'a été enregistré."}[r])

    def etsi_oublier_taux():
        try: ok = simu_est.oublier_taux(ensure())
        except (sqlite3.Error, OSError): return etsi_ecran("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié.")
        remplace = {}
        try:
            v = simu.lire_donnees()["parametres"].get("prive.taux_marginal_estimation", {}).get("valeur")
            if v is not None and request.form.get("taux_marginal") is not None: remplace["taux_marginal"] = simu_est.texte_taux(v)
        except impot_donnees.ErreurDonnees: pass
        return etsi_ecran("Taux oublié : l'estimation générale est de nouveau proposée (à remplacer par la ligne de votre avis de taxation)." if ok else "Aucun taux n'était gardé.", remplace)

    def etsi_enregistrer():
        fiche = request.form.get("fiche", ""); annee = annee_choisie()
        try: r = simu.enregistrer(ensure(), fiche, annee, request.form.get("nom", ""), request.form)
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return redirect("/fin-annee/et-si?annee=%d" % annee)
        flash("Scénario gardé : seules vos saisies sont enregistrées, jamais un résultat ; il n'a aucun effet sur vos chiffres réels." if r == "ok" else "Scénario refusé : " + REFUS_ETSI.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/et-si?annee=%d" % annee)

    def etsi_supprimer(ident):
        try: ok = simu.supprimer(ensure(), ident)
        except (sqlite3.Error, OSError):
            flash("Action impossible : la base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."); return redirect("/fin-annee/et-si")
        flash("Scénario supprimé (vos chiffres réels ne changent pas)." if ok else "Ce scénario n'existe plus.")
        return redirect("/fin-annee/et-si?annee=%d" % annee_choisie())

    # ---------------------------------------------------------------- BILL-RC54 : classement en une page, tiers et règles, ventilation, exercice précédent
    REFUS_CLASSEMENT = dict(REFUS_COMPTE, mouvement_ventile="Ce mouvement est découpé en parties (ordre groupé ou ventilation) : ce sont ses parties qui se classent.",
                            deja_ventile="Ce mouvement est déjà ventilé : annulez d'abord la ventilation (liste « Derniers gestes »).", est_une_partie="Ce mouvement est déjà une partie d'un autre : il ne se ventile pas.",
                            rapproche="Ce paiement est relié à une facture : annulez d'abord le rapprochement dans « Paiements et factures ».",
                            lignes_invalides="Chaque ligne commencée doit avoir un montant positif (par exemple 1250.00) et un libellé (le fournisseur ou le motif).",
                            somme_differente="La somme des lignes doit être égale au montant du mouvement, au centime.", montant_invalide="Montant invalide : un montant positif, plus petit que le mouvement.",
                            tiers_inconnu="Ce tiers n'existe plus.", compte_hors_bilan="Une ligne du bilan se reprend sur un compte de bilan (numéro commençant par 1 ou 2).",
                            document_inconnu="Ce document n'existe plus.",
                            sans_compte_fiduciaire="La fiduciaire n'a pas de compte habituel pour ce tiers (ou le mouvement y est déjà) : rien à reprendre.",
                            relie="Ce paiement est relié à une facture ou rattaché à l'exercice précédent : il se corrige depuis « Paiements et factures » ou le détail du mouvement.")

    def options_comptes(p):
        return [k for k in compta.comptes(p) if k["utilise"]]

    def classement_ecran():
        filtre = "tous" if request.args.get("filtre") == "tous" else "a_valider"
        try: num = int(request.args.get("page", "1"))
        except ValueError: num = 1
        try:
            p = ensure(); compta.initialiser(p); journal.log(p, "ecran_ouvert")
            d = classt.page_classement(p, filtre, num); erreur = ""
            d.update(comptes=options_comptes(p), lots=appr.lots(p, 10), resume=compta.tableau_resume(p))
        except (sqlite3.Error, OSError):
            d, erreur = None, "La base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_classement.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, d=d)

    def classement_valider():
        ids = []
        for x in request.form.getlist("ids"):
            try: ids.append(int(x))
            except ValueError: pass
        decisions = [(i, request.form.get("compte_%d" % i, ""), request.form.get("suivantes_%d" % i) == "1") for i in ids]
        ok, r = comptes_action(lambda: classt.valider_page(ensure(), decisions))
        retour = "/fin-annee/classement?filtre=%s&page=%s" % ("tous" if request.form.get("filtre") == "tous" else "a_valider", request.form.get("page", "1") if (request.form.get("page") or "").isdigit() else "1")
        if ok:
            msg = "Page validée : %d mouvement%s classé%s par vous" % (r["classes"], "s" if r["classes"] > 1 else "", "s" if r["classes"] > 1 else "")
            if r["propages"]: msg += ", %d autre%s du même tiers classé%s d'après vos choix" % (r["propages"], "s" if r["propages"] > 1 else "", "s" if r["propages"] > 1 else "")
            msg += "."
            if r["refus"]: msg += " %d ligne%s refusée%s : %s" % (len(r["refus"]), "s" if len(r["refus"]) > 1 else "", "s" if len(r["refus"]) > 1 else "", REFUS_CLASSEMENT.get(r["refus"][0][1], "compte refusé."))
            if r["lot"]: msg += " Tout se défait d'un coup avec « Annuler » dans « Derniers gestes »."
            flash(msg)
        return redirect(retour)

    def lot_annuler(lot_id):
        ok, r = comptes_action(lambda: classt.annuler(ensure(), lot_id))
        if ok and r is None: flash("Ce geste n'existe plus ou est déjà annulé.")
        elif ok: flash("Geste annulé : %d changement%s défait%s%s." % (r["remis"], "s" if r["remis"] > 1 else "", "s" if r["remis"] > 1 else "",
                                                                       (" ; %d ligne%s modifiée%s depuis par un autre geste laissée%s telle%s quelle%s" % ((r["laisses"],) + ("s" if r["laisses"] > 1 else "",) * 5)) if r["laisses"] else ""))
        retour = request.form.get("retour", "")
        return redirect(retour if retour in ("/fin-annee/classement", "/fin-annee/tiers", "/fin-annee/comptes", "/fin-annee/relecture") else "/fin-annee/classement")

    def tiers_ecran():
        try:
            p = ensure(); compta.initialiser(p); journal.log(p, "ecran_ouvert")
            d = classt.liste_tiers(p); d.update(comptes=options_comptes(p), regles=classt.regles_tiers(p), lots=appr.lots(p, 10), incoherences=ant.incoherences(p), appuis=ant.appuis(p)); erreur = ""
        except (sqlite3.Error, OSError):
            d, erreur = None, "La base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_tiers.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, d=d, detail=None)

    def tiers_detail():
        cle, sens = request.args.get("cle", ""), request.args.get("sens", "")
        try:
            p = ensure(); compta.initialiser(p)
            mv = classt.mouvements_du_tiers(p, cle, sens) if sens in ("debit", "credit") else []; erreur = ""
            d = dict(comptes=options_comptes(p))
        except (sqlite3.Error, OSError):
            d, mv, erreur = None, [], "La base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_tiers.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, d=d, detail=dict(cle=cle, sens=sens, mouvements=mv))

    def tiers_changer():
        cle, sens, compte = request.form.get("cle", ""), request.form.get("sens", ""), (request.form.get("compte") or "").strip()
        if not compte:
            flash("Choisir d'abord le compte."); return redirect("/fin-annee/tiers")
        ok, r = comptes_action(lambda: classt.changer_tiers(ensure(), cle, sens, compte, request.form.getlist("aussi")))
        if ok and r["code"] == "ok":
            flash("Compte du tiers changé : %d mouvement%s reclassé%s%s. Les prochains relevés suivront ce choix." % (r["reclasses"], "s" if r["reclasses"] > 1 else "", "s" if r["reclasses"] > 1 else "",
                  (", et %d classé%s à la main changé%s comme demandé" % (r["humains"], "s" if r["humains"] > 1 else "", "s" if r["humains"] > 1 else "")) if r["humains"] else ""))
        elif ok: flash("Changement refusé : " + REFUS_CLASSEMENT.get(r["code"], "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/tiers")

    def regle_tiers_desactiver(regle_id):
        ok, n = comptes_action(lambda: classt.desactiver_regle_tiers(ensure(), regle_id))
        if ok and n is None: flash("Cette règle n'existe plus ou est déjà désactivée.")
        elif ok: flash("Règle désactivée : %d mouvement%s qu'elle avait classé%s %s été réexaminé%s avec les autres règles (ceux classés à la main ne changent pas)." % (
            n, "s" if n > 1 else "", "s" if n > 1 else "", "ont" if n > 1 else "a", "s" if n > 1 else ""))
        return redirect("/fin-annee/tiers")

    def mouvement_ecran(mouvement_id, saisie=None, erreurs=None):
        """BILL-RC56 : `saisie` / `erreurs` : lignes de « Ventiler » refusées, réaffichées telles que tapées (rien n'est à retaper), la ligne fautive signalée."""
        try:
            p = ensure(); compta.initialiser(p); m = classt.detail(p, mouvement_id); erreur = ""
            comptes = options_comptes(p); lots = appr.lots(p, 5)
        except (sqlite3.Error, OSError):
            m, comptes, lots, erreur = None, [], [], "La base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."
        if m is None and not erreur: abort(404)
        nb = appr.LIGNES_VENTILATION_MAX if request.args.get("lignes") == "plus" else 8
        if saisie:
            nb = min(appr.LIGNES_VENTILATION_MAX, max(nb, max(saisie) + 2))
        return render_template("fin_annee_mouvement.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, m=m, comptes=comptes, lots=lots,
                               nb_lignes=nb, saisie=saisie or {}, erreurs_lignes=erreurs or {}, noms_comptes={k["numero"]: k["libelle"] for k in comptes})

    ERREURS_LIGNE = dict(montant="montant illisible (exemples acceptés : 1'234.50, 1234,50, -800.00)", libelle="le fournisseur ou le motif manque",
                         compte="compte invalide")

    def _chf(n):
        return "%s.%02d CHF" % ("{:,}".format(abs(n) // 100).replace(",", "’"), abs(n) % 100)

    def mouvement_ventiler(mouvement_id):
        lignes, saisie, erreurs = appr.lire_lignes_ventilation(request.form)
        if not saisie:
            flash("Ventilation refusée : " + REFUS_CLASSEMENT["lignes_invalides"] + " Rien n'a été enregistré."); return redirect("/fin-annee/mouvement/%d" % mouvement_id)
        if erreurs:
            flash("Ventilation refusée : " + " ; ".join("ligne %d : %s" % (k, ERREURS_LIGNE[e]) for k, e in sorted(erreurs.items())[:5])
                  + ". Rien n'a été enregistré : vos lignes sont restées dans le formulaire, corrigez-les puis « Ventiler ».")
            return mouvement_ecran(mouvement_id, saisie, erreurs)
        ok, r = comptes_action(lambda: classt.ventiler(ensure(), mouvement_id, lignes))
        if ok and r["code"] == "ok":
            flash("Mouvement ventilé en %d partie%s : chacune se classe à part (compte choisi, ou proposé d'après vos règles) ; le total payé par la banque n'est pas compté en plus. « Annuler » dans « Derniers gestes » le remet entier." % (len(lignes), "s" if len(lignes) > 1 else ""))
        elif ok and r["code"] == "somme_differente" and r.get("total") is not None:
            somme, total = sum(x[0] for x in lignes), r["total"]
            flash("Ventilation refusée : les lignes font %s, le mouvement fait %s : il %s %s. Rien n'a été enregistré : vos lignes sont restées dans le formulaire." % (
                _chf(somme), _chf(total), "manque" if somme < total else "y a en trop", _chf(abs(total - somme))))
            return mouvement_ecran(mouvement_id, saisie, {})
        elif ok: flash("Ventilation refusée : " + REFUS_CLASSEMENT.get(r["code"], "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/mouvement/%d" % mouvement_id)

    def mouvement_rattacher(mouvement_id):
        txt = (request.form.get("montant") or "").strip()
        montant = paiements.parse_montant(txt) if txt else None
        if txt and montant is None:
            flash("Rattachement refusé : " + REFUS_CLASSEMENT["montant_invalide"] + " Rien n'a été enregistré."); return redirect("/fin-annee/mouvement/%d" % mouvement_id)
        ok, r = comptes_action(lambda: classt.rattacher(ensure(), mouvement_id, montant))
        if ok and r["code"] == "ok": flash("Rattaché à l'exercice précédent : classé au bilan (débiteurs ou créanciers), sans effet sur le résultat de l'année. Annulable dans « Derniers gestes ».")
        elif ok: flash("Rattachement refusé : " + REFUS_CLASSEMENT.get(r["code"], "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/mouvement/%d" % mouvement_id)

    def mouvement_classer(mouvement_id):
        compte = (request.form.get("compte") or "").strip()
        apprendre = request.form.get("suivantes") == "1"
        ok, r = comptes_action(lambda: compta.valider(ensure(), mouvement_id, compte or None, apprendre=apprendre))
        if ok and r == "ok": flash("Classement enregistré." + (" Les mouvements du même tiers suivent ce choix." if apprendre else ""))
        elif ok: flash("Classement refusé : " + REFUS_CLASSEMENT.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/mouvement/%d" % mouvement_id)

    # ---------------------------------------------------------------- BILL-RC54-RELECTURE : toutes les saisies de l'exercice face au grand livre précédent de la fiduciaire
    def relecture_ecran():
        filtre = request.args.get("filtre", "ecarts")
        a = request.args.get("annee", "")
        try:
            p = ensure(); journal.log(p, "ecran_ouvert")
            d = relec.relecture(p, int(a) if a.isdigit() and len(a) == 4 else None, filtre); d.update(lots=appr.lots(p, 10)); erreur = ""
        except (sqlite3.Error, OSError):
            d, erreur = None, "La base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_relecture.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, d=d)

    def relecture_fiduciaire(mouvement_id):
        ok, r = comptes_action(lambda: relec.classer_comme_fiduciaire(ensure(), mouvement_id))
        if ok and r["code"] == "ok":
            flash("Classé comme la fiduciaire : compte %s%s. Les prochains mouvements de ce tiers suivront ce compte. « Annuler » dans « Derniers gestes » remet l'état d'avant." % (
                r["compte"], (" ; %d autre%s mouvement%s du même tiers (pas classé%s à la main) aussi" % ((r["propages"],) + ("s" if r["propages"] > 1 else "",) * 3)) if r["propages"] else ""))
        elif ok:
            flash("Classement refusé : " + REFUS_CLASSEMENT.get(r["code"], "pas de compte de la fiduciaire pour ce mouvement.") + " Rien n'a été enregistré.")
        return relecture_retour()

    def relecture_retour():
        f, a = request.form.get("filtre", ""), request.form.get("annee", "")
        return redirect("/fin-annee/relecture?filtre=%s%s" % (f if f in relec.FILTRES else "ecarts", ("&annee=" + a) if a.isdigit() and len(a) == 4 else ""))

    # BILL-RC54-RAPPROCHEMENT : « peut-être le même tiers » — jamais d'office ; la proposition est recalculée côté serveur (le formulaire ne fait que la désigner)
    REFUS_RAPPROCHEMENT = dict(sans_proposition="cette proposition n'est plus d'actualité (la page a changé) : rechargez la relecture.",
                               pas_ecarte="ce rapprochement n'est pas écarté.", mouvement_inconnu="ce mouvement n'existe plus.",
                               mouvement_ventile="ce mouvement est découpé en parties : chaque partie se relit à part.")

    def relecture_meme_tiers(mouvement_id):
        ok, r = comptes_action(lambda: relec.meme_tiers(ensure(), mouvement_id, request.form.get("gl", "")))
        if ok and r["code"] == "ok":
            flash("Même tiers que chez la fiduciaire : ses prochains mouvements iront en %s%s%s. « Annuler » dans « Derniers gestes » remet l'état d'avant." % (
                r["compte"], " ; ce mouvement est classé en %s" % r["compte"] if r["classe"] else "",
                (" ; %d autre%s mouvement%s du même tiers (pas classé%s à la main) aussi" % ((r["propages"],) + ("s" if r["propages"] > 1 else "",) * 3)) if r["propages"] else ""))
        elif ok:
            flash("Rien n'a été enregistré : " + REFUS_RAPPROCHEMENT.get(r["code"], REFUS_CLASSEMENT.get(r["code"], "demande invalide.")))
        return relecture_retour()

    def relecture_pas_le_meme(mouvement_id):
        ok, r = comptes_action(lambda: relec.pas_le_meme(ensure(), mouvement_id, request.form.get("gl", "")))
        if ok and r["code"] == "ok":
            flash("C'est noté : ce rapprochement ne sera plus proposé. « Proposer à nouveau » en bas de page le remet.")
        elif ok:
            flash("Rien n'a été enregistré : " + REFUS_RAPPROCHEMENT.get(r["code"], "demande invalide."))
        return relecture_retour()

    def relecture_proposer_a_nouveau(mouvement_id):
        ok, r = comptes_action(lambda: relec.proposer_a_nouveau(ensure(), mouvement_id, request.form.get("gl", "")))
        if ok and r["code"] == "ok":
            flash("Le rapprochement est de nouveau proposé.")
        elif ok:
            flash("Rien n'a été enregistré : " + REFUS_RAPPROCHEMENT.get(r["code"], "demande invalide."))
        return relecture_retour()

    def anterieur_ecran():
        try:
            p = ensure(); compta.initialiser(p); journal.log(p, "ecran_ouvert")
            docs = ant.documents(p)
            for x in docs: x["postes"] = ant.postes(p, x["id"]) if x["genre"] == "comptes_annuels" else [y for y in ant.postes(p, x["id"])]
            d = dict(documents=docs, comptes=compta.comptes(p), incoherences=ant.incoherences(p), regles=[g for g in classt.regles_tiers(p) if g["source"] == "grand_livre"]); erreur = ""
        except (sqlite3.Error, OSError):
            d, erreur = None, "La base séparée de Fin d'année n'est pas disponible. Rien n'a été modifié."
        return render_template("fin_annee_anterieur.html", version=version, env_label=env_label, active_tab="fin_annee", erreur=erreur, d=d)

    def anterieur_deposer():
        f = request.files.get("document")
        if not f or not f.filename:
            flash("Choisir d'abord le PDF des comptes annuels ou du grand livre."); return redirect("/fin-annee/exercices-precedents")
        octets = f.read(ant.TAILLE_MAX + 1)
        ok, r = comptes_action(lambda: ant.deposer(ensure(), octets))
        if ok and r["ok"]:
            quoi = "Comptes annuels" if r["genre"] == "comptes_annuels" else "Grand livre"
            ctl = {"ok": "contrôle OK", "ecart": "ÉCART au contrôle (voir ci-dessous, rien n'a été corrigé)", "non_verifiable": "contrôle impossible (totaux non lus)"}[r["controle"]]
            flash("%s %d lus : %d ligne%s, %s. Le PDF n'est pas conservé.%s" % (quoi, r["annee"], r["nb_lignes"], "s" if r["nb_lignes"] > 1 else "", ctl,
                  (" %d règle%s de classement reprise%s du grand livre%s." % (r["regles"], "s" if r["regles"] > 1 else "", "s" if r["regles"] > 1 else "",
                   (" ; %d mouvement%s classé%s tout de suite" % (r["classes"], "s" if r["classes"] > 1 else "", "s" if r["classes"] > 1 else "")) if r.get("classes") else "")) if r.get("regles") else ""))
        elif ok: flash("Document refusé : " + r["texte"])
        return redirect("/fin-annee/exercices-precedents")

    def anterieur_reprendre(document_id):
        choix = {}
        for k, v in request.form.items():
            if k.startswith("compte_") and k[7:].isdigit(): choix[int(k[7:])] = v
        ok, r = comptes_action(lambda: ant.reprendre(ensure(), document_id, choix))
        if ok and r == "ok": flash("Soldes repris : ils servent de soldes d'ouverture de l'année suivante (une saisie à la main dans le grand livre passe toujours avant).")
        elif ok: flash("Reprise refusée : " + REFUS_CLASSEMENT.get(r, "demande invalide.") + " Rien n'a été enregistré.")
        return redirect("/fin-annee/exercices-precedents")

    def anterieur_ne_plus(document_id):
        ok, r = comptes_action(lambda: ant.ne_plus_reprendre(ensure(), document_id))
        if ok: flash("Ce document ne sert plus de soldes d'ouverture." if r else "Ce document n'était pas repris.")
        return redirect("/fin-annee/exercices-precedents")

    def anterieur_supprimer(document_id):
        ok, r = comptes_action(lambda: ant.supprimer(ensure(), document_id))
        if ok: flash("Document retiré (ses lignes lues sont effacées ; les règles de classement reprises restent, à désactiver dans « Tiers et règles » si besoin)." if r else "Ce document n'existe plus.")
        return redirect("/fin-annee/exercices-precedents")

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
    flask_app.add_url_rule("/fin-annee/paiements/historique/confirmer", "fin_annee_paiements_historique_confirmer", garde(paiements_historique_confirmer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/paiements/historique/<int:lien_id>/annuler", "fin_annee_paiements_historique_annuler", garde(paiements_historique_annuler), methods=["POST"])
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
    flask_app.add_url_rule("/fin-annee/classement", "fin_annee_classement", garde(classement_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/classement/valider", "fin_annee_classement_valider", garde(classement_valider), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/lot/<int:lot_id>/annuler", "fin_annee_lot_annuler", garde(lot_annuler), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/tiers", "fin_annee_tiers", garde(tiers_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/tiers/detail", "fin_annee_tiers_detail", garde(tiers_detail), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/tiers/changer", "fin_annee_tiers_changer", garde(tiers_changer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/regle-tiers/<int:regle_id>/desactiver", "fin_annee_regle_tiers_desactiver", garde(regle_tiers_desactiver), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/mouvement/<int:mouvement_id>", "fin_annee_mouvement", garde(mouvement_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/mouvement/<int:mouvement_id>/classer", "fin_annee_mouvement_classer", garde(mouvement_classer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/mouvement/<int:mouvement_id>/ventiler", "fin_annee_mouvement_ventiler", garde(mouvement_ventiler), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/mouvement/<int:mouvement_id>/rattacher", "fin_annee_mouvement_rattacher", garde(mouvement_rattacher), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/relecture", "fin_annee_relecture", garde(relecture_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/relecture/<int:mouvement_id>/fiduciaire", "fin_annee_relecture_fiduciaire", garde(relecture_fiduciaire), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/relecture/<int:mouvement_id>/meme-tiers", "fin_annee_relecture_meme_tiers", garde(relecture_meme_tiers), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/relecture/<int:mouvement_id>/pas-le-meme", "fin_annee_relecture_pas_le_meme", garde(relecture_pas_le_meme), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/relecture/<int:mouvement_id>/proposer-a-nouveau", "fin_annee_relecture_proposer_a_nouveau", garde(relecture_proposer_a_nouveau), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/exercices-precedents", "fin_annee_anterieur", garde(anterieur_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/exercices-precedents/deposer", "fin_annee_anterieur_deposer", garde(anterieur_deposer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/exercices-precedents/<int:document_id>/reprendre", "fin_annee_anterieur_reprendre", garde(anterieur_reprendre), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/exercices-precedents/<int:document_id>/ne-plus-reprendre", "fin_annee_anterieur_ne_plus", garde(anterieur_ne_plus), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/exercices-precedents/<int:document_id>/supprimer", "fin_annee_anterieur_supprimer", garde(anterieur_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre", "fin_annee_grand_livre", garde(gl_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/grand-livre/export.xlsx", "fin_annee_grand_livre_export", garde(gl_export), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/grand-livre/ouverture", "fin_annee_gl_ouverture", garde(gl_ouverture), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/ouverture/effacer", "fin_annee_gl_ouverture_effacer", garde(gl_ouverture_effacer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/echeance", "fin_annee_gl_echeance", garde(gl_echeance), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/echeance/<int:echeance_id>/supprimer", "fin_annee_gl_echeance_supprimer", garde(gl_echeance_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/recurrence/ignorer", "fin_annee_gl_recurrence_ignorer", garde(gl_recurrence("ignorer")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/recurrence/reprendre", "fin_annee_gl_recurrence_reprendre", garde(gl_recurrence("reprendre")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/cout-horaire", "fin_annee_gl_cout", garde(gl_cout), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/avis", "fin_annee_gl_avis", garde(gl_avis), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/avis/retirer", "fin_annee_gl_avis_retirer", garde(gl_avis_retirer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/pas-ce-paiement", "fin_annee_gl_pas_ce_paiement", garde(gl_pas_ce_paiement), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/vu", "fin_annee_gl_vu", garde(gl_vu), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/vu/reafficher", "fin_annee_gl_vu_reafficher", garde(gl_vu_reafficher), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/grand-livre/pas-ce-paiement/annuler", "fin_annee_gl_pas_ce_paiement_annuler", garde(gl_pas_ce_paiement_annuler), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot", "fin_annee_impot", garde(impot_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/impot/taux", "fin_annee_impot_taux", garde(impot_taux), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/taux/effacer", "fin_annee_impot_taux_effacer", garde(impot_taux_effacer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/commune", "fin_annee_impot_commune", garde(impot_commune), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/estimation/utiliser", "fin_annee_impot_estimation_utiliser", garde(impot_estimation_utiliser), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/estimation/annuler", "fin_annee_impot_estimation_annuler", garde(impot_estimation_annuler), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/parametre", "fin_annee_impot_parametre", garde(impot_parametre), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/parametre/effacer", "fin_annee_impot_parametre_effacer", garde(impot_parametre_effacer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/correction", "fin_annee_impot_correction", garde(impot_correction), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/correction/<int:correction_id>/supprimer", "fin_annee_impot_correction_supprimer", garde(impot_correction_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/acompte", "fin_annee_impot_acompte", garde(impot_acompte), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/acompte/<int:acompte_id>/supprimer", "fin_annee_impot_acompte_supprimer", garde(impot_acompte_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/acompte/ecarter", "fin_annee_impot_acompte_ecarter", garde(impot_acompte_ecarter("exclure")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/impot/acompte/reprendre", "fin_annee_impot_acompte_reprendre", garde(impot_acompte_ecarter("reprendre")), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/categories", "fin_annee_categories", garde(categories_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/factures-a-arbitrer", "fin_annee_arbitrage", garde(arbitrage_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/factures-a-arbitrer/choisir", "fin_annee_arbitrage_choisir", garde(arbitrage_choisir), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/factures-a-arbitrer/remettre", "fin_annee_arbitrage_remettre", garde(arbitrage_remettre), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/tresorerie", "fin_annee_tresorerie", garde(tresorerie_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/tresorerie/reglages", "fin_annee_tresorerie_reglages", garde(tresorerie_reglages), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/tresorerie/echeance", "fin_annee_tresorerie_echeance", garde(tresorerie_echeance), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/tresorerie/echeance/<int:ident>/supprimer", "fin_annee_tresorerie_echeance_supprimer", garde(tresorerie_echeance_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/et-si", "fin_annee_et_si", garde(etsi_ecran), methods=["GET", "POST"])
    flask_app.add_url_rule("/fin-annee/et-si/enregistrer", "fin_annee_et_si_enregistrer", garde(etsi_enregistrer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/et-si/mon-taux", "fin_annee_et_si_mon_taux", garde(etsi_mon_taux), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/et-si/mon-taux/oublier", "fin_annee_et_si_oublier_taux", garde(etsi_oublier_taux), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/et-si/<int:ident>/supprimer", "fin_annee_et_si_supprimer", garde(etsi_supprimer), methods=["POST"])
    flask_app.add_url_rule("/fin-annee/sauvegarde.json", "fin_annee_sauvegarde", garde(sauvegarde_json), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/vue-ensemble", "fin_annee_ensemble", garde(ensemble_ecran), methods=["GET"])
    flask_app.add_url_rule("/fin-annee/vue-ensemble/une-page.pdf", "fin_annee_ensemble_pdf", garde(ensemble_pdf_une_page), methods=["GET"])
    flask_app.add_url_rule("/fin-annee", "fin_annee_ecran", ecran, methods=["GET"])
    return ensure
