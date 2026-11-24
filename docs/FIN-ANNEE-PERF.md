# Fin d'année — tenue en charge (BFA-PERF)

**Question posée :** les écrans « Fin d'année » tiennent-ils sur une année chargée ? **Réponse :** avant ce lot, non pour deux écrans (Paiements : plus d'une minute ; Plan comptable : 3 secondes, 80 Mo de mémoire) ; après, **tout écran et toute action sont sous 0,7 s de calcul, sauf l'export Excel (1,1 s de calcul)**. Aucun chiffre métier n'a changé (empreinte, recette et tests identiques, voir § 4).

Année chargée **fictive** (aucune donnée réelle, aucun réseau, base jetable) : **5 000 mouvements bancaires** (34 relevés mensuels, janvier 2024 → octobre 2026), **600 factures** (20 mandats, 12 avoirs), **80 comptes** au plan, **3 ans** d'historique. Date du jour figée au 18/11/2026. Générateur déterministe : `outils/generer_annee_chargee.py` (même graine → mêmes octets).

## 1. Comment c'est mesuré

`outils/mesurer_perf_fin_annee.py` rejoue le travail du propriétaire **par l'application elle-même** (client de test Flask) : dépôt des 34 relevés un à un, rapprochement automatique puis confirmations, import du plan à 80 comptes, classement automatique, validation à la main, règles proposées puis acceptées, réglages du grand livre et de l'impôt, tous les écrans, simulateur, export Excel, PDF « une page », sauvegarde. Chaque étape est chronométrée ; la mémoire est relevée (pic du processus et pic Python par écran).

Deux temps sont relevés : le **temps réel** (« mur ») et le **temps de calcul (CPU)**. La machine de mesure est partagée avec d'autres sessions : le temps réel varie du simple au double d'un passage à l'autre. **Le verdict des 2 s se juge sur le temps de calcul**, qui ne dépend pas de la charge ; le temps réel est donné à titre indicatif.

```
/root/venvs/rc25-test-venv/bin/python -m outils.mesurer_perf_fin_annee [--repetitions 3] [--sortie rapport.json]
        [--profil NOM_ACTION]    # profil des fonctions les plus coûteuses d'une action
        [--arreter-apres NOM]    # s'arrêter après une action (mesurer l'ancien code, trop lent pour finir)
        [--garder DOSSIER]       # garder les deux bases fictives de fin de scénario (itérer vite)
```
(depuis la racine du projet, `PYTHONPATH=.` ; ~2 min 30 pour le scénario complet.)

**Empreinte métier** : à la fin, le script lit dans l'application tous les chiffres qui comptent (rapprochements posés, classement de chacun des 5 000 mouvements, écritures, compte de résultat, bilan, impôt, point bas de trésorerie, simulateur, factures ouvertes…) et en calcule un hachage. Elle sert à prouver qu'une optimisation ne change rien : **`8deb8dd5f4ad8240…` avant et après**.

## 2. Tableau avant / après

Temps de **calcul** (CPU) ; entre parenthèses le temps réel du même passage. « Avant » = commit b61b0fd ; « après » = ce lot. Seuil : 2 s.

**Note sur la colonne « avant ».** Sur le commit d'origine, l'écran Paiements et le rapprochement automatique prennent plus d'une minute : le scénario complet ne tient pas dans une commande de 10 minutes. Les lignes **Paiements / rapprochement** viennent donc du commit pur ; **toutes les autres lignes « avant » viennent du commit d'origine avec seulement le moteur de rapprochement déjà corrigé** (sinon on ne peut pas atteindre les étapes suivantes). Cela ne fausse rien : les étapes suivantes n'utilisent pas ce moteur.

### Écrans (ouverture d'une page)

| Écran | Avant | Après | Verdict |
|---|---:|---:|---|
| Paiements, avant tout rapprochement (5 000 mouvements à relier) | **42,0 s** (69 s) | **0,25 s** (0,47 s) | corrigé |
| Paiements, après le rapprochement automatique | **9,8 s** (18,9 s) | 0,16 s (0,31 s) | corrigé |
| Plan comptable, 4 000 mouvements à valider | **2,3 s** (3,0 s) | 0,09 s (0,17 s) | corrigé |
| Plan comptable, avec 30 règles proposées | **2,2 s** (2,6 s) | 0,08 s (0,09 s) | corrigé |
| Plan comptable, tout classé | 1,2 s (1,4 s) | 0,09 s (0,25 s) | amélioré |
| Plan comptable, avant classement | 17 ms | 18 ms | — |
| Grand livre 2026 / 2025 / 2024 | 0,18 / 0,21 / 0,19 s | 0,27 / 0,24 / 0,23 s | sous le seuil (voir note) |
| Impôt | 0,11 s | 0,13 s | sous le seuil |
| Trésorerie | 0,10 s | 0,12 s | sous le seuil |
| Vue d'ensemble | 0,23 s | 0,24 s | sous le seuil |
| Simulateur (ouverture) | 0,22 s | 0,21 s | sous le seuil |
| Accueil | 10 ms | 9 ms | — |

*Note :* les petites différences sur les écrans que ce lot ne touche pas (grand livre, impôt, trésorerie…) sont du bruit de mesure (un seul passage de chaque côté, machine partagée) : leur code n'a pas changé.

### Actions

| Action | Avant | Après | Verdict |
|---|---:|---:|---|
| Rapprochement automatique (bouton) | **35,4 s** (55 s) | 0,23 s (0,58 s) | corrigé |
| Analyse de rapprochement (moteur seul, 5 000 × 600) | **10,2 s** (18,6 s) ; 39,5 s sur un autre passage | 0,09 s | corrigé |
| Confirmer un rapprochement | 0,13 s | 0,11 s | — |
| Importer les 34 relevés (total) ; un relevé de mois (temps réel moyen) | 1,7 s ; 0,17 s | 1,3 s ; 0,11 s | sous le seuil |
| Aperçu / import du plan de 80 comptes | 43 ms / 15 ms | 36 ms / 10 ms | — |
| Classer automatiquement (5 000 mouvements) | 0,56 s | 0,31 s | amélioré |
| Classer automatiquement, 2e passage | 1,1 s | 0,31 s | amélioré |
| Valider un classement | 9 ms | 7 ms | — |
| Accepter une règle proposée (reclasse aussi tout ce qui attend) ; 29 règles de suite | 0,52 s ; **29,7 s** | 0,27 s ; **8,7 s** | amélioré |
| Simulateur, calcul (POST) | 0,22 s | 0,28 s | sous le seuil |
| **Export Excel** (9 feuilles, 60 000 cellules, 319 Ko) | 1,16 s (3,0 s réel, machine chargée) | **1,05 s** (1,3 s réel) | sous le seuil, voir § 5 |
| PDF « Fin d'année en une page » | 0,22 s | 0,28 s | sous le seuil |
| Sauvegarde JSON | 0,15 s | 0,18 s | sous le seuil |

### Mémoire

| | Avant | Après |
|---|---:|---:|
| Pic du processus (tout le scénario) | **372 Mo** | **112 Mo** |
| Pic Python, écran Plan comptable | **78 Mo** | 10 Mo |
| Pic Python, écran Paiements | 4,4 Mo | 4,6 Mo |
| Pic Python, grand livre / impôt / trésorerie / vue d'ensemble | 6,3 / 5,9 / 4,1 / 6,1 Mo | 6,4 / 6,0 / 4,0 / 6,1 Mo |
| Pic Python, export Excel | 18 Mo | 18 Mo |

## 3. Ce qui était lent et ce qui a été fait

Aucune règle de calcul n'a été modifiée : chaque correction évite de refaire le même travail, ou d'afficher des dizaines de milliers de lignes d'un coup.

1. **Rapprochement des paiements** (`app/fin_annee/paiements/regles.py`). Pour chaque paiement, chacune des 600 factures était cherchée dans le libellé avec un motif recompilé à chaque fois (le cache de Python ne garde que 512 motifs) et le texte du paiement renormalisé 600 fois. Maintenant : motif compilé une fois par facture (`lru_cache`), texte normalisé une fois par paiement, et un pré-filtre sur les chiffres du numéro (condition nécessaire du motif, donc même résultat). **Analyse 5 000 × 600 : 10 à 39 s → 0,1 s.**
2. **Écrans Paiements et Plan comptable** (`fin_annee_paiements.html`, `fin_annee_comptes.html`, `web.py`). Chaque ligne portait sa propre liste déroulante de 600 factures (ou de tous les comptes) : 5 000 lignes × 600 options = plusieurs dizaines de Mo de page. Maintenant : la liste d'options est construite **une fois** puis réutilisée, la recherche du libellé d'un compte se fait par dictionnaire (au lieu d'un parcours de tous les comptes à chaque ligne), et **les listes très longues sont coupées** : 50 premiers paiements, 100 premiers mouvements à valider, avec un message « les N premiers sur M » et un lien **« Tout afficher »** (`?tout=1`). Les chiffres des cartes du haut et les boutons « Rapprocher automatiquement (N) » / « Classer (N) » comptent **tout**, pas seulement ce qui est affiché ; rapprocher ou classer fait de toute façon disparaître la plupart des lignes.
3. **Classement automatique** (`comptabilite/categorisation.py`, `service.py`). Le moteur de règles normalisait (accents, majuscules) le même texte des milliers de fois (chaque règle × chaque mouvement). `plier()` est une fonction pure : mise en cache ; motifs « regex » précompilés ; les lignes à enregistrer sont écrites en bloc (`executemany`) au lieu d'une requête par mouvement. Mêmes lignes, même ordre de décision.
4. **Export Excel** (`grandlivre/export.py`). Le coût est l'écriture XML d'openpyxl (60 000 cellules, ~70 % du temps). Seule retouche : le ramasse-miettes de Python est suspendu pendant la construction du classeur (des centaines de milliers d'objets neufs déclenchent des passes complètes sur tout le tas du serveur), puis rétabli même en cas d'erreur ; gain d'environ 10 à 15 %. **Le fichier produit est identique octet pour octet** à celui de l'ancien code (les 9 feuilles, les styles et le reste, sur les 5 000 mouvements ; seul l'horodatage de création diffère).
5. **Index SQL** : vérifiés par `EXPLAIN QUERY PLAN` sur les requêtes principales (mouvements à classer, file à valider, rapprochements actifs, mouvements classés) : toutes passent par un index existant. **Aucun index ajouté, aucune migration, aucun changement de schéma.**

Essayé et abandonné : écrire l'export par lots avec un style préparé (`ws.append`) — aucun gain mesurable, complexité inutile, code remis tel qu'il était.

## 4. Preuves que rien n'a changé

| Contrôle | Résultat |
|---|---|
| Empreinte métier du scénario chargé (tous les chiffres lus dans l'application) | **identique** avant / après : `8deb8dd5f4ad8240009e25c4410e58874bcd3f1d5c2d6fc63894796d75eef9dd` |
| Recette normale `outils/recette_fin_annee.py` rejouée sur le commit d'origine et sur ce lot | **sorties identiques** (59 lignes, 25 écarts à zéro, code 0 des deux côtés) |
| `numero_dans_texte`, ancien calcul contre nouveau | **82 560 couples** numéro/texte comparés, **0 écart** |
| `analyser` (rapprochement) ancien code contre nouveau, 5 000 mouvements × 600 factures | **résultat identique** (même JSON) |
| Fichier Excel, ancien code contre nouveau | **identique octet pour octet** (hors horodatage de création) |
| Suite « Fin d'année » en 5 lots | **676 tests OK** (125 + 270 + 65 + 210 + 6) |
| Nouveaux tests `tests/test_fin_annee_perf.py` | **12 tests OK** : générateur (volume, déterminisme, rien de réel), équivalences avec l'ancien calcul, ramasse-miettes rétabli, borne de temps du rapprochement, coupure à 50 / 100 lignes et « tout afficher », listes déroulantes inchangées |

## 5. Limites et points ouverts

- **Export Excel** : ~1,1 s de calcul, 1,3 à 2,6 s de temps réel selon la charge de la machine (la mesure à 2,6 s date d'un moment où d'autres sessions tournaient). C'est la seule étape proche de 2 s ; elle est dominée par l'écriture XML d'openpyxl en Python pur. La bibliothèque `lxml`, si elle est installée, est utilisée automatiquement par openpyxl et accélère nettement l'écriture, mais **elle n'est pas dans `requirements.txt`** et je ne peux rien installer (pas de réseau) : à décider (voir décisions).
- **Écrans coupés** : l'écran Paiements affiche 50 lignes et le Plan comptable 100 à la fois ; « Tout afficher » donne tout mais produit une page très lourde (c'est voulu et écrit sur la page).
- **Mesure sur une seule machine partagée**, un scénario fictif : les ordres de grandeur sont fiables, pas la décimale. Le serveur de production n'a pas été mesuré (aucun accès, aucune donnée réelle).
- **Pas de test de charge concurrent** (plusieurs utilisateurs en même temps) : l'application est à usage d'un seul propriétaire.
- La date du jour est figée ; la fenêtre de trois ans est celle de l'année fictive, pas l'historique réel.

## 6. Fichiers

Modifiés : `app/fin_annee/paiements/regles.py`, `app/fin_annee/comptabilite/categorisation.py`, `app/fin_annee/comptabilite/service.py`, `app/fin_annee/grandlivre/export.py`, `app/fin_annee/web.py`, `app/templates/fin_annee_paiements.html`, `app/templates/fin_annee_comptes.html`.
Ajoutés : `outils/generer_annee_chargee.py`, `outils/mesurer_perf_fin_annee.py`, `tests/test_fin_annee_perf.py`, `docs/FIN-ANNEE-PERF.md`.
