# Fin d'année — lot F4 « Grand livre prévisionnel »

Éteint par défaut, comme F0-F3 : tout n'existe que si `FIN_ANNEE_ENABLED` vaut `1` (drapeau éteint : `/fin-annee/grand-livre`, son export et ses actions répondent 404, même hors connexion ; aucun fichier créé). Données de test **fictives**, aucune base de production, aucun réseau. Réponses du propriétaire prises en compte : société à Genève (1205), **non assujettie à la TVA** (aucun calcul de TVA ; si une facture en porte, une alerte le dit et la TVA va au compte 2200).

## 1. Ce que fait le lot
Quatrième onglet **« Grand livre »** (`/fin-annee/grand-livre?annee=AAAA`, année du jour par défaut). Tout est **recalculé à chaque ouverture** (rien de calculé n'est stocké, donc jamais périmé) :
1. **Bandeau permanent** : projection, pas la comptabilité officielle ; l'impôt sur le bénéfice n'est pas encore compté (lot F5).
2. **Chiffres du haut** : bénéfice avant impôt au 31.12, produits, charges, compte UBS, chacun en « Réel + Prévu ».
3. **Contrôles** : partie double (bloquant) ; **actif = passif** aux trois colonnes (bloquant) ; compte UBS du grand livre = solde du dernier relevé ; premier relevé après le 1er janvier ; mouvements non classés ; TVA inattendue ; débiteurs négatifs.
4. **Compte de résultat** et **bilan** prévisionnels au 31.12, colonnes **Réel** (ouverture + réel) / **Prévu** / **Au 31.12**. Sans soldes d'ouverture équilibrés, le bilan n'est pas affiché (le résultat l'est) et l'écran dit pourquoi.
5. **Soldes d'ouverture** saisis (compte de bilan, négatif accepté pour une correction de valeur).
6. **Travaux en cours**, **carnet de commandes**, **récurrences** (détectées + échéances saisies), **grand livre par compte** (chaque ligne marquée Réel/Prévu), **export Excel**.

## 2. Écritures (partie double)
`app/fin_annee/grandlivre/moteur.py` (pur) : une écriture = lignes (compte, débit, crédit) **égales**, sinon `ErreurComptable` (l'écran et l'export refusent d'afficher). Comptes techniques (numérotation indicative [S]) : 1020 banque, 1100 débiteurs, 1280 travaux en cours, 2200 TVA, 3400 honoraires, 3800 réductions, 3900 variation des travaux, **1099 compte d'attente** (mouvements pas classés ; n'existe que dans le grand livre).

| Source | Écriture | Statut |
|---|---|---|
| Mouvement UBS classé (F3) | banque ↔ compte ; non classé : relié entièrement à des factures (F2) → 1100, sinon 1099 | Réel |
| Facture émise | 1100 TTC / 3400 HT (+ 2200 si TVA), à la date de facture | Réel |
| Avoir émis non annulé | 3800 / 1100 | Réel |
| Facture historique validée | 1100 / 3400 | Réel |
| Encaissement des factures encore ouvertes (reste dû après rapprochements) | 1020 / 1100 à max(échéance, lendemain de la bascule), si ≤ 31.12 | Prévu |
| Carnet de commandes (`forecast`, HT, solde réparti sur les mois restants) | 1100 / 3400 en fin de mois + son encaissement à +délai de paiement | Prévu |
| Travaux en cours | 1280 ↔ 3900 au 31.12 : (heures restant à facturer × coût horaire) − solde d'ouverture 1280 | Prévu |
| Récurrences détectées (≥ 3 fois, 7/30/90/365 j, tolérance 3 j) et échéances saisies | charge/produit ↔ 1020 après la bascule | Prévu |

- **Bascule réel/prévu** = date du dernier relevé importé (plafonnée au 31.12 ; relevé d'une année précédente = tout est prévu ; sans relevé = prévu dès aujourd'hui). Une facture émise reste « réelle » même après la bascule.
- **Travaux en cours** : heures = `billing_rules.contract(...).unbilled_days × heures par jour` ; valorisées **au coût** (défaut **0 = prudent**, aucun bénéfice latent ; CO art. 960c, méthode à confirmer par la fiduciaire [S]). La **valeur de vente** s'affiche à part, jamais comptée comme produit. Les jours que le carnet facturera avant le 31.12 sont **retirés** des travaux en cours (pas de double compte).
- Un brouillon n'est pas une créance ; ses heures restent des travaux en cours.

## 3. Données et lecture seule
Migration additive **v5** (`schema.rollback()` la retire en premier) : `fin_ouverture`, `fin_echeance`, `fin_recurrence_ignoree`. La base de facturation n'est lue **que** par `paiements/facturation.py` (`mode=ro`, `query_only`), qui a gagné `ecritures_factures`, `travaux_en_cours`, `carnet_commandes` ; test octet pour octet (construire + exporter ne changent rien). Journal : codes et compteurs seulement (`grandlivre_ouvert`, `ouverture_enregistree`, `echeance_ajoutee`, `export_excel`…).

## 4. Export Excel
`export.py` (openpyxl, déjà une dépendance), construit **en mémoire** : feuilles Lisez-moi (avertissement, bascule, contrôles), Compte de résultat, Bilan, Grand livre, Écritures (journal), Plan comptable (numéros fiduciaires s'ils sont connus). Montants numériques ; colonnes Statut Réel/Prévu ; **neutralisation des formules** (un libellé de relevé commençant par `= + - @` est précédé d'une apostrophe ; testé).

## 5. Tests
- `tests/test_fin_annee_grandlivre.py` : **85 tests** (partie double équilibrée et refus, états à la main, récurrences, scénario complet avec valeurs calculées à la main — `tests/fixtures_fin_annee_f4.py` —, bascule, travaux en cours, carnet, rapprochement F2, TVA, contrôles, réglages, schéma v5, lecture seule, export, écran, drapeau éteint, journal sans donnée, aucun réseau).
- `tests/test_empreinte_metier.py` : +2 (PDF et tables métier identiques après tout le parcours ; drapeau éteint = 404, rien créé). Test statique « aucun réseau » étendu au nouveau gabarit.
- Deux tests de F3 mis à jour (version du schéma 4 → 5).
- Suite complète (`run_tests_isolated.py`, 4 lots < 9 min chacun) : 463 + 430 + 222 + 312 = **1 427 tests, tous OK** (9 échecs attendus déjà déclarés dans le dépôt) ; le lot 1 avait d'abord montré les 2 tests F3 de version, corrigés puis rejoués OK.
- Captures 390/1280 px (lues) : `docs/captures-fin-annee-f4/` (script `outils/capture_fin_annee_f4.py`).
- Les tests ne prouvent ni l'exactitude comptable/fiscale, ni la lecture d'un vrai relevé UBS.

## 6. Limites et décisions à valider
1. Numérotation PME indicative [S] ; comptes techniques codés (1020/1100/1280/2200/3400/3800/3900) : à rattacher au plan de la fiduciaire.
2. **Avoirs** : débités en 3800 contre 1100 ; un remboursement d'avoir se classe à la main en 1100. Les compensations entre factures ne sont pas comptabilisées à part.
3. **Factures historiques** validées : comptées en produit/débiteurs mais **jamais encaissées** par la projection (statut de paiement inconnu) : débiteurs possiblement gonflés.
4. Récurrences : montant = médiane des 3 derniers ; pas de contrôle de variation ; une récurrence mal détectée s'écarte d'un clic.
5. Coût horaire de revient par défaut 0 (question Q2 du plan : méthode à confirmer avec la fiduciaire).
6. Bilan **avant impôt sur le bénéfice** : les « impôts courus » arrivent avec F5. Le bilan exige un bilan d'ouverture équilibré saisi à la main (import CSV du bilan N-1 non fait).
7. Les mouvements avant le premier relevé manquent (alerte) ; le carnet est calculé depuis la date du jour, pas depuis la bascule.
8. Jamais vu un vrai relevé UBS ni de vraies données : à contrôler sur copie lors de F8.
