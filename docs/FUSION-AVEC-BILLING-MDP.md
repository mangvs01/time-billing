# Fusion de `campaign/billing-fin-annee` avec `campaign/billing-mdp` — analyse préparatoire

Mission BILL-FUSION-ANALYSE, 20/11/2026. **Analyse en lecture seule : aucune fusion, aucun commit, aucun changement de code.** Ce document est le seul fichier ajouté.
Méthode : `git merge-base`, `git diff --name-status` / `--stat` depuis la base commune, `git merge-tree --write-tree` (simulation de fusion sans toucher aux branches ni à l'arbre de travail), lecture des diffs de `app/app.py`, `app/templates/_sidebar.html`, `app/schema_checks.py`, `app/restore_service.py`, `procedure/`, `outils/`, des tests modifiés des deux côtés ; contrôle de syntaxe (`ast.parse`) de l'`app.py` fusionné lu par `git show`.

## 1. Résumé en dix lignes

- **Base commune : `c1aa397`** (9.2-rc46, « dernier commit avant le lot F0 »). `campaign/billing-fin-annee` (`c24fce0`) en est à **22 commits** ; `campaign/billing-mdp` (`b11a121`, 9.2-rc49 préparée) à **21 commits**.
- **Fichiers modifiés des deux côtés : 2 seulement** — `app/app.py` et `app/templates/_sidebar.html`. Tout le reste est disjoint (fin-annee : 453 fichiers, 47 113 lignes ajoutées, surtout `app/fin_annee/`, tests, captures ; mdp : 84 fichiers, 5 854 lignes ajoutées).
- **`git merge-tree` : 1 seul conflit réel**, dans `app/templates/_sidebar.html` (une seule ligne : le menu « Plus » du téléphone). `app/app.py` fusionne **sans conflit** (hunks disjoints) et l'`app.py` obtenu est syntaxiquement valide.
- **Aucune collision de migration.** Fin d'année vit dans une **base séparée** (`fin-annee.db`, versions de schéma 1 à 8 dans `fin_meta`) ; rc48/rc49 migrent la base de facturation **sans numéro de version** (`app.init()` idempotent). Les deux mondes ne partagent ni table, ni déclencheur, ni index, ni numéro.
- **Points qui ne sont pas des conflits Git mais qu'il faut traiter** : (a) `VERSION` reste « 9.2-rc49 » après fusion mais il faudra une nouvelle étiquette (rc50) ; (b) `FIN_ANNEE_ENABLED` n'est pas dans les fichiers compose (déjà connu, à faire à l'activation) ; (c) les documents et l'outil de répétition de Fin d'année parlent de « rc46 » ; (d) les poids des tests parallèles ne connaissent pas les tests Fin d'année.
- **Ordre recommandé** : déployer d'abord rc49 (déjà préparée) telle quelle ; puis fusionner `billing-fin-annee` **dans** `billing-mdp` sur une branche de fusion, drapeau éteint, étiquette rc50 (§ 5).

## 2. Ce que chaque branche a changé depuis `c1aa397`

| | `campaign/billing-fin-annee` | `campaign/billing-mdp` |
|---|---|---|
| Nature | Module **Fin d'année** (relevés UBS, rapprochement, plan comptable, grand livre, impôt, trésorerie, « Et si ? », PDF, aide), éteint par défaut (`FIN_ANNEE_ENABLED`) | rc47 → rc49 : mot de passe changeable (BMDP1), fenêtre de sauvegarde mensuelle (BSAV1), correctifs BILL-FC1 / BILL-FA1FT / BILL-RC48-FIX, QR-facture prête mais éteinte, perf des écrans (BILL-PERF), outils de release et de tests parallèles |
| Code applicatif touché | `app/app.py` (+ ~15 lignes), `app/calendar_service.py` (paramètre `extra`), `app/templates/_sidebar.html`, et **ajouts** : `app/fin_annee/**`, 9 gabarits `fin_annee*.html`, `_fin_annee_aide.html`, `_fin_annee_nav.html` | `app/app.py` (+ ~150 lignes), `address_service.py`, `billing_rules.py`, `credit_lines.py`, `restore_service.py`, `schema_checks.py`, `security.py`, `_sidebar.html`, `index.html` ; **ajouts** : `db_messages.py`, `line_guards.py`, `sauvegarde_rappel.py`, `mot_de_passe.html`, `_sauvegarde_rappel.html` |
| Base de facturation | **jamais écrite** (lecture `mode=ro` + `query_only`, un seul fichier : `paiements/facturation.py`) | tables/objets : `auth_credentials` (table), 3 index de perf, index `idx_billing_addresses_label_nocase`, déclencheurs `invoice_line_no_move_to_issued` et `credit_line_upd_*`, déclencheur `credit_lines_within_line` remplacé |
| Base séparée | `fin-annee.db` : `fin_*`, versions 1 → 8, retour arrière `schema.rollback` | aucune |
| `VERSION` | **inchangée (9.2-rc46)** | **9.2-rc49** |
| Procédure / compose | **aucune modification** de `procedure/` | `QR_BILL_ENABLED` ajouté aux deux compose ; `auth_credentials` ajouté aux listes de tables transitoires de `70-` et `90-` |
| Tests | 26 nouveaux modules Python (`tests/test_fin_annee*.py`, `recette_fin_annee*.py`, `fixtures_fin_annee*.py`) + ~60 fichiers de données fictives ; **1 fichier existant modifié** : `tests/test_empreinte_metier.py` (classe `EmpreinteFinAnnee` ajoutée) | 11 nouveaux fichiers ; 9 fichiers existants modifiés (`test_calendrier`, `test_functional`, `test_import`, `test_rc10`, `test_rc10_readonly`, `test_rc41_stc_gem`, `test_revue_rc40`, `test_ux_lot2`) |

Intersection des fichiers modifiés (`comm -12` des deux listes) : `app/app.py`, `app/templates/_sidebar.html`. Rien d'autre.

## 3. Conflits attendus, fichier par fichier

### 3.1 `app/templates/_sidebar.html` — **CONFLIT RÉEL (1 hunk)**

Le fichier tient en quelques lignes très longues ; Git travaille ligne par ligne.
- fin-annee modifie : la ligne 1 (ajout du bloc `<style id="finAnneeCss">` du pictogramme, **seulement** si `fin_annee_on()`), les lignes 4 et 5 (lien « Fin d'année » dans la barre latérale, versions « onglets JS » et « liens »), la ligne 7 (lien « Fin d'année » dans le menu « Plus » du téléphone).
- mdp modifie : la **ligne 7** uniquement (ajout du lien « Mot de passe » `/compte/mot-de-passe` dans le même menu « Plus », entre le bloc « Paramètres & sauvegardes » et le bouton « Thème sombre »).
- Les lignes 1, 4, 5 fusionnent seules ; **la ligne 7 est en conflit** (les deux côtés l'ont réécrite).

**Résolution proposée** : partir de la version fin-annee de la ligne 7 et y ajouter, au même endroit que mdp, le lien de mdp. Concrètement, dans le menu `navMoreMenu` :
1. après `<a href="/calendrier" …>Calendrier</a>` : `{% if fin_annee_on() %}<a href="/fin-annee" title="Fin d'année" …>Fin d'année</a>{% endif %}` (fin-annee) ;
2. puis le bloc `js_tabs / else` d'origine (inchangé) ;
3. puis, juste avant `<button type="button" class="themetoggle-m" …>` : `<a href="/compte/mot-de-passe" title="Changer mon mot de passe"{% if request.path=='/compte/mot-de-passe' %} class="active" aria-current="page"{% endif %}>Mot de passe</a>` (mdp).
Les deux ajouts sont indépendants : l'ordre entre eux n'a pas d'importance fonctionnelle.

**Vérifications après résolution** : (a) `tests.test_empreinte_metier` (`test_seule_difference_des_pages_est_le_lien_du_menu` : drapeau éteint = octet pour octet la page sans module, hors le lien et le bloc CSS) ; (b) `tests.test_bmdp1_mot_de_passe` (présence du lien dans « Plus ») ; (c) `tests.test_fin_annee_mobile` ; (d) une capture 390 px du menu « Plus » drapeau allumé (les deux liens présents, aucun débordement).

### 3.2 `app/app.py` — **fusion automatique, sans conflit ; à relire quand même**

Hunks de fin-annee : import `from app.fin_annee import web as fin_web` après `init()` ; fonction `cal_fin_annee()` avant `cal_page()` ; trois appels `cal.agenda(..., extra=cal_fin_annee(...))` ; `FIN_ENSURE=fin_web.register(APP, login_required, lambda: DB, VERSION, ENV_LABEL)` et son appel conditionnel.
Hunks de mdp : import élargi (ligne 9), `VERSION`, indexes de perf, table `auth_credentials`, `ensure_perf_indexes`/`line_guards.migrate` dans `init()`, `@rules.memo`, route `/compte/mot-de-passe`, fenêtre de sauvegarde au login, adresses, `restore_refusal_text`, etc.
Aucun hunk ne se chevauche (`git merge-tree` : « Auto-merging app/app.py », aucun marqueur). Points de **sémantique** à vérifier à la relecture (pas de textes en conflit, mais l'ordre compte) :
- `fin_web.register(...)` doit rester **après** la définition de `login_required` et de `VERSION` : c'est le cas dans l'arbre fusionné (`VERSION` ligne 20, `register` ligne ~700).
- Le `before_request` de Fin d'année (404 drapeau éteint) est enregistré **après** ceux de `security` (cross-site, etc.) : même ordre qu'avant pour fin-annee ; les tests `test_fin_annee*` (404 « même hors connexion », toutes méthodes) le prouvent : à relancer.
- `fr_chf` (utilisé par `ensemble_pdf.py`) est désormais mémoïsée (`@rules.memo`) : fonction pure, sans effet attendu ; couvert par `tests.test_fin_annee_pdf`.
- `calendar_service.agenda(..., extra=())` : mdp n'a pas modifié ce fichier ; `tests.test_calendrier` (modifié par mdp seulement pour la valeur de `VERSION`) doit rester vert.

### 3.3 Fichiers modifiés d'un seul côté — pas de conflit Git, mais effets croisés

| Fichier | Côté | Effet croisé à contrôler |
|---|---|---|
| `tests/test_empreinte_metier.py` | fin-annee | mdp modifie `outils/empreinte_metier.py` (ajoute `auth_credentials` à `HORS_COMPARAISON`) mais pas le test. La classe `EmpreinteFinAnnee` compare deux bases drapeau éteint / allumé : `auth_credentials` est hors comparaison dans les deux, donc neutre. À relancer. |
| `tests/test_calendrier.py`, `tests/test_rc41_stc_gem.py` | mdp | assertent `VERSION == '9.2-rc49'` (et `/health`). **Si la fusion porte une nouvelle étiquette, ces assertions suivent** (§ 4.1). |
| `tests/test_import.py` (mode rapide `RC25_FAST`, `fill_once`) | mdp | Les tests Fin d'année n'héritent pas de ce `Base` (ils utilisent `tests.test_qr_bill_option.Option` et leur propre `Base`) ; le mode rapide est inactif par défaut. Sous `run_tests_parallel.py` il est actif (`RC25_FAST=1`) : lancer **la suite complète en parallèle** pour le vérifier (§ 5, étape 5). |
| `app/restore_service.py`, `app/schema_checks.py` | mdp | N'agissent que sur la base de facturation ; le JSON `/backup` et `fin-annee.db` restent séparés (conception F8). Aucune interaction. |
| `procedure/70-…`, `90-…`, compose | mdp | Voir § 4.3 : le compose ne passe pas `FIN_ANNEE_ENABLED`. |

Tout le reste (`app/fin_annee/**`, gabarits `fin_annee*`, tests, fixtures, captures, docs, outils de capture) est **ajouté d'un seul côté** : aucune collision de nom entre les deux listes (vérifié par l'intersection vide).

## 4. Risques (sans conflit textuel)

### 4.1 Numéros de version
- `VERSION` : fin-annee garde « 9.2-rc46 », mdp « 9.2-rc49 ». Après fusion Git, **`VERSION` vaut « 9.2-rc49 »** (la ligne n'est modifiée que d'un côté). Livrer la fusion sous « rc49 » serait faux (rc49 = le commit `b11a121`) : **prévoir rc50**.
- Modification nécessaire pour rc50 (au moment du commit de version, pas dans cette analyse) : `app/app.py` (`VERSION`), `tests/test_calendrier.py:594` et `tests/test_rc41_stc_gem.py` (assertions de version). Les fixtures de `tests/test_preparer_release.py` utilisent des numéros fictifs : à ne pas toucher.
- `outils/preparer_release.py` exige que `VERSION` du commit = « 9.2-rcNN » demandé et refuse une étiquette non postérieure à la conf précédente : `prod-rc49.conf` → `prod-rc50.conf` sera produit normalement.
- `outils/repeter_migration_rc49.py` et `repeter_migration_rc48.py` sont **datés** (ils vérifient la version « 9.2-rc49 » / « 9.2-rc48 » et le jeu exact d'objets) ; les notes rc49 précisent déjà de ne pas les relancer pour une autre version. Pour rc50 : **la migration de la base de facturation est la même que rc49** (aucun objet de plus : Fin d'année ne touche pas cette base) ; il faut un `repeter_migration_rc50.py` calqué sur celui de rc49 (attend `VERSION == 9.2-rc50`, mêmes objets que rc49), ou documenter qu'aucune répétition de schéma n'est nécessaire (justification : empreinte de schéma identique, voir `tests.test_empreinte_metier`).

### 4.2 Migrations, déclencheurs, schéma
- **Base de facturation** : seul mdp la fait évoluer (rc48 : `auth_credentials` à rc47→rc48, index NOCASE des adresses, déclencheurs de lignes et d'avoirs ; rc49 : 3 index). Fin d'année **ouvre cette base en lecture seule** (`mode=ro`) : l'ajout de tables, d'index ou de déclencheurs ne l'affecte pas, et un déclencheur ne s'exécute pas sur une lecture. Il lit `invoices`/`invoice_snapshots`/etc. dont aucune colonne n'a changé côté mdp (aucun `ALTER` dans la liste des changements de mdp).
- **Base séparée** : `fin-annee.db` en version 8 ; rc48/rc49 ne la connaissent pas (le fichier est ignoré du code sans le module, vérifié par la répétition du niveau 4 de `docs/FIN-ANNEE-REPETITION.md`). **Pas de numéro à réconcilier** : l'une est numérotée (`fin_meta.schema_version`), l'autre non.
- **Garde de schéma de mdp** (`schema_checks.rc19_problems`) : vérifie par nom/table/texte les objets de **facturation** ; elle ne regarde ni `fin_*` ni `fin-annee.db`. Aucun faux « voyant rouge » attendu. À vérifier tout de même : `tests.test_schema_checks*` (si présents) verts après fusion.
- **Empreinte métier (G4)** : `outils/empreinte_metier.py` ne compare que les tables métier de la base de facturation ; les `fin_*` n'y figurent pas (test `test_base_de_facturation_sans_aucune_table_fin_dans_les_deux_etats_et_fichier_separe`). Après fusion, l'empreinte d'une base rc49 et d'une base rc50 **drapeau éteint** doit être identique à `auth_credentials`/audit près (déjà hors comparaison).
- **Retour arrière** : fusion drapeau éteint → rc50 se comporte comme rc49 (octet pour octet sur les pages, PDF, contrôles ; propriété prouvée à rc46 par `EmpreinteFinAnnee`, **à rejouer sur la base rc49** car les pages ont changé de côté mdp — c'est précisément le test qui réagira à la fusion).

### 4.3 Procédure et infrastructure (hors conflit)
- `procedure/docker-compose.prod.yml` et `…staging.yml` : mdp a ajouté `QR_BILL_ENABLED` ; **ni l'un ni l'autre côté** n'a ajouté `FIN_ANNEE_ENABLED`. Sans cette ligne le drapeau n'atteint jamais le conteneur et le module reste éteint, quoi que dise le `.env`. À ajouter **au moment de l'activation** (étape 3 de `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md`), pas à la fusion : la fusion est livrée drapeau éteint. Pas de conflit futur : on ajoute une ligne voisine de celle de `QR_BILL_ENABLED`.
- `procedure/*.sh`, `backup-quotidien.sh`, `20-backup.sh` : inchangés par fin-annee ; **`fin-annee.db` n'est ni sauvegardée ni promue ni restaurée** par ces scripts (déjà documenté § 3 de la mise en production) ; `70-promouvoir-base-staging.sh` et `90-rollback.sh` de mdp n'ont pas besoin de la connaître (elles ne copient que `timebilling.db`).
- **Deux « rappels de sauvegarde »** coexisteront : la fenêtre mensuelle de mdp (BSAV1, sauvegarde JSON de **facturation**) et le bouton « Télécharger la sauvegarde Fin d'année » (F8, JSON **à part**). Aucun conflit technique ; point d'information pour le propriétaire (la fenêtre mensuelle ne parle pas de `fin-annee.db`).
- Dépendances : `requirements.txt` identique des deux côtés (Flask 3.1.3, openpyxl 3.1.5, reportlab 4.4.1, gunicorn 23.0.0) ; aucune nouvelle dépendance de part et d'autre.

### 4.4 Tests et durée
- Les nouveaux tests Fin d'année ne figurent pas dans `outils/run_tests_parallel_poids.json` : le répartiteur retombe sur la taille du fichier (valeur approximative). Prévoir un `--write-weights` après la première suite complète fusionnée pour équilibrer les lots (`docs/TESTS-DUREE.md`). Les tests lourds (`test_fin_annee_perf`, 5 000 mouvements ; `test_fin_annee_grandlivre`, `test_fin_annee_impot`) allongeront la suite (rc49 : 1 304 tests en 253 s ; fin-annee ajoute plusieurs centaines de tests, durée à mesurer).
- `outils/preparer_release.py` relance la suite complète en parallèle sur une copie jetable et exige « Ran N tests … OK » : c'est le contrôle de sortie naturel de la fusion.
- `tests/test_preparer_release.py` suppose des commits et confs fictifs : sans lien avec Fin d'année.

### 4.5 Documents de Fin d'année qui deviendront inexacts
- `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md` (« identique à la version 9.2-rc46 », répétition « avec le vrai code 9.2-rc46 ») ; `docs/FIN-ANNEE-REPETITION.md` ; `outils/repetition_fin_annee.py` (constante `RC46 = "c1aa397"` = « ancien code » du retour arrière niveau 4). Après fusion, l'**« ancien code » du retour arrière est rc49** (`b11a121` ou le commit figé de rc49 en production), pas rc46 : mettre la constante à jour et **rejouer la répétition** (`outils/repetition_fin_annee.py`) avec cette base. À faire avant l'activation, pas avant la fusion.

## 5. Ordre de fusion recommandé

Principe : **la production suit `billing-mdp`** ; Fin d'année est un ajout éteint par défaut. On intègre donc Fin d'année **dans** mdp, jamais l'inverse, et seulement après que rc49 a eu son tour. Le superviseur fait chaque étape ; rien n'est exécuté ici.

1. **Geler les deux pointes.** Noter `b11a121` (mdp) et `c24fce0` (fin-annee). Ne plus rien ajouter à fin-annee d'ici la fusion ; si mdp reçoit des correctifs d'ici là (rc49 bis), les inclure dans l'étape 2 (la pointe de mdp au moment de la fusion fait foi).
2. **Livrer rc49 (ou ce que mdp sera en production) d'abord, sans Fin d'année.** Raison : rc49 est préparée, répétée, auditée ; y mêler le module (47 000 lignes) rendrait toute régression inattribuable. Une fois rc49 en ligne, la production = pointe de mdp.
3. **Créer une branche de fusion** à partir de la pointe de `campaign/billing-mdp` (par ex. `campaign/billing-fusion-rc50`) et y fusionner `campaign/billing-fin-annee` (`--no-ff`, un seul commit de fusion). Conflit unique : `_sidebar.html` (§ 3.1). Vérifier que `git diff` du commit de fusion par rapport à mdp ne contient **que** des ajouts de Fin d'année + la résolution du menu (aucune ligne de rc47–rc49 perdue : comparer avec `git diff <pointe mdp> HEAD -- app/app.py` ; on doit y trouver uniquement la douzaine de lignes de Fin d'année).
4. **Commit de version rc50** (séparé du commit de fusion) : `VERSION="9.2-rc50"` dans `app/app.py`, assertions de `tests/test_calendrier.py` et `tests/test_rc41_stc_gem.py`, notes `docs/RC50-NOTES.md` (modèle : `RC49-NOTES.md`), mise à jour de `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md` (« identique à rc49 »).
5. **Contrôles, dans cet ordre** (tout vert avant de continuer) :
   a. `tests.test_empreinte_metier` (les 2 classes) ; `tests.test_bmdp1_mot_de_passe` ; `tests.test_calendrier` ; `tests.test_fin_annee_mobile` ; menu 390 px drapeau éteint puis allumé.
   b. Tous les `tests.test_fin_annee*` et `tests.recette_fin_annee*` (hors-ligne, drapeau mis par les tests).
   c. **Suite complète en parallèle** (`run_tests_parallel.py`) puis, en séquentiel, au moins `tests.test_import` et `tests.test_fin_annee` (le mode `RC25_FAST` ne doit pas masquer un défaut) ; comparer le nombre : rc49 (1 304) + tests de Fin d'année.
   d. `outils/preparer_release.py <sha> rc50 …` sur le commit figé (produit `prod-rc50.conf`, refuse si la suite n'est pas verte).
   e. Répétition de migration rc49 → rc50 sur copie fictive (outil à créer sur le modèle de `repeter_migration_rc49.py`) : attendu = **aucune différence de schéma** de la base de facturation ; vérifier aussi que le démarrage drapeau éteint ne crée **pas** `fin-annee.db`.
6. **Déploiement rc50 drapeau ÉTEINT** par la procédure existante (propriétaire/superviseur). Contrôle : `/fin-annee` → 404, menu inchangé, aucun `fin-annee.db`, factures/PDF identiques à rc49.
7. **Activation de Fin d'année** (séparée, plus tard) : décisions de `docs/decisions-activation.json` (6 cartes), ligne compose `FIN_ANNEE_ENABLED`, sauvegarde de `fin-annee.db`, `docs/FIN-ANNEE-MISE-EN-PRODUCTION.md` § 2 et suivants ; rejouer `outils/repetition_fin_annee.py` avec rc49 comme « ancien code ».

**Variante déconseillée** : fusionner mdp *dans* fin-annee (la branche porteuse de 47 000 lignes) puis livrer cette branche. Elle donne le même résultat textuel (même conflit unique) mais détourne l'historique de la ligne de production et rend le retour arrière vers rc49 moins lisible.

**Si rc49 n'est finalement pas déployée seule** (livraison directe d'une rc50 contenant tout) : même procédure, mais le test de non-régression d'origine devient « rc48 (en ligne) → rc50 » ; la migration de la base de facturation est alors celle de `docs/RC48-NOTES.md` + les 3 index de rc49, et il faut rejouer `repeter_migration_rc48.py` (valable seulement au commit `ab1d520`, donc inutilisable tel quel) : préférer l'ordre ci-dessus.

## 6. Décisions à faire valider

1. **Sens et moment de la fusion** : intégrer Fin d'année dans la ligne de production (`billing-mdp`) après le déploiement de rc49, sous l'étiquette **rc50**, drapeau éteint (recommandé).
2. **Branche de fusion dédiée** plutôt que fusion directe sur `campaign/billing-mdp` (recommandé : la pointe de production reste intacte jusqu'à la validation de la suite).
3. **Outil de répétition rc50** : créer `outils/repeter_migration_rc50.py` (recommandé) ou considérer que l'empreinte de schéma identique suffit.

## 7. Limites de cette analyse

- La simulation `git merge-tree --write-tree` a écrit quelques objets (arbre fusionné `ca758f1…` avec marqueurs de conflit dans `_sidebar.html`) dans la base d'objets Git partagée : **aucune branche, aucun fichier de l'arbre de travail, aucun index n'a été modifié** ; ces objets non référencés disparaîtront au prochain nettoyage de Git (`git gc`).
- Je n'ai **pas pu exécuter la suite de tests sur l'arbre fusionné** : l'extraction de l'arbre dans un dossier jetable sous `/tmp` (hors du worktree) m'a été refusée, et je ne l'ai pas contournée. Les constats ci-dessus reposent donc sur la lecture des diffs, la simulation de fusion et le contrôle de syntaxe de `app.py` ; **la résolution de `_sidebar.html` et la suite complète fusionnée n'ont pas été jouées** (étape 5 du § 5).
- Rien de ce qui précède n'a été essayé sur Docker, sur le serveur ou sur des données réelles.
