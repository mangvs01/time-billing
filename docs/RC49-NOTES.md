# Time Billing 9.2-rc49 — notes de version (préparée, NON déployée)

rc49 = rc48 (en ligne depuis le 20/11, commit `ab1d520`) + **trois choses** : le test des journaux sensibles (`0ff19d1`), les **écrans principaux plus rapides** (`3373c4e`, BILL-PERF) et le lot **« clôture d'affaires, paiements, relances, messages rouges confirmables »** (`396451d` … `c11fcd0`), **installé mais ÉTEINT**. Une seule mise en ligne ; l'allumage du lot est une étape à part, plus tard, avec votre accord (`docs/AFFAIRES-PAIEMENTS-ALLUMAGE.md`). Version annoncée : `9.2-rc49`. La fin d'année reste pour rc50 (autre dépôt, non touché ici).

Préparation du 22/11/2026 (BILL-RC49-FINAL) sur le commit `c11fcd0` + les modifications non commitées listées en fin de document. Rien n'est commité, rien n'est déployé.

---

# A. Pour le propriétaire (en clair)

## Ce qui change le jour de la mise en ligne
1. **Les écrans principaux vont environ deux fois plus vite** (tableau de bord, saisie, mandats, factures, paramètres). C'est la seule chose que vous verrez.
2. **Rien d'autre ne change à l'écran.** Nous l'avons vérifié page par page : première page, liste des mandats, liste des factures, fiche d'un mandat, éditeur d'une facture, historique… sont identiques à ce qu'ils étaient avant le lot « paiements » (même texte, mêmes chiffres), et les PDF de factures sont identiques à l'octet. Vos factures déjà émises ne sont ni lues ni réécrites.
3. **Rien à faire de votre côté**, sauf donner le GO.

## Ce qui est installé mais éteint
Le lot « affaires / paiements » est dans l'application mais **débranché** (un interrupteur absent = éteint). Au premier démarrage, l'application ajoute simplement à la base des « tiroirs » vides (deux tables vides, quatre colonnes vides sur les mandats, trois index pour aller plus vite) ; **aucune de vos données n'est touchée, déplacée ni lue différemment** (vérifié sur une base fictive, voir B). Tant que l'interrupteur reste éteint, il n'y a aucun nouvel écran, aucune nouvelle fenêtre, aucun nouveau message.

## Ce que fera l'allumage (plus tard, étape à part)
- Une page **« Paiements des factures »** : pour chaque facture émise, « payée » ou « pas payée ». Au lancement, les factures émises **il y a plus de 6 mois** sont **présumées payées** (une seule fois ; la date de paiement n'est jamais inventée, on garde la mention « présumée »). Les autres sont « à confirmer », une par une.
- Un bouton **« Clôturer l'affaire »** sur chaque mandat (et un filtre en cours / clôturées) ; une affaire clôturée sort de la première page mais reste consultable, et peut être rouverte.
- Un **délai de paiement** (par mandat ou par facture) : l'échéance s'affiche ; une facture non payée après l'échéance reçoit une **lettre de relance en PDF** (à envoyer vous-même, rien ne part automatiquement) et un rappel à la connexion, au plus **une fois par semaine**. ~~Sans délai saisi : aucune relance.~~ (Remplacé le 22/11 par la réponse du propriétaire : 30 jours par défaut, voir la fin de ce document.)
- Les messages **rouges** (« Dépassement à examiner ») et **orange** (« Réalisé > commandé ») deviennent **confirmables** : un bouton « Confirmer » (avec un motif facultatif) les grise ; ils redeviennent rouges ou orange si la situation s'aggrave.
- **Les factures émises et leurs PDF ne sont jamais modifiés** par ce lot.

## Retour arrière
- **Avant l'allumage** (rc49 en ligne, lot éteint) : revenir à rc48 en restaurant la **sauvegarde faite juste avant la mise en ligne** (procédure habituelle `procedure/90-rollback.sh`) — c'est la voie sûre. Redémarrer simplement l'ancien code sur la base de rc49 fonctionne aussi (vérifié : il lit tout, y écrit, ne casse rien ; les tiroirs vides sont ignorés) mais **une sauvegarde « JSON » faite par rc49 n'est pas relisible telle quelle par rc48** (voir B, § Retour arrière) : en cas de retour, on part de la sauvegarde d'avant mise en ligne.
- **Après l'allumage** : on **éteint l'interrupteur** et on redémarre ; rien n'est supprimé (paiements confirmés, clôtures, délais restent en base, ignorés) ; si on rallume, tout est retrouvé et la règle des 6 mois ne se rejoue pas.

## Les 8 décisions à prendre — **aucune n'est nécessaire pour mettre rc49 en ligne**, elles ne servent qu'à l'allumage
| # | Décision | Recommandation |
|---|---|---|
| 1 | **Quand allumer, avec quelle date de lancement ?** (le jour de l'allumage sert de repère pour « plus de 6 mois ») | Quelques jours après la mise en ligne de rc49, si tout va bien, un jour ouvré où vous êtes joignable ; date de lancement = ce jour-là, posée en même temps que l'interrupteur. |
| 2 | **Saisir un délai de paiement avant d'allumer ?** | **Tranché le 22/11 : 30 jours par défaut**, modifiable facture par facture ; rien à saisir avant l'allumage (voir la fin de ce document). |
| 3 | **Garder la règle « plus de 6 mois = payée » telle quelle ?** (strictement plus de 6 mois avant le lancement, date de paiement laissée vide, origine tracée) | Oui. |
| 4 | **Clôturer une affaire qui a encore un brouillon ou un impayé ?** (aujourd'hui : autorisé) | Garder « autorisé » : la clôture se rouvre en un clic et rien n'est perdu. |
| 5 | **Une facture annulée par un avoir total reste-t-elle dans la liste « Paiements » ?** (aujourd'hui : oui) | Oui, pour la traçabilité (elle apparaît comme compensée, sans relance). |
| 6 | **Les factures anciennes émises hors Time Billing entrent-elles dans ce suivi ?** (aujourd'hui : non) | Non, hors périmètre ; à reprendre plus tard si besoin. |
| 7 | **Retour arrière : confirmer que « éteindre l'interrupteur » est la voie normale, et que retirer les tiroirs de la base n'est jamais fait sans vous ?** | Oui aux deux. |
| 8 | **Qui vérifie, avant l'allumage, que le serveur transmet bien les deux réglages à l'application ?** (même piège que la QR-facture, voir C) | La personne qui gère le serveur, avec le contrôle écrit en C, **dès la mise en ligne de rc49** (on voit tout de suite si les deux lignes sont arrivées, lot éteint). |

---

# B. Détail technique (vérifications faites)

## Ce que la mise en ligne change dans la base (automatique au démarrage, `app.init()`)
| Quoi | Détail |
|---|---|
| 3 index de lecture | `idx_entries_project_date` (`entries(project_id, work_date)`), `idx_invoices_project_status` (`invoices(project_id, status, period_to)`), `idx_audit_event` (`audit(event)`) — écrans plus rapides. |
| 2 tables vides | `invoice_payments`, `warning_confirmations` (`CREATE TABLE IF NOT EXISTS`). |
| 4 colonnes vides de `projects` | `affaire_closed_at`, `affaire_closed_by`, `affaire_closed_note`, `payment_days` (`ALTER TABLE … ADD COLUMN`, sans `NOT NULL`). |
| Rien d'autre | Aucun déclencheur ajouté, aucune ligne modifiée, aucune ligne d'audit, aucun marqueur dans `settings`, **drapeau éteint**. |

**Durée de création des 3 index** (sous verrou d'écriture, pendant le démarrage qui est déjà la coupure du déploiement) — mesurée le 20/11/2026 sur base FICTIVE, SQLite sur disque mémoire : ≈ 0,1 s à ×3 de l'échelle 1 (9 000 saisies / 1 800 factures / 40 000 lignes d'audit), ≈ 0,8 s à ×30 ; l'horloge de la machine, alors saturée, n'est pas une mesure. Les 2 tables et 4 colonnes se créent en quelques millisecondes. Non mesuré : la base réelle (interdit ici) ; **à chronométrer lors de la répétition sur la copie de production** (premier démarrage sur la copie).

## Répétition sur copie fictive : `outils/repeter_migration_rc49.py` — **48 vérifications, 0 échec**
Commande : `/root/venvs/rc25-test-venv/bin/python -I outils/repeter_migration_rc49.py` (dossier jetable sous `/tmp`, ~80 s). La base fictive est construite PAR le code rc48 (`git archive ab1d520`), remplie (mandat, factures émises dont une de plus de 6 mois, brouillons, avoir, adresses, saisies), puis migrée par le code de ce dépôt sur une copie. Ce que la répétition prouve :
- **(a) Additif uniquement** : exactement 2 tables et 4 colonnes (toutes dans `projects`, sans `NOT NULL`) et 3 index de plus, aucun déclencheur ; rien de retiré ; chaque colonne d'avant garde nom, type, défaut, clé et place.
- **(b) Rien de modifié** : le contenu de toutes les colonnes d'avant des 25 tables d'avant est identique (journal d'audit et PDF figés compris), même nombre de lignes dans chaque table ; les 2 factures émises ont les mêmes numéros et des PDF figés identiques à l'octet ; les déclencheurs d'origine protègent toujours les factures émises ; aucun mandat n'a de clôture ni de délai.
- **(c) Drapeau éteint = aucune écriture** : tables du lot vides, aucune ligne d'audit « paiements_migration », aucun marqueur, journal au même nombre de lignes — **même avec une date de lancement posée mais le drapeau à « 0 »**. **Témoin** (drapeau allumé + date du jour) : le rattrapage écrit bien (1 « présumée payée », 1 « à confirmer », 1 ligne d'audit, 1 marqueur), **sans toucher aucune table d'avant** (factures, lignes, PDF figés, mandats, saisies) : les contrôles (c) ne sont donc pas aveugles.
- **(d) Idempotent** : un 2e démarrage, puis un 3e avec une valeur qui n'allume pas, ne changent rien (toutes colonnes de toutes les tables, objets, texte SQL).
- Contrôle de schéma (`rc19_problems`) vert ; les 3 requêtes visées utilisent les index ; protections de rc48 intactes (doublon d'adresse, avoir sur demi-centime) ; une base neuve rc49 a les mêmes objets, tables et colonnes qu'une base rc48 migrée.

### Retour arrière rc49 → rc48 (le point « [non vérifié] » du plan d'allumage, partie 4 risque 1, est maintenant vérifié sur copie FICTIVE ; la vraie base reste à contrôler sur copie)
- **(e) Le code rc48 démarre sur la base migrée, ne change rien** (tables d'avant identiques ; tables et colonnes du lot toujours là, intactes), **la lit** (14 pages principales + les 2 PDF figés répondent 200, PDF servis identiques à ceux figés, sauvegarde JSON produite) et **y écrit** (nouveau mandat et nouvelle saisie par les formulaires ; les colonnes du lot restent vides). Même résultat sur une base **après allumage** (paiements, clôture d'affaire, délai, confirmation déjà écrits) : rc48 démarre, lit, écrit, et ne touche pas aux lignes du lot (elles sont ignorées).
- `outils/retour_rc47.py base` (retour jusqu'à rc47) fonctionne sur une base rc49 (simulation, puis `--oui`) ; il **ne retire ni les 3 index ni les tables et colonnes du lot** (rc47 démarre dessus : vérifié) ; données identiques ensuite, tables du lot comprises.
- **⚠ Constat nouveau (sauvegarde JSON)** : **rc48 REFUSE une sauvegarde JSON faite par rc49** (« table inconnue : invoice_payments ; projects : colonnes inconnues […] », y compris lot éteint : les tables sont vides mais présentes). Le refus est propre (rien n'est restauré). **Contournement vérifié** : la même sauvegarde « allégée » (retirer du JSON `tables.invoice_payments`, `tables.warning_confirmations`, ces deux noms de `meta.row_counts` et les 4 clés du lot de chaque ligne de `tables.projects`) est restaurée par rc48 avec des données d'avant identiques (`alleger_json` dans l'outil de répétition). La voie normale de retour reste la **restauration de la sauvegarde d'avant mise en ligne** (fichier SQLite, `procedure/90-rollback.sh`), qui ne passe pas par le JSON. *(Ceci remplace l'ancienne phrase de ces notes, devenue fausse : « une sauvegarde JSON faite par rc49 est restaurée telle quelle par rc48 » ne valait que pour rc49 sans le lot.)*
- **Sens inverse** (le point « [non vérifié] restauration croisée » du plan d'allumage) : une sauvegarde JSON faite par rc48, **restaurée par rc49**, recrée les 2 tables du lot **vides** ; rien n'est présumé payé ; données d'avant identiques (vérifié). Une sauvegarde faite par rc49 est restaurée telle quelle par rc49, tables du lot comprises.
- Pour retirer les 3 index si on le veut : `DROP INDEX idx_entries_project_date; DROP INDEX idx_invoices_project_status; DROP INDEX idx_audit_event;` (sans risque). Retrait de la structure du lot : seulement base arrêtée et sauvegardée, jamais sans le propriétaire (`docs/AFFAIRES-PAIEMENTS-ALLUMAGE.md`, partie 3-E).
- `outils/repeter_migration_rc48.py` reste la répétition de rc48 (valable au commit `ab1d520`) : ne pas la relancer pour rc49.

## « Drapeau éteint = rien de visible » : test `tests/test_ap_drapeau_eteint_rendu.py`
- Le test rend, avec le code actuel et le drapeau absent (puis à « 0 » avec une date de lancement posée), 17 écrans (les 6 onglets de l'écran principal dont la première page, fiches de mandat dont un en dépassement, éditeur et confirmation d'émission d'un brouillon, pages d'avoir, historique, adresses, saisies, calendrier, santé) et 4 PDF (3 factures émises figées, 1 brouillon) sur un jeu de données fictif et une horloge figée, et les compare au rendu du **code d'avant le lot** (commit `5daeed2`, produit une fois par `tests/fixtures/rendu_avant_lot/scenario.py` ; références compressées dans `tests/fixtures/rendu_avant_lot/avant/`, donc indépendantes de l'historique git). Seul le numéro de version est neutralisé.
- Exigence : **corps de page identique à l'octet** ; PDF d'empreinte identique (même drapeau allumé : un PDF figé ne dépend pas du drapeau) ; la feuille de style ne fait que gagner des règles, chacune visant une classe que seul le suivi allumé produit (aucune n'est présente dans la page éteinte). Essai témoin drapeau allumé : la comparaison voit bien la différence (lien « Paiements des factures », blocs de confirmation).
- **Ce que ce test a trouvé** : drapeau éteint, 6 pages (les 6 onglets de l'écran principal) différaient par des **retours à la ligne** que le gabarit `app/templates/_quittance.html` ajoutait autour des badges rouge/orange (sans effet visible attendu, mais pas « identique »). **Corrigé** par le retrait de deux retours à la ligne dans le gabarit ; le test échoue avec l'ancien gabarit et passe avec le nouveau (vérifié). Il reste, drapeau éteint, quelques règles de style inertes en plus dans la feuille de style (aucun élément de la page ne porte leurs classes).

## Tests
Suite complète en parallèle (`/root/venvs/rc25-test-venv/bin/python -I outils/run_tests_parallel.py`) le 22/11/2026 : **1391 tests, OK (expected failures=5)**, 458,5 s d'horloge (machine chargée par d'autres travaux ; 239 s de calcul) ; limites du shell documentées dans `docs/TESTS-ATTENDUS.md`. Détail : 1384 tests au commit `c11fcd0` + 7 nouveaux (`tests/test_ap_drapeau_eteint_rendu.py` : 5 de rendu, 2 de transmission des variables au conteneur). Les tests de version attendent `9.2-rc49`.

---

# C. Comment `AFFAIRES_PAIEMENTS_ENABLED` et `AFFAIRES_PAIEMENTS_LANCEMENT` arrivent à l'application (même piège que la QR-facture)

**Chemin réel** (lu dans `procedure/40-deploy.sh`, `procedure/rotate-secrets.sh`, `procedure/docker-compose.prod.yml`, `Dockerfile`) :
1. La valeur s'écrit dans le fichier de secrets du serveur, `$ROOT/.env` (production : `ROOT=/opt/time-billing-v9`, mode 600). Rien dans le dépôt ne l'y met ; `rotate-secrets.sh` n'y écrit que `APP_USER`, `APP_PASSWORD_HASH`, `SECRET_KEY`, `COOKIE_SECURE`, `TRUST_PROXY`, `SESSION_HOURS`, `TB_CONTAINER`, `TB_PORT`.
2. `docker compose` lit ce `.env` seulement pour **remplacer les `${…}` du fichier compose** : il n'y a pas de `env_file:`. **Seules les variables listées une à une sous `environment:` entrent dans le conteneur.** Le `Dockerfile` ne les pose pas.
3. **Il manquait ces deux lignes** dans `docker-compose.yml`, `procedure/docker-compose.prod.yml` et `procedure/docker-compose.staging.yml` : une valeur écrite dans `.env` n'arrivait donc jamais à l'application (le drapeau serait resté éteint, sans aucune erreur). **Corrigé dans ces trois fichiers du dépôt** : `AFFAIRES_PAIEMENTS_ENABLED: ${AFFAIRES_PAIEMENTS_ENABLED:-}` et `AFFAIRES_PAIEMENTS_LANCEMENT: ${AFFAIRES_PAIEMENTS_LANCEMENT:-}` (valeur vide par défaut = éteint, sans date). Un test (`TransmissionAuConteneur`) vérifie la présence, l'unicité et la valeur par défaut vide de chaque ligne dans les trois fichiers.
4. L'application lit `os.environ` : le drapeau à chaque requête (`affaires_paiements.enabled()`), la date de lancement au démarrage et à la connexion.

**Trois points que la personne qui gère le serveur doit vérifier — je ne peux pas le faire ici (rien sous `/opt`, pas de Docker, pas de réseau) :**
- **Quel fichier compose est installé ?** `procedure/prod.conf` désigne `COMPOSE_TEMPLATE=/root/time-billing-v9-rc10-20261004/procedure/docker-compose.prod.yml`, un dossier **qui n'existe pas sur la machine de préparation** ; `40-deploy.sh` copie CE fichier vers `$ROOT/docker-compose.yml`, pas celui du dépôt ni celui de la copie figée `9.2-rc49-<sha>`. Avant la mise en ligne : s'assurer que le fichier désigné par `COMPOSE_TEMPLATE` **est** (ou est remplacé par) `procedure/docker-compose.prod.yml` de rc49, sinon les deux variables n'arriveront pas. Contrôle simple après le déploiement, lot éteint : `docker exec time-billing-v9 env | grep AFFAIRES_PAIEMENTS` doit montrer les deux noms **avec une valeur vide** (comportement attendu de Docker Compose, non exécuté ici ; si rien ne sort, la transmission manque : ne pas allumer).
- **Un redéploiement efface ce qu'on a ajouté à la main dans `.env`.** `40-deploy.sh` fait `mv .env.<tag> .env` : le `.env` est remplacé par celui que `rotate-secrets.sh` vient de générer, qui ne contient ni `QR_BILL_ENABLED` ni les variables du lot. Toute ligne d'allumage (QR comprise) doit être **remise après chaque redéploiement** qui passe par `rotate-secrets.sh`.
- **Redémarrer = recréer le conteneur** (`docker compose up -d` depuis `$ROOT`), pas `docker restart` : Docker Compose ne relit `.env` qu'à la création du conteneur (comportement standard, non exécuté ici). La coupure reste d'environ une minute.

Procédure d'allumage détaillée : `docs/AFFAIRES-PAIEMENTS-ALLUMAGE.md` (partie 3), à lire avec ce qui précède.

---

# D. Fichiers de cette préparation (non commités)
- `outils/repeter_migration_rc49.py` (répétition étendue au lot, 48 vérifications) ;
- `tests/test_ap_drapeau_eteint_rendu.py`, `tests/fixtures/rendu_avant_lot/` (scénario + 21 références compressées) ;
- `app/templates/_quittance.html` (deux retours à la ligne retirés : drapeau éteint, pages identiques à l'octet à l'exception de la feuille de style) ;
- `docker-compose.yml`, `procedure/docker-compose.prod.yml`, `procedure/docker-compose.staging.yml` (transmission des deux variables) ;
- `docs/RC49-NOTES.md` (ce document), `docs/RC49-POUR-LE-PROPRIETAIRE.md`, `docs/AFFAIRES-PAIEMENTS-ALLUMAGE.md` (mises à jour ciblées).

## Relancer `outils/preparer_release.py <sha final> rc49` sur le commit réellement figé
Rien n'est commité ni déployé par cette préparation ; le commit final devra inclure les fichiers de la section D. Les points de rc48 restent valables (`docs/RC48-NOTES.md` : contrôle de la COPIE de production par `outils/controle_copie_rc48.py`, adresses « jumelles »).

## Formulation à reprendre pour le message du commit de rc49
« chore(billing): 9.2-rc49 = écrans principaux plus rapides (3 index de lecture, formats mémoïsés, aucun résultat changé) + lot affaires/paiements installé ÉTEINT (2 tables et 4 colonnes vides ; drapeau éteint : pages identiques à l'avant-lot, PDF identiques) ; migration répétée sur copie fictive (48 contrôles) ; variables du lot transmises au conteneur » — et non « écarts post-facturation sans relire tout le journal », qui laisserait croire à un nouveau calcul.

## 30 jours par défaut (réponse du propriétaire du 22/11)

Après la mise en ligne de rc49 (lot éteint), le propriétaire a répondu à la question « Une facture sans délai saisi : que faire ? » : **30 jours par défaut**, relance après 30 jours, délai modifiable facture par facture. Intégré par BILL-AP-DELAI-30 (code après rc49, **pas** dans rc49 lui-même, qui reste tel que livré : drapeau éteint = rendu identique, `tests/test_ap_drapeau_eteint_rendu.py` vert sans toucher à ses références). Les phrases ci-dessus qui disaient « sans délai saisi : aucune relance » et « allumer d'abord sans délai » sont donc périmées. Détail : `docs/AFFAIRES-PAIEMENTS.md` (section « 30 jours par défaut ») et `docs/rapports/BILL-AP-DELAI-30.md`.
