"""Static checks for DevOps deliverables (Docker, Compose, Kubernetes, CI)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEPLOY_DIR = PROJECT_ROOT / "deploy" / "k8s"


def _load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), path
    return cast(dict[str, Any], data)


def _as_dict(value: object) -> dict[str, Any]:
    assert isinstance(value, dict), value
    return cast(dict[str, Any], value)


def _as_list(value: object) -> list[Any]:
    assert isinstance(value, list), value
    return value


def _k8s_resources() -> list[dict[str, Any]]:
    resources: list[dict[str, Any]] = []
    for path in sorted(DEPLOY_DIR.glob("*.yaml")):
        if path.name == "kustomization.yaml":
            continue
        resources.append(_load_yaml(path))
    return resources


def _find(resources: list[dict[str, Any]], kind: str, name: str) -> dict[str, Any]:
    for resource in resources:
        metadata = _as_dict(resource.get("metadata"))
        if resource.get("kind") == kind and metadata.get("name") == name:
            return resource
    raise AssertionError(f"Missing {kind}/{name}")


def test_dockerfile_is_multistage_non_root_and_secret_free() -> None:
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "AS builder" in dockerfile
    assert "AS runtime" in dockerfile
    assert dockerfile.count("FROM python:3.12-slim") == 2
    assert "USER 10001:10001" in dockerfile
    assert "COPY --from=builder /opt/venv /opt/venv" in dockerfile
    assert "COPY .env" not in dockerfile
    for artifact in ("alembic.ini", "corpus", "seed"):
        assert f"COPY --chown=app:app {artifact}" in dockerfile

    ignore_lines = {
        line.strip()
        for line in (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    }
    assert {".env", ".env.*", ".git", ".venv"} <= ignore_lines
    assert "alembic.ini" not in ignore_lines


def test_compose_declares_stateful_services_and_startup_chain() -> None:
    compose = _load_yaml(PROJECT_ROOT / "docker-compose.yml")
    services = _as_dict(compose["services"])
    assert set(services) == {"postgres", "redis", "migrate", "app", "worker"}

    postgres = _as_dict(services["postgres"])
    assert "pgvector/pgvector:pg16" in str(postgres["image"])
    assert "pg_isready" in " ".join(_as_list(_as_dict(postgres["healthcheck"])["test"]))

    migrate = _as_dict(services["migrate"])
    command = "\n".join(str(part) for part in _as_list(migrate["command"]))
    assert "alembic upgrade head" in command
    assert "python -m app.db.seed" in command
    assert "python -m app.rag.ingest" in command
    migrate_env = _as_dict(migrate["environment"])
    assert migrate_env["EMBEDDING_LOCAL_FILES_ONLY"] == "false"
    assert "@postgres:5432/" in str(migrate_env["DATABASE_URL"])
    assert str(migrate_env["REDIS_URL"]).endswith("redis:6379/0")

    app = _as_dict(services["app"])
    app_depends = _as_dict(app["depends_on"])
    assert _as_dict(app_depends["migrate"])["condition"] == "service_completed_successfully"
    assert _as_dict(app_depends["postgres"])["condition"] == "service_healthy"
    assert _as_dict(app_depends["redis"])["condition"] == "service_healthy"
    assert _as_dict(app["environment"])["EMBEDDING_LOCAL_FILES_ONLY"] == "true"
    healthcheck = " ".join(str(part) for part in _as_list(_as_dict(app["healthcheck"])["test"]))
    assert "/health/live" in healthcheck
    assert _as_list(app["ports"])

    worker = _as_dict(services["worker"])
    worker_command = " ".join(str(part) for part in _as_list(worker["command"]))
    assert "app.worker.WorkerSettings" in worker_command
    worker_depends = _as_dict(worker["depends_on"])
    assert (
        _as_dict(worker_depends["migrate"])["condition"]
        == "service_completed_successfully"
    )


def test_kubernetes_manifests_have_probes_scaling_and_security() -> None:
    resources = _k8s_resources()
    kinds = {str(resource.get("kind")) for resource in resources}
    assert {
        "Namespace",
        "PersistentVolumeClaim",
        "ConfigMap",
        "Secret",
        "Deployment",
        "Service",
        "Ingress",
        "HorizontalPodAutoscaler",
        "Job",
        "NetworkPolicy",
        "ServiceMonitor",
    } <= kinds

    api = _find(resources, "Deployment", "guichet-ia")
    spec = _as_dict(api["spec"])
    assert int(spec["replicas"]) >= 2
    assert _as_dict(spec["strategy"])["type"] == "RollingUpdate"
    pod_spec = _as_dict(_as_dict(spec["template"])["spec"])
    pod_security = _as_dict(pod_spec["securityContext"])
    assert pod_security["runAsNonRoot"] is True
    container = _as_dict(_as_list(pod_spec["containers"])[0])
    assert container["livenessProbe"]["httpGet"]["path"] == "/health/live"
    assert container["readinessProbe"]["httpGet"]["path"] == "/health/ready"
    assert container["startupProbe"]["httpGet"]["path"] == "/health/live"
    assert _as_dict(container["securityContext"])["readOnlyRootFilesystem"] is True
    env_sources = _as_list(container["envFrom"])
    assert any("configMapRef" in _as_dict(item) for item in env_sources)
    assert any("secretRef" in _as_dict(item) for item in env_sources)
    assert pod_spec["initContainers"]

    worker = _find(resources, "Deployment", "guichet-ia-worker")
    worker_pod = _as_dict(_as_dict(_as_dict(worker["spec"])["template"])["spec"])
    worker_container = _as_dict(_as_list(worker_pod["containers"])[0])
    worker_cmd = " ".join(str(part) for part in _as_list(worker_container["command"]))
    assert "app.worker.WorkerSettings" in worker_cmd

    service = _find(resources, "Service", "guichet-ia")
    assert _as_dict(service["spec"])["type"] == "ClusterIP"
    assert _as_dict(service["spec"])["sessionAffinity"] == "None"

    network_policy = _find(resources, "NetworkPolicy", "guichet-ia")
    policy_spec = _as_dict(network_policy["spec"])
    assert "Ingress" in _as_list(policy_spec["policyTypes"])
    assert "Egress" in _as_list(policy_spec["policyTypes"])
    policy_ingress = _as_dict(_as_list(policy_spec["ingress"])[0])
    policy_sources = [_as_dict(item) for item in _as_list(policy_ingress["from"])]
    namespaces = {
        str(_as_dict(_as_dict(item["namespaceSelector"])["matchLabels"])[
            "kubernetes.io/metadata.name"
        ])
        for item in policy_sources
        if "namespaceSelector" in item
    }
    assert {"ingress-nginx", "monitoring"} <= namespaces

    service_monitor = _find(resources, "ServiceMonitor", "guichet-ia")
    assert service_monitor["apiVersion"] == "monitoring.coreos.com/v1"
    monitor_spec = _as_dict(service_monitor["spec"])
    monitor_endpoint = _as_dict(_as_list(monitor_spec["endpoints"])[0])
    assert monitor_endpoint["path"] == "/metrics"
    credentials = _as_dict(_as_dict(monitor_endpoint["authorization"])["credentials"])
    assert credentials["name"] == "guichet-ia-secrets"
    assert credentials["key"] == "METRICS_TOKEN"

    ingress = _find(resources, "Ingress", "guichet-ia")
    ingress_annotations = _as_dict(ingress["metadata"]["annotations"])
    assert "location = /metrics" in str(
        ingress_annotations["nginx.ingress.kubernetes.io/server-snippet"]
    )
    ingress_spec = _as_dict(ingress["spec"])
    assert _as_list(ingress_spec["tls"])
    rule = _as_dict(_as_list(ingress_spec["rules"])[0])
    first_path = _as_dict(_as_list(_as_dict(rule["http"])["paths"])[0])
    backend_service = _as_dict(_as_dict(first_path["backend"])["service"])
    assert backend_service["name"] == "guichet-ia"

    hpa = _find(resources, "HorizontalPodAutoscaler", "guichet-ia")
    assert hpa["apiVersion"] == "autoscaling/v2"
    hpa_spec = _as_dict(hpa["spec"])
    assert int(hpa_spec["maxReplicas"]) > int(hpa_spec["minReplicas"]) >= 2

    config = _find(resources, "ConfigMap", "guichet-ia-config")
    config_data = _as_dict(config["data"])
    assert config_data["APP_ENV"] == "production"
    assert config_data["EMBEDDING_LOCAL_FILES_ONLY"] == "true"
    assert not {
        "DATABASE_URL",
        "REDIS_URL",
        "AUTH_JWT_SECRET",
        "LLM_API_KEY",
        "LLM_FALLBACK_API_KEY",
    } & set(config_data)

    secret = _find(resources, "Secret", "guichet-ia-secrets")
    secret_data = _as_dict(secret["stringData"])
    assert "REPLACE_ME" in str(secret_data["DATABASE_URL"])
    assert "REPLACE_ME" in str(secret_data["AUTH_JWT_SECRET"])
    assert secret_data["LLM_API_KEY"] == ""

    job = _find(resources, "Job", "guichet-ia-migrate")
    job_spec = _as_dict(job["spec"])
    job_pod = _as_dict(_as_dict(job_spec["template"])["spec"])
    job_container = _as_dict(_as_list(job_pod["containers"])[0])
    job_command = "\n".join(str(part) for part in _as_list(job_container["args"]))
    assert "alembic upgrade head" in job_command
    assert "python -m app.db.seed" in job_command
    assert "python -m app.rag.ingest" in job_command

    kustomization = _load_yaml(DEPLOY_DIR / "kustomization.yaml")
    kustomize_resources = _as_list(kustomization["resources"])
    assert "secret.example.yaml" not in kustomize_resources
    assert {"networkpolicy.yaml", "servicemonitor.yaml"} <= set(kustomize_resources)


def test_github_workflow_runs_quality_services_and_image_build() -> None:
    workflow = _load_yaml(PROJECT_ROOT / ".github" / "workflows" / "ci.yml")
    jobs = _as_dict(workflow["jobs"])
    quality = _as_dict(jobs["quality"])
    services = _as_dict(quality["services"])
    assert "pgvector/pgvector" in str(_as_dict(services["postgres"])["image"])
    assert "redis" in str(_as_dict(services["redis"])["image"])

    env = _as_dict(quality["env"])
    assert str(env["DATABASE_URL"]).startswith("postgresql+asyncpg://")
    assert str(env["REDIS_URL"]).startswith("redis://")
    assert env["LLM_API_KEY"] == ""
    assert env["EMBEDDING_LOCAL_FILES_ONLY"] == "true"

    steps = [_as_dict(step) for step in _as_list(quality["steps"])]
    commands = "\n".join(str(step.get("run", "")) for step in steps)
    assert "ruff check app tests evals" in commands
    assert "mypy app tests evals" in commands
    assert "pytest" in commands
    assert "evals.run_eval" in commands
    assert any(str(step.get("uses", "")).startswith("actions/cache") for step in steps)

    docker_job = _as_dict(jobs["docker-image"])
    docker_steps = [_as_dict(step) for step in _as_list(docker_job["steps"])]
    build_step = next(
        step
        for step in docker_steps
        if str(step.get("uses", "")).startswith("docker/build-push-action")
    )
    build_with = _as_dict(build_step["with"])
    assert build_with["push"] is False
    assert docker_job["needs"] == "quality"
