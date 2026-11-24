# Fin d'année — lot F7 « Simulateur et optimisations » (« Et si ? »)

Éteint par défaut, comme F0-F6 : tout n'existe que si `FIN_ANNEE_ENABLED` vaut `1`. Drapeau éteint : `/fin-annee/et-si` et ses actions répondent 404 (même hors connexion), aucun fichier créé. Données de test **fictives**, aucune base de production, aucun réseau. Société à Genève, **non assujettie à la TVA : aucune TVA dans ce lot**.

**Chaque résultat est marqué « Estimation » et porte la phrase « Estimation — à confirmer par votre fiduciaire. Ce n'est pas un conseil fiscal. »**

## 1. Ce que fait le lot
Septième onglet **« Et si ? »** (`/fin-annee/et-si?annee=AAAA` ; depuis F9 les saisies partent en POST, jamais dans l'adresse). La page affiche la situation de départ (bénéfice avant impôt du grand livre F4, impôt F5, compte UBS et point bas F6), la liste **« Ce qui manque pour chiffrer plus juste »** (avec liens vers la page où saisir), puis cinq fiches (formulaire GET, rien n'est écrit pour calculer) :
1. **Rachat dans la caisse de pension** : cas général = déduction **personnelle** (effet privé = montant × taux marginal saisi, société inchangée) ; cas particulier « la société finance » présenté **à part** (bénéfice, impôt F5 et compte recalculés), jamais additionné ; plafond = lacune saisie ; blocage des retraits (durée du fichier de données).
2. **3e pilier A** : déduction personnelle, plafond saisi ou du fichier (petit 3a si affilié ; sinon part du revenu net saisi, bornée), société inchangée.
3. **Salaire ou dividende** : deux variantes côte à côte (salaire : charge de la société ; dividende : après impôt, impôt anticipé en information) avec net privé ; **aucune comparaison chiffrée sans** cotisations, taux marginal et quote-part saisis (« aucune meilleure option » sinon). Avertissements requalification / assemblée générale.
4. **Achat avant le 31.12** : amortissement de l'exercice (taux du fichier ou saisi, au prorata des mois), pas le prix entier ; bénéfice, impôt et compte recalculés ; phrase « vous dépensez X pour économiser environ Y ».
5. **Report de facture** : choisie parmi les encaissements attendus par la trésorerie ; bénéfice et impôt **inchangés**, seul le compte bouge ; refus d'une date avant le dernier relevé ; jamais d'antidatage.
Une valeur absente n'est jamais remplacée par zéro : la ligne reste « à calculer ». Une saisie invalide : « Calcul refusé », aucun résultat.

## 2. Architecture
- `app/fin_annee/simulateur/fiches.py` : **calcul pur** (aucun fichier, base, date du jour, réseau), contexte injecté.
- `simulateur/service.py` : contexte en **lecture seule** (`gl.construire`, `imp.estimation(avant + delta)`, `tres.construire`), validation des saisies, liste des données manquantes, scénarios gardés.
- `tresorerie/service.py` : `construire` renvoie aussi `flux` ; nouvelle fonction pure `avec_flux` (prévision recalculée avec des mouvements ajoutés, catégorie « scenario » ni majorée ni retardée dans le prudent). Seule modification de F6 ; aucun changement de résultat.
- **Aucune constante fiscale dans le code** (test statique) : `simulateur/donnees/donnees-simulateur.json` (plafonds 3a petit/grand + pourcentage, blocage LPP, impôt anticipé, taux d'amortissement informatique/mobilier/véhicules), lu par le lecteur de F5 : source citée + statut. **Tout est « à vérifier »** (valeurs de mémoire, année de référence 2025, jamais confrontées à Fedlex). Les valeurs saisies passent avant.
- Migration additive **v8** : table `fin_scenario` (fiche, exercice, nom, saisies en texte court ; **jamais un résultat**) ; `schema.rollback()` la retire en premier. 30 scénarios au plus. Journal : codes `simulation_ouverte`, `scenario_enregistre`, `scenario_supprime`, sans donnée.

## 3. Tests
- `tests/test_fin_annee_simulateur.py` : **50 tests** — chaque fiche en calcul pur (valeurs à la main) et sur le scénario fictif complet F4-F6 (rachat société : impôt 4 220,72 → 887,39, compte 63 607,34 → 43 607,34, point bas prudent 18 559,00 ; achat : amortissement 100,00, impôt 4 204,06 ; salaire/dividende : net 5 721,74 / 6 583,34 ; report : bénéfice et impôt inchangés, compte −2 816,67), données manquantes, saisies invalides, **aucun effet sur les données réelles** (empreinte de toutes les tables fin_* hors journal/scénarios et de la base de facturation, chiffres des pages Impôt/Trésorerie identiques), scénarios gardés, journal, drapeau éteint = 404, garde d'accès, aucun réseau (socket refusé), statique (aucune constante fiscale, calcul pur, écritures limitées à `fin_scenario`), schéma v7→v8 et retour arrière.
- `tests/test_empreinte_metier.py` : +2 (PDF et tables métier identiques après les cinq fiches et un scénario gardé ; drapeau éteint).
- Existants adaptés : version du schéma 7 → 8, liste des tables, gabarit dans le test statique, migration F6.
- Suite complète en 4 lots : 638 + 449 + 267 + 267 = **1 621 tests OK** (9 échecs attendus déclarés). Le lot 1 (638 tests) a pris 9 min 52 s : le scinder en deux au prochain lot ; un échec (migration F6 codée « version 7 ») a été corrigé puis le fichier rejoué OK.
- Captures 390/1280 px (lues) : `docs/captures-fin-annee-f7/` (script `outils/capture_fin_annee_f7.py`).

## 4. Limites et décisions à valider
1. Valeurs du fichier (plafonds 3a, 36 288 / 7 258, blocage 3 ans, impôt anticipé 35 %, amortissements 40/25/40 %) écrites de mémoire : à faire relire ; sinon les saisir dans chaque fiche.
2. Amortissement de l'achat au prorata des mois dans l'exercice (dégressif) : méthode à confirmer par la fiduciaire.
3. Salaire/dividende : un seul taux marginal privé, pas de prévoyance ni de droits aux rentes ; le dividende est calculé comme « montant − impôt de société économisé par le salaire ».
4. Fiches 6-8 du plan § 4 (amortissements admis, report de pertes, frais oubliés) non faites : elles relèvent de la page Impôt (corrections saisies) ; « frais oubliés » (détection de catégories vides) non implémentée.
5. Le report de facture ne couvre que les encaissements déjà dans la prévision (factures émises, carnet de commandes) ; pas d'effet TVA (non assujettie).
6. Pas de classement des idées entre elles (volontaire, plan § 4.2). Audit externe (ChatGPT + trois sous-agents) non lancé dans cette mission.
