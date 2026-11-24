# Fin d'année — passage téléphone et accessibilité (BFA-MOBILE)

Contrôle de **tous** les écrans Fin d'année sur la copie FICTIVE d'une année entière (recette `tests/recette_fin_annee.py`) : vue d'ensemble, relevés, paiements, plan comptable (et aperçu de l'import du plan), grand livre, impôt, trésorerie, « Et si ? ». Aucune donnée réelle, aucun réseau, aucun calcul modifié.

Rejouable : `/root/venvs/rc25-test-venv/bin/python -I outils/audit_mobile_fin_annee.py DOSSIER` (axe-core 4.14 lu dans un fichier local, variable `AXE_JS`). Il joue **2 états** de la base fictive (« étape » : relevé importé et classé par règles, avec boutons à cliquer ; « final » : parcours complet), **2 largeurs** (390 et 1280 px), **2 thèmes** (sombre par défaut, clair) = 56 mesures, et compare l'**empreinte métier** de la facturation avant et après (`outils/empreinte_metier.py comparer`).

## Critères et résultat (390 px, 14 pages × 2 thèmes = 28 mesures ; chiffres cumulés)

| Critère | Avant | Après |
|---|---:|---:|
| Débordement horizontal de la page | 0 | **0** |
| Texte qui sort de sa carte / cellule | cartes de chiffres débordantes sur 6 écrans, expressions de règles coupées | **0** |
| Cibles tactiles < 44 px (hors liens au milieu d'une phrase) | 402 | **0** |
| axe-core critique / sérieux (WCAG 2.0 / 2.1 / 2.2 A-AA + bonnes pratiques) | 4 écrans (304 listes déroulantes sans nom) | **0** |
| Contraste < 4,5:1 (3:1 gros texte), clair et sombre, calcul propre* | 28 textes (montants négatifs de la trésorerie, sombre : 2,35:1) | **0** |
| En-têtes de colonne vus par un lecteur d'écran (arbre d'accessibilité Chromium) | 0 sur 606 en mode cartes | **606 / 606** (`scope="col"`, ligne d'en-tête masquée visuellement mais conservée) |
| Chiffres alignés à droite en chiffres tabulaires (bureau) | 140 colonnes à gauche | **0** |
| Empreinte métier de la facturation avant / après | — | **identique** |

\* axe-core ne sait pas lire le fond sous le halo du fond de page (pseudo-élément) : ses 1 600 « incomplets » ont été remplacés par un calcul de contraste propre (couches d'arrière-plan composées), sur chaque texte de chaque écran.

## Ce qui a été corrigé (gabarits et CSS, `app/templates/`)
- **`_fin_annee_nav.html`** (chargé par tous les écrans Fin d'année ; règles limitées à ces écrans par `body:has(#finNav)`) : menu « Fin d'année » sur une ligne qui défile à 390 px, onglet actif amené à l'écran (petit script signé par le nonce) ; cibles ≥ 44 px (menu, « Retour », « Aller au contenu », boutons, champs, `<summary>` des volets) sur téléphone et écrans tactiles ; cartes de chiffres à deux colonnes qui tiennent dans la carte ; texte long qui passe à la ligne dans les cartes ; en-tête de tableau conservé pour les lecteurs d'écran en mode cartes ; colonnes `.num` alignées à droite en chiffres tabulaires.
- **8 gabarits `fin_annee*.html`** : `scope="col"` sur les 153 en-têtes ; classe `num` sur les colonnes de montants, taux, heures, effectifs (th et td) ; liste déroulante « Corriger » du plan comptable nommée (« Autre compte pour le mouvement du … ») ; navigation d'exercice, choix d'horizon et lien « Voir » des alertes en vraies cibles de 44 px ; montants négatifs de la trésorerie et de « Et si ? » en couleur du thème (`var(--err)`) au lieu d'un rouge fixe illisible en sombre.
- **Outils** : `outils/audit_mobile_fin_annee.py` / `.js` ; **test** `tests/test_fin_annee_mobile.py` (6 tests : `scope`, `num`, nom des listes, règles CSS).

## Captures lues (`docs/captures-fin-annee-mobile/avant/` et `apres/`)
`mobile-390-dark-…` et `bureau-1280-dark-…` pour chaque écran, `audit.json` pour les mesures (thème clair mesuré, non capturé). Lues après correction : vue d'ensemble, plan comptable (étape), grand livre (390 et 1280), trésorerie, aperçu du plan, impôt (390). Les 28 captures « avant » viennent d'une exécution faite avant corrections (sans le calcul de contraste ni le contrôle de débordement des cartes, ajoutés ensuite : le défaut des cartes a été vu sur la capture du grand livre). Les images sont réduites à 128 couleurs pour rester légères ; la barre du bas qui flotte au milieu des captures est un effet de la capture pleine page.

## Limites honnêtes
- **Liens au milieu d'une phrase** (« Importer un relevé », « Grand livre »…) : gardés à leur taille de texte (exception WCAG 2.5.8 « lien dans une phrase ») : 38 mesurés après correction (70 avant, certains étant devenus de vraies cibles). Les liens isolés, boutons et champs sont tous ≥ 44 px.
- Pas de lecteur d'écran réel (NVDA, VoiceOver) ni de vrai téléphone : mesures par Chromium (Playwright) et son arbre d'accessibilité, à 390 px. Largeur inférieure à 360 px non contrôlée (une seule colonne de cartes prévue sous 340 px).
- Les écrans hors Fin d'année (barre latérale, barre du bas, facturation) ne sont pas touchés.
- Le chargement de l'accueil enregistre un mémo « dernier rappel QR » dans les réglages : retiré de la copie jetable avant la comparaison d'empreinte (étranger à la facturation).
