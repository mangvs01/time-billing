# Guide du propriétaire — « Fin d'année » (Time Billing)

À quoi ça sert : **estimer, avant la fin de l'exercice, le bénéfice de la société, l'impôt à prévoir et l'argent qui restera sur le compte UBS.** Tout vient de deux sources : les **relevés du compte UBS** que vous importez, et les **factures** de Time Billing.

> **À retenir avant tout.** Ce sont des **estimations**, pas une taxation et pas la comptabilité officielle. La déclaration d'impôt et les comptes annuels restent ceux de la fiduciaire. Rien de ce que vous voyez ici n'est un conseil fiscal. Chaque écran le rappelle en haut.

Société à Genève, non assujettie à la TVA : **aucun calcul de TVA** nulle part (seul le seuil de 100 000 CHF de chiffre d'affaires est surveillé).

---

## 1. Les écrans, dans l'ordre où on s'en sert

*Astuce : chaque écran porte, juste sous le menu, un encadré replié « **À quoi sert cet écran ?** » (2 à 3 phrases : ce que l'écran montre, ce qu'il faut y faire, ce qui est une estimation). Il s'ouvre d'un clic ou au clavier (Entrée / Espace) et ne change aucun chiffre. Les captures de contrôle (390 et 1280 px) sont dans `docs/captures-fin-annee-aide/`.*

| Écran | À quoi il sert | Ce que vous y faites |
|---|---|---|
| **Relevés UBS** | Lire les mouvements du compte UBS. | Indiquer **une fois** l'IBAN du compte, puis déposer un fichier de relevé. Lire le résultat : « cohérent au centime » = tout est bon. Télécharger la sauvegarde de cette partie (section 4 de l'écran). |
| **Paiements et factures** | Dire quelle facture chaque paiement a réglé : factures encaissées, factures encore à payer, retards. | Cliquer « Rapprocher automatiquement » (ne pose que les cas sûrs), puis confirmer d'un clic les propositions, ou choisir à la main. Un rapprochement se **défait** d'un clic. |
| **Plan comptable** | Ranger chaque mouvement dans un compte (loyer, assurances, salaires…). | Cliquer « Classer les mouvements » ; trancher ce que le programme ne veut pas deviner seul (salaires, impôts, virements privés, gros achats). Importer le **plan de votre fiduciaire** (fichier CSV). |
| **Grand livre** | Le détail : résultat et bilan prévus au 31 décembre, compte par compte. | Saisir les **soldes d'ouverture** et le **coût horaire** ; contrôler les voyants ; télécharger l'Excel pour la fiduciaire. |
| **Impôt** | Combien d'impôt, calculé pas à pas, et combien mettre de côté. | Saisir **les taux de l'avis de taxation**, le capital imposable, les pertes reportées ; confirmer les acomptes repérés. |
| **Trésorerie** | Le compte UBS dans les 3 à 6 prochains mois, avec le point le plus bas. | Saisir les **dates des acomptes d'impôt** ; régler les marges si besoin. |
| **Et si ?** | Essayer une idée sans rien changer : rachat de caisse de pension, 3e pilier A, salaire ou dividende, achat avant le 31.12, report d'une facture. | Remplir la fiche ; lire « avant / après ». **Rien n'est écrit dans votre comptabilité, et ce que vous tapez n'apparaît jamais dans l'adresse de la page.** « Garder ce scénario » ne conserve que vos saisies, jamais un résultat. |
| **Vue d'ensemble** | Une page : bénéfice, impôt, somme à mettre de côté, compte UBS, et la liste de ce qu'il faut regarder. | Seulement lire. C'est l'écran à ouvrir en premier. Le bouton **« Fin d'année en une page (PDF) »** donne une page A4 à imprimer : bénéfice, impôt estimé, point bas du compte, trois actions conseillées. |

---

## Ce qui a changé depuis la première version (à lire en une minute)

- **Relevé UBS en CSV ou en camt.053** : le programme lit maintenant les variantes habituelles de l'export (français, anglais ou allemand ; encodages et séparateurs courants ; dates « 31.10.2026 » ou « 2026-10-31 » ; montants avec « ' » ou « , » pour les milliers ; débit/crédit ou montant signé ; lignes du plus récent au plus ancien ou l'inverse). Deux exports qui se recoupent sont fusionnés sans doublon. Un fichier d'un format inconnu est **refusé avec une explication** et rien n'est enregistré.
- **Plan de la fiduciaire** (Plan comptable) : le fichier d'Abacus, Banana, Bexio, Sage 50 ou Excel s'importe tel quel (titres, lignes de groupe, numéros « 10 200 »…). Vous voyez d'abord **« voici ce que j'ai compris »** ; rien n'est enregistré tant que vous n'avez pas cliqué « Appliquer ».
- **Excel pour la fiduciaire** (Grand livre) : 9 feuilles, dont « Lisez-moi », avec les numéros de la fiduciaire à côté des nôtres, la pièce de chaque écriture et l'impôt marqué « estimé ». Il reprend vos libellés bancaires tels quels : relisez-le avant l'envoi.
- **Téléphone** : tous les écrans se lisent sur un téléphone (tableaux défilants ou en cartes, boutons assez grands).
- **Aide courte** : l'encadré replié « À quoi sert cet écran ? » (deux à trois phrases) sous le menu de chaque écran.
- **PDF en une page** (Vue d'ensemble) et **simulateur sans saisie dans l'adresse** (voir le tableau ci-dessous).

---

## 2. Ce que **vous** devez saisir (et où le trouver)

1. **Soldes d'ouverture** (Grand livre, section 4) — c'est le **bilan de clôture de l'an dernier**, au 1er janvier. À demander à la fiduciaire. Sans lui, le bilan n'est pas affiché (le résultat, lui, l'est). Un exemple simple : compte UBS 41 250 CHF = capital-actions 20 000 + bénéfice reporté 21 250. *Attention :* le compte courant de l'actionnaire (2850) est une **dette** de la société, pas du capital.
2. **Taux de l'avis de taxation** (Impôt, section 4) — sur le **dernier avis de taxation de la société** (administration fiscale cantonale de Genève) : taux d'impôt sur le bénéfice (canton + commune, en %), taux sur le capital (en ‰), et à quoi le taux s'applique (« après déduction de l'impôt » dans la plupart des avis). Sans ces taux, l'impôt reste **« à calculer »** : le programme n'invente jamais un taux. Un taux saisi est repris l'année suivante (avec un rappel) jusqu'à ce que vous en saisissiez un nouveau.
3. **Capital imposable et pertes reportées** (même section) — recopiés de l'avis de taxation, si vous les avez.
4. **Plan comptable de la fiduciaire** (Plan comptable) — un fichier CSV avec les colonnes « numéro » et « libellé » ; à demander à la fiduciaire. Sert à l'export Excel : vos numéros à vous apparaissent à côté de ceux du programme. *Les numéros de comptes du programme sont indicatifs.*
5. **Coût horaire** (Grand livre, section 5) — ce que coûte une heure de travail à la société. Il sert à valoriser les **heures pas encore facturées** (« travaux en cours ») au bilan. **Laissez 0** tant que la fiduciaire n'a pas dit quelle méthode retenir : c'est la valeur prudente (aucun bénéfice anticipé).
6. **Dates des acomptes d'impôt** (Trésorerie) — les dates ne sont jamais devinées : recopiez-les du calendrier de l'administration fiscale. Sans elles, l'impôt **n'est pas dans la prévision de trésorerie** (la page le dit).
7. **Réglages éventuels** : horizon de la prévision (3 à 6 mois), marge de sécurité (3 mois de charges fixes), prudence du scénario « prudent ».

---

## 3. Ce qui est réel, ce qui est prévu, ce qui est une estimation

- **Réel** = vient d'un relevé UBS, d'une facture émise ou d'un solde que vous avez saisi.
- **Prévu** = calculé par le programme : paiements attendus des factures encore ouvertes, mandats restant à facturer (carnet de commandes), heures non facturées, charges qui reviennent (loyer, assurances…).
- **[S] / [E]** sur la page Impôt : **[S]** = le chiffre vient d'une source citée (loi, avis de taxation que vous avez saisi, relevé) ; **[E]** = estimation calculée. **Dans les deux cas, rien n'est confirmé tant que la fiduciaire ne l'a pas relu.** Les données fiscales du programme (taux fédéral, règles de déduction, plafonds du 3e pilier…) ont été écrites de mémoire et sont toutes marquées « à vérifier ».
- **Ce qui est estimation de bout en bout** : l'impôt, la réserve d'impôt, le bénéfice après impôt, la prévision de trésorerie, tout ce que montre « Et si ? ».
- **Ce que le programme ne calcule pas** : intérêts de retard, impôt minimum, imputation de l'impôt sur le bénéfice sur celui du capital, impôt anticipé, TVA, société à plusieurs cantons, réductions de la réforme fiscale.

---

## 4. Importer un relevé (pas à pas)

1. E-banking UBS → **Comptes** → le compte de la société → **mouvements**. Choisissez une période d'un **mois entier** (du 1er au dernier jour).
2. **Exporter** → format **camt.053** (fichier .xml). À défaut : CSV (le programme accepte les variantes d'export décrites plus haut). Les intitulés d'UBS changent parfois : au besoin, demandez à votre conseiller UBS « l'export des mouvements au format camt.053 ». *Le programme n'a encore jamais vu un vrai relevé UBS : le premier import réel est un test, voir ci-dessous.*
3. Enregistrez le fichier sur **votre ordinateur** (pas par e-mail).
4. Time Billing → **Fin d'année → Relevés UBS** → indiquez l'IBAN (une fois) → « Choisir un fichier » → **Lire et importer**.
5. Lisez le résultat : « cohérent au centime » = bon. Un refus donne le motif en français et **rien n'est enregistré**.
6. **Supprimez le fichier** de votre ordinateur (Time Billing n'en garde pas de copie).

Bon à savoir : déposer deux fois le même fichier n'ajoute rien ; deux exports qui se recoupent sont fusionnés sans doublon ; ne mélangez pas camt.053 et CSV pour la même période. Pour retirer un relevé : bouton « Supprimer » (il emporte ses mouvements ; si un autre relevé recoupait la même période, **réimportez-le** pour retrouver les mouvements communs).

**Premier import réel.** Importez d'abord **un seul mois récent**. Vérifiez que : les soldes sont « cohérents » ; les noms des contreparties sont lisibles ; les paiements clients portent le numéro de facture dans leur message. Si le fichier est refusé ou illisible, ne le modifiez pas : le profil d'import s'ajuste dans un fichier de réglage, sans toucher au programme.

---

## 5. Un parcours type de fin d'année

1. Importer les relevés de l'année (un fichier par mois, ou un fichier de plusieurs mois).
2. **Paiements et factures** : « Rapprocher automatiquement », puis confirmer les propositions. Le but : plus aucun paiement de client « non rapproché » (sinon la prévision peut compter deux fois le même argent — le programme vous le signale en jaune).
3. **Plan comptable** : « Classer les mouvements », puis trancher ce qui reste. *Un salaire ou un impôt est toujours proposé, jamais classé seul : c'est voulu.* Pour un mouvement qui revient chaque mois, utilisez « **Toujours classer ainsi** » après votre première correction : le programme retient la règle.
   - **Un paiement de client se classe en « Débiteurs (1100)», jamais en honoraires** : la facture a déjà compté le produit. Le programme refuse l'autre choix.
4. **Grand livre** : saisir les soldes d'ouverture ; vérifier les voyants (partie double, bilan, compte UBS = dernier relevé).
5. **Impôt** : saisir les taux de l'avis de taxation ; cliquer « Ne concerne pas cet exercice » sur un paiement d'impôt qui concerne **l'année précédente** (sinon il est compté comme acompte de cette année).
6. **Trésorerie** : saisir les acomptes à venir.
7. **Vue d'ensemble** : lire. Traiter « Ce qu'il faut regarder ». Télécharger l'Excel du grand livre pour la fiduciaire.

---

## 6. Les voyants jaunes (« À regarder ») — ce qu'ils veulent dire

| Message | Que faire |
|---|---|
| « N paiements reçus pas encore rapprochés » | Aller dans **Paiements et factures** et les rapprocher. |
| « N factures semblent déjà payées » | Un paiement du même montant est dans le relevé : le rapprocher à sa facture. |
| « Une facture est échue avant le premier relevé » | On ne sait pas si elle a été payée : importer le relevé qui la couvre, ou la saisir dans les soldes d'ouverture. |
| « Mouvements pas classés (compte d'attente) » | **Plan comptable** → classer. Le compte d'attente (1099) doit tendre vers zéro. |
| « Le premier relevé commence le … » | Il manque des mois : importer les relevés précédents. |
| « Taux d'impôt non saisi » / impôt « à calculer » | Saisir les taux de l'avis de taxation. |
| « L'impôt n'est pas dans la prévision de trésorerie » | Saisir les acomptes à venir (Trésorerie). |
| « Chiffre d'affaires proche du seuil de 100 000 CHF » | À signaler à la fiduciaire : au-delà du seuil, l'assujettissement à la TVA est à examiner. |
| « Travaux en cours gardés tels quels » | Régler le coût horaire (ou laisser, avec l'accord de la fiduciaire). |

**Lire le bilan.** Une dette affichée en **négatif** veut simplement dire que la société en a déjà payé une partie (par exemple les acomptes d'impôt). L'**actif** (ce que la société possède) doit toujours être égal au **passif** (ce qu'elle doit + ses fonds propres) : le voyant « Bilan équilibré » le contrôle. S'il devient rouge, **ne pas utiliser les chiffres**.

---

## 7. Vos données

- Les relevés sont dans un fichier **séparé** (`fin-annee.db`), sur le même serveur que Time Billing, accessible seulement après connexion. Rien ne part vers un service extérieur (pas d'IA, pas d'API bancaire).
- Le fichier du relevé que vous déposez n'est **pas conservé** ; seuls les mouvements le sont. L'IBAN complet n'est pas stocké (empreinte et 4 derniers caractères).
- Le journal du module ne contient **que** des codes et des compteurs (jamais un nom, un montant, un libellé).
- **Sauvegarde** : la sauvegarde JSON habituelle (Paramètres) ne contient **que la facturation**. La sauvegarde de Fin d'année est un fichier à part (Relevés UBS → section 4) ; voir `FIN-ANNEE-MISE-EN-PRODUCTION.md` pour la sauvegarde automatique. Ce fichier contient vos mouvements bancaires : gardez-le comme un relevé de banque.
- Pour effacer des données : supprimer les relevés un par un (« Supprimer ») ; effacer entièrement = supprimer le fichier `fin-annee.db` (aucune autre base n'en dépend).

---

## 8. Ce que vous devez demander à la fiduciaire

Le dernier **bilan de clôture** ; son **plan comptable** ; le dernier **avis de taxation** (taux, capital imposable, acomptes) ; les **dates des acomptes** de Genève ; la **méthode** pour valoriser les heures non facturées ; de **relire les données fiscales** (marquées « à vérifier ») et la liste « À faire confirmer par la fiduciaire » de la page Impôt.
