# RC54-RELECTURE — toutes les saisies face au grand livre de la fiduciaire (01/12/2026)

Suite de BILL-RC54-GL, même branche `wip/bill-rc54-classement-20261130`, rien de commité. Ordre du propriétaire (01/12 09:22) : « Fais une relecture de toutes les saisies en les faisant comparer aux grand livre précédent. Faut que ce soit consistant avec les saisies précédentes des fiduciaires. » Données de test **entièrement inventées**.

## Ce qui est fait
1. **Écran « Relecture »** (`/fin-annee/relecture`, entrée « Relecture » du menu Fin d'année). Pour chaque mouvement de l'exercice, y compris ceux classés à la main, ceux classés d'office, les propositions, les mouvements pas encore examinés et les **parties d'ordres groupés** (jamais le total d'un ordre découpé), l'écran montre : la date, le tiers, le montant, le compte retenu (et qui l'a choisi), le **compte où la fiduciaire a rangé ce tiers** dans le grand livre d'une année précédente (« 12 écritures sur 12 (2025) »), puis un état :
   - « comme la fiduciaire » ;
   - « différent de la fiduciaire » ;
   - « tiers nouveau : règle … » ;
   - « à classer ».
   - Compteurs en tête, avec les écarts par classes de comptes (« classe 6→6 : 1 »). Filtre **« Écarts seulement » par défaut** ; les autres filtres : « À classer », « Tiers nouveaux », « Tous ». Choix de l'année s'il y en a plusieurs.
   - **« Classer comme la fiduciaire »** sur une ligne : le compte est recalculé côté serveur, jamais pris du formulaire. Le mouvement est classé « par vous » dans ce compte. La règle du tiers suit, et les mouvements du même tiers qui ne sont pas classés à la main suivent aussi. Le tout forme un **lot annulable** (« Derniers gestes »), le même mécanisme que les autres corrections. Rien ne change sans ce clic.
   - Une vente encaissée, passée en 3400 chez la fiduciaire, compte « comme » si elle est en 1100 Débiteurs ici, et l'écran le dit.
   - Un encaissement que la fiduciaire a passé dans un autre produit (3600…) apparaît « différent », **sans bouton**, avec la mention « à voir avec elle » : ici, un encaissement ne va jamais en produit.
   - Si la fiduciaire a elle-même dispersé un tiers sans compte majoritaire, la ligne est « comme » quand le compte retenu est l'un des siens, et il n'y a pas de bouton.
   - En bas de l'écran : les règles de base alignées, la liste des incohérences du grand livre (même tiers dans plusieurs comptes) et les derniers gestes.
2. **Règles de base alignées sur la fiduciaire** (`anterieur/service.alignement_base`, appliqué dans `comptabilite/service._ensemble`). Chaque écriture bancaire du grand livre passe dans les règles de base, dans leur ordre : la première qui s'applique la prend (mêmes mots, même sens). Une règle qui propose X prend Y quand toutes ces conditions sont réunies :
   - la fiduciaire a mis Y pour plus de la moitié des écritures de la règle, et **au moins 2 fois** ;
   - Y est de **même nature** que X (charge/charge…) ;
   - Y est utilisé et accepte ce sens de mouvement.

   Le commentaire de la règle le dit : « règle « fournitures » ; compte habituel de votre fiduciaire (3 écritures sur 4 en 2025) ». **Sans grand livre, rien ne change.** Un mouvement déjà classé par l'ancienne règle n'est pas modifié. La relecture le signale (« avant le grand livre ; votre fiduciaire range ces écritures en 6570 ») et lui donne le bouton.
3. **Comptages pour le superviseur** : `outils/relecture_comptages.py`.
   - Commande : `/root/venvs/rc25-test-venv/bin/python -I outils/relecture_comptages.py COPIE.db GRAND-LIVRE.pdf [--annee 2026] [--classer]`
   - La base donnée n'est **jamais modifiée** : elle est ouverte en lecture seule, copiée par la sauvegarde SQLite dans un dossier temporaire effacé à la fin, et le grand livre est déposé dans la copie.
   - Le JSON contient des nombres seulement, « avant » et « après » dépôt :
     - mouvements comme / différent / nouveau / à classer ;
     - différences par classes (« 6→5 ») et par origine (vous / règle / relié) ;
     - tiers connus et tiers nouveaux ;
     - lignes « à classer » qui ont un compte chez la fiduciaire ;
     - règles de base alignées ;
     - boutons possibles ;
     - incohérences du grand livre.
   - Seule exception aux nombres : le code d'un refus de dépôt (`deja_depose`…). Le script n'écrit jamais un nom, un montant, une date ni un numéro de compte.
4. Captures 390 et 1280 px relues à l'écran : `docs/rapports/BILL-RC54-RELECTURE-captures/` (outil `outils/capture_rc54_relecture.py`). La relecture des captures a fait corriger un libellé trompeur : la ligne disait « compte habituel » alors que le mouvement était classé avant le grand livre.

## Tests
- Nouveau `tests/test_fin_annee_rc54_relecture.py` : **12 tests OK**. Ils couvrent :
  - une saisie manuelle différente de la fiduciaire, puis « Classer comme la fiduciaire », la règle qui suit, le mois suivant, l'annulation et un journal sans contenu ;
  - toutes les saisies avec les parties d'ordres groupés ;
  - un produit en 3600 chez la fiduciaire (pas de bouton, jamais de règle) ;
  - les incohérences ;
  - le cas sans grand livre ;
  - les règles alignées : inchangées sans grand livre, de même nature, jamais vers une autre nature ni vers un produit, mouvement déjà classé signalé ;
  - l'outil de comptages (base intacte, aucune valeur dans la sortie, ligne de commande) ;
  - l'écran (écarts par défaut, formulaire forgé refusé, clic, annulation).
- Preuve d'échec : les mêmes 12 tests échouent **12/12** sur le code de départ (2efafec) — `journaux/fonc/rc54-relecture-preuve-base-echecs.txt`.
- Test existant étendu, sans aucune attente affaiblie : `test_fin_annee_aide` (le nouvel écran est ajouté à la liste des écrans qui ont leur aide).
- Suite complète (`outils/run_tests_parallel.py -j 2`, HOME=/root) : **2327 tests, 0 échec, 9 échecs attendus** (les mêmes 9 qu'avant). Journal : `journaux/fonc/rc54-relecture-suite-2.txt`. Le 1er passage (`-suite-1.txt`) avait 1 erreur dans le nouvel outil (`TemporaryDirectory` incompatible avec le lanceur isolé) ; elle est corrigée.

## Fichiers
- Modifiés :
  - `app/fin_annee/anterieur/service.py` : `_ecritures_banque` détaillée ; `_ecritures_utiles` inchangée dans son résultat ; `alignement_base` ;
  - `app/fin_annee/comptabilite/service.py` : `_aligner_base`, `alignements` ;
  - `app/fin_annee/journal.py` : action `relecture_fiduciaire` ;
  - `app/fin_annee/web.py` : 2 routes, retour d'« Annuler » vers la relecture ;
  - `app/templates/_fin_annee_nav.html`, `_fin_annee_aide.html` ;
  - `tests/test_fin_annee_aide.py`.
- Nouveaux : `app/fin_annee/anterieur/relecture.py`, `app/templates/fin_annee_relecture.html`, `outils/relecture_comptages.py`, `outils/capture_rc54_relecture.{py,js}`, `tests/test_fin_annee_rc54_relecture.py`, les captures, ces notes.
- Schéma : **inchangé** (v9). Le geste réutilise le genre de lot existant « mouvement » : la table des lots n'en accepte pas d'autre sans migration.

## Commit proposé (superviseur)
`feat(fin-annee): rc54 — « Relecture » : toutes les saisies de l'exercice face au grand livre précédent de la fiduciaire (comme / différent / tiers nouveau / à classer, écarts par défaut, « Classer comme la fiduciaire » annulable) ; règles de base alignées sur le compte habituel de la fiduciaire (même nature, ≥ 2 écritures) ; outil de comptages sans valeur (BILL-RC54-RELECTURE)` — sans `journaux/fonc/rc54-relecture-base-2efafec/` (ignoré).

## À faire valider (recommandation en premier)
1. **« Classer comme la fiduciaire » fait aussi suivre la règle du tiers** : les autres mouvements non classés à la main suivent, et les prochains relevés aussi. Recommandé : oui, sinon l'écart revient au relevé suivant. Les autres lignes de ce tiers classées à la main gardent chacune leur bouton.
2. **Une règle de base ne suit la fiduciaire qu'à partir de 2 écritures concordantes et pour un compte de même nature** (recommandé). Autre option : dès 1 écriture.
3. **Un mouvement déjà classé par une règle de base avant le dépôt du grand livre n'est pas reclassé tout seul** (pas d'écriture silencieuse) : il porte le bouton. Recommandé tel quel.
4. Encaissement passé par la fiduciaire dans un produit autre que les ventes (3600…) : signalé « différent, à voir avec elle », jamais repris (Time Billing n'accepte pas un encaissement en produit). À confirmer avec la fiduciaire.
5. Le chiffre réel : à mesurer par le superviseur avec `outils/relecture_comptages.py` sur une COPIE de la base de production et le vrai grand livre.
