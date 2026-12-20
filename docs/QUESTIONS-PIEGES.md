# 30 questions pièges (et réponses courtes et honnêtes)

> Pour l'entretien technique. Les réponses disent ce qui est **réellement codé**, ce qui est mesuré et ce qui reste à faire. Ne surpromettez jamais le mode live ni Docker/Kubernetes/Helm.

## Architecture, RAG et embeddings

### 1. Pourquoi pas Pinecone (ou une base vectorielle dédiée) ?
Parce que PostgreSQL est déjà la source de vérité des données métier, des checkpoints et de l'audit ; pgvector évite un second système à sauvegarder, à sécuriser et à garder cohérent. Pour 169 chunks ici, c'est suffisant et transactionnel. Pinecone apporte l'échelle managée et le filtrage natif ; le code isole déjà le calcul d'embeddings derrière `Embedder` et la recherche dans `retrieve()`, donc un remplacement reste possible.

### 2. Pourquoi des embeddings locaux (`fastembed`) plutôt que l'API OpenAI embeddings ?
Pour tourner sans clé, sans réseau et sans coût par requête, garder les données internes sur la machine et rendre les tests/évaluations déterministes. Le modèle `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensions) gère le français et les mélanges de termes anglais. Contrepartie : ~240 Mo de modèle à distribuer par PVC et ~0,8–1,3 Go de RAM par pod API.

### 3. Pourquoi recherche hybride (pgvector + plein texte + RRF) plutôt que vecteurs seuls ?
Les vecteurs captent le sens et les reformulations, mais lissent les chiffres, montants, dates et références exactes. Le plein texte français (`tsvector` + GIN, `ts_rank_cd`) garantit ces correspondances exactes. RRF (`1/(60+rang)`) fusionne les deux classements sans pondération arbitraire. Des seuils (score vectoriel, couverture lexicale) évitent de répondre hors corpus.

### 4. Pourquoi pas un reranker cross-encoder après la recherche ?
Ce serait une amélioration de précision, mais cela ajoute un modèle lourd (latence CPU ou GPU, RAM) et une dépendance. Le jeu actuel atteint Hit@3 = 1,00 et MRR = 0,841 en démo ; ajouter un reranker n'est pas justifié tant qu'un jeu live plus difficile ne montre pas de gain mesuré. À évaluer avec `evals/run_eval.py` avant/après.

### 5. Que se passe-t-il si on change de modèle d'embeddings en production ?
Les anciens vecteurs ne sont plus comparables aux nouveaux : il faut une réindexation complète. Procédure expand/contract : pré-télécharger le nouveau modèle dans le PVC, créer une nouvelle colonne/table ou versionner les chunks, lancer le job `arq` avec `force=True` (ou un job dédié), vérifier les évaluations, puis basculer. `Document` est déjà versionné et `ingest_corpus()` invalide le cache Redis des réponses.

### 6. Pourquoi découper par titres Markdown plutôt que par taille fixe ou par LLM ?
Le découpage par `##`/`###` conserve le contexte des sections, tableaux et questions FAQ, et permet de citer `[document_id § section]`. Les sections trop longues sont fenêtrées avec chevauchement. Un découpage sémantique par LLM coûterait cher, serait non déterministe et pourrait changer à chaque réingestion. Limite : si les documents n'ont pas de structure de titres claire, la qualité baisse.

### 7. Pourquoi le mode live n'a-t-il pas été validé avec un vrai LLM ?
Aucune clé n'était fournie et il était interdit d'en chercher une. Le client compatible OpenAI/OpenRouter (`app/core/llm_client.py`) et `LiveBrain`/`LiveAnswerGenerator` sont testés avec de faux transports et de faux clients (`tests/test_llm_resilience.py`) : raisonnement retiré, 800 jetons minimum, 429/5xx avec backoff, secours, quotas, repli JSON texte validé Pydantic, contrôle des citations. Pour valider en réel : fournir `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` (OpenRouter par défaut, principal `nvidia/nemotron-3.5-lightning:free`, secours `nvidia/nemotron-3.5-super-vl:free`), lancer une batterie de questions puis refaire les évaluations. Ne dites jamais « testé avec un vrai LLM » ici.

### 8. Pourquoi un mode démo et un échec fermé plutôt qu'un fallback silencieux vers le démo ?
Le mode démo permet de développer, tester, démontrer et faire tourner la CI sans réseau ni coût. Mais si une clé réelle est configurée et que le LLM échoue (y compris quotas dépassés), basculer silencieusement en démo tromperait l'utilisateur sur la nature de la réponse. En mode live, l'échec lève `AgentLLMError` / `AnswerGenerationError` et conduit à une escalade (`FAIL_CLOSED_ANSWER`) ou à un `503`, sans exécuter d'outil.

## Agents, outils et sécurité

### 9. Que couvre la résilience LLM et que manque-t-il ?
`app/core/llm_client.py` couvre le timeout, jusqu'à `LLM_MAX_RETRIES + 1` tentatives avec backoff exponentiel et jitter sur 429/5xx/timeouts, le fournisseur de secours (`LLM_FALLBACK_*`, base et clé héritées du principal si vides), les quotas journaliers globaux et par utilisateur dans Redis (`LLM_DAILY_QUOTA`, `LLM_USER_DAILY_QUOTA`), au moins 800 jetons de sortie, le retrait du raisonnement et le repli JSON texte validé Pydantic. Manque encore le disjoncteur partagé Redis (`LLM_CIRCUIT_*`), prévu comme protection supplémentaire contre les pannes prolongées.

### 10. Pourquoi ne pas utiliser MCP ?
MCP standardise l'exposition d'outils/ressources à des clients LLM, utile quand plusieurs clients ou serveurs doivent partager des outils. Ici, le registre d'outils est interne, avec schémas Pydantic et permissions en intersection côté serveur, ce qui suffit et reste plus simple à sécuriser et tester. On pourrait exposer ce registre via un serveur MCP plus tard, mais les contrôles (validation, scopes, profil d'agent, precheck, HITL, audit) devraient rester côté serveur.

### 11. Pourquoi un registre d'outils Pydantic fermé plutôt qu'exposer des API ou du SQL au modèle ?
Parce que le modèle peut être manipulé (injection) ou se tromper. Un outil = une fonction Python + un modèle strict (`extra="forbid"`, motifs, bornes) avec un mode `read`/`write_direct`/`write_sensitive`. Il n'y a ni SQL libre ni HTTP générique. Les schémas JSON sont dérivés de Pydantic et la sortie du modèle est revalidée côté serveur (`ToolRegistry.validate_arguments`).

### 12. Comment empêchez-vous un agent manipulé d'exécuter une action non autorisée ?
Défense en profondeur : masquage PII et détection d'injection en entrée ; routeur et profils d'outils par agent (`AGENT_TOOL_PROFILES`) ; intersection avec les scopes OAuth2 recalculés et l'agence du client ; schémas Pydantic fermés ; precheck métier ; actions sensibles en `propose_*` avec interruption et validation 4 yeux ; vérification du hash des arguments et de l'expiration ; contrôle que l'employé demandeur est toujours actif et a toujours le scope au moment d'exécuter ; audit de chaque refus (`tool.denied`) ; garde-fou de sortie.

### 13. Pourquoi une validation humaine 4 yeux plutôt qu'une simple confirmation de l'utilisateur ?
Une confirmation par le même conseiller ne protège pas contre l'erreur ou la fraude interne. Les 4 yeux exigent un approbateur différent du demandeur (contrôle identifiant et e-mail), avec un rôle habilité selon l'action et le montant (≤ 75 000 FCFA vs ≤ 750 000 FCFA vs double validation superviseur puis conformité au-delà de 750 000 FCFA). La décision est en base, tracée et expire après 24 h.

### 14. Que se passe-t-il si les arguments changent entre la proposition et l'exécution ?
Chaque proposition stocke `args_hash = SHA-256` des arguments canoniques (`hash_arguments`). À la décision et à la reprise, `ApprovalService.decide()` et `verify_for_resume()` recalculent le hash et le comparent ; toute différence invalide l'approbation (`status="invalidated"`), écrit `approval.invalidated` dans l'audit et aucune action n'est exécutée.

### 15. Comment garantissez-vous qu'un remboursement n'est exécuté qu'une fois ?
Trois niveaux : une clé d'idempotence dérivée (`approval:{id}:execute` ou `run:{run_id}:{tool}:{args_hash}`), un cache Redis rapide (`SETEX`) et surtout la contrainte unique `tool_calls.idempotency_key` en PostgreSQL. Même clé + mêmes arguments ⇒ résultat rejoué (`reused=True`) sans nouvel effet ; mêmes clés + arguments différents ⇒ `ToolIdempotencyConflictError` et aucune exécution. L'approbation elle-même est unique par `(run_id, action, args_hash)`.

### 16. Que se passe-t-il si deux superviseurs cliquent « approuver » en même temps sur deux instances ?
`ApprovalService.decide()` verrouille la ligne (`SELECT ... FOR UPDATE`), la première décision passe et enregistre `approved` ; la seconde voit un statut non `pending` et renvoie `already_decided=True` sans nouvelle exécution. `AgentService.decide()` ajoute un verrou Redis court `guichet:approval:resume:{id}` pour éviter deux reprises simultanées ; même si ce verrou échoue, l'idempotence de l'outil protège l'effet métier.

### 17. Pourquoi un JWT court + relecture de l'employé à chaque requête, n'est-ce pas coûteux ?
Le JWT (15 min) évite une session serveur en mémoire, incompatible avec plusieurs instances. Relire l'employé par clé primaire coûte peu et permet une révocation quasi immédiate : un compte désactivé ou un rôle changé s'applique sans attendre l'expiration, car les scopes sont l'intersection du jeton et des scopes actuels du rôle. C'est un choix assumé : une requête SQL légère de plus contre une sécurité et une cohérence meilleures.

### 18. Que se passe-t-il si un jeton est volé ? Quelles sont les limites ?
Le voleur a accès aux routes autorisées par les scopes du jeton et aux clients de l'agence de l'employé, pendant au plus 15 minutes. La désactivation de l'employé en base coupe l'accès immédiatement (relecture), et le rate limiting limite l'abus. Limites assumées : pas de jeton de rafraîchissement implémenté, pas de liste de révocation par `jti` ni de rotation de `AUTH_JWT_SECRET` sans invalider tous les jetons. En production : TLS partout, cookies `Secure` (`AUTH_COOKIE_SECURE=true`), rotation des secrets.

### 19. Comment protégez-vous les données personnelles dans les prompts, logs et audit ? Quelles limites ?
`apply_input_guardrails()` masque e-mails, téléphones, cartes, IBAN, jetons et documents d'identité avant stockage/prompt ; `JsonFormatter` et `record_audit_events()` appliquent la même rédaction aux logs et payloads ; les clés sensibles (`password`, `secret`, `token`, `iban`, `api_key`...) sont remplacées par `[REDACTED]`, sauf compteurs de tokens et `*_last4`. Limites : ce sont des expressions régulières, donc une PII non reconnue (adresse postale, nom libre) ou un format inhabituel peut passer ; les garde-fous de sortie re-masquent et signalent `pii_in_output`.

### 20. Que se passe-t-il si Redis tombe ?
Le rate limiter échoue en mode fermé (`RateLimitBackendError` → `503`) et `/health/ready` renvoie `503` avec `redis: unavailable` : on refuse les écritures et appels LLM plutôt que de laisser passer sans quotas. Le cache RAG est best-effort : une erreur Redis est loggée et traitée comme un miss, la base reste la vérité. L'idempotence reste garantie par PostgreSQL même sans Redis. La file arq s'accumule et attend le retour de Redis ; les jobs en cours peuvent être relancés, l'ingestion est idempotente.

### 21. Que se passe-t-il si PostgreSQL tombe ?
`/health/ready` renvoie `503` (`database: unavailable`), les requêtes qui ont besoin de la base échouent proprement (le pool SQLAlchemy a des timeouts de connexion et de requête), l'API ne peut plus lire ni écrire, et le worker arq échoue puis réessaie selon `ARQ_MAX_TRIES`. Le middleware journalise et renvoie `500` le cas échéant. Aucune action n'est exécutée sans transaction validée ; les approbations et l'audit sont dans la même base, donc cohérents.

### 22. Que se passe-t-il si le worker tombe ou si un job plante ?
Les jobs restent dans Redis (arq) et le worker les reprend au redémarrage. `ARQ_MAX_TRIES=3`, `ARQ_JOB_TIMEOUT_SECONDS=600`. Chaque document est persisté dans sa propre transaction (`_persist_document`), donc un crash laisse un état cohérent et le rejeu saute les documents déjà à jour (`_has_active_chunks` + SHA-256). Pendant ce temps l'API continue de servir le corpus existant ; il faut surveiller la profondeur de file (`LLEN`) car aucune métrique dédiée n'est encore exposée.

### 23. Le journal d'audit est-il vraiment infalsifiable ?
Il est en ajout seul applicatif : trigger qui refuse `UPDATE`/`DELETE`, chaînage SHA-256 par `chain_id`, têtes de chaîne, ancres de purge (`audit_chain_anchors`) et vérification `verify_audit_chain()`. Limites honnêtes : un superutilisateur/DBA peut désactiver le trigger ou réécrire toute la chaîne et les têtes ; les chaînes étant éclatées en 4 096 shards, l'ordre global entre traces différentes n'est pas garanti (les événements d'une même trace vont dans la même chaîne). Pour une garantie forte en production, il faut des ancres périodiques signées et/ou un export vers un stockage WORM/append-only, et un rôle PostgreSQL applicatif limité à `INSERT`/`SELECT`.

### 24. Comment déboguez-vous une réponse fausse en production ?
On part du `trace_id` renvoyé par `/chat` ou `/ask` : `GET /audit?trace_id=...` (ou `/ui/trace/<run_id>`) montre les étapes, le routage, `retrieval.search` (passages, citations, scores, cache), `guardrail.output` (violations) et `agent.response`. Les logs JSON et les spans OTel partagent le même `trace_id`, et les payloads d'audit sont expurgés mais suffisants pour voir les décisions. On peut ensuite rejouer la question dans une base de test, comparer la version du document et les seuils `RETRIEVAL_*`.

## Coûts, échelle et production

### 25. Les garde-fous à base de règles ne sont-ils pas fragiles ? Pourquoi pas un classifieur ML ?
Oui, des formulations inédites ou dans une autre langue peuvent passer : les motifs sont normalisés (minuscules, sans accents) et testés (10 variantes d'injection, tests de garde-fous, 13/13 en évaluation), mais ce n'est pas une garantie absolue. C'est pour cela qu'ils sont une couche parmi d'autres : permissions, outils typés, validation humaine, idempotence, audit et vérification des citations. Un classifieur ML peut être ajouté en complément, jamais en remplacement des contrôles serveur.

### 26. Quel est le coût pour 1 000 demandes et comment le réduire ?
Chiffrage dans `docs/ECHELLE.md` § 5.3 (hypothèses : 80 % de `/chat` à 3 appels LLM, 20 % de `/ask` à 1 appel, tarif petit modèle 0,15 $/M tokens entrée et 0,60 $/M sortie) : environ **0,60 $ pour 1 000 demandes** avant cache, ~**0,20 $** avec 70 % de réponses servies par le cache Redis. Les embeddings locaux ont un coût marginal quasi nul (RAM/CPU). Leviers : cache exact, plafond `max_tokens`, température 0, modèle plus petit, auto-hébergement vLLM au-delà de ~10–20 M de demandes/mois. Ces montants sont des ordres de grandeur à recalculer avec le tarif réel.

### 27. Comment tenez-vous 200 utilisateurs simultanés avec p95 < 2 s ?
Mesuré : 2 instances API = ~28 req/s sur ce matériel (1 cœur par event loop), 0 échec à 200 utilisateurs mais p95 13 s (saturation). Dimensionnement : ~10–15 req/s par pod API selon CPU et cache miss, donc **~10–12 réplicas API** (HPA 3–20) sur nœuds dédiés, PgBouncer devant PostgreSQL au-delà de 3 pods, réplicas de lecture pour audit/dashboard, Redis HA/Cluster, worker séparé. L'autoscaling sur longueur de file arq (KEDA) et le test de charge avec un vrai LLM restent à faire.

### 28. Pourquoi pas de streaming SSE ni de réponses asynchrones ?
Les réponses `/chat` et `/ask` sont synchrones, bornées par `AGENT_REQUEST_TIMEOUT_SECONDS` (60 s) et le timeout LLM (40 s par défaut). Le streaming SSE améliorerait la perception de latence, et un mode « soumettre un job puis suivre » serait utile pour les demandes longues. Ce n'est pas implémenté ; il faudrait un canal Redis Pub/Sub (déjà prévu dans l'architecture cible) et des endpoints de suivi, sans casser l'architecture sans état.

### 29. Que manque-t-il pour une mise en production réelle ? Soyez exhaustif.
Secrets réels, `PUBLIC_DEMO=false` et changement des comptes de démo ; validation du mode live avec un vrai fournisseur ; câblage du disjoncteur Redis et de l'archivage froid externe de l'audit ; exécution réelle de `docker compose` et `helm`/Kubernetes, création du PVC `ReadWriteMany` et des Secrets ; alertes Prometheus/ServiceMonitor réellement branchées ; test de charge réaliste avec LLM réel et rafales d'écritures/approbations ; sauvegardes/PITR testées ; revue de sécurité et exécution de la CI sur GitHub (aucun push fait ici).

### 30. Si vous deviez prioriser trois chantiers pour la suite, lesquels ?
1) **Fiabiliser le mode live** : valider avec un vrai LLM (qualité, latence, citations) et câbler le disjoncteur Redis, avec métriques et tests d'injection de pannes. 2) **Exploitation des données** : archivage froid externe de l'audit avant purge (le job de partitions futures/purge tracée est livré), ancres signées, PgBouncer/réplicas lecture et NetworkPolicy appliquée. 3) **Scalabilité et qualité mesurée** : test de charge réaliste en mode live, scaling KEDA du worker sur la file arq, et extension du jeu d'évaluation (live + cas métier) pour piloter les régressions. Le reste (SSE, compte conformité seedé, jeton de rafraîchissement) vient après.
