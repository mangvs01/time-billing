# Fin d'année — ce qu'on envoie à la fiduciaire

## Avant d'envoyer (ce que vous demandez d'abord à la fiduciaire)
1. **Son plan de comptes** (fichier CSV : numéro, libellé) : à importer dans « Plan comptable ». Sans lui, le fichier porte nos numéros de départ, indicatifs.
2. **Le bilan de clôture de l'an dernier** : à saisir comme soldes d'ouverture. Sans lui, pas de bilan ni de balance complète.
3. **Les taux de l'avis de taxation** (bénéfice et capital) : sans eux, l'impôt reste « non calculé ».
4. Dans l'application : aucun mouvement UBS laissé « pas classé » (compte d'attente 1099) et les contrôles de la feuille Lisez-moi sans « BLOQUANT ».

## Ce qui est envoyé : un seul fichier Excel (onglet « Grand livre » → bouton « Télécharger pour la fiduciaire (Excel) »)
| Feuille | Contenu |
|---|---|
| **Lisez-moi** | Explications en français simple, état du dossier, contrôles, ce qu'on demande de confirmer |
| Compte de résultat, Bilan | Réel / Prévu / total au 31.12 ; l'impôt y est marqué « estimé » |
| **Balance** | Tous les comptes : ouverture, réel, prévu, solde **avant** et **après** les écritures de clôture estimées (travaux en cours, impôt) |
| Soldes d'ouverture | Le bilan au 1er janvier tel que saisi, débit = crédit contrôlé |
| Grand livre, Écritures | Chaque ligne datée, **Réel ou Prévu**, avec sa **pièce** (n° de facture ou d'avoir ; date et référence du mouvement UBS) ; « Aucune : projection » pour le prévu |
| **Impôt (estimation)** | Calcul détaillé, marqué ESTIMATION : ni taxation, ni conseil fiscal |
| Plan comptable | Comptes utilisés avec **le numéro de la fiduciaire** (dernière colonne de chaque feuille) ; « à rattacher » si elle n'en a pas donné |

Le fichier se fabrique en mémoire, n'ajoute ni IBAN ni identifiant interne (les textes des relevés sont repris tels quels : à relire avant l'envoi) et ne modifie rien dans la facturation.

## Ce qu'on demande à la fiduciaire de confirmer
1. **Plan de comptes** : nos comptes correspondent-ils aux vôtres ? Numéros manquants ?
2. **Soldes d'ouverture** : conformes à vos comptes annuels de l'an dernier ?
3. **Classement** des mouvements UBS par compte ; sort du compte d'attente 1099.
4. **Travaux en cours** (heures non facturées, valorisées au coût, 0 par défaut) et factures historiques / débiteurs.
5. **Impôt** : règles, déductions et taux de l'estimation (données fiscales « à vérifier », jamais relues).
6. **TVA** : la société n'est pas assujettie ; cela reste-t-il exact au vu du chiffre d'affaires ?
7. Les **pièces** : lesquelles voulez-vous en PDF (factures, relevés UBS) en plus du fichier ?

## Limites à connaître
- Le fichier est une **projection** : tout ce qui est « Prévu » n'est ni une pièce ni une écriture comptable ; le dernier relevé importé fixe la frontière Réel / Prévu.
- Vérifié sur une **copie fictive** (29 contrôles, 0 écart) ; jamais sur un vrai relevé UBS ni sur le plan d'une vraie fiduciaire : à contrôler au premier envoi.
