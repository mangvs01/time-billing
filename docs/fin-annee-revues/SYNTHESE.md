# Synthèse des deux revues indépendantes (opus, sonnet) — BFA-F8

Les deux relecteurs ont travaillé en lecture seule, avec le même brief, sans se voir. **Neuf constats sont communs aux deux** (double comptage des paiements pas rapprochés, encaissement classé en produit, bénéfice avant impôt différent avec une charge 8900, capital propre avec le compte 2850, acomptes comptés deux fois en trésorerie, récurrences limitées à l'année, saisies en GET, fichier temporaire au-delà de 500 Ko, sens trompeur de [S]) : ils sont tous corrigés ou traités ci-dessous. Chaque correction a un test dans `tests/test_fin_annee_revue.py` ; la suite complète est verte (voir `docs/FIN-ANNEE-F8.md`).
Réserve honnête : ni l'un ni l'autre ne remplace la fiduciaire ; les deux disent ne pas avoir pu juger l'exactitude fiscale ni la lecture d'un vrai relevé UBS. Aucun appel à ChatGPT n'a été fait dans cette mission (non demandé par la mission) : **seules ces deux familles d'avis ont eu lieu**.

## Retenu et corrigé

| Constat (opus / sonnet) | Correction |
|---|---|
| O-R1, S-R2 : paiement pas rapproché compté deux fois | Nouveau `paiements/suivi.py` : une facture ouverte dont un paiement **de même montant** (même ou postérieure date) est déjà dans le relevé n'est plus projetée comme encaissement ; alerte « N factures semblent déjà payées » ; alerte « N paiements reçus (X) pas rapprochés : double emploi possible » sur Grand livre, Trésorerie, Vue d'ensemble. Les paiements groupés ou partiels restent signalés, pas devinés. Les valeurs de référence des tests F4/F6/F7 qui contenaient ce double compte ont été corrigées (−1 500,00) |
| S-R1 : factures anciennes projetées comme encaissements futurs (bloquant) | Une facture dont l'**échéance précède le début du premier relevé** n'est plus projetée ; alerte « échue avant le premier relevé » (importer le relevé qui la couvre ou la saisir en soldes d'ouverture) |
| S-R3 : paiement partiellement rapproché | L'écriture est coupée : la part reliée aux débiteurs (1100), le reste au compte d'attente |
| O-R2, S-R4 : encaissement classé en produit | Classement manuel **refusé** (« un paiement de client va en Débiteurs ») ; le compte UBS 1020 est aussi refusé comme cible ; alerte si un tel classement existe déjà |
| O-R3 : annulation d'un rapprochement | Le classement « rapprochement » est supprimé dans la même transaction |
| O-R4, S-R5 : bénéfice avant impôt différent avec une charge 8900 | Bénéfice « avant tout impôt » calculé pareil partout (par colonne) ; texte de la note du bilan corrigé (dette 2300 = impôt estimé moins la charge déjà classée ; acomptes saisis à la main : hors bilan) |
| O-R5 : travaux en cours d'ouverture + coût 0 | Sans coût horaire, ils sont **gardés** tels quels (aucune perte fictive) + alerte |
| O-R6, S-R7 : capital propre | Seuls 2800, 2900, 2950, 2970, 2979 ; **inconnu** (« à calculer ») s'il n'y en a aucun (O-R12) |
| O-R7, S-R6, O-R19 : acomptes trésorerie | Solde estimé = reste à payer − acomptes à venir de l'exercice ; un solde estimé à 0 est compté 0 (plus « inconnu ») |
| O-R8, S-R8 : récurrences | Détection sur **tout l'historique**, projection sur l'exercice seulement |
| O-R9 : libellé avec caractère de contrôle | Remplacé par une espace dans l'export ; toute autre erreur d'export : message sans donnée |
| O-R10 : trésorerie « OK » sans l'impôt | Alerte « l'impôt estimé n'est pas dans cette prévision tant qu'aucune échéance n'est saisie » |
| O-R11 | Ligne « Compte UBS au 31.12 » dans Et si ? |
| O-R13 | Tout `/fin-annee*` répond 404 drapeau éteint, **quelle que soit la méthode** (405 et OPTIONS inclus) |
| O-R14, S-R13 | Commentaire corrigé ; en production `/tmp` est un tmpfs privé de 64 Mo (`docker-compose.prod.yml`) |
| O-R15, S-R9 | Page **« Vue d'ensemble »** (nouvelle, mêmes chiffres que Grand livre, Impôt, Trésorerie) ; accueil réécrit |
| O-R16, S-R18 | Note de lecture du bilan ; « Aujourd'hui » corrigé ; le menu garde l'exercice choisi ; jargon expliqué dans le guide |
| O-R17 | Libellé « Impôt estimé » dans l'export, impôt cité dans « Lisez-moi » |
| O-R18, S-R10 | Heures non facturées projetées pour l'exercice en cours seulement (alerte sinon) |
| O-R22, S-R17 | [S] n'est plus vert ; son infobulle et le bandeau disent « source citée, **non confirmé tant que la fiduciaire ne l'a pas relu** » |
| S-R12 | Chiffres non ASCII refusés (expression régulière `[0-9]`) |
| S-R20 | Seuil de TVA (100 000 CHF, fichier de données fiscales, statut « à vérifier ») surveillé : alerte dès 80 % ; URI SQLite échappée |
| plan § 5.7 (S-R20) | Sauvegarde JSON **propre à Fin d'année** (`/fin-annee/sauvegarde.json`) + restauration dans une base neuve : le JSON existant (`/backup`) ne contient pas `fin-annee.db` (test) |

## Écarté ou reporté, avec la raison

| Constat | Décision et pourquoi |
|---|---|
| O-R20, S-R15 : saisies de « Et si ? » en GET | **Corrigé en F9 (POST, plus aucune saisie dans l'adresse).** Avant : écarté : passer en POST + redirection casse le lien « Recalculer » et les captures ; Gunicorn n'a pas de journal d'accès. À vérifier avant la mise en production : les journaux de Caddy ne doivent pas conserver les adresses `/fin-annee/et-si?…` (procédure § 4). |
| S-R16 : montants des échéances fiscales dans le .ics connecté | **À décider par le propriétaire** (le fichier téléchargé est derrière la connexion, le flux public n'en contient pas). Non modifié. |
| O-R21 : supprimer un relevé qui en recoupe un autre | Écarté (comportement voulu : un relevé = ses mouvements) ; consigne dans le guide : réimporter le relevé recoupant ; l'alerte d'écart de banque le signale. |
| S-R11 : « Et si ? » après, solde d'impôt estimé | **Corrigé en F9** (test dédié). Avant : reporté (effet seulement si une échéance « solde » estimée est dans l'horizon) ; limite écrite dans `FIN-ANNEE-F8.md`. |
| S-R14 : IBAN = SHA-256 sans sel | Reconnu : l'empreinte est retrouvable par force brute ; l'IBAN est déjà sur les factures. Formulation à lire ainsi : « on ne conserve que l'empreinte et les 4 derniers caractères ; l'empreinte n'est pas un secret ». |
| S-R19 : acomptes détectés comptés par défaut | Écarté (défaut prudent : l'impôt à mettre de côté diminue) ; le guide dit de cliquer « Ne concerne pas cet exercice » pour le solde de l'an dernier. |
| S-R20 : montants Excel en `float` | Écarté : affichage seulement, centimes exacts à 2 décimales ; les calculs restent en entiers. |
| S-R20 : `BEGIN IMMEDIATE` à chaque consultation | Écarté (un seul utilisateur ; verrou très bref). |
| O-R9 (suite) : caractères de contrôle conservés à l'import | Écarté : le parseur camt.053 (XML) ne peut pas en produire ; seul un CSV tordu le pourrait, et l'export ne casse plus. |
| O-R4 (suite) : refuser 8900 pour un paiement bancaire | Écarté : un paiement d'impôt d'une autre nature (intérêts, solde d'une autre année) peut légitimement être en 8900 ; la page l'explique. |
| O-R18 (suite) : vue 2027 reprojette les factures ouvertes | Écarté : cohérent avec des débiteurs d'ouverture saisis ; documenté (guide). |
