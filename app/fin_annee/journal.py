"""Journal du module Fin d'année (table fin_journal de fin-annee.db). Il ne peut contenir AUCUNE donnée financière : la signature n'accepte qu'un code d'action
([a-z_]), un compteur entier et une empreinte SHA-256 (64 hexadécimaux) ; tout le reste est refusé (ValueError) et les CHECK du schéma refusent la même chose en
base. Ni la table audit de l'application, ni les journaux du serveur ne reçoivent quoi que ce soit de ce module."""
import re, sqlite3
from datetime import datetime, timezone

ACTION_RE = re.compile(r"^[a-z][a-z_]{0,39}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
ACTIONS = ("schema_migre", "ecran_ouvert",       # lot F0
           "import_ok", "import_deja_connu", "import_rejete", "import_supprime", "compte_configure",      # lot F1 : compteur = nombre de mouvements (ou de motifs), empreinte = SHA-256 du fichier
           "association_gardee", "association_oubliee",      # BILL-RC53 : colonnes associées par la personne (aucun titre, aucune valeur)
           "rapprochement_auto", "rapprochement_confirme", "rapprochement_manuel", "rapprochement_annule",      # lot F2 : compteur = nombre de rapprochements créés ou annulés
           "plan_initialise", "plan_apercu", "plan_importe", "plan_import_rejete", "plan_fiduciaire_retire", "categorisation_lancee", "categorisation_validee", "regle_acceptee", "regle_refusee", "regle_desactivee",
           "grandlivre_ouvert", "ouverture_enregistree", "ouverture_effacee", "echeance_ajoutee", "echeance_supprimee", "recurrence_ignoree", "recurrence_reprise", "cout_horaire_regle", "export_excel",
           "impot_ouvert", "impot_parametre_enregistre", "impot_parametre_efface", "correction_ajoutee", "correction_supprimee", "acompte_ajoute", "acompte_supprime", "acompte_exclu", "acompte_repris",
           "tresorerie_ouverte", "tresorerie_reglage", "echeance_fiscale_ajoutee", "echeance_fiscale_supprimee",
           "simulation_ouverte", "scenario_enregistre", "scenario_supprime",
           "ensemble_ouvert", "export_pdf_une_page", "sauvegarde_exportee", "sauvegarde_restauree",
           # BILL-RC54 : compteurs seulement (mouvements reclassés, lignes d'un lot, postes lus) ; empreinte = SHA-256 du PDF déposé (jamais gardé)
           "tiers_propage", "page_validee", "tiers_change", "regle_tiers_desactivee", "mouvement_ventile", "rattache_exercice_precedent", "lot_annule",
           "anterieur_depose", "anterieur_rejete", "anterieur_repris", "anterieur_supprime", "regles_grand_livre",
           "relecture_fiduciaire",      # BILL-RC54-RELECTURE : « Classer comme la fiduciaire » (compteur seulement)
           "rapprochement_confirme", "rapprochement_ecarte", "rapprochement_remis",      # BILL-RC54-RAPPROCHEMENT : « C'est le même tiers » / « Pas le même » / « Proposer à nouveau » (compteur seulement)
           "impot_commune_choisie", "impot_estimation_utilisee", "impot_estimation_annulee",      # BILLING-IMPOT-TAUX : voir plus bas
           "ordres_groupes_completes", "parties_classees",      # BILL-RC56 : ordres groupés découpés au redépôt d'un relevé (compteur = factures créées), parties classées (compteur seulement)
           # BILL-RAPPROCHER-HISTORIQUE : paiement relié à une facture historique (ou annulé), « ce n'est pas elle » posé / retiré, constat de l'exercice posé / retiré (compteur seulement)
           "rapprochement_historique_confirme", "rapprochement_historique_annule", "suivi_exclusion_posee", "suivi_exclusion_retiree", "avis_pose", "avis_retire",
           "simu_taux_garde", "simu_taux_oublie",      # BILL-SIMU-PREREMPLI : taux marginal gardé pour les fiches « Et si ? » ou oublié (compteur seulement, jamais le taux)
           "alerte_vue", "alerte_reaffichee",      # BILL-ALERTES-QUITTANCER : alerte du grand livre marquée « vue » ou réaffichée (compteur seulement, jamais le texte ni le type)
           "categories_ouvert",      # BILL-CATEGORIES-COULEUR : écran « Catégories » ouvert (compteur = nombre de lignes lues ; aucun montant, aucune catégorie)
           "arbitrage_ouvert", "arbitrage_choisi", "arbitrage_remis")      # BILL-REVENUS-ENCAISSEMENT : « Factures à arbitrer » ouvert / choix posé / remis comme avant (compteur seulement : aucun numéro, aucun montant)
# BILLING-IMPOT-TAUX : commune, estimation d'après l'an dernier (compteur seulement, aucun taux)      # lot F8 : vue d'ensemble ; compteur seulement      # lot F7 : compteurs seulement ; aucune saisie du simulateur ni résultat      # lot F5 : compteurs seulement ; aucun taux, montant ni libellé
# lot F6 : compteurs seulement (échéances, réglages) ; aucun montant ni libellé
# lot F4 : compteurs seulement (comptes, échéances, lignes exportées) ; aucun montant ni libellé
# lot F3 : compteurs seulement (comptes, mouvements, règles) ; empreinte = SHA-256 du CSV du plan
# chaque lot ajoute ses codes


def log(path, action, compteur=None, empreinte=None):
    if action not in ACTIONS or not ACTION_RE.match(action): raise ValueError("code d'action inconnu")
    if compteur is not None and (type(compteur) is not int): raise ValueError("compteur : entier seulement")
    if empreinte is not None and not (isinstance(empreinte, str) and SHA_RE.match(empreinte)): raise ValueError("empreinte : SHA-256 hexadécimal seulement")
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    try: c.execute("INSERT INTO fin_journal(at,action,compteur,empreinte) VALUES(?,?,?,?)", (at, action, compteur, empreinte))
    finally: c.close()


def lire(path, limite=20):
    chemin = str(path).replace("%", "%25").replace("?", "%3f").replace("#", "%23")          # %, ? et # ne sont pas de la syntaxe d'URI ici
    c = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)
    try: return c.execute("SELECT at,action,compteur FROM fin_journal ORDER BY id DESC LIMIT ?", (int(limite),)).fetchall()
    finally: c.close()
