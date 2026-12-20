"""Playwright end-to-end test: login, sourced question, approval, trace and captures.

Run with: RUN_E2E=1 .venv/bin/pytest tests/e2e -m e2e
"""

from __future__ import annotations

import asyncio
import glob
import os
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    expect,
    sync_playwright,
)

from app.core.config import Settings
from app.db.session import create_db_engine, create_session_factory
from app.rag.ingest import ingest_corpus

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        os.environ.get("RUN_E2E") != "1",
        reason="Playwright E2E requires RUN_E2E=1 and a local Chromium browser",
    ),
]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CAPTURES_DIR = PROJECT_ROOT / "docs" / "captures"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _chromium_executable() -> str | None:
    configured = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    if configured:
        return configured
    candidates = sorted(
        glob.glob(
            str(
                Path.home()
                / ".cache"
                / "ms-playwright"
                / "chromium-*"
                / "chrome-linux64"
                / "chrome"
            )
        )
    )
    return candidates[-1] if candidates else None


@pytest.fixture(scope="session")
def e2e_base_url(test_settings: Settings) -> Iterator[str]:
    async def _ensure_corpus() -> None:
        engine = create_db_engine(test_settings)
        factory = create_session_factory(engine)
        try:
            await ingest_corpus(test_settings, factory)
        finally:
            await engine.dispose()

    asyncio.run(_ensure_corpus())
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update(
        {
            "ENV_FILE": "/dev/null",
            "APP_ENV": "test",
            "DATABASE_URL": test_settings.database_url,
            "REDIS_URL": test_settings.redis_url,
            "AUTH_JWT_SECRET": test_settings.auth_jwt_secret.get_secret_value(),
            "AUTH_COOKIE_SECURE": "false",
            "LOG_LEVEL": "WARNING",
            "LOG_JSON": "true",
            "EMBEDDING_MODEL": test_settings.embedding_model,
            "EMBEDDING_CACHE_DIR": test_settings.embedding_cache_dir,
            "EMBEDDING_LOCAL_FILES_ONLY": "true",
            "RATE_LIMIT_REQUESTS_PER_MINUTE": "600",
            "RATE_LIMIT_BURST": "1000",
            "CONSOLE_ENABLED": "true",
            "OTEL_ENABLED": "false",
            "METRICS_ENABLED": "false",
            "SEED_AGENT_EMAIL": test_settings.seed_agent_email,
            "SEED_AGENT_PASSWORD": test_settings.seed_agent_password.get_secret_value(),
            "SEED_SUPERVISOR_EMAIL": test_settings.seed_supervisor_email,
            "SEED_SUPERVISOR_PASSWORD": (
                test_settings.seed_supervisor_password.get_secret_value()
            ),
            "SEED_ADMIN_EMAIL": test_settings.seed_admin_email,
            "SEED_ADMIN_PASSWORD": test_settings.seed_admin_password.get_secret_value(),
        }
    )
    log_file = tempfile.NamedTemporaryFile(
        mode="w", prefix="guichet-e2e-", suffix=".log", delete=False
    )
    process = subprocess.Popen(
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
        ],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.time() + 45
        last_error = ""
        while time.time() < deadline:
            if process.poll() is not None:
                break
            try:
                health = httpx.get(f"{base_url}/health/live", timeout=1.0)
                if health.status_code == 200:
                    break
            except httpx.HTTPError as exc:
                last_error = str(exc)
            time.sleep(0.25)
        else:
            raise RuntimeError(f"API did not start: {last_error}")
        if process.poll() is not None:
            log_file.flush()
            output = Path(log_file.name).read_text(encoding="utf-8", errors="replace")
            raise RuntimeError(f"API exited early:\n{output[-2000:]}")
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log_file.close()
        Path(log_file.name).unlink(missing_ok=True)


def _screenshot(page: Page, name: str) -> None:
    CAPTURES_DIR.mkdir(parents=True, exist_ok=True)
    page.evaluate(
        """() => {
          const root = document.documentElement;
          root.dataset.theme = "light";
          root.classList.remove("isdark");
          window.scrollTo(0, 0);
        }"""
    )
    page.add_style_tag(content=".chat-composer { position: static !important; }")
    page.screenshot(path=str(CAPTURES_DIR / name), full_page=True)


def _assert_no_horizontal_overflow(page: Page) -> None:
    overflow = page.evaluate(
        "() => document.documentElement.scrollWidth - window.innerWidth"
    )
    assert int(overflow) <= 1, f"Horizontal overflow detected: {overflow}px"

def _login(page: Page, base_url: str, email: str, password: str) -> None:
    page.goto(f"{base_url}/ui/login")
    page.get_by_label("Adresse e-mail professionnelle").fill(email)
    page.get_by_label("Mot de passe").fill(password)
    page.get_by_role("button", name="Se connecter").click()
    page.wait_for_url(f"{base_url}/ui/")


def _launch_browser(playwright: Playwright) -> Browser:
    executable = _chromium_executable()
    if executable and Path(executable).exists():
        return playwright.chromium.launch(headless=True, executable_path=executable)
    return playwright.chromium.launch(headless=True)


def test_web_console_playwright_flow_and_captures(
    e2e_base_url: str, test_settings: Settings
) -> None:
    with sync_playwright() as playwright:
        browser = _launch_browser(playwright)
        try:
            # Login page at desktop and mobile widths (anonymous context).
            anonymous_context = browser.new_context(
                viewport={"width": 1440, "height": 900}
            )
            login_page = anonymous_context.new_page()
            login_page.goto(f"{e2e_base_url}/ui/login")
            expect(
                login_page.get_by_role(
                    "heading", name="Chaque demande, le bon agent, la bonne source."
                )
            ).to_be_visible()
            expect(login_page.get_by_text("Mode démo").first).to_be_visible()
            login_page.keyboard.press("Tab")
            expect(login_page.locator(".skip-link")).to_be_focused()
            login_page.locator("h1").click()
            _screenshot(login_page, "accueil-1440-light.png")
            login_page.set_viewport_size({"width": 390, "height": 844})
            _assert_no_horizontal_overflow(login_page)
            _screenshot(login_page, "accueil-390-light.png")
            login_page.set_viewport_size({"width": 1440, "height": 900})
            login_page.goto(f"{e2e_base_url}/a-propos")
            expect(
                login_page.get_by_role("heading", name="Guichet IA en six lignes")
            ).to_be_visible()
            expect(login_page.locator(".schema-flow")).to_be_visible()
            _screenshot(login_page, "about-1440-light.png")
            login_page.set_viewport_size({"width": 390, "height": 844})
            _assert_no_horizontal_overflow(login_page)
            _screenshot(login_page, "about-390-light.png")
            anonymous_context.close()

            agent_context: BrowserContext = browser.new_context(
                viewport={"width": 1440, "height": 900}
            )
            page = agent_context.new_page()
            _login(
                page,
                e2e_base_url,
                test_settings.seed_agent_email,
                test_settings.seed_agent_password.get_secret_value(),
            )
            expect(page.get_by_role("heading", name="Tableau de bord", level=1)).to_be_visible()
            expect(page.get_by_text("Mode démo").first).to_be_visible()

            # Sourced question answered by the FAQ agent.
            page.goto(f"{e2e_base_url}/ui/chat")
            page.get_by_label("Message destiné au guichet").fill(
                "Quels sont les horaires des agences le samedi ?"
            )
            page.get_by_role("button", name="Envoyer la demande").click()
            faq_card = page.locator(".message-assistant:not(.message-pending)").last
            expect(faq_card).to_be_visible(timeout=30000)
            expect(faq_card.locator(".agent-badge")).to_have_text("Agent information")
            expect(faq_card.locator(".source-link").first).to_be_visible()
            assert faq_card.locator(".citation-link").count() >= 1
            source_href = faq_card.locator(".source-link").first.get_attribute("href")
            assert source_href and source_href.startswith("/ui/documents/")
            expect(faq_card.locator(".trace-link")).to_be_visible()
            trace_href_source = faq_card.locator(".trace-link").get_attribute("href")
            assert trace_href_source and trace_href_source.startswith("/ui/trace/")

            _screenshot(page, "chat-1440-light.png")
            page.set_viewport_size({"width": 390, "height": 844})
            _assert_no_horizontal_overflow(page)
            _screenshot(page, "chat-390-light.png")
            page.set_viewport_size({"width": 1440, "height": 900})

            # Clicking a cited source opens the corpus document at the section anchor.
            page.goto(f"{e2e_base_url}{source_href}")
            expect(page.locator("article.document-card")).to_be_visible()
            document_url = page.url
            assert "/ui/documents/" in document_url

            # Off-topic request refused by the guardrail.
            page.goto(f"{e2e_base_url}/ui/chat")
            page.get_by_label("Message destiné au guichet").fill(
                "Quelle est la capitale de l'Australie ?"
            )
            page.get_by_role("button", name="Envoyer la demande").click()
            refused_card = page.locator(".message-assistant:not(.message-pending)").last
            expect(refused_card).to_be_visible(timeout=30000)
            expect(refused_card).to_contain_text("hors périmètre")
            expect(refused_card.locator(".badge-danger")).to_be_visible()

            # Sensitive refund request creates a pending human approval.
            page.get_by_role("button", name="Nouvelle conversation").click()
            page.get_by_label("N° de ticket (optionnel)").fill("T-2026-0046")
            page.get_by_label("Message destiné au guichet").fill(
                "Le client C-000105 a présenté son ticket de 25 000 FCFA dont le cheval "
                "est non-partant. Peut-on rembourser les 25 000 FCFA ?"
            )
            page.get_by_role("button", name="Envoyer la demande").click()
            approval_card = page.locator(".message-assistant:not(.message-pending)").last
            expect(approval_card).to_be_visible(timeout=30000)
            expect(approval_card).to_contain_text("Validation humaine requise")
            expect(approval_card.locator(".badge-warning").first).to_have_text(
                "Attend un superviseur"
            )
            run_href = approval_card.locator(".trace-link").get_attribute("href")
            assert run_href and run_href.startswith("/ui/trace/")
            run_id = run_href.rsplit("/", 1)[-1]

            # Dashboard with populated categories, pending approval and guardrail refusal.
            page.goto(f"{e2e_base_url}/ui/")
            expect(page.get_by_role("heading", name="Tableau de bord", level=1)).to_be_visible()
            expect(page.get_by_role("heading", name="Demandes par catégorie")).to_be_visible()
            expect(page.get_by_text("Information documentaire").first).to_be_visible()
            expect(page.get_by_text("Paiements et gains").first).to_be_visible()
            _screenshot(page, "dashboard-1440-light.png")
            page.set_viewport_size({"width": 390, "height": 844})
            _assert_no_horizontal_overflow(page)
            _screenshot(page, "dashboard-390-light.png")
            agent_context.close()

            # Supervisor reviews the queue and approves the pending refund.
            supervisor_context = browser.new_context(
                viewport={"width": 1440, "height": 900}
            )
            supervisor_page = supervisor_context.new_page()
            _login(
                supervisor_page,
                e2e_base_url,
                test_settings.seed_supervisor_email,
                test_settings.seed_supervisor_password.get_secret_value(),
            )
            supervisor_page.goto(f"{e2e_base_url}/ui/approvals")
            expect(
                supervisor_page.get_by_role("heading", name="File des approbations")
            ).to_be_visible()
            pending_card = supervisor_page.locator(
                "article.approval-item", has_text="Remboursement de 25 000 FCFA"
            )
            expect(pending_card).to_have_count(1)
            expect(pending_card).to_contain_text("agent@paridemo.test")
            _screenshot(supervisor_page, "approvals-1440-light.png")
            supervisor_page.set_viewport_size({"width": 390, "height": 844})
            _assert_no_horizontal_overflow(supervisor_page)
            _screenshot(supervisor_page, "approvals-390-light.png")
            supervisor_page.set_viewport_size({"width": 1440, "height": 900})

            pending_card.get_by_label("Motif de la décision (optionnel)").fill(
                "Pièce justificative contrôlée"
            )
            pending_card.get_by_role("button", name="Approuver et exécuter").click()
            supervisor_page.wait_for_url(f"{e2e_base_url}/ui/trace/{run_id}**")
            expect(supervisor_page.get_by_text("Approbation enregistrée").first).to_be_visible()
            expect(
                supervisor_page.get_by_role("heading", name="Étapes du traitement")
            ).to_be_visible()
            expect(supervisor_page.locator(".duration-badge").first).to_be_visible()
            assert supervisor_page.locator(".timeline-item").count() >= 5
            expect(
                supervisor_page.get_by_text("Exécution de l'action approuvée")
            ).to_be_visible()
            trace_url = supervisor_page.url
            _screenshot(supervisor_page, "trace-1440-light.png")
            supervisor_page.set_viewport_size({"width": 390, "height": 844})
            _assert_no_horizontal_overflow(supervisor_page)
            _screenshot(supervisor_page, "trace-390-light.png")

            # Replaying the direct approval URL shows the decision and executed step.
            supervisor_page.goto(trace_url)
            expect(supervisor_page.get_by_text("Validation humaine").first).to_be_visible()
            supervisor_context.close()
        finally:
            browser.close()

    expected_captures = {
        "accueil-1440-light.png",
        "accueil-390-light.png",
        "dashboard-1440-light.png",
        "dashboard-390-light.png",
        "chat-1440-light.png",
        "chat-390-light.png",
        "approvals-1440-light.png",
        "approvals-390-light.png",
        "trace-1440-light.png",
        "trace-390-light.png",
        "about-1440-light.png",
        "about-390-light.png",
    }
    present = {path.name for path in CAPTURES_DIR.glob("*.png")}
    assert expected_captures.issubset(present)
    assert all((CAPTURES_DIR / name).stat().st_size > 10_000 for name in expected_captures)
