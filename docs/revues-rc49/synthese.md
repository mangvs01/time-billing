# Synthèse de la revue rc49 (BILL-REVUE-RC49)

Diff relu : ab1d520 (rc48, production) .. b11a121 (rc49 préparée). Un seul relecteur indépendant (sous-agent Sonnet, lecture seule), avis complet dans `avis-sonnet.md`. Aucun code modifié.
Vérification par l'agent principal : le diff de `app/` ne contient bien que version, `memo` (7 fonctions) et 3 index — aucune requête de calcul modifiée.

Limite : une seule famille de relecture (pas de ChatGPT ni de fable/opus, non demandés dans cette mission) ; le sous-agent n'a exécuté aucun test.

| # | Constat | Gravité | Décision | Pourquoi |
|---|---|---|---|---|
| 1 | Cache mémo borné à 8192 entrées/fonction, clé = argument ; un long texte libre y resterait | mineur | **Écarté** (aucune action) | Les filtres ne reçoivent que chiffres et horodatages ; mémoire négligeable. Garde-fou (ne pas cacher les `str` > 64 car.) à faire seulement si un filtre reçoit un jour du texte libre. |
| 2 | Invalidation seulement si du code remplace `rules.ZURICH`/`fr_num` à l'exécution | info | **Écarté** | Aucun cas dans le code ni les tests. |
| 3 | Création des index au démarrage, sous verrou d'écriture, durée inconnue sur la vraie base | mineur | **Retenu** | Mesurer `init()` sur une copie de la production avant mise en ligne (à ajouter à la liste de contrôle de déploiement ; aucune base de production touchée ici). |
| 4 | `idx_audit_event` grossit à chaque audit | info | **Écarté** | Négligeable, journal en ajout seul. |
| 5 | Notes/commit décrivent un « nouveau calcul » alors que seuls index et mémo changent | mineur | **Retenu** (correction de texte à faire par une mission autorisée à modifier) | Évite de chercher un algorithme inexistant ; ici aucune édition car mission en lecture seule. Formulation proposée : « index de lecture et formats mémoïsés, aucune requête modifiée ». |
| 6 | Mémoïsation : 7 fonctions pures, résultats immuables, clés complètes, erreurs non cachées | RAS | Constaté | Aucun résultat périmé possible (date, fuseau, réglages non lus). |
| 7 | Index : `IF NOT EXISTS`, simples, non uniques, retour arrière rc48 sûr | RAS | Constaté | Aucune contrainte ni donnée modifiée. |
| 8 | Exactitude des montants | RAS | Constaté | Aucun calcul modifié ; un index ne change pas un résultat. |

## Conclusion
Aucun bloquant. Deux points à traiter avant ou pendant la mise en ligne : (3) mesurer `init()` sur une copie de production, (5) corriger la formulation des notes. Décision de déploiement : au propriétaire.
