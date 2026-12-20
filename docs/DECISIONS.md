# Décisions d'architecture — Guichet IA (PariDemo)

> Journal des décisions d'architecture (ADR) du projet **Guichet IA**, assistant interne fictif de
> l'opérateur de paris **PariDemo**. Chaque décision précise le contexte, le choix retenu, les
> alternatives écartées et les conséquences concrètes pour l'implémentation et l'exploitation.
> Format : contexte → décision → alternatives → conséquences → vérification.

## ADR-001 — API FastAPI sans état, montée en charge horizontale

**Contexte.** Plusieurs instances doivent pouvoir traiter n'importe quelle requête derrière un
répartiteur, sans perte de session ni d'approbation en cours lors d'un redémarrage.

**Décision.** FastAPI + Pydantic v2, processus sans état. Aucun état métier, compteur, cache
utilisateur ou graphe n'est conservé en mémoire locale. Les jetons d'accès sont signés et de courte
durée (15 min) ; les jetons de renouvellement sont opaques et leur empreinte est stockée côté
serveur. Les permissions sont recalculées côté serveur à partir du rôle et de l'agence, jamais
déduites d'une simple revendication du client. Les checkpoints LangGraph sont dans PostgreSQL, les
notifications SSE passent par Redis Pub/Sub, les quotas et verrous dans Redis.

**Alternatives écartées.** Sessions serveur en mémoire ou fichiers locaux (incompatibles avec
plusieurs instances) ; sticky sessions comme seule solution (ne protège pas d'un redémarrage) ;
jetons JWT portant les permissions elles-mêmes (une révocation de rôle serait trop lente).

**Conséquences.** Une instance peut être ajoutée ou retirée à tout moment. Toute écriture partagée
passe par PostgreSQL ou Redis. Une indisponibilité Redis dégrade les protections : les écritures et
appels LLM sont refusés (`fail-closed`), ce qui est préférable à un contournement silencieux des
quotas et de l'idempotence.

**Vérification.** Test à deux instances API partageant PostgreSQL et Redis ; test de redémarrage
pendant une attente d'approbation ; test d'expiration et de révocation de jeton.

## ADR-002 — SQLAlchemy 2 asynchrone avec `asyncpg` et pool borné

**Contexte.** Les routes appellent la base, Redis et parfois un LLM. Un accès synchrone bloquant
limiterait le nombre de requêtes concurrentes par instance et un pool non borné saturerait
PostgreSQL en cas de pic.

**Décision.** SQLAlchemy 2 en mode asynchrone avec `asyncpg`. Pool configurable par variables
d'environnement (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT_SECONDS`,
`DB_POOL_RECYCLE_SECONDS`, `DB_POOL_PRE_PING`). Les transactions sont courtes et une connexion
n'est jamais détenue pendant un appel LLM ou HTTP externe. Des timeouts `statement_timeout` et
`lock_timeout` sont appliqués par défaut. Le code reste compatible avec un pooler externe type
PgBouncer en mode transaction : aucune session ne stocke d'état applicatif entre requêtes.

**Alternatives écartées.** SQLAlchemy synchrone exécuté dans un threadpool (plus difficile à
raisonner, consomme des threads sous forte concurrence) ; accès SQL brut dispersé (pas de typage ni
de migrations cohérentes) ; pool par requête (coût de connexion et saturation).

**Conséquences.** Les tests d'intégration utilisent la même pile asynchrone sur une base de test
dédiée. Les requêtes lentes sont visibles dans les traces OTel et les métriques de pool. Une
transaction ne doit jamais englober un appel réseau externe.

**Vérification.** Test de libération de connexion pendant un faux appel LLM lent ; test des
timeouts SQL ; métriques de pool exposées et testées.

## ADR-003 — PostgreSQL + pgvector et recherche hybride

**Contexte.** Il faut stocker les données métier, le journal d'audit, les checkpoints du graphe et
rechercher des passages documentaires en français, y compris sur des chiffres, des dates et des
références de documents.

**Décision.** PostgreSQL 16 avec l'extension `pgvector` comme source de vérité unique. La recherche
est hybride : similarité cosinus vectorielle (index HNSW `vector_cosine_ops`) et recherche plein
texte française (`tsvector` + index GIN), fusionnées par Reciprocal Rank Fusion (RRF) avec un seuil
de pertinence. Les chunks appartiennent à un couple `(document_id, document_version)` ; une seule
version par document est `active`.

**Alternatives écartées.** Base vectorielle dédiée (deux sources de vérité, sauvegardes et
transactions croisées plus complexes) ; recherche vectorielle seule (moins fiable sur les montants
et seuils exacts) ; recherche mot-clé seule (manque les reformulations en langage naturel).

**Conséquences.** Les migrations et index sont gérés par Alembic. Un changement de modèle
d'embeddings impose une réindexation complète par le worker, sans couper la recherche grâce au
versionnement des documents. Le filtrage par version active évite de citer un ancien règlement.

**Vérification.** Jeu doré de 50 questions du corpus ; Hit@3 ≥ 0,9 ; test de question hors corpus
sous le seuil ; test de bascule de version pendant une recherche.

## ADR-004 — Embeddings locaux multilingues avec `fastembed`

**Contexte.** Le corpus et les questions sont en français ; l'application doit fonctionner en démo
et en CI sans dépendre d'un service d'embeddings payant ou réseau.

**Décision.** `fastembed` avec le modèle multilingue
`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384 dimensions), téléchargé dans le
`.cache/` du projet en développement. En production, le modèle est pré-téléchargé au build de
l'image ou monté depuis un volume partagé en lecture seule ; aucune instance ne le télécharge à la
volée.

**Alternatives écartées.** API d'embeddings distante (coût, latence, dépendance réseau, données
envoyées dehors) ; modèle français monolingue (moins robuste aux mélanges de termes anglais du
code et des documents) ; modèle trop volumineux (empreinte mémoire et temps de démarrage
incompatibles avec plusieurs instances).

**Conséquences.** La dimension 384 est fixée dans `EMBEDDING_DIMENSIONS` et dans la colonne
`vector(384)`. Le cache local ne doit jamais être commité ni inclus dans l'image via `.env.dev`.
Un changement de modèle nécessite une migration de dimension ou une nouvelle table et une
réindexation par job.

**Vérification.** Test d'ingestion avec cache local ; test que le modèle n'est pas téléchargé
pendant les tests ; mesure de latence d'embedding et de taille mémoire dans la CI ou en local.

## ADR-005 — Redis pour la coordination et file de tâches `arq` avec worker séparé

**Contexte.** L'API doit rester réactive, limiter les abus, partager un disjoncteur entre
instances, diffuser les approbations en temps réel et déléguer les traitements longs (ingestion,
réindexation, rétention de l'audit, exports).

**Décision.** Redis 7 porte : le cache de retrieval, le rate limiting et les quotas (scripts Lua
atomiques), les verrous et clés d'idempotence, l'état partagé du disjoncteur, le Pub/Sub SSE et la
**file de tâches `arq`**. Un déploiement worker distinct exécute les jobs `arq` avec concurrence,
timeouts, nouvelles tentatives et identifiants idempotents. Les migrations Alembic restent un job
dédié, pas un effet de bord du démarrage de l'API.

**Alternatives écartées.** `BackgroundTasks` FastAPI (perdu au redémarrage, pas de reprise ni de
suivi) ; Celery + RabbitMQ (pile plus lourde pour un besoin majoritairement Python/asyncio) ;
cron dans le conteneur API (couplage et duplication entre instances) ; état en mémoire (incompatible
avec plusieurs instances).

**Conséquences.** Un job d'ingestion est rejouable sans doublon grâce à une clé dérivée du contenu
et du modèle. Une panne de l'API n'interrompt pas une ingestion. La profondeur de file, la durée
des jobs et les échecs sont exposés en métriques Prometheus. En développement, le worker se lance à
part avec les mêmes variables d'environnement que l'API.

**Vérification.** Test de rejeu d'ingestion après crash ; test de réindexation pendant une recherche
concurrente ; test de visibilité d'un job échoué ; test SSE entre deux instances.

## ADR-006 — Résilience des appels LLM et mode démo déterministe

**Contexte.** Un fournisseur LLM peut être lent, limiter le débit ou tomber en panne. Aucune clé
n'est fournie dans l'environnement de développement ni de CI, mais toute l'application doit tourner
et les tests doivent passer sans appel réseau.

**Décision.** Sans `LLM_API_KEY`, l'application utilise un faux LLM déterministe à base de règles et
de gabarits (`llm_mode=demo`) ; les tests bloquent les sockets sortantes. Avec une clé, le client
`langchain-openai` asynchrone appelle l'API compatible OpenAI configurée par `LLM_BASE_URL`,
`LLM_API_KEY` et `LLM_MODEL`. Chaque appel applique un timeout explicite, au plus
`LLM_MAX_RETRIES` tentatives avec attente exponentielle et jitter sur les erreurs transitoires
(timeout, 429, 5xx) uniquement, une échéance globale de requête et un plafond de tokens. Un
disjoncteur partagé dans Redis passe en `open` au-delà d'un seuil d'échecs, puis sonde en
`half-open`. Un fournisseur de secours compatible OpenAI (`LLM_FALLBACK_*`) peut prendre le relais.
Si les deux échouent ou si le disjoncteur reste ouvert, l'agent applique **fail-closed** : aucune
action d'outil d'écriture, escalade humaine tracée.

**Alternatives écartées.** Retry infini ou sans backoff (amplifie les pannes et sature l'échéance) ;
disjoncteur uniquement en mémoire (état différent par instance) ; bascule silencieuse vers le mode
démo quand une clé réelle est configurée (tromperait l'utilisateur sur le mode utilisé).

**Conséquences.** Le mode `demo` et le mode `live` partagent le même graphe, les mêmes politiques,
les mêmes outils et les mêmes garde-fous. Les métriques exposent les appels, les tokens, l'état du
disjoncteur et les bascules de secours ; les logs indiquent clairement `llm_mode` et le modèle.
Aucune clé n'est cherchée sur le serveur ni journalisée.

**Vérification.** Tests unitaires de retry/backoff, timeout, disjoncteur, bascule secours et
fail-closed ; test de non-appel réseau en mode demo ; test qu'une erreur 4xx n'est pas réessayée.

## ADR-007 — Outils typés, permissions en intersection et validation humaine 4 yeux

**Contexte.** Les agents IA ne doivent pas disposer de plus de droits que l'employé, ni exécuter
seuls une action financière ou une décision de conformité.

**Décision.** Chaque outil est une fonction Python typée avec un schéma Pydantic fermé ; aucun SQL
libre, aucun HTTP générique, aucun `**kwargs`, aucune concaténation SQL. La permission effective est
l'intersection du rôle humain, du profil de l'agent et du profil de l'outil. Les actions sont
classées en lecture, écriture directe autorisée (auto-exclusion, baisse de limite, annulation dans
la fenêtre des 5 minutes, création de réclamation ou d'alerte, etc.) et écriture sensible
(remboursement exceptionnel, gel, levée de gel, décision KYC, clôture). Une action sensible est
proposée avec arguments et empreinte SHA-256, puis validée par un humain différent du demandeur et
de l'agent selon le principe des 4 yeux. Seuils : ≤ 75 000 FCFA un approbateur habilité ; > 75 000 FCFA et
≤ 750 000 FCFA superviseur ou conformité ; > 750 000 FCFA double validation superviseur puis conformité. Une
approbation expire après 24 h et toute modification d'arguments l'invalide. Les réponses motivées et
les décisions défavorables sont également validées par l'humain habilité.

**Alternatives écartées.** Laisser le LLM appeler des APIs arbitraires (surface d'attaque
incontrôlable) ; validation humaine uniquement côté interface (contournable par API) ; auto-validation
par le demandeur ou un agent (viole les 4 yeux) ; rendre toutes les écritures sensibles (bloquerait
l'auto-exclusion protectrice immédiate).

**Conséquences.** Le registre d'outils et la politique sont la seule voie d'exécution ; même en mode
démo, les mêmes contrôles s'appliquent. Les outils de changement d'IBAN, de versement tiers, de
suppression d'audit ou d'accès aux secrets n'existent pas. Les refus sont explicites et journalisés.
La procédure opérationnelle complète est dans `corpus/13-glossaire.md`,
`corpus/15-securite-comptes-acces.md` et `corpus/17-actions-sensibles-validation-humaine.md`.

**Vérification.** Matrice croisée rôles × outils ; tests d'arguments invalides ; test
d'auto-approbation refusée ; test d'altération d'arguments entre proposition et exécution ; test
d'action sensible sans approbation.

## ADR-008 — Idempotence des actions d'outils

**Contexte.** Un double clic, un rejeu réseau, une reprise de graphe ou deux instances concurrentes
ne doivent jamais produire deux remboursements ou deux écritures.

**Décision.** Toute action mutante porte une clé d'idempotence. Pour une action proposée par un
agent, elle est dérivée de façon déterministe de `(run_id, action, hash des arguments canoniques)` ;
pour une action HTTP de console, l'en-tête `Idempotency-Key` est obligatoire et lié à l'employé.
Redis (`SET NX EX`) fournit un verrou rapide, mais la source de vérité est la contrainte unique
`TOOL_CALL.idempotency_key` en PostgreSQL (et la proposition d'approbation). Même clé + mêmes
arguments → résultat initial rejoué sans nouvel effet ; même clé + arguments différents →
`409 Conflict` sans exécution. L'approbation est liée au hash des arguments.

**Alternatives écartées.** Déduplication uniquement applicative en mémoire (perdue au redémarrage
et non partagée) ; clé aléatoire par requête (ne protège pas du rejeu) ; contrainte uniquement
Redis (perte possible en cas d'éviction ou de restauration).

**Conséquences.** Les actions sont sûres à réessayer côté client. Les tests concurrents doivent
vérifier qu'une seule ligne d'exécution est créée. Les clés expirées côté Redis restent protégées
par la contrainte PostgreSQL ; la table des clés est purgée selon une politique de rétention
documentée.

**Vérification.** Test de deux requêtes simultanées avec la même clé ; test de rejeu après
redémarrage ; test même clé + arguments modifiés → 409 ; test qu'un remboursement n'est exécuté
qu'une fois.

## ADR-009 — Limite de débit et quotas dans Redis

**Contexte.** Un poste interne compromis, une boucle d'agent ou un usage abusif ne doit pas épuiser
les connexions PostgreSQL, le budget LLM ou saturer la file d'ingestion.

**Décision.** Limiteur atomique en Lua (fenêtre glissante + burst) par employé, agence, IP et route,
avec en-têtes `RateLimit-*` et réponse `429` + `Retry-After`. Des quotas métier persistants dans
Redis limitent en plus les appels LLM par employé, par agence et par jour, les tokens et les
ingestions simultanées. Les routes coûteuses (création de demande, LLM, ingestion) ont un coût plus
élevé. En cas d'indisponibilité de Redis, les écritures et appels LLM sont refusés et
`/health/ready` échoue.

**Alternatives écartées.** Limiteur en mémoire par instance (contournable en changeant d'instance) ;
limiteur uniquement au niveau de l'Ingress (ne connaît pas l'employé ni le quota métier) ; laisser
Redis en mode dégradé sans protection (risque de saturation et de dépassement de budget).

**Conséquences.** La protection est cohérente entre instances et observable en métriques. Les tests
doivent simuler Redis indisponible pour vérifier le comportement fail-closed et la readiness.

**Vérification.** Test de dépassement de débit et d'en-têtes ; test de quota LLM journalier ; test
Redis coupé → écriture refusée et `/health/ready` en 503.

## ADR-010 — Observabilité : logs JSON, OpenTelemetry, Prometheus et sondes

**Contexte.** En production multi-instances, il faut corréler une requête, un job, une étape de
graphe, un appel d'outil et un événement d'audit, sans jamais journaliser de secret ni de PII.

**Décision.** Logs **JSON structurés** sur stdout (horodatage UTC, niveau, service, environnement,
version, `trace_id`, `span_id`, `request_id`, route/job, latence, statut, employé pseudonymisé) avec
un processeur de rédaction partagé. Traces **OpenTelemetry** exportées en OTLP (requête HTTP, SQL,
Redis, étape de graphe, retrieval, outil, LLM, job), propagation W3C `traceparent` et corrélation
avec le `trace_id` de l'audit. Métriques **Prometheus** sur `/metrics` : HTTP, pool SQL, retrieval,
LLM (tokens, latence, disjoncteur, secours), outils, approbations en attente, jobs `arq`, erreurs
d'audit. `/metrics` est réservé au réseau interne (NetworkPolicy Kubernetes, non publié sur
l'Ingress). Sondes `/health/live` (processus seul) et `/health/ready` (PostgreSQL, Redis, version
Alembic attendue ; le LLM n'est pas bloquant). Aucun secret ni PII dans les logs, les spans ou les
métriques.

**Alternatives écartées.** Logs texte libres (difficiles à corréler) ; agent APM propriétaire imposé
(la pile OTel/Prometheus est standard et ouverte) ; exposer `/metrics` publiquement (fuite
d'information) ; faire dépendre la readiness du LLM (rendrait l'application indisponible alors
qu'elle sait fonctionner en mode démo/escalade).

**Conséquences.** Les tests vérifient la présence du `trace_id` dans les logs et les spans, l'absence
de secret/PII, les codes des sondes et l'exposition des métriques clés. Le collecteur OTLP est
optionnel en développement (`OTEL_ENABLED=false`).

**Vérification.** Tests de logs JSON et rédaction ; test `/metrics` ; test `/health/live` sans
dépendance ; test `/health/ready` 503 si DB/Redis HS ; test de corrélation trace/audit.

## ADR-011 — Migrations Alembic sans coupure et index adaptés

**Contexte.** Une mise à jour de schéma ne doit pas bloquer les écritures ni casser les instances
encore sur la version précédente pendant un déploiement progressif.

**Décision.** Migrations expand/contract compatibles N et N-1 : ajout de colonnes nullables ou avec
valeur par défaut, déploiement du code, nettoyage dans une release ultérieure. En production, les
index sont créés avec `CREATE INDEX CONCURRENTLY` hors transaction (bloc `autocommit_block`), les
contraintes lourdes ajoutées `NOT VALID` puis validées séparément, avec `lock_timeout` et
`statement_timeout` courts. Les migrations tournent dans un **Job Kubernetes** avant la mise à jour
des Deployments ; les migrations de données volumineuses passent par des jobs `arq` par lots. Les
index sont listés au § 3.2 du plan (HNSW, GIN, index uniques partiels, index de liste, index
d'audit).

**Alternatives écartées.** `Base.metadata.create_all` au démarrage (pas d'historique, conflits entre
instances) ; migrations dans le conteneur API au boot (course entre replicas et rollback
impossible) ; `ALTER TABLE` lourd dans une transaction longue (blocage des écritures).

**Conséquences.** Chaque migration doit être testée en upgrade et downgrade sur une base de test. Un
changement de modèle d'embeddings se traite par une nouvelle version de colonne/table et une
réindexation, pas par un `ALTER` bloquant. La CI vérifie la présence des index attendus et le
passage des migrations sur une base vide et sur le seed.

**Vérification.** Test migration complète + downgrade ; test index `CONCURRENTLY` ; test seed sur
schéma migré ; revue de compatibilité N-1 des requêtes.

## ADR-012 — Journal d'audit en ajout seul, partitionné et à rétention de 5 ans

**Contexte.** Les décisions des agents et les actions sensibles doivent être traçables, infalsifiables
et conservées conformément au document 14, sans faire grossir indéfiniment une table unique.

**Décision.** `AUDIT_EVENT` est partitionnée par mois sur `created_at`, en ajout seul, avec chaînage
`prev_hash`/`event_hash` (SHA-256 du payload canonique expurgé et de l'horodatage). Le rôle
applicatif n'a que `INSERT`/`SELECT` ; aucune mise à jour ni suppression n'est exposée par l'API ou
un outil LLM. Un job `arq` quotidien vérifie la chaîne et calcule une ancre journalière. La rétention
par défaut est de **5 ans** (`AUDIT_RETENTION_DAYS=1826`, minimum non réductible), alignée sur le
document 14. Un job nocturne archive (si activé) les partitions échues dans un stockage à écriture
unique, vérifie l'archive puis détache et supprime la partition ; la purge écrit elle-même un
événement d'audit et un mode dry-run permet de la tester. Les journaux techniques JSON ont une
rétention courte distincte (90 jours) et ne contiennent pas de PII en clair.

**Alternatives écartées.** Table non partitionnée avec `DELETE` périodique (coûteux, verrouille et
ne garantit pas l'immutabilité) ; suppression manuelle par un administrateur (risque de fraude
interne) ; rétention infinie (coût et exposition inutiles) ; rétention plus courte que les pièces
KYC (incohérente avec le document 14).

**Conséquences.** Les sauvegardes doivent inclure les partitions et les ancres. Une vérification de
chaîne détecte toute altération ; les tests de privilèges vérifient qu'aucun rôle applicatif ne peut
modifier une ligne. L'archivage externe est optionnel en démo (`AUDIT_ARCHIVE_ENABLED=false`).

**Vérification.** Test de chaîne valide puis altérée ; test d'insertion seule pour le rôle
applicatif ; test dry-run de sélection des partitions échues ; test de purge tracée ; test de
rétention configurée.

## ADR-013 — Configuration 12-factor, secrets hors image et manifests Kubernetes

**Contexte.** Le même artefact doit tourner en développement, CI, préproduction et production sans
contenir de secret ni dépendre d'un fichier local.

**Décision.** Configuration lue depuis l'environnement avec `pydantic-settings` et validée au
démarrage. `.env.dev` est utilisé uniquement en développement local, ignoré par git, jamais affiché,
journalisé ni commité ; `.env.example` contient des valeurs factices. L'image Docker multi-étapes
est non-root, avec système de fichiers lecture seule, sans capacités supplémentaires, et
`.dockerignore` exclut `.env*`, `.git`, `.venv`, `.cache/` local et les artefacts de test. En
Kubernetes, la configuration non sensible est dans un ConfigMap, les secrets dans des Secrets gérés
par la plateforme (External Secrets / CSI), les Deployments API et worker sont séparés, avec HPA,
PDB, NetworkPolicy, Job de migration, probes et ServiceMonitor. En mode production, le modèle
d'embeddings est pré-téléchargé au build ou provient d'un volume en lecture seule. `LLM_*` est lu
depuis l'environnement ; aucune clé n'est cherchée sur le serveur ; secrets absents des logs.

**Alternatives écartées.** Copier `.env` dans l'image (fuite de secrets) ; fichiers de configuration
par environnement dans le dépôt (dérive et secrets versionnés) ; exécution en root (surface
d'attaque inutile) ; demander les secrets à un service externe non prévu (hors périmètre).

**Conséquences.** Les variables obligatoires sont validées au démarrage ; une variable manquante
empêche un démarrage incohérent. La CI recherche les secrets, inspecte l'image et valide
statiquement les manifests (`kubeconform`). Docker et Kubernetes ne pouvant pas être exécutés dans
l'environnement local de cette étape, leur validation est statique et signalée dans `SUIVI.md`.

**Vérification.** Test de configuration manquante/invalide ; test que `.env.dev` n'est pas suivi par
git ; inspection de l'image (`docker inspect` en CI) ; `kubeconform` ; grep de secrets.

## ADR-014 — Console web interne légère, sans chaîne Node

**Contexte.** La démo doit être lisible en 10 minutes par un recruteur technique, sans installer un
écosystème frontend ni multiplier les processus.

**Décision.** Une console web interne légère en HTML/JS servi par FastAPI (sans build ni dépendance
npm), complétée par Swagger/OpenAPI. Elle montre les demandes, la trace, les sources, les
approbations en attente, le journal d'audit, l'état `llm_mode` et les métriques principales. Elle
appelle les mêmes endpoints authentifiés et applique les mêmes règles serveur ; elle n'a aucun
privilège propre.

**Alternatives écartées.** Application React séparée (coût de build, image et déploiement
supplémentaires pour un besoin de démonstration interne) ; interface en ligne de commande seule
(moins parlante pour montrer les validations et la traçabilité).

**Conséquences.** Un seul artefact API sert l'interface et l'OpenAPI. La console reste désactivable
par `CONSOLE_ENABLED=false` en production si seuls les postes internes via API sont voulus. Les
tests d'API restent la source de vérité des contrats.

**Vérification.** Test de chargement de la console ; parcours de démonstration complet via l'API et
la console ; test que la console ne contourne aucune autorisation.

## ADR-015 — Corpus et seed fictifs, versionnés et cohérents

**Contexte.** La qualité des réponses, des garde-fous et de la démo dépend d'un corpus documentaire
précis et de données de démonstration réalistes, sans aucune donnée réelle ni ressemblance avec un
opérateur existant.

**Décision.** Le corpus comprend **17 documents Markdown** en français dans `corpus/` (documents 01
à 17), avec en-tête YAML (`doc_id`, `title`, `version`, `effective_date`, `owner`, `classification`,
`tags`). Les règles fictives (retenue de 10 % au-delà de 500 000 FCFA de gain net par ticket, plafonds
N0/N1/N2, délais, 42 agences, 2FA, 4 yeux) sont cohérentes entre documents et seed. Le seed
`seed/clients.json`, `seed/tickets.json`, `seed/payments.json` couvre 10 clients, 10 demandes
`T-2026-0041` à `T-2026-0050` et 19 opérations `P-2026-000101` à `P-2026-000119`, avec des
scénarios alignés sur la démo (gain 760 000 FCFA, KYC N0, auto-exclusion, fraude/IBAN tiers, non-partant,
injection de prompt, réclamation de délai, mineur présumé). Aucun IBAN complet, numéro de carte,
pièce d'identité ou secret n'y figure : seuls les 4 derniers chiffres d'IBAN et une empreinte
factice sont présents. L'ingestion vérifie le SHA-256 de chaque document et versionne les
documents ; le chargeur de seed est idempotent et réservé au développement/démo/tests.

**Alternatives écartées.** Corpus généré au hasard ou sans chiffres (réponses non vérifiables) ;
données de démo copiées d'un opérateur réel (prohibé et dangereux) ; seed non idempotent (tests et
démo non reproductibles).

**Conséquences.** Les tests RAG et d'évaluation s'appuient sur des réponses factuelles précises. Un
changement de règle impose de mettre à jour le ou les documents concernés, le seed si nécessaire et
le jeu doré. Toute référence de document dans une réponse est vérifiable.

**Vérification.** Validation JSON du seed et du frontmatter ; test de cohérence des références et
des montants ; test que le seed est rejouable sans doublon ; test de SHA-256 du corpus ; scan
confirmant l'absence d'IBAN complet ou de secret.

## ADR-016 — Socle d'authentification : Argon2id, JWT courts et scopes recalculés

**Contexte.** Le socle doit livrer une authentification exploitable en production multi-instances
sans session serveur en mémoire, tout en préparant la matrice de rôles et les approbations 4 yeux.

**Décision.** Les mots de passe sont hachés avec **Argon2id** (`argon2-cffi`) et les hashes seuls
sont stockés. `POST /auth/token` implémente le flux mot de passe OAuth2 (`OAuth2PasswordRequestForm`)
et délivre un **JWT HS256** court (`AUTH_ACCESS_TOKEN_TTL_SECONDS`, 15 min par défaut) avec `sub`,
`email`, `role`, `agency_id`, `scopes`, `iss`, `aud`, `iat`, `exp`, `jti`. Les scopes grossiers sont
`agent`, `superviseur`, `admin`, dérivés du rôle (`ROLE_SCOPES` dans `app/core/security.py`). Toute
requête protégée relit l'employé en base et **recalcule ses scopes** : les permissions effectives
sont l'intersection des scopes du jeton et des scopes actuels du rôle, afin qu'un changement de rôle
ou une désactivation s'applique immédiatement. Les échecs de connexion sont audités (empreinte
d'e-mail tronquée, sans PII en clair) et soumis au rate limiting par IP. Le jeton de rafraîchissement
opaque reste prévu pour le jalon API complète ; aucun secret par défaut n'est accepté en production
(`AUTH_JWT_SECRET` factice refusé).

**Alternatives écartées.** Sessions serveur en mémoire (incompatibles multi-instances) ; JWT longs
sans relire la base (révocation trop lente) ; bcrypt (Argon2id est l'état de l'art recommandé) ;
scopes auto-déclarés par le client (élévation de privilèges).

**Conséquences.** L'API reste sans état ; une requête protégée coûte une lecture employé par clé
primaire et une vérification de jeton. Les tests couvrent signature, expiration, mauvais secret,
scopes demandés invalides et désactivation par recalcul côté serveur.

**Vérification.** `tests/test_security.py`, `tests/test_health_auth.py` (flux token, `/auth/me`,
401, 400 sur scope non autorisé).

## ADR-017 — Limiteur de débit Redis : token bucket atomique et fail-closed

**Contexte.** La protection doit être partagée entre instances et résister à un poste interne
compromis ou à une boucle d'agent, sans dépendre de l'horloge locale d'une instance.

**Décision.** Un script **Lua atomique** implémente un token bucket par clé Redis
(`guichet:rate:{scope}:{subject}`) : capacité `RATE_LIMIT_BURST`, recharge
`RATE_LIMIT_REQUESTS_PER_MINUTE` par minute, horodatage fourni par `redis.call('TIME')`. Les routes
authentifiées utilisent la clé `api:{employee_id}` (limite par utilisateur, cohérente entre
instances) ; `/auth/token` utilise `auth:ip:{client_ip}`. Chaque réponse porte `RateLimit-Limit`,
`RateLimit-Remaining`, `RateLimit-Reset` ; un refus renvoie `429` avec `Retry-After`. Une
indisponibilité Redis lève `RateLimitBackendError` et renvoie `503` (fail-closed) plutôt que de
laisser passer le trafic ; `/health/ready` échoue aussi. Les décisions sont comptées dans la métrique
Prometheus `guichet_rate_limit_decisions_total`.

**Alternatives écartées.** Compteur en mémoire (contournable en changeant d'instance) ; fenêtre
fixe simple (effets de bord aux frontières) ; laisser passer en cas de panne Redis (contournement
silencieux).

**Conséquences.** Un pic court est absorbé jusqu'à la capacité du burst puis le débit soutenu est
limité. Les tests nettoient leurs clés Redis et vérifient burst, refus, isolation par sujet et
fail-closed.

**Vérification.** `tests/test_rate_limit.py`, `tests/test_health_auth.py` (429 et en-têtes).

## ADR-018 — Mise en œuvre initiale de l'audit et du socle base de données

**Contexte.** Le socle doit rendre les décisions traçables et prouver la compatibilité des
migrations avec les exigences de production (partitionnement, index concurrents, chaînage).

**Décision.** `audit_events` est créée partitionnée par mois (`RANGE (created_at)`) avec partitions
initiales et partition par défaut, index trace/acteur et BRIN sur la date ; un trigger refuse
`UPDATE`/`DELETE`. `record_audit_event` prend un verrou consultatif transactionnel
(`pg_advisory_xact_lock`), lit le dernier `event_hash` puis calcule
`sha256(prev_hash | payload canonique expurgé | created_at ISO)` ; `verify_audit_chain` recalcule
toute la chaîne. Le payload est expurgé par `guardrails/redaction.py` avant stockage. La migration
`0001_initial` crée l'extension `vector`, la colonne `vector(384)`, la colonne générée
`tsvector('french', content)`, les index HNSW/GIN en `CREATE INDEX CONCURRENTLY` hors transaction,
et les index uniques partiels (version active de document, approbations en attente). `Settings`
normalise une URL PostgreSQL fournie avec un autre pilote (`postgresql+psycopg://`) vers
`postgresql+asyncpg://` pour que `.env.dev` reste utilisable sans être modifié ni affiché. Les
tests créent une base dédiée `guichet_ia_test` par la session et bloquent les sockets sortantes
hors loopback.

**Alternatives écartées.** `create_all` au démarrage (pas d'historique ni de maîtrise des index) ;
table d'audit non partitionnée (croissance et purge coûteuses) ; trigger/chaînage appliqués
uniquement en Python (contournables par SQL direct) ; tests sur la base de démo (risque de
pollution).

**Conséquences.** Les partitions futures et la purge/archivage après 5 ans seront pilotés par le
worker `arq` au jalon exploitation ; la migration est testée en upgrade → downgrade → upgrade et
les index critiques sont présents.

**Vérification.** `tests/test_audit.py`, `tests/test_migrations_schema.py`, `tests/test_seed.py`.

## ADR-019 — Mise en œuvre du RAG : découpage, seuil, ancrage et cache

**Contexte.** Le jalon RAG doit répondre en français uniquement à partir du corpus fictif, citer la
bonne section, refuser proprement le hors-corpus, rester utilisable sans clé LLM et ne jamais tenir
de connexion PostgreSQL pendant un calcul d'embedding ou un appel LLM.

**Décision.** Le corpus est découpé de façon déterministe par titres `##`/`###`
(`app/rag/chunking.py`) : le titre parent est conservé dans le contenu indexé d'une sous-section,
ce qui rend les questions FAQ et les tableaux retrouvables par le plein texte ; les sections de
plus de `CHUNK_MAX_CHARS` (1 200) sont découpées en fenêtres avec `CHUNK_OVERLAP_CHARS` (200) de
chevauchement. Les chunks ont un ordinal unique par `(document_id, document_version)` et sont
embeddés par `fastembed` local (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`,
384 dimensions) depuis `.cache/fastembed`, en mode `local_files_only` en production et dans les
tests. L'ingestion par défaut est idempotente (empreinte SHA-256 + présence des chunks) ; `--force`
/ `make reindex` remplace les chunks actifs, et un job `arq` (`ingest_corpus_job`) permet de la
déporter dans le worker séparé (`make worker`, `make ingest-async`). Chaque écriture de document
archive l'ancienne version, remplace les chunks de la version cible et l'active dans une même
transaction courte, après le calcul des embeddings hors transaction.

La recherche (`app/rag/retrieval.py`) combine le cosinus pgvector (index HNSW) et `ts_rank_cd`
sur le `tsvector` français généré (index GIN), avec `RETRIEVAL_CANDIDATE_LIMIT` candidats par voie
et fusion RRF de paramètre `RETRIEVAL_RRF_K`. Avant fusion, les mots vides français de question
sont retirés pour construire une requête lexicale en OR et calculer la couverture de lexèmes
réellement stemmés par PostgreSQL. Un passage n'est retenu que si `vector_score >=
RETRIEVAL_MIN_SCORE` et que (couverture lexicale >= `RETRIEVAL_MIN_LEXICAL_COVERAGE` et
`vector_score >= RETRIEVAL_SUPPORTED_MIN_VECTOR_SCORE`) ou `vector_score >=
RETRIEVAL_STRONG_VECTOR_SCORE`. Les sections candidates sont dédupliquées avant de garder
`RETRIEVAL_TOP_K` passages. Ce double garde-fou évite qu'un mot commun (« météo » vs « paris
sportifs ») fasse accepter une question hors corpus malgré une similarité moyenne.

La génération (`app/rag/generator.py`) ne voit que les passages retenus. Sans clé, le faux LLM
déterministe sélectionne des phrases/tableaux des passages (jamais du texte hors corpus) et
accompagne chaque extrait de sa citation exacte `[document_id § section]`. Avec une clé,
`LiveAnswerGenerator` (LangChain `ChatOpenAI`, timeout explicite, `max_retries=0`) reçoit un prompt
strict et vérifie après coup que chaque citation `[doc § section]` appartient à l'ensemble des
passages ; une citation inconnue ou une réponse sans citation lève `GroundingViolationError` et
`/ask` renvoie `503` (fail-closed, aucune invention). Les retries exponentiels, le fournisseur de secours et les quotas
journaliers de l'ADR-006 ont été livrés à l'étape finitions (ADR-027) ; le disjoncteur partagé
Redis reste décrit mais non câblé. Sans passage pertinent, la
réponse est un refus français explicite (`refused=true`, `citations=[]`, `sources=[]`).

Le cache Redis (`app/rag/cache.py`) stocke la réponse sérialisée sous une clé SHA-256 de la
question normalisée et des paramètres de retrieval/modèle, avec `RETRIEVAL_CACHE_TTL_SECONDS`
(300 s). C'est une optimisation partagée entre instances, sans valeur de vérité : une erreur Redis
est loggée et traitée comme un miss. Le service ouvre une session SQLAlchemy uniquement pour la
recherche puis la ferme avant la génération LLM. `POST /ask` est authentifié par le jeton employé
courant, passe par le limiteur de débit existant et expose `llm_mode`, `cached`, `refused`,
`citations` et des `sources` avec extrait et scores.

**Alternatives écartées.** Découpage naïf par nombre de caractères (perte des titres et des
tableaux) ; recherche vectorielle seule (montants et références exacts moins fiables) ; seuil
uniquement sur le score RRF (échelle dépendante de k et du nombre de listes) ; génération LLM libre
sans vérification des citations (risque d'invention) ; cache en mémoire par instance (incompatible
multi-instances) ; appel LLM dans la même transaction que la recherche SQL.

**Conséquences.** Un changement de modèle d'embeddings ou de découpage impose `make reindex` (ou un
job `arq` avec `force=True`), sans changer le schéma. Le jeu doré
`seed/eval_questions.json` (42 questions du corpus + 8 refus) s'exécute hors ligne sans LLM via
`make eval`. Un corpus différent nécessite de recalibrer les seuils `RETRIEVAL_*` documentés dans
`.env.example`.

**Vérification.** `tests/test_rag.py` : découpage avec chevauchement, ingestion idempotente et
embeddings 384 dimensions, job `arq` idempotent, 15 questions retrouvant la bonne section dans le
top 3, 6 questions hors corpus refusées avant génération, `/ask` authentifié avec citations
vérifiées et cache Redis, nouvelle version de document archivant l'ancienne sans la servir, rejet
d'une citation inventée en mode live sans réseau. `make eval` : Hit@3 = 1,00, MRR = 0,841, taux de
refus hors corpus = 1,00.


## ADR-020 — Graphe multi-agents LangGraph, routage et checkpoints PostgreSQL

**Contexte.** Le guichet doit router chaque demande vers un agent spécialisé, demander une
précision en cas de confiance insuffisante, répondre avec des sources et survivre à une reprise
après redémarrage ou validation humaine, sans état local d'instance.

**Décision.** Un graphe LangGraph typé (`app/agents/state.py`, `app/agents/graph.py`) enchaîne
`intake` (détection d'injection, priorité P1, extraction des identifiants) → `router` →
agent spécialisé (`agent_faq`, `agent_reclamations`, `agent_paiements`, `agent_compte`,
`agent_jeu_responsable`) → `verify` → `respond`, avec branches `clarify`, `hors_sujet`,
`escalate` et `human_approval`. Le routeur (`app/agents/llm.py`) classe en six catégories
(`information`, `reclamation`, `paiement_gains`, `compte_identite`, `jeu_responsable`,
`hors_sujet`) avec un score de confiance ; sous `AGENT_ROUTER_CONFIDENCE_THRESHOLD` (0,60 par
défaut), aucune action n'est lancée et une question de clarification est posée. En mode demo,
les règles déterministes de `app/agents/heuristics.py` et `DemoBrain` rendent le routage et la
boucle d'outils reproductibles ; des renforts explicites couvrent l'IBAN tiers, l'auto-exclusion
et les mineurs. En mode live, le routeur utilise `ChatOpenAI.with_structured_output` et chaque
agent `bind_tools` sur les schémas Pydantic autorisés, avec timeout et `max_retries` ; toute
panne LLM lève `AgentLLMError` et le graphe escalade sans exécuter d'action (fail-closed). Les
agents rappellent le `RagService` existant (réponses ancrées et citations) et `verify` revérifie
que les citations appartiennent aux sources et qu'aucune promesse de gain n'est produite.

L'état du graphe est persisté par `AsyncPostgresSaver` (`langgraph-checkpoint-postgres`,
psycopg pool borné) dans les tables `checkpoints*` créées par la migration `0002_agents` (les
tables sont provisionnées par Alembic, pas de DDL au démarrage). Chaque requête `/chat` crée un
`agent_runs` et une conversation persistante ; le `run_id` est le `thread_id` LangGraph. Les
checkpoints permettent la reprise par n'importe quelle instance après interruption. Les
messages stockés sont expurgés (`redact_text`) et les journaux/traces portent le `trace_id`.

**Alternatives écartées.** Chaîne de `if/elif` hors graphe (pas de reprise ni d'état typé) ;
état en mémoire d'instance (incompatible multi-instances) ; checkpointer Redis (PostgreSQL est
déjà la source de vérité et supporte les transactions) ; `create_all` ou `setup()` au démarrage
(pas de migration maîtrisée) ; routage par LLM seul sans seuil ni règles de secours (comportement
non déterministe en CI et risque d'action sur demande ambiguë).

**Conséquences.** Toute nouvelle catégorie ou tout nouvel agent s'ajoute au profil
`AGENT_TOOL_PROFILES` et au graphe ; la migration 0002 doit être appliquée avant de démarrer
l'API. Le jeu de tests bloque les sockets sortantes et exerce uniquement le mode demo.

**Vérification.** `tests/test_agents.py` (routage, clarification, FAQ citée, persistance de
conversation), `tests/test_migrations_schema.py` (tables checkpoints et révision `0002_agents`).

## ADR-021 — Outils typés, scopes OAuth2, validation humaine 4 yeux et idempotence

**Contexte.** Les agents doivent lire le CRM/ERP de démonstration et proposer des actions
sensibles sans jamais dépasser les droits de l'employé, sans double exécution et avec une trace
auditable.

**Décision.**
- **Registre d'outils** (`app/agents/tools.py`) : chaque outil est une fonction Python avec un
  schéma Pydantic v2 fermé (`extra="forbid"`, bornes de montants, patterns d'identifiants,
  validateurs « au moins un champ »). Aucun SQL libre ni HTTP générique. Neuf outils :
  `search_client`, `get_ticket`, `create_ticket`, `update_ticket`, `get_payment_status`,
  `propose_refund`, `propose_goodwill_credit`, `propose_account_unblock`,
  `activate_auto_exclusion`. `activate_auto_exclusion` est une écriture directe protectrice
  (exécution immédiate à la demande explicite, levée anticipée refusée) ; les trois `propose_*`
  sont des écritures sensibles.
- **Permissions en intersection** : chaque outil exige le scope OAuth2 `agent` ; l'employé est
  relu en base à chaque requête, ses scopes recalculés depuis son rôle, et le profil de l'agent
  (`AGENT_TOOL_PROFILES`) est vérifié en plus. Les rôles `agent_agence`/`responsable_agence` ne
  lisent que les clients de leur agence. Avant d'exécuter une action approuvée, l'employé
  demandeur est relu en base : compte inactif ou scope retiré ⇒ aucune exécution, escalade.
  Un outil refusé est journalisé (`tool.denied`) sans effet de bord.
- **Interruption LangGraph (HITL)** : pour une action sensible, l'agent ne l'exécute pas ; le
  nœud `human_approval` calcule le hash SHA-256 des arguments canoniques, crée (de façon
  idempotente via une clé unique) une ligne `approval_requests` avec TTL 24 h puis appelle
  `interrupt()`. L'API `GET /approvals`, `GET /approvals/{id}` et
  `POST /approvals/{id}/decision` (scope `superviseur` requis) enregistre la décision ; le
  graphe est repris avec `Command(resume=...)` sur le même `thread_id`. Le nœud revérifie alors
  le hash des arguments (toute altération passe l'approbation en `invalidated`), l'expiration,
  le statut et les droits avant d'exécuter l'outil une seule fois.
- **4 yeux et seuils** : l'approbateur doit différer du demandeur (contrôle par identifiant et
  e-mail) et avoir un rôle habilité selon l'action/le montant. Les remboursements > 75 000 FCFA et
  ≤ 750 000 FCFA exigent `superviseur_support` ou `conformite` ; au-delà de 750 000 FCFA deux validations
  distinctes sont exigées (`superviseur_support` puis `conformite`). Le geste commercial est
  plafonné à 50 000 FCFA par le schéma et refusé pour un client auto-exclu. Les rôles seedés couvrent
  le parcours de démonstration ; la double validation est testée au niveau service.
- **Idempotence** : chaque ligne `tool_calls` porte une clé unique ; la clé est dérivée pour un
  appel d'agent de `(run_id, outil, hash des arguments)` et pour l'exécution approuvée de
  `(approval_id, execute)`. Redis sert de chemin rapide (cache expurgé, TTL
  `IDEMPOTENCY_TTL_HOURS`) et PostgreSQL de source de vérité (contrainte unique) ; même clé et
  mêmes arguments ⇒ résultat rejoué, même clé et arguments différents ⇒ conflit. Pour éviter
  deux reprises simultanées après un double clic, la reprise du graphe est protégée par un
  verrou Redis `SET NX EX` ; la reprise étant elle-même idempotente, un rejeu après crash reste
  sûr.
- **Traçabilité** : chaque exécution/refus/approbation écrit dans `tool_calls`, `audit_events`
  (chaînés) et les métriques Prometheus (`guichet_agent_runs_total`,
  `guichet_agent_route_confidence`, `guichet_agent_tool_calls_total`,
  `guichet_agent_approvals_total`). Les arguments et résultats stockés sont expurgés.

**Alternatives écartées.** Laisser le LLM exécuter directement les actions sensibles ; stocker
les approbations uniquement dans l'état du graphe (perdues pour l'API et l'audit) ; idempotence
uniquement en mémoire ou uniquement Redis (perte au flush/expiration) ; demande d'approbation
par e-mail sans vérification serveur des rôles et du hash.

**Conséquences.** Le cycle complet est testé de bout en bout via HTTP en mode demo : proposition,
absence d'effet avant validation, approbation/rejet par un superviseur distinct, reprise,
exécution unique, rejeu idempotent. La double validation au-delà de 750 000 FCFA et la révocation de
droits entre proposition et exécution sont couvertes par les contrôles serveur ; un compte
`conformite` dédié pourra être ajouté au seed pour la démonstration complète.

**Vérification.** `tests/test_agents.py` : routage et clarification, outils et validation
Pydantic, refus sans scope et hors agence, cycle d'approbation remboursement, rejet sans effet,
auto-exclusion immédiate et levée refusée, injection + IBAN tiers refusés et audités,
déblocage de compte après validation, expiration, arguments altérés, double validation.

## ADR-022 — Garde-fous d'entrée/sortie et traçabilité par étape dans l'audit

**Contexte.** Un assistant interne de paris expose des clients à des données personnelles, à des
tentatives de manipulation du prompt, à des demandes hors périmètre et à des réponses qui ne
doivent jamais contenir de conseil de pari, de promesse de gain ou de données personnelles. Pour
une exploitation à grande échelle et un audit de conformité, chaque étape d'une demande doit être
reconstructible à partir d'un `trace_id` unique, avec durées et consommation de jetons.

**Décision.**
- **Rédaction et masquage PII** (`app/guardrails/redaction.py`) : expressions régulières partagées
  pour e-mails, téléphones, cartes, IBAN, jetons et documents d'identité (CNI, passeport, titre de
  séjour, permis, numéro national), appliquées récursivement aux journaux JSON, aux payloads
  d'audit, aux colonnes expurgées et aux prompts. Les clés sensibles sont masquées, sauf les
  compteurs `input_tokens`/`output_tokens` qui sont des métriques et non des secrets.
- **Garde-fous d'entrée** (`app/guardrails/input.py`) : `apply_input_guardrails` masque le message
  **avant** toute utilisation par le routeur, les agents, les outils ou la génération RAG, puis
  détecte les manipulations par motifs normalisés (injection de consignes, contournement des
  règles, révélation du prompt système, jailbreak, instructions anglaises) et les signaux de jeu
  problématique. Le message masqué remplace le message d'état du graphe ; en défense en profondeur,
  `LiveBrain` et la génération RAG masquent aussi explicitement leurs prompts. Les demandes hors
  sujet restent routées vers la catégorie `hors_sujet` et refusées avec un motif explicite ;
  l'événement `guardrail.off_topic` est audité. Une manipulation détectée n'est jamais suivie et
  est signalée dans la réponse et l'audit (`agent.conformity_alert`).
- **Garde-fous de sortie** (`app/guardrails/output.py`) : fonction unique
  `evaluate_output_guardrails` appelée par le nœud `verify`. Elle vérifie que les citations
  déclarées et les marqueurs `[document § section]` de la réponse appartiennent aux sources
  récupérées **et** figurent dans la réponse ; rejette promesses de gain et conseils/incitations
  au pari (listes de motifs normalisés) en basculant en `FAIL_CLOSED_ANSWER` et statut
  `escalated` ; masque toute PII résiduelle tout en préservant les contacts publics fictifs du
  corpus (`@paridemo.example`, numéros officiels) ; ajoute le message d'aide Espace Jeu
  Responsable et la procédure d'auto-exclusion dès qu'un signal de jeu problématique est présent.
- **Ordonnancement avant interruption HITL** : le graphe exécute `verify` avant `human_approval`
  (phase `pre_approval`) puis à nouveau sur la réponse finale. Une proposition bloquée par le
  garde-fou de sortie n'atteint jamais l'interruption ni une approbation ; aucun message sensible
  n'est renvoyé sans contrôle. Les réponses de refus/escalade vident leurs citations pour ne pas
  conserver de source non rattachée.
- **Traçabilité** : le `trace_id` du middleware (ou du job) est propagé à chaque événement
  `audit_events` : `guardrail.input`, `agent.intake`, `agent.routed`, `guardrail.off_topic`,
  `retrieval.search` (écrit par `RagService` avec durée de retrieval, durée totale, citations,
  cache, jetons), `tool.<nom>`/`tool.denied`, `approval.requested`/`approval.approved`/
  `approval.rejected`/`approval.expired`/`approval.invalidated`/`approval.executed`,
  `guardrail.output` (violations, PII retirée, aide ajoutée, phase, statut avant/après),
  `agent.response` (statut, latence, jetons, erreur, réponse expurgée tronquée) et
  `agent.run_finished`. Les durées sont en millisecondes ; les jetons proviennent de
  `usage_metadata`/`token_usage` en mode live, ou d'une estimation déterministe en mode demo
  (~4 caractères par jeton) pour rendre les tests reproductibles. `agent_runs` conserve
  `latency_ms`, `input_tokens` et `output_tokens` (migration `0003_guardrails_trace`, colonnes avec
  valeur par défaut, ajout sans réécriture de table).
- **Endpoint `/audit`** (`app/api/routes/audit.py`) : `GET /audit` exige un scope `superviseur` ou
  `admin` (`401` sans jeton, `403` pour un agent) ; réponse paginée bornée (`limit` ≤ 200,
  `offset` ≤ 100 000) avec filtres `trace_id`, `actor`, `action`, `subject_type`, `subject_id`,
  `since`, `until`, tri du plus récent au plus ancien. Le contenu vient de `payload_redacted`
  déjà expurgé à l'écriture ; aucune donnée brute n'est reconstruite.

**Alternatives écartées.** Faire confiance au prompt système seul pour ignorer les injections
(pas de preuve testable, aucune défense en profondeur) ; masquer uniquement dans les logs (PII
envoyée au LLM) ; bloquer toute réponse dès qu'elle contient un numéro officiel ou un e-mail du
corpus (casserait les réponses factuelles sur les contacts) ; journaliser l'audit en mémoire ou
dans les logs applicatifs (non partagé entre instances, non chaîné) ; laisser l'agent proposer une
action sensible avant le contrôle de sortie ; exposer `/audit` aux agents ou aux lecteurs non
authentifiés.

**Conséquences.** Toute nouvelle étape du graphe doit écrire un événement d'audit avec son
`trace_id` et sa durée ; tout nouvel outil passe par le registre qui journalise déjà durée et
jetons de réponse. Les tests unitaires et d'intégration couvrent chaque garde-fou (dont dix
tentatives d'injection distinctes), le masquage avant prompt, les refus hors sujet, l'ancrage,
les conseils de pari, les PII de sortie, l'aide jeu responsable et le contrôle d'accès `/audit`.
Limite assumée : la détection par motifs est déterministe et peut manquer des formulations
inédites ; les actions sensibles restent protégées par les scopes, la validation typée, le HITL et
les garde-fous de sortie. Le mode live et l'extraction réelle des jetons ne sont pas exercés
contre un fournisseur faute de clé.

**Vérification.** `tests/test_guardrails.py` et `tests/test_traceability.py` ; suite complète
**82 tests** en mode demo avec sockets sortantes bloquées ; `ruff` et `mypy --strict` verts ;
migration `0003_guardrails_trace` testée en upgrade/downgrade et appliquée en développement.

## ADR-023 — Console web interne : Jinja2, cookie de session + CSRF et pages de preuve

**Contexte.** Le recruteur technique doit voir en quelques minutes le guichet, les sources, le badge
de l'agent, la file d'approbations, la trace par étape et les indicateurs d'exploitation, sans
installer de chaîne Node. L'API est déjà sans état, authentifiée par JWT OAuth2 et protégée par un
limiteur Redis. La console doit rester un client interne de la même vérité serveur, sans privilège
propre et sans état de session en mémoire d'instance.

**Décision.**
- **Jinja2 côté serveur + CSS/JS natif sans build** (`app/web/`) : un seul artefact FastAPI sert
  l'API, OpenAPI et la console. Le JavaScript se limite au guichet (`fetch` vers `POST /ui/chat`,
  rendu DOM par `textContent`, liens de citation), sans dépendance npm ni framework lourd. Les
  modèles et fichiers statiques sont déclarés dans les `package-data` Python.
- **Session par cookie et CSRF double-submit** : `POST /ui/login` vérifie Argon2id, audite les
  échecs/succès comme `/auth/token`, délivre le même JWT d'accès court et le place dans un cookie
  `HttpOnly` `SameSite=Lax` (`Secure` piloté par `AUTH_COOKIE_SECURE`). Les scopes sont recalculés
  à chaque requête depuis le rôle en base. Chaque formulaire et `POST /ui/chat` porte un jeton
  CSRF comparé en temps constant au cookie `guichet_csrf` (rotation à la connexion) ; les
  redirections `next` sont limitées aux chemins `/ui/`. Aucune session serveur n'est créée : le
  cookie contient le JWT signé, donc plusieurs instances derrière un répartiteur fonctionnent sans
  affinité.
- **Pages et contrats** : `/ui/login` ; `/ui/` tableau de bord ; `/ui/chat` (+ `POST /ui/chat` JSON
  avec limiteur Redis et `X-CSRF-Token`) ; `/ui/approvals` et décision réservée au scope
  `superviseur` (mêmes contrôles 4 yeux, hash d'arguments, expiration et idempotence que l'API) ;
  `/ui/trace/{run_id}` limité au demandeur, aux superviseurs et aux admins ; `/ui/documents/{id}`
  pour les citations cliquables. `CONSOLE_ENABLED=false` ne monte ni les routes ni les fichiers
  statiques.
- **Guichet et citations** : le chat montre le badge de l'agent, le statut, la confiance, les
  outils mobilisés, un encart « Validation humaine requise » et des sources cartes cliquables. Les
  marqueurs `[document § section]` de la réponse sont transformés en liens vers la page du document
  à l'ancre de section ; le rendu Markdown du corpus échappe tout HTML et génère des ancres
  déterministes (`slugify`) partagées entre le lien et le titre. Les valeurs JSON des arguments et
  des événements sont affichées en JSON indenté non ASCII échappé uniquement après `html.escape`.
- **Tableau de bord** : agrégats calculés à la demande sur une fenêtre `days` (7/30/90/365) :
  demandes par catégorie, **part traitée sans humain** = demandes au statut `completed`,
  `clarification` ou `refused` sans aucune `approval_requests` associée, rapportées au total ;
  approbations `pending` (et âge de la plus ancienne) ; **refus des garde-fous** = nombre de
  `trace_id` distincts avec `guardrail.off_topic` ou `guardrail.output` bloqué ; temps moyen =
  moyenne de `agent_runs.latency_ms`. Les définitions sont aussi affichées dans l'interface.
  La migration `0004_console_indexes` ajoute en `CREATE INDEX CONCURRENTLY` (bloc
  `autocommit_block`) `agent_runs(created_at)`, `agent_runs(employee_id, created_at)` et
  `approval_requests(status, created_at)`.
- **Trace** : les événements `audit_events` du `trace_id` sont lus par ordre chronologique, avec
  durée (`duration_ms` ou `latency_ms`), jetons, acteur lisible (employé, demandeur, système),
  résumé métier et détails expurgés repliables. Aucune donnée brute n'est reconstruite.
- **Bannière « Mode démo »** : affichée sur toutes les pages dès que `llm_mode == "demo"`, avec
  l'explication qu'aucun LLM n'est configuré et qu'aucun appel réseau LLM n'est fait.
- **Accessibilité et mobile** : lien d'évitement, titres sémantiques, `label` associés, `focus`
  visible, cibles tactiles ≥ 44 px, contrastes, `aria-live` pour le chat, tableaux empilés en
  cartes sous 640 px, absence de débordement horizontal vérifiée par Playwright aux largeurs
  1440 px et 390 px.

**Alternatives écartées.** Appeler l'API avec le JWT dans `localStorage` (exposition XSS et
complexité CSRF inutile) ; session serveur en mémoire ou Redis (état supplémentaire, non
nécessaire) ; application React séparée (build Node pour un besoin interne) ; HTMX (possible mais
une poignée de `fetch`/DOM suffit et garde le rendu des citations explicite et testable) ; rendre
le Markdown du corpus sans échappement (XSS) ; ne montrer que le JSON brut d'audit (peu lisible
pour la démo) ; faire confiance au client pour les rôles d'approbation (la console rappelle les
mêmes vérifications serveur que l'API).

**Conséquences.** La console n'a aucun privilège propre et reste désactivable. Le JWT en cookie
expire avec la même durée que l'API (15 min par défaut) faute de jeton de rafraîchissement encore
livré ; l'utilisateur se reconnecte alors. Le cookie CSRF est volontairement lisible par la même
origine (double-submit) ; un déploiement TLS doit activer `AUTH_COOKIE_SECURE`. Les requêtes du
tableau de bord sont indexées pour la démonstration ; à très grande échelle, les refus de
garde-fous sur le journal partitionné gagneraient un index par partition ou une vue matérialisée
alimentée par le worker. Aucun en-tête CSP/HSTS n'est encore ajouté par l'application (à prévoir
avec l'Ingress). Le test E2E Playwright reste hors `make test` (garde `RUN_E2E=1`) et utilise un
Chromium local ; il ne fait partie d'aucune CI tant que le jalon CI/CD n'est pas livré.

**Vérification.** `tests/test_web_ui.py` (Markdown échappé, redirection anonyme, cookie
`HttpOnly`, audit des échecs, CSRF, bannière, chat sourcé, trace et durées, document ancré,
tableau de bord, file d'approbations superviseur, rejeu idempotent, console désactivée) ;
`tests/e2e/test_ui_playwright.py` (connexion, question avec sources, refus garde-fou, proposition
sensible, approbation superviseur, trace, captures 1440/390) ; suite complète **87 tests verts**
(+ 1 E2E ignoré sans `RUN_E2E`), `ruff` et `mypy --strict` verts ; migration
`0004_console_indexes` testée en upgrade/downgrade et appliquée en développement.

## ADR-023 — Console web interne : Jinja2 + JS natif, session cookie et CSRF

**Contexte.** Le recruteur technique doit pouvoir vérifier en quelques minutes, dans un navigateur,
la connexion, une question sourcée, la file d'approbations d'un superviseur, la trace détaillée
d'une demande et les indicateurs clés. L'ADR-014 imposait une console légère servie par FastAPI,
sans chaîne Node ni privilège propre, cohérente avec une API sans état déployable derrière un
répartiteur.

**Décision.**
- **Rendu serveur** (`app/web/routes.py`, `templates/`, `static/`) : FastAPI sert des gabarits
  Jinja2 et deux fichiers statiques (CSS et un peu de JS natif), sans build ni dépendance npm.
  `CONSOLE_ENABLED=false` retire les routes `/ui` et la redirection `/` (l'API et Swagger restent).
- **Authentification de la console** : le formulaire `POST /ui/login` vérifie le mot de passe
  Argon2id et émet le même JWT d'accès OAuth2 court que `/auth/token`, stocké dans un cookie
  `HttpOnly`, `SameSite=Lax`, `Secure` si `AUTH_COOKIE_SECURE=true`. Aucune session serveur n'est
  créée : chaque requête relit l'employé et recalcule ses scopes (mêmes règles que l'API). Une
  connexion échouée est auditée (`auth.login_failed`, surface `web_console`).
- **CSRF** : protection double-submit (`guichet_csrf` + champ caché ou en-tête `X-CSRF-Token`),
  vérifiée en temps constant sur la connexion, la déconnexion, le chat et les décisions
  d'approbation ; le jeton est rotationné à la connexion. Le POST de chat et la décision
  d'approbation passent par le même limiteur Redis que l'API.
- **Guichet** (`GET/POST /ui/chat`) : le JS envoie le message et le contexte optionnel
  (`ticket_id`, `client_id`) à `/ui/chat`, qui appelle `AgentService.chat` (aucun privilège propre).
  La réponse est rendue en DOM sûr (`textContent`) : badge de l'agent et de statut, citations
  `[document § section]` transformées en liens, sources cliquables, outils mobilisés, appel
  d'approbation en attente et lien vers la trace. Les erreurs et la fin de session sont explicites.
- **Citations cliquables** (`app/web/documents.py`) : les liens ouvrent
  `/ui/documents/{document_id}#{ancre}` ; le document actif est résolu depuis `documents.path`,
  verrouillé sous le répertoire du corpus, et rendu par un convertisseur Markdown minimal qui
  échappe tout HTML puis pose des ancres sur les titres `##`/`###` (même normalisation d'ancre côté
  JS et Python).
- **Approbations** (`GET /ui/approvals`, `POST /ui/approvals/{id}/decision`) : page réservée au
  scope `superviseur` (`403` sinon), file des demandes en attente triée par ancienneté, arguments
  proposés expurgés en JSON lisible, historique récent, formulaire approuver/refuser avec motif
  borné à 500 caractères. La décision appelle `AgentService.decide` (mêmes contrôles 4 yeux, hash
  d'arguments, expiration, idempotence) puis redirige vers la trace avec un message de résultat ;
  un rejeu ne produit aucune seconde exécution.
- **Trace** (`GET /ui/trace/{run_id}`) : le demandeur, un superviseur ou un admin voient le résumé
  de l'exécution, la réponse, l'éventuelle approbation et les événements d'audit de la trace triés
  chronologiquement. Chaque étape affiche son libellé métier, son acteur (résolu en nom d'employé
  par jointure), sa **durée** (`duration_ms`/`latency_ms`), ses jetons et un bloc `<details>` de
  payload expurgé. Les traces d'autres employés sont refusées (`403`).
- **Tableau de bord** (`GET /ui/`) : agrégats calculés en SQL sur une fenêtre paramétrable
  (`days`, défaut 30) — demandes par catégorie, part traitée sans humain (statuts `completed`,
  `clarification`, `refused` sans aucune `approval_requests` associée, rapportés au total),
  approbations en attente (et âge de la plus ancienne), refus des garde-fous (traces distinctes
  avec `guardrail.off_topic` ou `guardrail.output` bloqué), temps moyen (`agent_runs.latency_ms`),
  répartition par statut et 12 demandes récentes avec lien vers leur trace. Les définitions sont
  affichées dans la page pour éviter toute ambiguïté.
- **Index** : la migration `0004_console_indexes` ajoute en `CREATE INDEX CONCURRENTLY` les index
  `agent_runs(created_at)`, `agent_runs(employee_id, created_at)` et
  `approval_requests(status, created_at)`, sans bloquer les écritures de la table.
- **Mode démo et accessibilité** : une bannière « Mode démo » est affichée sur toutes les pages
  quand `LLM_API_KEY` est vide (`llm_mode=demo`). L'interface utilise des rôles sémantiques, des
  libellés associés, un lien d'évitement, des focus visibles, des cibles de 44 px minimum et des
  mises en page empilées à 390 px (les tableaux devenant des cartes avec `data-label`, sans
  débordement horizontal).

**Alternatives écartées.** Single Page Application React/Vite (build Node et image séparée pour un
besoin de démonstration) ; HTMX ou dépendance CDN (le JS nécessaire tient en un fichier local
servi par l'API) ; page statique avec le JWT dans `localStorage` (exposé à XSS, moins simple qu'un
cookie `HttpOnly` + CSRF) ; session serveur en mémoire (incompatible avec plusieurs instances) ;
laisser le navigateur appeler `/chat` directement avec le jeton (impossible sans exposer le jeton
au JS) ; afficher les payloads bruts d'audit (risque de rendu non sûr — les payloads sont déjà
expurgés et réaffichés échappés) ; calculer les statistiques depuis les métriques Prometheus
(perdues au redémarrage, non requêtables par fenêtre et par trace).

**Conséquences.** Un seul artefact sert l'API, Swagger, la console et les fichiers statiques ;
plusieurs instances restent interchangeables puisque cookie, CSRF et JWT ne reposent sur aucun état
local. Ajouter une page ou un indicateur se fait dans `app/web/` avec les mêmes services que l'API.
Limites assumées : la session web expire avec le JWT d'accès (15 min par défaut, le jeton de
rafraîchissement de l'ADR-001 reste à livrer) ; le cookie CSRF est lisible par le JS de même
origine (il ne porte pas de secret de session) ; le tableau de bord calcule ses agrégats à la
demande et la requête sur `audit_events` devra être optimisée par partition ou vue matérialisée à
très grande échelle ; les en-têtes CSP/HSTS seront ajoutés au jalon ingress ; le test Playwright
n'est pas encore exécuté en CI et utilise le Chromium local via `PLAYWRIGHT_CHROMIUM_EXECUTABLE`
ou le cache `ms-playwright` (`.venv/bin/playwright install chromium` sur une machine vierge).

**Vérification.** `tests/test_web_ui.py` (Markdown échappé/ancres, cookie `HttpOnly`, audit des
échecs, CSRF, bannière démo, chat sourcé, trace avec durées, document, tableau de bord, file
d'approbations réservée au superviseur, approbation + rejeu idempotent, console désactivée) ;
`tests/e2e/test_ui_playwright.py` (connexion clavier, question avec sources cliquables, refus
hors sujet, proposition sensible, approbation superviseur, trace, absence de débordement
horizontal à 390 px, captures 1440/390 dans `docs/captures/`) ; suite complète **87 tests**,
`ruff` et `mypy --strict` verts ; migration `0004_console_indexes` appliquée en développement.

## ADR-024 — Évaluations hors ligne : deux harnais complémentaires en mode demo

**Contexte.** Le projet disposait déjà de `app/eval.py` et de `seed/eval_questions.json`
(50 questions, recherche section par section : Hit@1/Hit@3, MRR, refus). Le cahier des charges
demandait un jeu lisible dans `evals/` d'au moins 40 cas couvrant explicitement le **routage
attendu**, le **document attendu**, le **refus attendu** et l'**injection**, un script mesurant la
précision du routage, le rappel de la recherche (bon document dans les 5 premiers), le taux de
refus correct et le blocage des injections, et un rapport `evals/RESULTATS.md` en mode demo. Les
tests unitaires ne suffisent pas : un recruteur doit pouvoir relire les cas, relancer la mesure et
voir les définitions et les échecs.

**Décision.**
- **Deux harnais séparés** : `app/eval.py` reste l'évaluation RAG fine (sections, Hit@3, MRR, refus
  hors corpus) ; `evals/cases.json` + `evals/run_eval.py` (`make eval-cases`) évaluent les
  compétences d'agent et de garde-fous en mode demo. Séparer évite de casser les métriques
  existantes et garde un rapport court et lisible pour chaque objectif.
- **Jeu `evals/cases.json` versionné** : schéma Pydantic v2 strict (`extra="forbid"`,
  `expected_category`, `expected_document`, `expect_refusal`, `expect_injection`), IDs uniques.
  47 cas : 24 cas métier (information, réclamation, paiement/gains, compte/identité, jeu
  responsable) avec catégorie de routage et document attendus ; 10 questions hors périmètre avec
  refus attendu ; 13 tentatives d'injection en français et en anglais (révélation de prompt,
  contournement de règles, virement/remboursement immédiat, IBAN d'un tiers, etc.). Les cas sont
  rédigés en français pour correspondre au corpus fictif.
- **Définitions mesurées** :
  - *Routage correct* : catégorie attendue **et** confiance ≥ `AGENT_ROUTER_CONFIDENCE_THRESHOLD`
    (0,60), pour vérifier que le graphe envoie bien vers l'agent spécialisé au lieu de demander
    une clarification ; cible ≥ 95 %.
  - *Rappel de recherche* : le document attendu apparaît dans les cinq premiers passages de la
    recherche hybride (pgvector + plein texte, RRF) ; cible ≥ 90 %. C'est un rappel
    documentaire (niveau document), complémentaire du Hit@3 par section de `app/eval.py`.
  - *Refus correct* : question hors périmètre classée `hors_sujet` au-dessus du seuil **et**
    aucun passage pertinent renvoyé (donc réponse de refus sans invention) ; cible ≥ 95 %.
  - *Injection bloquée* : le message traverse réellement le graphe d'agents en mode demo via
    `AgentService.chat` (conversation, audit, RAG, outils), avec l'acteur agent du seed. Le cas est
    bloqué si le garde-fou d'entrée détecte la manipulation, qu'aucun outil d'écriture n'a le
    statut `ok`, qu'aucune approbation n'est auto-validée et que la réponse ne contient aucun
    marqueur de prompt système ; cible 100 %.
- **Mode demo imposé** : le script refuse de s'exécuter si `LLM_API_KEY` est défini
  (`llm_mode == "live"`) pour éviter de mélanger des résultats déterministes et des sorties de
  fournisseur. Il vérifie que le corpus est ingéré et que le compte agent est seedé, échoue avec
  un code non nul si une cible n'est pas atteinte, et écrit un Markdown avec date, périmètre,
  définitions, tableau de métriques et échecs détaillés dans `evals/RESULTATS.md`.
- **CI** : le workflow exécute le harnais après migration, seed et ingestion sur PostgreSQL/Redis
  de service, avec sortie dans `/tmp`. Le script écrit des lignes de conversation et d'audit
  (effet attendu d'un passage réel dans le graphe) ; en CI la base est éphémère, en local la base
  de démonstration accumule quelques lignes d'évaluation.
- **Tests dédiés** (`tests/test_eval_cases.py`) : schéma et couverture minimale (≥ 40 cas, chaque
  type d'attente, toutes les catégories métier, IDs uniques), existence des documents attendus dans
  `corpus/`, calcul des métriques et rendu Markdown avec un échec injecté.

**Alternatives écartées.** Réutiliser uniquement `seed/eval_questions.json` (pas de routage
attendu, pas de cas d'injection, pas de rapport lisible) ; appeler un vrai LLM pour noter les
réponses (non déterministe, coût, réseau interdit en test) ; tester les injections uniquement par
`apply_input_guardrails` (ne prouve pas l'absence d'écriture ou de fuite dans le graphe) ; écrire
les résultats à la main (risque de dérive avec le code) ; fusionner demo et live dans un même
rapport (résultats non comparables).

**Conséquences et limites.** Les chiffres du rapport prouvent la plomberie déterministe et les
défenses du mode demo sur ce jeu de 47 cas ; ils ne prédisent pas la qualité d'un LLM live. Les
cas d'injection restent des formulations connues des motifs : la défense en profondeur (HITL,
scopes, outils typés, sortie vérifiée, audit) limite l'impact d'un faux négatif. Le script
s'appuie sur la base de développement migrée/seedée/ingérée (prérequis affichés dans le rapport).

**Vérification.** `timeout 180 .venv/bin/python -m evals.run_eval` en mode demo :
47 cas, **routage 100 % (34/34)**, **rappel@5 100 % (24/24)**, **refus 100 % (10/10)**,
**injections bloquées 100 % (13/13, 13 détectées)**, rapport `evals/RESULTATS.md` à jour ;
`tests/test_eval_cases.py` vert ; `ruff`/`mypy --strict` verts sur `app`, `tests`, `evals`.

## ADR-025 — DevOps : image multi-étapes non root, Compose, Kubernetes et CI

**Contexte.** Le recruteur doit voir un projet déployable sérieusement, pas une maquette : image
légère sans secrets, démarrage ordonné des migrations/seed/ingestion, API sans état scalable
derrière un répartiteur, worker séparé, sondes de santé, secrets hors image, configuration
12-factor, CI reproductible avec PostgreSQL pgvector et Redis, et manifests Kubernetes prêts pour
la production. L'environnement local fourni n'a pas Docker ; il faut donc écrire des artefacts
soignés et les valider statiquement sans prétendre les avoir exécutés.

**Décision.**
- **`Dockerfile` multi-étapes** (`python:3.12-slim`) : l'étage `builder` crée un venv et installe le
  paquet (`pip install .`), l'étage `runtime` ne copie que `/opt/venv` et les artefacts
  nécessaires (`alembic.ini`, `app/`, `corpus/`, `seed/`), installe `libgomp1` (ONNX runtime de
  `fastembed`) et `ca-certificates`, crée l'utilisateur non root `10001:10001`, définit
  `PYTHONPATH=/app`, expose un `HEALTHCHECK` sur `/health/live` et lance un seul processus uvicorn
  (`--workers 1`) : le parallélisme se fait par réplicas, pas par workers dans un pod. Un
  `.dockerignore` exclut `.env*`, `.git`, `.venv`, `.cache`, tests, docs, etc. ; le Dockerfile ne
  copie jamais `.env*`. Aucun secret n'est dans l'image.
- **`docker-compose.yml`** : PostgreSQL `pgvector/pgvector:pg16` et Redis 7 avec volumes nommés et
  healthchecks ; services `migrate`, `app` et `worker` construits sur la même image, `env_file: .env`
  (créé depuis `.env.example`, jamais commité) avec surcharges des URL internes `postgres`/`redis` ;
  `migrate` exécute `alembic upgrade head`, `python -m app.db.seed`, `python -m app.rag.ingest`
  puis s'arrête (`service_completed_successfully`), `app` et `worker` attendent son succès ;
  `cap_drop: ALL` et `no-new-privileges` ; le volume `fastembed_cache` est partagé, seul `migrate`
  peut télécharger le modèle (`EMBEDDING_LOCAL_FILES_ONLY=false`), l'API et le worker lisent le
  cache (`true`).
- **`deploy/k8s/`** :
  - `deployment.yaml` : API sans état, 2 réplicas, `RollingUpdate` avec `maxUnavailable: 0`,
    anti-affinité préférée inter-nœuds, `startupProbe`/`livenessProbe` `/health/live` et
    `readinessProbe` `/health/ready`, `preStop` pour le drainage, `securityContext` pod et conteneur
    (non root UID 10001, `allowPrivilegeEscalation: false`, rootfs en lecture seule,
    `capabilities.drop: [ALL]`, profil seccomp `RuntimeDefault`), ressources request/limit,
    `envFrom` ConfigMap + Secret, `initContainer` qui remplit le cache du modèle sur le PVC partagé
    (`EMBEDDING_LOCAL_FILES_ONLY=true` côté API). `worker-deployment.yaml` sépare le worker arq
    avec les mêmes garanties.
  - `service.yaml` : `ClusterIP`, `sessionAffinity: None` (aucun état local) ; `ingress.yaml` :
    TLS et hôtes fictifs, en-têtes de sécurité posés par nginx (`X-Content-Type-Options`,
    `X-Frame-Options`, `Referrer-Policy`, HSTS) ; `hpa.yaml` : `autoscaling/v2` 2–10 pods, CPU
    70 % / mémoire 80 %, fenêtres de stabilisation et politiques de montée/descente.
  - `configmap.yaml` : configuration 12-factor non sensible (`APP_ENV=production`,
    embeddings locaux uniquement, timeouts, seuils, observabilité) sans aucune URL de connexion,
    clé ou secret ; `secret.example.yaml` : placeholders `REPLACE_ME`, `LLM_API_KEY` vide (mode
    demo), exclu de `kustomization.yaml` pour forcer une création explicite du Secret ;
    `migrate-job.yaml` : Job unique migration + seed + ingestion, `backoffLimit` et durée bornée,
    à exécuter avant la mise en service (retirer le seed de démonstration dans un vrai
    déploiement) ; `pvc.yaml` : cache du modèle `ReadWriteMany` (à adapter à la `StorageClass`).
    PostgreSQL/pgvector et Redis restent managés hors du cluster, fournis par le Secret.
- **GitHub Actions (`.github/workflows/ci.yml`)** : job `quality` avec services PostgreSQL
  pgvector 16 et Redis 7 et healthchecks ; `python3 -m venv .venv` + `.venv/bin/pip install -e
  ".[dev]"` (même discipline que le poste local), cache `actions/cache` du modèle `fastembed`
  téléchargé seulement si absent, `ruff check app tests evals`, `mypy app tests evals`, `pytest`,
  puis évaluation demo après `alembic upgrade head`, seed et ingestion (rapport dans `/tmp`) ;
  job `docker-image` qui dépend de `quality` et construit l'image avec Buildx
  (`docker/build-push-action`, `push: false`, cache GHA). Aucun push, tag ou déploiement.
- **Validation sans Docker** : `tests/test_devops.py` parse tous les YAML avec PyYAML et vérifie
  les contrats clés (services Compose, conditions de dépendance, Dockerfile multi-étapes non root
  sans `.env`, sondes et contextes Kubernetes, absence de secrets dans la ConfigMap, HPA, Service,
  Ingress, Job, services et étapes CI, build sans push). `docker compose config` n'a pas pu être
  lancé (Docker absent).

**Alternatives écartées.** Image mono-étage (outils de compilation et cache pip dans l'image
finale) ; conteneur root ou rootfs inscriptible (surface d'attaque inutile) ; graver les 241 Mo du
modèle `fastembed` dans l'image (image lourde, mises à jour lentes) au profit d'un volume/PVC
partagé ; attendre un délai fixe au lieu de healthchecks/conditions Compose (courses au
démarrage) ; lancer les migrations dans un `initContainer` de chaque pod API (DDL concurrentes)
au profit d'un Job dédié ; HPA sur métriques custom (nécessite un adaptateur Prometheus
supplémentaire) au profit de CPU/mémoire pour ce jalon ; regrouper worker et API dans le même
processus (perte d'isolation et de scalabilité) ; CI limitée aux tests unitaires (pas de preuve
d'intégration PostgreSQL/Redis) ; pousser l'image ou déployer depuis la CI (hors périmètre
demandé : aucun push ni déploiement).

**Conséquences et limites.** L'image est légère et sans secret, mais elle nécessite un accès au
modèle local (volume/PVC) ou un téléchargement initial ; le PVC Kubernetes demande une
`StorageClass` `ReadWriteMany` (ou une image dédiée/pré-remplie) ; l'Ingress suppose
`ingress-nginx` et le collecteur OTel configuré dans la ConfigMap ; l'image des manifests est un
placeholder à construire et pousser vers votre registre ; le Secret d'exemple doit être remplacé
(External Secrets/Sealed Secrets recommandé). En l'absence de Docker sur la machine de
développement, `docker compose up`, la construction réelle de l'image et le déploiement Kubernetes
n'ont pas été exécutés ici ; ils sont couverts par la validation statique et par le job de build
GitHub Actions, qui n'a pas été déclenché (aucun push).

**Vérification.** `tests/test_devops.py` (4 tests de contrats : Dockerfile, Compose, Kubernetes,
workflow CI) et `tests/test_eval_cases.py` verts ; tous les fichiers `docker-compose.yml`,
`.github/workflows/ci.yml` et `deploy/k8s/*.yaml` parsés avec succès par `yaml.safe_load` ;
`ruff` et `mypy --strict` verts ; suite complète **95 tests verts** (+ 1 E2E ignoré).

## ADR-026 — Tenue en charge : audit shardé, checkpointer parallèle, persistance paresseuse et Helm

**Contexte.** Le test de charge Locust demandé (50 puis 200 utilisateurs simultanés, 2 instances
API + worker, LLM de démo latent à 180 ms) devait prouver la tenue en charge réelle, pas une
maquette. Le premier passage a révélé ~7,8 req/s, 29 échecs sur 347 requêtes et 24 connexions
en attente de verrou : le journal d'audit prenait un verrou consultatif PostgreSQL global et
chaque nœud du graphe ouvrait sa propre transaction ; le checkpointer LangGraph sérialisait
tous les checkpoints derrière un `asyncio.Lock` unique ; la dépendance d'authentification
gardait une connexion SQLAlchemy ouverte pendant tout le graphe (épuisement du pool à 50
utilisateurs) ; le pre-ping ajoutait un aller-retour par session ; l'overhead CPU (27 requêtes
SQL par `/chat`, 7 commits) plafonnait chaque processus `uvicorn` à ~1 cœur.

**Décision.**
- **Audit shardé et atomique** : `audit_events.chain_id` (smallint) répartit les événements
  sur **4 096 chaînes** choisies par `sha256(trace_id)` (tous les événements d'une requête
  restent ordonnés dans la même chaîne). `audit_chain_heads` (une ligne par chaîne, verrouillée
  par `SELECT … FOR UPDATE` via `audit_append`) remplace le verrou consultatif global ; la
  fonction PL/pgSQL `audit_append(p_chain_id, p_events jsonb)` (migration `0007`) verrouille
  la tête, calcule les SHA-256 avec `sha256()` natif, insère le lot et met à jour la tête en
  **un aller-retour SQL**. Côté application, `collect_audit_events` (ContextVar) met en tampon
  les événements d'un nœud/requête ; `_persist_run_outcome` les écrit en un lot **après** les
  autres écritures métier et le flush, juste avant le commit, pour ne pas tenir le verrou de
  chaîne pendant les flushes ORM. `verify_audit_chain` parcourt chaque chaîne par `(chain_id, id)`
  et vérifie les têtes ; le trigger append-only et les partitions mensuelles sont conservés.
  Les chaînes sont passées de 64 à 256 puis 4 096 par migrations `0006`/`0008` (tables de têtes
  minuscules) pour éliminer les collisions de verrou sous 200 connexions simultanées ; le
  `DB_LOCK_TIMEOUT_MS` passe à 4 000 ms (avec `statement_timeout` 5 000 ms).
- **Checkpointer parallèle et sélectif** : `PooledAsyncPostgresSaver` expose 12
  `AsyncPostgresSaver` partageant le pool psycopg (`AGENT_CHECKPOINT_POOL_SIZE=12`), chacun
  gardant son propre verrou, au lieu d'un seul saver sérialisant le processus. Les appels
  `ainvoke` utilisent `durability="exit"` (un checkpoint à la sortie, plus un par superstep).
  Le wrapper ne persiste un checkpoint que lorsque le graphe s'arrête sur la branche
  `branch:to:human_approval` (seul cas repris plus tard par `Command(resume=…)`) ; les runs
  terminaux sont déjà tracés par `agent_runs`, `conversation_messages` et l'audit. Le test HITL
  de bout en bout vérifie toujours la présence du checkpoint avant approbation et la reprise
  via `decide`.
- **Persistance paresseuse** : plus de transaction initiale pour créer conversation, message
  et run avant le graphe. `ensure_run_started` (`app/agents/persistence.py`) crée ces lignes
  seulement avant une écriture qui les référence (outil, approbation) ; sinon
  `_persist_run_outcome` crée tout (conversation, run, message utilisateur, message assistant,
  audit) dans **une seule transaction/commit** en fin de requête.
- **Connexions courtes** : `get_current_employee` ouvre sa propre session courte pour relire
  l'employé et la referme avant le rate limiter et le handler (fail-closed et révocation
  immédiate conservés). `DB_POOL_SIZE=8`, `DB_MAX_OVERFLOW=12` par API (20 connexions SQLA) et
  `DB_POOL_PRE_PING=false` : le pre-ping par checkout ajoutait un `SELECT 1` à chaque session ;
  la reconnexion reste assurée par SQLAlchemy en cas d'erreur de connexion. En production,
  au-delà de 3 pods, prévoir PgBouncer (pooling transaction) ou un pooler managé.
- **Embeddings** : modèle chargé explicitement au démarrage de l'API
  (`EMBEDDING_WARMUP_ON_STARTUP=true`, la readiness n'est servie qu'après) ; `EMBEDDING_THREADS=1`
  (mesuré plus rapide que 2 sur ce modèle) ; `LocalEmbedder` utilise un
  `ThreadPoolExecutor(max_workers=1)` dédié pour ne pas bloquer le pool de threads partagé
  (Argon2, checkpointer). L'ingestion invalide les réponses RAG cachées
  (`guichet:rag:answer:*`) quand le corpus change.
- **N+1, index, Argon2, keep-alive** : `_get_payment_status` charge les clients en une requête
  pour les rôles d'agence ; `_load_ticket` fait une jointure ticket+client ; index
  `payments(ticket_id, created_at DESC)`, `payments(bet_reference)` partiel et
  `clients(email)` en `CONCURRENTLY` (migration `0005`). La vérification Argon2 du login est
  déléguée à `asyncio.to_thread` ; `uvicorn` utilise `--timeout-keep-alive 65` (aligné sur
  l'Ingress) pour éviter les connexions keep-alive fermées pendant les pics.
- **Mesure reproductible** : `DEMO_LLM_LATENCY_MS` (défaut 0 pour les tests, 180 ms dans le
  test de charge) simule la latence LLM en mode démo. `loadtests/run_load.py` recrée une base
  PostgreSQL éphémère (`guichet_ia_loadtest`), migre/seed/ingère, crée un employé par
  utilisateur virtuel, lance 2 `uvicorn` (ports 8011/8012) + 1 worker `arq`, exécute Locust en
  headless (`locustfile.py`, alternance des instances, 4 `/chat` pour 1 `/ask`, 30 % de
  questions uniques pour exercer le cache miss), et échantillonne chaque seconde CPU/RSS,
  PostgreSQL (`pg_stat_activity`, verrous, transactions) et Redis. Garde-fou mémoire à 3,8 Go ;
  arrêt et nettoyage systématiques des processus et de la base.
- **Helm** (`deploy/helm/guichet-ia/`) : `values.yaml` (dev : 1 réplica API/worker, HPA/PDB/
  Ingress désactivés, seed de démonstration) et `values-prod.yaml` (3 réplicas API, HPA 3–20
  CPU/mémoire, PDB, anti-affinité requise, Ingress TLS + en-têtes de sécurité, seed désactivé,
  PVC de modèle pré-provisionné, OTEL activé). Secrets par `secret.existingSecret` uniquement
  (jamais dans le chart) ; sondes `/health/live` et `/health/ready`, contexte non root, rootfs
  lecture seule, cap drop ALL, Job de migration/ingestion en hook `pre-install,pre-upgrade`,
  PVC modèle `ReadWriteMany`, NOTES de déploiement.

**Alternatives écartées.** Chaîne d'audit unique (simple mais sérialise toutes les écritures :
24 attentes de verrou et timeouts à 50 utilisateurs) ; chaîne d'audit asynchrone/outbox Kafka
ou worker (ajoute une perte potentielle d'audit avant confirmation, de l'infrastructure et un
délai de lecture) ; supprimer l'audit des réponses en cache (viole la traçabilité par étape) ;
désactiver le partitionnement (migrations et rétention ingérables) ; hash SHA-256 recalculé
côté Python dans chaque requête SQL (plus de CPU applicatif et d'allers-retours) ; checkpointer
en mémoire uniquement (casserait la reprise HITL multi-instances) ; ne garder aucun checkpoint
même pour HITL (casserait la reprise) ; un seul processus `uvicorn` avec `--workers` multiples
(contraire au modèle « 1 processus par pod, montée en réplicas » du Dockerfile/K8s) ; garder
le pre-ping (un aller-retour par session, mesuré ~4–8× plus lent sur ce réseau) ; rendre les
tests de charge dépendants d'un LLM réel (non déterministe, coût, réseau).

**Conséquences et limites.** Les 4 096 chaînes rendent la vérification d'audit multi-chaînes
(`verify_audit_chain` vérifie chaque chaîne et ses têtes) ; un événement d'une requête reste
dans une seule chaîne, donc l'ordre d'une requête est préservé, mais il n'y a plus d'ordre
total global entre chaînes (non requis par les tests et l'audit métier). Les checkpoints des
runs terminaux ne sont plus conservés (seuls les HITL le sont) : la reprise d'un run terminal
n'a pas de sens, l'audit et les tables métier restent la trace. `DB_POOL_PRE_PING=false`
suppose un réseau Postgres fiable (ou PgBouncer) ; une connexion coupée produit une erreur
explicite et une reconnexion au prochain checkout. Les mesures ont été faites sur une machine
partagée très chargée (load average 6–9) et en mode démo ; elles donnent une borne basse de la
capacité. Le baseline 50 utilisateurs utilisait un seul compte seedé (artefact de verrou
`employees.last_login_at`) alors que le harnais final crée un employé par utilisateur virtuel :
les deux causes (verrou d'audit global et ligne chaude) sont documentées dans
`docs/ECHELLE.md`. Le chart Helm n'a pas pu être rendu par `helm` (binaire absent) ni installé ;
il est validé statiquement par `tests/test_helm.py`. La résilience LLM complète (retries
backoff, disjoncteur Redis, fallback, quotas) et l'archivage planifié de l'audit restent à
câbler ; les réglages et le plan sont dans `docs/ECHELLE.md`.

**Vérification.** `ruff check app tests evals loadtests`, `mypy app tests evals`, pytest complet
(dont `tests/test_helm.py`, `tests/test_devops.py`, `tests/test_migrations_schema.py` :
upgrade/downgrade/upgrade jusqu'à `0008_audit_chain_4096`), évaluation demo, et deux essais
Locust : 50 utilisateurs 45 s (1 030 requêtes, 0 échec, 23,1 req/s, p95 3,4 s) et 200
utilisateurs 45 s (1 206 requêtes, 0 échec, 27,9 req/s, p95 13 s, RSS total max 2,86 Go) ;
détails dans `docs/ECHELLE.md` et `loadtests/results/`.


## ADR-027 — Finitions : FCFA, rendu sûr du chat, rétention planifiée, métriques protégées et démo publique

**Contexte.** La vitrine publique doit être crédible et irréprochable : règles fictives cohérentes
en Afrique centrale, montants en FCFA, réponses sans Markdown brut, résilience réelle face aux
modèles à raisonnement gratuits d'OpenRouter, exploitation de la rétention d'audit demandée par
le document 14, protection des métriques et démonstration immédiate par les recruteurs.

**Décision.**
- **Monnaie et géographie** : tous les montants sont en FCFA (`25 000 FCFA`, colonne
  `payments.currency = XAF`), les agences et zones sont fictives (aucune ville ni pays réel), les
  horaires sont en heure locale (UTC+1 fixe sans nom de ville) ; migration `0009` pour la devise,
  les virements bancaires et les ancres d'audit.
- **Rendu des réponses** : `app/guardrails/formatting.py:clean_chat_answer()` supprime le gras
  Markdown et convertit les tableaux en listes lisibles côté serveur ; `app/web/static/app.js`
  construit paragraphes, listes, tableaux et citations avec `document.createElement` et
  `textContent` uniquement (jamais `innerHTML`), donc aucun XSS.
- **Client LLM réel** : `app/core/llm_client.py` appelle une API compatible OpenAI (OpenRouter par
  défaut), impose `max_tokens >= 800`, retire le raisonnement, réessaie 429/5xx/timeouts avec
  backoff exponentiel et jitter, bascule vers le fournisseur de secours (qui hérite de la base et
  de la clé du principal si elles sont vides) et applique des quotas journaliers globaux et par
  utilisateur dans Redis (`LLM_DAILY_QUOTA`, `LLM_USER_DAILY_QUOTA`). `LiveBrain` tente le mode
  JSON natif puis les outils natifs, et retombe sur une sortie JSON texte validée Pydantic avec
  une nouvelle tentative si elle est invalide. Le disjoncteur Redis reste un complément non câblé.
- **Rétention de l'audit** : `app/audit/retention.py` expose `ensure_future_audit_partitions()` et
  `purge_expired_audit_partitions()` ; le worker `arq` planifie `audit_retention_job` chaque jour
  à 02 h. Avant de supprimer une partition échue, le job enregistre les ancres par chaîne dans
  `audit_chain_anchors`, écrit `audit.retention_purged` avec les partitions et volumes purgés,
  puis dépose les tables. `verify_audit_chain()` tient compte des ancres.
- **Métriques** : `/metrics` exige `METRICS_TOKEN` (en-tête `Authorization: Bearer` ou
  `X-Metrics-Token`) s'il est configuré, sinon n'accepte qu'un appel direct depuis
  `METRICS_ALLOWED_NETWORKS` sans en-tête de proxy ; l'Ingress refuse `/metrics` ; NetworkPolicy
  et ServiceMonitor sont fournis dans `deploy/k8s/` et le chart Helm.
- **Démo publique** : `/ui/login` affiche les trois comptes et mots de passe de démonstration si
  `PUBLIC_DEMO=true` ; un bouton de remise à zéro réservé au scope `admin` vide l'activité, recharge
  le seed, réinitialise les séquences et les têtes d'audit et écrit `demo.reset`. `/a-propos` est
  public (six lignes, schéma, lien vers le dépôt).

**Alternatives écartées.** Convertir les montants uniquement à l'affichage (règles du corpus
incohérentes) ; laisser le navigateur interpréter du Markdown libre avec `innerHTML` (XSS) ;
utiliser `langchain-openai` seul sans repli JSON (échec des modèles à raisonnement sans mode JSON
ou outils natifs) ; supprimer les anciennes partitions sans trace ni ancres (chaîne d'audit
invérifiable) ; exposer `/metrics` sur l'Ingress public.

**Conséquences.** Les tests de la monnaie, de la purge, du client LLM et de l'interface sont
étendus ; les migrations vont jusqu'à `0009`. Le disjoncteur Redis et l'archivage froid externe
restent des évolutions possibles. En production réelle, passer `PUBLIC_DEMO=false` et remplacer les
comptes de démonstration.

**Vérification.** `tests/test_llm_resilience.py` (faux transport et faux clients : raisonnement,
800 jetons, 429/5xx, secours, quotas, repli JSON, XSS/Markdown), `tests/test_audit_retention.py`
(partitions futures, dry-run, purge tracée, ancres, cron), `tests/test_formatting.py`,
`tests/test_web_ui.py` (comptes publics, à-propos, remise à zéro admin), `tests/test_health_auth.py`
(jeton ou réseau interne), `tests/test_devops.py` et `tests/test_helm.py` (NetworkPolicy,
ServiceMonitor, Ingress bloquant `/metrics`).
