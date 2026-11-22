# Avis du relecteur indépendant (sous-agent Sonnet) — diff ab1d520..b11a121

Lecture seule. Texte du sous-agent, repris tel quel (condensé de la mise en forme uniquement).
Le sous-agent n'a lancé aucun test ; « preuve » = lu dans le code, « supposé » = non exécuté.

## Synthèse
Aucun bloquant, aucun point important. 3 constats mineurs, 3 informations.
Les 7 fonctions mémoïsées sont pures, leurs résultats immuables. Les 3 index sont sans risque pour les données.
Axe 3 sans objet : le code de calcul des sommes et des écarts n'est pas modifié.

## Axe 1 — mémoïsation et résultat périmé : RAS
- Preuve (`billing_rules.py:21-31, 30-45, 112-134`, `app.py:370-410`) : `fr_num`, `fr_g`, `to_zurich`, `fr_ts`, `ts_html`, `fr_exact`, `fr_days2` ne lisent ni date du jour, ni base, ni configuration, ni environnement, ni langue, ni utilisateur.
- `to_zurich` dépend de `ZURICH=ZoneInfo("Europe/Zurich")` (`billing_rules.py:94`), constante du processus ; une mise à jour tzdata exige de toute façon un redémarrage.
- `local_today`, `utc_now`, `local_date` non mémoïsées (la dernière appelle `to_zurich`, pure).
- Valeurs retournées immuables (`str`, `Markup`, `datetime` aware) : pas de mutation partagée.
- Clé complète : `typed=True` sépare 1 / 1.0 / True / Decimal ; `Decimal("1.10")` et `Decimal("1.1")`, `-0.0` et `0.0` donnent le même résultat ; `Markup` ≠ `str`. Erreurs jamais mises en cache.
- Le test `Memo` (`tests/test_perf_ecrans.py`) couvre 26 valeurs (changements d'heure, non hashables, erreurs) — non exécuté par le sous-agent.
- **Constat 1 (mineur)** : cache de 8192 entrées par fonction (7 fonctions, par processus), la clé garde l'argument ; si un filtre recevait un jour un long texte libre, jusqu'à 8192 textes resteraient en mémoire. Négligeable aujourd'hui (usages des filtres de gabarit non tous vérifiés — supposé). Garde-fou possible : ne pas cacher les `str` > 64 caractères.
- **Constat 2 (info)** : le seul risque d'invalidation viendrait d'un code/test remplaçant `rules.ZURICH` ou `rules.fr_num` en cours d'exécution ; aucun cas trouvé hors `test_perf_ecrans`.

## Axe 2 — index sûrs : RAS
- Preuve (`app.py:118-126, 327`) : trois `CREATE INDEX IF NOT EXISTS` (idempotents) via `ensure_perf_indexes`, appelée dans `init()` après les tables. Colonnes existantes dès le `CREATE TABLE` : `entries(project_id, work_date)`, `invoices(project_id, status, period_to)`, `audit(event)`. Index simples, non uniques, non partiels : aucune contrainte, donnée ou déclencheur modifié.
- Le test `Index` vérifie existence, idempotence (deux `init()` de plus), recréation sans toucher aux données, usage par le planificateur, pages identiques avec/sans index.
- Retour arrière rc48 sûr (`schema_checks.py:73-90`) : les contrôles ne testent que des index nommés, ils ne rejettent pas les index inconnus.
- **Constat 3 (mineur)** : la construction des index se fait dans le démarrage, sous verrou d'écriture SQLite. Base de test (3 000 saisies, 2 000 audits, 600 factures) : quelques ms. Sur une base de production bien plus grosse, mesurer `init()` sur la copie avant mise en ligne.
- **Constat 4 (info)** : `idx_audit_event` grossit à chaque écriture d'audit ; négligeable.

## Axe 3 — exactitude des montants : sans objet
- Preuve (`git diff` complet des 2 fichiers de code, 15 + 19 lignes) : aucune requête, aucun calcul, arrondi ou jointure modifié ; seulement version, `memo` et 3 index.
- `post_billing.variance_candidates` (`post_billing.py:168-179`) inchangé : son `EXISTS … a.event IN (…)` est simplement servi par `idx_audit_event`. Les `SUM(hours)` / `MIN(work_date)` sont les mêmes requêtes, servies par `idx_entries_project_date`. Un index ne peut pas changer un résultat ; aucun usage dépendant d'un ordre sans `ORDER BY` relevé.
- **Constat 5 (mineur)** : le message du commit `3373c4e` (« écarts post-facturation sans relire tout le journal », « sommes d'heures par mandat en une passe ») et `docs/RC49-NOTES.md` laissent croire à un nouvel algorithme ; l'effet vient des index. Reformuler les notes. La comparaison de 30 écrans sur la base fictive de 600 factures (`docs/PERF-ECRANS.md`) couvre le cas chargé (non relancée par le sous-agent).

## Axe 4 — autres risques : aucun visible
- `memo` utilise `functools.wraps` ; les filtres Jinja `nb`, `nbg`, `ts`, `qtyp`, `nbt` appellent bien la version mémoïsée. `test_calendrier.py` et `test_rc41_stc_gem.py` : seul le numéro de version change.
- Un cache par processus : pas de cohérence inter-processus à gérer ; `lru_cache` sûr entre threads (comportement standard, supposé).

## Verdict du sous-agent
Mise en ligne recommandée si la mesure de `init()` sur la copie de production passe.
