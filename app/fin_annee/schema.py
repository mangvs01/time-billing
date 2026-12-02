"""Schéma fin_* de la base séparée fin-annee.db : migration additive, idempotente, avec retour arrière.

Versions successives (une par lot) : chacune ne fait que CRÉER des objets (jamais de ALTER/DROP sur ce qui existe) ; fin_meta garde la version appliquée.
Retour arrière complet du lot : rollback(chemin) (supprime les objets fin_*), ou simplement éteindre le drapeau (le fichier reste, inutilisé) ou supprimer le fichier.
Aucune table de facturation n'est touchée ici : la base de facturation n'est même pas ouverte.
"""
import os, sqlite3

# v1 (F0) : fin_meta (version du schéma) et fin_journal (journal du module : codes et compteurs SEULEMENT, jamais un libellé, un montant, un nom ni un IBAN :
# les colonnes n'ont pas de place pour du texte libre et les CHECK refusent tout autre contenu).
V1 = ("""
CREATE TABLE IF NOT EXISTS fin_meta(
  key TEXT PRIMARY KEY CHECK(key GLOB '[a-z_]*' AND length(key)<=40),
  value INTEGER NOT NULL)""",
      """
CREATE TABLE IF NOT EXISTS fin_journal(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL CHECK(length(at)=20),
  action TEXT NOT NULL CHECK(action GLOB '[a-z]*' AND action NOT GLOB '*[^a-z_]*' AND length(action)<=40),
  compteur INTEGER,
  empreinte TEXT CHECK(empreinte IS NULL OR (length(empreinte)=64 AND empreinte NOT GLOB '*[^0-9a-f]*')))""",
      "CREATE TRIGGER IF NOT EXISTS fin_journal_no_update BEFORE UPDATE ON fin_journal BEGIN SELECT RAISE(ABORT,'Le journal Fin d''année est en ajout seul'); END",
      "CREATE TRIGGER IF NOT EXISTS fin_journal_no_delete BEFORE DELETE ON fin_journal BEGIN SELECT RAISE(ABORT,'Le journal Fin d''année est en ajout seul'); END")
# v2 (F1) : relevés UBS importés. fin_reglage = réglages en texte court (empreinte et fin de l'IBAN attendu : jamais l'IBAN complet). fin_import = un fichier lu
# (empreinte SHA-256 UNIQUE : réimporter le même fichier ne crée rien ; le fichier lui-même n'est pas conservé). fin_mouvement = les mouvements, supprimés avec leur import.
V2 = ("""
CREATE TABLE IF NOT EXISTS fin_reglage(
  cle TEXT PRIMARY KEY CHECK(cle GLOB '[a-z_]*' AND cle NOT GLOB '*[^a-z_]*' AND length(cle)<=40),
  valeur TEXT NOT NULL CHECK(length(valeur)<=64))""",
      """
CREATE TABLE IF NOT EXISTS fin_import(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sha256 TEXT NOT NULL UNIQUE CHECK(length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
  format TEXT NOT NULL CHECK(format IN ('camt053','csv')),
  version TEXT NOT NULL CHECK(length(version)<=20),
  compte_fin TEXT NOT NULL CHECK(length(compte_fin)=4),
  devise TEXT NOT NULL CHECK(devise='CHF'),
  periode_debut TEXT, periode_fin TEXT,
  solde_ouverture INTEGER, solde_cloture INTEGER,
  controle TEXT NOT NULL CHECK(controle IN ('ok','non_verifiable')),
  nb_lus INTEGER NOT NULL, nb_nouveaux INTEGER NOT NULL, nb_doublons INTEGER NOT NULL, nb_ignorees INTEGER NOT NULL,
  importe_le TEXT NOT NULL CHECK(length(importe_le)=20))""",
      """
CREATE TABLE IF NOT EXISTS fin_mouvement(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  import_id INTEGER NOT NULL REFERENCES fin_import(id) ON DELETE CASCADE,
  position INTEGER NOT NULL,
  date TEXT NOT NULL, valeur TEXT NOT NULL,
  montant_centimes INTEGER NOT NULL,
  devise TEXT NOT NULL CHECK(devise='CHF'),
  libelle TEXT NOT NULL, contrepartie TEXT, reference TEXT, type_reference TEXT, mode TEXT, ref_banque TEXT,
  cle_dedup TEXT NOT NULL, rang INTEGER NOT NULL,
  UNIQUE(cle_dedup, rang))""",
      "CREATE INDEX IF NOT EXISTS fin_mouvement_import ON fin_mouvement(import_id)",
      "CREATE INDEX IF NOT EXISTS fin_mouvement_date ON fin_mouvement(date)")
# v3 (F2) : rapprochement paiements <-> factures. Une ligne = un morceau de paiement (mouvement) affecté à une facture ÉMISE (numéro et identifiant relus dans la base de
# facturation, qui n'est jamais écrite). « annule » : le rapprochement est défait mais la trace reste (et la paire n'est plus reproposée automatiquement) ; une ligne ne se
# modifie pas (le déclencheur ne laisse passer que actif -> annule). Supprimer un relevé supprime ses mouvements et leurs rapprochements (cascade).
V3 = ("""
CREATE TABLE IF NOT EXISTS fin_rapprochement(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  mouvement_id INTEGER NOT NULL REFERENCES fin_mouvement(id) ON DELETE CASCADE,
  facture_id INTEGER NOT NULL,
  facture_numero TEXT NOT NULL CHECK(length(facture_numero) BETWEEN 1 AND 40),
  montant_centimes INTEGER NOT NULL CHECK(montant_centimes>0),
  methode TEXT NOT NULL CHECK(methode IN ('reference','numero_montant','montant_client_date','groupe_partiel','manuel')),
  par TEXT NOT NULL CHECK(par IN ('auto','humain')),
  statut TEXT NOT NULL DEFAULT 'actif' CHECK(statut IN ('actif','annule')),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  annule_le TEXT CHECK(annule_le IS NULL OR length(annule_le)=20),
  CHECK((statut='actif' AND annule_le IS NULL) OR (statut='annule' AND annule_le IS NOT NULL)))""",
      "CREATE UNIQUE INDEX IF NOT EXISTS fin_rapprochement_actif ON fin_rapprochement(mouvement_id, facture_id) WHERE statut='actif'",
      "CREATE INDEX IF NOT EXISTS fin_rapprochement_facture ON fin_rapprochement(facture_id)",
      """CREATE TRIGGER IF NOT EXISTS fin_rapprochement_figee BEFORE UPDATE ON fin_rapprochement
  WHEN OLD.statut='annule' OR NEW.statut<>'annule' OR NEW.mouvement_id IS NOT OLD.mouvement_id OR NEW.facture_id IS NOT OLD.facture_id OR NEW.facture_numero IS NOT OLD.facture_numero
    OR NEW.montant_centimes IS NOT OLD.montant_centimes OR NEW.methode IS NOT OLD.methode OR NEW.par IS NOT OLD.par OR NEW.cree_le IS NOT OLD.cree_le
  BEGIN SELECT RAISE(ABORT,'Un rapprochement ne se modifie pas : on l''annule'); END""")
# v4 (F3) : plan comptable, règles apprises, catégorisation des mouvements. fin_compte = le plan (PME au départ ; import du plan de la fiduciaire : numero_fiduciaire / comptes ajoutés).
# fin_regle = règles APPRISES (acceptées par l'humain) ; les règles de base sont dans un fichier de données versionné. fin_regle_refus = propositions refusées (jamais reproposées).
# fin_categorisation = un mouvement, un compte (ou une proposition à valider) ; source « humain » = confirmé par l'humain ; supprimée avec son mouvement (cascade).
V4 = ("""
CREATE TABLE IF NOT EXISTS fin_compte(
  numero TEXT PRIMARY KEY CHECK(length(numero) BETWEEN 3 AND 12 AND numero NOT GLOB '*[^0-9.]*'),
  libelle TEXT NOT NULL CHECK(length(libelle) BETWEEN 1 AND 160),
  classe INTEGER NOT NULL CHECK(classe BETWEEN 1 AND 9),
  nature TEXT NOT NULL CHECK(nature IN ('actif','passif','produit','charge','mixte','cloture')),
  origine TEXT NOT NULL CHECK(origine IN ('pme','fiduciaire')),
  numero_fiduciaire TEXT CHECK(numero_fiduciaire IS NULL OR (length(numero_fiduciaire) BETWEEN 3 AND 12 AND numero_fiduciaire NOT GLOB '*[^0-9.]*')),
  libelle_fiduciaire TEXT CHECK(libelle_fiduciaire IS NULL OR length(libelle_fiduciaire)<=160),
  utilise INTEGER NOT NULL DEFAULT 1 CHECK(utilise IN (0,1)),
  note TEXT CHECK(note IS NULL OR length(note)<=300))""",
      """
CREATE TABLE IF NOT EXISTS fin_regle(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL CHECK(type IN ('qr','marchand','regex','mot_cle')),
  motif TEXT NOT NULL CHECK(length(motif) BETWEEN 1 AND 200),
  compte TEXT NOT NULL REFERENCES fin_compte(numero),
  sens TEXT CHECK(sens IS NULL OR sens IN ('debit','credit')),
  priorite INTEGER NOT NULL DEFAULT 60,
  a_confirmer INTEGER NOT NULL DEFAULT 0 CHECK(a_confirmer IN (0,1)),
  active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20))""",
      """
CREATE TABLE IF NOT EXISTS fin_regle_refus(
  cle TEXT NOT NULL CHECK(length(cle) BETWEEN 1 AND 200),
  sens TEXT NOT NULL CHECK(sens IN ('debit','credit')),
  compte TEXT NOT NULL,
  PRIMARY KEY(cle, sens, compte))""",
      """
CREATE TABLE IF NOT EXISTS fin_categorisation(
  mouvement_id INTEGER PRIMARY KEY REFERENCES fin_mouvement(id) ON DELETE CASCADE,
  compte TEXT REFERENCES fin_compte(numero),
  propose TEXT REFERENCES fin_compte(numero),
  source TEXT CHECK(source IS NULL OR source IN ('regle','rapprochement','humain')),
  regle TEXT CHECK(regle IS NULL OR length(regle)<=40),
  etat TEXT NOT NULL CHECK(etat IN ('categorisee','a_valider','validee')),
  motif TEXT CHECK(motif IS NULL OR motif IN ('aucune_regle','confirmation_obligatoire','grosse_depense')),
  maj_le TEXT NOT NULL CHECK(length(maj_le)=20),
  CHECK((etat='a_valider' AND compte IS NULL AND source IS NULL) OR (etat='categorisee' AND compte IS NOT NULL AND source IN ('regle','rapprochement'))
        OR (etat='validee' AND compte IS NOT NULL AND source='humain')))""",
      "CREATE INDEX IF NOT EXISTS fin_categorisation_compte ON fin_categorisation(compte)",
      "CREATE INDEX IF NOT EXISTS fin_categorisation_etat ON fin_categorisation(etat)")
# v5 (F4) : grand livre prévisionnel. Le grand livre lui-même n'est PAS stocké : il est recalculé à chaque ouverture depuis les relevés, les rapprochements, les classements, la facturation (lue)
# et les trois tables ci-dessous (donc jamais périmé). fin_ouverture = soldes d'ouverture saisis au 01/01 (montant dans le sens naturel du compte : actif au débit, passif au crédit).
# fin_echeance = charges ou encaissements récurrents saisis à la main. fin_recurrence_ignoree = récurrence détectée que la personne ne veut plus voir projetée.
V5 = ("""
CREATE TABLE IF NOT EXISTS fin_ouverture(
  annee INTEGER NOT NULL CHECK(annee BETWEEN 2000 AND 2100),
  compte TEXT NOT NULL REFERENCES fin_compte(numero),
  montant INTEGER NOT NULL CHECK(montant BETWEEN -100000000000 AND 100000000000),
  maj_le TEXT NOT NULL CHECK(length(maj_le)=20),
  PRIMARY KEY(annee, compte))""",
      """
CREATE TABLE IF NOT EXISTS fin_echeance(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  libelle TEXT NOT NULL CHECK(length(libelle) BETWEEN 1 AND 80),
  compte TEXT NOT NULL REFERENCES fin_compte(numero),
  sens TEXT NOT NULL CHECK(sens IN ('debit','credit')),
  montant INTEGER NOT NULL CHECK(montant>0 AND montant<=100000000000),
  premiere TEXT NOT NULL CHECK(length(premiere)=10),
  periodicite TEXT NOT NULL CHECK(periodicite IN ('unique','mensuelle','trimestrielle','annuelle')),
  derniere TEXT CHECK(derniere IS NULL OR length(derniere)=10),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20))""",
      """
CREATE TABLE IF NOT EXISTS fin_recurrence_ignoree(
  cle TEXT PRIMARY KEY CHECK(length(cle) BETWEEN 1 AND 200),
  compte TEXT NOT NULL REFERENCES fin_compte(numero))""")
# v6 (F5) : impôt estimé. Ne stocke que des SAISIES (jamais un montant calculé) : fin_impot_parametre = taux et montants relevés de l'avis de taxation (taux cantonal/communal sur le bénéfice en %,
# sur le capital en ‰, base du taux, capital imposable forcé, pertes reportées), avec leur source en texte court et la date de saisie ; fin_impot_correction = corrections fiscales du bénéfice (charges non
# admises, déductions) ; fin_impot_acompte = acomptes versés hors relevés importés ; fin_impot_acompte_exclu = mouvement classé en acompte (2208) que la personne ne rattache PAS à cet exercice (supprimé avec son mouvement).
V6 = ("""
CREATE TABLE IF NOT EXISTS fin_impot_parametre(
  annee INTEGER NOT NULL CHECK(annee BETWEEN 2000 AND 2100),
  cle TEXT NOT NULL CHECK(cle IN ('ge_taux_benefice','ge_taux_capital','ge_base','capital_impose','perte_reportee')),
  valeur TEXT NOT NULL CHECK(length(valeur) BETWEEN 1 AND 24),
  source TEXT CHECK(source IS NULL OR length(source)<=80),
  maj_le TEXT NOT NULL CHECK(length(maj_le)=20),
  PRIMARY KEY(annee, cle))""",
      """
CREATE TABLE IF NOT EXISTS fin_impot_correction(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  annee INTEGER NOT NULL CHECK(annee BETWEEN 2000 AND 2100),
  libelle TEXT NOT NULL CHECK(length(libelle) BETWEEN 1 AND 80),
  montant INTEGER NOT NULL CHECK(montant<>0 AND montant BETWEEN -100000000000 AND 100000000000),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20))""",
      """
CREATE TABLE IF NOT EXISTS fin_impot_acompte(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  annee INTEGER NOT NULL CHECK(annee BETWEEN 2000 AND 2100),
  date TEXT NOT NULL CHECK(length(date)=10),
  montant INTEGER NOT NULL CHECK(montant>0 AND montant<=100000000000),
  libelle TEXT NOT NULL CHECK(length(libelle) BETWEEN 1 AND 80),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20))""",
      """
CREATE TABLE IF NOT EXISTS fin_impot_acompte_exclu(
  mouvement_id INTEGER PRIMARY KEY REFERENCES fin_mouvement(id) ON DELETE CASCADE,
  exclu_le TEXT NOT NULL CHECK(length(exclu_le)=20))""")
# v7 (F6) : échéances fiscales saisies pour la trésorerie et le calendrier (acompte d'impôt, solde de l'impôt d'un exercice, dépôt de la déclaration, versement au 3e pilier). Saisies seulement :
# aucune prévision n'est stockée. montant vide = « à estimer » (solde) ou sans montant (déclaration) ; sur_compte = 1 si le paiement part du compte UBS de la société (compté dans la prévision).
V7 = ("""
CREATE TABLE IF NOT EXISTS fin_tresor_echeance(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  genre TEXT NOT NULL CHECK(genre IN ('acompte','solde','declaration','pilier3a')),
  annee INTEGER NOT NULL CHECK(annee BETWEEN 2000 AND 2100),
  date TEXT NOT NULL CHECK(length(date)=10),
  montant INTEGER CHECK(montant IS NULL OR (montant>0 AND montant<=100000000000)),
  libelle TEXT NOT NULL CHECK(length(libelle) BETWEEN 1 AND 80),
  sur_compte INTEGER NOT NULL CHECK(sur_compte IN (0,1)),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  CHECK(genre NOT IN ('acompte','pilier3a') OR montant IS NOT NULL),
  CHECK(genre<>'declaration' OR (montant IS NULL AND sur_compte=0)))""",)
# v8 (F7) : scénarios « Et si ? » gardés par le propriétaire. Ne stocke que les SAISIES du simulateur (valeurs en texte court, par champ) : jamais un résultat calculé. Un scénario ne modifie aucune autre table ;
# supprimer la table (ou un scénario) n'a aucun effet sur le grand livre, l'impôt ou la trésorerie.
V8 = ("""
CREATE TABLE IF NOT EXISTS fin_scenario(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fiche TEXT NOT NULL CHECK(fiche IN ('lpp','pilier3a','salaire_dividende','achat','report_facture')),
  annee INTEGER NOT NULL CHECK(annee BETWEEN 2000 AND 2100),
  nom TEXT NOT NULL CHECK(length(nom) BETWEEN 1 AND 80),
  parametres TEXT NOT NULL CHECK(length(parametres) BETWEEN 2 AND 800),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20))""",)
# v9 (BILL-RC54, 01/12/2026) : classement appris par TIERS, ordres groupés découpés, ventilation, lots annulables, exercices précédents. Que des CRÉATIONS (aucun ALTER).
# fin_regle_tiers = règle « même tiers -> même compte » (clé : empreinte de l'IBAN du tiers, ou son nom normalisé ; source « appris » = posée par un classement humain,
# « grand_livre » = reprise des grands livres de la fiduciaire) ; visible, modifiable, désactivable. fin_sous_mouvement = un mouvement qui est une PARTIE d'un autre
# (ligne de détail d'un ordre groupé UBS, ventilation saisie à la main, part « rattachée à l'exercice précédent ») : la partie est une ligne de fin_mouvement (même relevé)
# et son parent (le total payé par la banque) n'est plus compté dans le grand livre — il reste la seule ligne de la trésorerie et du rapprochement. fin_ordre_signale =
# ordre groupé dont le détail ne tombe pas juste (gardé entier). fin_lot / fin_lot_ligne / fin_lot_regle = ce qu'un geste a changé (état avant / après), pour l'annuler
# d'un coup. fin_anterieur_* = comptes annuels et grands livres des exercices précédents (le PDF n'est jamais gardé : seulement les lignes lues), soldes repris.
V9 = ("""
CREATE TABLE IF NOT EXISTS fin_regle_tiers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  genre TEXT NOT NULL CHECK(genre IN ('iban','nom')),
  cle TEXT NOT NULL CHECK(length(cle) BETWEEN 1 AND 80),
  sens TEXT NOT NULL CHECK(sens IN ('debit','credit')),
  compte TEXT NOT NULL REFERENCES fin_compte(numero),
  source TEXT NOT NULL CHECK(source IN ('appris','grand_livre')),
  nom TEXT NOT NULL CHECK(length(nom) BETWEEN 1 AND 80),
  active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  maj_le TEXT NOT NULL CHECK(length(maj_le)=20),
  UNIQUE(genre, cle, sens, source))""",
      """
CREATE TABLE IF NOT EXISTS fin_sous_mouvement(
  mouvement_id INTEGER PRIMARY KEY REFERENCES fin_mouvement(id) ON DELETE CASCADE,
  parent_id INTEGER NOT NULL REFERENCES fin_mouvement(id) ON DELETE CASCADE,
  rang INTEGER NOT NULL CHECK(rang BETWEEN 1 AND 999),
  origine TEXT NOT NULL CHECK(origine IN ('releve','manuel','anterieur')),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  UNIQUE(parent_id, rang))""",
      "CREATE INDEX IF NOT EXISTS fin_sous_mouvement_parent ON fin_sous_mouvement(parent_id)",
      """
CREATE TABLE IF NOT EXISTS fin_ordre_signale(
  mouvement_id INTEGER PRIMARY KEY REFERENCES fin_mouvement(id) ON DELETE CASCADE,
  motif TEXT NOT NULL CHECK(motif IN ('sous_montants_differents','detail_illisible')),
  nb_lignes INTEGER NOT NULL CHECK(nb_lignes BETWEEN 0 AND 999))""",
      """
CREATE TABLE IF NOT EXISTS fin_lot(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  genre TEXT NOT NULL CHECK(genre IN ('page','mouvement','tiers','ventilation','anterieur','regle','import','bilan')),
  nb INTEGER NOT NULL CHECK(nb>=0),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  annule_le TEXT CHECK(annule_le IS NULL OR length(annule_le)=20))""",
      """
CREATE TABLE IF NOT EXISTS fin_lot_ligne(
  lot_id INTEGER NOT NULL REFERENCES fin_lot(id) ON DELETE CASCADE,
  mouvement_id INTEGER NOT NULL,
  avant TEXT CHECK(avant IS NULL OR length(avant)<=300),
  apres TEXT CHECK(apres IS NULL OR length(apres)<=300),
  PRIMARY KEY(lot_id, mouvement_id))""",
      """
CREATE TABLE IF NOT EXISTS fin_lot_regle(
  lot_id INTEGER NOT NULL REFERENCES fin_lot(id) ON DELETE CASCADE,
  regle_id INTEGER NOT NULL,
  avant TEXT CHECK(avant IS NULL OR length(avant)<=300),
  apres TEXT CHECK(apres IS NULL OR length(apres)<=300),
  PRIMARY KEY(lot_id, regle_id))""",
      """
CREATE TABLE IF NOT EXISTS fin_anterieur_document(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  genre TEXT NOT NULL CHECK(genre IN ('comptes_annuels','grand_livre')),
  annee INTEGER NOT NULL CHECK(annee BETWEEN 2000 AND 2100),
  sha256 TEXT NOT NULL UNIQUE CHECK(length(sha256)=64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
  nb_lignes INTEGER NOT NULL CHECK(nb_lignes>=0),
  nb_non_comprises INTEGER NOT NULL CHECK(nb_non_comprises>=0),
  controle TEXT NOT NULL CHECK(controle IN ('ok','ecart','non_verifiable')),
  ecart INTEGER,
  repris INTEGER NOT NULL DEFAULT 0 CHECK(repris IN (0,1)),
  depose_le TEXT NOT NULL CHECK(length(depose_le)=20))""",
      """
CREATE TABLE IF NOT EXISTS fin_anterieur_poste(
  document_id INTEGER NOT NULL REFERENCES fin_anterieur_document(id) ON DELETE CASCADE,
  rang INTEGER NOT NULL,
  section TEXT NOT NULL CHECK(section IN ('actif','passif','charge','produit','resultat')),
  numero TEXT CHECK(numero IS NULL OR (length(numero) BETWEEN 3 AND 12 AND numero NOT GLOB '*[^0-9.]*')),
  libelle TEXT NOT NULL CHECK(length(libelle) BETWEEN 1 AND 160),
  nature TEXT NOT NULL CHECK(nature IN ('compte','poste','total','resultat')),
  montant INTEGER,
  precedent INTEGER,
  compte TEXT REFERENCES fin_compte(numero),
  PRIMARY KEY(document_id, rang))""",
      """
CREATE TABLE IF NOT EXISTS fin_anterieur_ecriture(
  document_id INTEGER NOT NULL REFERENCES fin_anterieur_document(id) ON DELETE CASCADE,
  rang INTEGER NOT NULL,
  compte TEXT NOT NULL CHECK(length(compte) BETWEEN 3 AND 12),
  compte_libelle TEXT CHECK(compte_libelle IS NULL OR length(compte_libelle)<=160),
  date TEXT NOT NULL CHECK(length(date)=10),
  contrepartie TEXT CHECK(contrepartie IS NULL OR length(contrepartie)<=12),
  libelle TEXT NOT NULL CHECK(length(libelle)<=300),
  debit INTEGER NOT NULL DEFAULT 0,
  credit INTEGER NOT NULL DEFAULT 0,
  tiers TEXT CHECK(tiers IS NULL OR length(tiers)<=80),
  PRIMARY KEY(document_id, rang))""",
      "CREATE INDEX IF NOT EXISTS fin_anterieur_ecriture_tiers ON fin_anterieur_ecriture(tiers)")
# v10 (BILL-RAPPROCHER-HISTORIQUE, 02/12/2026) : que des CRÉATIONS (aucun ALTER). fin_rapprochement_historique = un paiement du relevé relié à une facture HISTORIQUE
# validée (importée d'un ancien tableau : sans numéro de l'application ; son identifiant est relu dans la base de facturation, jamais écrite) ; confirmé par l'humain,
# annulable (la trace reste) ; un paiement entier = une facture historique, et une facture historique n'a qu'un paiement actif. La date de la facture est gardée pour
# l'afficher même si la facturation change. fin_suivi_exclusion = « ce paiement n'est pas celui de cette facture numérotée : la compter à encaisser » (annulable :
# la ligne est retirée). fin_avis = constats du propriétaire par exercice (« pas de mouvements avant le premier relevé », « seuil de TVA : volontaire, ne pas dépasser ») :
# un drapeau et la date constatée, jamais un montant (le seuil reste dans le fichier de données fiscales).
V10 = ("""
CREATE TABLE IF NOT EXISTS fin_rapprochement_historique(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  mouvement_id INTEGER NOT NULL REFERENCES fin_mouvement(id) ON DELETE CASCADE,
  historique_id INTEGER NOT NULL,
  facture_date TEXT NOT NULL CHECK(length(facture_date)=10),
  montant_centimes INTEGER NOT NULL CHECK(montant_centimes>0),
  statut TEXT NOT NULL DEFAULT 'actif' CHECK(statut IN ('actif','annule')),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  annule_le TEXT CHECK(annule_le IS NULL OR length(annule_le)=20),
  CHECK((statut='actif' AND annule_le IS NULL) OR (statut='annule' AND annule_le IS NOT NULL)))""",
       "CREATE UNIQUE INDEX IF NOT EXISTS fin_rapprochement_historique_mvt ON fin_rapprochement_historique(mouvement_id) WHERE statut='actif'",
       "CREATE UNIQUE INDEX IF NOT EXISTS fin_rapprochement_historique_fact ON fin_rapprochement_historique(historique_id) WHERE statut='actif'",
       """CREATE TRIGGER IF NOT EXISTS fin_rapprochement_historique_figee BEFORE UPDATE ON fin_rapprochement_historique
  WHEN OLD.statut='annule' OR NEW.statut<>'annule' OR NEW.mouvement_id IS NOT OLD.mouvement_id OR NEW.historique_id IS NOT OLD.historique_id
    OR NEW.facture_date IS NOT OLD.facture_date OR NEW.montant_centimes IS NOT OLD.montant_centimes OR NEW.cree_le IS NOT OLD.cree_le
  BEGIN SELECT RAISE(ABORT,'Un rapprochement ne se modifie pas : on l''annule'); END""",
       """
CREATE TABLE IF NOT EXISTS fin_suivi_exclusion(
  facture_id INTEGER NOT NULL,
  mouvement_id INTEGER NOT NULL REFERENCES fin_mouvement(id) ON DELETE CASCADE,
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  PRIMARY KEY(facture_id, mouvement_id))""",
       """
CREATE TABLE IF NOT EXISTS fin_avis(
  genre TEXT NOT NULL CHECK(genre IN ('releves_debut_normal','seuil_tva_volontaire')),
  annee INTEGER NOT NULL CHECK(annee BETWEEN 2000 AND 2100),
  valeur TEXT NOT NULL CHECK(length(valeur) BETWEEN 1 AND 10),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  PRIMARY KEY(genre, annee))""")
# v11 (BILL-ALERTES-QUITTANCER, 02/12/2026) : que des CRÉATIONS (aucun ALTER ; fin_avis et sa contrainte CHECK ne sont pas touchées). fin_alerte_vue = une alerte « À regarder »
# du grand livre que le propriétaire a marquée « Vu, ne plus afficher », pour UN exercice et UNE situation : `cle` = le type d'alerte, `situation` = les éléments qui la rendent
# unique (identifiants de mouvements ou de factures, montants), `texte` = la phrase vue à ce moment. « Réafficher » ne supprime rien : la ligne passe à « reaffiche » avec sa date.
# Aucune ligne n'est jamais effacée (déclencheur) ; une ligne ne se modifie que pour passer de « actif » à « reaffiche ».
V11 = ("""
CREATE TABLE IF NOT EXISTS fin_alerte_vue(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  annee INTEGER NOT NULL CHECK(annee BETWEEN 2000 AND 2100),
  cle TEXT NOT NULL CHECK(length(cle) BETWEEN 1 AND 40 AND cle NOT GLOB '*[^a-z_]*'),
  situation TEXT NOT NULL CHECK(length(situation) BETWEEN 1 AND 200000),
  texte TEXT NOT NULL CHECK(length(texte) BETWEEN 1 AND 2000),
  statut TEXT NOT NULL DEFAULT 'actif' CHECK(statut IN ('actif','reaffiche')),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  reaffiche_le TEXT CHECK(reaffiche_le IS NULL OR length(reaffiche_le)=20),
  CHECK((statut='actif' AND reaffiche_le IS NULL) OR (statut='reaffiche' AND reaffiche_le IS NOT NULL)))""",
       "CREATE INDEX IF NOT EXISTS fin_alerte_vue_annee ON fin_alerte_vue(annee, cle, statut)",
       """CREATE TRIGGER IF NOT EXISTS fin_alerte_vue_figee BEFORE UPDATE ON fin_alerte_vue
  WHEN OLD.statut<>'actif' OR NEW.statut<>'reaffiche' OR NEW.annee IS NOT OLD.annee OR NEW.cle IS NOT OLD.cle OR NEW.situation IS NOT OLD.situation
    OR NEW.texte IS NOT OLD.texte OR NEW.cree_le IS NOT OLD.cree_le
  BEGIN SELECT RAISE(ABORT,'Une alerte vue ne se modifie pas : on la réaffiche'); END""",
       "CREATE TRIGGER IF NOT EXISTS fin_alerte_vue_gardee BEFORE DELETE ON fin_alerte_vue BEGIN SELECT RAISE(ABORT,'Une alerte vue ne s''efface pas : on la réaffiche'); END")
# v12 (BILL-REVENUS-ENCAISSEMENT, 02/12/2026) : que des CRÉATIONS (aucun ALTER). fin_facture_arbitrage = les choix du propriétaire sur une facture émise PAS (ou pas entièrement)
# encaissée, pour la SEULE projection du bénéfice : « payée / pas encore payée » et « à compter / à ne pas compter » (compter NULL = suit « payée »). Ces choix ne modifient
# jamais la facture ni le grand livre réel. Un changement ne modifie pas la ligne : l'ancienne passe à « remplace » (avec sa date) et une nouvelle est ajoutée ;
# « Remettre comme avant » la passe à « remis ». Aucune ligne n'est jamais effacée (déclencheur). facture_numero : le choix n'est appliqué que si le numéro est toujours le même.
V12 = ("""
CREATE TABLE IF NOT EXISTS fin_facture_arbitrage(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  facture_id INTEGER NOT NULL CHECK(facture_id>0),
  facture_numero TEXT NOT NULL CHECK(length(facture_numero) BETWEEN 1 AND 40),
  payee INTEGER NOT NULL CHECK(payee IN (0,1)),
  compter INTEGER CHECK(compter IS NULL OR compter IN (0,1)),
  statut TEXT NOT NULL DEFAULT 'actif' CHECK(statut IN ('actif','remplace','remis')),
  cree_le TEXT NOT NULL CHECK(length(cree_le)=20),
  fin_le TEXT CHECK(fin_le IS NULL OR length(fin_le)=20),
  CHECK((statut='actif' AND fin_le IS NULL) OR (statut<>'actif' AND fin_le IS NOT NULL)))""",
       "CREATE UNIQUE INDEX IF NOT EXISTS fin_facture_arbitrage_actif ON fin_facture_arbitrage(facture_id) WHERE statut='actif'",
       """CREATE TRIGGER IF NOT EXISTS fin_facture_arbitrage_figee BEFORE UPDATE ON fin_facture_arbitrage
  WHEN OLD.statut<>'actif' OR NEW.statut NOT IN ('remplace','remis') OR NEW.facture_id IS NOT OLD.facture_id OR NEW.facture_numero IS NOT OLD.facture_numero
    OR NEW.payee IS NOT OLD.payee OR NEW.compter IS NOT OLD.compter OR NEW.cree_le IS NOT OLD.cree_le
  BEGIN SELECT RAISE(ABORT,'Un choix ne se modifie pas : on en ajoute un nouveau'); END""",
       "CREATE TRIGGER IF NOT EXISTS fin_facture_arbitrage_gardee BEFORE DELETE ON fin_facture_arbitrage BEGIN SELECT RAISE(ABORT,'Un choix ne s''efface pas : on le remet comme avant'); END")
MIGRATIONS = ((1, V1), (2, V2), (3, V3), (4, V4), (5, V5), (6, V6), (7, V7), (8, V8), (9, V9), (10, V10), (11, V11), (12, V12))
VERSION = MIGRATIONS[-1][0]
ROLLBACK_V12 = ("DROP TRIGGER IF EXISTS fin_facture_arbitrage_gardee", "DROP TRIGGER IF EXISTS fin_facture_arbitrage_figee", "DROP INDEX IF EXISTS fin_facture_arbitrage_actif",
                "DROP TABLE IF EXISTS fin_facture_arbitrage")
ROLLBACK_V11 = ("DROP TRIGGER IF EXISTS fin_alerte_vue_gardee", "DROP TRIGGER IF EXISTS fin_alerte_vue_figee", "DROP INDEX IF EXISTS fin_alerte_vue_annee",
                "DROP TABLE IF EXISTS fin_alerte_vue")
ROLLBACK_V10 =("DROP TABLE IF EXISTS fin_avis", "DROP TABLE IF EXISTS fin_suivi_exclusion", "DROP TRIGGER IF EXISTS fin_rapprochement_historique_figee",
                "DROP INDEX IF EXISTS fin_rapprochement_historique_fact", "DROP INDEX IF EXISTS fin_rapprochement_historique_mvt", "DROP TABLE IF EXISTS fin_rapprochement_historique")
# retour arrière v9 : les PARTIES de mouvements (lignes de détail d'ordres groupés, ventilations) sont des lignes de fin_mouvement : elles sont retirées AVANT la table qui
# les signale, pour que le relevé redevienne exactement celui de la v8 (le total de l'ordre groupé reste, comme avant).
ROLLBACK_V9 = ("DROP INDEX IF EXISTS fin_anterieur_ecriture_tiers", "DROP TABLE IF EXISTS fin_anterieur_ecriture", "DROP TABLE IF EXISTS fin_anterieur_poste",
               "DROP TABLE IF EXISTS fin_anterieur_document", "DROP TABLE IF EXISTS fin_lot_regle", "DROP TABLE IF EXISTS fin_lot_ligne", "DROP TABLE IF EXISTS fin_lot",
               "DROP TABLE IF EXISTS fin_ordre_signale", "DROP INDEX IF EXISTS fin_sous_mouvement_parent", "DROP TABLE IF EXISTS fin_sous_mouvement",
               "DROP TABLE IF EXISTS fin_regle_tiers")
ROLLBACK_V8 = ("DROP TABLE IF EXISTS fin_scenario",)
ROLLBACK_V7 = ("DROP TABLE IF EXISTS fin_tresor_echeance",)
ROLLBACK_V6 = ("DROP TABLE IF EXISTS fin_impot_acompte_exclu", "DROP TABLE IF EXISTS fin_impot_acompte", "DROP TABLE IF EXISTS fin_impot_correction", "DROP TABLE IF EXISTS fin_impot_parametre")
ROLLBACK_V5 = ("DROP TABLE IF EXISTS fin_recurrence_ignoree", "DROP TABLE IF EXISTS fin_echeance", "DROP TABLE IF EXISTS fin_ouverture")
ROLLBACK_V4 = ("DROP INDEX IF EXISTS fin_categorisation_etat", "DROP INDEX IF EXISTS fin_categorisation_compte", "DROP TABLE IF EXISTS fin_categorisation", "DROP TABLE IF EXISTS fin_regle_refus",
               "DROP TABLE IF EXISTS fin_regle", "DROP TABLE IF EXISTS fin_compte")
# retour arrière : objets créés par V8 (lot F7), V7 (lot F6), V6 (lot F5), V5 (lot F4), V4 (lot F3), V3 (lot F2), V2 (lot F1) puis V1 (lot F0), du plus dépendant au moins dépendant
ROLLBACK_V3 = ("DROP TRIGGER IF EXISTS fin_rapprochement_figee", "DROP INDEX IF EXISTS fin_rapprochement_facture", "DROP INDEX IF EXISTS fin_rapprochement_actif",
               "DROP TABLE IF EXISTS fin_rapprochement")
ROLLBACK_V2 = ("DROP INDEX IF EXISTS fin_mouvement_date", "DROP INDEX IF EXISTS fin_mouvement_import", "DROP TABLE IF EXISTS fin_mouvement", "DROP TABLE IF EXISTS fin_import",
               "DROP TABLE IF EXISTS fin_reglage")
ROLLBACK_V1 = ("DROP TRIGGER IF EXISTS fin_journal_no_update", "DROP TRIGGER IF EXISTS fin_journal_no_delete", "DROP TABLE IF EXISTS fin_journal", "DROP TABLE IF EXISTS fin_meta")


def _open(path):
    c = sqlite3.connect(path, timeout=15, isolation_level=None)
    c.execute("PRAGMA foreign_keys=ON")
    return c


def version(path):
    """Version appliquée (0 : fichier absent ou vide). Lecture seule : ne crée jamais le fichier."""
    if not os.path.exists(path): return 0
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_meta'").fetchone(): return 0
        r = c.execute("SELECT value FROM fin_meta WHERE key='schema_version'").fetchone()
        return r[0] if r else 0
    finally: c.close()


def migrate(path):
    """Crée le fichier (droits du processus, umask 077) et applique les versions manquantes, dans une transaction (BEGIN IMMEDIATE : un second processus attend,
    puis voit l'état final). Idempotent. Retourne la version atteinte."""
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            have = 0
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_meta'").fetchone():
                r = c.execute("SELECT value FROM fin_meta WHERE key='schema_version'").fetchone(); have = r[0] if r else 0
            for v, stmts in MIGRATIONS:
                if v <= have: continue
                for s in stmts: c.execute(s)
                c.execute("INSERT INTO fin_meta(key,value) VALUES('schema_version',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (v,))
                have = v
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
        return have
    finally: c.close()


def rollback(path):
    """Retour arrière : supprime les objets fin_* (le fichier reste, vide de tables fin_*). Sans effet si le fichier est absent (jamais créé)."""
    if not os.path.exists(path): return 0
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            _retirer_parties(c)
            for s in ROLLBACK_V12 + ROLLBACK_V11 + ROLLBACK_V10 + ROLLBACK_V9 + ROLLBACK_V8 + ROLLBACK_V7 + ROLLBACK_V6 + ROLLBACK_V5 + ROLLBACK_V4 + ROLLBACK_V3 + ROLLBACK_V2 + ROLLBACK_V1: c.execute(s)
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
        return 0
    finally: c.close()


def _retirer_parties(c):
    """Avant de retirer la v9 : les parties de mouvements (lignes de fin_mouvement créées par la v9) sont supprimées ; le relevé redevient celui de la v8."""
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_sous_mouvement'").fetchone():
        c.execute("DELETE FROM fin_mouvement WHERE id IN (SELECT mouvement_id FROM fin_sous_mouvement)")


def retour_v8(path):
    """BILL-RC54 — retour arrière du SEUL lot v9 (le reste des données est gardé) : parties de mouvements retirées, objets v9 supprimés, version remise à 8.
    Idempotent ; sans effet sur une base en v8 ou moins. -> version atteinte."""
    if not os.path.exists(path): return 0
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT value FROM fin_meta WHERE key='schema_version'").fetchone() if c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_meta'").fetchone() else None
            have = r[0] if r else 0
            if have >= 9:
                _retirer_parties(c)
                _retirer_v10(c)                                                # la v10 vient après la v9 : retirée avec elle
                for s in ROLLBACK_V9: c.execute(s)
                c.execute("UPDATE fin_meta SET value=8 WHERE key='schema_version'")
                have = 8
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
        return have
    finally: c.close()


def _retirer_v12(c):
    """Retire les objets v12 (choix « Factures à arbitrer ») : rien d'autre ne dépend d'eux."""
    for s in ROLLBACK_V12: c.execute(s)


def _retirer_v11(c):
    """Retire les objets v11 (alertes marquées « vues »). La v12 vient après la v11 : retirée avec elle."""
    _retirer_v12(c)
    for s in ROLLBACK_V11: c.execute(s)


def _retirer_v10(c):
    """Retire les objets v10. Un classement « rapprochement » (1100) que seul un lien historique couvrait n'est plus couvert : il est retiré (le mouvement redevient à classer).
    La v11 vient après la v10 : retirée avec elle."""
    _retirer_v11(c)
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_rapprochement_historique'").fetchone() and c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_categorisation'").fetchone():
        c.execute("""DELETE FROM fin_categorisation WHERE source='rapprochement' AND mouvement_id IN (SELECT mouvement_id FROM fin_rapprochement_historique WHERE statut='actif')
                     AND mouvement_id NOT IN (SELECT mouvement_id FROM fin_rapprochement WHERE statut='actif')""")
    for s in ROLLBACK_V10: c.execute(s)


def retour_v9(path):
    """BILL-RAPPROCHER-HISTORIQUE — retour arrière du SEUL lot v10 (le reste des données est gardé) : rapprochements avec les factures historiques, « ce n'est pas elle »
    et constats du propriétaire retirés, version remise à 9. Idempotent ; sans effet sur une base en v9 ou moins. -> version atteinte."""
    if not os.path.exists(path): return 0
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT value FROM fin_meta WHERE key='schema_version'").fetchone() if c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_meta'").fetchone() else None
            have = r[0] if r else 0
            if have >= 10:
                _retirer_v10(c)
                c.execute("UPDATE fin_meta SET value=9 WHERE key='schema_version'")
                have = 9
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
        return have
    finally: c.close()


def retour_v10(path):
    """BILL-ALERTES-QUITTANCER — retour arrière du SEUL lot v11 (le reste des données est gardé) : alertes marquées « vues » retirées (elles réapparaissent toutes),
    version remise à 10. Idempotent ; sans effet sur une base en v10 ou moins. -> version atteinte."""
    if not os.path.exists(path): return 0
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT value FROM fin_meta WHERE key='schema_version'").fetchone() if c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_meta'").fetchone() else None
            have = r[0] if r else 0
            if have >= 11:
                _retirer_v11(c)
                c.execute("UPDATE fin_meta SET value=10 WHERE key='schema_version'")
                have = 10
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
        return have
    finally: c.close()


def retour_v11(path):
    """BILL-REVENUS-ENCAISSEMENT — retour arrière du SEUL lot v12 (le reste des données est gardé) : choix « Factures à arbitrer » retirés (la projection revient au réglage
    par défaut : seuls les encaissements reçus comptent), version remise à 11. Idempotent ; sans effet sur une base en v11 ou moins. -> version atteinte."""
    if not os.path.exists(path): return 0
    c = _open(path)
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            r = c.execute("SELECT value FROM fin_meta WHERE key='schema_version'").fetchone() if c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fin_meta'").fetchone() else None
            have = r[0] if r else 0
            if have >= 12:
                _retirer_v12(c)
                c.execute("UPDATE fin_meta SET value=11 WHERE key='schema_version'")
                have = 11
            c.execute("COMMIT")
        except Exception:
            c.execute("ROLLBACK"); raise
        return have
    finally: c.close()


def tables(path):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try: return sorted(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'fin\\_%' ESCAPE '\\' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\'"))
    finally: c.close()
