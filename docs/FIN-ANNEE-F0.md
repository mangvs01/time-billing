# Fin d'année — lot F0 (fondations)

Éteint par défaut. Rien ne change pour l'utilisateur tant que `FIN_ANNEE_ENABLED` n'est pas défini à `1`, `true`, `oui` ou `yes` (lu à chaque appel, comme `QR_BILL_ENABLED`).

- **Drapeau éteint** : la route `/fin-annee` répond 404 (même hors connexion), aucun lien dans le menu, aucun fichier créé ; l'application est octet pour octet celle de rc46 (pages, PDF, contrôles : `tests/test_empreinte_metier.py`, classe `EmpreinteFinAnnee`).
- **Drapeau allumé** : un onglet « Fin d'année » (page vide) derrière la connexion existante (`login_required`, il n'y a qu'un seul niveau de droits : ceux de l'administration actuelle). Base **séparée** `fin-annee.db` à côté de la base de facturation (ou `FIN_ANNEE_DB_PATH`), droits `0600` (umask 077 de l'application), tables `fin_meta` et `fin_journal`. La base de facturation n'est ni ouverte ni modifiée par le module.
- **Journal** (`fin_journal`) : code d'action, compteur entier, empreinte SHA-256, horodatage. Aucune colonne pour du texte libre ; les contrôles du schéma et du code refusent tout autre contenu ; ni la table `audit` ni les journaux du serveur ne reçoivent rien du module.
- **Aucun réseau** : test statique (`tests.test_fin_annee.AucunReseau`) sur `app/fin_annee/*.py` et son gabarit.

## Retour arrière
1. Le plus simple : retirer `FIN_ANNEE_ENABLED` et redémarrer — l'onglet disparaît, `fin-annee.db` reste inutilisé.
2. Supprimer les objets `fin_*` en gardant le fichier : `python3 -c "from app.fin_annee import schema; schema.rollback('/data/fin-annee.db')"`.
3. Supprimer le fichier `fin-annee.db` (aucune autre base n'en dépend).

## À savoir pour la suite (hors lot F0)
`fin-annee.db` doit être exclu des clones isolés de recette ; la décision de sauvegarde distante reste à prendre (plan § 5, question Q3). Les scripts de sauvegarde et de déploiement n'ont pas été touchés.
