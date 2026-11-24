# Fin d'année — répétition de la procédure de mise en production (BFA-REPET)

Date : 2026-11-19. Code : branche `campaign/billing-fin-annee`, dernier commit `d51bd8d` (F9) ; rien n'a été commité ni déployé. **Copie FICTIVE uniquement** : société, clients, factures et relevé UBS inventés (`tests/recette_fin_annee.py`), dossier temporaire privé (mode 0700) hors dépôt, supprimé à la fin. **Aucun conteneur, aucun port ni dossier de production (`/opt/time-billing-v9` jamais lu), aucun réseau externe, aucune donnée réelle.**

Rejouable : `/root/venvs/rc25-test-venv/bin/python -I outils/repetition_fin_annee.py [--sans-volume]` (≈ 30 s, code retour 0 = tout conforme). Tests rapides des constats : `tests/test_fin_annee_repetition.py` (5 tests, dans la suite).

## 1. Ce qui a été joué

Un **vrai serveur gunicorn** (mêmes options que le `CMD` du Dockerfile : 2 processus × 8 fils, `gthread`), lancé en local sur un port libre de 127.0.0.1, **arrêté et relancé à chaque étape** comme le serait le conteneur (variable d'environnement posée ou retirée à chaque démarrage, base de facturation et `fin-annee.db` dans le même dossier de données, chemin par défaut, `FIN_ANNEE_DB_PATH` non posé). Le client HTTP du script se connecte comme le propriétaire (cookie de session) et passe par les écrans, pas par les fonctions internes.

| Étape (numéros de la procédure) | Ce qui a été fait |
|---|---|
| **A** — départ (§ 2.2) | Base de facturation fictive (4 mandats, 20 factures émises avec copies figées, 1 avoir, 1 brouillon), drapeau **absent**. Empreinte métier **E0** (16 tables) + copie de référence ; PDF des 20 factures ; JSON `/backup` ; 6 requêtes `/fin-annee*` (GET, POST, OPTIONS, connecté ou non) ; menu ; fichiers du dossier. |
| **B** — activation (§ 2.3-2.6) | Arrêt, **redémarrage drapeau allumé**, création de `fin-annee.db`, droits, version du schéma ; **import** du relevé fictif (10 relevés mensuels, 85 mouvements) puis réimport ; rapprochement automatique et confirmé ; classement ; bilan d'ouverture, coût horaire, taux ; trésorerie ; « Et si ? » ; **tous les écrans** (11 pages + 1 POST + export Excel) ; 16 chiffres comparés à la vérité calculée à part. |
| **C** — sauvegardes (§ 3) | JSON de facturation ; JSON Fin d'année ; **restauration** par la commande de la procédure (version d'origine, puis corrigée) ; restauration refusée sur base non vide ; sauvegarde SQLite « quotidienne » (code de `backup-quotidien.sh`) sur `timebilling.db` **et** sur `fin-annee.db` (proposition) ; lecture des scripts pour les rétentions et les vérifications. |
| **D** — retour arrière (§ 4) | **D1** drapeau éteint, base laissée ; **D2** `schema.rollback` (+ `VACUUM`) sur une copie ; **D3** fichier supprimé → réactivation propre → restauration du JSON → redémarrage → nouveau JSON identique ; **D4** ancien code **9.2-rc46** (extrait du dépôt par `git archive`, aucun checkout) démarré sur les mêmes données, avec `fin-annee.db` présent et le drapeau encore posé. |
| **E** — bilan | Empreinte métier (`outils/empreinte_metier.py comparer`, rc 0), **empreinte stricte** (schéma complet + toutes les lignes de toutes les tables, hors sessions/audit), PDF, JSON `/backup`. |
| **F** — volume | Relevé annuel de **2 400 mouvements** (822 Ko, 12 relevés) importé, classé, tous écrans, sauvegardes. |

## 2. Résultat : la facturation avant / après

**98 contrôles, 0 échec.** (Quatre passages ; les deux premiers ont servi à trouver les défauts du § 4 et trois contrôles trop stricts ou faux du script lui-même, corrigés ; le dernier ajoute l'empreinte stricte.)

- **Empreinte métier E0 = empreinte finale** : « IDENTIQUES : toutes les tables métier (mêmes colonnes, mêmes lignes) » (16 tables, copies figées de factures et notes de crédit comprises, comparées par empreinte SHA-256 du PDF).
- **Empreinte stricte** : schéma complet (tables, index, déclencheurs) et toutes les lignes des 20 tables, 49 lignes, **identiques**. Seules ont bougé les tables transitoires, comme attendu : `audit` 4 → 11 lignes, `web_sessions` 1 → 6 (les connexions de la répétition).
- **Octet pour octet** : pendant **tout le parcours Fin d'année** (import, rapprochement, classement, grand livre, impôt, trésorerie, simulateur, export, 68 requêtes), `timebilling.db` a gardé **la même empreinte SHA-256 de fichier** (connexion déjà faite). Sur l'ensemble de la répétition, le fichier n'est pas identique octet pour octet (chaque connexion écrit une session et une ligne d'audit) : la comparaison pertinente est l'empreinte stricte ci-dessus.
- **PDF des 20 factures émises** : octet pour octet ceux de l'état de départ, à chaque étape (drapeau éteint, allumé, rééteint, ancien code, final) ; PDF identiques d'un appel à l'autre.
- **JSON `/backup`** : tables métier identiques à l'état de départ à chaque étape ; **aucune table `fin_*`** et aucun libellé bancaire dedans.
- **Taille de `timebilling.db`** : 344,0 Ko au départ, 344,0 Ko à la fin.
- **Chiffres de Fin d'année** : les 16 chiffres comparés (recette F8) sont identiques à la vérité calculée à part, **par HTTP et gunicorn** : bénéfice avant impôt 24 581,40 ; impôt estimé 4 114,09 ; compte UBS au 31.12 (normal) 54 331,40.

## 3. Mesures (machine d'essai ; fourchettes sur trois passages mesurés)

| Mesure | Valeur |
|---|---|
| Démarrage gunicorn, drapeau éteint / allumé (jusqu'à `/health` 200) | 0,56 – 1,92 s / 0,56 – 1,54 s |
| Arrêt propre (SIGTERM, 2 processus) | 1,0 – 1,3 s |
| `fin-annee.db` créé au démarrage, vide | 156 Ko, version 8, 19 tables `fin_*`, droits 0600 |
| Parcours complet (68 requêtes : import 85 mouvements, rapprochement, classement, grand livre, impôt, trésorerie, Et si ?) | 1,1 – 1,8 s |
| Écrans (année fictive) | 0,02 – 0,15 s chacun ; le plus lent : export Excel 0,12 – 0,15 s ; page « Plan comptable » 541 Ko |
| `fin-annee.db` après le parcours | 196 Ko (51 lignes de journal : codes et compteurs seulement) |
| JSON de sauvegarde de facturation | 147 Ko, 0,02 – 0,09 s |
| JSON de sauvegarde Fin d'année | 77 Ko (259 lignes, 17 tables), 0,02 – 0,03 s |
| Restauration du JSON dans une base neuve | 0,07 – 0,09 s |
| Sauvegarde SQLite en ligne + contrôles d'intégrité : `timebilling.db` / `fin-annee.db` | 0,01 – 0,02 s, 344 Ko / 0,01 – 0,02 s, 196 Ko |
| `schema.rollback` ; `VACUUM` | 0,03 – 0,09 s ; 0,03 – 0,05 s (fichier ramené à 4 Ko) |
| Ancien code 9.2-rc46, démarrage | 0,5 – 0,75 s |
| **Volume : 2 400 mouvements** (822 Ko, 12 relevés) | import 0,37 – 0,44 s (cohérent au centime) ; classement 0,29 – 0,32 s ; `fin-annee.db` 940 Ko ; JSON 1,50 Mo en 0,08 – 0,13 s ; sauvegarde en ligne 0,01 s, 940 Ko ; écrans 0,02 – 1,0 s |
| Page « Plan comptable » avec 2 400 mouvements | **12 Mo** de HTML (12 564 899 octets) en 1,0 s (voir § 5, point 1) |
| Page « Grand livre » avec 2 400 mouvements | 1,6 Mo en 0,24 s |

## 4. Défauts de la procédure trouvés et corrigés (`FIN-ANNEE-MISE-EN-PRODUCTION.md`)

1. **Moment de création de `fin-annee.db` (faux).** La procédure disait « à la première ouverture d'un écran ». En réalité, drapeau allumé, la base est **créée et migrée au démarrage** (`app/app.py` : `FIN_ENSURE()` à l'import), avant toute connexion. Conséquences ajoutées : le contrôle du redémarrage se fait dès le démarrage ; l'échec (dossier non inscriptible par l'uid 10001) est silencieux au démarrage et n'est signalé que par l'écran. Verrouillé par un test.
2. **Commande de restauration incomplète (dangereuse).** Lancée telle quelle, elle crée `fin-annee.db` en **0644** (lisible par tous les comptes de l'hôte) : seul le serveur pose `umask 077`. Remplacée par une commande `docker exec -i -u 10001:10001 … sh -c 'umask 077; python -c …' < sauvegarde.json` (JSON par l'entrée standard, système de fichiers du conteneur en lecture seule ; guillemets testés ; refus `base_non_vide` vérifié). Verrouillé par un test.
3. **Retour arrière niveau 2 : suppression des tables sans effacer le contenu.** Selon la bibliothèque SQLite, `schema.rollback` laisse les libellés et noms bancaires dans les pages libres du fichier (**reproduit** avec l'effacement sécurisé désactivé : 196 Ko encore lisibles ; avec le SQLite de la machine d'essai, qui l'active par défaut, ils disparaissent). Ajout d'un `VACUUM` (fichier ramené à 4 Ko, plus aucun libellé), vérifié dans les deux cas. Les niveaux 2 et 3 ne se font **que drapeau éteint** (sinon le démarrage recrée la base). Verrouillé par un test.
4. **Sauvegarde quotidienne de `fin-annee.db` : quatre oublis** (lecture des scripts, non exécutés) : dossier à part (le script `00-prerequis-bascule.sh` prendrait le dernier `*.db` de `quotidiennes/`), rétention dédiée (la ligne existante ne voit que `timebilling-*.db`), `verifier-sauvegarde.sh` inapplicable à ce fichier (contrôle équivalent proposé), cron de vérification à laisser tel quel.
5. **Compléments** : « Premier contrôle » (§ 2.4) réordonné ; § 4 : preuves jouées ; § 5 : journal d'accès contrôlé ; **nouveau § 7** : ce que la répétition ne peut pas prouver.

Vérifié sans correction : drapeau éteint = 404 pour GET, POST et OPTIONS, connecté ou non ; aucun onglet ; aucun fichier ; JSON `/backup` sans `fin_*` ; `backup-quotidien.sh` ne mentionne que `timebilling.db` (conforme au § 3) ; droits 0600 de `fin-annee.db` ; aucun `-wal`/`-shm` ; migration version 8 idempotente ; ancien code qui ignore le fichier et le drapeau ; journal d'accès de gunicorn (71 lignes) sans libellé, nom, IBAN ni saisie du simulateur ; `fin_journal` en codes et compteurs ; réimport reconnu sans doublon.

## 5. Points ouverts

1. **Page « Plan comptable » (`/fin-annee/comptes`) : 12 Mo de HTML pour 2 400 mouvements** (1,0 s ici). Sur un téléphone ou une connexion lente, c'est lourd, et le navigateur construit une page énorme. Non corrigé (code applicatif hors mission) ; proposition : paginer ou replier la liste des mouvements classés. À valider.
2. **Fichier de sauvegarde JSON de Fin d'année** : il contient les relevés en clair (constaté : libellés et noms des contreparties). À garder comme un relevé de banque ; décision déjà posée (§ 1 de la procédure) sur la sauvegarde distante.
3. **Lecture d'un vrai relevé UBS** et **exactitude fiscale** : non éprouvées (le relevé de la répétition est fictif, au format de la documentation).
4. Le **clone de recette** (`RUNBOOK-CLONE-ISOLE-RC25.md`) n'écrit pas l'interdiction de copier `fin-annee.db` (case du § 1 de la procédure toujours à cocher) ; non modifié (autre document, autre mission).
5. Les durées sont celles d'une machine d'essai avec peu de données ; le serveur réel (disque, charge) sera plus lent, sans changer l'ordre de grandeur.

## 6. Ce que la répétition ne prouve pas

Docker (`docker-compose.prod.yml` : la ligne `FIN_ANNEE_ENABLED` n'a pas été testée), droits du volume `./data` (uid 10001), système de fichiers en lecture seule, `/tmp` de 64 Mo, scripts `procedure/*.sh` (lus, pas exécutés), Caddy, sauvegarde distante, `90-rollback.sh` (la partie « image précédente » ; son principe — ne rien restaurer de la facturation — est prouvé par l'ancien code démarré sur les mêmes données). Voir § 7 de la procédure.

## 7. Décisions à faire valider

1. Appliquer les corrections de la procédure telles que rédigées (commande de restauration, `VACUUM`, dossier à part pour la sauvegarde de `fin-annee.db`).
2. Paginer la page « Plan comptable » avant l'activation ? (point 1 du § 5)
3. Mêmes décisions qu'avant, inchangées : sauvegarde distante incluant `fin-annee.db`, approbation de la modification de `backup-quotidien.sh`, relecture fiduciaire des données fiscales, feu vert d'activation.
