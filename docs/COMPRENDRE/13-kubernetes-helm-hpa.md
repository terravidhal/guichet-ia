# 13 — Kubernetes, Helm et HPA

> Brique : déployer l'API sans état et le worker séparé sur Kubernetes avec sondes, mises à jour sans coupure, sécurité pod, autoscaling et secrets hors ConfigMap.
> Notions DataCamp reliées : LLMOps (déploiement, scalabilité, résilience), OpenAI API (clé en Secret), embeddings (PVC du modèle), Pinecone (base externe vs service interne). LangChain/MCP : non concernés.

## L'idée en 5 lignes

1. `deploy/k8s/` fournit des manifests Kubernetes bruts (Namespace, PVC, ConfigMap, Secret d'exemple, Deployments API/worker, Service, Ingress TLS, HPA, Job de migration), applicables avec `kubectl apply -k deploy/k8s/`.
2. `deploy/helm/guichet-ia/` fournit le même ensemble sous forme de chart paramétrable : `values.yaml` pour le développement (1 réplica API, HPA/PDB/Ingress désactivés) et `values-prod.yaml` pour la production (3 réplicas API, HPA 3→20, PDB `minAvailable: 2`, anti-affinité requise, Ingress TLS).
3. Les Deployments utilisent une stratégie `RollingUpdate` avec `maxUnavailable: 0`, des sondes `startupProbe`/`livenessProbe` sur `/health/live` et `readinessProbe` sur `/health/ready`, un `preStop` de 5 s et `terminationGracePeriodSeconds` (30 s API, 60 s worker).
4. La sécurité pod est alignée `restricted` : non root (uid/gid 10001), `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]`, `seccompProfile: RuntimeDefault`, `automountServiceAccountToken: false` ; la ConfigMap ne contient aucun secret, le Secret est créé à part (External Secrets/Sealed Secrets).
5. Le modèle d'embeddings vit sur un PVC `ReadWriteMany` (`/models/fastembed`) : un `initContainer` le remplit si vide, l'API/le worker le montent en lecture seule ; le HPA ne scale que l'API sur CPU (65–70 %) et mémoire (75–80 %). Le chart et les manifests incluent une **NetworkPolicy** (ingress limité à `ingress-nginx`, au namespace `monitoring` et aux sondes du namespace) et un **ServiceMonitor** Prometheus sur `/metrics` ; l'Ingress refuse `/metrics`. Limites : le chart n'a pas été rendu avec `helm` ni installé (binaire et cluster absents) ; pas de scaling KEDA sur la file `arq`.

## Schéma

```text
Ingress (nginx, TLS, HSTS, X-Frame-Options, timeouts 65 s)
   |
   v
Service guichet-ia (ClusterIP, sessionAffinity: None, port 80 -> http 8000)
   |
   v
Deployment guichet-ia (API)  replicas: 3 en prod ; RollingUpdate maxUnavailable: 0
   |-- pod securityContext : runAsNonRoot, runAsUser 10001, seccomp RuntimeDefault
   |-- initContainer models-cache : télécharge le modèle si /models/fastembed est vide
   |-- container api : readOnlyRootFilesystem, drop ALL, /tmp emptyDir, /models RO
   |     probes : startup/liveness /health/live ; readiness /health/ready
   |     preStop: sleep 5 ; terminationGracePeriodSeconds: 30
   |-- envFrom : ConfigMap guichet-ia-config (non sensible) + Secret guichet-ia-secrets
   |-- PVC guichet-ia-models (ReadWriteMany, 2 Gi) monté sur /models
   |-- HPA autoscaling/v2 : CPU 65 % / mémoire 75 %, min 3 max 20 (prod), scale-up rapide, scale-down 300 s
   `-- PDB minAvailable: 2 (prod), anti-affinité requise entre pods API

Deployment guichet-ia-worker (séparé)  replicas: 2 en prod
   |-- commande python -m arq app.worker.WorkerSettings
   |-- mêmes ConfigMap/Secret/PVC modèle, probes exec os.kill(1, 0)
   `-- terminationGracePeriodSeconds: 60

Job guichet-ia-migrate (Helm hook pre-install/pre-upgrade, weight -5, TTL 600 s)
   `-- alembic upgrade head (+ seed si dev) (+ ingest)
```

## Où c'est dans le code

Manifests bruts (`deploy/k8s/`) :
- `namespace.yaml` — Namespace avec labels Pod Security `restricted` (`enforce`, `audit`, `warn`).
- `configmap.yaml` — configuration non sensible (APP_ENV=production, pools, timeouts, embeddings `/models/fastembed`, `EMBEDDING_LOCAL_FILES_ONLY=true`, seuils retrieval, rate limits, OTel, etc.) ; **aucune** clé (`DATABASE_URL`, `REDIS_URL`, `AUTH_JWT_SECRET`, `LLM_API_KEY`, `LLM_FALLBACK_API_KEY` absents).
- `secret.example.yaml` — modèle de Secret avec valeurs `REPLACE_ME` et `LLM_API_KEY: ""` ; à ne jamais commiter avec de vraies valeurs ; `kustomization.yaml` ne l'inclut pas dans `resources`.
- `kustomization.yaml` — liste les ressources, commentaire d'application (`kubectl apply -k deploy/k8s/`) et rappel de créer le Secret à part.
- `deployment.yaml` — Deployment API (2 réplicas en base), sécurité pod/conteneur, `initContainers: models-cache`, sondes, `preStop`, volumes `models` (PVC) et `tmp` (`emptyDir`).
- `worker-deployment.yaml` — Deployment worker séparé (1 réplica), même sécurité, commande arq, probes `exec` (`python -c "import os; os.kill(1, 0)"`).
- `service.yaml` — Service `ClusterIP`, `sessionAffinity: None` (l'API est sans état).
- `ingress.yaml` — Ingress nginx TLS, redirection HTTPS, `proxy-body-size: 1m`, timeouts 65 s, en-têtes de sécurité (nosniff, DENY, Referrer-Policy, HSTS).
- `hpa.yaml` — `autoscaling/v2`, min 2, max 10, CPU 70 %, mémoire 80 %, politiques scale-up/scale-down.
- `pvc.yaml` — PVC `guichet-ia-models` `ReadWriteMany` 2 Gi (le modèle `fastembed` est partagé par tous les pods).
- `migrate-job.yaml` — Job one-shot : `alembic upgrade head`, `python -m app.db.seed`, `python -m app.rag.ingest`, avec `EMBEDDING_LOCAL_FILES_ONLY=false` pour remplir le PVC ; `backoffLimit: 3`, `activeDeadlineSeconds: 900`, `ttlSecondsAfterFinished: 600`.
- `app/api/routes/health.py` — endpoints des sondes (`/health/live`, `/health/ready`).
- `app/core/config.py:Settings` — variables lues par l'application ; les valeurs du ConfigMap/Secret doivent correspondre aux noms attendus (`DATABASE_URL`, `REDIS_URL`, ...).

Chart Helm (`deploy/helm/guichet-ia/`) :
- `Chart.yaml`, `values.yaml` (dev : API 1 réplica 250m/512Mi→1 CPU/1536Mi, worker 1 réplica, `models.create: true` 2 Gi, `hpa.enabled: false`, `ingress.enabled: false`, `seed: "true"`, `OTEL_ENABLED: "false"`, `AUTH_COOKIE_SECURE: "false"`), `values-prod.yaml` (API 3 réplicas 500m/1Gi→2 CPU/2Gi, anti-affinité requise, worker 2 réplicas, `models.create: false` + `existingClaim`, Ingress TLS + HSTS, HPA 3→20 CPU 65 %/mémoire 75 %, PDB `minAvailable: 2`, `seed: "false"`, `OTEL_ENABLED: "true"`, `AUTH_COOKIE_SECURE: "true"`).
- `templates/deployment-api.yaml`, `deployment-worker.yaml`, `service.yaml`, `ingress.yaml`, `hpa.yaml`, `pdb.yaml`, `configmap.yaml`, `namespace.yaml`, `pvc.yaml`, `migrate-job.yaml`, `_helpers.tpl`, `NOTES.txt`.
- `templates/migrate-job.yaml` — hooks `pre-install,pre-upgrade`, poids `-5`, `hook-delete-policy: before-hook-creation`, seed conditionnel, PVC du modèle.
- `templates/configmap.yaml` — rend `.Values.config` ; le Secret n'est jamais rendu par le chart (`secret.existingSecret`).
- Tests : `tests/test_helm.py` — `test_chart_metadata_and_templates_exist`, `test_dev_and_prod_values_are_consistent_and_secret_free`, `test_templates_have_probes_security_scaling_and_hooks` ; `tests/test_devops.py` — `test_kubernetes_manifests_have_probes_scaling_and_security`.

## Ce qui se passe si on l'enlève

- **Sans Service `sessionAffinity: None` et sans API sans état** : on serait tenté de coller les sessions à un pod, ce qui casse dès qu'un pod redémarre et empêche le rolling update.
- **Sans readinessProbe** : le Service enverrait du trafic à un pod dont le modèle n'est pas chargé ou dont le schéma Alembic n'est pas à jour, produisant des `500`/`503` pendant le déploiement.
- **Sans `maxUnavailable: 0` + PDB + anti-affinité** : une mise à jour ou une panne de nœud pourrait retirer plusieurs pods API simultanément et couper le service.
- **Sans Job de migration avant déploiement** : le nouveau code pourrait tourner sur un ancien schéma, ou plusieurs réplicas lanceraient les migrations en parallèle.
- **Sans ConfigMap/Secret séparés** : des secrets seraient versionnés dans le chart ou l'image ; ou au contraire des réglages non sensibles seraient cachés dans des Secrets difficiles à auditer.
- **Sans PVC `ReadWriteMany`** : chaque pod téléchargerait le modèle ONNX à son démarrage (lent, réseau, doublons) ou échouerait si le disque est en lecture seule.
- **Sans HPA** : la capacité resterait fixe ; avec les mesures du projet (~14 req/s par pod), 200 utilisateurs demanderaient ~10–12 réplicas, d'où une plage 3–20 en production.

## Deux exercices pratiques

### Exercice 1 — Valider les manifests sans cluster

- **Modifier** : rien.
- **Lancer** : `.venv/bin/pytest tests/test_devops.py tests/test_helm.py -q`. Si `kubectl`/`helm` sont installés sur votre machine : `kubectl kustomize deploy/k8s` et `helm template guichet-ia deploy/helm/guichet-ia -f deploy/helm/guichet-ia/values-prod.yaml`.
- **Observer** : les tests vérifient la présence des sondes, la sécurité non root/read-only, la ConfigMap sans secret, le Job de migration, le HPA et le PDB. Avec `helm template`, vous devez voir 3 réplicas API, le HPA min 3 max 20, le PDB `minAvailable: 2`, l'Ingress TLS et aucun secret en clair.

### Exercice 2 — Ajuster la production Helm

- **Modifier** : dans `deploy/helm/guichet-ia/values-prod.yaml`, passez `api.replicas` à `4` et `hpa.minReplicas` à `4`. (Optionnel : `worker.replicas: 3`.)
- **Lancer** : `.venv/bin/pytest tests/test_helm.py -q` et, si disponible, `helm template guichet-ia deploy/helm/guichet-ia -f deploy/helm/guichet-ia/values-prod.yaml`.
- **Observer** : le Deployment API rend `replicas: 4` et le HPA `minReplicas: 4` ; les tests statiques restent verts (ils vérifient la cohérence et la sécurité, pas un nombre figé). Remarque : un `minReplicas` élevé augmente le coût et doit rester cohérent avec le PDB (`minAvailable: 2` ≤ réplicas).

## Solutions

### Solution 1

`tests/test_devops.py::test_kubernetes_manifests_have_probes_scaling_and_security` charge tous les YAML de `deploy/k8s/` et vérifie le Deployment API (au moins 2 réplicas, `RollingUpdate`, `runAsNonRoot`, probes `/health/live` et `/health/ready`, `readOnlyRootFilesystem`, sources d'env ConfigMap+Secret, initContainers), le worker (commande `app.worker.WorkerSettings`), le Service `ClusterIP` avec `sessionAffinity: None`, l'Ingress TLS, le HPA `autoscaling/v2`, la ConfigMap sans `DATABASE_URL`/`REDIS_URL`/`AUTH_JWT_SECRET`/`LLM_API_KEY`, le Secret d'exemple avec `REPLACE_ME`, et le Job de migration. `tests/test_helm.py` fait le même contrôle sur le chart et vérifie que `values.yaml`/`values-prod.yaml` sont cohérents et sans secret. `kubectl kustomize` rend les manifests combinés ; `helm template ... -f values-prod.yaml` rend les templates avec les surcharges de production.

### Solution 2

`values-prod.yaml` surcharge `values.yaml`. Le template `deployment-api.yaml` écrit `replicas: {{ .Values.api.replicas }}` et `hpa.yaml` écrit `minReplicas: {{ .Values.hpa.minReplicas }}`. En passant les deux à 4, le rendu Helm montre 4 pods API au minimum et un HPA qui ne descend pas sous 4 (garder `hpa.minReplicas <= api.replicas` est une cohérence d'exploitation que le test statique ne vérifie pas explicitement). `tests/test_helm.py` vérifie que `prod.api.replicas > dev.api.replicas`, que le HPA prod est activé avec `maxReplicas >= 10`, l'Ingress et le PDB activés, l'anti-affinité requise, `APP_ENV=production`, `seed=false` et l'absence de secrets. En production réelle, vérifiez aussi que les nœuds peuvent héberger 4 pods avec `requests.cpu=500m` et `requests.memory=1Gi` chacun.

## 8 questions d'entretien

1. **Q : Pourquoi `sessionAffinity: None` sur le Service ?**
   **R :** Parce que l'API est sans état : tout état partagé est dans PostgreSQL ou Redis. N'importe quel pod peut traiter n'importe quelle requête, ce qui permet le round-robin, le rolling update et l'autoscaling sans perdre de session.
2. **Q : Différence entre Deployment API et Deployment worker ?**
   **R :** L'API sert le trafic HTTP (port 8000, Service/Ingress, HPA), le worker consomme la file arq Redis sans port HTTP, a des ressources et une grâce d'arrêt différentes (60 s) pour finir un job. Ils partagent l'image, la configuration et les secrets mais scalent séparément.
3. **Q : Pourquoi un Job de migration plutôt que `alembic upgrade` dans le conteneur API ?**
   **R :** Plusieurs réplicas API lanceraient les migrations en parallèle (courses, verrous). Un Job unique (ou hook Helm pre-upgrade) s'exécute avant la mise à jour des Deployments ; l'API ne démarre qu'après, et la readiness vérifie en plus que la révision Alembic attendue est appliquée.
4. **Q : Pourquoi `readOnlyRootFilesystem: true` et où écrire alors ?**
   **R :** Pour réduire la surface d'attaque : un processus compromis ne peut pas modifier les binaires ni déposer de fichiers. Les seuls chemins inscriptibles sont des volumes montés explicitement : `/tmp` (`emptyDir`), éventuellement `/app/.cache` en dev. Le modèle est monté en lecture seule sur `/models`.
5. **Q : Comment le modèle d'embeddings est-il distribué aux pods ?**
   **R :** Via un PVC `ReadWriteMany` monté sur `/models` : en Helm/K8s, un `initContainer` `models-cache` télécharge le modèle dans `/models/fastembed` s'il est vide (ou le Job de migration avec `EMBEDDING_LOCAL_FILES_ONLY=false`), puis l'API et le worker le lisent avec `EMBEDDING_LOCAL_FILES_ONLY=true` et `EMBEDDING_CACHE_DIR=/models/fastembed`. Le PVC doit réellement supporter `ReadWriteMany` (NFS/CephFS/EFS) ou être pré-rempli.
6. **Q : Que fait le HPA et sur quelles métriques ?**
   **R :** `autoscaling/v2` ajuste le nombre de réplicas API entre `minReplicas` et `maxReplicas` selon l'utilisation CPU et mémoire moyenne par rapport aux requests (`target` 65–75 % en prod). Il ne scale pas le worker dans le chart actuel ; un scaling sur longueur de file arq (KEDA) est décrit dans `docs/ECHELLE.md` mais pas encore câblé.
7. **Q : Pourquoi un PDB et une anti-affinité ?**
   **R :** Le PDB (`minAvailable: 2`) empêche les évictions volontaires (drain de nœud, mise à jour) de retirer trop de pods à la fois. L'anti-affinité requise en prod évite que tous les pods API se retrouvent sur le même nœud, ce qui les ferait tomber ensemble.
8. **Q : Où sont les secrets dans ce déploiement ?**
   **R :** Dans un Kubernetes Secret `guichet-ia-secrets` créé hors chart (External Secrets/Sealed Secrets), injecté par `envFrom.secretRef` dans les Deployments et le Job. La ConfigMap ne contient que du non-sensible ; `deploy/k8s/secret.example.yaml` ne contient que des `REPLACE_ME`. La NetworkPolicy restreint les sources d'ingress (Ingress public et namespace `monitoring`), l'Ingress bloque `/metrics` et le ServiceMonitor scrape `/metrics` avec le jeton `METRICS_TOKEN`.

## Lien avec le parcours DataCamp Associate AI Engineer for Developers

- **LLMOps** : déploiement, rolling update, sondes, autoscaling, séparation API/worker/job, configuration et secrets : c'est le déploiement d'un service IA en production.
- **Embeddings** : le modèle local impose un PVC partagé et un initContainer ; un changement de modèle devient une opération de déploiement (Job de réindexation, volume, cache).
- **OpenAI API** : `LLM_API_KEY`/`LLM_FALLBACK_API_KEY` sont dans le Secret, pas dans le ConfigMap ; `LLM_BASE_URL`/`LLM_MODEL` sont dans la ConfigMap.
- **Pinecone** : dans le cours, la base vectorielle est un SaaS externe ; ici PostgreSQL/pgvector est un service à provisionner (managé en production, avec réplicas et PgBouncer selon `docs/ECHELLE.md`).
- **LangChain / MCP** : non concernés par Kubernetes ; le code applicatif reste identique dans l'image.
