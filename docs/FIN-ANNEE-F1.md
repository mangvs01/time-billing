# Fin d'année — lot F1 « Relevés UBS » (import)

Éteint par défaut, comme F0 : tout ce qui suit n'existe que si `FIN_ANNEE_ENABLED` vaut `1`. Aucune donnée réelle n'a été utilisée : tous les fichiers de test sont **fictifs** (société, noms, montants et IBAN inventés ; l'IBAN fictif a une clé de contrôle valide). **Aucun relevé UBS réel n'a encore été vu : le format CSV UBS et la lecture du camt.053 UBS restent « à confirmer sur un vrai relevé ».**

## 1. Ce que le lot fait

- Un écran **« Relevés UBS »** sous l'onglet *Fin d'année* : (1) indiquer une fois l'IBAN du compte UBS attendu, (2) déposer un fichier, (3) lire le résultat (nombre de mouvements lus / nouveaux / déjà connus, soldes cohérents ou non, ou refus avec le motif), (4) liste des relevés importés avec un bouton **Supprimer**.
- Formats acceptés : **camt.053** (XML ISO 20022, conseillé : il porte les soldes et la référence de paiement ; un fichier à plusieurs comptes ou plusieurs relevés est lu, voir § 3 bis) et **export CSV de l'e-banking UBS** (profil « UBS » en français, anglais ou allemand, séparateur `;` ou `,`, deux colonnes Débit/Crédit ou une colonne Montant signée : reconnu tout seul, voir § 3 bis). **Tout autre format est refusé avec une phrase en français ; aucun montant n'est jamais deviné, décalé ou corrigé en silence.**
- **Contrôle d'intégrité** : solde d'ouverture + mouvements = solde de clôture au centime (quand le fichier les donne ; sinon le relevé est marqué « non vérifié »), chaîne des soldes ligne à ligne pour le CSV, chaîne entre plusieurs relevés d'un même camt, dates dans la période, **devise CHF uniquement**, **IBAN du fichier = IBAN attendu** (réglage de l'écran). Un fichier qui ne passe pas est refusé **en entier** : rien n'est écrit à moitié.
- **Idempotent** : même fichier (empreinte SHA-256) = « déjà importé », 0 nouveau mouvement ; un export qui recoupe une période déjà importée n'ajoute que les mouvements nouveaux (clé = date, montant, libellé nettoyé, référence, plus un rang pour deux paiements identiques le même jour). Un camt.053 et un CSV de la même période ne sont **pas** mélangés (les libellés diffèrent : mouvements comptés deux fois) : l'import est refusé avec le motif `autre_format_meme_periode`.
- **Le fichier d'origine n'est pas conservé** : il est lu en mémoire depuis le dépôt du navigateur, jamais écrit sur le disque ; pour un dépôt par chemin (`importer_depuis_fichier`), il est supprimé après lecture, même refusé. Dans `fin_journal` ne restent que le code de l'action, le nombre de mouvements et l'**empreinte SHA-256**. L'IBAN n'est jamais stocké en entier (empreinte + 4 derniers caractères). Aucun libellé, montant, nom ni IBAN dans les journaux ni dans les messages d'erreur (codes seuls).
- **Aucun réseau** : le test statique de F0 couvre aussi le sous-paquet `importation`.

## 2. Origine des copies (Akin Finances → `app/fin_annee/importation/`)

Le dossier s'appelle `importation` et non `import` : `import` est un mot réservé de Python, un paquet `app.fin_annee.import` ne pourrait pas être importé. Source : dépôt `/root/akin-etape1-finances`, commit **`1cae42d`**, dossier `infra/vault-mac/finances-ingest/akin_finances/`. Copie, pas dépendance : le code de Time Billing n'importe rien depuis Akin. Chaque fichier copié porte son origine (chemin, commit, début de l'empreinte de l'original) dans ses deux premières lignes.

| Fichier copié | Original Akin | sha256 de l'original (début) | Adaptation |
|---|---|---|---|
| `modele.py` | `modele.py` | fb29f8dcc2566a31 | aucune (identique) |
| `camt053.py` | `camt053.py` | 486c23885ffe4aaf | aucune (identique) |
| `montants.py` | `montants.py` | cea7a7da6fea24bd | aucune (identique) |
| `normalisation.py` | `normalisation.py` | bd5e65ec9a6cba3a | aucune (identique) |
| `dedup.py` | `dedup.py` | 8cb1a7e4cae89474 | aucune (identique) |
| `integrite.py` | `integrite.py` | c01111f73984fe2c | aucune (identique) |
| `csv_profil.py` | `csv_profil.py` | c075172726df0549 | marquée « ADAPTATION F1 » dans le code : préambule « clé;valeur » avant l'en-tête (`entete_auto`), colonne Débit avec ou sans « - » (`debit_signe_libre`), lignes de détail d'une écriture groupée ignorées (`sous_montant`) ; `_ordonner_selon_soldes` reprise de `csv_bancaire.py` (module non copié). Marquée « ADAPTATION BFA-UBS-CSV » : colonnes facultatives (`colonnes_optionnelles`), lignes de solde et de pied jamais lues comme mouvements, suite de libellé sur la ligne suivante, ligne plus large que les titres refusée (`ligne_trop_longue`) |
| `profils.py` | `profils.py` | 5a58bf93db5adeff | nouveaux champs de profil `entete_auto`, `preambule`, `debit_signe_libre`, rôles `sous_montant` et rôles de préambule ; BFA-UBS-CSV : `colonnes_optionnelles` |
| `profils/ubs-fr.json`, `ubs-en.json`, `ubs-de.json`, `ubs-fr-montant.json`, `ubs-en-montant.json`, `ubs-de-montant.json` | aucun (Akin n'a pas de profil UBS : seul le mécanisme `profils.py` existe) | — | **écrits pour F1 puis BFA-UBS-CSV** d'après la documentation publique de l'export UBS (voir § 3) ; les trois `-montant` = variante « une colonne de montant signée » |

Écrits pour Time Billing (rien à voir avec Akin) : `lecture.py` (détection du format, codes de refus), `service.py` (base `fin-annee.db`, import tout-ou-rien, suppression), `iban.py`. Non copiés : catégorisation, récurrences, prévisions, OFX, PDF, IA locale (plan § 6). Les tests des modules copiés sont réécrits dans `tests/test_fin_annee_import.py` avec le générateur de fichiers fictifs `tests/fixtures_fin_annee.py` ; le dépôt Akin n'a pas été modifié.

## 3. Le profil CSV « UBS » — **À CONFIRMER SUR UN VRAI RELEVÉ**

Écrit d'après la documentation publique de l'export CSV de l'e-banking UBS ; **aucun fichier réel n'a été vu** (le champ `commentaire` de chaque profil le dit). Hypothèses de base : séparateur `;` (ou `,`, voir § 3 bis) ; encodage UTF-8 (avec ou sans BOM) ou Windows-1252 (essayés dans cet ordre) ; quelques lignes de préambule « clé;valeur » (IBAN, solde initial, solde final, devise d'évaluation, période) puis une ligne de titres ; colonnes *Date de comptabilisation, Date de valeur, Monnaie, Débit, Crédit (ou Montant), Sous-montant, Solde, Description1/2/3* (équivalents anglais et allemands) ; dates `AAAA-MM-JJ`, `JJ.MM.AAAA` ou `JJ.MM.AA` ; montants à point décimal, apostrophe (droite `'` ou typographique `’`), espace ou virgule pour les milliers ; export du plus ancien au plus récent **ou l'inverse** (détecté par la chaîne des soldes). Si le vrai fichier diffère (nom de colonne, préambule), il suffit d'ajuster les fichiers `app/fin_annee/importation/profils/ubs-*.json` (aucun code à toucher). Le CSV est un **repli** : le camt.053 reste le format conseillé.

**Sources de la documentation publique (citées de mémoire : aucune consultation en ligne dans la mission BFA-UBS-CSV, qui n'avait pas d'accès réseau ; à recontrôler avant de s'y fier)** : (1) pages d'aide de l'e-banking UBS sur l'export des transactions (CSV, camt) ; (2) SIX, *Swiss Implementation Guidelines for Customer-Bank Messages — Cash Management (camt.052 / 053 / 054)* et *Swiss Payment Standards*, publiés sur le site public iso-payments.ch ; (3) norme ISO 20022 (messages camt.053.001.xx). La forme exacte des fichiers UBS réels (en-têtes, ordre des colonnes, variantes de l'e-banking selon l'abonnement) n'est **pas** confirmée par ces sources : c'est le but du « vrai relevé » du § 7.

## 3 bis. Variantes prises en charge — un fichier fictif et un test chacune

Les fichiers sont dans `tests/fixtures/ubs_fictifs/` (société, noms, montants, références et IBAN inventés), produits par `tests/fixtures_fin_annee_ubs.py` (`python -I tests/fixtures_fin_annee_ubs.py` les réécrit ; un test échoue s'ils dérivent du générateur). Les tests sont dans `tests/test_fin_annee_ubs_variantes.py`. Même relevé d'octobre 2026 partout : 6 mouvements, ouverture 41 250,00, clôture 55 037,00 CHF ; chaque test vérifie les mouvements, les soldes et l'IBAN lus au centime.

| Variante | Fichier fictif | Comportement |
|---|---|---|
| `;`, UTF-8 avec BOM, Débit/Crédit | `csv-fr-debit-credit-utf8-bom.csv` (+ `-en-`, `-de-`) | lu |
| une colonne Montant signée (fr/en/de) | `csv-*-montant-signe.csv` | lu (profils `ubs-*-montant`) ; un signe retourné est attrapé par les soldes (`ecart_solde`) |
| séparateur `,` (montants à milliers entre guillemets) | `csv-fr-virgule-guillemets.csv`, `csv-fr-virgule-montant-signe.csv` | lu ; la ligne des titres décide du séparateur (`;` puis `,`) |
| Windows-1252 | `csv-fr-windows1252.csv` | lu (accents corrects) |
| dates `JJ.MM.AAAA` (et `JJ.MM.AA`) | `csv-fr-dates-jj-mm-aaaa.csv` | lu |
| milliers `'` ou `’` | `csv-fr-milliers-apostrophe.csv`, `…-typographique.csv` | lu |
| fins de ligne Unix, ordre ancien→récent | `csv-fr-fins-de-ligne-unix.csv`, `csv-fr-ancien-vers-recent.csv` | lu |
| soldes d'en-tête / de pied / lignes « Solde initial » et « Solde final » dans le tableau | `csv-fr-debit-credit-utf8-bom.csv`, `csv-fr-soldes-en-pied.csv`, `csv-fr-lignes-de-solde-dans-le-tableau.csv` | jamais lus comme mouvements ; les soldes lus servent au contrôle (un solde faux → `ecart_solde` / `solde_ligne_incoherent`) ; avertissement « lignes de pied ignorées » |
| libellé sur plusieurs lignes | `csv-fr-libelle-sur-plusieurs-lignes-guillemets.csv` (cellule avec retour à la ligne), `csv-fr-libelle-suite-ligne-suivante.csv` (ligne de suite) | libellé recollé ; avertissement « libellés sur plusieurs lignes » ; une ligne de suite ne porte jamais de montant |
| camt.053, deux comptes dans un fichier | `camt053-deux-comptes.xml` | sans IBAN attendu : refusé (`plusieurs_comptes`) ; avec l'IBAN configuré : seul ce compte est lu, les autres sont écartés (avertissement) ; aucun compte attendu présent : `iban_inattendu` |
| camt.053, un relevé par jour, deux comptes entrelacés | `camt053-releves-journaliers-deux-comptes.xml` | relevés du compte attendu chaînés (clôture de la veille = ouverture du lendemain) ; un jour manquant → `ouverture_differente_precedent` |
| camt.053.001.08, BOM UTF-8, statut `<Sts><Cd>` | `camt053-v08-bom-utf8.xml` | lu |
| camt.053 déclaré ISO-8859-1 | `camt053-iso-8859-1.xml` | lu |
| plusieurs relevés d'un seul compte (même dans le désordre) | construit dans le test | lu, soldes chaînés |

**Rejets clairs (un code et une phrase en français, rien d'écrit)** : colonnes d'un autre format (`rejet-csv-colonnes-inconnues.csv`) → `profil_ubs_non_reconnu` ; décimale à virgule `-1800,00` (`rejet-csv-decimale-virgule.csv`) ou milliers ambigus (`-1.800,00`, `-18 00.00`, `-1800.005`, `32OO.00`) → `montant_illisible` ; virgule de milliers non protégée par des guillemets, qui décalerait les colonnes (`rejet-csv-virgule-non-guillemetee.csv`) → `ligne_trop_longue` ; UTF-16 / « Unicode » (`rejet-utf16.csv`) → `encodage_utf16` ; tableur `.xlsx`, PDF (`rejet-tableur.xlsx`) → `format_inconnu` ; tabulation comme séparateur → `profil_ubs_non_reconnu` ; ligne de mouvement sans montant → `montant_absent`.

**Choix de prudence** : un séparateur de milliers n'est accepté que par groupes de 3 chiffres et toujours le même dans un nombre ; la décimale est imposée par le profil (point), jamais devinée ; une ligne qui porte un montant ou une date valide n'est jamais écartée comme « pied », elle est lue ou refusée ; les soldes de la banque restent le juge final (ouverture + mouvements = clôture, chaîne ligne à ligne).

**Avertissements d'un import accepté** (phrase française sur l'écran) : `iban_forme_inhabituelle`, `autres_comptes_ecartes`, `lignes_de_pied_ignorees`, `libelles_sur_plusieurs_lignes`, `soldes_partiels`.

## 4. Codes de refus (affichés avec une phrase en français)

`fichier_vide`, `fichier_trop_volumineux` (10 Mo), `format_inconnu`, `format_illisible`, `xml_mal_forme`, `xml_entite_refusee` (DOCTYPE/entité), `pas_camt053`, `aucun_releve`, `compte_absent`, `plusieurs_comptes`, `encodage_utf16`, `ligne_trop_longue`, `montant_illisible`, `date_illisible`, `sens_absent`, `profil_ubs_non_reconnu`, `colonne_absente`, `colonne_ambigue`, `entete_absent`, `encodage_incorrect`, `octets_nuls`, `csv_mal_forme`, `trop_de_lignes`, `aucune_ligne`, `ligne_trop_courte`, `date_absente`, `date_hors_plage`, `montant_absent`, `montant_trop_grand`, `signe_contradictoire`, `debit_et_credit`, `libelle_absent`, `devise_invalide`, `iban_absent`, `solde_preambule_illisible`, `devise_incoherente`, `devise_non_chf`, `ecart_solde`, `solde_ligne_incoherent`, `ouverture_differente_precedent`, `date_hors_periode`, `ecriture_groupee_incoherente`, `autre_format_meme_periode`, `iban_non_configure`, `iban_inattendu`.

## 5. Comment obtenir le relevé depuis l'e-banking UBS (pas à pas)

> Les intitulés exacts des menus d'UBS changent de temps en temps et n'ont pas pu être vérifiés ici (aucun accès à l'e-banking) : si un libellé diffère, cherchez l'équivalent, ou demandez à votre conseiller UBS « l'export des mouvements du compte au format camt.053 ».

1. Ouvrez l'**e-banking UBS** (ordinateur de préférence) et connectez-vous.
2. Allez dans **Comptes** (ou « Patrimoine / Comptes ») et cliquez sur le **compte de la société** (celui dont l'IBAN a été saisi dans l'écran « Relevés UBS »).
3. Ouvrez la liste des **mouvements** (« Transactions ») et choisissez la **période** voulue : de préférence **un mois entier**, du 1er au dernier jour. Évitez une période qui commence ou finit en plein mois.
4. Cliquez sur **Exporter** (ou « Télécharger / Imprimer »).
5. Choisissez le format **camt.053** (« Relevé de compte ISO 20022 », fichier `.xml`) — c'est le plus fiable. À défaut, choisissez **CSV**.
6. Enregistrez le fichier **sur votre ordinateur** (pas dans un e-mail, pas dans un nuage public).
7. Dans Time Billing : *Fin d'année → Relevés UBS* → « Choisir un fichier » → **Lire et importer le relevé**.
8. Lisez le résultat : « cohérent au centime » = tout est bon. Un refus indique le motif en français ; rien n'est alors enregistré.
9. **Supprimez le fichier téléchargé** de votre ordinateur une fois l'import réussi (Time Billing n'en garde pas de copie ; seules les lignes de mouvements sont conservées dans l'application).

À savoir : déposer deux fois le même fichier n'ajoute rien ; deux exports qui se recoupent sont fusionnés sans doublon ; ne mélangez pas camt.053 et CSV pour une même période. Pour retirer un relevé, bouton **Supprimer** dans la liste (supprime aussi ses mouvements).

## 6. Retour arrière

Retirer `FIN_ANNEE_ENABLED` masque tout. `schema.rollback(chemin)` supprime les objets `fin_*` (F1 puis F0) en gardant le fichier ; supprimer `fin-annee.db` efface tout, aucune autre base n'en dépend. La base de facturation n'est jamais ouverte par ce lot (test d'empreinte : factures, PDF et tables de facturation identiques après import et suppression de relevés).

## 7. Reste à faire / non couvert

Vrai relevé UBS à fournir (camt.053 et CSV) pour confirmer : version du camt, champs remplis (libellé, contrepartie, `EndToEndId`), écritures de frais regroupées, profil CSV. **Les variantes du § 3 bis sont déduites de la documentation publique, pas d'un export réel** : une variante réelle absente de la liste est refusée proprement (jamais mal lue) mais demandera un nouveau profil. Non couvert : tabulation comme séparateur, UTF-16 (refusés), décimale à virgule (refusée), CSV d'une autre banque que UBS, dates à mois en lettres. Rapprochement factures/paiements (F2), catégorisation (F3), grand livre (F4) : lots suivants. Icône du menu « Fin d'année » : le menu latéral n'a pas encore son pictogramme (CSS partagée, à traiter avec la mise à jour de `golden_layout.json`). Décision de sauvegarde distante de `fin-annee.db` : toujours ouverte (plan § 5, Q3) ; exclure `fin-annee.db` des clones de recette.
