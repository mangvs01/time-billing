# RC55 — après un clic, la page revient en haut (01/12/2026)

Version **9.2-rc55**, branche `wip/bill-rc54-classement-20261130`, sur 6c4a3ba (9.2-rc54). Rien n'est commité ni mis en ligne.

Retour du propriétaire sur la carte « Classer en une seule page » (page de feu vert rc54), mot pour mot : « ok mais quand je clic je veux que ça retourne en haut de page directement ».

## Ce qui ramenait ailleurs qu'en haut
1. **Ancres dans les redirections.** Après un envoi de formulaire, 51 redirections de Fin d'année envoyaient vers un endroit de la page (`#releves`, `#propositions`, `#regles`, `#plan`, `#seuil`, `#ouverture`, `#recurrences`, `#travaux`, `#reglages`, `#corrections`, `#acomptes`, `#echeances`, `#scenarios`, `#ventiler`, `#anterieur`, `#document…`). Le navigateur atterrissait donc au milieu de la page.
   - Écrans touchés : Relevés UBS, Plan comptable, Tiers et règles (désactiver une règle), détail d'un mouvement (Ventiler, Rattacher refusés), Grand livre, Impôt, Trésorerie, Et si ? (garder ou supprimer un scénario) et Bilan de l'an dernier (Reprendre).
2. **Même adresse avant et après le clic.** Exemples : « Tiers et règles » › Changer revient sur `/fin-annee/tiers` ; un 2e « Valider la page » revient sur `…classement?filtre=a_valider&page=1`. Dans ce cas, Safari et Firefox peuvent garder la position de la page comme pour un rechargement. Chromium ne le fait pas. Je n'ai pas pu vérifier Safari ni Firefox sur cette machine (voir les limites plus bas).
3. Rien d'autre n'a été trouvé : aucun `autofocus`, aucun script de défilement dans Fin d'année. Le seul script du menu centre l'onglet actif sur téléphone, et seulement à l'horizontale.

## Ce qui est fait
- **Aucune redirection de Fin d'année ne porte plus d'ancre.** Les adresses ont été corrigées dans `app/fin_annee/web.py`. Les fonctions de retour `gl_retour`, `impot_retour` et `tresorerie_retour` n'acceptent plus d'ancre. Après chaque action, le navigateur ouvre la page en haut, avec le message de confirmation sous « ← Retour ». Cette partie fonctionne sans script.
- **Un petit script pour les navigateurs qui gardent la position** (`app/templates/_fin_annee_nav.html`) :
  - Il porte le nonce de la politique de sécurité (CSP) existante.
  - Il n'agit que si un message de confirmation est affiché juste sous « ← Retour », c'est-à-dire juste après un clic. Sur une simple visite, il ne fait rien.
  - Il ne fait rien non plus si l'adresse contient une ancre voulue.
  - Quand il agit, il demande au navigateur de ne pas restaurer la position, puis remonte en haut au chargement et une fois la page finie.

## Ce qui n'a pas changé
- Les liens de navigation qui mènent volontairement à une section restent tels quels (par exemple « Ventiler » › plus de lignes, ou les liens de l'écran Impôt vers le grand livre). Ce sont des liens, pas des clics d'action.
- **Et si ? › Calculer** garde son ancre : il ne redirige pas, il affiche directement le résultat dans la fiche ouverte. Le remonter en haut cacherait ce résultat. C'est à faire valider.

## Tests
- `tests/test_fin_annee_rc55_haut.py` (6 tests) vérifie :
  - les **55 routes POST** de Fin d'année, chacune avec un formulaire vide, un formulaire plausible et un montant invalide : plus de 100 redirections, **aucune avec `#`** ;
  - 17 cas qui portaient une ancre en rc54 et arrivent maintenant exactement à l'adresse sans ancre ;
  - qu'aucune chaîne `/fin-annee…#…` ne reste dans le code des redirections ;
  - que seul le calcul « Et si ? » garde une ancre dans un formulaire, et qu'il ne redirige pas ;
  - que le message est placé juste sous « ← Retour » et que le script porte le même nonce que l'en-tête CSP.
- **Preuve d'échec sur rc54** : 4 des 6 tests échouent sur ce code. Les 2 autres sont des garde-fous. Journal : `journaux/fonc/rc55-haut-preuve-base-echecs.txt`.
- **Recette navigateur** `tests/browser/recette-rc55-haut.py` + `.js` (Playwright, instance jetable, données inventées) :
  - écrans : bas de « À classer » › « Valider la page » du bas (deux fois), « Annuler » (derniers gestes), « Tiers et règles » › Changer sur le dernier tiers, « Relecture » › « Classer comme la fiduciaire » sur la dernière ligne puis « Annuler » ;
  - affichages : bureau et téléphone ;
  - contrôles : `window.scrollY == 0`, adresse sans `#`, message visible à l'écran ;
  - un scénario imite Safari/Firefox (le navigateur redescend la page au chargement) : la page revient en haut quand un message est affiché, et une simple visite n'est pas forcée en haut.
  - Résultat : **Chromium 58/58 PASS**, aucune erreur JavaScript ni CSP. Sans le script, le scénario « Safari/Firefox » échoue : la page reste à 3192 px et 8447 px. Journal : `journaux/fonc/rc55-haut-navigateur.txt`.
- **Suite complète** (`outils/run_tests_parallel.py -j 2`) : **2345 tests OK** (9 échecs attendus). Journal : `journaux/fonc/rc55-haut-suite.txt`.

## Limites
- **WebKit, le moteur de Safari, ne démarre pas sur cette machine** : il manque des bibliothèques système, et les installer est interdit ici. La recette le compte en échec plutôt que de le taire. Firefox n'est pas installé. Le cas Safari/Firefox n'est donc couvert que par une imitation sous Chromium. Il faut un essai réel sur le Mac ou l'iPhone du propriétaire après la mise en ligne.
