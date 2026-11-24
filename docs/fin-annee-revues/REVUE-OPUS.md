# Revue indépendante n° 1 — sous-agent « opus » (lecture seule)

Brief (identique pour les deux relecteurs, qui ne se voient pas) : exactitude comptable de la partie double ; cohérence F4 ↔ F5 ↔ F6 ↔ F7 ; sécurité (drapeau, accès, aucune fuite dans le journal) ; clarté pour un non-comptable. Relecture du code des lots F0 à F7 (base du commit `495fd82`), scripts de reproduction sur bases jetables fictives. Rien n'a été modifié par le relecteur. Texte ci-dessous : constats repris du rapport rendu (condensés, rien de retiré). Traitement : voir `SYNTHESE.md`.

**En bref (relecteur)** : 22 constats, 11 importants, aucun bloquant au sens strict ; les deux plus graves (R1, R2) font compter deux fois des encaissements ou du chiffre d'affaires.

| # | Axe | Gravité | Constat (lieu) |
|---|---|---|---|
| R1 | 1-2 | Important | Un paiement client pas encore rapproché est compté deux fois (solde du relevé + « encaissement attendu » de la facture) dans la trésorerie et le compte UBS du grand livre (`grandlivre/service.py:325-331`, `tresorerie/service.py:135-141`). Vérifié sur le jeu F4 : F3-09 (+1 500, « Facture 2026-31 ») ; la valeur de référence F6 « 63 607,34 » contient elle-même ce double compte ; compte d'attente 1099 négatif. Aucune alerte en trésorerie. QR-facture éteinte en production : la règle 1 ne joue jamais. |
| R2 | 1/4 | Important | Un paiement client classé en 3400 « Honoraires » double le chiffre d'affaires (`comptabilite/service.py:255-269`). Vérifié : produits +1 500. Le classement humain n'est plus jamais retouché. |
| R3 | 1 | Mineur | Annuler un rapprochement laisse le paiement classé en 1100 jusqu'au prochain « Classer » (`paiements/service.py:174-187`) : +1 500 compté deux fois. |
| R4 | 2 | Important | Le « bénéfice avant impôt » du grand livre ≠ celui des pages Impôt et Et si ? dès qu'un paiement est classé en 8900 (`grandlivre/service.py:389-390`) ; la phrase « Reste à payer au bilan » est fausse. Vérifié : 22 139,34 contre 23 339,34. |
| R5 | 1/4 | Important | Un solde d'ouverture 1280 avec coût horaire 0 crée une perte fictive (−20 000) : impôt sous-estimé (`grandlivre/service.py:353-357`). |
| R6 | 1 | Important | Le capital propre imposable inclut le compte courant de l'actionnaire 2850 (dette) : tous les comptes 28/29 (`impot/service.py:271-274`). Vérifié : 90 000 au lieu de 50 000. |
| R7 | 2 | Important | La trésorerie compte deux fois les acomptes futurs quand un « solde » est laissé à estimer (`tresorerie/service.py:179-192`). Vérifié : 6 910,72 de sorties au lieu de 3 910,72. |
| R8 | 2 | Important | Le grand livre ne détecte les charges récurrentes que dans l'année affichée : aucune charge annuelle, aucune charge mensuelle en janvier-février ; la trésorerie, elle, les voit (`grandlivre/service.py:296,306`). Bénéfice et impôt surévalués en début d'année. |
| R9 | 3 | Important | Un libellé bancaire avec un caractère de contrôle casse l'export Excel (500) et le message de l'exception, avec le libellé, finit dans le journal du serveur (`export.py:18-21`, `app.py:449`). Vérifié. |
| R10 | 4/2 | Important | La trésorerie peut afficher « OK » alors que l'impôt estimé n'y est pas compté (aucune alerte en tête de page). |
| R11 | 2/4 | Important | « Et si ? » montre le compte à la fin de l'horizon (ex. 28.02.2027), jamais au 31.12 : un report de décembre à janvier affiche « aucun écart » (`simulateur/fiches.py:63-73`). Lecture du code. |
| R12 | 1 | Mineur | Capital propre à 0 sans alerte quand aucun compte 28/29 n'est saisi (contredit « jamais 0 à la place d'une valeur manquante »). Lecture du code. |
| R13 | 3 | Mineur | Drapeau éteint, une mauvaise méthode révèle les routes : GET `/fin-annee/paiements/auto` → 405, OPTIONS → 200 avec `Allow` (`web.py:499-542`). Aucune donnée, aucun fichier. |
| R14 | 3 | Mineur | Un relevé de plus de 500 Ko passe par un fichier temporaire (Werkzeug) : la documentation F1 dit « jamais écrit sur le disque ». |
| R15 | 4 | Mineur | Page d'accueil périmée (« en préparation… aucun chiffre ») et renvoi à `FIN-ANNEE-F1` ; la « Vue d'ensemble » du plan (§ 1.1) n'existe pas. |
| R16 | 4 | Mineur | Dettes négatives et compte d'attente négatif au bilan sans explication. |
| R17 | 4 | Mineur | Export Excel : origine « impot » affichée en code brut ; « Lisez-moi » ne cite pas l'impôt estimé parmi le « Prévu ». |
| R18 | 2 | Mineur | Années ≠ année en cours : travaux en cours calculés avec les heures d'aujourd'hui ; la vue 2027 reprojette toutes les factures ouvertes. Lecture du code. |
| R19 | 2 | Mineur | Un reste à payer exactement nul est traité comme inconnu (`tresorerie/service.py:183`). |
| R20 | 3 | Remarque | Les saisies privées de « Et si ? » (taux marginal, salaires) passent dans l'URL (formulaire GET) : historique du navigateur, journal du proxy éventuel (Gunicorn n'a pas de journal d'accès ; Caddy non vérifié). |
| R21 | 1 | Mineur | Supprimer un relevé qui en recoupe un autre crée un trou silencieux (seule l'alerte d'écart de banque le signale). Lecture du code. |
| R22 | 4 | Mineur (limite documentée) | Le badge [S] vert « Source » rassure plus qu'il ne faut : il est sur le taux fédéral dont le statut est « à vérifier » ; dans le plan, [S] voulait dire « à confirmer ». |

**Trouvé juste** : toute écriture déséquilibrée refusée, centimes entiers ; bilan équilibré aux 3 colonnes, signes cohérents ; travaux en cours et carnet ne se recoupent pas, valeur de vente jamais en produit ; brouillons jamais créances ; avoirs et compensations soldent les débiteurs ; formule d'impôt exacte, jamais négatif, rien sans taux saisi ; acomptes 2208 pas en charge ; simulateur n'écrit que dans `fin_scenario` et le journal ; drapeau éteint = 404 (méthodes correctes), flux .ics public sans donnée ; `login_required` partout ; contrôle d'origine + SameSite ; SQL paramétré ; Jinja échappé ; SVG sans texte libre ; DOCTYPE/entités XML refusés ; facturation ouverte en `mode=ro` ; journal en codes seulement ; aucun réseau.
**Non vérifié par le relecteur** : vrai relevé UBS ; exactitude fiscale ; journaux Caddy, permissions réelles, chiffrement du disque ; rendu à l'écran ; suite complète ; R11, R12, R18, R21 par lecture seulement.
