# Captures — clôture des affaires, paiements, relances, quittance (BILL-AP-CAPTURES)

Code : HEAD 396451d, drapeau `AFFAIRES_PAIEMENTS_ENABLED=1` **seulement dans l'instance de test** (port 8765, arrêtée). Base jetable fictive (5 mandats « Alpha … Epsilon », 15 factures émises + 1 brouillon, de décembre 2025 à novembre 2026), copiée pour chaque largeur. Aucune donnée réelle. Date du jour de l'instance : 21.11.2026.
Fichiers `1280-*.png` (bureau) et `390-*.png` (téléphone), pages entières. Les barres fixes (menu de gauche, barre du bas sur téléphone) apparaissent au milieu des pages entières : c'est un effet de la capture, pas un défaut de l'application.
Reproduire : `outils/seed.py` (base), `outils/capturer.js` (captures), `outils/ajouter_saisie.py`.

## Écran → fichier → constat

| Écran | Fichiers | Constat (lu à l'écran) |
|---|---|---|
| 1. Détail des mandats, bouton « Clôturer l'affaire » (fermé) | `*-01a-detail-mandats-avant` | OK. Filtre « Affaires en cours (5) / clôturées (0) / Toutes ». |
| 1. Bouton ouvert (confirmation + note) | `*-01b-cloture-confirmation-ouverte`, zoom `*-01c-zoom-ligne-cloture` | **1280 px : défaut.** Le tableau déborde : la colonne « Actions » est coupée à droite (« Clôturer l'aff… », texte de confirmation tronqué, « Oui, clôturer… » coupé, champ « Note » coupé). Il faut faire défiler le tableau pour lire et valider. **390 px : correct** (le texte et le bouton rouge sont entiers). |
| 2. Après clôture : filtre « Affaires clôturées » | `*-02c-affaires-cloturees-rouvrir` | OK : « Affaire clôturée le 21.11.2026 par admin — Affaire terminée (donnée fictive) », bouton « Rouvrir l'affaire ». **Incohérence :** l'affaire clôturée (Delta) reste affichée dans « Position des mandats actifs » en haut de cette même page. |
| 2. Première page avant / après | `*-02a-…-avant-cloture`, `*-02b-…-apres-cloture` | Delta disparaît bien des anneaux et du tableau de situation. **Incohérence :** l'alerte « Attention — Bon de commande consommé à 100 % — Mandat Delta » reste dans « Calendrier et alertes » après clôture. |
| 3. Factures à confirmer, une par une | `*-03a-paiements-a-confirmer`, `*-03b-paiements-apres-reponse` | Fonctionne : « facture 1 sur 8 », après réponse « facture 1 sur 7 » (compteurs cohérents : 8 → 7, payées 7 → 8). Défauts de forme : le bouton principal s'intitule littéralement **« Payée le … »** (points de suspension, peu clair) ; la date s'affiche `11/21/2026` (format du navigateur de test en anglais, à revoir seulement si l'on force le format suisse). Texte d'en-tête en petits caractères gris, peu lisible. |
| 3. Corriger (factures payées) | `*-03c-paiements-corriger` | Le bouton « Corriger » ne déplie rien à la capture (la page montre la liste des payées avec leur origine) : **non vérifié, à refaire à la main**. Les factures présumées payées affichent « date inconnue » (voulu). |
| 4. Pop-up relance hebdomadaire | `*-04-popup-relance-hebdomadaire` | 1280 et 390 : lisible, 7 factures, boutons « Télécharger la relance (PDF) » / « Marquer payée » / « Me le rappeler dans une semaine » / « Fermer ». Le pop-up n'apparaît **pas à la 1re connexion** (le pop-up QR-facture passe avant : voir `*-00-connexion1-…`), il vient à la connexion suivante. Sur 1280 px la liste défile dans le pop-up (3 factures visibles sur 7). |
| 5. PDF de relance proposé | `relance-exemple-6.pdf` (facture 2026-5) | Contenu correct, en français, montant 6 486,00 CHF, 169 jours écoulés. Défauts : l'étiquette « Adresse de facturation : » est au milieu et l'adresse du client à l'extrême droite ; la mention « conditions de paiement » (30 jours) n'y figure pas ; pas de page QR-facture (option éteinte, donc normal). |
| 6. Message rouge → gris | `*-06a-message-rouge`, `*-06b-message-quittance-gris` | OK : « Dépassement à examiner » rouge avec motif et bouton « Confirmer le dépassement », puis gris « Confirmé le 21.11.2026 à 03:28:12 par admin — « … » (valeur confirmée : 2,00 j) » + « Annuler la confirmation ». **Heure fausse :** 03:28 alors que l'heure locale était 10:28 (décalage de 7 h : l'heure UTC est affichée comme si elle était locale). Sur téléphone la quittance du tableau de situation est repliée ; elle se voit dans « Position des mandats » (onglet Mandats). |
| 6. « Aggravé depuis la confirmation » | `*-06c-message-aggrave` | **Non obtenu.** Ajout de 8 h de saisie sur Gamma : alerte passée à 200 % (+3 j) mais le message reste gris, car la quittance suit le solde contractuel (jours facturés), qui ne bouge qu'à l'émission d'une facture. À montrer il faudrait émettre une nouvelle facture pour Gamma. |
| 7. Page d'émission (dépassement, ordre chronologique) | — | Non capturée (hors des 8 captures demandées). |
| 8. Lignes « À traiter » | visibles en haut de `*-02a`, `*-02b`, `*-06b` | OK : « 7 factures non payées depuis plus de 40 jours » (rouge, bouton « Relancer ») et « 8 factures à confirmer : payée ou non ? ». Les compteurs suivent les réponses (6 et 7 après une réponse). **Texte périmé :** l'alerte « Information — Échéance de paiement atteinte … Le paiement n'est pas suivi dans l'application : vérifier sur le compte avant de relancer » contredit désormais le suivi des paiements, et s'affiche encore pour une facture à confirmer. |

Autres points : `essai/`, `brut/`, `brut2/` sont des restes de mes essais (je n'ai pas le droit de supprimer) ; à effacer par vous.

## Les 8 décisions pour le propriétaire

| # | Décision | Valeur actuelle | Phrase pour le propriétaire |
|---|---|---|---|
| 1 | Seuils « plus de 40 jours » et « plus de 6 mois » | strict : relance dès le 41e jour ; présumée payée si datée de plus de 6 mois (le jour anniversaire reste « à confirmer ») | « Une facture est relancée dès le 41e jour sans paiement, et considérée payée d'office si elle a plus de 6 mois ; voulez-vous garder ces limites ? » |
| 2 | « Jours de retard » | le PDF dit « jours écoulés depuis la facture », pas un retard sur l'échéance (aucune échéance enregistrée) | « La lettre de relance compte les jours depuis la date de la facture ; voulez-vous plutôt un vrai retard avec un délai de paiement à saisir (30 jours ?) ? » |
| 3 | Clôture d'affaire avec brouillons ou impayés | clôture toujours permise ; les brouillons restent dans « À traiter », les impayés restent suivis | « On peut clôturer une affaire même s'il reste un brouillon ou une facture impayée ; faut-il l'empêcher ? » |
| 4 | Factures historiques | exclues du suivi de paiement et des relances | « Les anciennes factures reprises d'un autre système ne sont pas suivies ni relancées ; est-ce bien ce que vous voulez ? » |
| 5 | Montant dû | total imprimé moins les avoirs imputés en compensation ; un avoir « à rembourser » n'est pas déduit | « Le montant réclamé tient compte des avoirs compensés, pas des avoirs à rembourser ; d'accord ? » |
| 6 | Facture annulée par un avoir total | reste dans la liste des paiements | « Une facture entièrement annulée apparaît encore dans les paiements ; faut-il la retirer ? » |
| 7 | Messages orange (« Réalisé > commandé », « Attention… » à la création d'un brouillon) | non quittançables | « Seuls les messages rouges peuvent être confirmés ; faut-il aussi pouvoir confirmer les orange ? » |
| 8 | Limite de la quittance | si le dépassement disparaît puis revient à un niveau égal ou inférieur, le message reste gris ; annulable à la main | « Un dépassement déjà confirmé ne redevient rouge que s'il s'aggrave ; est-ce acceptable ? » |

Décisions supplémentaires nées des captures : corriger l'affichage de la colonne « Actions » à 1280 px, retirer une affaire clôturée de « Position des mandats actifs » et des alertes, remplacer le texte « paiement non suivi », corriger l'heure affichée (UTC), préciser le bouton « Payée le … ».
