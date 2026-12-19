"""Pydantic schemas shared by the RAG service and the /ask endpoint."""

from __future__ import annotations

from pydantic import BaseModel, Field


class SourceView(BaseModel):
    document_id: str
    document_title: str
    section: str
    citation: str
    vector_score: float
    lexical_coverage: float
    rrf_score: float
    excerpt: str = Field(max_length=400)


class RagAnswer(BaseModel):
    answer: str
    citations: list[str]
    sources: list[SourceView]
    refused: bool
    llm_mode: str
    cached: bool = False
    input_tokens: int = 0
    output_tokens: int = 0


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class AskResponse(RagAnswer):
    pass
