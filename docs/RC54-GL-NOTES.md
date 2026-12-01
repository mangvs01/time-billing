# RC54-GL — grand livre « Extrait de compte » et bilan D/C de la fiduciaire (01/12/2026)

Suite de BILL-RC54-CLASSEMENT, même branche, rien de commité. Données de test **entièrement inventées** (`tests/fixtures_fin_annee_rc54_gl.py`) d'après la structure masquée `docs/structures-reelles/hudd-l.md` (à ne pas commiter). Aucun vrai fichier vu.

## Ce qui est lu
**Grand livre, forme « Extrait de compte »** (`anterieur/grand_livre.py`, `lire_extrait`, choisi automatiquement par `est_extrait`) :
- un compte par en-tête « 9999 INTITULÉ » (la dernière ligne de ce type dans le haut de la page, donc une adresse « 1204 GENÈVE » plus haut n'est pas prise), y compris sur plusieurs pages, avec ou sans en-tête répété ; « Report de la page n » ignoré (et un report qui ne suit pas le solde est signalé : `report_different`) ; pied de page « jj.mm.aaaa hh:mm … Page n » ignoré ;
- chaque écriture : date, N°, pièce (« U CHF » + suite « - 7A » de la ligne suivante), libellé (lignes de suite recollées), **contre-partie** (numéro à 4 chiffres dans sa colonne), débit ou crédit, solde suffixé D/C (ou sans suffixe) ;
- le **sens** d'un montant (débit / crédit) vient de la chaîne des soldes quand elle tranche, sinon de la position de la colonne ; sinon la ligne va dans « non comprises » (jamais devinée) ;
- **solde d'ouverture** : lu s'il est imprimé (« Solde à nouveau », « Report de l'exercice »…) ; sinon (la forme réelle n'en montre pas) **déduit** de la première écriture (solde affiché − mouvement) et signalé (`ouverture_deduite`) ;
- **ligne « Total » contrôlée** : somme des débits / crédits des écritures et solde final ; un écart est listé (`total_des_mouvements_different`), jamais corrigé.

**Bilan, forme « 9999 Libellé 99'999.99 D|C »** (`anterieur/comptes_annuels.py`) : titre « SOCIÉTÉ … Bilan » (y compris répété sur chaque page), date de clôture seule sur sa ligne, en-têtes « ACTIF … Total » / « PASSIF … Total », montants suffixés D/C remis dans le sens naturel (actif au débit, passif au crédit ; perte = négative), **sous-totaux sans libellé ignorés** (comptés), TOTAL ACTIF / TOTAL PASSIF, « Résultat de l'exercice » après le total du passif. Contrôle : actif = passif + résultat (`controle_bilan`). La reprise donne les **soldes d'ouverture 2026 par compte** (le résultat va au bénéfice reporté 2970) : testé, bilan d'ouverture équilibré.

**Classement appris du grand livre** (`anterieur/service.py`) :
- source = les **écritures du compte bancaire** (10xx) qui ont une contre-partie : tiers tiré du libellé — « TIERS/ MOTIF », « TIERS - MOTIF », « SOCIÉTÉ/ F : 2025-3 - CLIENT » (le tiers est le client) ; sinon les mots du libellé — → compte de contre-partie ; débit de la banque = encaissement, crédit = paiement ;
- un encaissement que la fiduciaire a passé **en ventes (3000-3499)** est appris en **1100 Débiteurs** (dans Time Billing la facture compte déjà le produit ; c'est aussi le seul compte que l'application accepte pour un paiement de client) ;
- règle par tiers = **compte choisi par plus de la moitié** des écritures de l'année la plus récente ; égalité → aucune règle ; le nombre est affiché dans « Tiers et règles » (« repris du grand livre 2025 de la fiduciaire — 11 écritures sur 12 dans ce compte ») ;
- un tiers du relevé est reconnu si tous ses mots sont dans le tiers du grand livre, ou (nouveau) si le tiers du grand livre, plus court, est tout entier dans son nom (« Swissfictel » ↔ « Swissfictel (Schweiz) AG », mot d'au moins 4 lettres exigé) ;
- les règles s'appliquent **d'office** : à chaque import, et dès le dépôt du grand livre aux mouvements déjà importés non classés ou seulement proposés (jamais à un classement fait à la main, jamais par-dessus une règle déjà posée) ;
- **incohérences** (même tiers vers plusieurs comptes) listées avec le nombre d'écritures par compte et la règle retenue ou « aucune règle reprise ».

**Corrections demandées** : ESTV / AFC fédérale + TVA/MWST/décompte/Abrechnung → **2200 d'office** (deux règles, motif limité à 200 caractères) ; ESTV seule → 2200 proposé ; impôt anticipé / Verrechnungssteuer / droit de timbre → 2206 proposé ; AFC cantonale inchangée (2208). **2200 utilisé** (les bases existantes sont mises à jour au démarrage si le compte est encore celui d'origine). IJM / Krankentaggeld / perte de gain maladie → **5740** (ajouté au plan) ; LAA garde SUVA/LAA/UVG/assurance-accidents (5730). 33 règles de base.

## Ce qui n'est pas lu (ou pas garanti)
- Compte bancaire numéroté hors 10xx ; contre-partie « div. » ou multiple (ignorée).
- Libellé si long qu'il déborde sur la colonne Contre-partie : l'écriture est lue sans contre-partie (comptée dans `ecritures_avec_contrepartie`).
- Solde sans suffixe sur la toute première écriture d'un compte qui a un solde d'ouverture non imprimé : ouverture non déduite (le compte apparaîtra « en écart »).
- Bilan D/C à deux colonnes (exercice + précédent) : prévu par le code, non testé. Déclaration d'impôt (`pdf_mot_hors_page`) : non traité.
- Libellés d'autres formes que les trois relevées : les mots du libellé servent de tiers (moins sûr).

## Essai sur les vrais fichiers (superviseur)
`/root/venvs/rc25-test-venv/bin/python -I outils/essai_anterieur.py GL.pdf BILAN.pdf [--poppler]` — **comptages seulement** (jamais un montant, une date, un libellé, un numéro de compte ni le nom du fichier) : comptes, écritures, non comprises par raison, écarts par code, anomalies (`ouverture_deduite`, `report_different`…), formes de libellés bancaires, tiers distincts / un seul compte / majoritaire / sans règle ; pour le bilan : forme D/C, sous-totaux, contrôle.
Attendu sur le vrai grand livre : 28 comptes, 0 ligne non comprise, 0 compte en écart (sinon envoyer les comptages).

## Tests
- Nouveau `tests/test_fin_annee_rc54_gl.py` : **26 tests OK** (lecture, sens, pièce et libellé recollés, contre-parties, totaux et écart signalé, reports, ouverture déduite / imprimée, diagnostic sans valeur ; bilan D/C, perte, écart, soldes d'ouverture 2026 ; règles apprises, compte majoritaire avec nombre, encaissements → 1100, dépôt après relevé, humain prioritaire, désactivation, écran « Tiers et règles » ; ESTV/AFC, IJM/LAA, mise à jour d'une base existante ; outil d'essai sans valeur).
- Les mêmes 26 tests sur le code de départ (HEAD 36e174e, `git archive` dans `journaux/fonc/rc54-gl-base-36e174e`) : **26/26 échouent** (`journaux/fonc/rc54-gl-preuve-base-echecs.txt`).
- Tests existants adaptés (changements voulus, commentés « BILL-RC54-GL ») : 2200 utilisé et 1170 seul « non utilisé » (`test_fin_annee_comptes`, `test_fin_annee_grandlivre`), 33 règles, texte de l'écran Plan comptable, IJM 5740, règles du grand livre appliquées dès le dépôt (`test_fin_annee_rc54_classement`), plan fictif à 81 comptes (`test_fin_annee_perf`), répétition rc52 en **échec attendu** avec sa raison (`test_rc52_repeter_migration`, comme rc51).
- Suite complète `run_tests_parallel.py -j 2` : **2315 tests, 0 échec, 9 échecs attendus** (les 7 d'avant + les 2 de la répétition rc52) — `journaux/fonc/rc54-gl-suite-2.txt`.

## À faire valider
1. Encaissement passé en ventes par la fiduciaire → règle vers 1100 Débiteurs.
2. Règle seulement si un compte a plus de la moitié des écritures (sinon aucune, incohérence listée).
3. Reconnaissance par nom court du grand livre (mot d'au moins 4 lettres).
4. Dépôt du grand livre : classement immédiat des mouvements non classés ou seulement proposés.
5. 1170 (impôt préalable) laissé « non utilisé » (méthode du taux de la dette fiscale nette présumée) — à confirmer avec la fiduciaire ; société assujettie (2200) à faire confirmer par le propriétaire (la note du 18/11 disait « non assujettie »).
6. Répétition de migration rc52 déclarée « échec attendu » ; une répétition rc53 → rc54 reste à écrire pour la release.
