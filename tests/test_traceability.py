"""Trace correlation, audit journal content and /audit endpoint access control."""

from __future__ import annotations

import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import AgentRun, AuditEvent


async def _login(
    client: httpx.AsyncClient,
    email: str,
    password: str,
) -> dict[str, str]:
    response = await client.post(
        "/auth/token", data={"username": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _agent_headers(
    client: httpx.AsyncClient, settings: Settings
) -> dict[str, str]:
    return await _login(
        client,
        settings.seed_agent_email,
        settings.seed_agent_password.get_secret_value(),
    )


async def _supervisor_headers(
    client: httpx.AsyncClient, settings: Settings
) -> dict[str, str]:
    return await _login(
        client,
        settings.seed_supervisor_email,
        settings.seed_supervisor_password.get_secret_value(),
    )


async def _admin_headers(
    client: httpx.AsyncClient, settings: Settings
) -> dict[str, str]:
    return await _login(
        client,
        settings.seed_admin_email,
        settings.seed_admin_password.get_secret_value(),
    )


async def _audit_events_for_trace(
    db_session: AsyncSession, trace_id: str
) -> list[AuditEvent]:
    result = await db_session.execute(
        select(AuditEvent)
        .where(AuditEvent.trace_id == trace_id)
        .order_by(AuditEvent.created_at.asc(), AuditEvent.id.asc())
    )
    return list(result.scalars())


async def test_chat_trace_audits_every_step_with_duration_and_tokens(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    headers = await _agent_headers(client, test_settings)
    response = await client.post(
        "/chat",
        headers=headers,
        json={
            "message": (
                "Le client C-000102 souhaite connaître son niveau KYC et ses limites."
            )
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    trace_id = body["trace_id"]

    events = await _audit_events_for_trace(db_session, trace_id)
    actions = {event.action for event in events}
    assert {
        "guardrail.input",
        "agent.routed",
        "retrieval.search",
        "tool.search_client",
        "guardrail.output",
        "agent.response",
    }.issubset(actions)
    assert all(event.trace_id == trace_id for event in events)

    by_action = {event.action: event for event in events}
    input_payload = by_action["guardrail.input"].payload_redacted
    assert isinstance(input_payload["duration_ms"], int)
    assert input_payload["pii_types_masked"] == []
    route_payload = by_action["agent.routed"].payload_redacted
    assert isinstance(route_payload["duration_ms"], int)
    assert int(route_payload["input_tokens"]) > 0
    assert int(route_payload["output_tokens"]) > 0
    retrieval_payload = by_action["retrieval.search"].payload_redacted
    assert isinstance(retrieval_payload["duration_ms"], int)
    assert "input_tokens" in retrieval_payload
    assert "output_tokens" in retrieval_payload
    tool_payload = by_action["tool.search_client"].payload_redacted
    assert isinstance(tool_payload["duration_ms"], int)
    output_payload = by_action["guardrail.output"].payload_redacted
    assert isinstance(output_payload["duration_ms"], int)
    assert int(output_payload["input_tokens"]) > 0
    assert int(output_payload["output_tokens"]) > 0
    assert output_payload["blocked"] is False
    response_payload = by_action["agent.response"].payload_redacted
    assert isinstance(response_payload["latency_ms"], int)
    assert int(response_payload["input_tokens"]) > 0
    assert int(response_payload["output_tokens"]) > 0
    assert response_payload["status"] == "completed"
    assert response_payload["error"] is None

    db_session.expire_all()
    run = await db_session.get(AgentRun, uuid.UUID(body["run_id"]))
    assert run is not None
    assert run.trace_id == trace_id
    assert run.input_tokens > 0
    assert run.output_tokens > 0
    assert run.latency_ms is not None
    assert run.latency_ms >= 0
    assert run.status == "completed"


async def test_sensitive_proposal_trace_audits_approval_step(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    headers = await _agent_headers(client, test_settings)
    response = await client.post(
        "/chat",
        headers=headers,
        json={
            "message": (
                "Réclamation : le client C-000105 conteste le retard de paiement "
                "et demande un geste commercial de 10 000 FCFA."
            )
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "waiting_approval"
    assert body["approval"] is not None
    events = await _audit_events_for_trace(db_session, body["trace_id"])
    actions = {event.action for event in events}
    assert {
        "guardrail.input",
        "agent.routed",
        "retrieval.search",
        "tool.search_client",
        "tool.get_payment_status",
        "guardrail.output",
        "approval.requested",
        "agent.response",
    }.issubset(actions)
    output_events = [
        event for event in events if event.action == "guardrail.output"
    ]
    assert output_events
    assert output_events[0].payload_redacted["phase"] == "pre_approval"
    approval_event = next(
        event for event in events if event.action == "approval.requested"
    )
    assert approval_event.payload_redacted["action"] == "propose_goodwill_credit"
    assert isinstance(approval_event.payload_redacted["duration_ms"], int)
    response_event = next(
        event for event in events if event.action == "agent.response"
    )
    assert response_event.payload_redacted["status"] == "waiting_approval"
    assert int(response_event.payload_redacted["input_tokens"]) > 0
    assert int(response_event.payload_redacted["output_tokens"]) > 0


async def test_audit_endpoint_permissions_filters_and_pagination(
    client: httpx.AsyncClient,
    test_settings: Settings,
) -> None:
    agent_headers = await _agent_headers(client, test_settings)
    chat = await client.post(
        "/chat",
        headers=agent_headers,
        json={"message": "Quels sont les horaires des agences le samedi ?"},
    )
    assert chat.status_code == 200
    trace_id = chat.json()["trace_id"]

    anonymous = await client.get("/audit")
    assert anonymous.status_code == 401
    forbidden = await client.get("/audit", headers=agent_headers)
    assert forbidden.status_code == 403
    assert "superviseur" in forbidden.json()["detail"]

    supervisor = await _supervisor_headers(client, test_settings)
    listed = await client.get(
        "/audit",
        headers=supervisor,
        params={"trace_id": trace_id, "limit": 200},
    )
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["count"] == len(payload["items"])
    assert payload["items"]
    assert {item["trace_id"] for item in payload["items"]} == {trace_id}
    item = payload["items"][0]
    assert {
        "id",
        "created_at",
        "trace_id",
        "actor",
        "action",
        "subject_type",
        "subject_id",
        "payload_redacted",
        "prev_hash",
        "event_hash",
    }.issubset(item)
    assert len(item["prev_hash"]) == 64
    assert len(item["event_hash"]) == 64

    limited = await client.get(
        "/audit",
        headers=supervisor,
        params={"trace_id": trace_id, "limit": 1},
    )
    assert limited.status_code == 200
    assert limited.json()["count"] == 1
    assert len(limited.json()["items"]) == 1

    filtered = await client.get(
        "/audit",
        headers=supervisor,
        params={"trace_id": trace_id, "action": "guardrail.input", "limit": 10},
    )
    assert filtered.status_code == 200
    assert filtered.json()["items"]
    assert {entry["action"] for entry in filtered.json()["items"]} == {
        "guardrail.input"
    }

    invalid = await client.get(
        "/audit", headers=supervisor, params={"limit": 0}
    )
    assert invalid.status_code == 422

    admin = await _admin_headers(client, test_settings)
    admin_listed = await client.get(
        "/audit",
        headers=admin,
        params={"action": "guardrail.input", "limit": 5},
    )
    assert admin_listed.status_code == 200
    assert admin_listed.json()["count"] <= 5
