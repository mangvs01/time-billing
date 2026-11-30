# Time Billing 9.2-rc53 — notes de version (30/11/2026)

**rc53 = rc52 (1652214, en production depuis le 28/11) + import des relevés UBS en CSV dans Fin d'année.**

## Ce qui change pour le propriétaire
- Fin d'année › Import : les exports **CSV de l'e-banking UBS** sont lus, y compris ceux où UBS laisse « Solde initial » et « Solde final » vides (avant : refusés « solde du préambule illisible »). Un relevé sans soldes est lu et marqué « non vérifiable ».
- Variantes UBS reconnues : nouvel e-banking (français, allemand, anglais, italien), ancien e-banking, exports « Mouvements », UTF-16 et Windows-1252 ; ordres groupés jamais comptés deux fois.
- Si un fichier n'est pas reconnu : écran « Associer les colonnes » (seuls les titres des colonnes sont montrés) ; plus aucun message qui renvoie au camt.053 comme seule issue.
- **Essayé sur les 10 vrais exports CSV UBS du propriétaire (prod-1, hors mission) : 10/10 lus.**
- PDF UBS : pas encore (les PDF UBS sont chiffrés et leurs polices ne sont pas encore lues par le lecteur intégré) ; un PDF est refusé proprement, jamais mal lu. Le propriétaire a ses CSV.
- Rien d'autre ne change (facturation, remise rc52, reste de Fin d'année). Aucun changement de schéma de la base de facturation ; `fin-annee.db` : mêmes tables.

## Mise en ligne — séquence (identique à rc52)
Étape 0 : `outils/preparer_release.py <sha> rc53 --conf-precedente /root/time-billing-deploy-20261014/prod-rc52.conf …` (suite complète verte). Étape 1 : sauvegarde (`20-backup.sh`). Étape 2 : `.env.rc53` = `cp -p .env` (FIN_ANNEE_ENABLED=1 et AFFAIRES_PAIEMENTS_ENABLED=1 conservés). Étape 3 : chaîne `10-preflight` → `30-rehearse` → `40-deploy` → `50-verify` avec `prod-rc53.conf` et `CONFIRM_PROD=OUI-AAAAMMJJ` (date UTC, sans tirets). Étape 4 : `/health` = 9.2-rc53, `50-verify` vert, Fin d'année toujours allumé.

## Retour arrière vers rc52
`procedure/90-rollback.sh` vers la copie figée `9.2-rc52-1652214` avec `prod-rc52.conf` : aucune restauration de base nécessaire (aucun changement de schéma) ; les relevés importés par rc53 restent dans `fin-annee.db` et sont lisibles par rc52.
