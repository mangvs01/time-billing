# BILL-AP-AFFICHAGE-1280 — deux défauts d'affichage du lot « affaires / paiements »

Départ : HEAD 07e39b0 (branche campaign/billing-mdp). Rien n'est commité. Données fictives, base jetable, instance de test sur le port 8765 uniquement (arrêtée ; le port est libre).

## Ce qui a changé

**Défaut 1 — « Détail des mandats », largeur 1280.** Drapeau allumé, la case de confirmation du dépassement (rouge : motif + « Confirmer le dépassement » ; grise : « Confirmé le … » + « Annuler la confirmation ») n'est plus rendue dans la cellule étroite « Solde contractuel ». Elle a sa propre ligne juste sous la ligne du mandat : `<tr class="subrow q-row"><td colspan="12" class="q-cell">`, sur toute la largeur du tableau. La cellule « Solde contractuel » garde son nombre. La colonne « Actions » (Saisies, Modifier, Clôturer l'affaire) n'a pas bougé. La confirmation reste possible depuis ce tableau.
Pour que cette ligne pleine largeur ne soit pas traitée comme « dernière cellule collée à droite » (240 à 280 px), une règle plus spécifique l'annule (`td.q-cell:last-child`). Le bloc reste collé à gauche si le tableau défile (`.q-wrap`, `max-width:min(100%,760px)`). Sous 1101 px (tablette, téléphone), la ligne n'a ni cadre ni retrait : la case est posée sous la carte du mandat, pleine largeur.

**Défaut 2 — « Position des mandats actifs ».** La boîte orange « Réalisé > commandé (+x j) » (non confirmée ou confirmée) occupe toute la ligne sous le nom du mandat, comme la boîte « Dépassement à examiner » : `.bal-h>.quittance-orange,.bal-h>.quittance-ok{flex:0 0 100%;…}`.

**Drapeau éteint.** Le HTML de la cellule est exactement l'ancien (`<br><span class="warnbox" role="status">…</span>`) ; aucune ligne supplémentaire ; le style ne gagne que des règles visant des classes absentes de la page éteinte. Les textes validés et les règles (6 mois, 30 jours, lettre sans nombre de jours, relance hebdomadaire) ne sont pas touchés.

## Fichiers

- `app/templates/index.html` : le message rouge du Détail n'est plus dans la cellule quand le suivi est allumé ; une ligne `q-row` est ajoutée après la ligne du mandat en dépassement (+1 ligne, −1 ligne).
- `app/templates/_ds.html` : 12 lignes de style ajoutées (bloc « BILL-AP-AFFICHAGE-1280 »), aucune ligne existante modifiée.
- `tests/test_ap_affichage_1280.py` (nouveau, 10 tests).
- Outils de capture (nouveaux) : `docs/captures-affaires-paiements/outils/capturer_affichage.js` et `capturer_accueil.js`.
- Captures : `docs/captures-affaires-paiements/rc50-affichage/` (voir ci-dessous).

## Tests

- Suite complète, `/root/venvs/rc25-test-venv/bin/python -I outils/run_tests_parallel.py -j 2` : **1411 tests, tous OK, 5 échecs attendus** (les mêmes 5 que d'habitude). Lancée en deux lots disjoints de modules (39 + 38 modules ; 657 tests en 343 s, puis 754 tests en 296 s, sorties `OK (expected failures=3)` et `OK (expected failures=2)`) : une seule passe aurait dépassé de peu les 600 s autorisés par commande.
- Une première passe unique (582 s) avait donné 1 échec : `tests.test_ap_relecture.ColonneActions.test_drapeau_allume_la_colonne_reste_collee`, qui fige la chaîne `td:last-child{position:sticky;right:0`. J'avais d'abord modifié ce sélecteur ; je l'ai rétabli tel quel et remplacé par une règle d'annulation plus spécifique. Ce test n'a pas été modifié.
- `tests/test_ap_drapeau_eteint_rendu.py` : vert, références non touchées.
- Nouveaux tests (structure, sans navigateur) : la case rouge puis grise est hors des cellules étroites, dans une ligne à une seule cellule `colspan=12` juste sous son mandat ; les 12 colonnes et les 3 boutons d'action sont toujours dans la ligne du mandat ; pas de ligne de confirmation sans dépassement ni pour un mandat sans PO ; une ligne par mandat, au bon endroit ; règles de style présentes ; boîte orange (non confirmée et confirmée) enfant direct de l'en-tête de la position ; boîte rouge de la position et carte de la première page inchangées ; drapeau éteint : cellule d'origine intacte, aucune ligne en plus.
- Preuve que les tests mordent : lancés sur une copie de HEAD (`git archive`, code d'avant), **5 échouent** (les 5 qui visent le défaut) et 5 passent (garde-fous de non-régression : drapeau éteint, boîte rouge de la position, carte de la première page, pas de ligne sans dépassement, boîte orange confirmée).
- Limite : ces tests prouvent la structure et la présence des règles de style, pas l'aspect. L'aspect est prouvé par les captures.

## Captures (lot allumé, base fictive) et constat

Dossier : `docs/captures-affaires-paiements/rc50-affichage/`, nommage `LARGEUR-avant|apres-ÉCRAN.png` (largeurs 1280, 1440, 390 ; 900 en « après » seulement, en complément). Écrans : `D1` Détail, rouge non confirmé ; `D2` Détail, gris confirmé ; `P1` Position, orange non confirmé ; `P2` Position, orange confirmé. Suffixes : `-rangee` (rangée du mandat Gamma recadrée), `-panneau` (tout le panneau), `-beta` (bloc du mandat Beta). Mesures automatiques dans `mesures-avant-*.txt` et `mesures-apres-*.txt`. Toutes les captures citées ci-dessous ont été ouvertes et lues.

| Capture | Ce qu'on y voit |
|---|---|
| `1280-avant-D1-…-rangee` | Défaut : la case rouge est rognée par la colonne « Actions » : « Dépassem… », « Motif (… », « Confirm… ». Mesure : le champ Motif et le bouton « Confirmer le dépassement » sont recouverts (`atteint:false`). |
| `1280-avant-D2-…-rangee` | Même défaut en gris : « Confirmé… », texte coupé, « Annul… ». Le bouton « Annuler la confirmation » est recouvert. |
| `1280-apres-D1-…-rangee` | Case rouge entière sous la ligne du mandat : titre « Dépassement à examiner », champ « Motif (facultatif) », bouton « Confirmer le dépassement » pleine largeur de la case. À droite de la ligne du mandat, « Saisies », « Modifier », « Clôturer l'affaire » sont intacts. Le bouton est atteignable (mesure `atteint:true`, dans la fenêtre et dans le conteneur). |
| `1280-apres-D2-…-rangee` | Case grise entière : « Confirmé le 22.11.2026 à … par admin — « Dépassement accepté par le client (fictif) » (valeur confirmée : 2,00 j) » et bouton « Annuler la confirmation » entier. |
| `1280-apres-D1-…-panneau` | Tout le tableau : les deux mandats en dépassement (Gamma, Beta) ont chacun leur case rouge sous leur ligne ; Epsilon, Delta, Alpha n'en ont pas ; la colonne « Actions » collée à droite est visible partout ; pas de défilement horizontal de la page. |
| `1440-apres-D2-…-rangee` | Case grise entière, même présentation ; boutons d'action intacts. (À 1440 le défaut n'existait pas avant : mesures `atteint:true` déjà en « avant ».) |
| `390-avant-D1-…-rangee` | Avant : la case était dans la carte du mandat, à la place de « Solde contractuel ». |
| `390-apres-D1-…` et `D2-…-rangee` | Carte du mandat inchangée (« Solde contractuel (j) −2,00 »), puis la case rouge / grise entière posée sous la carte, pleine largeur, boutons entiers. Aucun débordement horizontal. |
| `900-apres-D1-…-rangee` | Tablette (cartes à deux colonnes) : case rouge pleine largeur sous la carte, entière. |
| `1280-avant-P1-…-beta` | Défaut 2 : la boîte orange ne prend qu'environ la moitié de la largeur, à droite du nom du mandat, avec « Motif », « Confirmer » ; la boîte rouge « Dépassement à examiner » en dessous est pleine largeur. |
| `1280-apres-P1-…-beta` | La boîte orange passe sous le nom « Mandat Beta (fictif) », pleine largeur, comme la boîte rouge juste en dessous ; la pastille « Réalisé > commandé (+2,00 j) », le champ « Motif (facultatif) » et le bouton « Confirmer » sont entiers. |
| `1280-apres-P2-…-beta` | Orange confirmée : même place et même largeur, grise : « Confirmé le … par admin — « Jours supplémentaires acceptés (fictif) » (valeur confirmée : 2,00 j) » + « Annuler la confirmation ». La boîte rouge de Beta (non confirmée) reste dessous. |
| `1440-apres-P1-…-beta` | Idem à 1440 ; `390-apres-P1/P2-…-beta` : idem sur téléphone, boîte pleine largeur, texte à la ligne, boutons entiers. |

Mesures finales : à chacune des 4 largeurs (1280, 1440, 390, 900), 11 mesures sur 11 « bouton ou champ entier, atteignable, dans la fenêtre et dans son conteneur » ; débordement horizontal de la page : non, partout.

**Page d'accueil à 390** (`390-avant-A1-accueil.png` / `390-apres-A1-accueil.png`, et `A2-onglet-mandats`) : « avant » pris sur une copie de HEAD, « après » sur le dépôt. Même taille (390 × 5157) et **aucune différence de pixel** sur la dernière paire (diff vide). Une première paire, prise avant ma dernière retouche de style, différait seulement dans la colonne des anneaux (x 42–106) : bruit d'animation des anneaux, recadrée et lue des deux côtés la carte Gamma était identique (anneau 167 %, boîte orange sur sa propre ligne, « Confirmer »). Pas de débordement. L'onglet Mandats diffère de 12 px de hauteur, ce qui est attendu (case sous la carte du mandat).

## Points à connaître

- Le brief mentionne « un message orange » dans « Détail des mandats » : le tableau ne contient aucun message orange (ni avant ni après), seulement le rouge ; l'orange n'existe que dans « Position des mandats actifs » et sur les anneaux de la première page. Je l'ai donc capturé dans « Position », non confirmé puis confirmé.
- Pour la comparaison rouge/orange dans « Position », j'ai confirmé le rouge de Gamma depuis le Détail, et l'orange de Beta depuis la Position ; la boîte rouge de Beta reste non confirmée juste sous la boîte orange.

## Ce qui n'a PAS été vérifié

- Navigateurs autres que Chromium (Playwright) ; thème clair non capturé (tout est en thème sombre, celui de la base de test) ; seules les largeurs 1280, 1440, 900 (complément) et 390 ont été vues, pas les largeurs intermédiaires (1101 à 1279 px, 761 à 899 px) : le comportement du CSS y est attendu, mais non constaté.
- Cas d'un tableau avec défilement horizontal réel (largeur de fenêtre plus étroite que le tableau en 1101–1279 px) : le bloc doit rester collé à gauche (`position:sticky;left:0`), non constaté.
- Rien n'a été fait sur une base réelle ; le rendu avec les vrais mandats (noms plus longs, plus de mandats en dépassement) n'est pas vu.

## Restes à nettoyer (je n'ai pas le droit de supprimer)

- `docs/captures-affaires-paiements/rc50-affichage/1280-avant-P1-position-orange-non-confirme-gamma.png` et `1280-avant-P2-position-orange-confirme-gamma.png` : restes d'un premier essai de mon script (autre mandat), à supprimer ; ils ne correspondent pas aux captures retenues (suffixe `-beta`).
- `/tmp/bill-ap-aff-seed-*`, `/tmp/bill-ap-aff-run-*`, `/tmp/bill-ap-acc-run-*`, `/tmp/bill-ap-aff-head-*` (bases jetables fictives, copie de HEAD) : fichiers temporaires hors dépôt.
- Les dossiers non suivis déjà présents avant ma mission (`brut/`, `essai/`, `relecture/`, `outils/explore.js`) ne sont pas à moi : je n'y ai pas touché.
- Un `rm -f` de mes propres captures a été refusé (suppression interdite) ; je ne l'ai pas contourné, j'ai écrasé les fichiers par leur nom.

## Décisions à faire valider

1. Sous 1101 px (tablette, téléphone), la case de confirmation du Détail sort de la carte du mandat et se pose sous elle, au lieu de rester dans la carte à la place de « Solde contractuel » : c'est le prix de la solution « ligne dédiée », identique sur toutes les largeurs. À valider à l'œil sur `390-apres-D1/D2`.
2. Commit à faire par le superviseur : `app/templates/_ds.html`, `app/templates/index.html`, `tests/test_ap_affichage_1280.py`, les deux outils de capture et le dossier `rc50-affichage/` (après suppression des 2 fichiers `-gamma.png`).
