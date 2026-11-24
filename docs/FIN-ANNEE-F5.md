# Fin d'année — lot F5 « Impôt »

Éteint par défaut, comme F0-F4 : tout n'existe que si `FIN_ANNEE_ENABLED` vaut `1` (drapeau éteint : `/fin-annee/impot` et toutes ses actions répondent 404, même hors connexion ; aucun fichier créé). Données de test **fictives**, aucune base de production, aucun réseau. Réponses du propriétaire prises en compte : société à Genève (1205), **non assujettie à la TVA** (aucun calcul de TVA ici).

**Estimation, à confirmer par la fiduciaire. Ce n'est ni une taxation ni un avis d'impôt.** Cette phrase est en haut de la page, sous le résultat et dans l'export.

## 1. Ce que fait le lot
Cinquième onglet **« Impôt »** (`/fin-annee/impot?annee=AAAA`). Tout est recalculé à chaque ouverture ; seules les **saisies** sont stockées (jamais un montant calculé).
1. **Résumé** : impôt estimé de l'exercice, acomptes versés, reste à payer, réserve à mettre de côté, avec une phrase claire. Tant qu'une valeur manque : « à calculer » (jamais un 0 à la place).
2. **Bénéfice imposable pas à pas** : bénéfice avant impôt du grand livre (F4) + corrections fiscales saisies − impôt sur le capital − pertes reportées − impôts sur le bénéfice eux-mêmes (une charge déductible) = bénéfice imposable.
3. **Les impôts** : impôt fédéral direct (IFD), impôt cantonal et communal de Genève sur le bénéfice, impôt sur le capital, total.
4. **Acomptes** : virements classés au compte 2208 dans « Plan comptable » (repérés automatiquement, écartables un par un si le paiement concerne une autre année) + acomptes saisis à la main ; **reste à payer** = impôt − acomptes (si les acomptes dépassent l'impôt : « crédit », jamais présenté comme acquis).
5. **Réglages d'après l'avis de taxation** : taux Genève sur le bénéfice (%) et sur le capital (‰), base du taux, capital imposable, pertes reportées, source en texte court ; corrections fiscales.
6. **Données fiscales utilisées** (fichier versionné) avec source citée et statut ; liste **« À faire confirmer par la fiduciaire »**.
7. Chaque chiffre est marqué **[S]** (vient d'une source : texte de loi cité, avis de taxation saisi, relevé de banque) ou **[E]** (estimation calculée par le programme).

## 2. Données fiscales versionnées (`app/fin_annee/impot/donnees/donnees-fiscales.json`)
Chaque donnée porte `source` (texte cité) et `statut` : `a_verifier` (jamais confrontée à un texte officiel), `confirme` ou `a_saisir`. **Tout est `a_verifier`** (statut global compris, `revu_le` vide) : les valeurs sont écrites de mémoire (voir l'avertissement du fichier) et **aucune n'a été confrontée à Fedlex** (pas d'accès réseau). Contenu : taux IFD (LIFD art. 68), déductibilité des impôts sur le bénéfice (art. 58-59) et de l'impôt sur le capital (art. 59 ; LHID art. 25), durée de report des pertes (information), absence d'impôt fédéral sur le capital. **Les taux de Genève ne sont pas dans le fichier** (`a_saisir`, valeur vide) : on saisit ceux de l'avis de taxation. `lecture` refuse un fichier sans source, en double, ou sans valeur hors « à saisir ». Un test statique prouve qu'**aucune constante fiscale** (8,5, 0,085, 108,5, 7,83…) n'est dans le code ni dans la page ; `calcul.py` ne lit ni fichier, ni base, ni environnement.

## 3. Calcul (`impot/calcul.py`, pur ; taux en paramètres)
- Un impôt au taux *t* sur « le bénéfice net » se calcule **après** déduction des impôts : `N = (bénéfice − autres déductions) / (1 + somme des taux)` (solution exacte, sans itération ; pour l'IFD seul, `IFD = B × 8,5 / 108,5`). Arrondi au centime, une fois, sur chaque impôt.
- **Base du taux de Genève** au choix (selon la présentation de l'avis) : « après déduction des impôts » (cas habituel) ou « avant déduction de l'impôt de Genève » (l'IFD reste sur le bénéfice net après toutes les déductions).
- Bénéfice nul ou négatif → 0 (jamais d'impôt négatif), perte fiscale affichée pour information. Impôt sur le capital = capital propre × taux ‰ (dû même sans bénéfice).
- **Capital propre** : par défaut soldes d'ouverture au 1er janvier (comptes 28 et 29) ; valeur saisie prioritaire. [E]
- **Taux saisi prioritaire** : la saisie passe avant une éventuelle valeur du fichier ; un taux saisi une année est **repris** les années suivantes (signalé « repris de l'avis de l'exercice X ») ; capital et pertes ne se reprennent jamais.

## 4. Réserve d'impôt dans le bilan F4
Si le calcul est complet, le grand livre ajoute une écriture **Prévue** au 31.12 : **débit 8900 Impôts directs / crédit 2300 Impôts courus** du montant de l'impôt estimé (moins une éventuelle charge déjà classée en 8900 : jamais comptée deux fois). Les acomptes (débit 2208, venant des relevés) réduisent la dette : au bilan, 2300 + 2208 = reste à payer. Le bilan reste équilibré (testé aux trois colonnes) ; les libellés passent de « avant impôt » à « après impôt estimé » (page, bilan, export Excel). Sans taux saisi : rien n'est ajouté (alerte), le bilan est celui de F4. Les acomptes **saisis à la main** réduisent le reste à payer mais ne sont pas dans le grand livre (pas de mouvement bancaire) : la page le dit.

## 5. Base et journal
Migration additive **v6** (`schema.rollback()` la retire en premier) : `fin_impot_parametre`, `fin_impot_correction`, `fin_impot_acompte`, `fin_impot_acompte_exclu` (supprimée avec son mouvement). La base de facturation n'est jamais écrite (test octet pour octet). Journal : codes et compteurs seulement (`impot_ouvert`, `impot_parametre_enregistre`, `acompte_ajoute`…) ; test d'absence de libellés, sources, taux et montants.

## 6. Tests
- `tests/test_fin_annee_impot.py` : **80 tests** — fichier de données (sources, statuts, taux de Genève vides, refus), aucune constante fiscale, calcul pur sur montants ronds écrits à la main (IFD seul, IFD + Genève, impôts non déductibles, deux bases, capital, pertes, corrections, bénéfice négatif, valeur manquante ≠ 0, taux invalides, reste/crédit), saisies, scénario complet (valeurs recalculées par fractions exactes, indépendamment du code : N = 20 978,62 ; IFD 1 783,18 ; Genève 2 412,54 ; capital 25,00 ; total **4 220,72** ; reste **3 020,72**), réserve 8900/2300, bilan équilibré, taux saisi prioritaire, drapeau éteint = 404 et rien créé, garde d'accès, écran, journal sans donnée, lecture seule, aucun réseau.
- `tests/test_empreinte_metier.py` : +2 (PDF et tables métier identiques après tout le parcours ; drapeau éteint = 404, rien créé).
- Tests existants adaptés : version du schéma 5 → 6, liste des tables, test statique « aucun réseau » étendu au gabarit.
- Suite complète (`run_tests_isolated.py`, 4 lots, chacun < 4 min) : 378 + 408 + 361 + 362 = **1 509 tests, tous OK** (9 échecs attendus déjà déclarés dans le dépôt).
- Captures 390/1280 px (lues) : `docs/captures-fin-annee-f5/` (script `outils/capture_fin_annee_f5.py`, taux fictifs). Les tests ne prouvent ni l'exactitude fiscale ni la lecture d'un vrai relevé.

## 7. À faire confirmer par la fiduciaire
1. Le taux IFD et les articles cités (LIFD 58, 59, 67, 68 ; LHID 25), relus sur la version en vigueur (le fichier est entièrement « à vérifier »).
2. Que l'impôt sur le bénéfice (IFD et Genève) et l'impôt sur le capital sont déductibles du bénéfice imposable à Genève.
3. Les taux de Genève (canton + commune de Genève) sur le bénéfice et le capital, et la **base** à laquelle ils s'appliquent (après ou avant déduction de l'impôt).
4. Le **capital imposable** (fin ou début d'exercice) et l'éventuelle **imputation** de l'impôt sur le bénéfice sur celui du capital (non calculée).
5. L'**impôt minimum** éventuel (non calculé), les intérêts, le calendrier des acomptes de Genève.
6. Les pertes reportables et les corrections fiscales (charges non admises, amortissements, provisions) : saisies, jamais inventées.
7. Le classement des paiements à l'administration fiscale (acomptes de l'année, solde de l'année précédente, intérêts) et le traitement comptable retenu (charge 8900 / impôts courus 2300 / acomptes 2208 : numéros indicatifs).
8. Les arrondis (le programme arrondit au centime ; l'administration arrondit le bénéfice imposable selon ses propres règles).

## 8. Limites et décisions à valider
1. Définition de **[S]** : appliquée au sens large (source officielle **ou** pièce : avis de taxation saisi, relevé de banque), les montants calculés étant [E]. À valider (le plan disait « [S] = à confirmer par la fiduciaire »).
2. Numéros de comptes 8900 / 2300 / 2208 : indicatifs (plan de départ).
3. Pas de calcul d'impôt sur plusieurs établissements, d'impôt anticipé, ni de réductions de la réforme fiscale.
4. Les acomptes saisis à la main ne passent pas dans le grand livre (limite assumée, signalée à l'écran).
5. Le capital propre par défaut est celui du 1er janvier (non circulaire) ; l'avis de taxation prime s'il est saisi.
6. Jamais vu un avis de taxation réel : l'enchaînement des déductions est conforme au plan, à confronter à un avis lors de F8.
