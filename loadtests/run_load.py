"""Reproducible local load test for Guichet IA.

Starts a dedicated PostgreSQL load-test database (migrated, seeded and
ingested), a clean Redis logical database, two uvicorn API instances and one
arq worker, warms them up, then runs Locust in headless mode while sampling
CPU, RSS, PostgreSQL and Redis metrics every second.

The dev ``.env.dev`` settings are read by the application itself; secrets are
never printed. All child processes are stopped in ``finally`` and the total RSS
of the benchmark processes is capped below 4 GiB.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import psutil
import psycopg
import redis as sync_redis

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import Settings, get_settings  # noqa: E402

RESULTS_DIR = PROJECT_ROOT / "loadtests" / "results"
LOAD_DB_NAME = "guichet_ia_loadtest"
REDIS_DB = 14
API_PORTS = (8011, 8012)
MAX_TOTAL_RSS_MB = 3800.0


def _with_database(url: str, database: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(parts._replace(path=f"/{database}"))


def _with_redis_db(url: str, database: int) -> str:
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(parts._replace(path=f"/{database}"))


def _asyncpg_dsn(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    scheme = "postgresql" if parts.scheme.startswith("postgresql") else parts.scheme
    return urllib.parse.urlunsplit(parts._replace(scheme=scheme))


def _recreate_database(base_psycopg_url: str, name: str) -> None:
    async def _run() -> None:
        connection = await asyncpg.connect(_asyncpg_dsn(base_psycopg_url))
        try:
            await connection.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
            await connection.execute(f'CREATE DATABASE "{name}"')
        finally:
            await connection.close()

    asyncio.run(_run())


def _drop_database(base_psycopg_url: str, name: str) -> None:
    async def _run() -> None:
        try:
            connection = await asyncpg.connect(_asyncpg_dsn(base_psycopg_url))
        except Exception:
            return
        try:
            await connection.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        finally:
            await connection.close()

    asyncio.run(_run())


def _seed_loadtest_employees(psycopg_url: str, base_settings: Settings, count: int) -> None:
    """Create one dedicated employee per virtual user in the ephemeral DB.

    This mirrors a real multi-employee service and avoids artificial hot rows
    (last_login_at) while keeping per-user rate-limit buckets independent.
    """
    import uuid as uuid_module

    with psycopg.connect(psycopg_url, autocommit=False) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT password_hash, agency_id FROM employees WHERE email = %s",
                (base_settings.seed_agent_email,),
            )
            row = cursor.fetchone()
            if row is None:
                raise RuntimeError("Seed employee missing before load test")
            password_hash, agency_id = row
            for index in range(count):
                employee_id = uuid_module.uuid5(
                    uuid_module.NAMESPACE_URL, f"guichet-loadtest-employee:{index}"
                )
                email = f"loadtest-{index:04d}@paridemo.test"
                cursor.execute(
                    "INSERT INTO employees "
                    "(id, email, full_name, role, agency_id, password_hash, active) "
                    "VALUES (%s, %s, %s, %s, %s, %s, true) "
                    "ON CONFLICT (email) DO NOTHING",
                    (
                        employee_id,
                        email,
                        f"Agent charge {index:04d}",
                        "agent_support",
                        agency_id,
                        password_hash,
                    ),
                )
        connection.commit()


def _run(cmd: list[str], *, env: dict[str, str], timeout: float = 300.0) -> None:
    result = subprocess.run(
        cmd,
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Command failed ({cmd[0]} ...): {result.stderr[-2000:]}"
        )


def _wait_ready(url: str, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"{url}/health/ready", timeout=2.0)
            if response.status_code == 200:
                return
            last_error = f"HTTP {response.status_code}"
        except Exception as exc:
            last_error = type(exc).__name__
        time.sleep(0.25)
    raise RuntimeError(f"API {url} not ready: {last_error}")


def _warmup(
    base_url: str, settings: Settings, *, latency_ms: int
) -> None:
    with httpx.Client(base_url=base_url, timeout=60.0) as client:
        token_response = client.post(
            "/auth/token",
            data={
                "username": settings.seed_agent_email,
                "password": settings.seed_agent_password.get_secret_value(),
            },
        )
        token_response.raise_for_status()
        headers = {
            "Authorization": f"Bearer {token_response.json()['access_token']}"
        }
        for question in (
            "Quels sont les horaires des agences le samedi ?",
            "Quel est l'âge minimum pour parier ?",
        ):
            ask = client.post("/ask", json={"question": question}, headers=headers)
            ask.raise_for_status()
        chat = client.post(
            "/chat",
            json={"message": "Quels sont les types de paris hippiques proposés ?"},
            headers=headers,
        )
        chat.raise_for_status()
    time.sleep(max(0.5, latency_ms / 1000.0))


@dataclass
class MonitorState:
    stop_event: threading.Event = field(default_factory=threading.Event)
    errors: list[str] = field(default_factory=list)
    processes: dict[str, int] = field(default_factory=dict)
    samples: list[dict[str, Any]] = field(default_factory=list)
    max_total_rss_mb: float = 0.0
    aborted_for_memory: bool = False
    thread_cpu_start: dict[str, dict[str, float]] = field(default_factory=dict)
    thread_cpu_end: dict[str, dict[str, float]] = field(default_factory=dict)


def _thread_cpu_snapshot(pids: dict[str, int]) -> dict[str, dict[str, float]]:
    snapshot: dict[str, dict[str, float]] = {}
    for name, pid in pids.items():
        by_name: dict[str, float] = {}
        try:
            process = psutil.Process(pid)
            for thread in process.threads():
                try:
                    comm = Path(f"/proc/{pid}/task/{thread.id}/comm").read_text().strip()
                except OSError:
                    comm = "unknown"
                by_name[comm] = by_name.get(comm, 0.0) + float(
                    thread.user_time + thread.system_time
                )
        except psutil.Error:
            continue
        snapshot[name] = by_name
    return snapshot


class MetricsMonitor:
    def __init__(
        self,
        *,
        psycopg_url: str,
        redis_url: str,
        state: MonitorState,
    ) -> None:
        self._psycopg_url = psycopg_url
        self._redis_url = redis_url
        self._state = state
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._pg: psycopg.Connection[Any] | None = None
        self._redis: sync_redis.Redis | None = None
        self._prev_pg: dict[str, int] | None = None
        self._prev_ts: float | None = None

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._state.stop_event.set()
        self._thread.join(timeout=10)
        if self._pg is not None:
            self._pg.close()
        if self._redis is not None:
            self._redis.close()

    def _pg_counters(self) -> dict[str, int]:
        assert self._pg is not None
        with self._pg.cursor() as cursor:
            cursor.execute(
                "SELECT xact_commit, xact_rollback, blks_hit, blks_read, "
                "tup_inserted, tup_updated, tup_returned, deadlocks "
                "FROM pg_stat_database WHERE datname = current_database()"
            )
            row = cursor.fetchone()
            counters = {
                key: int(value or 0)
                for key, value in zip(
                    (
                        "xact_commit",
                        "xact_rollback",
                        "blks_hit",
                        "blks_read",
                        "tup_inserted",
                        "tup_updated",
                        "tup_returned",
                        "deadlocks",
                    ),
                    row or (0,) * 8,
                    strict=True,
                )
            }
            cursor.execute(
                "SELECT "
                "count(*) FILTER (WHERE state = 'active'), "
                "count(*) FILTER (WHERE wait_event_type = 'Lock'), "
                "count(*) FROM pg_stat_activity "
                "WHERE datname = current_database()"
            )
            active, lock_wait, total = cursor.fetchone() or (0, 0, 0)
            cursor.execute(
                "SELECT count(*) FROM pg_locks WHERE NOT granted"
            )
            not_granted = cursor.fetchone()
            counters["active_connections"] = int(active or 0)
            counters["lock_waiting_connections"] = int(lock_wait or 0)
            counters["total_connections"] = int(total or 0)
            counters["ungranted_locks"] = int((not_granted or (0,))[0] or 0)
        return counters

    def _run(self) -> None:
        try:
            self._pg = psycopg.connect(self._psycopg_url, autocommit=True)
            self._redis = sync_redis.Redis.from_url(self._redis_url, decode_responses=True)
        except Exception as exc:
            self._state.errors.append(f"monitor_init:{type(exc).__name__}")
        psutil_procs: dict[str, psutil.Process] = {}
        for name, pid in self._state.processes.items():
            try:
                process = psutil.Process(pid)
                process.cpu_percent(None)
                psutil_procs[name] = process
            except psutil.Error:
                self._state.errors.append(f"monitor_missing_process:{name}")
        while not self._state.stop_event.is_set():
            now = time.monotonic()
            sample: dict[str, Any] = {"t": round(now, 3), "processes": {}}
            total_rss_mb = 0.0
            for name, process in psutil_procs.items():
                try:
                    rss_mb = process.memory_info().rss / 1048576
                    cpu = process.cpu_percent(None)
                    threads = process.num_threads()
                    alive = process.is_running()
                except psutil.Error:
                    rss_mb, cpu, threads, alive = 0.0, 0.0, 0, False
                if not alive and name != "locust":
                    self._state.errors.append(f"process_exited:{name}")
                total_rss_mb += rss_mb
                sample["processes"][name] = {
                    "rss_mb": round(rss_mb, 2),
                    "cpu_percent": round(cpu, 2),
                    "threads": threads,
                    "alive": alive,
                }
            self._state.max_total_rss_mb = max(
                self._state.max_total_rss_mb, total_rss_mb
            )
            sample["total_rss_mb"] = round(total_rss_mb, 2)
            sample["system_available_mb"] = round(
                psutil.virtual_memory().available / 1048576, 2
            )
            if self._pg is not None:
                try:
                    pg = self._pg_counters()
                    previous = self._prev_pg
                    elapsed = (now - self._prev_ts) if self._prev_ts is not None else 0.0
                    sample["postgres"] = pg
                    if previous is not None and elapsed > 0:
                        sample["postgres"]["xact_per_s"] = round(
                            (pg["xact_commit"] - previous["xact_commit"]) / elapsed, 2
                        )
                        sample["postgres"]["tuples_inserted_per_s"] = round(
                            (pg["tup_inserted"] - previous["tup_inserted"]) / elapsed, 2
                        )
                        hits = pg["blks_hit"] - previous["blks_hit"]
                        reads = pg["blks_read"] - previous["blks_read"]
                        sample["postgres"]["buffer_hit_ratio"] = round(
                            hits / (hits + reads), 4
                        ) if hits + reads else 1.0
                    self._prev_pg = pg
                    self._prev_ts = now
                except Exception as exc:
                    self._state.errors.append(f"pg_monitor:{type(exc).__name__}")
            if self._redis is not None:
                try:
                    info = self._redis.info()
                    sample["redis"] = {
                        "used_memory_mb": round(info.get("used_memory", 0) / 1048576, 2),
                        "connected_clients": info.get("connected_clients", 0),
                        "instantaneous_ops_per_sec": info.get(
                            "instantaneous_ops_per_sec", 0
                        ),
                        "keyspace_hits": info.get("keyspace_hits", 0),
                        "keyspace_misses": info.get("keyspace_misses", 0),
                    }
                except Exception as exc:
                    self._state.errors.append(f"redis_monitor:{type(exc).__name__}")
            self._state.samples.append(sample)
            if total_rss_mb > MAX_TOTAL_RSS_MB:
                self._state.aborted_for_memory = True
                self._state.errors.append(
                    f"memory_guard_triggered:{total_rss_mb:.1f}MB"
                )
                break
            self._state.stop_event.wait(1.0)


def _number(value: Any) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def _parse_locust_stats(
    stats_path: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    aggregate: dict[str, Any] = {}
    with stats_path.open(newline="", encoding="utf-8") as handle:
        for raw in csv.DictReader(handle):
            parsed = {
                "type": raw.get("Type", ""),
                "name": raw.get("Name", ""),
                "requests": int(_number(raw.get("Request Count"))),
                "failures": int(_number(raw.get("Failure Count"))),
                "requests_per_second": _number(raw.get("Requests/s")),
                "average_ms": _number(raw.get("Average Response Time")),
                "median_ms": _number(raw.get("Median Response Time")),
                "min_ms": _number(raw.get("Min Response Time")),
                "max_ms": _number(raw.get("Max Response Time")),
                "p50_ms": _number(raw.get("50%")),
                "p95_ms": _number(raw.get("95%")),
                "p99_ms": _number(raw.get("99%")),
                "average_content_bytes": _number(raw.get("Average Content Size")),
            }
            if parsed["name"] == "Aggregated":
                aggregate = parsed
            else:
                rows.append(parsed)
    return rows, aggregate


def _summarize_samples(samples: list[dict[str, Any]]) -> dict[str, Any]:
    if not samples:
        return {}

    def _max(path: tuple[str, ...]) -> float:
        values: list[float] = []
        for sample in samples:
            current: Any = sample
            for key in path:
                if not isinstance(current, dict):
                    current = None
                    break
                current = current.get(key)
            if isinstance(current, (int, float)):
                values.append(float(current))
        return max(values) if values else 0.0

    def _mean(path: tuple[str, ...]) -> float:
        values: list[float] = []
        for sample in samples:
            current: Any = sample
            for key in path:
                if not isinstance(current, dict):
                    current = None
                    break
                current = current.get(key)
            if isinstance(current, (int, float)):
                values.append(float(current))
        return sum(values) / len(values) if values else 0.0

    def _min(path: tuple[str, ...]) -> float:
        values: list[float] = []
        for sample in samples:
            current: Any = sample
            for key in path:
                if not isinstance(current, dict):
                    current = None
                    break
                current = current.get(key)
            if isinstance(current, (int, float)):
                values.append(float(current))
        return min(values) if values else 0.0

    process_names = sorted(
        {
            name
            for sample in samples
            for name in sample.get("processes", {})
        }
    )
    process_summary: dict[str, Any] = {}
    for name in process_names:
        process_summary[name] = {
            "rss_mb_max": round(_max(("processes", name, "rss_mb")), 1),
            "rss_mb_mean": round(_mean(("processes", name, "rss_mb")), 1),
            "cpu_percent_max": round(_max(("processes", name, "cpu_percent")), 1),
            "cpu_percent_mean": round(_mean(("processes", name, "cpu_percent")), 1),
            "threads_max": int(_max(("processes", name, "threads"))),
        }
    return {
        "samples": len(samples),
        "processes": process_summary,
        "total_rss_mb_max": round(_max(("total_rss_mb",)), 1),
        "total_rss_mb_mean": round(_mean(("total_rss_mb",)), 1),
        "system_available_mb_min": round(_min(("system_available_mb",)), 1),
        "postgres": {
            "active_connections_max": int(_max(("postgres", "active_connections"))),
            "total_connections_max": int(_max(("postgres", "total_connections"))),
            "lock_waiting_connections_max": int(
                _max(("postgres", "lock_waiting_connections"))
            ),
            "ungranted_locks_max": int(_max(("postgres", "ungranted_locks"))),
            "xact_per_s_mean": round(_mean(("postgres", "xact_per_s")), 1),
            "xact_per_s_max": round(_max(("postgres", "xact_per_s")), 1),
            "tuples_inserted_per_s_mean": round(
                _mean(("postgres", "tuples_inserted_per_s")), 1
            ),
            "buffer_hit_ratio_mean": round(
                _mean(("postgres", "buffer_hit_ratio")), 4
            ),
            "deadlocks_total": int(_max(("postgres", "deadlocks"))),
        },
        "redis": {
            "used_memory_mb_max": round(_max(("redis", "used_memory_mb")), 2),
            "connected_clients_max": int(_max(("redis", "connected_clients"))),
            "ops_per_sec_max": int(_max(("redis", "instantaneous_ops_per_sec"))),
            "ops_per_sec_mean": round(
                _mean(("redis", "instantaneous_ops_per_sec")), 1
            ),
            "keyspace_hits_total": int(_max(("redis", "keyspace_hits"))),
            "keyspace_misses_total": int(_max(("redis", "keyspace_misses"))),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="baseline")
    parser.add_argument("--users", type=int, default=50)
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--spawn-rate", type=float, default=10.0)
    parser.add_argument("--unique-rate", type=float, default=0.3)
    parser.add_argument("--demo-llm-latency-ms", type=int, default=180)
    parser.add_argument("--log-level", default="WARNING")
    parser.add_argument("--keep-temp", action="store_true")
    parser.add_argument("--extra-env", action="append", default=[])
    args = parser.parse_args()

    settings = get_settings()
    base_psycopg_url = settings.psycopg_database_url
    load_psycopg_url = _with_database(base_psycopg_url, LOAD_DB_NAME)
    load_async_url = _with_database(settings.async_database_url, LOAD_DB_NAME)
    load_redis_url = _with_redis_db(settings.redis_url, REDIS_DB)
    instances = [f"http://127.0.0.1:{port}" for port in API_PORTS]

    temp_dir = Path(tempfile.mkdtemp(prefix=f"guichet-load-{args.label}-"))
    processes: list[subprocess.Popen[bytes]] = []
    state = MonitorState()
    monitor: MetricsMonitor | None = None
    payload_extra: dict[str, Any] = {}
    started_at = datetime.now(UTC).isoformat()
    exit_code = 0
    try:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        _recreate_database(base_psycopg_url, LOAD_DB_NAME)
        redis_client = sync_redis.Redis.from_url(load_redis_url, decode_responses=True)
        redis_client.flushdb()
        redis_client.close()

        env = os.environ.copy()
        env.update(
            {
                "DATABASE_URL": load_async_url,
                "REDIS_URL": load_redis_url,
                "APP_ENV": "loadtest",
                "LOG_LEVEL": args.log_level,
                "LOG_JSON": "true",
                "PYTHONUNBUFFERED": "1",
                "EMBEDDING_LOCAL_FILES_ONLY": "true",
                "DEMO_LLM_LATENCY_MS": str(args.demo_llm_latency_ms),
                "RATE_LIMIT_REQUESTS_PER_MINUTE": "10000000",
                "RATE_LIMIT_LLM_PER_MINUTE": "10000000",
                "RATE_LIMIT_INGEST_PER_MINUTE": "10000000",
                "RATE_LIMIT_BURST": "1000000",
                "METRICS_ENABLED": "true",
            }
        )
        for item in args.extra_env:
            key, _, value = item.partition("=")
            env[key] = value
        if "RATE_LIMIT_REQUESTS_PER_MINUTE" in env:
            payload_extra["overrides"] = dict(
                item.split("=", 1) for item in args.extra_env if "=" in item
            )

        print(f"[setup] migrating, seeding and ingesting {LOAD_DB_NAME}...", flush=True)
        setup_started = time.perf_counter()
        _run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env)
        _run([sys.executable, "-m", "app.db.seed"], env=env)
        _run([sys.executable, "-m", "app.rag.ingest"], env=env)
        loadtest_employees = max(200, args.users)
        _seed_loadtest_employees(
            load_psycopg_url, settings, loadtest_employees
        )
        payload_extra["setup_seconds"] = round(time.perf_counter() - setup_started, 1)
        payload_extra["virtual_employees"] = loadtest_employees

        print("[setup] starting 2 API instances and 1 arq worker...", flush=True)
        logs: dict[str, Any] = {}
        for port in API_PORTS:
            log_path = temp_dir / f"api-{port}.log"
            log_handle = log_path.open("wb")
            logs[f"api-{port}"] = log_handle
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "app.api.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(port),
                        "--log-level",
                        "warning",
                        "--timeout-keep-alive",
                        "65",
                    ],
                    cwd=PROJECT_ROOT,
                    env=env,
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            )
        worker_log = (temp_dir / "worker.log").open("wb")
        logs["worker"] = worker_log
        processes.append(
            subprocess.Popen(
                [sys.executable, "-m", "arq", "app.worker.WorkerSettings"],
                cwd=PROJECT_ROOT,
                env=env,
                stdout=worker_log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        )
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("A child process exited during startup")

        for url in instances:
            _wait_ready(url)
        for url in instances:
            _warmup(url, settings, latency_ms=args.demo_llm_latency_ms)
        time.sleep(1.0)
        print("[setup] warm-up complete; running locust...", flush=True)

        state.processes = {
            f"api-{API_PORTS[index]}": processes[index].pid
            for index in range(len(API_PORTS))
        }
        state.processes["worker"] = processes[-1].pid

        locust_env = env.copy()
        locust_env.update(
            {
                "LOAD_INSTANCES": ",".join(instances),
                "LOAD_UNIQUE_RATE": str(args.unique_rate),
                "LOAD_USERNAME": settings.seed_agent_email,
                "LOAD_PASSWORD": settings.seed_agent_password.get_secret_value(),
                "LOAD_USER_PREFIX": "loadtest-",
                "LOAD_USER_COUNT": str(loadtest_employees),
            }
        )
        csv_prefix = temp_dir / "locust"
        locust_log = (temp_dir / "locust.log").open("wb")
        logs["locust"] = locust_log
        locust = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "locust",
                "-f",
                str(PROJECT_ROOT / "loadtests" / "locustfile.py"),
                "--headless",
                "-u",
                str(args.users),
                "-r",
                str(args.spawn_rate),
                "-t",
                f"{args.duration}s",
                "--host",
                instances[0],
                "--csv",
                str(csv_prefix),
                "--only-summary",
                "--loglevel",
                "WARNING",
            ],
            cwd=PROJECT_ROOT,
            env=locust_env,
            stdout=locust_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        processes.append(locust)
        state.processes["locust"] = locust.pid
        locust_started = time.perf_counter()
        state.thread_cpu_start = _thread_cpu_snapshot(state.processes)

        monitor = MetricsMonitor(
            psycopg_url=load_psycopg_url,
            redis_url=load_redis_url,
            state=state,
        )
        monitor.start()
        try:
            locust_rc = locust.wait(timeout=args.duration + 180)
        except subprocess.TimeoutExpired:
            locust.kill()
            locust_rc = -9
            payload_extra["locust_timeout"] = True
        elapsed = round(time.perf_counter() - locust_started, 1)
        time.sleep(1.0)
        monitor.stop()
        monitor = None
        state.thread_cpu_end = _thread_cpu_snapshot(
            {name: pid for name, pid in state.processes.items() if name != "locust"}
        )
        if state.aborted_for_memory:
            exit_code = 2
        if locust_rc != 0:
            payload_extra["locust_exit_code"] = locust_rc

        stats_path = Path(f"{csv_prefix}_stats.csv")
        failures_path = Path(f"{csv_prefix}_failures.csv")
        if not stats_path.exists():
            locust_tail = (temp_dir / "locust.log").read_text(
                encoding="utf-8", errors="replace"
            )[-2000:]
            raise RuntimeError(f"Locust did not produce stats: {locust_tail}")
        endpoint_rows, aggregate = _parse_locust_stats(stats_path)
        failure_count = 0
        if failures_path.exists():
            failure_count = max(0, sum(1 for _ in failures_path.open()) - 1)

        for handle in logs.values():
            handle.close()
        if args.keep_temp:
            payload_extra["temp_dir"] = str(temp_dir)
        summary = {
            "label": args.label,
            "started_at": started_at,
            "finished_at": datetime.now(UTC).isoformat(),
            "users": args.users,
            "duration_seconds": args.duration,
            "elapsed_seconds": elapsed,
            "spawn_rate": args.spawn_rate,
            "unique_question_rate": args.unique_rate,
            "demo_llm_latency_ms": args.demo_llm_latency_ms,
            "instances": instances,
            "worker": True,
            "locust": {
                "aggregate": aggregate,
                "endpoints": endpoint_rows,
                "failure_rows": failure_count,
                "exit_code": locust_rc,
            },
            "processes": _summarize_samples(state.samples),
            "thread_cpu_seconds": {
                name: {
                    comm: round(
                        max(
                            0.0,
                            seconds
                            - state.thread_cpu_start.get(name, {}).get(comm, 0.0),
                        ),
                        2,
                    )
                    for comm, seconds in sorted(
                        state.thread_cpu_end.get(name, {}).items(),
                        key=lambda item: -item[1],
                    )
                }
                for name in state.thread_cpu_end
            },
            "monitor_errors": sorted(set(state.errors)),
            **payload_extra,
        }
        out_path = RESULTS_DIR / f"{args.label}.json"
        out_path.write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        agg = aggregate
        print(
            "[result] "
            f"users={args.users} req={agg.get('requests', 0)} "
            f"fail={agg.get('failures', 0)} rps={agg.get('requests_per_second', 0):.1f} "
            f"p50={agg.get('p50_ms', 0):.0f}ms p95={agg.get('p95_ms', 0):.0f}ms "
            f"p99={agg.get('p99_ms', 0):.0f}ms "
            f"rss_max={summary['processes'].get('total_rss_mb_max', 0)}MB "
            f"result={out_path.relative_to(PROJECT_ROOT)}",
            flush=True,
        )
        if state.aborted_for_memory:
            print("[result] aborted by 4 GiB memory guard", flush=True)
    except Exception as exc:
        print(f"[error] {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        exit_code = 1
    finally:
        if monitor is not None:
            monitor.stop()
        for process in reversed(processes):
            if process.poll() is not None:
                continue
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except PermissionError:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    process.kill()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        _drop_database(base_psycopg_url, LOAD_DB_NAME)
        if not args.keep_temp:
            shutil.rmtree(temp_dir, ignore_errors=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
