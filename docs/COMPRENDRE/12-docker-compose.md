# 12 — Docker et Docker Compose

> Brique : construire une image reproductible, non root, sans secret, et lancer la pile complète (PostgreSQL + pgvector, Redis, migrations/ingestion, API, worker) avec un seul `docker compose up`.
> Notions DataCamp reliées : LLMOps (déploiement reproductible, séparation API/worker, configuration), OpenAI API (clés hors image), embeddings (cache du modèle partagé). LangChain/Pinecone/MCP : non concernés directement.

## L'idée en 5 lignes

1. Le `Dockerfile` est multi-étapes : un étage `builder` installe l'application dans `/opt/venv`, un étage `runtime` (`python:3.12-slim`) ne copie que le venv, le code, le corpus, le seed et `alembic.ini`, puis passe en utilisateur non root `10001:10001`.
2. Aucun secret n'entre dans l'image : `.dockerignore` exclut `.env*`, `.git`, `.venv`, `.cache`, les tests, la doc et le déploiement ; la configuration arrive par l'environnement au lancement (12-factor).
3. L'image installe `libgomp1` (requis par ONNX/fastembed), crée `/app/.cache/fastembed` et `/tmp/guichet`, expose `8000`, un `HEALTHCHECK` sur `/health/live`, et lance un seul processus `uvicorn` (`--workers 1`, `--proxy-headers`, `--timeout-keep-alive 65`).
4. `docker-compose.yml` déclare cinq services : `postgres` (pgvector/pg16), `redis` (7-alpine, AOF), `migrate` (migrations Alembic + seed + ingestion, puis s'arrête), `app` (API sur `APP_PORT`) et `worker` (`arq`), avec healthchecks et chaîne `depends_on`.
5. Le volume `fastembed_cache` est partagé : `migrate` peut télécharger le modèle (`EMBEDDING_LOCAL_FILES_ONLY=false`), `app` et `worker` le lisent en mode local seulement (`true`). Limite signalée : Docker n'est pas disponible dans l'environnement de cette étape ; Dockerfile et Compose sont validés statiquement par `tests/test_devops.py`, pas exécutés ici.

## Schéma

```text
docker compose up --build
  |
  |-- postgres (pgvector/pgvector:pg16)  healthcheck: pg_isready
  |      volume pgdata
  |-- redis (redis:7-alpine --appendonly yes)  healthcheck: redis-cli ping
  |      volume redisdata
  |-- migrate (image guichet-ia:local, même env + .env)
  |      command: alembic upgrade head
  |               python -m app.db.seed
  |               python -m app.rag.ingest
  |      EMBEDDING_LOCAL_FILES_ONLY=false, volume fastembed_cache:/app/.cache/fastembed
  |      s'arrête en 0 -> condition service_completed_successfully
  |-- app (port ${APP_PORT:-8000}:8000)  depends_on migrate completed, postgres/redis healthy
  |      healthcheck /health/live, EMBEDDING_LOCAL_FILES_ONLY=true
  |      .env chargé par env_file (non copié dans l'image)
  `-- worker  depends_on migrate completed, postgres/redis healthy
         command: python -m arq app.worker.WorkerSettings

Image Docker (multi-étapes) :
  builder  python:3.12-slim + venv + pip install .  (pas de .env)
  runtime  python:3.12-slim + libgomp1 + /opt/venv + app/ + corpus/ + seed/
           utilisateur 10001:10001  read-only friendly  HEALTHCHECK /health/live
```

## Où c'est dans le code

- `Dockerfile`
  - étages `builder` et `runtime`, `WORKDIR /build` puis `/app`, `COPY --from=builder /opt/venv /opt/venv`.
  - `COPY --chown=app:app alembic.ini ./`, `app`, `corpus`, `seed` (pas de `.env`, pas de tests).
  - `libgomp1` + `ca-certificates`, création de l'utilisateur `app` uid/gid 10001.
  - `HEALTHCHECK ... /health/live`, `CMD ["uvicorn", "app.api.main:app", ..., "--workers", "1", ...]`.
- `.dockerignore` — exclut `.git`, `.env`, `.env.*`, `.venv`, `.cache`, caches, `tests`, `evals`, `docs`, `deploy`, `.github`, `Makefile`, `PLAN.md`, `SUIVI.md`.
- `.gitignore` — couvre `.env*` sauf `.env.example`, `.venv/`, `.cache/`, `*.onnx`, etc. (`.env.dev` n'est jamais suivi).
- `docker-compose.yml`
  - ancre YAML `x-app-common` : build, image `guichet-ia:local`, `env_file: [.env]`, environnement commun (`APP_ENV`, `DATABASE_URL`, `REDIS_URL`, `EMBEDDING_CACHE_DIR=/app/.cache/fastembed`, `EMBEDDING_LOCAL_FILES_ONLY`), volume modèle, `security_opt: no-new-privileges`, `cap_drop: [ALL]`, `init: true`.
  - services `postgres`, `redis`, `migrate`, `app`, `worker` ; healthchecks et `depends_on` (`condition: service_healthy` / `service_completed_successfully`) ; volumes `pgdata`, `redisdata`, `fastembed_cache`.
  - `migrate` : `alembic upgrade head`, `python -m app.db.seed`, `python -m app.rag.ingest`, `EMBEDDING_LOCAL_FILES_ONLY=false`.
  - `app` : port `${APP_PORT:-8000}:8000`, healthcheck `/health/live`.
  - `worker` : `python -m arq app.worker.WorkerSettings`.
- `.env.example` — valeurs factices, à copier en `.env` pour Compose (jamais commité). `.env.dev` local est chargé par `app/core/config.py` (`ENV_FILES = (os.getenv("ENV_FILE", ".env.dev"), ".env")`).
- `app/core/config.py:Settings` — toutes les variables, `SecretStr` pour les secrets, `model_validator` qui refuse un secret JWT faible en production.
- `tests/test_devops.py`
  - `test_dockerfile_is_multistage_non_root_and_secret_free()` : vérifie multi-étapes, `USER 10001:10001`, absence de `.env`, copies attendues, `.dockerignore`.
  - `test_compose_declares_stateful_services_and_startup_chain()` : cinq services, images, healthchecks, chaîne de démarrage, variables.
- `Makefile` — commandes de développement local (`make dev`, `make worker`, `make migrate`, `make seed`, `make ingest`, `make ingest-async`).

## Ce qui se passe si on l'enlève

- **Sans multi-étapes** : l'image embarque compilateurs, caches pip et outils de build, gonflant la taille et la surface d'attaque.
- **Sans `.dockerignore`** : un `COPY . .` enverrait `.env.dev` et `.venv` dans l'image, fuitant des secrets et des dépendances locales.
- **Sans utilisateur non root** : un processus compromis tournerait en root dans le conteneur, contraire aux exigences de production.
- **Sans `migrate` séparé et conditions `depends_on`** : l'API démarrerait avant que le schéma et le corpus soient prêts, ou deux instances lanceraient les migrations en même temps. Le service `migrate` s'exécute une fois et doit réussir avant `app`/`worker`.
- **Sans volume partagé du modèle** : chaque conteneur téléchargerait le modèle ONNX (réseau, temps, duplication) au lieu de le partager.
- **Sans healthchecks** : Compose lancerait l'API avant PostgreSQL ou Redis prêts, donnant des erreurs de connexion au démarrage.

## Deux exercices pratiques

> Les exercices Docker nécessitent une machine avec Docker ; cet environnement n'en a pas. La solution indique aussi la vérification statique de remplacement.

### Exercice 1 — Construire l'image et vérifier qu'elle ne contient pas de secret

- **Modifier** : rien.
- **Lancer** : sur une machine avec Docker :
  ```bash
  docker build -t guichet-ia:local .
  docker run --rm guichet-ia:local id
  docker run --rm guichet-ia:local sh -c 'ls -la /app | head -30'
  ```
  Sans Docker dans l'environnement : `.venv/bin/pytest tests/test_devops.py -q`.
- **Observer** : l'utilisateur est `uid=10001 gid=10001` ; `/app` contient `app`, `corpus`, `seed`, `alembic.ini`, `.cache/fastembed` mais aucun `.env*` ; la taille de l'image reste raisonnable (slim + venv). Le test statique vérifie les mêmes garanties.

### Exercice 2 — Modifier la configuration de déploiement Compose

- **Modifier** : dans `docker-compose.yml`, sous `app.environment`, ajoutez `LOG_LEVEL: "DEBUG"` ; changez éventuellement `APP_PORT` à `8080`.
- **Lancer** : `APP_PORT=8080 docker compose config` (ou lecture YAML/`pytest tests/test_devops.py -q` si Docker absent).
- **Observer** : la configuration fusionnée affiche `LOG_LEVEL: DEBUG` pour `app` et le port `8080:8000` ; attention, l'ancre `x-app-common` s'applique aussi à `migrate`/`worker` si l'ajout est dans l'ancre. Vérifiez que vous n'avez pas ajouté de secret en clair dans le YAML versionné.

## Solutions

### Solution 1

Le `Dockerfile` construit le venv dans `/opt/venv` puis copie ce venv dans l'étage slim final ; seuls `alembic.ini`, `app/`, `corpus/`, `seed/` sont ajoutés avec `--chown=app:app`. `USER 10001:10001` force l'exécution non root. `.dockerignore` exclut `.env` et `.env.*`, `.git`, `.venv`, `.cache`, `tests`, `docs`, `deploy`, etc., donc même un `COPY . .` ne les enverrait pas. `docker run --rm ... id` doit afficher `uid=10001(app)` (ou `uid=10001 gid=10001`). En l'absence de Docker, `test_dockerfile_is_multistage_non_root_and_secret_free` vérifie statiquement ces invariants : deux `FROM python:3.12-slim`, `USER 10001:10001`, absence de `COPY .env`, présence de `.env`/`.env.*` dans `.dockerignore`.

### Solution 2

`docker compose config` résout les ancres et variables. Ajouté dans l'ancre `x-app-common`, `LOG_LEVEL` s'applique à `migrate`, `app` et `worker` ; si vous ne voulez que l'API, ajoutez-le sous `services.app.environment`. `APP_PORT=8080` est interpolé dans `ports: - "${APP_PORT:-8000}:8000"` (seul le port hôte change, le conteneur écoute toujours 8000). Sans Docker, relisez le YAML ou exécutez `python -c "import yaml; ..."` ; les tests `test_compose_declares_stateful_services_and_startup_chain` contrôlent les services, images, healthchecks et conditions `depends_on`, pas les valeurs ajoutées librement. Ne commitez jamais de vrai secret dans `docker-compose.yml` : il ne doit venir que de `.env` local ou du gestionnaire de secrets.

## 8 questions d'entretien

1. **Q : Pourquoi une image multi-étapes ?**
   **R :** Pour séparer l'outillage de build (compilateurs, pip, caches) de l'exécution. L'image finale ne contient que le venv et les fichiers nécessaires, ce qui réduit taille, surface d'attaque et temps de démarrage.
2. **Q : Pourquoi `.dockerignore` est-il critique même si le Dockerfile copie fichier par fichier ?**
   **R :** Il réduit le contexte envoyé au daemon et empêche toute fuite accidentelle si quelqu'un ajoute un `COPY . .` plus tard. Ici il exclut `.env*`, `.git`, `.venv`, `.cache`, les tests et la doc. C'est une défense en profondeur.
3. **Q : Pourquoi l'image ne contient-elle pas les clés LLM ?**
   **R :** Les secrets doivent être injectés au runtime par l'environnement ou un gestionnaire de secrets (Kubernetes Secret). Une image est un artefact partagé (registre, cache CI) : une clé incorporée fuite. `LLM_API_KEY` vide déclenche le mode démo, ce qui permet à l'image de tourner sans clé.
4. **Q : Pourquoi le service `migrate` s'arrête-t-il après l'ingestion ?**
   **R :** C'est un job one-shot : `alembic upgrade head`, seed, ingérez le corpus, puis sortie. `app` et `worker` attendent `condition: service_completed_successfully` pour ne pas démarrer sur un schéma incomplet. En Kubernetes, c'est le Job `migrate-job.yaml` ou le hook Helm pre-install/pre-upgrade.
5. **Q : Pourquoi `EMBEDDING_LOCAL_FILES_ONLY=false` pour `migrate` et `true` pour `app`/`worker` ?**
   **R :** Le job d'initialisation peut télécharger le modèle dans le volume partagé ; ensuite l'API et le worker doivent lire le cache sans réseau (démarrage rapide, pas de dépendance externe, cohérence entre pods). En production, le PVC est pré-rempli.
6. **Q : Pourquoi un seul processus `uvicorn` par conteneur ?**
   **R :** Le scaling se fait par réplicas (pods/containers), pas par workers dans un même conteneur. Un seul event loop par conteneur simplifie les métriques, la mémoire (modèle ONNX chargé une fois par processus) et le cycle de vie Kubernetes (un PID principal à signaler). `--workers 1` est explicite.
7. **Q : Pourquoi `init: true`, `cap_drop: ALL` et `no-new-privileges` dans Compose ?**
   **R :** `init: true` fournit un petit PID 1 qui récolte les zombies et propage les signaux ; `cap_drop: ALL` retire toutes les capacités Linux ; `no-new-privileges` empêche l'élévation via setuid. L'image tourne déjà non root, c'est une couche de plus.
8. **Q : Docker et Compose ont-ils été réellement exécutés dans ce projet ?**
   **R :** Non, faute de Docker dans l'environnement de développement de cette étape. Ils sont vérifiés statiquement par `tests/test_devops.py` (structure, images, healthchecks, chaîne de démarrage, absence de secrets). La checklist de `BILAN-GUICHET.md` impose de les exécuter réellement avant mise en ligne.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **LLMOps** : image reproductible, configuration 12-factor, séparation des rôles API/worker/job de migration, santé et journaux : c'est le socle de déploiement d'une application IA.
- **OpenAI API** : la clé LLM reste hors image et hors dépôt ; le mode démo permet à l'image de tourner sans clé pour les tests et la démo.
- **Embeddings** : le modèle local `fastembed` est volumineux et partagé via un volume entre `migrate`, `app` et `worker` ; c'est un point d'exploitation concret que le cours embeddings ne montre pas.
- **Pinecone** : si un service externe remplaçait pgvector, il faudrait aussi gérer ses secrets et sa disponibilité ; ici PostgreSQL/Redis sont des services Compose explicites.
- **LangChain / MCP** : non concernés par l'image ; le code applicatif reste le même quel que soit le mode déployé.
