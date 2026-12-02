# BILL-SIMU-PREREMPLI — « Et si ? » : fiches préremplies avec des estimations tirées des documents

Demande du propriétaire (02/12/2026) : « pré-rempli les données, tu peux les retrouver sur les documents, fiches de salaires, et/ou taux marginal d'impôt etc.. estime ».
Point de départ : l'état de BILL-RAPPROCHER-HISTORIQUE (branche `wip/bill-rc54-classement-20261130`). **Aucun commit, push ni déploiement. Aucune donnée réelle** : grands livres, relevé et factures inventés (tests et captures) ; aucun chiffre du propriétaire dans le code, les tests ou ce rapport.

## Ce qui a été fait

Principe appliqué : à l'ouverture de l'écran, chaque champ pour lequel une estimation raisonnable existe est **prérempli** ; sous le champ, une phrase dit d'où vient la valeur, avec l'étiquette « Estimation, à confirmer par la fiduciaire ». Tout reste modifiable. Après un calcul, le champ garde **ce que la personne a envoyé** (sa saisie passe toujours avant) et la phrase dit « Valeur proposée utilisée », « Vous avez saisi une autre valeur : c'est la vôtre qui compte » ou « Champ vidé : l'estimation n'est pas utilisée » (un champ vidé n'est jamais rempli en douce).

| Champ (fiche « Salaire ou dividende ») | Valeur proposée | D'où elle vient |
|---|---|---|
| Montant à sortir | bénéfice avant impôt prévu, arrondi aux 100 francs inférieurs ; jamais plus | grand livre prévisionnel de l'exercice. Bouton d'aide « Salaire de l'an dernier : X brut, soit Y avec les cotisations de la société — utiliser Y » (plafonné au bénéfice, et dit). Pas de bénéfice : champ vide + phrase. |
| Cotisations de la société (%) | (comptes 5700–5799) ÷ salaires bruts (comptes 5000–5699) | **dernier grand livre d'un exercice précédent** déposé (sinon comptes annuels s'ils séparent salaires et charges sociales). Détail dépliable : AVS/AI/APG/chômage, accidents, prévoyance, autres. Sans document : champ vide + « déposer le grand livre de l'an dernier » avec le lien. |
| Cotisations retenues sur le salaire (%) | écritures « charges sociales » / « charges sociales LPP » portées au compte des salaires ÷ salaires bruts | grand livre ; si elles n'y sont pas : estimation générale AVS/AI/APG 5,3 % + chômage 1,1 % (fichier de données, à vérifier) + prévoyance au taux de la société, **dit en clair** ; sans grand livre : 5,3 + 1,1 sans prévoyance, dit aussi. |
| Taux marginal d'impôt privé (%) | 30 % | fichier de données : « estimation générale, à remplacer par la ligne de votre avis de taxation ». Bouton « Garder ce taux pour les trois fiches » (rachat de caisse de pension, 3e pilier A, salaire ou dividende) et « Oublier mon taux gardé » (annulable). |
| Part du dividende imposée (%) | 70 % | fichier de données (LIPP art. 22 al. 2, LIFD art. 20 al. 1bis, page ge.ch RFFA, à vérifier). La **condition** (participation d'au moins 10 % dans la fortune privée) est affichée sous le champ et dans « À savoir avant de décider » dès que la part est < 100 — jamais bloquant. |
| Date du paiement | lendemain du dernier relevé (ou aujourd'hui) | même date par défaut que le calcul ; aussi proposée pour la date du rachat LPP et la date de paiement d'un achat. |

Autres fiches : taux marginal prérempli dans « Rachat dans la caisse de pension » et « 3e pilier A » ; « Êtes-vous affilié à une caisse de pension ? » proposé à « Oui » quand le grand livre montre des cotisations de prévoyance (avec « à confirmer : vous êtes peut-être assuré ailleurs »). La lacune LPP, le plafond 3a et le revenu net restent vides (pas d'estimation raisonnable).

Aucun taux n'est écrit dans le code : les cotisations se **dérivent à l'exécution** des documents déposés ; les valeurs générales sont dans `donnees-simulateur.json` (5 nouvelles données, toutes « à vérifier », source citée).

## Fichiers

- `app/fin_annee/simulateur/estimations.py` (nouveau) : lecture seule des tables `fin_anterieur_*`, propositions (calcul pur), taux gardé (`fin_reglage`, clé `simu_taux_marginal` — seule écriture du module).
- `app/fin_annee/simulateur/donnees/donnees-simulateur.json` : + `cotisations.avs_ai_apg_salarie` (5,3), `cotisations.chomage_salarie` (1,1), `prive.taux_marginal_estimation` (30), `dividende.quote_part_imposee` (70), `dividende.participation_minimale` (10).
- `app/fin_annee/simulateur/fiches.py` : condition de l'imposition partielle affichée (texte, jamais un refus).
- `app/fin_annee/web.py` : propositions passées à l'écran, bouton d'aide `aide_montant`, routes `POST /fin-annee/et-si/mon-taux` et `/fin-annee/et-si/mon-taux/oublier` (réponse directe dans la fiche, comme « Calculer »).
- `app/fin_annee/journal.py` : codes `simu_taux_garde`, `simu_taux_oublie` (compteur seulement, jamais le taux).
- `app/templates/fin_annee_et_si.html` : valeurs proposées, provenance, détail dépliable, condition, aide, boutons du taux ; bouton « Calculer » invisible en tête de formulaire pour que la touche Entrée calcule (et ne déclenche jamais l'aide).
- `tests/test_fin_annee_simu_prerempli.py` (nouveau, 25 tests) ; `tests/test_fin_annee_rc55_haut.py` : la règle « seul Et si garde une ancre » admet les deux nouvelles routes, **en vérifiant qu'elles ne redirigent pas**.
- `outils/capture_simu_prerempli.{py,js}` (nouveaux) ; captures `docs/rapports/BILL-SIMU-PREREMPLI-captures/` (11 images).

## Tests (chiffres exacts)

- Nouveau module `tests.test_fin_annee_simu_prerempli` : **25 tests, OK**. Grand livre 2025 inventé « A » (salaires bruts 100 000 ; société 6 600 + 1 000 + 3 600 = **11,2 %** ; retenues 6 400 + 3 600 = **10 %**), « B » sans écritures de clôture (société **11,6 %**, retenues générales 5,3 + 1,1 + 4,0 = **10,4 %**), absence de grand livre (vide + phrase + lien ; retenues 6,4 % sans prévoyance), comptes annuels sans détail (rien proposé), exercice postérieur ignoré, le plus récent et le grand livre gagnent ; valeur saisie prioritaire (15 % → brut 8 695,65) ; calcul avec les valeurs proposées (montant 25 100 → brut 22 571,94, retenues 2 257,19, impôt privé 6 094,43, net 14 220,32) ; montant jamais au-dessus du bénéfice ; aide cliquable ; taux gardé / oublié / invalide ; fichier de données sourcé ; aucune constante dans le code ; ouvrir la page n'écrit rien.
- Suite complète Fin d'année par lots (`outils/run_tests_parallel.py -j 3`, 30 modules `test_fin_annee*` + `test_empreinte_metier`) : **961 tests, OK** (journal : `journaux/fonc/simu-prerempli-suite-fin-annee.txt`). Une première passe avait 1 échec (`test_fin_annee_rc55_haut` : ancre des nouveaux boutons), corrigé comme dit plus haut.
- Captures (Playwright, un seul Chromium, `flock /tmp/chromium.lock`, données inventées) à **1280 et 390 px**, **lues** : sans grand livre, préremplie avec détail déplié, résultat, taux gardé dans la fiche 3e pilier A puis repris dans « Salaire ou dividende ». Aucune erreur JavaScript.

## Points ouverts / décisions à faire valider

1. **Comptes 5740 et autres 57xx** (indemnités journalières maladie…) : comptés dans la part de la société et montrés à part (« Autres assurances du personnel »). La demande citait 5700 + 5710 + 5750 ; à confirmer.
2. **Taux marginal 30 %** : estimation générale demandée, pas un chiffre officiel ; à remplacer par la ligne de l'avis de taxation. Les cinq valeurs ajoutées au fichier de données restent « à vérifier » tant que la fiduciaire ne les a pas relues.
3. **Montant proposé = tout le bénéfice** (comme demandé) : la société finit l'exercice à zéro ou presque. C'est un point de départ, pas un conseil ; à garder ?
4. Si un grand livre ne sépare pas les parts retenues, la part de la société calculée peut les contenir : les deux phrases (société et salarié) le disent ; à vérifier avec la fiduciaire sur le vrai grand livre.
5. Observation hors mission : dans la capture, déposer le grand livre inventé a baissé le bénéfice prévu (25 499,34 → 20 999,34), parce que le dépôt crée des règles de classement d'après le grand livre (comportement existant de BILL-RC54-GL). Rien changé.
6. Sur téléphone, la barre de navigation du bas recouvre une bande des captures d'un élément (effet de la capture, pas de la page).

## Lots de commit proposés (AUCUN commit fait)

1. `feat(fin-annee): « Et si ? » préremplie — estimations tirées du grand livre de l'an dernier et du fichier de données (BILL-SIMU-PREREMPLI)` : `estimations.py`, `donnees-simulateur.json`, `fiches.py`, `web.py`, `journal.py`, `fin_annee_et_si.html`.
2. `test(fin-annee): BILL-SIMU-PREREMPLI — 25 tests sur des grands livres inventés ; règle des ancres rc55 étendue` : `tests/test_fin_annee_simu_prerempli.py`, `tests/test_fin_annee_rc55_haut.py`.
3. `docs(fin-annee): BILL-SIMU-PREREMPLI — rapport, captures 390/1280, outil de capture` : ce rapport, le dossier de captures, `outils/capture_simu_prerempli.{py,js}`, `journaux/fonc/simu-prerempli-*.txt`.
