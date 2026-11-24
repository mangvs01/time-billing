# Fin d'année — lot F3 « Plan comptable et catégorisation »

Éteint par défaut, comme F0-F2 : tout n'existe que si `FIN_ANNEE_ENABLED` vaut `1` (drapeau éteint : `/fin-annee/comptes` et ses actions répondent 404, aucun fichier créé). Données de test **fictives**, aucune base de production, aucun réseau. Réponses du propriétaire prises en compte : société à Genève (1205), **non assujettie à la TVA** → les comptes de TVA existent dans le plan (structure conservée) mais sont marqués « non utilisé » : aucune règle ne les alimente et le classement à la main les refuse.

## 1. Ce que fait le lot
Nouvel écran **« Plan comptable »** (`/fin-annee/comptes`, 3e onglet sous Fin d'année) :
1. **Classer les mouvements** (bouton) : chaque mouvement UBS importé est rangé dans un compte. Règle sûre → classé ; encaissement entièrement relié à des factures (F2) → **1100 Débiteurs** (source « rapprochement ») ; sinon → file **« à valider »**.
2. **À valider** : propositions (« Accepter cette proposition » ou « Choisir un autre compte ») puis mouvements sans règle (« À examiner »). Un classement confirmé par l'humain est marqué `humain` et n'est plus jamais modifié par le moteur.
3. **Cas qui exigent l'humain** (plan § 2.5) : règles `a_confirmer` — salaires (5000), impôts/acomptes (2208), dividendes (2261), privé/compte courant/3e pilier (2850) : le moteur **propose seulement**. **Gros montant** : un débit de charge ≥ seuil (défaut 3 000 CHF, réglable à l'écran, à valider) est proposé, jamais classé seul (charge ou investissement ?).
4. **Apprentissage** : toute correction humaine produit une **règle proposée** (« Quand le paiement vient de X → compte Y, vous l'avez classé N fois »). Jamais créée seule ; « Toujours classer ainsi » l'enregistre (priorité 5, avant les règles de base) et reclasse les mouvements en attente ; « Non merci » la supprime pour de bon. Pas proposée si une règle sûre classait déjà ainsi ; pas proposée si les corrections se contredisent. Une règle apprise se désactive.
5. **Plan comptable** : liste (usage de chaque compte) + **import du plan de la fiduciaire (CSV) en deux temps** (BFA-PLAN-CSV, § 7) : on choisit le fichier, l'écran répond **« Voici ce que j'ai compris »** (format, colonnes, lignes écartées, numéros réécrits, comptes lus, reliés ou nouveaux) **sans rien enregistrer**, puis « Appliquer ce plan » ou « Annuler ». Colonnes « numéro » et « libellé » (FR/DE/EN), option « pme » (équivalent du plan de départ). Un compte relié reçoit le numéro/libellé fiduciaire (colonne « Fiduciaire », pour l'export F4) ; un numéro inconnu est ajouté. Tout ou rien, fichier non conservé (la confirmation reçoit une copie propre dans la page, relue entièrement avant d'écrire), réimport idempotent, « Retirer le plan de la fiduciaire » (refusé si un compte ajouté sert déjà).

## 2. Données (fichiers versionnés, `app/fin_annee/comptabilite/donnees/`)
- `plan-pme.json` : 62 comptes. **Source citée dans le fichier** : structure inspirée du plan comptable général PME suisse (Käfer, éd. Veb.ch/SKV) et des art. 959a/959b CO ; **statut `a_verifier`** : numéros écrits de mémoire, jamais confrontés à l'ouvrage → numérotation **indicative [S]**, à faire confirmer par la fiduciaire. Comptes d'impôt : 8900 (charge), 2208 (impôts directs à payer / acomptes), 2300 (impôts courus), 1176/2206 (impôt anticipé). Privé : 2850. TVA : 1170, 2200 (non utilisés).
- `regles-societe.json` : 17 règles pour une société de services (loyer, télécom, assurances, frais bancaires, intérêts, AVS/CCGC, LPP, fiduciaire, informatique + règles `a_confirmer`). Motifs usuels **sans aucun relevé réel vu** : à ajuster sur de vrais relevés. Les règles d'Akin (ménage) ne sont pas reprises.

## 3. Origine du moteur (copie)
`app/fin_annee/comptabilite/categorisation.py` : copie adaptée de `/root/akin-etape1-finances/infra/vault-mac/finances-ingest/akin_finances/categorisation.py`, dépôt Akin Finances **commit `1cae42d`**, sha256 de l'original `5da08c5a70fffb25…` (en-tête du fichier). Lisible, donc copié (pas réécrit). Adaptations : catégories = comptes du plan ; **IA locale supprimée** (aucune IA) ; champ `a_confirmer` ; seuil « grosse dépense » ; `forfait` retiré ; `proposer_regle` prend la contrepartie sinon le libellé. Écrits pour Time Billing : `plan.py`, `service.py`.

## 4. Base (migration additive v4, `fin-annee.db`)
`fin_compte`, `fin_regle` (règles apprises), `fin_regle_refus`, `fin_categorisation` (CHECK d'état cohérent ; supprimée avec son mouvement par cascade). `schema.rollback()` retire v4 puis v3… ; la base de facturation n'est **jamais ouverte** (test octet pour octet). Journal : codes et compteurs seulement (`plan_initialise`, `plan_importe` + SHA-256 du CSV, `categorisation_lancee`, `categorisation_validee`, `regle_acceptee`, `regle_refusee`…) ; test d'absence de libellés/noms/numéros de compte.

## 5. Tests
- `tests/test_fin_annee_comptes.py` : 65 tests (données du plan et des règles, TVA non alimentée, CSV et refus, chaque type de règle/sens/bornes/exceptions/priorité, confirmation obligatoire, gros montant, file, validation, apprentissage, plan fiduciaire, v4 aller-retour et depuis v3, journal, écran, drapeau éteint, accès, aucun réseau à la connexion). Le test statique « aucun réseau » de F0 couvre le nouveau paquet.
- `tests/test_empreinte_metier.py` : 2 tests ajoutés (PDF et tables métier identiques après tout le parcours F3 ; drapeau éteint = 404, rien créé).
- Suite complète via `outils/run_tests_isolated.py` en 5 lots + `test_import` : 376 + 275 + 201 + 209 + 247 + 32 = **1 340 tests, tous OK** (5 + 4 échecs attendus déjà déclarés dans le dépôt), chaque lot < 6 min. Les tests ne prouvent pas l'exactitude comptable ni fiscale.
- Captures 390/1280 px (lues) : `docs/captures-fin-annee-f3/` (script `outils/capture_fin_annee_f3.py`).

## 6. Limites et décisions à valider
1. Numérotation PME **indicative** (compte courant actionnaire 2850, acomptes 2208, honoraires 3400…) : à confirmer ; le plan de la fiduciaire la remplace dans l'export.
2. Seuil « gros montant » 3 000 CHF, priorité 5 des règles apprises, proposition dès **une** correction : valeurs par défaut.
3. Règles de base écrites sans vrai relevé UBS ; « Zurich », « avocat »… peuvent mal tomber : elles ne font que classer des paiements sortants et sont corrigeables.
4. Le classement n'est lancé que par le bouton (comme F2) ; le grand livre (F4) lira ces classements.
5. Import fiduciaire : le plan de la fiduciaire n'écrase pas les libellés PME, il s'y ajoute (libellé/numéro fiduciaires).

## 7. Import du plan de la fiduciaire : variantes d'export réelles (BFA-PLAN-CSV)
**Limite de la source.** Aucun fichier réel n'a été vu et aucun accès réseau n'était permis : les variantes ci-dessous viennent de ce que la documentation publique des éditeurs laisse attendre (aide en ligne et manuels d'export du plan comptable : *Banana Comptabilité* « tableau des comptes » ; *Abacus* export de la comptabilité financière ; *bexio* export du plan comptable ; *Sage 50* export du plan comptable ; *Excel* « Enregistrer sous CSV / Texte Unicode »), reprises de mémoire et **non reconfrontées** à ces pages pendant ce lot. Les intitulés exacts de colonnes peuvent différer d'une version ou d'une langue à l'autre : c'est pourquoi la lecture est large et **l'aperçu montre toujours ce qui a été compris**. À confirmer sur un vrai export de la fiduciaire. Les fichiers de test sont **fictifs** (`tests/fixtures/plan_fictifs/`, 35 fichiers, générés par `outils/generer_plans_fictifs.py`).

| Variante | Ce que le lecteur fait |
|---|---|
| Séparateur `;` `,` tabulation, indication Excel `sep=;` | Le séparateur est celui qui donne un tableau régulier ; des titres à une colonne au-dessus ne gênent pas |
| Encodage UTF-8, UTF-8 avec BOM, **UTF-16** (« Texte Unicode » d'Excel), Windows-1252 | Détecté et affiché ; autre chose → refus. Libellés qui ressemblent à du « Ã© » → avertissement dans l'aperçu |
| Fins de ligne CRLF, LF, CR seul ; libellés entre guillemets sur plusieurs lignes ; virgules dans un libellé guillemeté | Lus normalement |
| Titres FR/DE/EN : « N° compte », « Konto-Nr », « Kto-Nr », « Account number »… / « Désignation », « Kontobezeichnung », « Beschreibung », « Description »… | Comparés sans accent, casse ni ponctuation ; un titre précis l'emporte sur un titre générique (« Compte », « Name ») ; deux colonnes de même niveau → refus (« colonne ambiguë ») |
| Lignes avant le tableau (titre, société, date), pied de page, totaux, lignes vides, titres répétés à chaque page | Écartées et comptées dans l'aperçu |
| Colonnes en plus (classe, type, TVA, groupe, devise, solde…) | Ignorées (la TVA n'est pas alimentée) ; une colonne « type » (« Groupe », « Titre », « Gruppe »…) sert à repérer les lignes de groupe |
| Banana : colonne « Groupe » remplie et « Compte » vide | Ligne de groupe écartée |
| Plan à numéros de 4 chiffres ou plus avec groupes à 1-3 chiffres (« 1 », « 10 », « 100 ») | Groupes écartés ; si tous les numéros ont 3 chiffres ou moins, ce sont des comptes |
| Numéros « 1 020 » (espaces, insécables, fines), « 1'020 », « 1.020 », « 1020.00 », « 1020,0 », `="1020"`, `'1020`, « 6000.1 » (sous-compte) | Normalisés en « 1020 » / « 6000.1 » ; les réécritures sont listées |
| Sans ligne de titres | Accepté seulement si presque toutes les lignes sont « numéro ; libellé » ; signalé |

**Refus clairs** (texte français, détail : numéro de ligne, titres trouvés, jamais écrit au journal) : classeur Excel .xlsx/.xls, PDF, JSON, XML/HTML (« ouvrez-le dans Excel et enregistrez en CSV UTF-8 ») ; relevé bancaire ou autre tableau sans colonne numéro/libellé (les titres trouvés sont cités) ; texte libre sans séparateur ; numéro invalide (ligne citée, jamais écarté en silence) ; numéro en double (deux lignes citées) ; libellé vide ; guillemets mal fermés ; équivalent PME inconnu. Un fichier douteux n'écrit rien.

**Limites connues.** « CSV (Macintosh) » d'Excel (MacRoman) est lu comme Windows-1252 : les accents seraient faux (l'aperçu le montre) → refaire l'export en CSV UTF-8. Un point suivi de 3 chiffres derrière 1 à 2 chiffres (« 1.020 ») est lu comme séparateur de milliers ; derrière 3 chiffres ou plus (« 100.200 ») comme sous-compte. Le lecteur n'ouvre pas les .xlsx directement. Pas de lecture de la nature (actif/passif…) depuis le fichier : elle vient de la classe (1er chiffre) comme avant.

**Tests** : `tests/test_fin_annee_plan_csv.py` (35 tests : chaque fichier fictif lu et décrit, mêmes 13 comptes quel que soit le logiciel, groupes écartés, colonnes en plus, numéros, refus un à un avec message, aperçu sans écriture, aperçu = import, journal sans contenu, écran en deux temps, confirmation altérée, nom de fichier hostile, 2 900 lignes < 3 s) ; `tests/test_fin_annee_comptes.py` adapté (écran en deux temps). Captures 390/1280 px lues : `docs/captures-fin-annee-plan-csv/` (`outils/capture_fin_annee_plan_csv.py`).
