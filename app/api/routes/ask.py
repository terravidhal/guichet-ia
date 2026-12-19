"""Grounded question answering endpoint backed by the internal corpus."""

from __future__ import annotations

import logging
from typing import cast

from fastapi import APIRouter, HTTPException, Request, status

from app.api.deps import CurrentEmployee
from app.rag.generator import AnswerGenerationError
from app.rag.schemas import AskRequest, AskResponse
from app.rag.service import RagService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["rag"])


@router.post("/ask", response_model=AskResponse)
async def ask(
    payload: AskRequest,
    request: Request,
    employee: CurrentEmployee,
) -> AskResponse:
    service = cast(RagService, request.app.state.rag_service)
    try:
        result = await service.ask(payload.question, actor=str(employee.id))
    except AnswerGenerationError as exc:
        logger.error(
            "rag_generation_unavailable", extra={"error_type": type(exc).__name__}
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "La génération de réponse est temporairement indisponible. "
                "Aucune réponse n'a été inventée ; veuillez escalader."
            ),
        ) from exc
    return AskResponse.model_validate(result.model_dump())
