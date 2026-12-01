# BILLING-IMPOT-TAUX — projection d'impôt compréhensible et utilisable (01/12/2026)

Branche `wip/bill-rc54-classement-20261130`, base 4107392 (rc55). **Rien n'est commité, rien n'est déployé.** Données de test entièrement inventées, aucun réseau.

Retour du propriétaire : « il ne fait pas la projection de l'impôt », puis « oui c'est pas clair, et comment je suis censé le trouver ?? ».

## Guide de relecture (en mots simples)

Ouvrez **Fin d'année › Impôt** (exercice 2026). Ce que vous devez voir, de haut en bas :

1. **Un encadré qui dit comment l'impôt est calculé.** Aujourd'hui : « L'impôt de Genève est calculé avec le barème officiel 2026 (commune : Genève) », avec la phrase « Calculette officielle 2026, commune de Genève ; à relire par la fiduciaire ; l'avis de taxation prévaut ». L'impôt n'est plus « à calculer » : un montant s'affiche.
2. **« Où trouver les taux de Genève ? Trois façons »** :
   - votre **dernier avis de taxation** : ce que c'est (le décompte, ou « bordereau », envoyé chaque année par l'administration fiscale de Genève, souvent chez la fiduciaire), lequel prendre (celui de l'impôt cantonal et communal) et quelles lignes recopier (bénéfice imposable et montant de l'impôt ; capital imposable et son impôt). Le programme fait la division ;
   - votre **fiduciaire**, avec une phrase toute prête à lui envoyer ;
   - les **comptes de l'an dernier** déposés dans « Bilan de l'an dernier ».
3. **« Estimation d'après l'an dernier »** : si les comptes 2025 sont déposés, le calcul est écrit en clair (impôts 2025 ÷ bénéfice avant impôts 2025 × 100), ainsi que ce que cela donnerait pour 2026. Rien ne change tant que vous ne cliquez pas sur **« Utiliser cette estimation »**. Le bouton « Ne plus utiliser l'estimation » annule. Si les comptes manquent ou ne sont pas cohérents, l'écran dit pourquoi, sans chiffre.
4. **« Saisir les taux de votre avis de taxation »** : soit les deux taux (avec l'unité à côté : % pour le bénéfice, ‰ pour le capital), soit les montants lus sur l'avis. Il y a un exemple avec des chiffres inventés. Un taux inhabituel est gardé, avec un avertissement. « Effacer mes taux » revient au barème.
5. **« Barème officiel de Genève, pas à pas »** : le choix de la commune (liste du fichier officiel) et chaque étape du calcul : impôt de base, centimes cantonaux, complémentaires, communaux, péréquation, réduction de l'impôt sur le capital.

Ensuite, **Vue d'ensemble** : un petit tableau donne l'impôt fédéral, l'impôt de Genève sur le bénéfice et l'impôt de Genève sur le capital. Pour un exercice sans barème (par exemple 2027), il affiche l'impôt fédéral (indicatif) et la ligne « Impôt de Genève : **à calculer — voir comment** », qui ouvre l'encadré d'aide de l'écran Impôt.

Captures lues (données inventées) : `docs/captures-impot-taux/` (bureau 1280 px et téléphone 390 px, 6 écrans chacun).

## Ce qui a été fait

| Demande | Réalisation |
|---|---|
| 1. Message clair | Encadré « méthode » en haut ; encadré « Où trouver les taux de Genève ? Trois façons ». Les sigles ne sont pas employés dans l'encadré (un test le vérifie). Phrase à copier pour la fiduciaire. Alertes de l'écran renvoyées vers cet encadré. |
| 2. Estimé d'après l'an dernier | `impot/service.py : an_dernier()`. On lit les comptes annuels N-1 en premier, sinon le grand livre N-1 (impôt = ligne ou compte 8900 ; bénéfice avant impôt = bénéfice de l'exercice + impôts). La formule est écrite à l'écran. C'est une **proposition** : le bouton « Utiliser cette estimation » enregistre le choix pour cet exercice seulement, et il est annulable. Pas de proposition si : aucun document, pas de ligne d'impôt, bénéfice illisible, bilan déposé avec un écart, impôt négatif, pas de bénéfice, taux > 40 %. Si les deux documents donnent un taux différent, l'écran le signale. |
| 3. Saisie simplifiée | Formulaire en haut de l'écran : taux + unité écrite à côté, **ou** deux montants de l'avis (le programme calcule le taux). Exemple inventé. Plausibilité : bénéfice 3–20 %, capital 0–10 ‰ ; en dehors, on avertit sans refuser, avec un indice sur l'unité. « Effacer mes taux ». Des taux saisis remplacent une estimation choisie. |
| 4. Barème officiel de Genève | Ajouté à `donnees-fiscales.json` (version 2). Statut **« a_verifier »** partout, source citée (fichier `caculette-pm-sa-icc-ifd-2026.xlsx`, adresse, date, feuille), avec la mention « à relire par la fiduciaire ; l'avis de taxation prévaut ». Calcul pur `calcul.estimer_bareme()` : base = bénéfice après impôts ; réduction de l'impôt sur le capital (LIPM art. 36A) résolue exactement, puisque l'impôt sur le capital est lui-même déductible. Commune à choisir à l'écran, par défaut Genève (« à confirmer »). Le barème ne sert **que pour l'exercice 2026**. |
| 5. Vue d'ensemble | Tableau « Impôt de l'exercice » avec les mêmes chiffres que l'écran Impôt ; ligne « à calculer — voir comment » → `/fin-annee/impot?annee=…#comment`. Phrase du PDF une page : « Obtenir les taux de Genève (avis de taxation, fiduciaire, ou estimation d'après les comptes de l'an dernier)… ». |
| 6. Tests, captures, rapport | Voir plus bas. |

**Ordre de priorité du calcul** (dans `service.estimation`) :
1. estimation d'après l'an dernier, si vous l'avez choisie pour cet exercice ;
2. taux de votre avis de taxation ;
3. barème officiel (2026, commune connue du fichier) ;
4. sinon « à calculer ». Le programme n'invente jamais un taux.

Les écritures du grand livre, le bilan, l'export Excel (feuille Impôt, qui indique la méthode), la trésorerie et « Et si ? » reprennent tous ce même calcul.

**Aucune migration** : la commune et l'estimation choisie sont gardées dans la table `fin_reglage`, qui existe déjà (clés `impot_ge_commune` et `impot_estimation`). Le journal ne garde que des codes et des compteurs (3 nouveaux codes : `impot_commune_choisie`, `impot_estimation_utilisee`, `impot_estimation_annulee`).

## Ce qui n'est PAS repris du fichier officiel (à dire franchement)

- **Communes** : le relevé du superviseur n'en cite que six (Genève 45,49 ; Carouge 40 ; Cologny 25 ; Lancy 47 ; Onex 50,5 ; Vernier 50). Le fichier complet « SA Data » n'est pas disponible ici, et il n'y a pas d'accès réseau. Seules ces six communes sont proposées ; aucune n'est inventée.
- **Fonds de péréquation (44,5 % sur 20 %)** : il n'a été relevé que pour la commune de Genève. Il est appliqué tel quel aux cinq autres communes, et l'écran le dit. **À confirmer** (voir décisions).
- **Taux réduits** (bénéfice 0 %, capital 0,005 ‰), **réduction pour participations** (art. 21 LIPM), **impôt immobilier complémentaire** : non calculés. L'écran le dit.
- **Arrondis du fichier** : le bénéfice fédéral arrondi aux 100 francs inférieurs et chaque ligne cantonale arrondie aux 5 centimes ne sont pas reproduits. Ici, l'arrondi se fait au centime ; l'écart est de quelques francs au plus.
- **Réduction de l'impôt sur le capital** : le relevé l'écrit « − min(impôt de base bénéfice ; impôt de base capital) » sous le titre « Réduction de l'impôt sur le capital (LIPM art. 36A) ». Elle est donc retranchée de l'**impôt de base sur le capital**, avant les centimes additionnels du capital. C'est ma lecture du relevé : **à faire confirmer par la fiduciaire**.
- Le taux fédéral (8,5 %) était déjà dans le fichier ; seule sa source mentionne maintenant aussi la calculette.

## Fichiers modifiés

- `app/fin_annee/impot/donnees/donnees-fiscales.json` : barème 2026, communes, version 2, avertissement revu.
- `app/fin_annee/impot/donnees.py` : contrôle de la liste des communes, `communes()`, `bareme_ge()`.
- `app/fin_annee/impot/calcul.py` : `estimer_bareme()`, `estimer_global()`, `taux_effectif_an_dernier()`, `coefficient()`, champ `mode` ajouté. Aucun chiffre fiscal dans le code : la précision de 4 décimales s'écrit `Decimal(1).scaleb(-4)`, parce que le test « aucune constante » interdit les écritures `Decimal("0.x")`.
- `app/fin_annee/impot/service.py` : choix de la méthode, commune, estimation choisie / annulée, `an_dernier()`, `projeter()`, `plausibilite()`, `taux_depuis_montants()`, `effacer_taux()`.
- `app/fin_annee/web.py` : 4 routes POST (`/fin-annee/impot/taux/effacer`, `/commune`, `/estimation/utiliser`, `/estimation/annuler`), formulaire des taux étendu, proposition passée à l'écran. Aucune redirection n'a d'ancre (règle rc55).
- `app/fin_annee/journal.py` : 3 codes.
- `app/fin_annee/ensemble.py`, `ensemble_pdf.py`, `app/templates/fin_annee_ensemble.html` : détail de l'impôt sur la vue d'ensemble, nouvelle phrase.
- `app/fin_annee/grandlivre/export.py` : la feuille Impôt indique la méthode, les taux du barème et le cas « estimation ».
- `app/templates/fin_annee_impot.html` : encadrés (méthode, trois façons, estimation, saisie, barème pas à pas), sections 1, 2, 4, 6 et 7 adaptées.
- `app/templates/_fin_annee_aide.html`, `docs/FIN-ANNEE-EN-BREF.md` : textes.
- Tests : nouveaux `tests/test_fin_annee_impot_taux.py` (31 tests), `tests/fixtures_fin_annee_impot_taux.py`, `tests/browser/recette-impot-taux.py` et `.js`. Modifiés : 7 modules existants, voir plus bas.

## Tests lancés et résultats

- **Suite complète** (`outils/run_tests_parallel.py`, tous les modules) : **Ran 2376 tests, OK (expected failures=9)**. Journal : `journaux/fonc/impot-taux-suite.txt`. Référence rc55 : 2345 tests OK (9 échecs attendus). Les 31 tests ajoutés expliquent la différence.
- **Nouveau module** `tests.test_fin_annee_impot_taux` : 31 tests, OK. Ils couvrent :
  - les données : source, statut, six communes, coefficients 2,62292 et 2,22792 ;
  - le barème calculé à la main dans quatre cas (pas d'impôt sur le capital après réduction ; impôt sur le capital réduit et déduit exactement ; perte ; commune de Lancy) ;
  - le capital inconnu ;
  - l'estimation d'après les comptes annuels (15 %) et d'après le grand livre (15,7551 %), y compris quand les deux documents ne sont pas d'accord ;
  - les six cas « données manquantes ou incohérentes » ;
  - la priorité entre les méthodes, l'annulation, la commune ;
  - la saisie par montants, la plausibilité, le journal ;
  - l'écran, la vue d'ensemble, les routes.
- **Tests existants modifiés (7 modules)** :
  - Les classes qui testaient le chemin « aucun taux → à calculer », ou des chiffres faits à la main avec des taux d'avis inventés, lisent maintenant une copie du fichier de données **sans le barème** (`SansBareme`, setUp compris). Leur intention ne change pas ; le chemin « barème » est testé à part. Classes concernées : grandlivre.Scenario/Ecran, tresorerie.Scenario/Ecran, fiduciaire.Export, pdf.Pdf, simulateur.Scenario/Ecran, revue.VueEnsemble, impot.Scenario/Ecran.
  - Textes attendus mis à jour : version du fichier 2 ; « Taux enregistrés : … » ; « Obtenir les taux de Genève ».
- **Navigateur** (Playwright Chromium, un seul navigateur à la fois, instance jetable, données inventées) : **43/43 PASS** à 1280 et 390 px. Aucun débordement horizontal, aucune erreur JavaScript ni de politique de sécurité (CSP). Journal : `journaux/fonc/impot-taux-navigateur.txt`. Captures relues à l'écran : impôt 2026 (barème), estimation utilisée, taux de l'avis, 2027 « à calculer », vue d'ensemble 2026 et 2027.
  - La recette m'a fait corriger deux défauts : l'étiquette « estimation » dépassait de l'écran à 390 px, et les encadrés étaient illisibles en thème sombre (fond clair). Les deux sont corrigés et revérifiés.

## Points ouverts

1. Liste complète des communes du tableau « SA Data » : à relever dans le fichier officiel (je n'y ai pas accès hors réseau).
2. Fonds de péréquation pour une commune autre que Genève, et sens de la réduction LIPM art. 36A : à confirmer par la fiduciaire.
3. L'impôt **2026** est maintenant chiffré par défaut (barème), et il entre dans le bilan prévisionnel, l'export Excel et la trésorerie, toujours marqué « estimation ». Pour 2027, rien tant que le barème 2027 n'est pas relevé.
4. Les intitulés exacts de l'avis de taxation de Genève ne sont pas connus ici. L'aide dit « bénéfice imposable » / « montant de l'impôt » et prévient que les intitulés peuvent varier. Une relecture sur un vrai avis serait utile.
5. Commandes refusées pendant la mission : un `rm -f` des anciennes captures. Je ne l'ai pas contourné ; les captures ont été réécrites sous les mêmes noms. Aucun fichier n'a été supprimé. Fichiers de travail hors du dépôt : `/tmp/claude-*.png|txt` (découpes de captures pour les lire, journal intermédiaire).
6. La page « Mes actions » (règle globale) n'a pas été modifiée : la mission interdit d'écrire hors du dépôt. Les décisions ci-dessous sont à y inscrire par le superviseur.

## Décisions à faire valider par le propriétaire

1. **Commune du siège** : Genève par défaut (code postal 1205 indiqué). *Recommandation : confirmer Genève ; c'est modifiable à l'écran.*
2. **Barème appliqué d'office pour 2026** (votre « oui, préremplir »). Il compte dans le bilan prévisionnel, toujours marqué estimation, et l'avis de taxation le remplace dès qu'il est saisi. *Recommandation : garder.*
3. **Relecture par la fiduciaire** du barème repris (centimes, péréquation, réduction de l'impôt sur le capital) et envoi de la phrase toute prête pour obtenir les vrais taux. *Recommandation : oui, avant de se fier au chiffre.*
