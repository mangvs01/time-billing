# BILL-AP-DELAI-30 — délai de paiement de 30 jours par défaut

Dépôt `/root/billing-mdp`, branche `campaign/billing-mdp`, partant de `a5e1470` (9.2-rc49). Données fictives uniquement. Rien n'est commité, rien n'est déployé, aucune base de production ni aucun conteneur touchés.

## 1. Ce qui a changé
Réponse du propriétaire (22/11, carte 5) : « 30 jours par défaut — les factures sans délai sont relancées après 30 jours », modifiable facture par facture.

- **Règle** (`app/affaires_paiements.py`) : `DELAI_DEFAUT = 30`, défini à un seul endroit (un test le vérifie). `effective_delay` = délai de la facture, sinon du mandat, sinon 30 ; renvoie toujours un entier. Un délai vide, nul, hors 1–365 ou illisible compte comme « non saisi ». Nouvelle `delay_source` (« facture » / « mandat » / « defaut ») ; `payment_rows` expose `delay_from` et `delay_from_text` ; l'ancien indicateur `no_delay` est supprimé.
- **Écran Paiements** (`app/templates/paiements.html`, `app/app.py`) : le bandeau « sans délai saisi : aucune relance » est supprimé ; chaque ligne dit « délai : 45 jours (facture) », « 45 jours (mandat) » ou « par défaut (30 jours) » ; le champ « Enregistrer le délai » (fonction existante `set_delay`) montre le délai en pré-remplissage s'il vient de la facture ou du mandat, et « 30 j » en suggestion sinon ; champ vide = retour au mandat puis au défaut (message dédié).
- **Lettre PDF** (`app/relance_pdf.py`) : plus de refus « aucun délai saisi » ; elle est servie dès l'échéance dépassée. Contenu inchangé : « Délai de paiement : 30 jours » + échéance, toujours aucun nombre de jours de retard (test).
- **Facture à la fois « à confirmer » et en retard** (cas du premier jour) : avant ma correction, la première page disait « non payée(s) » sur une ligne et « payée ou non ? » sur l'autre. Maintenant : ligne « En retard » = « N factures dont le délai de paiement est dépassé, pas marquées comme payées … · X sont aussi « à confirmer » : vérifiez d'abord que le client n'a pas déjà payé » ; ligne « À confirmer » = « … Parmi elles, X ont déjà dépassé le délai de paiement : dites d'abord si le client a payé » ; pop-up : « à confirmer : a-t-elle déjà été payée ? » ; page Paiements : « dites d'abord si elle a été payée » (en gras normal) au lieu de « à relancer » en rouge. Une fois la réponse « pas encore payée » donnée, elle redevient « à relancer » et les mentions « à confirmer » disparaissent (test).
- **Inchangé, volontairement** : présomption « plus de 6 mois » au lancement seulement ; lettre sans nombre de jours ; messages orange confirmables ; relance au plus une fois par semaine ; rendu drapeau éteint (seuls des blocs déjà réservés au drapeau allumé ont été modifiés).

### Les conséquences demandées (chacune testée)
| Conséquence | Résultat | Test |
|---|---|---|
| Échéance affichée / jours de retard | date + délai effectif ; 29e, 30e jour : pas en retard (retard 0 au 30e) ; 31e : retard 1 | `test_delai_defaut_30e_jour…`, `test_defaut_30e_et_31e_jour_sur_la_base` |
| Ligne « À traiter » de la première page | ligne « En retard » + « À confirmer » cohérentes | `test_defaut_a_confirmer_et_en_retard_…`, `test_defaut_premier_jour_…` |
| Pop-up hebdomadaire | inclut les factures sans délai saisi, une fois par semaine | `test_sans_delai_saisi_30_jours_…` (+ tests existants du rythme) |
| Lettre PDF | servie, « 30 jours » (et non le réglage calendrier 45 posé pour piéger), pas de jours de retard | `test_6_pdf_relance_…_defaut_30_jours` |
| Payée / présumée payée | jamais relancée (409, hors pop-up) | `test_defaut_jamais_de_relance_…` |
| Entièrement couverte par notes de crédit | rien à réclamer, pas de relance | idem |
| Affaire clôturée | ses factures impayées restent suivies et relançables (la clôture ne touche pas aux paiements : comportement rc49 conservé) | `test_defaut_affaire_cloturee` |
| Priorités | facture > mandat > défaut ; délai vide/nul/illisible → défaut (12 valeurs) | `test_delai_de_la_facture_prime…`, `…_du_mandat_prime…`, `…_vide_nul_ou_illisible…` |

## 2. Fichiers touchés
Code : `app/affaires_paiements.py`, `app/relance_pdf.py`, `app/app.py`, `app/templates/paiements.html`, `app/templates/index.html`, `app/templates/_impayes_rappel.html`.
Tests : `tests/test_affaires_paiements.py` (4 tests adaptés, 10 ajoutés). Références de `tests/test_ap_drapeau_eteint_rendu.py` non touchées.
Docs : `docs/AFFAIRES-PAIEMENTS.md`, `docs/AFFAIRES-PAIEMENTS-ALLUMAGE.md`, `docs/RC49-NOTES.md` (phrases périmées barrées ou remplacées + section « 30 jours par défaut (réponse du propriétaire du 22/11) » ; historique non réécrit), ce rapport.
Outils de capture (nouveaux, les anciens intacts) : `docs/captures-affaires-paiements/outils/capturer_rc50.js`, `seed_jour1.py`. Captures : `docs/captures-affaires-paiements/rc50/` (nouveau dossier).

## 3. Tests (chiffres réels)
- Les 4 tests qui affirmaient « pas de relance sans délai » ont échoué comme attendu avant adaptation (3 échecs + 1 erreur), rien d'autre.
- Modules `test_affaires_paiements`, `test_ap_relecture`, `test_ap_drapeau_eteint_rendu` : 96 tests (avant l'ajout du test « premier jour »), OK ; `test_affaires_paiements` seul : 73 tests, OK.
- **Suite complète** `/root/venvs/rc25-test-venv/bin/python -I outils/run_tests_parallel.py -j 2` : **1401 tests, OK (expected failures=5)**, 454,4 s d'horloge (16 lots, tous OK). Référence rc49 : 1391 ; +10 = mes 10 nouveaux tests.

## 4. Captures réelles (lot allumé avec ce code, base fictive, instance de test sur le port 8765, arrêtée)
Deux bases fictives : A = celle des captures précédentes (5 mandats, 15 factures émises + 1 brouillon) ; B = « premier jour » (2 factures émises : avril 2026 et octobre 2026). Drapeau allumé et `AFFAIRES_PAIEMENTS_LANCEMENT` = jour de la capture (22/11/2026) **dans l'instance de test seulement**. Fichiers `1280-*.png` et `390-*.png` ; base B : `*-j1-*`. La barre de gauche / du bas apparaît au milieu des pages entières : effet de capture, pas un défaut. Les `<input type=date>` s'affichent en `11/22/2026` : format du navigateur de test.

Lu image par image (✔ = lu et décrit ; ◐ = lu via un recadrage ou en vue d'ensemble seulement ; les 390 pleine page de 9 000 à 10 000 px ne sont pas lisibles en entier) :

| Écran | Fichiers | Constat |
|---|---|---|
| Première page, À traiter, base A | `1280-02a`, `02d` ✔ ; `390-02d` ✔ | 3 lignes : « En retard — 7 factures dont le délai est dépassé, pas marquées comme payées … 7 sont aussi « à confirmer » … » + bouton Relancer ; « À émettre » (brouillon) ; « À confirmer — 8 factures … Parmi elles, 7 ont déjà dépassé le délai : dites d'abord si le client a payé ». Lisible, pas de contradiction. À 390 px les boutons passent sous le texte, lisibles. |
| **Premier jour**, base B | `1280-j1-02d` ✔, `1280-j1-04` ✔, `390-j1-04` ✔, `1280/390-j1-03a` ✔ | « À traiter » (2) : « En retard — 1 facture … pas marquée comme payée … échéance le 11.11.2026 … 1 est aussi « à confirmer » » puis « À confirmer — 1 facture … Parmi elles, 1 a déjà dépassé le délai ». Pop-up : « 2026-2 — Client Premier … datée du 12.10.2026 · échéance le 11.11.2026 · 4 324,00 CHF · à confirmer : a-t-elle déjà été payée ? », boutons Télécharger la relance / Marquer payée / Me le rappeler / Fermer. Page Paiements : « (41 j) · échéance du 11.11.2026 dépassée : dites d'abord si elle a été payée / délai : par défaut (30 jours) » ; la facture d'avril est dans « payées — présumée payée (plus de 6 mois) ». **Les deux lignes parlent de la même facture** : cohérentes mais redondantes (voir §5). Pop-up non apparu aux connexions 1 et 2 (pop-up QR-facture puis sauvegarde passent avant), apparu à la 3e : comportement rc49 attendu. |
| Pop-up de relance, base A | `1280-04` ✔, `390-04` ✔ | 7 factures, liste défilante dans le pop-up (3 visibles à 1280, 2 à 390), même mention « à confirmer : a-t-elle déjà été payée ? ». Lisible. |
| Lettre PDF d'exemple | `relance-exemple-6.pdf` (base A), `relance-exemple-j1-2.pdf` (base B) ; j1 ✔ (texte + image) | Une page : « RAPPEL DE PAIEMENT », facture 2026-2 du 12.10.2026, 4 324,00 CHF, « Délai de paiement : 30 jours », « Échéance : 11.11.2026 », « Date du rappel : 22.11.2026 », « … le délai de paiement … est dépassé … » ; aucun nombre de jours de retard. Pas de page QR (option éteinte). |
| Paiements à confirmer puis après réponse | `1280-03a` ✔, `390-03a` ◐ ; `1280-03b` ✔ | 03a : « facture 1 sur 8 » ; 03b après « Marquer payée » : « facture 1 sur 7 », payées 7 → 8, « 6 factures à relancer en ce moment », 2026-5 en payée « confirmée par l'utilisateur, le 22.11.2026 à 15:25:28 » (heure de Zurich). |
| Délai modifié facture par facture | `1280-03d` ✔, `390-03d` ◐ | 2026-5 passée à 60 jours : « échéance du 04.08.2026 … délai : 60 jours (facture) » ; les autres « délai : par défaut (30 jours) ». |
| Corriger (payées) | `1280-03c` ✔ | « Corriger » se déplie : date + « Enregistrer la date » + « Finalement pas payée » (non vérifié à l'écran précédemment, maintenant vu). |
| Détail des mandats, clôture d'une affaire | `1280-01a` ◐, `01b` ✔, `01c` ✔ ; `390-01c` ✔, `390-01b` ◐ | Confirmation en ligne (« Clôturer l'affaire « Mandat Delta (fictif) » ? … Oui, clôturer l'affaire » + note) : **entière à 1280 et à 390** (défaut du lot précédent corrigé en rc49). |
| Première page avant / après clôture | `1280-02a` ✔, `1280-02b` ✔ ; `390-02a/02b` ◐ | Delta disparaît des anneaux, de la situation et des alertes après clôture ; compteurs « À traiter » inchangés (ses factures sont payées). |
| Affaires clôturées / rouvrir | `1280-02c` ✔ ; `390-02c` ◐ | Filtre « Affaires clôturées (1) » : Delta, « Affaire clôturée le 22.11.2026 par admin — Affaire terminée (donnée fictive) », bouton « Rouvrir l'affaire ». Delta absent de « Position des mandats actifs ». |
| Message rouge puis confirmé (gris) | `1280-06a` ✔, `06b` ✔ ; `390-07b` (recadré) ✔ | Rouge « Dépassement à examiner » + motif + « Confirmer le dépassement » ; gris « Confirmé le 22.11.2026 à 15:25:38 par admin — « Dépassement accepté par le client (fictif) » (valeur confirmée : 2,00 j) » + « Annuler la confirmation ». |
| Message orange puis confirmé | `1280-07a` ✔, `1280-07b` ✔ ; `390-07b` (recadré) ✔ | Orange « Réalisé > commandé (+2,00 j) » + motif + « Confirmer » ; confirmé (gris) : « Confirmé le … par admin — « Jours supplémentaires acceptés (fictif) » (valeur confirmée : 2,00 j) » + « Annuler la confirmation ». |
| Connexions sans relance | `*-00-connexion1/2-…` | Pop-ups QR-facture / sauvegarde : non lus en détail (hors sujet). |

## 5. Défauts d'affichage constatés
Corrigé : **placeholder « 30 jours » tronqué en « 30 jour »** dans le champ du délai (largeur 90 px) → remplacé par « 30 j » ; recapturé et relu (1280 et 390).
Non corrigés, décrits (pré-existants, hors de ce lot, pas « simples et sûrs ») :
1. **Redondance du premier jour** : une même facture à la fois « en retard » et « à confirmer » apparaît sur deux lignes de « À traiter ». Cohérent mais long ; décision de présentation à valider (fusionner en une ligne ?).
2. **Détail des mandats à 1280 px** : les cases de confirmation des messages rouges (colonne « Solde contractuel ») sont rognées par la colonne « Actions » collée (« Dépassem… », « Motif (… », « Confirm… ») sur Gamma et Beta (visible sur `1280-01b`, `02c`, `07a`). Les mêmes messages sont entiers dans « Position des mandats actifs » et « Situation synthétique ».
3. **« Position des mandats actifs »** : la boîte orange « Réalisé > commandé » ne prend que la moitié de la largeur et chevauche la ligne du mandat (confirmé ou non).
4. Page Paiements, colonne « Facture » : « (à confirmer) » passe à la ligne ; ligne « Date » petite, grise et dense à 1280 px.
5. Barres fixes (menu, barre du bas) au milieu des pages entières : effet de capture.

## 6. Ce qui n'a PAS été vérifié / points ouverts
- **Alerte du calendrier « Échéance de paiement atteinte »** : elle lit toujours le réglage `cal_paiement_jours` (30 par défaut), pas le délai saisi sur la facture. Les deux ne concordent que si personne ne saisit un autre délai. Non modifié (hors demande) ; à trancher.
- Les captures 390 pleine page (mandats, première page) ont été générées mais seulement relues par recadrage, pas en entier ; `390-02a/02b/02c/03a(base A)/03b/03c/03d/06a/06b/07a` non relues individuellement.
- Pas de vrai navigateur mobile ni de format de date suisse (le champ date s'affiche mm/jj/aaaa dans le Chromium de test).
- `outils/repeter_migration_rc49.py` (répétition de migration) **non relancée** : la migration n'a pas changé (aucune colonne, aucune table ajoutée).
- Pas de lecture de la base réelle du propriétaire : le « premier jour » est simulé sur une base fictive équivalente (2 factures, avril et octobre 2026, date de lancement = aujourd'hui).
- Le pop-up de relance du premier jour apparaît à la 3e connexion (derrière QR-facture et sauvegarde) : comportement rc49, non changé.
- Aucun audit externe (ChatGPT / sous-agents) : non demandé pour ce projet.
- Restes hors dépôt : `/tmp/rc50/` (bases fictives et recadrages) et des dossiers `/tmp/bill-ap-run-*` créés par l'outil de capture ; je n'ai pas le droit de supprimer, à effacer sans risque. Instance de test arrêtée par son PID (port 8765 libre vérifié). Le gunicorn du port 8000 n'est pas le mien, non touché.

## 7. À faire valider
1. Garder les deux lignes « En retard » + « À confirmer » le premier jour, ou fusionner ?
2. Aligner l'alerte du calendrier sur le délai effectif (ou laisser `cal_paiement_jours` à part) ?
3. Corriger la colonne « Actions » / la boîte orange (défauts 2 et 3) dans un lot d'affichage séparé ?
4. Relire le diff et commiter ; l'ensemble n'est pas commité.
