# Allumer « clôture des affaires, paiements, relances, quittance » (BILL-AP-ALLUMAGE-PLAN)

**Où on en est.** La fonction est prête dans le code et éteinte par défaut. Ce document dit ce qui se passe dans la base quand on l'allume, comment la règle « plus de 6 mois = payée » est appliquée une seule fois, comment allumer pas à pas, et comment revenir en arrière. Il décrit le code à la date du commit b8263c7 (lu, pas exécuté sur une base réelle). Les points que je n'ai pas pu vérifier sont marqués **[non vérifié]**.

Deux réglages sont en jeu, à ne pas confondre :
- `AFFAIRES_PAIEMENTS_ENABLED` = `1` : allume la fonction (éteinte si absente ; valeurs admises `1 true yes oui on`). Lue à chaque requête, sans cache.
- `AFFAIRES_PAIEMENTS_LANCEMENT` = `AAAA-MM-JJ` : date de lancement, utilisée **seulement** pour la règle des 6 mois (voir partie 2).

---

## 1. Ce qui change dans la base

**Important : la structure est créée à chaque démarrage, même drapeau éteint.** `init()` appelle `ap.ensure_schema` sans regarder le drapeau (`app/app.py:328`). Donc dès que cette version du code tourne en production, les tables et colonnes ci-dessous existent, vides, que l'on allume ou non. Allumer le drapeau ne change **pas** la structure ; il ajoute seulement le rattrapage des paiements (partie 2) et rend les écrans visibles.

| Quoi | Détail | Nature |
|---|---|---|
| Colonnes de `projects` | `affaire_closed_at`, `affaire_closed_by`, `affaire_closed_note` (clôture de l'affaire) ; `payment_days` (délai de paiement par défaut du mandat) | Ajout de colonnes, vides au départ. Les lignes existantes ne sont pas modifiées. |
| Table `invoice_payments` | une ligne par facture émise : payée oui/non, date de paiement, origine, qui, quand, délai de paiement de la facture | Nouvelle table, vide au départ. |
| Table `warning_confirmations` | les « Confirmer » des messages rouges et orange (qui, quand, motif, valeur au moment de la confirmation) | Nouvelle table, vide au départ. |
| Table `settings` (existante) | une clé `paiements_migration_6_mois` (le « c'est fait » du rattrapage) et, par utilisateur, `impayes_rappel_dernier:<nom>` (dernier affichage du pop-up) | Lignes ajoutées, aucune modifiée. |
| Table `audit` (existante) | lignes ajoutées : clôture/réouverture, paiement confirmé, délai, rattrapage, pop-up affiché | Lignes ajoutées. |

- **Additif, sans toucher aux données existantes** : aucune facture, saisie, PDF, historique n'est écrit. Les factures émises sont protégées par des déclencheurs de la base ; la fonction n'écrit jamais dans `invoices`.
- **Idempotent** : relancer le démarrage ne refait rien (`CREATE TABLE IF NOT EXISTS`, ajout de colonne seulement si absente).
- **Réversible ?** Oui pour l'usage (éteindre le drapeau, partie 3). La structure, elle, ne se retire que par une opération SQL manuelle, base arrêtée et sauvegardée (partie 3, « retour arrière complet »). Il n'est pas nécessaire de la retirer pour être « comme avant ».
- **Sauvegardes JSON / restauration** : `restore_service` lit la liste des tables de la base (`sqlite_master`), donc les deux nouvelles tables sont incluses. Une sauvegarde faite **avant** cette version, restaurée **après**, n'a pas ces tables : elles sont recréées vides au démarrage suivant. **Vérifié (relecture BILL-AP-RELECTURE)** : une sauvegarde puis sa restauration, dans la même version, rendent à l'identique les paiements, les délais, les clôtures d'affaires, les confirmations de messages et le marqueur du rattrapage (test `tests.test_ap_relecture.SauvegardeRestauration`) ; rien n'est présumé de nouveau à la connexion suivante. **Vérifié (BILL-RC49-FINAL, `outils/repeter_migration_rc49.py`, base fictive)** : la restauration croisée — sauvegarde JSON faite par rc48 (d'avant cette version), restaurée par cette version — recrée les deux tables vides, ne présume rien, données d'avant identiques. **Sens inverse, constat** : le code rc48 REFUSE (proprement) une sauvegarde JSON faite par cette version (tables et colonnes du lot inconnues) ; contournement et voie normale de retour dans `docs/RC49-NOTES.md`.
- **Verrou à l'ajout des colonnes** : plusieurs processus du serveur (workers) exécutent `init()` ; `ensure_column` tolère l'erreur « duplicate column name » si deux le font en même temps. La table `settings` est écrite avec une insertion « ou mise à jour ».

## 2. La présomption « plus de 6 mois = payée »

**La règle (décision du propriétaire, tâche #467, règle 1).** Au **lancement seulement**, les anciennes factures émises il y a plus de 6 mois sont présumées payées, pour ne pas inonder l'écran de factures historiques à confirmer. Ensuite, **jamais** : une facture ancienne impayée reste « à confirmer » et relançable.

**Où dans le code.** `ap.backfill` (`app/affaires_paiements.py:181`), appelée à deux endroits, **uniquement si le drapeau est allumé** :
1. au démarrage (`init()`, `app/app.py:329`) ;
2. à chaque connexion réussie (`app/app.py:552`), pour couvrir un drapeau allumé sans redémarrage.

**Les garde-fous, dans l'ordre :**
1. **Il faut la date de lancement.** Sans la variable `AFFAIRES_PAIEMENTS_LANCEMENT` (ou illisible) : rien n'est fait, **et le marqueur n'est pas posé**.
2. **Fenêtre de 14 jours.** Le rattrapage n'est possible que du jour du lancement à 14 jours après inclus. Hors fenêtre : rien.
3. **Une seule fois.** Si la clé `paiements_migration_6_mois` existe dans `settings` : rien. La clé est écrite à la fin du premier rattrapage réussi, dans la même transaction que les lignes de paiement.
4. **Seulement l'historique.** Une facture n'est concernée que si elle n'a pas encore de ligne de paiement ET a été émise au plus tard le jour du lancement.

**Ce qui est écrit.** Pour chaque facture émise sans ligne de paiement :
- datée **strictement avant** (date de lancement − 6 mois calendaires) → « présumée payée » (payée = oui, **date de paiement laissée vide**, jamais inventée, origine « présumée payée (plus de 6 mois) », auteur « migration ») ;
- sinon → « à confirmer » (payée = non).
Puis la clé `paiements_migration_6_mois` et une ligne d'audit `paiements_migration` (nombre de présumées, nombre à confirmer, date de lancement, date limite).

**Comment s'assurer qu'elle ne se rejoue pas :**
- le marqueur `paiements_migration_6_mois` dans `settings` ; test : `SELECT value FROM settings WHERE key='paiements_migration_6_mois';` doit renvoyer la date/heure du rattrapage ;
- la fenêtre se ferme toute seule 14 jours après le lancement ;
- une facture émise **après** le jour du lancement n'est jamais présumée (elle compte « à confirmer » ; elle n'a pas de ligne tant que personne n'y répond) ;
- une ligne de paiement déjà présente n'est jamais écrasée par le rattrapage ;
- contrôle après coup : une ligne d'audit `paiements_migration` et une seule (`SELECT * FROM audit WHERE event='paiements_migration';`) ;
- tests existants : `test_sans_date_de_lancement_rien_n_est_presume`, `test_fenetre_fermee_ou_facture_emise_apres_le_lancement`, `test_fenetre_de_lancement`.

**Pièges à connaître :**
- **Il n'y a pas de rattrapage si on allume le drapeau sans poser la date de lancement.** Rien n'est cassé, mais toutes les anciennes factures sont « à confirmer » et, une fois leurs 30 jours écoulés (délai par défaut), elles sont relançables : l'écran « Paiements » peut alors afficher beaucoup de factures historiques. Et si la date est posée plus tard, dans la fenêtre, le rattrapage se fera à ce moment-là (le marqueur n'étant pas encore posé).
- **Date de lancement mal choisie** : si elle est dans le futur, la présomption se fera le jour venu (au démarrage ou à la connexion suivante) ; si elle est passée de plus de 14 jours, elle ne se fera jamais.
- **Le marqueur est le seul verrou contre un second rattrapage.** Le supprimer (par exemple dans le retour arrière complet) puis rallumer pendant la fenêtre refait le rattrapage : pour les factures sans ligne seulement, mais ça existe. Après un retour arrière complet, la table `invoice_payments` est vide, donc **tout** serait rattrapé de nouveau et les confirmations saisies seraient perdues (voir partie 3).
- **Fuseau horaire** : « aujourd'hui » et la date d'émission sont comparées par jour calendaire. La date d'émission enregistrée (`issued_at`) est en UTC (première partie de la chaîne) ; l'aujourd'hui est à l'heure de Zurich. Une facture émise entre minuit et 1 h-2 h de Zurich le jour du lancement peut donc être comptée avec un jour d'écart. Sans conséquence pratique attendue (une facture du jour n'est jamais « à plus de 6 mois »), mais je le signale. **[non vérifié par un test]**
- **Une facture dont la date est illisible** : n'est pas présumée, elle devient « à confirmer ».

## 3. Procédure d'allumage, pas à pas

Hypothèse : service et variables comme pour la QR-facture (`docs/QR-ALLUMAGE.md` : une ligne dans le fichier de service pour que la variable arrive à l'application, valeur dans le fichier de secrets, redémarrage). **Mise à jour BILL-RC49-FINAL** : `procedure/docker-compose.prod.yml`, `procedure/docker-compose.staging.yml` et `docker-compose.yml` transmettent désormais les **deux** variables (valeur vide par défaut = éteint), avec un test. Reste à contrôler sur le serveur (je n'y ai pas accès) : que le fichier désigné par `COMPOSE_TEMPLATE` dans `procedure/prod.conf` soit bien celui de rc49 (le dossier indiqué n'existe pas sur la machine de préparation), que le `.env` soit complété **après** chaque redéploiement (`rotate-secrets.sh` le régénère sans ces lignes) et que le redémarrage recrée le conteneur (`docker compose up -d`). Détail : `docs/RC49-NOTES.md`, partie C.

**A. Avant (la veille ou le jour même)**
1. Vérifier que la version qui contient cette fonction est bien déployée (le drapeau étant éteint, rien n'est visible, mais les nouvelles tables doivent exister : `.tables` doit montrer `invoice_payments` et `warning_confirmations`).
2. **Sauvegarde de la base** : copie du fichier de la base à froid ou export JSON, puis vérification qu'elle se relit (sauvegarde vérifiée, même exigence que pour la QR-facture). Noter le nombre de factures émises (`SELECT COUNT(*) FROM invoices WHERE status='issued';`) pour comparer après.
3. Choisir la **date de lancement** (le jour même de l'allumage, voir partie 2) et décider des points de la partie 4 (le délai de paiement n'a plus à être saisi : 30 jours par défaut, voir la section en fin de document).
4. Le propriétaire est joignable : il confirmera les factures « à confirmer » une à une.

**B. Allumage (personne qui gère le serveur, coupure d'une minute environ)**
1. Poser dans l'environnement du service : `AFFAIRES_PAIEMENTS_ENABLED=1` et `AFFAIRES_PAIEMENTS_LANCEMENT=AAAA-MM-JJ` (la date du jour).
2. Redémarrer le service. Au démarrage, `init()` fait le rattrapage (si la date est dans la fenêtre).
3. Contrôles dans la base : une ligne d'audit `paiements_migration` ; le marqueur `paiements_migration_6_mois` ; `SELECT origin, paid, COUNT(*) FROM invoice_payments GROUP BY 1,2;` (présumées payées = factures de plus de 6 mois avant le lancement ; à confirmer = les autres) ; le nombre de factures émises n'a pas bougé.

**C. Vérifications à l'écran (connecté)**
1. « Mandats & prévisionnel » → détail des mandats : boutons **Clôturer l'affaire** et filtre Affaires en cours / clôturées / toutes ; première page identique à avant (aucune affaire n'est clôturée au départ).
2. **Paiements des factures** (`/paiements`) : une facture à confirmer s'affiche à la fois ; les anciennes sont « payées (présumée) » ; compter qu'elles correspondent aux factures de plus de 6 mois.
3. Première page, « À traiter » : « N factures à confirmer » ; et, si une facture non payée a plus de 30 jours (délai par défaut), une ligne « En retard » (voir la section « 30 jours par défaut »).
4. **Pop-up d'impayés** à la connexion suivante si au moins une facture non payée a dépassé son échéance (30 jours par défaut) ; il peut être précédé du pop-up QR-facture, puis du pop-up sauvegarde.
5. Un message rouge « Dépassement à examiner » (s'il existe) montre le bouton **Confirmer** ; le message orange « Réalisé > commandé » aussi.
6. Les factures déjà émises s'ouvrent et leur PDF est identique à avant (le PDF figé n'est pas touché).
7. Sur une facture de test (ou une vraie, avec l'accord du propriétaire) : vérifier l'échéance et l'origine du délai affichées, modifier le délai, enregistrer ; ne télécharger la relance PDF que sur une facture réellement échue.
8. Si l'un de ces points échoue : retour arrière (ci-dessous).

**D. Retour arrière en éteignant le drapeau (le plus simple, recommandé)**
1. Retirer `AFFAIRES_PAIEMENTS_ENABLED` (ou la mettre à autre chose que `1`) et redémarrer. Aucune route `/paiements`, `/affaire/…`, `/quittance/…`, `/impayes/…`, `/facture/…/relance.pdf` ne répond plus (404) ; plus de pop-up ; plus de ligne « À traiter » ; les affaires clôturées réapparaissent en première page (tout est « en cours » drapeau éteint) ; les messages rouges et orange redeviennent tels quels (le « confirmé » gris n'est plus pris en compte).
2. **Que devient ce qui a été saisi ? Rien n'est supprimé.** Les lignes de `invoice_payments`, `warning_confirmations`, les clôtures (`affaire_closed_*`), les délais de paiement, les clés `settings` restent en base, simplement ignorées. Si on rallume plus tard : tout est retrouvé, les confirmations aussi, et le rattrapage des 6 mois **ne se rejoue pas** (marqueur déjà posé).
3. Ce qui est perdu pendant l'arrêt : rien, mais les paiements et clôtures **saisis après** l'extinction ne sont pas possibles (l'écran n'existe plus), et les factures émises entre-temps resteront « à confirmer » au rallumage (pas de présomption, partie 2).

**E. Retour arrière complet (structure retirée) — à éviter sauf nécessité, base arrêtée et sauvegardée**
- `DROP TABLE invoice_payments; DROP TABLE warning_confirmations;`
- `ALTER TABLE projects DROP COLUMN affaire_closed_at; … affaire_closed_by; … affaire_closed_note; … payment_days;`
- `DELETE FROM settings WHERE key='paiements_migration_6_mois' OR key LIKE 'impayes_rappel_dernier:%';`
- **Écart avec `docs/AFFAIRES-PAIEMENTS.md`** : sa liste de retour arrière oublie `projects.payment_days` (colonne ajoutée ensuite). Elle figure ci-dessus ; je n'ai pas modifié l'autre document (hors mission).
- `DROP COLUMN` demande SQLite 3.35 ou plus (3.45 ici, en local) ; **[non vérifié]** pour la version embarquée dans l'image de production.
- **Conséquences** : tous les paiements confirmés, clôtures, délais et confirmations de messages saisis sont **perdus** (seule la sauvegarde les garde). Les tables seront recréées vides au démarrage suivant, **même drapeau éteint**, sauf si l'ancienne version du code est remise. Les factures, saisies et PDF ne sont pas touchés (test `test_annulation_de_la_migration_ne_touche_pas_les_factures`). Les lignes d'audit restent.
- Si on rallume après un retour complet, pendant la fenêtre, la présomption se refait sur toutes les factures : attention.

## 4. Risques et points à décider

**Risques**
1. **Structure créée même éteint** : le simple déploiement de cette version modifie la base (additif). Un retour au code précédent est possible : **vérifié sur une base FICTIVE** (BILL-RC49-FINAL : rc48 démarre sur la base migrée, la lit, y écrit, ignore les tables et colonnes en plus, même après un allumage) ; **[non vérifié sur une copie réelle]**. Attention : une sauvegarde JSON faite par cette version n'est pas relisible par rc48 (voir partie 1).
2. **Date de lancement oubliée ou fausse** : sans elle, pas de rattrapage ; trop ancienne (plus de 14 jours), jamais. Comme le marqueur n'est pas posé quand il n'y a pas de rattrapage, un oubli se rattrape en posant la date dans la fenêtre. Après la fenêtre, plus de rattrapage possible sans modifier le code.
3. **Présomption irréversible sur le fond** : une facture présumée payée (mais en fait impayée) disparaît de la relance. Elle reste corrigeable à la main (« Corriger » → « finalement pas payée »), rien n'est caché : l'origine est notée.
4. **Pop-up à la connexion** : au plus un par semaine et par utilisateur, après le pop-up QR et celui de sauvegarde ; la date n'est écrite que quand il est montré. Un pop-up qui s'affiche sur un grand nombre de factures anciennes (cas « pas de présomption ») peut surprendre.
5. **Relance : lettre envoyée aux clients** : le PDF est à la demande, rien n'est envoyé automatiquement. Tester le texte avant le premier envoi réel.
6. **Écritures à la connexion** : la connexion écrit (rattrapage, pop-up). Deux connexions simultanées au démarrage : le marqueur et la contrainte unique protègent d'un doublon de ligne **[non vérifié sous forte concurrence]**.
7. **Tests** : 63 tests de la fonction annoncés verts ; je n'ai pas relancé la suite dans cette mission (mission de documentation, lecture seule).

**Points à décider**
1. **Quand allumer et quelle date de lancement** (le jour de l'allumage ; la date doit être posée avant ou avec le drapeau).
2. ~~Faut-il saisir un délai de paiement avant l'allumage ?~~ **Tranché par le propriétaire le 22/11 : 30 jours par défaut**, modifiable facture par facture ; rien à saisir avant l'allumage.
3. **Conserver la règle des 6 mois telle quelle** : strictement plus de 6 mois avant le lancement, date de paiement laissée vide, origine tracée.
4. **Clôture d'une affaire avec brouillon ou impayé en cours** : l'autoriser (actuel) ou bloquer ?
5. **Facture annulée par avoir total** : reste dans la liste « Paiements » (actuel). À garder ?
6. **Factures historiques (émises hors Time Billing)** : toujours hors périmètre ?
7. **Retour arrière** : confirmer que l'extinction du drapeau (partie 3-D) est la voie normale, et que le retrait de la structure (3-E) n'est jamais fait sans le propriétaire.
8. **Fichier de service de production** : qui vérifie que les deux variables y sont déclarées (même piège que pour la QR-facture) ?

## 30 jours par défaut (réponse du propriétaire du 22/11)

Le délai de paiement vaut **30 jours quand ni la facture ni le mandat n'en portent un** (BILL-AP-DELAI-30, voir `docs/AFFAIRES-PAIEMENTS.md`). Conséquence pour **le premier jour** : toute facture émise non payée de plus de 30 jours est en retard dès l'allumage. Sur la base du propriétaire (2 factures émises, avril 2026 et octobre 2026) : la facture d'avril est présumée payée (jamais relancée) ; celle d'octobre est « à confirmer » **et** en retard : « À traiter » affiche deux lignes (« En retard » avec « Relancer », « À confirmer » avec « Confirmer les paiements »), le pop-up de relance s'ouvre à la 3e connexion si les pop-up QR-facture et sauvegarde ont déjà été montrés, et chacun demande de vérifier d'abord que le client n'a pas déjà payé. Le propriétaire répond une fois (payée ou pas encore) et le message devient cohérent. Captures « premier jour » : `docs/captures-affaires-paiements/rc50/*-j1-*`.
