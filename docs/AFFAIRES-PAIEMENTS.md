# Clôture des affaires, suivi des paiements, rappel des impayés, quittance des messages rouges (BILL-AFFAIRES-PAIEMENTS)

Demande du propriétaire du 20/11. **Candidat, non déployé, non commité.** Tout est derrière le drapeau `AFFAIRES_PAIEMENTS_ENABLED` (même mécanique que `QR_BILL_ENABLED` : lu à chaque appel, éteint s'il n'est pas posé ; valeurs admises `1 true yes oui on`). Drapeau éteint : la structure de base est créée (migration additive) mais aucun écran, aucune route, aucun pop-up, aucun message n'est modifié (les routes répondent 404).

## Ce que fait chaque partie

| Partie | Écran / route | Règle |
|---|---|---|
| Clôture d'affaire | « Mandats & prévisionnel » → tableau « Détail des mandats » : **Clôturer l'affaire** (confirmation dans la page, note facultative) / **Rouvrir l'affaire** ; filtre **Affaires en cours / Affaires clôturées / Toutes** ; `POST /affaire/<id>/cloturer`, `/rouvrir` | Marqueur seulement (date, auteur, note) : saisies, factures, historique, PDF et mandat actif ne changent pas. Une affaire clôturée disparaît de la première page (anneaux d'avancement, tableau de situation synthétique, total « réalisé non facturé ») mais reste dans le filtre. **Distincte** de la « clôture du mandat » existante (qui bloque la saisie). |
| Paiements | `GET /paiements` ; `POST /paiement/<id>/payee` (date), `/pas-payee` | Une ligne par facture émise dans `invoice_payments` (payée oui/non, date de paiement, origine, qui, quand). Origines : « présumée payée (plus de 6 mois) », « confirmée par l'utilisateur », « à confirmer ». File « à confirmer » présentée **une facture à la fois** (numéro, client, affaire, montant dû, date). Corrigeable à tout moment (nouvelle date, « finalement pas payée »). Chaque réponse est tracée dans le journal d'audit (valeur avant). La date de paiement ne peut être ni future ni antérieure à la date de la facture. |
| Rappel des impayés | pop-up à la connexion ; `GET /facture/<id>/relance.pdf` ; `POST /impayes/rappel-plus-tard` | Facture émise non payée dont l'**échéance est dépassée** (date de la facture + délai de paiement : facture, sinon mandat, sinon 30 jours par défaut ; voir « 30 jours par défaut » ci-dessous). Au plus **une fois par semaine par utilisateur** (réglage `impayes_rappel_dernier:<utilisateur>` ; décidé à la connexion, une consultation n'écrit rien ; valeur future = échue). Un seul pop-up par connexion : QR-facture, puis sauvegarde, puis impayés (la date n'est écrite que lorsqu'il est montré, donc il vient à la connexion suivante). Boutons : Marquer payée (le pop-up reste ouvert sur le reste), Télécharger la relance (PDF), Me le rappeler dans une semaine. |
| PDF de relance | idem | Fait à la demande depuis la copie figée de la facture (rien n'est enregistré, la facture émise et son PDF ne bougent pas) : en-tête, coordonnées de l'émetteur, adresse du client, n° et date de la facture, montant dû (net à payer si imputation d'avoir), délai de paiement et échéance (jamais le nombre de jours de retard), texte de rappel courtois, coordonnées de paiement ; **page QR-facture** ajoutée si l'option générale est allumée et la case cochée sur la facture. |
| Tableau de bord | « À traiter » | Deux lignes ajoutées : « N factures à confirmer » et « N factures non payées depuis plus de 40 jours » (rouge). Lien « Paiements des factures » dans « Position des mandats actifs ». |
| Quittance des messages rouges | bouton **Confirmer** (ex. « Confirmer le dépassement ») avec motif facultatif ; `POST /quittance/confirmer`, `/quittance/annuler` | Enregistre qui, quand, le motif et la **valeur calculée par le serveur** à ce moment (jamais un chiffre envoyé par le navigateur). Confirmé : message **gris** « Confirmé le … par … ». Redevient rouge si la valeur dépasse celle confirmée (nombre) ou si la donnée change (texte) ; « Aggravé depuis la confirmation… » ; annulable. |

## Migration (additive, idempotente, `init()`)

- `ALTER TABLE projects ADD COLUMN` : `affaire_closed_at TEXT`, `affaire_closed_by TEXT`, `affaire_closed_note TEXT DEFAULT ''`.
- `CREATE TABLE IF NOT EXISTS invoice_payments(invoice_id PK → invoices, paid 0/1, paid_on, origin, confirmed_by, confirmed_at, updated_at)` : **table à part**, car une facture émise est immuable (déclencheurs `issued_invoice_no_update`) ; on n'écrit jamais dans `invoices`.
- `CREATE TABLE IF NOT EXISTS warning_confirmations(key PK, kind, value, label, reason, confirmed_by, confirmed_at)`.
- **Présomption des 6 mois** : faite **une seule fois**, quand le drapeau est allumé (au démarrage ou à la première connexion ; marqueur `paiements_migration_6_mois` dans `settings`) : facture émise datée **strictement avant** (aujourd'hui − 6 mois calendaires) → « présumée payée » (date de paiement inconnue, laissée vide, jamais inventée) ; jour anniversaire exact et plus récent → « à confirmer ». Les factures émises plus tard n'ont pas de ligne : elles comptent comme « à confirmer ».
- Les sauvegardes JSON et la restauration prennent les deux nouvelles tables sans changement (elles lisent toutes les tables).
- **Retour arrière** (si besoin, base arrêtée et sauvegardée) : `DROP TABLE invoice_payments; DROP TABLE warning_confirmations; ALTER TABLE projects DROP COLUMN affaire_closed_at; … affaire_closed_by; … affaire_closed_note; DELETE FROM settings WHERE key='paiements_migration_6_mois' OR key LIKE 'impayes_rappel_dernier:%';` — les factures, saisies et PDF ne sont pas touchés (test `Migration.test_annulation_de_la_migration_ne_touche_pas_les_factures`).

## Recensement des avertissements rouges (point 7)

| Avertissement | Où | Traitement |
|---|---|---|
| « Dépassement à examiner » (solde du bon de commande négatif) | tableau de situation (première page), détail des mandats, carte de position des mandats | **Quittançable** (`po_solde:<mandat>`, valeur = jours de dépassement) |
| « Dépassement du bon de commande » à l'émission | page « Contrôler et émettre » | **Quittançable** (`po_emission:<brouillon>`) |
| « Émission hors ordre chronologique » | page d'émission | **Quittançable** (`ordre_chrono:<brouillon>`, valeur = n° de la facture plus récente) |
| « Échéance dépassée » d'une note de crédit à rembourser | « À traiter » (ligne rouge) | **Quittançable** (`credit_echeance:<avoir>`, valeur = échéance + solde) ; la ligne passe du rouge au neutre |
| Contrôles de facture n° 1 à 15 en échec (`invoice_checks.py`) | page d'émission | **Non quittançables, par conception** : ils bloquent l'émission ; seuls les contrôles 12 et 13 admettent déjà une dérogation motivée (une raison par contrôle, auteur, date, anomalie, au journal) |
| Saisies déjà facturées corrigées (écart post-facturation) | page d'émission, « À traiter » (« Décision requise ») | **Déjà décidables** par l'écran de décision existant (note de crédit, compensation ou aucune action) ; non doublé |
| Facture antidatée | page d'émission | **Déjà confirmée** par la case explicite obligatoire ; non doublée |
| « Saisie déjà facturée » | édition d'une saisie | **Déjà confirmée** à chaque modification (case obligatoire + motif) |
| Émission suspendue pour lignes manuelles, champs de l'émetteur manquants, restauration bloquée, adresse trop longue | divers | Blocages, pas des avertissements : non quittançables |
| « Réalisé > commandé » (badge et anneau orange), avertissement « Attention… » à la création d'un brouillon | première page, message transitoire | **Orange, non rouge** ; non modifiés (à décider s'ils doivent aussi être quittançables) |

Limite connue : si le dépassement disparaît puis revient à une valeur inférieure ou égale à celle confirmée, le message reste gris (la confirmation couvre ce niveau) ; elle peut être annulée à la main.

## Écrans à capturer par le superviseur (drapeau allumé sur une copie de test)

1. « Mandats & prévisionnel » → Détail des mandats : filtre, boutons « Clôturer l'affaire » fermé puis ouvert (confirmation dans la page).
2. Même écran, filtre « Affaires clôturées » avec « Rouvrir l'affaire », puis la première page sans l'affaire clôturée.
3. `/paiements` : file « Factures à confirmer » (une facture), « pas encore payées », « payées » avec « Corriger » ouvert.
4. Pop-up « Factures à relancer » à la connexion (clair et sombre, téléphone).
5. PDF de relance (sans et avec page QR-facture).
6. Message rouge « Dépassement à examiner » avec bouton « Confirmer le dépassement » ; le même en gris « Confirmé le … par … » ; le même repassé en rouge « Aggravé depuis la confirmation ».
7. Page d'émission avec « Dépassement du bon de commande » (rouge, puis gris) et « Émission hors ordre chronologique ».
8. Première page : lignes « À traiter » « factures à confirmer » / « non payées depuis plus de 40 jours ».

## Décisions laissées ouvertes

1. « Plus de 40 jours » est lu strictement (le 41e jour) ; « plus de 6 mois » aussi (le jour anniversaire reste « à confirmer »). Un seul chiffre à changer (`RAPPEL_JOURS`, `PRESUME_MONTHS`).
2. **« Jours de retard »** : aucune échéance n'est stockée (les conditions de paiement sont un texte libre). Le PDF dit « jours écoulés depuis la facture », pas un retard par rapport à une échéance. Pour un vrai retard, il faut une durée de paiement (30 jours ?) à saisir dans les paramètres.
3. Affaire clôturée : ses jours « réalisés non facturés » sortent du total de la première page ; ses brouillons éventuels restent dans « À traiter ». Faut-il empêcher la clôture tant qu'il reste un brouillon ou un impayé ?
4. Factures historiques validées (émises hors Time Billing) : pas de suivi de paiement ni de relance (hors périmètre).
5. Montant dû = total imprimé moins les avoirs imputés en compensation ; un avoir « à rembourser » n'est pas déduit.
6. Quittance de « Réalisé > commandé » (orange) et des avertissements transitoires : non faite.
7. Une facture annulée par avoir total reste dans la liste des paiements (à marquer payée ou non) : à trancher.


## BILL-AP-FIXES2 (réponses du propriétaire, tâche #467)

1. **Règle 1 — présomption « plus de 6 mois = payée » : lancement seulement.** Elle n'existe que si la variable d'environnement `AFFAIRES_PAIEMENTS_LANCEMENT` (AAAA-MM-JJ) est posée et que nous sommes du jour du lancement à 14 jours après (`LANCEMENT_FENETRE_JOURS`). Elle porte alors sur les factures émises au plus tard le jour du lancement, datées de plus de 6 mois avant celui-ci, et se fait une seule fois (marqueur `paiements_migration_6_mois`). Sans variable, ou hors fenêtre : rien n'est présumé, une facture ancienne impayée reste « à confirmer » et relançable. **À faire au lancement : poser la variable le jour de l'allumage du drapeau.**
2. **Règle 2 — délai de paiement saisi, vrai retard.** Colonnes additives `projects.payment_days` (défaut du mandat) et `invoice_payments.payment_days` (facture, prioritaire), saisies sur « Paiements des factures » (« Enregistrer le délai », case « pour toute l'affaire »). Échéance = date de la facture + délai ; relance seulement le lendemain de l'échéance. **(Remplacé le 22/11 : sans délai saisi, 30 jours par défaut s'appliquent — voir la section « 30 jours par défaut » en fin de document.)** La lettre dit « le délai de paiement … est dépassé » et ne mentionne plus de nombre de jours de retard (fiche : délai et échéance). Le réglage du calendrier `cal_paiement_jours` n'est pas utilisé pour la relance (il reste celui des alertes du calendrier).
3. **Règle 7 — messages orange confirmables.** Le badge « Réalisé > commandé » (anneau de la première page et détail des mandats) a le même bouton « Confirmer », la même quittance (`realise_depasse:<mandat>`, valeur = jours au-delà du commandé), gris une fois confirmé, orange « Aggravé » si l'écart grandit. Les messages transitoires « Attention… » (bandeau d'une seule vue) ne sont pas confirmables : rien à confirmer une fois la page quittée.

## 30 jours par défaut (réponse du propriétaire du 22/11, BILL-AP-DELAI-30)

Question posée : « Une facture sans délai saisi : que faire ? » Réponse : **30 jours par défaut — les factures sans délai sont relancées après 30 jours**, délai modifiable facture par facture.
- **Règle** : délai effectif = délai de la facture, sinon délai du mandat, sinon **30 jours** (`DELAI_DEFAUT` dans `app/affaires_paiements.py`, défini à un seul endroit ; un délai vide, nul, hors 1–365 ou illisible compte comme « non saisi »).
- **Écran** « Paiements des factures » : chaque facture non payée dit d'où vient son délai (« 45 jours (facture) », « 45 jours (mandat) » ou « par défaut (30 jours) ») ; le champ « Enregistrer le délai » le modifie facture par facture (case « pour toute l'affaire » : pour le mandat) ; champ vide = retour au mandat, puis au défaut. Les textes « sans délai saisi : pas de relance » n'existent plus.
- **Conséquences** : échéance et jours de retard calculés avec le délai effectif (30e jour : pas encore en retard ; 31e : en retard) ; ligne « En retard » de « À traiter » et pop-up hebdomadaire concernent aussi les factures sans délai saisi ; la lettre PDF est servie dès l'échéance dépassée (elle dit « Délai de paiement : 30 jours » et l'échéance, jamais un nombre de jours de retard). Inchangés : factures payées ou présumées payées (jamais relancées), facture entièrement couverte par des notes de crédit (rien à réclamer), affaire clôturée (ses factures impayées restent suivies), présomption « plus de 6 mois » au lancement seulement, relance au plus une fois par semaine.
- **Facture à la fois « à confirmer » et en retard** : elle est annoncée sur les deux lignes de « À traiter » (« … pas marquée comme payée … aussi « à confirmer » : vérifiez d'abord que le client n'a pas déjà payé » / « … dont X ont déjà dépassé le délai : dites d'abord si le client a payé »), dans le pop-up (« à confirmer : a-t-elle déjà été payée ? ») et sur la page Paiements (« dites d'abord si elle a été payée » au lieu de « à relancer »).
- **Distinct** : le réglage du calendrier `cal_paiement_jours` (alertes « Échéance de paiement atteinte ») n'est pas lu par la relance ; il vaut 30 par défaut mais ne suit pas un délai saisi différent.
- Captures : `docs/captures-affaires-paiements/rc50/`. Rapport : `docs/rapports/BILL-AP-DELAI-30.md`.
