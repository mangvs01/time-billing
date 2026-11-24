# Recette de bout en bout — module « Fin d'année » (BFA-F8, rejouée le 20/11/2026 par BFA-RECETTE2)

Recette sur une **copie FICTIVE d'une année entière** : société « Société Test SA », quatre clients inventés, base de facturation et relevé bancaire fabriqués dans un dossier temporaire. **Aucune donnée réelle, aucune base de production, aucun réseau.** Date du jour figée au 18/11/2026. Rejouable : `/root/venvs/rc25-test-venv/bin/python -I outils/recette_fin_annee.py [dossier_de_captures]` (45 s ; code de sortie 0 = tout est à l'écart zéro) ; automatisée dans la suite : `tests/test_fin_annee_recette.py` (11 tests, parcours F8) et `tests/test_fin_annee_recette2.py` (7 tests, nouveautés et import CSV). **Depuis le 20/11/2026 le même script rejoue aussi tout ce qui a été ajouté après F8** : voir § 3 bis.

## 1. Le jeu de données (`tests/recette_fin_annee.py`)
- **Facturation** : 4 mandats, **20 factures émises** de janvier à octobre (72 500,00 CHF), 1 avoir de 500,00, 1 brouillon (jamais compté), un bon de commande (carnet : 72 jours commandés pour le mandat Alpha), 496 h saisies pour Alpha et 160 h pour Gamma (5 jours non facturés).
- **Relevé UBS** : **un fichier camt.053 de dix relevés mensuels chaînés** (janvier à octobre), **85 mouvements**, solde d'ouverture 41 250,00, clôture 49 999,40. Contient : charges mensuelles (loyer, télécom, assurance, cotisations sociales, salaire, frais de compte), trois cotisations LPP et trois honoraires de fiduciaire trimestriels, une licence informatique de 3 400 (gros montant), un acompte d'impôt de 2 000, des intérêts, un remboursement sans piste ; et les **paiements des clients** : par numéro de facture, par référence QR, sans numéro (nom + montant seulement), **partiel** (3 000 sur 3 900), **groupé** (deux factures dans un virement), net d'un avoir.
- **Vérité calculée à part** : chaque paiement connaît la facture qu'il règle réellement, chaque mouvement son vrai compte ; la projection (carnet, travaux en cours, charges qui reviennent, encaissements, impôt avec des fractions exactes) est recalculée par de simples additions, **jamais avec les fonctions de l'application**.

## 2. Le parcours joué (par les écrans de l'application)
1. IBAN du compte, **import** du fichier (cohérent au centime) ; **réimport** du même fichier → « déjà importé », rien ajouté.
2. **Rapprochement** : automatique (cas sûrs), puis chaque proposition confirmée d'un clic.
3. **Classement** : règles sûres ; puis le propriétaire tranche les 13 mouvements « à valider » (10 salaires, l'acompte d'impôt, la licence, le remboursement).
4. **Grand livre** : bilan d'ouverture (banque 41 250 = capital 20 000 + report 21 250), coût horaire 90 CHF.
5. **Impôt** : taux fictifs (Genève 11,5 % après impôt, capital 0,5 ‰), IFD d'après le fichier de données.
6. **Trésorerie** : un acompte de 2 000 saisi au 15.12.
7. **Et si ?** : rachat de caisse de pension (cas personnel) et report de facture.

## 3. Résultats : l'application contre la vérité calculée à part

| Chiffre | Vérité à part | Application | Écart |
|---|---:|---:|---:|
| Mouvements lus (1 fichier, 10 relevés) | 85 | 85 | **0** |
| Solde de clôture au 31.10 | 49 999,40 | 49 999,40 | **0** |
| Factures ouvertes au 31.10 (débiteurs) | 12 500,00 | 12 500,00 | **0** |
| Produits réels (factures − avoir) | 72 000,00 | 72 000,00 | **0** |
| Charges réelles | 48 750,60 | 48 750,60 | **0** |
| Carnet de commandes (prévu) | 7 800,00 | 7 800,00 | **0** |
| Travaux en cours au coût (prévu) | 3 600,00 | 3 600,00 | **0** |
| **Bénéfice avant impôt au 31.12** | 24 581,40 | 24 581,40 | **0** |
| Impôt fédéral direct | 1 739,72 | 1 739,72 | **0** |
| Impôt Genève sur le bénéfice | 2 353,74 | 2 353,74 | **0** |
| Impôt sur le capital | 20,63 | 20,63 | **0** |
| **Impôt estimé total** | 4 114,09 | 4 114,09 | **0** |
| Acomptes versés | 2 000,00 | 2 000,00 | **0** |
| **Reste à payer (réserve d'impôt)** | 2 114,09 | 2 114,09 | **0** |
| Marge de sécurité (3 mois de charges fixes) | 14 052,00 | 14 052,00 | **0** |
| Compte UBS au 31.12, scénario normal | 54 331,40 | 54 331,40 | **0** |

Contrôles : partie double OK, bilan actif = passif OK, compte UBS du grand livre = solde du dernier relevé OK ; **aucun rapprochement ne s'écarte de la vérité** (16 posés : 10 automatiques sûrs, 5 propositions confirmées dont un groupé qui a posé 2 liens) ; les factures restées ouvertes sont exactement les 5 attendues (dont une partielle et une en retard) ; la facturation (projets, heures, factures, avoirs, historiques) est **identique octet pour octet** avant et après le parcours. Alertes finales : une seule — « chiffre d'affaires projeté 83 400 CHF, proche du seuil de 100 000 CHF » (attendu : 83,4 % du seuil). Report de facture : bénéfice inchangé ; rachat « personnel » : société inchangée. Point bas du scénario prudent : 41 289,80 (28.02.2027).

**Ce que la recette a montré, honnêtement.** Les 16 chiffres comparés étaient justes du premier coup (la seule divergence du premier essai venait d'une erreur de la « vérité » écrite à la main : la marge de sécurité oubliait que la LPP et la fiduciaire trimestrielles comptent pour un tiers chaque mois — l'application avait raison, la vérité a été corrigée). Les défauts réels du module ont été trouvés par les deux revues indépendantes (voir `fin-annee-revues/`), et corrigés **avant** cette recette : double comptage des paiements pas rapprochés, factures anciennes, capital propre… Ce jeu les rejoue maintenant (aucun paiement de client n'est resté « non rapproché », donc pas de double emploi). Observation d'usage : **10 des 13 mouvements à valider sont le même salaire chaque mois** → le guide recommande « Toujours classer ainsi » après la première correction.

## 3 bis. Rejouée avec les nouveautés (BFA-RECETTE2, 20/11/2026)

Même année fictive, même vérité calculée à part. Le parcours est joué **deux fois** (une fois avec le fichier camt.053, une fois avec dix exports CSV de l'e-banking) puis les nouveautés sont jouées par les écrans, avec un client HTTP (`tests/recette_fin_annee_nouveautes.py`). **Résultat : tout passe, écart zéro partout.**

| Nouveauté | Ce qui a été joué | Résultat |
|---|---|---|
| **Import UBS robuste (CSV)** | La même année en **dix exports CSV mensuels, chacun d'une forme différente** (français, anglais, allemand ; UTF-8 avec ou sans BOM, Windows-1252 ; séparateur « ; » ou « , » ; dates AAAA-MM-JJ ou JJ.MM.AAAA ; milliers « \' », « ’ », « , » ou rien ; colonnes Débit/Crédit ou montant signé ; du plus récent au plus ancien ou l'inverse) + un 11e export (mars-avril) qui recoupe deux mois déjà importés + un fichier de format inconnu. | 85 mouvements (6, 14, 24, 32, 40, 51, 60, 69, 78, 85, puis **toujours 85** après le recoupement : aucun doublon) ; clôture 49 999,40 ; le fichier inconnu est refusé en clair, **rien n'est écrit**. Ensuite rapprochement, classement, impôt et trésorerie donnent **exactement** les chiffres du camt.053 (bénéfice 24 581,40 ; impôt 4 114,09 ; réserve 2 114,09 ; compte au 31.12 : 54 331,40 ; mêmes 16 rapprochements dont 10 automatiques). |
| **Plan de la fiduciaire (CSV)** | Export « façon Abacus » fictif : Windows-1252, titres au-dessus, lignes de groupe, numéros écrits « 10 200 », colonnes classe / type / TVA en plus, total et pied de page. Aperçu, puis application ; puis un relevé de banque déposé par erreur à la place du plan. | Aperçu « 18 comptes lus, rien n'est encore enregistré » (base inchangée), lignes de titre écartées et numéros réécrits listés ; application : 18 lus, 18 reliés, 0 ajouté ; le relevé de banque est refusé en clair, rien d'écrit. |
| **Export pour la fiduciaire (Excel)** | Téléchargé par le bouton du Grand livre puis relu cellule par cellule (`outils/audit_export_fiduciaire.py`). | 9 feuilles, **29 contrôles, 0 échec** ; numéros de la fiduciaire repris (1020→10200, 1100→11000, 2800→28000, 5700→57000, 6000→60000) ; trois comptes sans numéro signalés « à rattacher » ; impôt marqué « estimation » ; total d'impôt = vérité ; aucune formule dans les cellules. |
| **Simulateur « Et si ? » en POST** | Chaque fiche remplie et envoyée par le formulaire ; chiffres « avant / après » recalculés à part (fractions exactes). | Saisie privée placée dans l'adresse : **ignorée** (rien affiché, rien calculé). Rachat financé par la société 10 000 : bénéfice 24 581,40 → 14 581,40, impôt 4 114,09 → 2 447,43 (économie 1 666,66), compte au 31.12 : −10 000. Achat 3 000 le 01.12 (40 % l'an, 1 mois) : amortissement 100,00, bénéfice 24 481,40, impôt 4 097,43. 3e pilier A : plafond 7 258, économie 2 177,40. Salaire / dividende : net 5 875,00 / 7 083,34. Report de facture : bénéfice inchangé. Scénario gardé (saisies seulement, aucun résultat stocké) puis supprimé. **Aucun effet** sur mouvements, rapprochements, classements, imports ni sur la Vue d'ensemble ; facturation identique octet pour octet. |
| **Aide courte « À quoi sert cet écran ? »** | Présente sur les 8 écrans et sur l'aperçu du plan ; ouverte au clic dans le navigateur. | Une seule par écran, repliée par défaut, 3 phrases ; aucun chiffre changé. |
| **PDF « Fin d'année en une page »** | Téléchargé puis lu (texte extrait) et rendu en image. | Une page A4 ; bénéfice 24 581,40, impôt estimé 4 114,09, réserve 2 114,09, point bas 41 289,80 (28.02.2027) = vérité ; « Estimation… pas une taxation » ; trois actions. |
| **Affichage téléphone** | Audit `outils/audit_mobile_fin_annee.py` : 9 écrans × 390 / 1280 px × thème clair / sombre (56 passages, axe-core). | **0 faute critique ou sérieuse, 0 débordement horizontal, 0 cible tactile < 44 px.** Empreinte métier de la facturation identique. |

**Défauts trouvés par cette recette et corrigés.**
1. **PDF — action n° 2 : « Voir l'écran « Pour la fiduciaire »».** Cet écran n'existe pas (le menu n'a pas d'entrée de ce nom : le fichier se télécharge dans le **Grand livre**). Corrigé : « Voir l'écran « Grand livre » » (`app/fin_annee/ensemble_pdf.py`). Un test vérifie désormais que le PDF ne cite plus cet écran.
2. **Pilotes de capture restés sur l'ancien simulateur.** Depuis F9 le calcul passe par un formulaire (POST) ; la recette (`outils/recette_fin_annee.js`) et l'audit téléphone (`outils/audit_mobile_fin_annee.*`) ouvraient encore l'ancienne adresse « …&calculer=1&prix=3000… », désormais ignorée : leur capture « Et si ? (achat) » ne montrait **qu'un formulaire vide**, sans le résultat. Corrigé : les pilotes remplissent et envoient le formulaire, et échouent si une saisie apparaît dans l'adresse.
3. **Recette trop étroite.** Elle ne jouait qu'un fichier camt.053 et appelait le simulateur par ses fonctions internes. Corrigé : parcours CSV, plan Abacus, export, simulateur en POST, PDF et aide ajoutés (code de sortie non nul au moindre écart).

**Constats non corrigés (mineurs).**
- Écriture des montants **pas uniforme** : la Vue d'ensemble, le simulateur et le PDF écrivent « 24 581,40 CHF », mais les phrases d'alerte et d'avertissement écrivent « 83’400.00 CHF » (action n° 1 du PDF) ou « 3’000.00 … 16.66 » sans « CHF » (phrase de l'achat). Lisible, jamais faux ; harmonisation possible (une fonction de format unique).
- Sur téléphone, la barre du bas de l'application apparaît au milieu des captures pleine page : effet de la capture, pas de l'écran.

## 4. Captures (390 px et 1280 px) — `docs/captures-fin-annee-f8/` (F8) et `docs/captures-fin-annee-recette2/` (20/11/2026)
16 fichiers : `mobile-390-…` et `bureau-1280-…` pour 1 Vue d'ensemble, 2 Relevés UBS, 3 Paiements, 4 Plan comptable, 5 Grand livre, 6 Impôt, 7 Trésorerie, 8 Et si ? (achat). **Lues** : Vue d'ensemble (390 et 1280), Grand livre (1280), Impôt (390, haut de page), Trésorerie (390, haut de page) ; les autres pages ont la même mise en page que les captures des lots F2 à F7, déjà lues. Constats de lecture : chiffres identiques au tableau ci-dessus ; bandeau « projection, pas une taxation » visible en tête à chaque largeur ; pastilles Réel/Prévu lisibles ; bilan équilibré affiché ; sur mobile les tableaux se replient en cartes lisibles (la barre du bas qui apparaît au milieu des captures mobiles est un effet de la capture pleine page). Défauts d'aspect **non corrigés** (mineurs) : sur bureau, la carte « Bénéfice avant impôt » de la Vue d'ensemble laisse de l'espace vide et le bouton « Afficher » est large ; le texte des alertes était un peu grand (réduit après la capture).

**Captures du 20/11/2026** (`docs/captures-fin-annee-recette2/`, 20 images + le PDF rendu en image + le PDF et l'Excel fictifs) : les 7 écrans, l'aide ouverte, l'aperçu du plan Abacus, « Et si ? » après calcul, à 390 et 1280 px. **Lues** : Vue d'ensemble avec aide ouverte (390), aperçu du plan (390), « Et si ? » après un achat (1280), PDF en une page. Constats : chiffres identiques au § 3 ; aide lisible et repliée par défaut ; aperçu du plan lisible en cartes sur téléphone (« Rien n'est encore enregistré », deux boutons clairs) ; le résultat du simulateur s'affiche sous le formulaire sans que l'adresse change. (Le champ de date affiche « mm/dd/yyyy » dans la capture : réglage de langue du navigateur de test, pas de l'application.)

## 5. Ce que cette recette ne prouve pas
L'exactitude **fiscale** (taux, déductions, plafonds : données « à vérifier », à relire par la fiduciaire) ; la lecture d'un **vrai** export UBS ou du plan d'une **vraie** fiduciaire (jamais vus : les variantes testées sont inventées d'après la documentation publique, première étape de la mise en production) ; le comportement avec de vraies données (contreparties, libellés, volumes) ; le chiffrement du disque ; les journaux de Caddy.

## 6. Ce qui reste à décider par le propriétaire avant l'activation
1. **Sauvegarde distante** : y inclure le fichier de Fin d'année (vos mouvements bancaires) ? *Recommandation : oui, chiffrée, si le disque du serveur l'est aussi ; sinon non.*
2. **Disque du serveur chiffré ?** Impossible à vérifier depuis le code. *Recommandation : le faire confirmer par la personne qui gère le serveur avant de répondre au point 1.*
3. **Sauvegarde quotidienne** : autoriser la modification du script pour qu'il copie aussi ce fichier ? *Recommandation : oui (sans elle, une panne de disque perd les relevés importés).*
4. **Premier import réel** : accepter que le premier vrai relevé UBS (un seul mois récent) serve de test, sachant que les formats UBS réels n'ont jamais été vus ? *Recommandation : oui ; si le fichier est refusé, on ne touche à rien en production et on ajuste le programme.*
5. **Relecture de la fiduciaire** : lui faire relire les données fiscales (« à vérifier ») et lui envoyer l'Excel ? *Recommandation : oui, avant de se fier aux chiffres d'impôt.*
6. **Envoi de l'Excel à la fiduciaire** : il reprend vos libellés bancaires tels quels ; par quel canal l'envoyer ? *Recommandation : le canal sûr habituel de la fiduciaire, pas un e-mail ordinaire.*
7. **Coût horaire** (valeur d'une heure non facturée au bilan) : *Recommandation : 0 (prudent) jusqu'à la méthode de la fiduciaire.*
8. **Montants dans le calendrier (.ics)** : y afficher les montants des échéances fiscales ? *Recommandation : non, les dates suffisent.*
9. **Page « Plan comptable » lourde avec beaucoup de mouvements** (12 Mo pour 2 400 mouvements) : la rendre plus légère avant l'usage réel ? *Recommandation : oui si vous importez plusieurs années d'un coup ; sinon après l'activation.*
10. **Feu vert d'activation** (allumer l'interrupteur, procédure de `FIN-ANNEE-MISE-EN-PRODUCTION.md`). *Recommandation : oui, une fois les points 1 à 5 tranchés ; retour arrière = éteindre l'interrupteur.*
