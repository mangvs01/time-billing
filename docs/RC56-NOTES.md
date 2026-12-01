# RC56 — les ordres groupés déjà importés se découpent et se classent seuls (01/12/2026)

Version **9.2-rc56** = rc55 + BILL-IMPOT-TAUX (ef7bcac, sans numéro propre) + BILL-RC56-VENTILER. Branche `wip/bill-rc54-classement-20261130`. Rien n'est commité ni mis en ligne.

Plainte du propriétaire (01/12, 22:20), mot pour mot : « ventiler ne marche pas dans billing, il faut que tu identifies les différentes transactions et les classe ».

## Cause
- Les 10 relevés CSV ont été importés le 30/11 avec rc53, **avant** que l'application lise les lignes « Sous-montant ». Chaque ordre groupé (« Ordre groupé e-banking : N e-paiements… », salaires…) est resté **un seul mouvement**.
- Le PDF mensuel d'UBS ne donne pas ce détail : il n'est que dans l'export CSV.
- Ventiler à la main obligeait à retaper chaque facture, et une erreur de somme effaçait tout ce qui avait été tapé.
- Reproduit ici avec le code rc53 puis le code rc55, sur des fichiers inventés : sur une base « propre », rc55 découpait déjà au redépôt. En production, il faut donc qu'un état empêche le découpage. Le cas le plus probable : les totaux ont été **classés en entier** (« Valider la page » d'À classer les marque « classés par vous »), et rc55 ne touche jamais un mouvement classé à la main. Je n'ai pas vu la base de production : **à confirmer par le superviseur** (requête en lecture : `SELECT etat, COUNT(*) FROM fin_categorisation WHERE mouvement_id IN (<ids des 30 ordres>) GROUP BY etat`).

## Ce qui change
1. **Redéposer un relevé déjà importé découpe ses ordres groupés** (même fichier, ou autre fichier qui contient les mêmes mouvements). C'est le même découpage qu'à un import neuf : la somme des factures doit égaler le total au centime, sinon l'ordre reste entier et il est signalé.
   - Aucun mouvement n'est ajouté une seconde fois. Les mouvements de la banque ne changent pas.
   - Jamais touchés : un ordre déjà découpé ou ventilé à la main, un ordre signalé, un ordre relié à une facture, un ordre rattaché à l'exercice précédent.
   - Un ordre **classé à la main en entier** reste entier, sauf si la case « Découper aussi les N ordres groupés que j'avais classés en entier » est cochée. Cette case n'apparaît que s'il y en a.
   - Tout le découpage d'un fichier forme un geste annulable : « Ordres groupés découpés (relevé redéposé) » dans « Derniers gestes ». « Annuler » remet les ordres entiers, avec leur classement d'avant.
   - Message : « N ordres groupés découpés en M factures (fichier déjà importé : rien d'autre n'a changé) ». Journal : `ordres_groupes_completes` (compteur = factures, empreinte du fichier).
2. **Chaque facture passe aussitôt par le classement** (`classement.classer_parties`). Les règles sont les mêmes que pour un mouvement : tiers appris (IBAN ou nom), grands livres de la fiduciaire, même tiers que l'an dernier, règles de base, sinon une proposition.
   - Le bénéficiaire est pris dans Description1.
   - L'IBAN et la communication sont maintenant lus dans la colonne « **Notes de bas de page** », celle où les vrais exports les mettent. L'adresse (Description2) ne sert plus de motif.
   - La fiche du mouvement montre chaque facture avec son compte (« 4400 — Prestations de tiers », « proposé, à confirmer » ou « à choisir »). Dans « À classer », chaque facture renvoie à son ordre groupé.
3. **Écran « Relevés UBS »** :
   - Un encadré invite à redéposer les relevés : « N ordres groupés ne sont pas encore découpés en factures… redéposez ci-dessous les relevés CSV déjà importés ». Il n'apparaît que s'il en reste.
   - Les ordres venus d'un relevé PDF ou XML sont comptés à part : le message renvoie à « Ventiler », ou propose de remplacer le relevé par le CSV.
   - **Plusieurs fichiers d'un coup** (24 au plus) : un bilan, puis une ligne par fichier.
4. **Ventiler à la main** :
   - Montants acceptés : 1'234.50, 1’234,50, 1 234.50, 1,234.50, 1.234,50, « CHF 420.– », « −800.00 » (le signe ne compte pas).
   - Si une ligne est fausse ou si la somme ne tombe pas juste, **les lignes tapées restent dans le formulaire**. La ligne fautive est marquée. Le message dit ce qui manque (« les lignes font 1’320.50 CHF, le mouvement fait 1’370.50 CHF : il manque 50.00 CHF »).
   - Le formulaire n'est plus proposé sur une facture déjà issue d'un découpage.
   - Sur un ordre groupé, la fiche conseille d'abord de redéposer le CSV.
5. Aucune migration : le genre de geste « import » existait déjà dans le schéma v9. Nouveaux codes de journal : `ordres_groupes_completes`, `parties_classees`.

## Tests
- `tests/test_fin_annee_rc56_ventiler.py` : 18 tests sur le redépôt, les exclusions, l'annulation, le classement des factures, l'écran Importer, l'envoi de plusieurs fichiers, Ventiler de bout en bout et les montants.
  - **Preuve d'échec sur ef7bcac** : 16 des 18 tests échouent. Les 2 autres sont des garde-fous : l'apostrophe était déjà acceptée, et le formulaire vide comme le mouvement rapproché étaient déjà gérés. Journal : `journaux/fonc/rc56-ventiler-preuve-base-echecs.txt`.
- **Recette navigateur** `tests/browser/recette-rc56-ventiler.py` + `.js` (Chromium, bureau 1280 px et téléphone 390 px, instance jetable, données inventées) : **39/39 PASS**, aucune erreur JavaScript ni CSP, aucun débordement horizontal. Journal : `journaux/fonc/rc56-ventiler-navigateur.txt`.
- Captures dans `docs/captures-rc56/` : invitation, redépôt et message, ordre découpé avec les comptes, Ventiler avec une somme fausse (téléphone).
- **Suite complète** (`outils/run_tests_parallel.py -j 3`) : **2394 tests OK** (9 échecs attendus, les mêmes qu’avant). Journal : `journaux/fonc/rc56-ventiler-suite-2.txt`.

## À faire valider
- **Ordres classés en entier** : faut-il les laisser entiers par défaut, avec la case à cocher (choix actuel, conforme au brief « ne jamais toucher à ce qui est classé à la main ») ? Ou faut-il les découper d'office, puisque la validation venait peut-être d'un « Valider la page » en masse ?
- En production, après la mise en ligne, le propriétaire redépose les 10 CSV d'un coup. S'il reste des ordres « classés en entier », il coche la case et redépose.

## Relecture du pilote (02/12, ~00:45 WITA)
- Mesure sur une COPIE de la base de production (en mémoire, effacée) : les vrais exports CSV UBS du propriétaire écrivent **« Ordre global e-banking »**, que le motif de reconnaissance ne connaissait pas → l'encadré « redéposez vos relevés » et le repère « ordre groupé » d'« À classer » ne voyaient AUCUN ordre (0). Le découpage, lui, suit les lignes « Sous-montant » et n'était pas touché. Correctif : « ordre global » ajouté au motif (test `LibelleReel`), texte de l'encadré aligné. Après correctif, sur la copie : **14 ordres globaux encore entiers, tous venus de CSV, dont 6 classés à la main en entier** (la case « Découper aussi… » sera nécessaire pour ceux-là).
- Suite complète rejouée ici : 2395 OK (9 échecs attendus) ; module rc56 19/19 et recette navigateur 39/39 rejoués après le correctif ; captures refaites.
