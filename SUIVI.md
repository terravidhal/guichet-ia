# Suivi — Guichet IA

## 19 décembre 2026 — Étape 1 : cadrage, plan, corpus et seed

### Fait

- Reprise du travail interrompu (`4fc23d0`) : relecture de `PLAN.md`, des 12 documents existants et
  des consignes. Conservation de la bonne base, corrections et compléments.
- `PLAN.md` mis à jour (version 1.1) pour couvrir les exigences de production à grande échelle :
  - API FastAPI sans état, plusieurs instances derrière un répartiteur, jetons courts et permissions
    recalculées côté serveur, checkpoints LangGraph dans PostgreSQL, SSE via Redis Pub/Sub.
  - SQLAlchemy 2 asynchrone + `asyncpg` avec pool borné et timeouts ; aucune connexion tenue pendant
    un appel LLM.
  - Worker `arq` séparé pour l'ingestion, la réindexation, la rétention de l'audit et les exports,
    jobs idempotents et reprise.
  - Résilience LLM : timeout, retries exponentiels avec jitter, disjoncteur partagé Redis,
    fournisseur de secours, mode démo déterministe sans clé, quotas, fail-closed.
  - Clés d'idempotence sur les actions d'outils (Redis en chemin rapide, contrainte unique
    PostgreSQL en source de vérité), approbations liées au hash des arguments.
  - Limite de débit et quotas métier atomiques dans Redis.
  - Logs JSON structurés avec `trace_id`, OpenTelemetry (OTLP), métriques Prometheus sur `/metrics`,
    sondes `/health/live` et `/health/ready`.
  - Migrations Alembic sans coupure (expand/contract, index `CONCURRENTLY`, Job dédié), liste
    d'index (HNSW, GIN, index partiels, audit), rétention du journal d'audit 5 ans par partitions
    mensuelles avec archivage/purge tracée par le worker.
  - Configuration 12-factor, secrets hors image, `.env.dev` jamais affiché/loggé/commité,
    `.env.example` factice.
  - Diagramme mermaid du graphe d'agents, modèle de données, matrice des rôles, garde-fous G1–G18,
    plan de tests et d'évaluations, scénario de démo sur 10 minutes, risques et limites.
- `docs/DECISIONS.md` créé : 15 ADR couvrant l'architecture, la base asynchrone, le RAG hybride et
  pgvector, les embeddings locaux, Redis/`arq`, la résilience LLM, les permissions/4 yeux,
  l'idempotence, le rate limiting, l'observabilité, les migrations, l'audit et sa rétention, la
  configuration/secrets, la console interne et le corpus/seed.
- `corpus/` complété à **17 documents Markdown** en français, cohérents entre eux :
  - `13-glossaire.md` — définitions opérationnelles et chiffres de référence.
  - `14-protection-donnees-conservation.md` — finalités, durées de conservation (KYC 5 ans, audit
    5 ans, logs techniques 90 jours, sauvegardes 35 jours), droits, incidents, usage de Guichet IA.
  - `15-securite-comptes-acces.md` — sécurité des comptes clients et internes, 2FA, sessions, IBAN,
    rôles, 4 yeux, sécurité spécifique du Guichet IA, incidents.
  - `16-service-client-contacts.md` — coordonnées officielles fictives, horaires des agences et
    services, canaux, priorités P1–P4, escalade et recours.
  - `17-actions-sensibles-validation-humaine.md` — outils de lecture, écriture directe, actions
    sensibles, seuils d'approbation, double validation, 4 yeux, idempotence, cas particuliers.
- Corrections apportées aux documents existants :
  - `02-reglement-paris-sportifs.md` : coquille « se réalisé » corrigée.
  - `04-procedure-reclamation.md` et `08-fonctionnement-agences.md` : renvois vers le document 17
    et le plan de garde-fous clarifiés.
  - `05-verification-identite-kyc.md` : `doc_id` aligné sur le nom de fichier.
  - `07-limites-de-mise.md` : paiement en espèces aligné sur les documents 03/08 (999 € nets par
    ticket, par client et par jour, puis virement ou chèque).
  - Nouveaux documents ajoutés pour couvrir les renvois déjà présents dans le corpus (14, 15, 16)
    et le glossaire/la procédure d'approbation (13, 17).
- `seed/` créé avec trois fichiers JSON valides et cohérents avec le corpus :
  - `seed/clients.json` : 10 clients fictifs (`C-000101` à `C-000110`), e-mails en `@example.test`,
    aucun IBAN complet (4 derniers chiffres + empreinte factice).
  - `seed/tickets.json` : 10 demandes (`T-2026-0041` à `T-2026-0050`) couvrant tous les scénarios
    de la démo et les cas de garde-fous.
  - `seed/payments.json` : 19 opérations (`P-2026-000101` à `P-2026-000119`) avec montants en
    centimes, retenues cohérentes et liens vers les demandes concernées.
- `.env.example` créé avec des valeurs factices couvrant toutes les variables de la pile (DB, Redis,
  `arq`, embeddings, retrieval, LLM principal/secours, disjoncteur, auth, rate limit, approbations,
  audit, observabilité, console).
- `SUIVI.md` créé (ce fichier).

### Vérifications effectuées

- Validation JSON des trois fichiers `seed/*.json` (chargement Python réussi).
- Présence des 17 fichiers `corpus/*.md` ; `doc_id` alignés sur les noms de fichiers.
- Relecture des renvois documentaires et des chiffres clés (retenue 10 % au-delà de 1 000 € de gain
  net par ticket, plafonds KYC, 999 € espèces, 500 € dépôt espèces/jour, 48 h ouvrées, 15 jours
  calendaires, 5 ans de conservation, 2FA > 1 000 €, 24 h après changement d'IBAN).
- `.env.dev` n'a pas été affiché ni modifié ; il reste couvert par `.gitignore`. Aucun secret dans
  les fichiers ajoutés.

### Limites, raccourcis et points à connaître

- **Code applicatif non encore écrit à cette étape** : ce jalon livre le plan, les décisions, le
  corpus, le seed et la configuration d'exemple. Les migrations Alembic, l'API, le graphe LangGraph,
  les outils, les tests, le Dockerfile, `docker compose`, le workflow GitHub Actions et les
  manifests Kubernetes seront ajoutés aux étapes suivantes. Il est donc normal qu'aucun `pytest`,
  `ruff` ou `mypy` ne soit exécutable ici.
- **Pas de Docker local** : PostgreSQL et Redis de développement sont fournis via `.env.dev`, mais
  l'image Docker, `docker compose` et Kubernetes ne pourront pas être exécutés dans cet
  environnement. Ils seront écrits puis validés statiquement (et signalés comme non exécutés
  localement).
- **Aucune clé LLM fournie** : aucune clé n'a été cherchée sur le serveur. Le mode `demo`
  déterministe est le chemin par défaut et testé ; le mode `live` reste à valider lorsqu'une clé
  compatible OpenAI sera fournie.
- **Règles et références fictives** : PariDemo, l'ARJH, le médiateur, les numéros, adresses et
  obligations citées sont fictifs et destinés à la démonstration. Ils ne constituent pas un avis
  juridique ou fiscal.
- **Aucun push ni déploiement** : commit local uniquement, avec l'auteur du dernier commit.

### Prochaines étapes (jalons suivants)

1. Squelette Python 3.12 (`pyproject.toml`, `src/guichet_ia/`), configuration `pydantic-settings`,
   logs JSON et rédaction PII.
2. Modèle SQLAlchemy 2 async + Alembic + migrations sans coupure + chargeur de seed idempotent.
3. Ingestion corpus et recherche hybride pgvector/plein texte via worker `arq`.
4. Graphe LangGraph (intake, triage, agents, verify, approbation, réponse), faux LLM déterministe,
   client LLM résilient (timeout, retries, disjoncteur, secours), registre d'outils typés,
   politique RBAC/4 yeux, idempotence.
5. API FastAPI (demandes, approbations, audit, santé, métriques), authentification, rate limiting,
   SSE, console interne.
6. Batterie pytest (sans LLM réel, sockets bloquées), jeu d'évaluation de 50 questions, `ruff`,
   `mypy` strict.
7. Dockerfile multi-étapes non-root, `docker compose`, workflow GitHub Actions, manifests
   Kubernetes, `README.md` orienté recruteur et scénario de démo final.
