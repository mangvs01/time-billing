# BILL-RC54-CLASSEMENT — rapport (01/12/2026, reprise Opus élevé)

Dépôt `/root/billing-autres-neg`, branche `wip/bill-rc54-classement-20261130` (398f031 relu et complété, pas refait). Données FICTIVES uniquement. Rien de prod touché, aucun commit.

## Fait (par point du brief)
1-2. **Tiers + apprentissage** — `importation/tiers.py` (complété : ligne totale « Total: … », dates seules, n° de carte ne sont jamais un tiers ; motif des lignes de détail) ; à l'import CSV, `contrepartie` = tiers (Description1, 1er segment ; commerçant pour une carte) ; les mouvements déjà importés retrouvent leur tiers depuis le libellé recollé (même clé). Nouveau `comptabilite/apprentissage.py` : règle « tiers » (clé IBAN-empreinte priorité 2, nom normalisé priorité 3, + sens) posée à chaque classement humain, propagée tout de suite aux mouvements non classés à la main (y compris ceux classés par une règle de base, jamais les rapprochés), appliquée à chaque import (`service.appliquer_tiers`) ; non retenue par le seuil « gros montant » (l'humain a déjà répondu). Lots annulables (état avant/après de chaque classement et règle ; annuler réexamine aussi ce que la règle défaite avait classé depuis).
7. **Ordres groupés** — `csv_profil` / `csv_detecte` gardent le détail (sous-montant + Description1-3) ; `importation/service._decouper` crée un mouvement par sous-montant (table `fin_sous_mouvement`), contrôle somme = total sinon ordre gardé entier + `fin_ordre_signale` ; grand livre = parties, jamais le total en plus ; trésorerie et rapprochement = total seul. Relevé rc53 redéposé : détail ajouté (sauf ordre déjà classé à la main, laissé entier et compté). « Ventiler » manuel (somme = total, comptes facultatifs, annulable).
8-9. **Exercices précédents** — paquet `fin_annee/anterieur/` : lecteurs copiés-adaptés d'Akin Bilan Société (commit a890e55 : `comptes_annuels.py`, `grand_livre.py`, `mots.py`, origines et empreintes notées en tête), postes CO 959a → comptes du plan, contrôle actif = passif / comptes qui bouclent, reprise après confirmation (manuel prioritaire), colonnes N-1/N-2 au grand livre, plan repris du grand livre (comptes manquants ajoutés « fiduciaire »), règles « grand livre » (priorité 4, sous les règles humaines), incohérences listées sans correction. Le PDF n'est jamais stocké (testé : aucun « %PDF » dans fin-annee.db).
10. **Règlements de l'exercice précédent** — proposition « règlement de l'exercice précédent » (1100 / 2000) pour janvier-mars si solde d'ouverture et (montant égal, ou écriture du grand livre N-1, ou tiers connu) ; « Rattacher à l'exercice précédent » manuel (tout ou part → ventilation), annulable ; testé : résultat inchangé.
11. **Modifier facilement** — « Tiers et règles » (un tiers par ligne, changer le compte, page détail avec « aussi ceux classés à la main ? » à cocher), fiche mouvement (changer, ventiler, rattacher), filtre « tous » de la page.
3. **Règles de base** — `regles-societe.json` v2 : 17 → 29 règles (limite de 200 caractères par motif respectée en scindant) ; « même tiers que l'an dernier » (classements humains des années précédentes, priorité 8).
4. **Page « À classer »** — `/fin-annee/classement` : un formulaire, menus pré-remplis, case par ligne, « Valider la page » haut et bas, 100 lignes/page, sans script, « Derniers gestes » / Annuler. Nouveaux onglets : À classer, Tiers et règles, Bilan de l'an dernier ; aide contextuelle pour les 4 nouveaux écrans.
5. **Rien d'autre** — facturation, remise, import rc53 inchangés (mêmes mouvements, mêmes clés de déduplication ; seule `contrepartie` est désormais remplie pour les CSV) ; schéma v9 = créations seulement, `retour_v8()` testé aller-retour.

## Fichiers
Modifiés : `app/app.py` (VERSION 9.2-rc54), `app/fin_annee/{schema,journal,web}.py`, `comptabilite/{categorisation,service}.py`, `comptabilite/donnees/regles-societe.json`, `grandlivre/service.py`, `importation/{csv_detecte,csv_profil,modele,service,tiers}.py`, `paiements/service.py`, `tresorerie/service.py`, gabarits `_fin_annee_aide`, `_fin_annee_nav`, `fin_annee`, `fin_annee_comptes`, `fin_annee_grand_livre`.
Nouveaux : `comptabilite/{apprentissage,classement}.py`, `anterieur/{__init__,document,comptes_annuels,grand_livre,service}.py`, gabarits `fin_annee_{classement,tiers,mouvement,anterieur}.html`, `tests/{fixtures_fin_annee_rc54,test_fin_annee_rc54_classement}.py`, `outils/capture_rc54_classement.{py,js}`, `docs/RC54-NOTES.md`, ce rapport et `BILL-RC54-CLASSEMENT-captures/` (20 PNG).
Tests existants adaptés (changements voulus, commentés « BILL-RC54 ») : liste des tables et version du schéma (`test_fin_annee`, `_comptes`, `_impot`, `_simulateur`, `_repetition`), nombre de règles de base 17 → 29, ancien parcours « proposer une règle » appelé avec `apprendre=False`, aide des 4 nouveaux écrans, version 9.2-rc54 (`test_calendrier`, `test_rc41_stc_gem`).

## Tests
| Contrôle | Résultat |
|---|---|
| Nouveaux tests (`tests.test_fin_annee_rc54_classement`) | 43 OK |
| Même fichier sur 3eb06b6 (`git archive`, `journaux/fonc/rc54-base-3eb06b6`) | **41/43 échouent** ; les 2 qui passent vérifient des invariants déjà vrais (404 drapeau éteint, virement interne sans effet sur le résultat) — `journaux/fonc/rc54-preuve-base-echecs.txt` |
| Suite complète `run_tests_parallel.py -j 2` | **2289 tests : 2 échecs, 7 échecs attendus** (`journaux/fonc/rc54-suite-2.txt`) |
| Les 2 échecs | `test_rc52_repeter_migration` (conforme + contrôles) : l'outil rc51 → rc52 compare le dépôt au littéral `9.2-rc52` (A2/B1/C1) — échoue par construction dès que la version n'est plus rc52 (déjà le cas à 3eb06b6 = rc53 ; le journal de suite rc53 date d'avant le passage en rc53) ; avec rc54 s'y ajoutent B6/B7/C3/E4 (fin-annee.db migrée en v9, écrans Fin d'année avec 3 onglets de plus). |
| Captures 390 / 1280 (lues) | import avec ordre groupé découpé, page « À classer », page validée, octobre classé seul (« 6 mouvements classés tout seuls »), filtre tous, tiers et règles, ordre groupé et ses parties, bilan 2025 lu (contrôle OK), grand livre 2025 repris, grand livre 2026 : soldes repris + comparaison 2025/2024 |

## Points ouverts
1. **Vrais documents** : lecteurs PDF essayés seulement sur des PDF inventés (Courier). Un PDF de fiduciaire chiffré, à polices CID ou scanné sera refusé proprement (« sans texte ») — à essayer par le superviseur sur le vrai bilan 2025 / grands livres.
2. **Correspondance postes → comptes** par mots du libellé (proposée, modifiable avant la reprise) ; le bénéfice 2025 est repris au bénéfice reporté (2970).
3. À l'import, seules les règles **de tiers** classent tout de suite ; les règles de base attendent toujours « Classer » (comportement rc53 conservé : beaucoup de tests et d'écrans en dépendent).
4. Filtre « tous » : une ligne classée par une règle et laissée telle quelle n'est pas transformée en classement humain (pour ne pas tout figer).
5. Limite d'envoi de l'application : 15 Mo (le texte de l'écran le dit).
6. **Retour à rc53** : rc53 compterait les parties d'ordres groupés en plus du total → `schema.retour_v8()` d'abord (écrit dans RC54-NOTES).
7. Répétition rc51 → rc52 en échec structurel : à remplacer par une répétition rc53 → rc54 ou à déclarer attendue (décision du superviseur).

## Décisions à faire valider
- Apprentissage par défaut (case cochée) à chaque classement humain, y compris depuis « Plan comptable ».
- Choix des comptes des nouvelles règles de base (IJM en 5730, carte de crédit proposée en 6500 « à ventiler », ESTV proposé en 2206 impôt anticipé, leasing en 6200).
- Auto-classement à l'import limité aux tiers connus (point ouvert 3).

## Commits proposés (le superviseur commite)
1. `feat(billing): Fin d'année — tiers des relevés UBS, classement appris par tiers (sans clic, propagé, annulable), ordres groupés découpés et « Ventiler », page « À classer » en une page, « Tiers et règles », règles de base suisses (BILL-RC54-CLASSEMENT)` — app/, tests/, outils/capture_rc54_*.
2. `feat(billing): Fin d'année — « Bilan de l'an dernier » : comptes annuels et grands livres de la fiduciaire (soldes d'ouverture, comparaison N-1/N-2, classement repris, incohérences), règlements de l'exercice précédent` — `app/fin_annee/anterieur/`, gabarit, tests.
3. `release(billing): 9.2-rc54 — VERSION, tests de version, RC54-NOTES, rapport et captures`.
(Un seul commit est possible aussi ; les journaux `journaux/fonc/rc54-*` et l'extraction `rc54-base-3eb06b6/` ne sont pas à committer.)
