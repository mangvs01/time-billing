# PLAN-FIN-ANNEE — projection de fin d'année : bénéfice, impôt, trésorerie (Time Billing)

Mission BFA1-PLAN, 18/11/2026. **Plan seulement : aucun code, aucune donnée réelle, aucune base touchée.** Base = production 9.2-rc46 (`c1aa397`), branche `campaign/billing-fin-annee`.

Convention : **[S]** = à confirmer par la fiduciaire avant d'être présenté comme juste. **[E]** = estimation (le chiffre sort d'un calcul simplifié, jamais d'une taxation). Aucune règle fiscale n'est inventée : chaque règle citée donne sa base légale ; ce que je ne peux pas citer avec certitude est un **paramètre saisi** (avec date de saisie et source), pas une constante du programme.

Demande du propriétaire (18/11) : un endroit dans Time Billing avec la projection du bénéfice de la boîte et de l'impôt à venir, **compte UBS seulement**, une sorte de bilan / grand livre prévisionnel pour extrapoler l'impôt, des suggestions d'optimisation, une version finale avec **relevés importables**. Réponses : SA ou Sàrl (comptabilité complète, travaux en cours au bilan) ; contenu = bénéfice + impôt prévus, simulateur « et si » (rachat 2e pilier, 3e pilier A, salaire/dividende, achat, report de facture), réserve d'impôt, trésorerie 3-6 mois + calendrier (TVA, acomptes, déclaration, 3e pilier).

---

## 0. Ce que j'ai lu, en trois lignes

- **Time Billing** : Flask monolithique (`app/app.py`, 2 400 lignes), SQLite, Python 3.12, dépendances figées (`flask, openpyxl, reportlab, gunicorn`), migrations additives au démarrage (`ensure_column`, `CREATE TABLE IF NOT EXISTS`), un seul émetteur, un seul utilisateur, tests `unittest`. Il connaît déjà : mandats (tarif, TVA, jours commandés), heures (`entries`), factures émises (`invoices` + lignes manuelles, avoirs, factures historiques validées), TVA par facture (taux), prévision du carnet de commandes (`app/forecast.py`, HT), **calendrier fiscal** (`app/donnees_calendrier/echeances.json`, périodicité TVA en réglage), **référence de paiement unique par numéro** (BQR9 : `qr_bill.payment_reference`). Il **ne suit pas les paiements** (dit en toutes lettres dans `calendar_service.py`), n'a aucune notion de compte bancaire, de plan comptable, de bilan, d'impôt.
- **Akin Finances** (`finances-ingest`, 5 350 lignes, bibliothèque standard, Python 3.9+, aucun réseau) : analyseurs camt.053 / CSV / OFX / PDF, dédoublonnage, contrôle d'intégrité des soldes, catégorisation par règles déclaratives, récurrences, prévision de trésorerie 12 mois (scénarios normal/prudent), schéma SQLite, jeux fictifs. Écrit pour des finances **privées** : catégories de ménage, pas de plan comptable, pas de factures.
- **Conséquence** : le nouveau module est un **ajout** (nouvelles tables, nouveaux écrans, nouveaux fichiers `app/fin_*`) ; il **lit** les données de facturation, ne les modifie jamais, ne change ni numérotation, ni TVA, ni contrôles, ni PDF. Éteint par défaut (drapeau `FIN_ANNEE_ENABLED`, comme `QR_BILL_ENABLED`) : drapeau absent = l'application reste octet pour octet celle de rc46.

---

## 1. Ce que voit le propriétaire

Un nouvel onglet **« Fin d'année »** (menu latéral), avec cinq pages. Tout en français, montants en CHF, chaque chiffre cliquable jusqu'à sa source (facture, ligne du relevé, règle). **Tous les chiffres ci-dessous sont FICTIFS.**

### 1.1 Page « Vue d'ensemble » (l'écran qui répond à la demande)

> **Exercice 2026 — situation au 18 novembre, projection au 31 décembre** — *estimation, pas une taxation* [E]
>
> | | Réel au 18/11 | Reste à venir (projection) | Fin d'année prévue |
> |---|---:|---:|---:|
> | Produits (honoraires HT) | 214 000 | 31 000 | **245 000** |
> | dont factures déjà émises | 214 000 | — | |
> | dont travaux en cours à facturer (heures non facturées, au coût) | — | 9 600 | |
> | dont mandats à venir (carnet de commandes) | — | 21 400 | |
> | Charges (salaires + charges sociales, loyer, assurances, informatique, frais) | 148 500 | 21 500 | **170 000** |
> | **Bénéfice avant impôt** | 65 500 | 9 500 | **75 000** |
> | Impôt estimé (fédéral + canton/commune + capital) [S] | | | **≈ 16 400** |
> | **Bénéfice après impôt** | | | **≈ 58 600** |
>
> **Réserve d'impôt conseillée : 16 400 CHF** — déjà mise de côté : 6 000 (acomptes versés) — **reste à provisionner : 10 400**.
> **Trésorerie (compte UBS)** : 83 700 CHF aujourd'hui → 71 200 au 31/12 (scénario prudent : 58 900).
> Bandeau permanent : « Ces chiffres sont une projection. La comptabilité officielle et la déclaration restent celles de la fiduciaire. »

Sous le tableau : trois pastilles d'alerte (ex. « 3 paiements UBS non rapprochés », « un relevé manque : octobre », « taux d'impôt non saisi — chiffre d'impôt indicatif »).

### 1.2 Page « Relevés UBS » (import)

Bouton « Importer un relevé » (fichier camt.053 conseillé ; CSV UBS accepté). Après envoi : « 87 mouvements lus, 3 déjà connus ignorés, 84 nouveaux. Soldes : ouverture 41 250,00 + mouvements = clôture 83 700,00 → **cohérent au centime** ». Puis une liste **à valider** : mouvements non reconnus avec une proposition (« UBS Business-Paket → 6570 Frais bancaires ? »), boutons Accepter / Changer. Une correction crée une règle (« toujours classer *Swisscom* en 6510 Télécom ? »).

### 1.3 Page « Paiements et factures » (rapprochement)

Liste : « Encaissement 12 400,00 du 04/11 de *Client Test SA* → facture **2026-31** (12 400,00, émise le 03/10) — rapproché automatiquement (montant exact + numéro dans le message) ». Cas douteux : « 3 factures de 4 800 pourraient correspondre → choisir ». Totaux : débiteurs ouverts, retards de paiement (« 2026-28 : 21 jours de retard »).

### 1.4 Page « Grand livre, bilan, résultat prévisionnels »

Grand livre par compte (plan comptable PME, numérotation indicative [S]), chaque ligne marquée **Réel** (vient d'un relevé ou d'une facture émise) ou **Prévu** (vient de la projection). Bilan et compte de résultat prévisionnels au 31/12, avec **travaux en cours** (1280 indicatif [S]) et **impôts courus** au passif. Export Excel/CSV pour la fiduciaire (même principe que l'export Google Sheet existant).

### 1.5 Page « Impôt »

Les paramètres en haut (canton, commune, **taux saisi d'après le dernier avis de taxation** ou barème choisi [S], acomptes déjà payés, capital et réserves), puis le détail du calcul pas à pas (bénéfice comptable → corrections → bénéfice imposable → impôt fédéral → impôt cantonal/communal → impôt sur le capital → moins acomptes → **reste à payer**). Chaque ligne cite sa base légale et porte [E] ou [S].

### 1.6 Page « Et si ? » (simulateur) et « Trésorerie et calendrier »

- **Simulateur** : curseurs/cases, résultat immédiat « avant / après » (bénéfice, impôt de la société, trésorerie au 31/12, effet sur le privé **seulement si le taux marginal privé est saisi**). Exemple : « Rachat 2e pilier de 20 000 → **déduction personnelle** de l'assuré (le propriétaire) : effet sur son impôt privé **seulement si son taux marginal est saisi** (ex. taux saisi 30 % → ≈ −6 000, fictif) ; **effet sur le bénéfice de la société : aucun** par défaut ; trésorerie de la société inchangée (le rachat est payé par l'assuré, ou par la société comme avance/rémunération selon sa décision, à comptabiliser autrement) ; **à valider par la fiduciaire** [S]. Cas particulier, présenté **à part** et jamais par défaut : une **contribution extraordinaire de l'employeur** (réserve de cotisations d'employeur) finance le rachat → charge de la société, sous réserve de l'**égalité de traitement** et du **règlement de la caisse** [S]. Voir § 4 ».

> **[S] Note du superviseur (18/11, intégrée au plan)** : un rachat dans la caisse de pension est d'abord une **déduction PERSONNELLE de l'assuré** ; la contribution extraordinaire de l'employeur est un **cas particulier** (égalité de traitement, règlement de la caisse). L'exemple qui montrait le rachat comme une charge de la société (« −20 000 de charge, impôt société ≈ −3 100 ») est donc **retiré** : il présentait le cas particulier comme la règle. À faire confirmer par la fiduciaire avant tout affichage de chiffres.
- **Trésorerie 3-6 mois** : courbe du solde UBS (réel puis prévu), point bas, **marge de sécurité** (par défaut : 3 mois de charges fixes), scénarios normal/prudent (comme `budget_previsionnel.py`). **Calendrier** : TVA (selon la périodicité réglée), acomptes d'impôt, dépôt de la déclaration, versement 3e pilier A avant le 31/12, avec montant estimé quand on sait le calculer.

---

## 2. Données

### 2.1 Principe d'architecture

- **Nouvelles tables seulement** (migration additive, aucune colonne existante modifiée), préfixe `fin_`. Les tables de facturation sont **lues**, jamais écrites par ce module.
- **Même base ou base séparée ?** Recommandation : **un fichier SQLite séparé** `/data/fin-annee.db` (même volume, même propriétaire uid 10001, `umask 077`), pour que (a) l'application reste intacte si le fichier est absent, (b) la politique de sauvegarde/suppression des données bancaires se décide indépendamment (§ 5), (c) la restauration existante (`restore_service`) ne puisse pas écraser ou mélanger des données bancaires. Les liens vers les factures se font par numéro de facture (`invoices.number`) et `invoices.id`, sans clé étrangère entre fichiers. → **question Q3**.
- **Montants en centimes entiers** (comme Akin), jamais de flottant. Les montants de facturation de Time Billing sont calculés en `Decimal` (`billing_rules.amounts`) : on réutilise cette fonction pour que le total d'une facture dans le module soit **identique au centime** à celui du PDF (test dédié).

### 2.2 Import UBS : camt.053 en priorité, CSV en repli

- **camt.053** (ISO 20022) : c'est le format qui porte la **référence structurée** (QRR 27 chiffres / SCOR) et les soldes d'ouverture/clôture au centime, donc le contrôle d'intégrité et le rapprochement automatique. UBS le propose en e-banking (téléchargement « camt.053 »). Les détails exacts de l'export UBS (versions, champs remplis) **ne sont pas connus d'ici** : à vérifier sur **un vrai fichier**, voir « Limites » et Q1.
- **CSV UBS** : repli, via un **profil** JSON (colonnes, séparateur, format de date, décimal) que le propriétaire/Claude ajuste sans toucher au code (mécanisme `profils.py` d'Akin). Sans colonne de solde, le relevé est « non vérifiable » : on exige alors les soldes d'ouverture/clôture saisis à la main.
- **Un seul compte** (UBS entreprise) au départ ; le schéma garde `compte_id` pour ne pas se fermer la porte (deuxième compte, devise EUR : hors périmètre, refus explicite plutôt que conversion inventée).
- **Contrôles à l'import** (repris d'Akin) : somme des mouvements = variation de solde au centime ; chaîne des soldes entre relevés successifs (clôture N = ouverture N+1) ; dates dans la période ; une seule devise ; fichier rejeté en entier si le contrôle échoue (rien n'est écrit à moitié). Messages d'erreur **sans libellé, montant ni IBAN**.
- **Idempotence** : redéposer le même fichier (SHA-256) ne crée rien ; un export qui recoupe un mois déjà importé n'ajoute que les mouvements nouveaux.

### 2.3 Dédoublonnage

Clé = compte | date | montant | libellé nettoyé | référence, plus un **rang d'occurrence** (deux paiements identiques le même jour restent deux lignes) — logique `dedup.py`/`normalisation.py` d'Akin, reprise telle quelle. Pour camt.053, on ajoute l'**identifiant propre à la banque** (`AcctSvcrRef`/`EndToEndId`) comme clé forte **quand il est présent et stable** (à vérifier sur un vrai fichier UBS ; Akin l'ignore volontairement pour la déduplication, ce qui est le choix prudent par défaut). **Rien n'est supprimé** : les doublons possibles sont signalés, l'humain tranche.

### 2.4 Rapprochement automatique paiements ↔ factures

Ordre de décision (le premier critère suffisant gagne ; chaque rapprochement garde son « pourquoi », sa confiance, et reste **annulable**) :

1. **Référence de paiement** : pour chaque facture émise, calculer `qr_bill.payment_reference(numéro, qr_iban)` (SCOR ou QRR) et chercher cette référence dans les mouvements. **BQR9 garantit l'unicité** de cette référence par numéro : c'est exactement ce qui rend ce critère sûr (une référence = une facture). Calcul en sens direct (facture → référence), jamais en inversant les chiffres.
2. **Numéro de facture dans le message** (`AAAA-N`, regex) **et** montant égal au TTC (ou au net après avoir imputé un avoir).
3. **Montant exact + contrepartie ressemblant au client + date dans une fenêtre** (délai de paiement du réglage `cal_paiement_jours`) → **proposition**, pas rapprochement automatique ; si plusieurs factures de même montant : choix humain.
4. **Paiements partiels, groupés (un virement pour deux factures), écarts de frais bancaires** : proposés avec le reste ouvert ; jamais d'arrondi silencieux.

> ⚠ **Point d'attention honnête** : en production, `QR_BILL_ENABLED` est **absent** (QR-facture éteinte) : les factures actuelles n'ont **pas** de bulletin QR, donc les clients ne paient pas avec la référence. Aujourd'hui le critère 1 ne servira pas ; ce seront les critères 2-3 (numéro dans le message, montant, nom). Allumer la QR-facture (décision séparée, déjà documentée dans `docs/QR-FACTURE.md`) fera passer le rapprochement à « presque 100 % automatique ». Ce plan ne l'allume pas.

Résultat : table `fin_rapprochement(mouvement, facture, montant_affecte, methode, confiance, par, date)`. Sert à : débiteurs réels (factures **encaissées** vs seulement émises), encaissements prévus (délai moyen constaté par client), et TVA à l'encaissement (§ 3.5).

### 2.5 Catégorisation en comptes du plan comptable PME suisse

- **Plan comptable** : jeu de départ (table `fin_compte`) inspiré du **plan comptable général PME suisse** (classes 1 à 9 : actifs, passifs, produits, charges de matériel/prestations de tiers, personnel, autres charges d'exploitation, résultat financier/hors exploitation, impôts). **Les numéros exacts sont indicatifs [S]** : la fiduciaire a probablement son propre plan ; on prévoit donc **l'import du plan de la fiduciaire (CSV)** et un champ « compte fiduciaire » pour l'export. Aucun numéro n'est figé dans le code, tout est dans un fichier de données versionné (comme `echeances.json`).
- **Règles** (reprise de `categorisation.py` : règles déclaratives `qr | marchand | regex | mot_cle`, priorité, sens débit/crédit, bornes de montant, exceptions « sauf ») mais **le jeu de règles est refait pour une société** : catégories → comptes (loyer → 6000, assurances → 63xx, télécom/informatique → 65xx, frais bancaires → 6940, salaires versés → 5xxx, caisses sociales → 57xx, TVA payée à l'AFC → 22xx, acomptes d'impôt → compte d'impôts/passifs, transferts privés → compte courant de l'actionnaire, etc. [S]). Les règles d'Akin (courses, streaming, santé…) **ne servent à rien** ici : seul le moteur est copié.
- **Apprentissage des corrections** : quand le propriétaire change une catégorie, l'application **propose** une règle (`proposer_regle` d'Akin) qu'il accepte ou non ; jamais de règle créée seule. Pas d'IA : règles + mémoire des contreparties déjà corrigées (« cette contrepartie a été classée 6510 trois fois → proposer la règle »). **Aucune IA en ligne**. (Akin prévoit une IA *locale* optionnelle : on **ne la reprend pas** — pas de GPU/modèle sur ce serveur, et c'est inutile pour un seul compte.)
- **Cas qui exigent l'humain** (jamais classés seuls) : virements vers/depuis le propriétaire (salaire ? dividende ? remboursement de frais ? prêt de l'actionnaire ? → implications fiscales différentes, § 4), grosses dépenses uniques (charge ou investissement ?), TVA, impôts.

### 2.6 Écritures du grand livre prévisionnel

Un grand livre à **partie double** (chaque écriture = débit/crédit équilibrés, contrôle bloquant) alimenté par quatre sources, chacune étiquetée :

| Source | Écriture | Statut |
|---|---|---|
| **Mouvement UBS** catégorisé | UBS (1020) ↔ compte de charge/produit/passif | **Réel** |
| **Facture émise** (`invoices` status `issued`, + avoirs, + factures historiques validées) | Débiteurs (1100) / Honoraires (3xxx) + TVA due (22xx) à la **date de facture** (`rules.doc_date`) ; encaissement = écriture bancaire rapprochée | **Réel** |
| **Heures non facturées** (`entries` hors annexes de factures émises) | **Travaux en cours / prestations non facturées** (actif, 1280 [S]) / variation des travaux en cours (produit) | **Prévu** |
| **Charges récurrentes détectées** (module `recurrences.py` d'Akin, 7/30/90/365 j) et **échéances saisies** (assurances, leasing, 3e pilier…) | Charge / UBS aux dates attendues jusqu'au 31/12 | **Prévu** |
| **Carnet de commandes** (`forecast.build`, solde de bon de commande réparti sur les mois restants) | Facturation prévue → débiteurs/honoraires | **Prévu**, déclaré comme tel |

**Travaux en cours — règle de valorisation** (CO art. 960c : les prestations de services non encore facturées s'évaluent au **coût d'acquisition ou de revient**, ou à la valeur de réalisation nette si elle est inférieure [S]). Conséquences à dire clairement :
- le **bilan** valorise au **coût** (paramètre « coût horaire de revient », saisi ; **défaut 0 = prudent, aucun bénéfice latent**) ;
- la **valeur de vente** (heures × tarif du mandat) est affichée **à part, pour information et pour la trésorerie**, jamais comptabilisée comme produit ;
- si le propriétaire est payé par la société, le coût horaire de revient inclut son salaire/charges ; la décision de la méthode est **fiduciaire [S]** (→ Q2).
- Les heures facturées dans une facture **brouillon** restent des travaux en cours (un brouillon n'est pas un produit).

**TVA dans le grand livre** : la TVA est un **compte de passif**, pas un produit. Le taux vient de la facture (`invoices.vat`), jamais d'un taux codé. La **méthode** (convenue = TVA due à la facturation ; reçue = TVA due à l'encaissement, LTVA art. 40) n'est pas stockée dans Time Billing : **réglage à saisir** (« méthode de décompte TVA »), aussi **taux forfaitaires/dette fiscale nette** si c'est le cas [S]. Le module ne calcule le décompte TVA qu'à titre **informatif** ; il ne remplace pas le décompte officiel.

**Bilan et compte de résultat prévisionnels** (au 31/12) : calculés **uniquement** depuis le grand livre (aucun chiffre saisi à part, sauf les soldes d'ouverture ci-dessous) ; actif = passif contrôlé au centime ; présentation selon la structure minimale du CO (art. 959a bilan, 959b compte de résultat, structure en comptes de la classe), **sans prétendre être les comptes annuels** (CO art. 957 ss restent la responsabilité de la fiduciaire/société).
- **Soldes d'ouverture** (au 01/01) : le module ne peut pas les deviner. Ils sont **saisis une fois** (ou importés du bilan de clôture N-1 fourni par la fiduciaire, CSV) : capital-actions/capital social, réserves, report à nouveau, débiteurs/créanciers ouverts, provisions, etc. **Sans soldes d'ouverture, le bilan n'est pas affiché** (le résultat l'est, marqué « sans bilan d'ouverture »). → Q4.

**Réel à date + projection** : la bascule est la **date du dernier relevé importé** (pas la date du jour, pour ne pas projeter par-dessus des mouvements pas encore importés). Un bandeau dit « réel jusqu'au 31/10 (dernier relevé), projection ensuite ».

---

## 3. Impôt

> Rappel : **estimation**, jamais une taxation. Le programme calcule avec des **paramètres saisis** ; toute constante légale citée ci-dessous est reprise dans un fichier de données `app/donnees_fiscales/` (comme `donnees_calendrier/`), avec source, date de revue et statut `confirme | a_verifier`, et un bandeau « données non revues » tant que la fiduciaire ne les a pas relues.

### 3.1 Bénéfice imposable estimé

Bénéfice comptable prévisionnel (§ 2.6) **+ corrections fiscales** saisies/proposées : charges non admises (amendes, prestations appréciables en argent à l'actionnaire — « distribution cachée de bénéfice », LIFD art. 58 al. 1 let. b [S]), amortissements et provisions **au-delà** de ce qui est admis (LIFD art. 62-63, notice AFC sur les amortissements [S]), **− report de pertes** des exercices précédents (LIFD art. 67, sept exercices [S]). Les corrections sont des **lignes saisies**, par défaut à zéro, étiquetées « proposé : à confirmer » ; le module n'en invente aucune.

### 3.2 Impôt fédéral direct

**8,5 % du bénéfice net** (LIFD art. 68), le bénéfice net étant **après déduction de l'impôt lui-même** (les impôts sont une charge justifiée par l'usage commercial, LIFD art. 58-59 [S]). Donc, pour un bénéfice **avant** impôts *B* et un impôt fédéral seul : `IFD = 8,5 % × (B − IFD)` ⇒ `IFD = B × 8,5 / 108,5` (≈ 7,83 % de *B*). **Quand l'impôt cantonal/communal est aussi déductible (c'est le cas général), les deux se calculent ensemble** : le module résout le système d'équations (itération jusqu'à stabilité au centime), au lieu d'appliquer un taux « tout fait ». Exemple fictif : *B* = 75 000 ; taux cantonal/communal **saisi** 12,0 % du bénéfice après impôts → IFD + ICC = 16 000 environ (le chiffre exact dépend du taux saisi). Tout cela [E] [S].

### 3.3 Canton et commune : paramétrés, jamais codés

Deux modes, au choix du propriétaire :
1. **Taux saisi d'après le dernier avis de taxation** (recommandé : c'est le chiffre le plus proche de la réalité). Le module demande : « taux d'impôt sur le bénéfice, cantonal + communal, en % de quoi ? » avec les deux libellés possibles — **sur le bénéfice avant impôt** ou **après impôt** — car les avis ne le présentent pas tous pareil ; le calcul s'adapte à la base choisie.
2. **Barème du canton choisi** : un fichier de données par canton (taux de base, coefficients cantonal/communal, éventuelle progressivité selon rendement du capital/limites), **chaque ligne avec sa source officielle** (loi cantonale, barème de l'administration cantonale). **Au démarrage : un seul canton rempli** (celui de la société, le calendrier existant est déjà « GE » — à confirmer, Q5) ; les autres cantons ne sont pas inventés : « barème non disponible, saisir un taux ».

La **LHID** (loi fédérale d'harmonisation) fixe les principes (objet et calcul du bénéfice net imposable des personnes morales, art. 24 ss ; capital propre, art. 29 ss [S]) mais **laisse les taux aux cantons** : aucun taux cantonal ne vient de la loi fédérale.

### 3.4 Impôt sur le capital

Pas d'impôt fédéral sur le capital ; impôt **cantonal/communal** sur le capital propre (capital-actions + réserves + part du bénéfice reporté, LHID art. 29 ss [S]). Taux **par mille**, saisi (ou barème du canton), parfois avec **imputation de l'impôt sur le bénéfice** sur celui du capital selon le canton [S]. Entrée : le capital propre **à la clôture** vient du bilan prévisionnel (§ 2.6), avec possibilité de forcer la valeur saisie. Il est **affiché séparément** de l'impôt sur le bénéfice.

### 3.5 Acomptes déjà payés et reste à payer

- Les **acomptes** sont **repérés automatiquement** dans les mouvements UBS (virements vers l'administration fiscale, règle de catégorisation → compte « acomptes d'impôt ») **et** saisissables à la main ; chaque acompte est lié à son mouvement (traçabilité).
- `reste à payer = impôt estimé de l'exercice − acomptes versés au titre de cet exercice`. Si négatif : « crédit à recevoir / à compenser » (jamais présenté comme acquis).
- **Dates** : échéances d'acomptes et de dépôt de la déclaration varient par canton ; elles vont dans le calendrier existant (`echeances.json`, déjà prévu « à revoir chaque année », source + statut) et **ne sont jamais codées** [S].
- **Intérêts** (moratoires, rémunératoires) : hors périmètre v1, **non calculés** (dit à l'écran).

### 3.6 Réserve d'impôt dans le bilan prévisionnel

L'impôt estimé de l'exercice est une **charge de l'exercice** et un **passif** (« impôts courus » : compte de régularisation/provision, CO art. 960e sur les provisions, art. 958b sur la délimitation périodique [S]), réduit par les acomptes versés. La « réserve d'impôt à mettre de côté » affichée sur la Vue d'ensemble = impôt estimé − acomptes déjà versés (information de **trésorerie**, pas une écriture).

### 3.7 Ce qui est volontairement hors périmètre

Impôt anticipé et retenues sur dividendes (affichés dans le simulateur seulement, § 4), TVA exacte, impôts du propriétaire **personnel** (seulement un effet indicatif si un taux marginal est saisi), sociétés à plusieurs établissements/cantons (répartition intercantonale), taxation d'office, prix de transfert, réductions de la réforme (patent box, R&D) : **non traités**, mention explicite si le cas se présente.

---

## 4. Optimisations proposées

Principe : le module **chiffre des scénarios légaux et courants**, jamais n'agit sur la comptabilité réelle, **n'écrit rien dans le grand livre** (les scénarios vivent dans une table à part `fin_scenario`, supprimable), et chaque fiche porte : *conditions*, *ordre de grandeur calculé avec les paramètres saisis*, *risques*, *« À valider par la fiduciaire »*. Rien d'illégal, rien qui fausse la comptabilité : **aucune suggestion de déplacer un produit d'un exercice à l'autre pour réduire artificiellement le bénéfice**.

| # | Piste | Mécanisme et base | Conditions | Effet (ordre de grandeur) | Risques |
|---|---|---|---|---|---|
| 1 | **Rachat 2e pilier (LPP)** | **Cas général [S] : déduction PERSONNELLE de l'assuré** (le rachat est un versement de l'assuré, déductible de **son** revenu : LPP art. 79b ; LIFD art. 33 al. 1 let. d) ; **aucun effet sur le bénéfice de la société**. **Cas particulier, à part et jamais par défaut [S]** : contribution extraordinaire de l'**employeur** (réserve de cotisations d'employeur) qui finance le rachat → charge de la société, sous réserve de l'**égalité de traitement** entre assurés et du **règlement de la caisse**. | Lacune de prévoyance attestée par la caisse ; règlement le permettant ; **blocage des retraits en capital 3 ans après un rachat** (LPP art. 79b al. 3) ; pas d'échelonnement requis mais conseillé | Le module affiche **d'abord l'effet privé** (taux marginal saisi × montant) ; l'effet société n'apparaît que dans le **cas particulier** de la contribution d'employeur (impôt société × montant), présenté séparément, jamais additionné à l'effet privé sans le dire | Mauvaise lecture « personnel/société » (le piège : traiter le cas particulier de l'employeur comme la règle) ; liquidité ; blocage 3 ans ; refus de déduction si conditions non remplies |
| 2 | **3e pilier A** | Déduction **personnelle** du propriétaire (LIFD art. 33 al. 1 let. d ; OPP 3 art. 7) ; **sans effet sur le bénéfice de la société** | Plafond **saisi** (petit/grand 3a selon affiliation LPP), versement **avant le 31/12** ; justificatif | Effet privé seulement, taux marginal saisi | Ne pas confondre avec une économie de la société ; plafond change chaque année (non codé) |
| 3 | **Salaire vs dividende** | Salaire = charge de la société (réduit son bénéfice), soumis aux cotisations sociales et imposé au barème du revenu ; dividende = après impôt de la société, impôt **partiel** pour le détenteur de participation qualifiée (LIFD art. 20 al. 1bis ; LHID art. 7 al. 1, selon canton) [S], impôt anticipé 35 % (LIA) imputable/remboursable | Salaire **conforme au marché** : un salaire trop bas ou une distribution disproportionnée = risque de requalification (AFC, assurances sociales) ; décision d'assemblée générale pour le dividende (CO art. 660/671, Sàrl 798/801 [S]) ; réserves légales | Comparaison « coût total » société + privé sur taux **saisis** ; le module **n'affiche pas de gagnant** sans les taux privés | Requalification fiscale/AVS ; charges sociales (AVS/AI/APG/AC/LPP) à paramétrer ; disponibilité des réserves distribuables |
| 4 | **Achat / investissement** | Un achat **n'est pas** une charge entière : il est **activé** puis **amorti** (LIFD art. 62, taux admis de la notice AFC sur les amortissements [S]) ; la déduction de l'exercice = amortissement de l'année, pas le prix | Bien **utilisé pour l'activité**, facture et mise en service **dans l'exercice** ; achat qui a un sens commercial (pas d'achat « pour l'impôt ») | Écart **bénéfice** (amortissement) ≠ écart **trésorerie** (prix payé) : le simulateur montre les deux, avec un avertissement « vous dépensez 1 CHF pour économiser quelques centimes d'impôt » | Achat inutile ; amortissement excessif repris par l'AFC ; TVA (impôt préalable) à traiter [S] |
| 5 | **Report de facture** (voir 4.1) | **Ne réduit pas** le bénéfice d'une SA/Sàrl en comptabilité complète | — | **0 CHF d'effet sur le bénéfice**, effet de **trésorerie** (et TVA selon méthode) | Fausse impression d'économie ; irrégularité comptable si on ne comptabilise pas la prestation |
| 6 | **Amortissements/provisions admis** | Amortissements selon les taux admis, provisions justifiées (LIFD art. 62-63, CO art. 960e) [S] | Justification commerciale écrite ; cohérence avec les exercices précédents | Calculé depuis les actifs saisis | Reprise par l'AFC si excessif ; **jamais de « réserves latentes » inventées** |
| 7 | **Report de pertes** | Pertes des 7 exercices précédents déductibles (LIFD art. 67) [S] | Pertes **fixées dans une taxation** antérieure | Saisi | Montant à reprendre de l'avis de taxation, pas du module |
| 8 | **Frais professionnels oubliés** | Charges justifiées par l'usage commercial, **pièce justificative** (LIFD art. 59) | Pièces existantes, lien avec l'activité | Le module **liste les charges récurrentes détectées sans pièce / catégories vides** (« aucune charge de formation cette année ? »), sans en inventer | Déduction refusée sans justificatif ; frais privés déguisés |

### 4.1 Pourquoi le report de facture ne réduit pas le bénéfice (à expliquer à l'écran)

Une société en **comptabilité complète** comptabilise **selon la réalisation de la prestation, pas selon la date de la facture** (CO art. 958b, délimitation périodique ; travaux en cours évalués selon CO art. 960c [S]). Si le travail est **fait en 2026** mais **facturé en 2027**, le produit appartient quand même à **2026** : il apparaît en **travaux en cours** (au coût) ou en **prestation à facturer**. Reporter la facture ne change donc **pas** le bénéfice fiscal de 2026 (à la valorisation au coût près, § 2.6) : cela ne retarde que **l'encaissement** (trésorerie). C'est l'inverse de la situation d'un indépendant en comptabilité « à l'encaissement », qui n'est pas le cas ici (SA/Sàrl, CO art. 957 al. 2 [S]). Le simulateur le montre : curseur « reporter la facture 2026-33 de décembre à janvier » → bénéfice 2026 **inchangé**, trésorerie 31/12 **− montant**, ligne TVA selon la méthode.

**Effet TVA** (LTVA art. 40, naissance de la créance fiscale) [S] : **méthode convenue** → la TVA est due pour la période où la facture est **établie** : reporter la facture **déplace la TVA** au décompte suivant (et peut déplacer un paiement TVA de plusieurs mois) ; **méthode reçue** → la TVA est due à l'**encaissement** : reporter la facture ne change que la date d'encaissement attendue. Dans tous les cas, **reporter une facture dans le seul but d'une date de TVA n'est pas une optimisation fiscale de l'impôt sur le bénéfice**.

### 4.2 Garde-fous de ce chapitre

- Libellé fixe sur chaque fiche : « **Estimation — à valider par la fiduciaire. Ce n'est pas un conseil fiscal.** »
- Pas de classement « meilleure option » sans que les paramètres nécessaires (taux privé, plafond 3a, lacune de caisse) soient saisis : sinon « données manquantes ».
- Aucune suggestion « avancer une charge » (achat fictif), « antidater » (interdit par `issue_date_problem`/règles de facturation existantes) ni « décaler un produit » en comptabilité complète.
- Journal des scénarios joué par le propriétaire (qui a simulé quoi, avec quels paramètres) : sans montants bancaires.

---

## 5. Sécurité et vie privée

Les relevés UBS réels sont des **données de la société** (et indirectement des clients : noms de contreparties).

1. **Où** : uniquement sur le **serveur de production de Time Billing** (même hôte/volume que la base actuelle, `/data`). **Jamais** sur akin-core, jamais dans le dépôt Git, jamais dans une image Docker, jamais dans un environnement de recette ou une copie « clone isolé » **à moins que ce soit explicitement demandé** (le runbook de clone existant doit exclure `fin-annee.db`). Les jeux de test sont **fictifs** et générés dans un dossier temporaire.
2. **Journaux** : aucun libellé, montant, nom de contrepartie, IBAN dans les logs, la table `audit` existante ni les messages d'erreur (règle d'Akin : codes seulement, `JOURNALISATION.md`). Le journal du module ne contient que : date, action, compteurs, identifiant technique, empreinte du fichier. **Test dédié** qui injecte des données reconnaissables et vérifie leur absence des journaux (modèle `test_revue_confidentialite.py` d'Akin).
3. **Chiffrement** : TLS déjà devant l'application (Caddy). **Au repos** : droits `0600`, propriétaire uid 10001, `umask 077` (déjà appliqué par l'application) ; IBAN **jamais stocké en clair** (4 derniers caractères pour l'affichage, comme `iban_masque` d'Akin ; l'IBAN complet n'est conservé que s'il faut relier un compte, chiffré avec une clé hors base). Chiffrement du fichier lui-même : **dépend du disque du serveur** (chiffrement de volume) — état à constater, **non vérifié ici** ; si le disque n'est pas chiffré, option à décider (Q3) : chiffrer au niveau applicatif les colonnes sensibles (libellé, contrepartie) avec une clé dans l'environnement (jamais dans la base), au prix de recherches limitées.
4. **Fichier d'origine** : après lecture, le fichier déposé est **supprimé du répertoire de transit** ; on conserve **les mouvements + l'empreinte SHA-256 + les soldes**, pas le fichier brut (la source de vérité comptable est la banque/la fiduciaire). Dépôt : répertoire de transit privé (comme `import-staging`), taille limitée (50 Mo comme Akin), **XML sans DOCTYPE ni entités** (déjà dans `camt053.py`).
5. **Accès** : même connexion que l'application, nouvelle autorisation « Fin d'année » derrière le même `login_required` ; contrôle de même origine, CSP à nonce (existants). Pas de lien public, pas d'abonnement `.ics` pour les montants.
6. **Sauvegardes** : la sauvegarde quotidienne locale peut inclure `fin-annee.db` ; la **sauvegarde distante** (restic via rclone vers OneDrive, existante) **est chiffrée par restic** mais envoie les données à un hébergeur tiers : **à décider par le propriétaire** (inclure ou exclure `fin-annee.db`) → Q3. Recommandation : **inclure, car chiffrée côté client par restic**, et le dire dans le plan de sauvegarde ; sinon exclure explicitement dans `backup-offsite.sh`. Le plan **ne touche pas** aux scripts de sauvegarde (hors mission).
7. **Suppression** : bouton « Supprimer toutes les données bancaires importées » (double confirmation, écrit une ligne d'audit sans montant) ; la suppression d'un relevé retire ses mouvements et leurs rapprochements ; les copies de sauvegarde ont leur propre durée (rétention restic existante) — dit à l'écran. Pas de suppression « silencieuse » de la comptabilité de facturation (jamais touchée).
8. **Aucun envoi à un service externe** : pas d'IA en ligne, pas d'API bancaire (pas d'accès direct à UBS : import par fichier uniquement), pas de télémétrie, pas de CDN, pas de police web externe. Le conteneur n'a aucune dépendance réseau nouvelle (stdlib + librairies déjà figées). Un test statique vérifie l'absence d'import réseau dans `app/fin_*`.
9. **Revue indépendante** avant toute mise en production du lot qui manipule des relevés réels (lot 1) : revue de code adverse + vérification de l'absence de données dans les journaux.

---

## 6. Réutilisation d'Akin Finances : copie, adaptation, rien

Règle : **copie** dans `app/fin_annee/` (pas de dépendance croisée, pas d'import depuis `/root/akin-etape1-finances`) ; chaque fichier copié porte en en-tête son origine (chemin, date, empreinte) et **ses tests sont copiés avec lui**. Compatible Python 3.12 (Akin vise 3.9+, donc sans problème).

| Fichier Akin | Verdict | Détail |
|---|---|---|
| `modele.py` (Transaction, Releve, Controle) | **Copie + adaptation légère** | Garder centimes entiers, `cle_dedup`, `rang_jour`, `reference`/`type_reference`, `ref_banque`, `cle_externe`. Ajouter : `compte_comptable`, `source` (relevé/facture/projection), `statut` (réel/prévu). |
| `camt053.py` | **Copie quasi telle quelle** | Parseur XML sûr (DOCTYPE refusé, 50 Mo), versions .02-.08, soldes OPBD/CLBD, écritures groupées, QRR/SCOR (`Strd/CdtrRefInf`). **À adapter après lecture d'un vrai fichier UBS** : libellé (`Ustrd` vs `AddtlTxInf`), nom de la contrepartie, frais regroupés (écritures « Frais de compte »), version utilisée, présence de `EndToEndId`. Aujourd'hui testé sur des fixtures fictives seulement. |
| `csv_profil.py`, `profils.py`, `csv_bancaire.py`, `montants.py`, `normalisation.py` | **Copie + profil UBS** | Mécanisme « profil JSON » inchangé ; **écrire le profil UBS d'après un export réel** (colonnes, séparateur `;`, dates `JJ.MM.AAAA`, décimale, préambule). Préfixes de mode (`PREFIXES`) : à compléter pour les libellés UBS. Montants/dates : copie telle quelle (sans flottants). |
| `dedup.py` + `finaliser`/`cle_dedup` | **Copie telle quelle** | 22 lignes, logique éprouvée. |
| `stockage.py` (garde-fous de chemin, base) | **Adapter** | Reprendre `verifier_chemin_prive` (refuse un dépôt Git, un lien symbolique) ; schéma remplacé par `fin-annee.db`. |
| `categorisation.py` (moteur de règles, `proposer_regle`, `valider`, file « à valider ») | **Copie du moteur, jeu de règles à refaire** | Moteur identique ; **catégories = comptes du plan comptable** ; règles pour une SA (§ 2.5) ; **supprimer** `FournisseurIA` (pas d'IA). Ajouter le statut « confirmé par humain » sur chaque ligne. |
| `recurrences.py` | **Copie + adaptation** | Détection des charges récurrentes (périodes 7/30/90/365 j, tolérance 3 j, ≥ 3 occurrences) : très utile pour projeter loyer, assurances, abonnements. Adapter : **seuils sans notion de « dépense inhabituelle » de ménage**, alertes « loyer manquant ce mois ». |
| `prevision.py`, `budget_previsionnel.py` | **Reprendre l'idée, réécrire le contenu** | Garder : scénarios normal/prudent, marge de sécurité, point bas intra-mois, échéances saisies (`{date, libelle, montant, nature, recurrence}`). **Changer** : la prévision de revenus ne vient plus d'une « moyenne mobile » mais des **factures émises + encaissements attendus + carnet de commandes** ; les échéances incluent TVA/acomptes d'impôt/3e pilier. |
| `tableau_bord.py`, `rapport.py`, `classement.py`, `tresorerie_mensuelle.py` | **Ne pas copier** | Génèrent des pages HTML/Markdown autonomes pour le coffre ; Time Billing a son propre moteur de gabarits (`_ds.html`, CSP à nonce). Seule la **logique de comparaison mensuelle** est inspirante. |
| `ofx.py`, `pdf_*`, `ia_locale/`, `chaine_mensuelle.py`, `metriques.py`, `journal_import.py` | **Rien** (ou plus tard) | OFX/PDF hors demande ; IA locale refusée ; `journal_import.py` : reprendre l'idée (codes seuls), pas le fichier. |
| `schema.sql` | **S'inspirer, pas copier** | Garder : `releve` (contrôle, soldes, empreinte unique), `transaction` (identifiant unique, liens), triggers anti-suppression, `journal` sans donnée. Changer : plan comptable, écritures à partie double, rapprochement, scénarios. |
| `tests/` + générateur de fixtures | **Copier les tests des modules copiés + écrire** les jeux camt.053 fictifs d'une société (§ 7.3). |
| `../fiscal/akin_fiscal` | **Aucune reprise** | C'est un dossier de justificatifs **privé** (3a, frais médicaux). On reprend seulement le **principe** : « aucun plafond ni taux légal n'est codé, tout est saisi/daté ». |

**Limites connues et honnêtes** : Akin n'a **jamais vu** un export UBS réel (README : « aucun export réel n'a été vu », « détails normatifs camt.053 de mémoire, à confirmer sur les guides SIX/Swiss Payment Standards »). La première mission de code doit donc commencer par **un vrai fichier fourni par le propriétaire** (anonymisation inutile : il reste sur le serveur de production, voir § 5), sinon le parseur marche sur les fixtures et pas sur la réalité.

---

## 7. Lots, estimation, tests, risques, questions

### 7.1 Découpage en lots (chacun testable et livrable, éteint par `FIN_ANNEE_ENABLED`)

Estimation en **jours de travail agent** (implémentation + tests + revue), hors délais de validation du propriétaire/fiduciaire. Cumul indicatif ≈ **22-28 j**.

| Lot | Contenu | Livrable visible | Dépend de | Estimation |
|---|---|---|---|---|
| **F0 — Fondations** | Drapeau, schéma `fin_*` (fichier séparé), migration additive/retour arrière, page vide « Fin d'année », garde d'accès, journal sans donnée, test statique « aucun réseau » | Onglet (éteint par défaut) | — | 2 j |
| **F1 — Import UBS** | Copie `modele`/`camt053`/`montants`/`normalisation`/`dedup`, CSV + profil UBS, contrôle d'intégrité, import idempotent, écran « Relevés UBS » (résultat, rejets par code, suppression), fichier d'origine supprimé | Import d'un relevé, soldes cohérents | F0, **un vrai fichier UBS** | 4 j |
| **F2 — Rapprochement** | Table `fin_rapprochement`, règles 1-4 (§ 2.4), écran « Paiements et factures », débiteurs ouverts, retard réel, annulation d'un rapprochement | Factures encaissées vs émises | F1 | 3 j |
| **F3 — Plan comptable et catégorisation** | Plan comptable PME (données) + import du plan fiduciaire, moteur de règles copié, file « à valider », apprentissage par proposition de règle, comptes d'impôt/TVA/privé | Mouvements classés en comptes | F1 | 3 j |
| **F4 — Grand livre prévisionnel** | Partie double, écritures réelles (relevés, factures), soldes d'ouverture saisis, travaux en cours (heures non facturées au coût), récurrences, carnet de commandes, bascule réel/prévu, bilan et résultat prévisionnels, export Excel | **Bilan + résultat prévisionnels**, contrôle actif = passif | F2, F3 | 5 j |
| **F5 — Impôt** | Fichiers de données fiscales (sources, statut), bénéfice imposable, IFD, ICC par taux saisi, capital, acomptes détectés/saisis, reste à payer, réserve d'impôt, page « Impôt » avec détail et [S]/[E] | **Impôt estimé + réserve** | F4 | 4 j |
| **F6 — Trésorerie et calendrier** | Prévision 3-6 mois (normal/prudent, marge), point bas, intégration au calendrier existant (TVA par périodicité, acomptes, dépôt, 3e pilier) | Page trésorerie + échéances | F4, F5 | 3 j |
| **F7 — Simulateur et optimisations** | Table `fin_scenario`, fiches § 4 (rachat, 3a, salaire/dividende, achat, report de facture), avertissements, « données manquantes » | « Et si ? » | F5, F6 | 4 j |
| **F8 — Finition et mise en production** | Revue indépendante, recette sur copie **fictive**, documentation du propriétaire, procédure de déploiement et de retour arrière, décisions de sauvegarde | Version finale | tout | 3 j |

Chaque lot : migration additive testée dans les deux sens, rien dans les tables de facturation, **test d'empreinte** (`tests/test_empreinte_metier.py`, `golden_layout.json`) prouvant que factures, PDF et contrôles sont **identiques** drapeau éteint et drapeau allumé, puis déploiement par la procédure existante (hors mission).

### 7.2 Ordre conseillé et jalons de valeur

Valeur la plus rapide : **F0 → F1 → F4 (version minimale : réel + factures)** donne déjà « où en est le bénéfice » ; F5 ajoute l'impôt. F2/F3 peuvent se faire en parallèle sur des fichiers disjoints. Le simulateur (F7) vient en dernier : il dépend de paramètres fiscaux fiables.

### 7.3 Tests prévus (jeux FICTIFS camt.053)

- **Générateur de fixtures** (`tests/fixtures/fin_annee/`, script pur, aucune donnée réelle) : une société fictive « Société Test SA », IBAN fictifs à clé valide, 12 mois de camt.053 (versions .02 et .08), avec : encaissements QRR/SCOR/texte libre, paiements partiels et groupés, loyer/assurances/télécom récurrents, salaire et charges sociales, TVA payée, acomptes d'impôt, frais bancaires, virements « privés » ambigus, doublon bancaire, export qui recoupe, relevé dont les soldes ne bouclent pas, écriture au statut non `BOOK`, XML avec DOCTYPE, fichier trop gros, devise EUR.
- **Vérité calculée à la main** (`verite.json`, comme `verite.json` d'Akin) : soldes, totaux par compte, bénéfice, impôt pour des taux de test, **comparés au centime** ; aucun test ne recalcule avec la même fonction qu'il teste.
- **Intégrité** : ouverture + Σ = clôture ; chaîne des soldes ; fichier rejeté entier ; idempotence (rejouer = 0 ligne) ; recoupement ; **partie double équilibrée** sur tout le grand livre ; bilan actif = passif.
- **Rapprochement** : chaque règle 1-4 ; unicité de référence (BQR9) ; deux factures de même montant ; avoir imputé ; paiement partiel ; annulation.
- **Cohérence avec Time Billing** : total d'une facture du module = total du PDF au centime ; heures non facturées = `rules.contract(...)['unbilled_days']`, **sans écrire** dans les tables de facturation (comparaison d'empreinte avant/après).
- **Impôt** : cas réfléchi à la main (IFD seul = B×8,5/108,5 ; IFD + canton à taux saisi ; capital ; perte reportée ; acomptes > impôt ; bénéfice négatif → 0, jamais d'impôt négatif) ; **aucune constante légale hors du fichier de données** (test statique) ; paramètres manquants → « non calculable », pas 0.
- **Simulateur** : report de facture → bénéfice inchangé, trésorerie baissée ; achat → amortissement ≠ prix ; scénarios n'écrivent rien au grand livre.
- **Sécurité** : données reconnaissables absentes des journaux, de l'audit, des messages d'erreur et des fichiers temporaires ; permissions `0600` ; fichier d'origine supprimé ; aucun import réseau ; suppression totale.
- **Régression** : suite existante entière et empreinte de mise en page identiques, drapeau éteint.
- **Ce que les tests ne prouvent pas** : l'exactitude fiscale (c'est la fiduciaire) ni la lecture d'un vrai export UBS (premier test de F1 sur un vrai fichier).

### 7.4 Risques

| Risque | Gravité | Parade |
|---|---|---|
| Le propriétaire (ou un tiers) prend la projection pour une taxation | Haute | Bandeaux permanents, [E]/[S], pas d'« impôt à payer » sans « estimé », données fiscales avec statut de revue |
| Règles fiscales mal reprises (taux cantonaux, déductions) | Haute | Aucune constante codée ; fichiers de données sourcés et revus ; saisie du taux de l'avis de taxation par défaut ; revue fiduciaire avant F5 |
| Export UBS réel différent des fixtures | Moyenne | F1 commence par un vrai fichier ; profil CSV éditable ; rejet net plutôt qu'import partiel |
| Rapprochement erroné (mauvaise facture marquée payée) | Moyenne | Auto seulement sur référence/numéro+montant ; le reste = proposition ; annulable ; jamais de changement du statut de facture dans l'application |
| Mélange société/privé (salaire, dividende, 3a, rachat) | Moyenne | Séparation visuelle « effet société / effet privé » ; privé seulement avec un taux saisi |
| Soldes d'ouverture faux → bilan faux | Moyenne | Import du bilan N-1 de la fiduciaire ; contrôle actif = passif ; pas de bilan sans ouverture |
| Fuite de données bancaires (journaux, sauvegardes, clone de recette, déploiement) | Haute | § 5 ; exclusion du clone ; test de journaux ; décision explicite sur la sauvegarde distante |
| Complexité dans un `app.py` déjà de 2 400 lignes | Moyenne | Paquet `app/fin_annee/` + Blueprint, aucune modification du cœur hors le branchement du menu et du drapeau |
| Dérive du périmètre (multi-comptes, TVA complète, déclaration) | Moyenne | Hors périmètre écrit (§ 3.7) ; chaque ajout = nouvelle décision |
| Pas d'accès à la base de production dans cette mission | Info | Les ordres de grandeur du § 1 sont **fictifs** ; la cohérence avec les vraies données se vérifie en F4 sur copie |

### 7.5 Audit avant présentation (rappel des règles du propriétaire)

Ce plan est un **plan technique pour Time Billing**, hors Quran Kids et Foi & Sagesse : la règle d'audit religieux/contenu ne s'applique pas. **Aucune revue externe n'a été faite sur ce plan à ce stade** (ni ChatGPT, ni sous-agents) : à faire, si le propriétaire le souhaite, avant de lancer F0, avec en priorité la revue du chapitre fiscal par la **fiduciaire**.

### 7.6 Questions au propriétaire (5 au plus)

1. **Un vrai relevé UBS pour commencer ?** Pouvez-vous déposer **un** fichier camt.053 réel (et un CSV si vous n'avez pas le camt) directement sur le serveur de Time Billing quand le lot F1 démarre (jamais par e-mail ni sur akin-core) ? *Recommandation : oui, un mois récent suffit ; sans lui le lot F1 reste « jamais vu un vrai export ».*
2. **Valeur des heures non facturées au bilan.** Faut-il valoriser les travaux en cours **au coût** (le bilan ne montre alors presque pas de bénéfice latent) avec un coût horaire que la fiduciaire vous indique, ou à zéro tant que la fiduciaire n'a pas tranché ? *Recommandation : défaut « zéro, prudent » + coût saisi une fois la méthode confirmée par la fiduciaire ; la valeur de vente reste affichée à part.*
3. **Sauvegardes des données bancaires.** Le fichier `fin-annee.db` doit-il être inclus dans la **sauvegarde distante** (chiffrée par restic, mais hébergée chez OneDrive) ? Et le disque du serveur est-il chiffré ? *Recommandation : base séparée ; sauvegarde locale oui ; sauvegarde distante **oui** (chiffrée côté client) sous réserve que le disque soit chiffré, sinon chiffrement applicatif des libellés.*
4. **Bilan d'ouverture et fiduciaire.** Pouvez-vous fournir (ou faire fournir par la fiduciaire) **le dernier bilan de clôture**, le **plan comptable de la fiduciaire** et **le dernier avis de taxation** (taux cantonal/communal, capital imposable, acomptes) ? *Recommandation : oui, c'est la condition pour un bilan et un impôt crédibles ; sans eux, on livre seulement le résultat prévisionnel et un impôt « indicatif ».*
5. **Canton et commune de la société, et méthode TVA.** Quel canton/commune (le calendrier actuel est réglé sur **Genève** — à confirmer pour la société, qui n'est pas forcément celle du propriétaire privé) ? Méthode TVA **convenue** ou **reçue**, décompte trimestriel ou semestriel, méthode effective ou taux de la dette fiscale nette ? *Recommandation : on remplit **un seul** canton au début (celui de l'avis de taxation) ; les autres = taux saisi.*

---

## Annexe A — Bases légales citées (à faire relire, [S])

LIFD (loi sur l'impôt fédéral direct, RS 642.11) : art. 20 al. 1bis (dividendes), 33 al. 1 let. d (déductions 2e/3e piliers), 57-59 (bénéfice net, charges justifiées), 58 al. 1 let. b (prestations à l'actionnaire), 62-63 (amortissements, provisions), 67 (pertes), 68 (taux 8,5 %). LHID (RS 642.14) : art. 7 (dividendes), 24 ss (bénéfice), 29 ss (capital propre). CO : art. 957 ss (comptabilité), 958b (délimitation), 959a-b (bilan, résultat), 960 ss et 960c (évaluation, travaux en cours), 960e (provisions), 660/671 (SA : dividende, réserves), 798/801 (Sàrl). LTVA (RS 641.20) : art. 40 (naissance de la créance), 71 (délai du décompte). LPP art. 79b (rachat, blocage 3 ans). OPP 3 art. 7 (plafond 3e pilier A). LIA (impôt anticipé, 35 %). Notices de l'AFC sur les amortissements et sur les provisions. **Les numéros d'alinéa sont donnés de mémoire et doivent être relus sur Fedlex/AFC par la fiduciaire ; le plan n'en dépend pas** (les règles du programme viennent de fichiers de données sourcés et revus, pas de ce document).

## Annexe B — Ce que cette mission n'a pas fait

Aucun code, aucun test lancé, aucune base ouverte, aucune donnée réelle, aucun accès réseau, aucun commit. Les chiffres de l'écran (§ 1) sont inventés pour illustrer. Les affirmations sur le format réel d'UBS ne sont pas vérifiées (aucun export réel vu). Les bases légales sont citées de mémoire (Annexe A) et à relire.


## Réponses du propriétaire (18/11 20:31)
- Plan validé.
- Société domiciliée à Genève (canton de Genève, commune de Genève, 1205).
- Non assujettie à la TVA (chiffre d'affaires sous 100 000 CHF) : aucun calcul de TVA dans l'écran ; surveiller le seuil de 100 000 CHF.
- Restent à fournir : un relevé UBS réel, heures non facturées, choix de sauvegarde, documents de la fiduciaire.
