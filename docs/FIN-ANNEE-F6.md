# Fin d'année — lot F6 « Trésorerie et calendrier »

Éteint par défaut, comme F0-F5 : tout n'existe que si `FIN_ANNEE_ENABLED` vaut `1`. Drapeau éteint : `/fin-annee/tresorerie` et ses actions répondent 404 (même hors connexion), aucun fichier créé, et le calendrier existant ne lit rien de Fin d'année. Données de test **fictives**, aucune base de production, aucun réseau. Société à Genève, **non assujettie à la TVA : aucun calcul ni échéance de TVA dans ce lot**.

## 1. Page « Trésorerie » (`/fin-annee/tresorerie`, sixième onglet)
Tout est recalculé à chaque ouverture ; seuls les **réglages** et les **échéances fiscales saisies** sont stockés.
- **Départ** : solde de clôture du dernier relevé UBS importé (**Réel**). Sans relevé (ou sans solde de clôture) : « rien n'est prévu », jamais un solde à zéro inventé.
- **Horizon** 3 à 6 mois (liens ou réglage) : jusqu'à la fin du mois situé N mois après le mois en cours (au 18.11, 3 mois → 28.02).
- **Scénario normal** : factures émises pas encore payées (reste dû après rapprochements, encaissées à l'échéance réglée dans le calendrier, au plus tôt le lendemain du relevé) ; carnet de commandes (solde des bons de commande, facturé en fin de mois, encaissé après le délai, HT) ; charges récurrentes repérées dans les relevés classés (**paiements seulement**, les encaissements réguliers sont déjà dans factures et carnet) ; échéances saisies dans le grand livre (F4) ; échéances fiscales saisies.
- **Scénario prudent** (trois réglages saisis, valeurs par défaut 30 jours / 50 % / 10 %) : encaissements retardés, seule une part du carnet comptée, paiements récurrents majorés ; les impôts ne sont jamais modifiés.
- **Marge de sécurité** = N mois (défaut 3) × charges fixes mensuelles (récurrences non ignorées + échéances F4 en paiement, ramenées au mois).
- **Point bas** : plus petit solde jour après jour (les paiements d'un jour passent avant les encaissements du même jour), avec sa date ; verdict « sous zéro » / « sous la marge » / OK pour chaque scénario, en français simple.
- Courbe SVG (sans script ni texte dans le dessin), tableau mois par mois avec badge **Réel** / **Prévu** sur chaque ligne, liste de ce qui est compté (et de ce qui ne l'est pas), détail de chaque mouvement prévu.

## 2. Échéances fiscales et 3e pilier
Saisies par le propriétaire (acompte, solde d'un exercice, dépôt de la déclaration, versement 3e pilier A) : **aucune date fiscale n'est inventée par le programme** (le calendrier des acomptes genevois restait « à confirmer » en F5). Montant vide pour un solde = estimé d'après la page Impôt (F5, « estimé »). « Payé depuis » : compte UBS de la société (compté dans la prévision ; défaut pour acompte et solde) ou autre compte (défaut pour le 3e pilier, non compté). Une échéance dont la date est avant le dernier relevé, après l'horizon, sans montant connu ou sans incidence sur le compte est dite à l'écran.

## 3. Intégration au calendrier existant
`calendar_service.agenda(..., extra=())` reçoit des événements supplémentaires (paramètre vide par défaut : rien ne change sans eux). `app.py` (`cal_fin_annee`) les fournit pour `/calendrier` (mois et « prochains 30 jours») et `/calendrier.ics` connecté ; `tresorerie/calendrier.py` lit la base séparée en **lecture seule** (`mode=ro`, jamais créée), ne lève jamais (base absente/ancienne/illisible → aucun événement), et rend `[]` drapeau éteint. Ils **ne sont jamais** dans le flux d'abonnement public. Le 3e pilier garde son échéance légale du 31.12 déjà présente ; ici s'ajoute le versement **prévu** saisi.

## 4. Base et journal
Migration additive **v7** (`schema.rollback()` la retire en premier) : `fin_tresor_echeance` (CHECK : déclaration sans montant ni compte, acompte/3a avec montant). Réglages dans `fin_reglage` (existant). Journal : codes et compteurs seulement (`tresorerie_ouverte`, `tresorerie_reglage`, `echeance_fiscale_ajoutee/supprimee`).

## 5. Tests
- `tests/test_fin_annee_tresorerie.py` : **58 tests** — calcul pur (courbe écrite à la main, ordre sorties/entrées, prudent, niveaux aux limites, point bas négatif, fins de mois, bissextile), réglages et échéances (validation, CHECK du schéma, migration depuis v6, rollback), scénario complet fictif (valeurs à la main en tête du fichier : normal 63 607,34 ; prudent 59 322,34 ; point bas prudent 38 559,00 ; marge 450,00), charges récurrentes + réel passé, encaissements réguliers non répétés, échéances comptées ou non, solde estimé F5 (3 020,72), calendrier (événements, lecture seule, base absente/illisible, page identique sans échéance, drapeau éteint, panne du module, iCal connecté oui / public non, aucune TVA), écran (404 drapeau éteint, garde, états, réglages, refus, horizon, journal sans donnée), statique (aucun réseau, calcul pur).
- `tests/test_empreinte_metier.py` : +2 (PDF et tables métier identiques après le parcours Trésorerie + calendrier ; drapeau éteint).
- Existants adaptés : version du schéma 6 → 7, liste des tables, gabarit dans le test statique.
- Suite complète en 4 lots (`outils/run_tests_isolated.py`, chacun < 6 min) : 636 + 347 + 274 + 312 = **1 569 tests, tous OK** (9 échecs attendus déclarés). Tests calendrier existants verts.
- Captures 390/1280 px (lues) : `docs/captures-fin-annee-f6/` (script `outils/capture_fin_annee_f6.py`).

## 6. Limites et décisions à valider
1. Dates fiscales saisies à la main, aucune valeur par défaut (choix de prudence) ; faut-il proposer des dates types une fois relues par la fiduciaire ?
2. Valeurs prudentes par défaut (30 j / 50 % / 10 %) et marge de 3 mois : à valider.
3. Seuls les paiements récurrents sont répétés ; salaires hors relevés classés, TVA, autres comptes non vus.
4. **Réglage existant du calendrier « Périodicité des décomptes TVA »** : sa valeur par défaut est « semestriel » ; la société n'étant pas assujettie, régler « Non assujetti » dans /calendrier pour supprimer ces échéances (non modifié ici).
5. Le tableau de bord (encart 30 jours) n'inclut pas encore ces échéances ; seul `/calendrier` et son iCal connecté.
6. La prévision ne remplace pas un budget : jamais confrontée à un vrai relevé (F8).
