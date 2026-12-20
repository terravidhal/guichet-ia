# Bilan — Guichet IA (PariDemo fictif)

## Passe 3 (20/12) : interface TerraVidhal UI

- **Ce qui a changé** : les huit pages de la console (base, connexion, guichet, approbations,
  trace, document, tableau de bord, à-propos, erreur) reprennent le style TerraVidhal UI :
  neutres zinc clair/sombre (`light-dark()`, `--bg`, `--surface`, `--line`, `--line2`, `--ink`,
  `--muted`), bouton de thème persistant, cadre central 1120 px bordé, séparateurs `.rule` à
  « + », en-tête collant 60 px, titres Cal Sans 400, texte Geist, chiffres et identifiants Geist
  Mono, boutons pilule `.btn`/`.solid`/`.ghost`, contrôle segmenté `.seg`, listes en lignes
  `.row`, focus visible `--accent`. Les polices sont servies localement depuis
  `app/web/static/fonts/` (`@font-face`, `font-display: swap`, aucun appel Google Fonts ni CDN) ;
  Cal Sans, Geist et Geist Mono sont sous SIL OFL 1.1 (`fonts/LICENCES.txt`). Le tableau de bord
  est un registre, le guichet une conversation lisible avec sources numérotées et saisie
  collante, la connexion montre une phrase, le formulaire et les comptes de démo en lignes avec
  « Utiliser ». L'or `--gold` est réservé à la validation humaine ; `--accent` sert aux liens,
  au focus et à l'action principale ; les statuts gardent un libellé texte et les contrastes
  sont ≥ 4,5:1 dans les deux thèmes.
- **Captures (24 fichiers, `docs/captures/`, 1440×900 et 390×844, clair et sombre)** :
  `login`, `chat`, `approvals` (compte superviseur), `trace`, `dashboard`, `about` — suffixes
  `-1440-light.png`, `-1440-dark.png`, `-390-light.png`, `-390-dark.png`. Captures régénérées en
  mode démo après connexion agent, question sourcée et demande de remboursement en attente,
  puis approbation superviseur ; chacune a été inspectée (aucun débordement, aucune coupure).
- **Vérifications** : `ruff` OK, `mypy --strict` OK (95 fichiers), `pytest` 121 passés + 1 E2E
  ignoré sans `RUN_E2E=1`, `make eval` Hit@3 1,00 / MRR 0,833 / refus 1,00, `make eval-cases`
  47 cas à 100 % (routage, rappel@5, refus, injections).
- **À vérifier en ligne (Claude)** : ouvrir `https://guichet-ia.terravidhal.me/ui/login` en clair
  et en sombre (bouton de thème, persistance après rechargement), vérifier dans l'onglet réseau
  que les polices viennent de `/ui/static/fonts/` sans requête Google Fonts/CDN ; se connecter
  avec le compte agent de démo (`Utiliser`), poser une question sourcée (sources numérotées,
  badges, saisie collante en bas), contrôler le tableau de bord (registre, période `.seg`), puis
  avec le compte superviseur la file d'approbations et la trace ; vérifier que l'or n'apparaît
  que sur la validation humaine, les contrastes dans les deux thèmes et l'absence de
  débordement à 390 px ; comparer les pages aux 24 captures de `docs/captures/`.

_Étape du 20 décembre 2026 — remise à niveau, vérifications complètes et documentation recruteur._

## Ce qui marche (vérifié à cette étape)

- **Qualité** : `make lint` vert (`ruff` + `mypy --strict`, 95 fichiers) ; `pytest` **121 passés,
  1 E2E ignoré** sans `RUN_E2E=1` (aucun appel LLM, réseau sortant bloqué).
- **Données** : migrations Alembic à jour, seed idempotent (8 agences, 3 comptes, 10 clients,
  10 tickets, 19 paiements), ingestion idempotente (17 documents, 169 chunks, embeddings locaux
  384 dims).
- **Évaluations** : `make eval` → Hit@3 1,00, MRR 0,841, refus hors corpus 1,00 ; `make eval-cases`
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

- **Mode live non validé** : aucune clé LLM fournie ; le client OpenRouter/OpenAI-compatible,
  les 429/5xx, le secours, les quotas, le repli JSON texte et le strip du raisonnement sont testés
  avec de faux clients et transports. **Disjoncteur partagé Redis** décrit mais non câblé.
- **Rétention planifiée de l'audit** : job `arq` cron livré (partitions futures + purge tracée
  au-delà de `AUDIT_RETENTION_DAYS` avec ancres) ; l'archivage froid externe n'est pas implémenté.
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
mode live non validé (résilience et rétention de l'audit depuis livrées à l'étape finitions),
disjoncteur Redis et archive froide non câblés, Docker/Kubernetes/Helm validés statiquement
seulement, spans OTel limités au HTTP + SQLAlchemy, `AGENT_ROUTE_CONFIDENCE` déclarée mais non
alimentée ; `/metrics`, NetworkPolicy et ServiceMonitor sont livrés à l'étape finitions.


## Mise à jour — étape finitions (20 décembre 2026)

- **PariDemo en Afrique centrale** : tous les montants du corpus, des seeds, des exemples, des
  tests, de l'interface et de la documentation passent en FCFA (format `25 000 FCFA`, colonne
  `payments.currency = XAF`, migration `0009_fcfa_and_audit_anchors`), sans nom de ville ni de
  pays réel (zones et agences fictives, heures en « heure locale », fuseau UTC+1 sans ville).
  Corpus ré-ingéré (17 documents, 169 chunks), évaluations relancées.
- **Rendu des réponses** : plus de Markdown brut dans le chat ; `clean_chat_answer()` retire les
  `**` et transforme les tableaux `|` en listes lisibles, et le JS construit phrases, listes et
  tableaux uniquement par `textContent` (aucun `innerHTML`, aucun risque XSS).
- **Résilience LLM réelle** : client compatible OpenAI (`app/core/llm_client.py`) pour OpenRouter
  (principal `nvidia/nemotron-3.5-lightning:free`, secours `nvidia/nemotron-3.5-super-vl:free`),
  au moins 800 jetons de sortie, raisonnement retiré, 429/5xx/timeouts avec backoff+jitter,
  secours qui hérite de la base et de la clé du principal, quotas journaliers globaux et par
  utilisateur (`LLM_DAILY_QUOTA`, `LLM_USER_DAILY_QUOTA`), et repli JSON texte validé Pydantic
  avec une nouvelle tentative si invalide pour le routage et les outils.
- **Rétention de l'audit** : job `arq` quotidien `audit_retention_job` (2 h) qui crée les
  partitions mensuelles futures et purge les partitions plus vieilles que
  `AUDIT_RETENTION_DAYS`, en écrivant un événement `audit.retention_purged` et des ancres de
  chaîne (`audit_chain_anchors`) pour que `verify_audit_chain()` reste vrai.
- **Métriques et déploiement** : `/metrics` accepte un jeton (`METRICS_TOKEN`) ou seulement un
  appel direct depuis les réseaux internes configurés ; Ingress bloque `/metrics` ; NetworkPolicy
  et ServiceMonitor ajoutés dans `deploy/k8s/` et le chart Helm (activés en prod).
- **Démo publique** : trois comptes (agent, superviseur, admin) et leurs mots de passe affichés
  sur `/ui/login` quand `PUBLIC_DEMO=true` ; bouton « Remettre la démo à zéro » réservé à
  l'admin (`POST /ui/admin/reset-demo`, CSRF, seed rechargé, trace `demo.reset`).
- **Page publique `/a-propos`** (sans connexion) : six lignes, schéma du parcours et lien vers le
  dépôt ; captures 1440/390 refaites, y compris `about-1440.png` et `about-390.png`.
- **Vérifications** : `ruff` et `mypy --strict` verts (95 fichiers) ; `pytest` **121 passés +
  1 E2E ignoré** ; E2E Playwright exécuté avec captures ; `make eval` Hit@3 1,00, MRR 0,841,
  refus 1,00 ; `make eval-cases` 47 cas, routage/rappel/refus/injections 100 %.
- **Limites restantes** : mode live non exercé avec une vraie clé ; disjoncteur Redis et
  archivage froid externe non câblés ; Docker/Kubernetes/Helm toujours validés statiquement.
