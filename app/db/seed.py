"""Idempotent demo data loader (agencies, employees, clients, tickets, payments)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import hash_password, verify_password
from app.db.models import Agency, Client, Employee, Payment, Ticket
from app.db.session import create_db_engine, create_session_factory

SEED_DIR = Path(__file__).resolve().parents[2] / "seed"


def _parse_timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _parse_date(value: str | None) -> date | None:
    if value is None:
        return None
    return date.fromisoformat(value)


def _load_json(name: str) -> list[dict[str, Any]]:
    raw = json.loads((SEED_DIR / name).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"Seed file {name} must contain a JSON array")
    return cast(list[dict[str, Any]], raw)


def _employee_id(email: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"mailto:{email.strip().lower()}")


def _credential(settings: Settings, key: str) -> str:
    if key == "agent":
        return settings.seed_agent_password.get_secret_value()
    if key == "supervisor":
        return settings.seed_supervisor_password.get_secret_value()
    if key == "admin":
        return settings.seed_admin_password.get_secret_value()
    raise ValueError(f"Unknown demo credential key: {key}")


async def seed_database(
    settings: Settings, session_factory: async_sessionmaker[AsyncSession]
) -> dict[str, int]:
    agencies = _load_json("agencies.json")
    employees = _load_json("employees.json")
    clients = _load_json("clients.json")
    tickets = _load_json("tickets.json")
    payments = _load_json("payments.json")

    async with session_factory() as session:
        for row in agencies:
            await session.merge(
                Agency(
                    id=row["id"],
                    name=row["name"],
                    region=row["region"],
                    extended_hours=bool(row["extended_hours"]),
                    status=row["status"],
                )
            )

        for row in employees:
            email = str(row["email"]).strip().lower()
            employee_id = _employee_id(email)
            password = _credential(settings, str(row["credential_key"]))
            existing = await session.get(Employee, employee_id)
            if existing is not None and verify_password(password, existing.password_hash):
                password_hash = existing.password_hash
            else:
                password_hash = hash_password(password)
            await session.merge(
                Employee(
                    id=employee_id,
                    email=email,
                    full_name=row["full_name"],
                    role=row["role"],
                    agency_id=row["agency_id"],
                    password_hash=password_hash,
                    active=True,
                )
            )

        for row in clients:
            await session.merge(
                Client(
                    id=row["id"],
                    first_name=row["first_name"],
                    last_name=row["last_name"],
                    birth_date=date.fromisoformat(row["birth_date"]),
                    email=row["email"],
                    agency_id=row["agency_id"],
                    kyc_level=row["kyc_level"],
                    kyc_status=row["kyc_status"],
                    account_status=row["account_status"],
                    balance_cents=row["balance_cents"],
                    iban_last4=row["iban_last4"],
                    iban_hash=row["iban_hash"],
                    daily_stake_limit_cents=row["daily_stake_limit_cents"],
                    auto_exclusion_until=_parse_timestamp(row["auto_exclusion_until"]),
                    flags=row.get("flags") or {},
                    created_at=_parse_timestamp(row["created_at"]),
                )
            )

        for row in tickets:
            await session.merge(
                Ticket(
                    id=row["id"],
                    client_id=row["client_id"],
                    agency_id=row["agency_id"],
                    channel=row["channel"],
                    created_by_role=row["created_by_role"],
                    subject=row["subject"],
                    body=row["body"],
                    category=row["category"],
                    priority=row["priority"],
                    status=row["status"],
                    assigned_agent=row["assigned_agent"],
                    created_at=_parse_timestamp(row["created_at"]),
                    updated_at=_parse_timestamp(row["updated_at"]),
                )
            )

        for row in payments:
            await session.merge(
                Payment(
                    id=row["id"],
                    client_id=row["client_id"],
                    ticket_id=row.get("request_id"),
                    bet_reference=row["bet_reference"],
                    type=row["type"],
                    status=row["status"],
                    method=row["method"],
                    amount_cents=row["amount_cents"],
                    gross_cents=row["gross_cents"],
                    withholding_cents=row["withholding_cents"],
                    currency=row["currency"],
                    iban_last4=row["iban_last4"],
                    reference=row["reference"],
                    created_at=_parse_timestamp(row["created_at"]),
                    completed_at=_parse_timestamp(row["completed_at"]),
                    metadata_json=row.get("metadata") or {},
                )
            )
        await session.commit()

    return {
        "agencies": len(agencies),
        "employees": len(employees),
        "clients": len(clients),
        "tickets": len(tickets),
        "payments": len(payments),
    }


async def _main() -> None:
    settings = get_settings()
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        counts = await seed_database(settings, session_factory)
    finally:
        await engine.dispose()
    print(json.dumps({"status": "ok", "seeded": counts}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(_main())
