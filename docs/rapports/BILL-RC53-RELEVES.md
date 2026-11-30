# BILL-RC53-RELEVES — lire les relevés UBS en CSV et en PDF (29/11/2026)

Demande du propriétaire (29/11) : « on ne peut avoir le camt.053. faut que ça fonctionne sur la base des csv et .pdf — pareil pour billing ! ».
Branche `mission/billing-autres-negatif-20261127`, base `1652214` (9.2-rc52, en production). **Rien n'est commité** : le superviseur commite, prépare rc53 et demande le GO.
Données de test **entièrement inventées**. Aucune base, aucun conteneur ni `.env` de production n'a été touché, et aucun réseau n'a été utilisé.

## 1. Ce qui a été fait

**Correctif n° 1 (mesure du superviseur du 29/11, 15:45).** Dans le préambule d'un export UBS, un solde **vide** (« Solde initial:;; », « Solde final:;; ») est maintenant traité comme **absent**, et plus comme une erreur. Le fichier est lu et marqué « non vérifié ». Les soldes présents restent contrôlés, et un solde présent mais illisible reste refusé.

**CSV UBS, toutes les variantes connues.**
- **D'abord les modèles UBS existants** (`profils/ubs-fr|de|en`). Le titre « Devise » des vrais fichiers est accepté à côté de « Monnaie ». Une ligne « Total » en pied de fichier est comparée à la somme des mouvements et n'est jamais importée. Un export sans soldes, trié du plus récent au plus ancien, est remis dans l'ordre par les dates.
- **Sinon, reconnaissance par les titres de colonnes** (nouveau `csv_detecte.py`, copie adaptée de `akin_bilan/releve_csv.py`, commit 2a27673, origine notée en tête du fichier). Elle couvre :
  - le nouvel e-banking en italien ;
  - l'ancien e-banking (« Bewertungsdatum;… ») en allemand, français, anglais et italien ;
  - les exports « Mouvements » simplifiés ;
  - les encodages UTF-16 avec ou sans BOM et Windows-1252, et la tabulation comme séparateur ;
  - les dates en ISO, en JJ.MM.AAAA et en JJ.MM.AA, et les milliers écrits « ' » ;
  - le débit écrit en négatif ou en positif ;
  - les lignes de détail d'un ordre groupé, écartées seulement si leur somme tombe juste ;
  - les pieds de fichier et les notes ;
  - le nombre de transactions annoncé (avertissement s'il diffère).
- **Fichier sans IBAN** (exports « Mouvements ») : il est refusé, sauf si la personne coche « C'est bien le relevé de ce compte UBS ». Un fichier qui porte l'IBAN d'un autre compte reste refusé, même avec la case cochée.

**PDF UBS avec texte** (nouveaux `releve_pdf.py` et `pdf_texte.py`, copies adaptées d'Akin Bilan Société).
- Le relevé est lu par la position des colonnes Date · Texte · Débit · Crédit · Valeur · Solde, sur plusieurs pages.
- Les libellés écrits sur plusieurs lignes sont recollés en un seul.
- Les reports de solde entre pages sont contrôlés.
- Le sens de chaque montant est confirmé par la suite des soldes.
- Un PDF sans solde de début **et** de fin est refusé, car rien ne permettrait de vérifier la lecture.
- Les refus ont chacun leur message : scan sans texte, PDF protégé, PDF abîmé, tableau introuvable.
- Le PDF est enregistré avec le format « csv » et une version « pdf-ubs-… ». Ainsi, il n'y a **aucune migration de la base**, et l'écran affiche « PDF UBS ».

**Filet « Associer les colonnes »** (écran Relevés UBS).
- Si aucun modèle ne reconnaît le fichier, l'écran montre les **titres** des colonnes, jamais une valeur. Des menus proposent Date, Libellé (jusqu'à 3 colonnes), Montant signé **ou** Débit + Crédit, et Solde. Ils sont préremplis quand c'est possible.
- Le fichier n'est jamais gardé sur le serveur : la personne le choisit une seconde fois.
- Le choix n'est gardé pour le compte **que si l'import réussit**. Il est rangé dans `fin_reglage` sous forme d'empreinte des titres plus des numéros de colonnes : aucun titre en clair n'est stocké.
- Les fichiers suivants qui ont les mêmes titres sont lus tout seuls. Un bouton « Oublier les colonnes associées » efface le choix.
- Si la ligne des titres est introuvable, l'écran montre un **diagnostic anonymisé** : 3 lignes où les chiffres sont remplacés par 9 et les lettres par x.
- Plus aucun message ne présente le camt.053 comme seule issue. Le XML reste accepté.

**Non modifié :** la facturation, la remise rc52, le reste de Fin d'année et le drapeau FIN_ANNEE. Aucune migration.

## 2. Décision prise en cours de route, à faire valider : `pdftotext` hors de l'application

La reprise d'Akin Bilan utilisait `pdftotext` (poppler) quand il est installé. Je l'ai **sorti de l'application**, pour trois raisons :
1. Le test de sécurité existant `tests.test_fin_annee.AucunReseau` interdit à `app/fin_annee/` tout lancement de programme (`subprocess`, `Popen`).
2. L'image de production (`python:3.12-slim`) ne contient pas poppler.
3. Je n'ai pas voulu affaiblir un test de sécurité pour le faire passer.

Concrètement, le module (créé par cette mission, jamais commité) a été **déplacé** vers `outils/pdf_poppler.py`, sans perte de contenu. Il ne sert qu'à l'outil d'étalonnage `outils/essai_releve_ubs.py --poppler`.

**Conséquence :** dans l'application, les PDF sont lus par le lecteur intégré, écrit en Python pur. Il lit les PDF inventés : les polices Courier et Helvetica de reportlab, compressés ou non. En revanche, il **ne sait pas lire les polices Type0/CID**, qui sont probables dans un vrai PDF UBS. Dans ce cas, le relevé est **refusé**, jamais mal lu, avec un message qui renvoie vers l'export CSV.

**Si les vrais PDF du propriétaire sont refusés**, il faudra décider d'ajouter `poppler-utils` à l'image et de créer une exception explicite et bornée au test `AucunReseau`. C'est une décision de déploiement, à prendre par le superviseur ou le propriétaire.

## 3. Tests et chiffres

| Lancement | Résultat |
|---|---|
| Nouveau `tests.test_fin_annee_rc53_releves` | **47 tests, OK** |
| Les mêmes 47 tests sur `1652214` (`git archive`, sans checkout) | **40 sur 47 échouent** (38 échecs et 41 erreurs, sous-tests compris). Test décisif : `Refus: solde_preambule_illisible`. Les 7 qui passent sont des garde-fous de comportements existants : `journaux/fonc/rc53-preuve-base-echecs.txt` |
| Suite complète `run_tests_parallel.py -j 2` | **2246 tests, OK (expected failures=7)** : 2199 de rc52 + 47 nouveaux. Ce sont les 7 échecs attendus déjà connus de rc52, aucun autre (`journaux/fonc/rc53-suite-parallele.log`) |
| Séquentiel `tests.test_import tests.test_fin_annee tests.test_fin_annee_rc53_releves tests.test_fin_annee_import tests.test_fin_annee_ubs_variantes` | **196 tests, OK** |

Les nouveaux tests couvrent :
- la structure réelle : soldes vides, en-tête exact, descriptions contenant des « ; » ;
- les 4 langues du nouvel e-banking ;
- les 6 encodages, avec fins de ligne CRLF et LF ;
- les 3 formes de date, les milliers et le signe du débit ;
- les ordres groupés, les pieds de total juste ou faux, les notes ;
- l'ancien e-banking en 4 langues et 2 encodages ;
- les exports « Mouvements » sans IBAN ;
- le PDF en 3 langues : compressé ou non, police proportionnelle, une page ou plusieurs, report faux, sens faux, sans soldes, scan, PDF protégé, abîmé ou inconnu ;
- le parcours « Associer les colonnes » : garder, relire, oublier, choix invalides, mauvais choix non gardé ;
- l'écran, le drapeau éteint et la garde d'accès des nouvelles routes ;
- l'absence de toute donnée dans les refus et à l'écran.

**Tests existants modifiés** (le comportement change volontairement) :
- `test_fin_annee_ubs_variantes` : l'UTF-16 et la tabulation sont maintenant **lus**, et un PDF abîmé donne `pdf_illisible` au lieu de `format_inconnu`. Quatre tests ont été ajustés, dont un renommé (`test_tabulation_lue_par_les_titres`).
- `test_fin_annee_import.test_xml_dangereux_ou_invalide_refuse_avec_un_code` : même raison pour le cas PDF.

## 4. Captures (instance de test jetable, port 8766, base fictive) — lues

Elles sont dans `docs/rapports/BILL-RC53-RELEVES-captures/`, en 390 et 1280 px :
1. écran d'import ;
2. CSV à la structure réelle importé, « non vérifié » ;
3. PDF importé, « cohérent », reports contrôlés ;
4. **Associer les colonnes** : seuls les titres apparaissent, et les menus sont préremplis ;
5. import après association (« cohérent au centime ») avec le bouton « Oublier » ;
6. association oubliée ;
7. diagnostic anonymisé.

Outil : `outils/capture_rc53_releves.py`.

Défaut vu sur la capture 7 et corrigé : le message de refus disait « indiquez ci-dessous quelle colonne… » alors qu'il n'y avait pas de menus. Il dit maintenant « voir ci-dessous comment le lire quand même ».

## 5. Commits proposés (au superviseur)

1. `feat(fin-annee): relevés UBS en CSV (toutes variantes) et PDF, solde de préambule vide = absent, « Associer les colonnes » (BILL-RC53)`. Fichiers :
   - nouveaux dans `app/fin_annee/importation/` : `csv_detecte.py`, `releve_pdf.py`, `pdf_texte.py` ;
   - modifiés : `app/fin_annee/importation/` (`csv_profil.py`, `lecture.py`, `service.py`, `profils/ubs-fr.json`, `profils/ubs-fr-montant.json`), `app/fin_annee/journal.py`, `app/fin_annee/web.py`, `app/templates/fin_annee.html`.
2. `test(fin-annee): jeux UBS inventés rc53, 47 tests (40 échouent sur 1652214), ajustement de 5 tests existants`. Fichiers : `tests/fixtures_fin_annee_rc53.py`, `tests/test_fin_annee_rc53_releves.py`, `tests/test_fin_annee_ubs_variantes.py`, `tests/test_fin_annee_import.py`.
3. `chore(outils): essai d'un relevé hors application (sans aucune donnée affichée), poppler pour l'étalonnage, captures rc53`. Fichiers : `outils/essai_releve_ubs.py`, `outils/pdf_poppler.py`, `outils/capture_rc53_releves.py` et `.js`.
4. `docs: rapport BILL-RC53-RELEVES et captures`.

Les fichiers `journaux/fonc/autres-neg-*.txt`, non suivis, existaient avant cette mission : je n'y ai pas touché.

## 6. À confirmer sur un vrai relevé

- **Les CSV du propriétaire.** Lancer `/root/venvs/rc25-test-venv/bin/python -I outils/essai_releve_ubs.py <fichiers> --forme`. Le résultat attendu est « Lu » pour les 10 fichiers, « non vérifié » pour ceux aux soldes vides, et « ok » sinon. L'outil n'affiche que des codes et des nombres.
- **Les PDF de hudd-l.** Lancer le même outil, une fois avec le lecteur intégré et une fois avec `--poppler`. Si le lecteur intégré refuse et que poppler lit, c'est la décision de la section 2.
- **Les variantes reconstruites d'après la documentation**, jamais vues sur un vrai fichier : allemand, anglais et italien du nouvel e-banking, ancien e-banking, « Mouvements », position exacte des colonnes et libellés du PDF UBS (« Solde reporté », « Report », « Total »).
- **Le nombre de transactions annoncé** quand il y a des ordres groupés : seul un avertissement est émis, sans refus.
- **Point déjà présent avant rc53 :** deux exports CSV de variantes différentes (par exemple nouvel et ancien e-banking) sur la même période sont de la même famille « csv ». Leurs libellés peuvent différer, ce qui fausserait la déduplication. À ne pas mélanger tant que ce n'est pas vérifié.
