"""Atomic audit append function: one SQL round trip per request.

Revision ID: 0007_audit_append_function
Revises: 0006_audit_chain_256
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0007_audit_append_function"
down_revision: str | None = "0006_audit_chain_256"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION audit_append(p_chain_id smallint, p_events jsonb)
        RETURNS TABLE (
            event_index integer,
            event_id bigint,
            prev_hash text,
            event_hash text
        )
        LANGUAGE plpgsql AS $$
        DECLARE
            v_prev text;
            v_event jsonb;
            v_idx integer := 0;
            v_hash text;
            v_id bigint;
            v_previous text;
            v_last_id bigint;
            v_last_created timestamptz;
        BEGIN
            SELECT h.prev_hash INTO v_prev
            FROM audit_chain_heads h
            WHERE h.chain_id = p_chain_id
            FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'missing audit chain head %', p_chain_id;
            END IF;
            FOR v_event IN SELECT value FROM jsonb_array_elements(p_events) LOOP
                v_idx := v_idx + 1;
                v_previous := v_prev;
                v_hash := encode(
                    sha256(
                        convert_to(
                            v_prev || '|' || (v_event->>'canonical_payload')
                            || '|' || (v_event->>'created_at_iso'),
                            'UTF8'
                        )
                    ),
                    'hex'
                );
                INSERT INTO audit_events (
                    trace_id, actor, action, subject_type, subject_id,
                    payload_redacted, chain_id, prev_hash, event_hash, created_at
                ) VALUES (
                    v_event->>'trace_id',
                    v_event->>'actor',
                    v_event->>'action',
                    v_event->>'subject_type',
                    v_event->>'subject_id',
                    v_event->'payload',
                    p_chain_id,
                    v_prev,
                    v_hash,
                    (v_event->>'created_at')::timestamptz
                ) RETURNING id INTO v_id;
                event_index := v_idx;
                event_id := v_id;
                prev_hash := v_previous;
                event_hash := v_hash;
                v_prev := v_hash;
                v_last_id := v_id;
                v_last_created := (v_event->>'created_at')::timestamptz;
                RETURN NEXT;
            END LOOP;
            UPDATE audit_chain_heads
            SET prev_hash = v_prev,
                last_event_id = v_last_id,
                updated_at = v_last_created
            WHERE chain_id = p_chain_id;
        END;
        $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS audit_append(smallint, jsonb)")
