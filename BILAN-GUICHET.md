# Bilan — Guichet IA (PariDemo fictif)

_Étape du 20 décembre 2026 — remise à niveau, vérifications complètes et documentation recruteur._

## Ce qui marche (vérifié à cette étape)

- **Qualité** : `make lint` vert (`ruff` + `mypy --strict`, 88 fichiers) ; `pytest` **99 passés,
  1 E2E ignoré** sans `RUN_E2E=1` (aucun appel LLM, réseau sortant bloqué).
- **Données** : migrations Alembic à jour, seed idempotent (8 agences, 3 comptes, 10 clients,
  10 tickets, 19 paiements), ingestion idempotente (17 documents, 169 chunks, embeddings locaux
  384 dims).
- **Évaluations** : `make eval` → Hit@3 1,00, MRR 0,857, refus hors corpus 1,00 ; `make eval-cases`
  (47 cas) → routage 100 %, rappel@5 100 %, refus 100 %, injections bloquées 100 % (13/13).
- **Parcours métier en mode demo** : question sourcée avec citations, **réclamation créant un
  ticket** (outil `create_ticket` ajouté au profil de `agent_reclamations` et au cerveau démo),
  remboursement bloqué en `waiting_approval` puis approuvé une seule fois par un superviseur
  (rejeu idempotent), injection + IBAN tiers refusés et audités, jeu responsable P1 avec message
  d'aide, auto-exclusion immédiate non levable.
- **Garde-fous et traçabilité** : masquage PII avant prompt/stockage, refus hors sujet, citations
  vérifiées, audit chaîné partitionné, endpoints `/audit` protégés, console web complète.
- **Exploitation** : API sans état, pool async borné, worker `arq`, cache RAG Redis, rate limiting
  Lua fail-closed, logs JSON avec `trace_id`, OpenTelemetry, Prometheus, sondes live/ready,
  Dockerfile non root, Compose, manifests Kubernetes, chart Helm, CI GitHub Actions.
- **Tenue en charge** (résultats versionnés) : `final-50` 0 échec / 23,1 req/s / p95 3,4 s ;
  `final-200` 0 échec / 27,9 req/s / p95 13 s / RSS max 2,86 Go.
- **Documentation** : `README.md` orienté recruteur (5 lignes, captures, diagrammes mermaid,
  scénarios reproductibles, résultats, limites), `docs/DECISIONS.md` (ADR-001 à ADR-026),
  `docs/ECHELLE.md`, `SUIVI.md`.

## Ce qui manque / raccourcis assumés

- **Mode live non validé** : aucune clé LLM fournie ; `langchain-openai` testé avec faux appel
  injecté. **Résilience LLM complète non câblée** : backoff exponentiel avec jitter, disjoncteur
  partagé Redis, fournisseur de secours, quotas journaliers (champs présents, plan dans
  `docs/ECHELLE.md` § 5.3).
- **Rétention planifiée de l'audit** : partitions mensuelles et `AUDIT_RETENTION_DAYS` présents,
  mais job de création de partitions futures / archivage froid / purge tracée non livré.
- **Docker / Kubernetes / Helm non exécutés** dans cet environnement (pas de Docker, pas de
  binaire `helm`) : validation statique uniquement par les tests.
- **Temps réel** : abandonné volontairement à cette étape — les réponses `/chat` sont synchrones,
  pas de streaming SSE ni de notifications temps réel des approbations ; historique du temps
  passé non chiffré précisément dans le dépôt (commits locaux horodatés). Mesures de charge en
  mode demo sur machine partagée, sans écritures/approbations massives.
- **Divers** : pas de jeton de rafraîchissement ; compte `conformite` non seedé ; agrégats du
  dashboard à la demande ; garde-fous à base de motifs (pas de classifieur ML) ; E2E Playwright
  ignoré sans `RUN_E2E=1`.

## Checklist avant mise en ligne (à vérifier par Claude)

1. **Secrets et comptes** : fournir `DATABASE_URL`, `REDIS_URL`, `AUTH_JWT_SECRET` fort,
   `LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL` via un gestionnaire de secrets (jamais dans l'image) ;
   supprimer ou changer les comptes/mots de passe de démo ; `APP_ENV=production`,
   `AUTH_COOKIE_SECURE=true` ; vérifier que `.env.dev` n'est jamais présent sur le serveur ni dans
   git.
2. **LLM réel** : tester le mode live (routage structuré, `bind_tools`, citations, tokens réels,
   timeout), puis implémenter/activer backoff+jitter, disjoncteur Redis, fournisseur de secours
   et quotas journaliers ; refaire les évaluations en mode live.
3. **Base et résilience** : PostgreSQL managé avec sauvegardes/PITR, réplicas de lecture si besoin,
   PgBouncer, extensions `vector`/`pg_trgm` disponibles, test de restauration ; Redis persistant
   ou Cluster ; dimensionner pool et timeouts ; vérifier les migrations `CONCURRENTLY` hors
   transaction et le Job Alembic avant déploiement.
4. **Audit et conformité** : livrer le job de partitions futures/archivage/purge, vérifier la
   chaîne d'audit et les droits, définir la rétention réelle (5 ans), purger toute donnée de
   démonstration avant ouverture.
5. **Conteneurs et orchestration** : construire et scanner l'image, exécuter réellement
   `docker compose up --build`, `helm lint`/`helm template` (dev et prod), déployer en staging,
   vérifier PVC modèle `ReadWriteMany` pré-rempli, `EMBEDDING_LOCAL_FILES_ONLY=true`, Ingress TLS
   + en-têtes de sécurité, HPA/PDB, sondes et arrêt propre.
6. **Observabilité et charge** : brancher un collecteur OTLP, vérifier `/metrics`, logs JSON sans
   PII et alertes (5xx, latence LLM, saturation pool, Redis, échecs d'approbation) ; refaire un
   test de charge réaliste (LLM réel, écritures/approbations) et ajuster réplicas/PgBouncer.
7. **Sécurité et CI** : déclencher GitHub Actions (push sur une branche/PR), activer Dependabot
   ou scan d'image, revue de sécurité (rate limiting, CSRF, JWT, scopes, injection), vérifier
   CORS/HTTPS et rotation des secrets.

## Mise à jour — étape cours (20 décembre 2026)

Ajout de la documentation de maîtrise : `docs/COMPRENDRE/` (16 chapitres + index, chacun avec
idée en 5 lignes, schéma, références exactes au code vérifiées, effet de suppression, 2 exercices
et solutions, 8 questions d'entretien, lien avec le parcours DataCamp), `docs/DEMO-5-MIN.md`
(script mot à mot) et `docs/QUESTIONS-PIEGES.md` (30 questions/réponses). Aucun code applicatif
modifié. Les limites listées ci-dessus restent valables et sont explicitées dans le cours :
mode live non validé, résilience LLM avancée (backoff/jitter, disjoncteur Redis, secours,
quotas) non câblée, archivage planifié de l'audit non livré, Docker/Kubernetes/Helm validés
statiquement seulement, spans OTel limités au HTTP + SQLAlchemy, `AGENT_ROUTE_CONFIDENCE`
déclarée mais non alimentée, `/metrics` sans authentification applicative et absence de
NetworkPolicy/ServiceMonitor dans les manifests.
