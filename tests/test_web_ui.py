"""Web console tests: cookie login, CSRF, chat, trace, documents, dashboard, approvals."""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import (
    AgentRun,
    ApprovalRequest,
    AuditEvent,
    Client,
    Payment,
    Ticket,
    ToolCall,
    utcnow,
)
from app.db.session import create_db_engine, create_session_factory
from app.rag.ingest import ingest_corpus
from app.web.documents import render_markdown, slugify

CSRF_META_RE = re.compile(r'<meta name="csrf-token" content="([^"]+)">')


@pytest.fixture(scope="session", autouse=True)
def ingested_corpus_for_web(test_settings: Settings) -> None:
    async def _run() -> None:
        engine = create_db_engine(test_settings)
        factory = create_session_factory(engine)
        try:
            await ingest_corpus(test_settings, factory)
        finally:
            await engine.dispose()

    asyncio.run(_run())


async def _csrf_from_page(client: httpx.AsyncClient, path: str = "/ui/login") -> str:
    response = await client.get(path)
    assert response.status_code == 200, response.text
    match = CSRF_META_RE.search(response.text)
    if match is None:
        raw_cookie = client.cookies.get("guichet_csrf")
        assert raw_cookie, "CSRF token missing from page and cookie"
        return str(raw_cookie)
    return match.group(1)


async def _login_web(
    client: httpx.AsyncClient,
    settings: Settings,
    email: str,
    password: str,
) -> None:
    csrf = await _csrf_from_page(client, "/ui/login")
    response = await client.post(
        "/ui/login",
        data={
            "email": email,
            "password": password,
            "csrf_token": csrf,
            "next": "/ui/",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    assert response.headers["location"] == "/ui/"


@asynccontextmanager
async def _web_client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as http:
        yield http


def test_markdown_rendering_escapes_html_and_anchors_headings() -> None:
    html = str(
        render_markdown(
            "# Titre\n\n## 1. Organisation du réseau\n\n<script>alert(1)</script>\n\n"
            "- élément **important**\n- second\n"
        )
    )
    assert "id=\"1-organisation-du-reseau\"" in html
    assert "<script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<strong>important</strong>" in html
    assert "<li>" in html
    assert slugify("1. Organisation du réseau") == "1-organisation-du-reseau"


async def test_console_login_cookies_dashboard_and_logout(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    anonymous = await client.get("/ui/", follow_redirects=False)
    assert anonymous.status_code == 303
    assert anonymous.headers["location"].startswith("/ui/login?next=")

    login_page = await client.get("/ui/login")
    assert login_page.status_code == 200
    assert "Mode démo" in login_page.text
    assert "Connexion" in login_page.text
    assert "Comptes de démonstration" in login_page.text
    assert "Le guichet interne de PariDemo." in login_page.text
    assert "Chaque demande, le bon agent" not in login_page.text
    assert "Essayer la démo" not in login_page.text
    assert test_settings.seed_agent_email in login_page.text
    assert test_settings.seed_agent_password.get_secret_value() in login_page.text
    assert test_settings.seed_supervisor_email in login_page.text
    assert test_settings.seed_supervisor_password.get_secret_value() in login_page.text
    assert test_settings.seed_admin_email in login_page.text
    assert test_settings.seed_admin_password.get_secret_value() in login_page.text
    assert 'lang="fr"' in login_page.text
    assert "guichet_csrf" in login_page.headers.get("set-cookie", "")
    assert "guichet-theme" in login_page.text
    assert "data-theme-toggle" in login_page.text
    assert "use-demo-account" in login_page.text
    assert login_page.text.count("Utiliser</button>") == 3
    assert 'data-theme="light"' in login_page.text
    assert re.search(r"/ui/static/app\.css\?v=[0-9a-f]{10}", login_page.text)
    assert re.search(r"/ui/static/app\.js\?v=[0-9a-f]{10}", login_page.text)

    missing_csrf = await client.post(
        "/ui/login",
        data={"email": test_settings.seed_agent_email, "password": "x"},
    )
    assert missing_csrf.status_code == 400

    csrf = await _csrf_from_page(client, "/ui/login")
    bad = await client.post(
        "/ui/login",
        data={
            "email": test_settings.seed_agent_email,
            "password": "wrong-password",
            "csrf_token": csrf,
            "next": "/ui/",
        },
    )
    assert bad.status_code == 401
    assert "Identifiants invalides" in bad.text
    failed_count = await db_session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.action == "auth.login_failed",
            AuditEvent.payload_redacted["surface"].astext == "web_console",
        )
    )
    assert int(failed_count or 0) >= 1

    csrf = await _csrf_from_page(client, "/ui/login")
    login = await client.post(
        "/ui/login",
        data={
            "email": test_settings.seed_agent_email,
            "password": test_settings.seed_agent_password.get_secret_value(),
            "csrf_token": csrf,
            "next": "/ui/",
        },
        follow_redirects=False,
    )
    assert login.status_code == 303
    set_cookie = login.headers.get("set-cookie", "")
    assert "guichet_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "samesite=lax" in set_cookie.lower()

    dashboard = await client.get("/ui/")
    assert dashboard.status_code == 200
    for expected in (
        "Tableau de bord",
        "Mode démo",
        "Part traitée sans humain",
        "Approbations en attente",
        "Refus des garde-fous",
        "Temps moyen",
        "Demandes par catégorie",
        "Demandes récentes",
        "Demandes par jour",
        "Traces",
        "Approbations",
    ):
        assert expected in dashboard.text
    assert 'class="data-table responsive-cards"' in dashboard.text
    assert 'data-label="Catégorie"' in dashboard.text

    static_css = await client.get("/ui/static/app.css")
    assert static_css.status_code == 200
    assert "--accent" in static_css.text
    assert "light-dark(" in static_css.text
    assert "@font-face" in static_css.text
    assert "fonts.googleapis" not in static_css.text
    assert "fonts.gstatic" not in static_css.text
    static_font = await client.get("/ui/static/fonts/geist-latin-wght-normal.woff2")
    assert static_font.status_code == 200
    assert static_font.content.startswith(b"wOF2")
    static_js = await client.get("/ui/static/app.js")
    assert static_js.status_code == 200
    assert "appendAnswerWithCitations" in static_js.text
    assert "innerHTML" not in static_js.text
    assert "textContent" in static_js.text

    root = await client.get("/", follow_redirects=False)
    assert root.status_code == 303
    assert root.headers["location"] == "/ui/"

    csrf_after_login = str(client.cookies.get("guichet_csrf"))
    forbidden_logout = await client.post("/ui/logout", data={"csrf_token": "bad"})
    assert forbidden_logout.status_code == 403
    logout = await client.post(
        "/ui/logout", data={"csrf_token": csrf_after_login}, follow_redirects=False
    )
    assert logout.status_code == 303
    assert (await client.get("/ui/", follow_redirects=False)).status_code == 303


async def test_chat_sources_agent_badge_trace_and_document_pages(
    client: httpx.AsyncClient, test_settings: Settings
) -> None:
    await _login_web(
        client,
        test_settings,
        test_settings.seed_agent_email,
        test_settings.seed_agent_password.get_secret_value(),
    )
    chat_page = await client.get("/ui/chat")
    assert chat_page.status_code == 200
    assert "Guichet de demandes" in chat_page.text
    csrf = str(client.cookies.get("guichet_csrf"))

    csrf_rejected = await client.post(
        "/ui/chat", json={"message": "Quels sont les horaires des agences ?"}
    )
    assert csrf_rejected.status_code == 403

    response = await client.post(
        "/ui/chat",
        headers={"X-CSRF-Token": csrf},
        json={"message": "Quels sont les horaires des agences le samedi ?"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["agent"] == "agent_faq"
    assert body["sources"]
    assert body["citations"]
    assert body["trace_id"]
    assert "**" not in body["answer"]
    assert "|" not in body["answer"]

    traces_page = await client.get("/ui/traces")
    assert traces_page.status_code == 200
    assert "Traces" in traces_page.text
    assert 'class="data-table responsive-cards"' in traces_page.text
    assert f"/ui/trace/{body['run_id']}" in traces_page.text

    trace_page = await client.get(f"/ui/trace/{body['run_id']}")
    assert trace_page.status_code == 200
    assert "Trace d'une demande" in trace_page.text
    assert "Étapes du traitement" in trace_page.text
    assert "Contrôle d&#39;entrée" in trace_page.text
    assert "Recherche documentaire (RAG)" in trace_page.text
    assert "Réponse enregistrée" in trace_page.text
    assert body["trace_id"] in trace_page.text
    assert "duration-badge" in trace_page.text

    first_source = body["sources"][0]
    document_page = await client.get(f"/ui/documents/{first_source['document_id']}")
    assert document_page.status_code == 200
    assert first_source["document_title"] in document_page.text
    assert f'id="{slugify(first_source["section"])}"' in document_page.text
    assert "Retour au guichet" in document_page.text

    missing_document = await client.get("/ui/documents/does-not-exist")
    assert missing_document.status_code == 404
    missing_trace = await client.get(f"/ui/trace/{uuid.uuid4()}")
    assert missing_trace.status_code == 404

    dashboard = await client.get("/ui/?days=7")
    assert dashboard.status_code == 200
    assert "Information documentaire" in dashboard.text
    assert f"/ui/trace/{body['run_id']}" in dashboard.text
    assert (await client.get("/ui/?days=0")).status_code == 422


async def _create_temp_client(app: FastAPI) -> str:
    client_id = f"C-9{int(uuid.uuid4().hex[:5], 16) % 100000:05d}"
    now = utcnow()
    factory = app.state.session_factory
    async with factory() as session:
        async with session.begin():
            await session.execute(delete(Client).where(Client.id == client_id))
            session.add(
                Client(
                    id=client_id,
                    first_name="Test",
                    last_name="Console",
                    birth_date=date(1990, 1, 1),
                    email=f"{client_id.lower()}@example.test",
                    agency_id="AG-ZC-01",
                    kyc_level=1,
                    kyc_status="verified",
                    account_status="active",
                    balance_cents=10_000_000,
                    iban_last4="4242",
                    iban_hash="0" * 64,
                    daily_stake_limit_cents=25_000_000,
                    flags={},
                    created_at=now,
                )
            )
    return client_id


async def _cleanup_temp_client(app: FastAPI, client_id: str) -> None:
    factory = app.state.session_factory
    async with factory() as session:
        async with session.begin():
            await session.execute(delete(Payment).where(Payment.client_id == client_id))
            await session.execute(delete(Ticket).where(Ticket.client_id == client_id))
            await session.execute(delete(Client).where(Client.id == client_id))


async def test_approval_queue_supervisor_review_and_idempotent_replay(
    app: FastAPI, db_session: AsyncSession, test_settings: Settings
) -> None:
    temp_id = await _create_temp_client(app)
    try:
        async with _web_client(app) as agent_client:
            await _login_web(
                agent_client,
                test_settings,
                test_settings.seed_agent_email,
                test_settings.seed_agent_password.get_secret_value(),
            )
            await agent_client.get("/ui/chat")
            agent_csrf = str(agent_client.cookies.get("guichet_csrf"))
            chat = await agent_client.post(
                "/ui/chat",
                headers={"X-CSRF-Token": agent_csrf},
                json={
                    "message": (
                        f"Réclamation : le client {temp_id} conteste le retard de "
                        "paiement et demande un geste commercial de 10 000 FCFA."
                    ),
                    "client_id": temp_id,
                },
            )
            assert chat.status_code == 200, chat.text
            chat_body = chat.json()
            assert chat_body["status"] == "waiting_approval"
            assert chat_body["approval"]["action"] == "propose_goodwill_credit"
            approval_id = chat_body["approval"]["id"]
            run_id = chat_body["run_id"]

            forbidden = await agent_client.get("/ui/approvals")
            assert forbidden.status_code == 403
            assert "réservée aux superviseurs" in forbidden.text

            agent_decision = await agent_client.post(
                f"/ui/approvals/{approval_id}/decision",
                data={"decision": "approved", "csrf_token": agent_csrf},
                follow_redirects=False,
            )
            assert agent_decision.status_code == 403

        async with _web_client(app) as supervisor_client:
            await _login_web(
                supervisor_client,
                test_settings,
                test_settings.seed_supervisor_email,
                test_settings.seed_supervisor_password.get_secret_value(),
            )
            approvals = await supervisor_client.get("/ui/approvals")
            assert approvals.status_code == 200
            assert "File des approbations" in approvals.text
            assert approval_id in approvals.text
            assert request_label_present(approvals.text)
            assert "Approuver et exécuter" in approvals.text

            supervisor_csrf = str(supervisor_client.cookies.get("guichet_csrf"))
            invalid_csrf = await supervisor_client.post(
                f"/ui/approvals/{approval_id}/decision",
                data={
                    "decision": "approved",
                    "csrf_token": "not-the-token",
                },
            )
            assert invalid_csrf.status_code == 403

            decision = await supervisor_client.post(
                f"/ui/approvals/{approval_id}/decision",
                data={
                    "decision": "approved",
                    "reason": "Pièce vérifiée en agence",
                    "csrf_token": supervisor_csrf,
                },
                follow_redirects=False,
            )
            assert decision.status_code == 303
            location = decision.headers["location"]
            assert location.startswith(f"/ui/trace/{run_id}")
            assert "notice=approved" in location

            trace_page = await supervisor_client.get(location)
            assert trace_page.status_code == 200
            assert "Approbation enregistrée" in trace_page.text
            assert "Exécution de l&#39;action approuvée" in trace_page.text
            assert "Validation humaine" in trace_page.text

            replay = await supervisor_client.post(
                f"/ui/approvals/{approval_id}/decision",
                data={
                    "decision": "approved",
                    "csrf_token": supervisor_csrf,
                },
                follow_redirects=False,
            )
            assert replay.status_code == 303
            assert "notice=already" in replay.headers["location"]
            replay_trace = await supervisor_client.get(replay.headers["location"])
            assert "déjà été traitée" in replay_trace.text

        db_session.expire_all()
        approval = await db_session.get(ApprovalRequest, uuid.UUID(approval_id))
        assert approval is not None
        assert approval.status == "approved"
        assert approval.reason == "Pièce vérifiée en agence"
        executions = await db_session.scalar(
            select(func.count())
            .select_from(ToolCall)
            .where(
                ToolCall.approval_id == uuid.UUID(approval_id),
                ToolCall.tool_name == "propose_goodwill_credit",
                ToolCall.status == "ok",
            )
        )
        assert int(executions or 0) == 1
        run = await db_session.get(AgentRun, uuid.UUID(run_id))
        assert run is not None
        assert run.status == "completed"
    finally:
        await _cleanup_temp_client(app, temp_id)


def request_label_present(html: str) -> bool:
    return "Geste commercial de 10 000 FCFA" in html


async def test_public_about_page_is_accessible_without_login(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/a-propos")
    assert response.status_code == 200
    assert "Guichet IA en six lignes" in response.text
    assert response.text.count("<li>") >= 6
    assert "https://github.com/terravidhal/guichet-ia" in response.text
    assert "schema-flow" in response.text


async def test_admin_reset_demo_requires_admin_and_resets_data(
    app: FastAPI,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    from app.db.models import Payment

    async with _web_client(app) as agent_client:
        await _login_web(
            agent_client,
            test_settings,
            test_settings.seed_agent_email,
            test_settings.seed_agent_password.get_secret_value(),
        )
        agent_csrf = str(agent_client.cookies.get("guichet_csrf"))
        chat = await agent_client.post(
            "/ui/chat",
            headers={"X-CSRF-Token": agent_csrf},
            json={"message": "Quels sont les horaires des agences le samedi ?"},
        )
        assert chat.status_code == 200
        forbidden = await agent_client.post(
            "/ui/admin/reset-demo",
            data={"csrf_token": agent_csrf},
        )
        assert forbidden.status_code == 403
        assert "Accès refusé" in forbidden.text

    async with _web_client(app) as admin_client:
        await _login_web(
            admin_client,
            test_settings,
            test_settings.seed_admin_email,
            test_settings.seed_admin_password.get_secret_value(),
        )
        dashboard = await admin_client.get("/ui/")
        assert dashboard.status_code == 200
        assert "Remettre la démo à zéro" in dashboard.text
        admin_csrf = str(admin_client.cookies.get("guichet_csrf"))
        missing_csrf = await admin_client.post(
            "/ui/admin/reset-demo", data={"csrf_token": "bad"}
        )
        assert missing_csrf.status_code == 403
        reset = await admin_client.post(
            "/ui/admin/reset-demo",
            data={"csrf_token": admin_csrf},
            follow_redirects=False,
        )
        assert reset.status_code == 303
        assert reset.headers["location"] == "/ui/?notice=demo_reset"
        after = await admin_client.get(reset.headers["location"])
        assert after.status_code == 200
        assert "remise à zéro" in after.text
        runs = await db_session.scalar(
            select(func.count()).select_from(AgentRun)
        )
        assert int(runs or 0) == 0
        payments = await db_session.scalar(
            select(func.count()).select_from(Payment)
        )
        assert int(payments or 0) == 19
        reset_trace = await db_session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "demo.reset")
        )
        assert int(reset_trace or 0) >= 1


async def test_console_can_be_disabled(test_settings: Settings) -> None:
    disabled = test_settings.model_copy(update={"console_enabled": False})
    from app.api.main import create_app

    application = create_app(disabled)
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as http:
        assert (await http.get("/ui/login")).status_code == 404
        assert (await http.get("/", follow_redirects=False)).status_code == 404
        assert (await http.get("/a-propos")).status_code == 200
        assert (await http.get("/health/live")).status_code == 200
