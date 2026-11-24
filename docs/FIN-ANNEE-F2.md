# Fin d'année — lot F2 « Paiements et factures » (rapprochement)

Éteint par défaut, comme F0 et F1 : tout ce qui suit n'existe que si `FIN_ANNEE_ENABLED` vaut `1`. Tous les jeux de test sont **fictifs** (société, clients, montants, références inventés). Aucune base de production, aucun réseau. **Aucun relevé UBS réel n'a encore été vu** : le rapprochement a été éprouvé sur des relevés fictifs ; la lecture du vrai camt.053 UBS (libellé, contrepartie, référence) reste « à confirmer sur un vrai relevé ».

## 1. Ce que le lot fait

Un second écran sous *Fin d'année* : **« Paiements et factures »** (`/fin-annee/paiements`, lien dans un petit sous-menu avec « Relevés UBS »).

1. **Chiffres du haut** : encaissé / facturé (après avoirs), reste à encaisser, en retard, paiements non rapprochés.
2. **Paiements à rapprocher** : chaque encaissement UBS pas encore relié à une facture, avec soit « Sûr » (rapprochement automatique possible), soit « À vérifier » + proposition(s) à confirmer d'un clic, soit rien de clair ; dans tous les cas un choix **à la main** (facture + montant, vide = le maximum possible).
3. **Débiteurs ouverts** : factures non soldées, échéance (date de facture + délai de paiement du calendrier, 30 j par défaut), jours de retard.
4. **Factures émises : encaissées ou non** : situation (payée, payée en partie, à payer, en retard, annulée par avoir), **retard réel** (une facture payée 2 jours après son échéance l'indique), délai réel de paiement, délai moyen constaté par client.
5. **Rapprochements enregistrés** avec leur raison (« référence de paiement », « numéro de facture dans le message », « à la main »…), automatique ou confirmé à la main, et un bouton **Annuler**.

Le bouton **« Rapprocher automatiquement (N) »** ne pose que les rapprochements sûrs. Rien n'est posé sans clic (l'ouverture de l'écran n'écrit que le journal « écran ouvert »). Les mouvements sortants (frais, remboursements d'avoirs) ne sont pas rapprochés.

## 2. Les règles (plan § 2.4), dans l'ordre

| # | Critère | Résultat |
|---|---|---|
| 1 | **Référence de paiement** du mouvement = référence calculée *dans le sens facture → référence* (QRR 27 chiffres **et** SCOR « RF… », avec les fonctions du bulletin QR, BQR9) | montant = solde dû : **sûr** ; montant différent : proposition (partiel, excédent) ; deux numéros pour une même référence : « à vérifier » |
| 2 | **Numéro de facture** lu dans le message (mot entier : « 2026-3 » n'est pas dans « 2026-31 » ; zéros de tête ignorés) | montant = solde dû : **sûr** ; montant différent, facture déjà soldée, plusieurs numéros : proposition / « à vérifier » |
| 3 | **Montant exact + contrepartie ressemblant au client + date** entre la date de facture et (délai + 60 j) | **proposition seulement** ; plusieurs factures possibles : « à vérifier » |
| 4 | **Partiel, groupé** (un virement pour 2-3 factures du même client, ou numéros cités), **écart faible** (< 10 CHF : « frais bancaires possibles ? ») | proposition avec le **reste ouvert** ; **jamais d'arrondi** |
| 5 | rien de clair | à la main |

- Le premier critère qui désigne une facture gagne. Une **paire annulée** n'est plus jamais reproposée ni posée automatiquement (la personne peut la refaire à la main). Une paire déjà liée n'est pas reproposée pour le reste du paiement.
- La **contrepartie** doit être presque identique au nom du client (« Autre Client Fictif Sàrl » n'est pas « Client Fictif SA ») ; un **libellé** libre peut contenir le nom parmi d'autres mots.
- Les rapprochements sûrs sont posés l'un après l'autre : un solde déjà couvert n'est plus disponible (deux paiements de même référence : le second devient « facture déjà soldée »).
- **Idempotent** : rejouer le bouton ne crée rien de plus.

## 3. Données

- Table `fin_rapprochement` dans `fin-annee.db` (**migration additive v3**, jamais dans la base de facturation) : un paiement (ou une part), une facture (identifiant + numéro relus), un montant en centimes, la méthode, `auto`/`humain`, statut `actif`/`annule`. Un déclencheur interdit toute modification hors `actif → annule` ; un seul lien actif par paire paiement/facture ; **supprimer un relevé supprime ses rapprochements** (cascade). Retour arrière : `schema.rollback()` retire la table (avant celles de F1 et F0).
- **La facturation n'est que LUE** : `app/fin_annee/paiements/facturation.py`, seul fichier qui l'ouvre, en `mode=ro` + `PRAGMA query_only` ; les montants viennent des mêmes fonctions que le PDF (`invoice_amounts`, avoirs émis non annulés et compensations imputées déduits). Seules les factures **émises et numérotées** comptent (un brouillon n'est pas une créance). L'état « payée » n'existe que dans cet écran.
- Journal : codes et compteurs seulement (`rapprochement_auto`, `_confirme`, `_manuel`, `_annule`) ; aucun libellé, montant, nom ni numéro.

## 4. Pictogramme du menu

L'entrée « Fin d'année » affichait un carré blanc (aucune icône définie). Elle a maintenant une **pile de pièces** au même trait que les autres. La règle CSS n'est émise que **drapeau allumé** (bloc `finAnneeCss` dans `_sidebar.html`) : drapeau éteint, les pages restent octet pour octet celles de rc46. Sur téléphone, comme « Calendrier », l'entrée reste dans « Plus » (la barre du bas garde ses 5 entrées). **`golden_layout.json` n'a pas changé** : son empreinte ne couvre que les constantes de mise en page du PDF (`pdf_layout.py`), pas la CSS de l'écran ; le test d'empreinte confirme qu'elle est identique.

## 5. Limites et choix à valider

- **Fenêtre de la règle 3** (date de facture → délai + 60 jours), **seuil « frais » de 10 CHF**, **groupes de 3 factures au plus** : valeurs par défaut du code (`regles.py`), à confirmer à l'usage.
- **Avoirs remboursés** : un client qui a payé la facture entière puis reçoit un avoir remboursé apparaît comme « paiement supérieur au solde » (à vérifier) ; le virement sortant du remboursement n'est pas rapproché.
- **Factures historiques** (importées d'un ancien tableau, sans numéro de l'application) : non reprises.
- **Un virement non encore importé** (relevé qui s'arrête avant) laisse la facture « ouverte » : l'écran affiche la date du dernier relevé et le dit.
- Tant que la QR-facture est éteinte en production, les clients ne paient pas avec la référence : ce sont les règles 2-4 (numéro, montant, nom) qui serviront.
- Le rapprochement n'a jamais vu de vrai relevé UBS (voir F1 § 7).

## 6. Tests et captures

`tests/test_fin_annee_rapprochement.py` (54 tests : chaque règle, ambiguïtés, partiel, groupé, annulation, idempotence, cascade, migration, journal sans donnée, lecture seule **octet pour octet**, écran, aucun réseau) ; `tests/test_empreinte_metier.py` (menu drapeau éteint/allumé, factures, PDF et tables métier identiques après import + rapprochement + annulation). Captures fictives à 390 et 1280 px : `docs/captures-fin-annee-f2/` (script `outils/capture_fin_annee_f2.py`).
