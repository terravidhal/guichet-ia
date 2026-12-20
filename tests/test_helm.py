"""Static checks for the Helm chart (dev and prod values)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CHART_DIR = PROJECT_ROOT / "deploy" / "helm" / "guichet-ia"


def _load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), path
    return cast(dict[str, Any], data)


def test_chart_metadata_and_templates_exist() -> None:
    chart = _load_yaml(CHART_DIR / "Chart.yaml")
    assert chart["apiVersion"] == "v2"
    assert chart["name"] == "guichet-ia"
    assert str(chart["version"]) == "0.2.0"
    expected = {
        "_helpers.tpl",
        "NOTES.txt",
        "configmap.yaml",
        "deployment-api.yaml",
        "deployment-worker.yaml",
        "hpa.yaml",
        "ingress.yaml",
        "migrate-job.yaml",
        "namespace.yaml",
        "pdb.yaml",
        "pvc.yaml",
        "service.yaml",
        "networkpolicy.yaml",
        "servicemonitor.yaml",
    }
    assert expected == {path.name for path in (CHART_DIR / "templates").iterdir()}


def test_dev_and_prod_values_are_consistent_and_secret_free() -> None:
    dev = _load_yaml(CHART_DIR / "values.yaml")
    prod = _load_yaml(CHART_DIR / "values-prod.yaml")
    assert prod["api"]["replicas"] > dev["api"]["replicas"]
    assert prod["hpa"]["enabled"] is True
    assert prod["hpa"]["maxReplicas"] >= 10
    assert prod["ingress"]["enabled"] is True
    assert prod["podDisruptionBudget"]["enabled"] is True
    assert prod["api"]["podAntiAffinity"] == "required"
    assert prod["config"]["APP_ENV"] == "production"
    assert prod["migrate"]["seed"] == "false"
    assert dev["ingress"]["enabled"] is False
    assert dev["migrate"]["seed"] == "true"
    assert dev["networkPolicy"]["enabled"] is True
    assert "ingress-nginx" in dev["networkPolicy"]["ingressNamespaces"]
    assert "monitoring" in dev["networkPolicy"]["monitoringNamespaces"]
    assert dev["serviceMonitor"]["enabled"] is False
    assert prod["networkPolicy"]["enabled"] is True
    assert prod["serviceMonitor"]["enabled"] is True
    assert config_value(dev, "PUBLIC_DEMO") == "true"
    for values in (dev, prod):
        config = cast(dict[str, Any], values["config"])
        assert config["EMBEDDING_LOCAL_FILES_ONLY"] == "true"
        assert not {
            "DATABASE_URL",
            "REDIS_URL",
            "AUTH_JWT_SECRET",
            "LLM_API_KEY",
            "LLM_FALLBACK_API_KEY",
        } & set(config)
        assert values["secret"]["existingSecret"] == "guichet-ia-secrets"
        assert "REPLACE_ME" not in str(values)


def config_value(values: dict[str, Any], key: str) -> str:
    config = values.get("config")
    assert isinstance(config, dict)
    return str(cast(dict[str, Any], config)[key])


def test_templates_have_probes_security_scaling_and_hooks() -> None:
    templates = {
        path.name: path.read_text(encoding="utf-8")
        for path in (CHART_DIR / "templates").iterdir()
    }
    for name, content in templates.items():
        assert content.count("{{") == content.count("}}"), name
        assert "LLM_API_KEY:" not in content
        assert "DATABASE_URL:" not in content

    api = templates["deployment-api.yaml"]
    assert "readinessProbe:" in api and "/health/ready" in api
    assert "livenessProbe:" in api and "/health/live" in api
    assert "startupProbe:" in api
    helpers = templates["_helpers.tpl"]
    assert "readOnlyRootFilesystem: true" in helpers
    assert "runAsNonRoot: true" in helpers
    assert "containerSecurityContext" in api
    assert "secretRef:" in api and "configMapRef:" in api
    assert "persistentVolumeClaim:" in api
    assert "initContainers:" in api

    worker = templates["deployment-worker.yaml"]
    assert "app.worker.WorkerSettings" in worker
    assert "readinessProbe:" in worker

    service = templates["service.yaml"]
    assert "sessionAffinity: None" in service
    assert _load_yaml(CHART_DIR / "values.yaml")["service"]["type"] == "ClusterIP"

    ingress = templates["ingress.yaml"]
    assert "tls:" in ingress and "X-Frame-Options" not in ingress
    assert "X-Frame-Options" in (
        CHART_DIR / "values-prod.yaml"
    ).read_text(encoding="utf-8")

    hpa = templates["hpa.yaml"]
    assert "autoscaling/v2" in hpa
    assert "averageUtilization" in hpa

    network_policy = templates["networkpolicy.yaml"]
    assert "kind: NetworkPolicy" in network_policy
    assert ".Values.networkPolicy.ingressNamespaces" in network_policy
    assert ".Values.networkPolicy.monitoringNamespaces" in network_policy
    assert "policyTypes:" in network_policy

    service_monitor = templates["servicemonitor.yaml"]
    assert "kind: ServiceMonitor" in service_monitor
    assert "path: /metrics" in service_monitor
    assert "key: METRICS_TOKEN" in service_monitor
    assert ".Values.serviceMonitor.enabled" in service_monitor

    migrate = templates["migrate-job.yaml"]
    assert "pre-install,pre-upgrade" in migrate
    assert "alembic upgrade head" in migrate
    assert "app.rag.ingest" in migrate
    assert "app.db.seed" in migrate
