"""Server-rendered internal web console (Jinja2 + vanilla JS, no build step)."""

from __future__ import annotations

import hashlib
import html
import json
import logging
import uuid
from pathlib import Path
from typing import Annotated, Any, Literal, cast
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.approvals import (
    ApprovalConflictError,
    ApprovalExpiredError,
    ApprovalForbiddenError,
    ApprovalNotFoundError,
)
from app.agents.schemas import ApprovalView, ChatRequest, ChatResponse
from app.agents.service import AgentService, AgentServiceError, ConversationNotFoundError
from app.api.deps import AuthenticatedEmployee, backend_unavailable_exception, rate_limit_exception
from app.api.routes.chat import actor_from_employee
from app.audit.service import record_audit_event
from app.core.config import Settings
from app.core.logging import get_trace_id
from app.core.rate_limit import (
    RateLimitBackendError,
    RateLimiter,
    RateLimitExceededError,
)
from app.core.security import (
    Scope,
    create_access_token,
    scopes_for_role,
    verify_password,
)
from app.db.models import (
    AgentRun,
    ApprovalRequest,
    Document,
    Employee,
    utcnow,
)
from app.db.session import get_session
from app.rag.chunking import load_corpus_file
from app.web.dashboard import load_dashboard_metrics, load_recent_runs
from app.web.demo import demo_accounts, reset_demo_data
from app.web.deps import (
    CSRF_HEADER,
    app_settings,
    clear_session_cookies,
    csrf_token_for_request,
    read_web_employee,
    safe_next_url,
    set_csrf_cookie,
    set_session_cookies,
    verify_csrf,
)
from app.web.documents import PROJECT_ROOT, render_markdown
from app.web.labels import (
    action_label,
    agent_label,
    approval_action_label,
    approval_status_label,
    category_label,
    format_cents,
    format_datetime,
    format_datetime_short,
    format_duration_ms,
    status_label,
    status_tone,
)
from app.web.trace import load_trace_view

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _asset_version(filename: str) -> str:
    """Short content hash so a browser always reloads a changed CSS or JS file."""
    try:
        return hashlib.sha256((STATIC_DIR / filename).read_bytes()).hexdigest()[:10]
    except OSError:
        return "0"


STATIC_ASSETS: dict[str, str] = {
    "app.css": f"/ui/static/app.css?v={_asset_version('app.css')}",
    "app.js": f"/ui/static/app.js?v={_asset_version('app.js')}",
}
templates.env.globals.update(
    static_css_url=STATIC_ASSETS["app.css"],
    static_js_url=STATIC_ASSETS["app.js"],
)

def pretty_json(value: Any) -> Markup:
    rendered = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str)
    return Markup(html.escape(rendered))  # noqa: S704


templates.env.filters.update(
    {
        "format_dt": format_datetime,
        "format_dt_short": format_datetime_short,
        "format_duration": format_duration_ms,
        "format_cents": format_cents,
        "category_label": category_label,
        "agent_label": agent_label,
        "status_label": status_label,
        "approval_status_label": approval_status_label,
        "status_tone": status_tone,
        "action_label": action_label,
        "approval_action_label": approval_action_label,
        "pretty_json": pretty_json,
    }
)

router = APIRouter(prefix="/ui", include_in_schema=False)
root_router = APIRouter(include_in_schema=False)
public_router = APIRouter(include_in_schema=False)

APPROVAL_NOTICES: dict[str, str] = {
    "approved": "Approbation enregistrée : l'action a été exécutée une seule fois.",
    "rejected": "Proposition refusée : aucune action n'a été exécutée.",
    "already": "Cette demande avait déjà été traitée : aucune seconde exécution.",
}
DASHBOARD_NOTICES: dict[str, str] = {
    "demo_reset": (
        "La démo a été remise à zéro : comptes, clients, tickets et paiements "
        "sont revenus à l'état initial et une trace d'audit a été enregistrée."
    ),
    "rate_limited": "Trop de requêtes, veuillez patienter avant de réessayer.",
    "unavailable": "Le service est temporairement indisponible.",
    "error": "La remise à zéro a échoué ; aucune donnée n'a été modifiée.",
}
APPROVAL_ERRORS: dict[str, str] = {
    "not_found": "Demande d'approbation introuvable.",
    "forbidden": "Action non autorisée : demandeur ou rôle non habilité.",
    "conflict": "La demande a expiré ou ses arguments ont été modifiés entre-temps.",
    "unavailable": "Le service d'approbation est temporairement indisponible.",
    "rate_limited": "Trop de requêtes, veuillez patienter avant de réessayer.",
}


def _base_context(
    request: Request,
    settings: Settings,
    employee: AuthenticatedEmployee | None,
    csrf_token: str,
) -> dict[str, Any]:
    return {
        "request": request,
        "settings": settings,
        "employee": employee,
        "csrf_token": csrf_token,
        "llm_mode": settings.llm_mode,
        "demo_mode": settings.llm_mode == "demo",
        "show_demo_banner": settings.console_show_demo_banner,
        "current_path": request.url.path,
        "can_supervise": employee is not None
        and Scope.SUPERVISEUR in employee.scopes,
        "can_admin": employee is not None and Scope.ADMIN in employee.scopes,
        "pending_approvals": 0,
    }


async def _pending_approval_count(
    session: AsyncSession, employee: AuthenticatedEmployee | None
) -> int:
    if employee is None or Scope.SUPERVISEUR not in employee.scopes:
        return 0
    count = await session.scalar(
        select(func.count())
        .select_from(ApprovalRequest)
        .where(ApprovalRequest.status == "pending")
    )
    return int(count or 0)


def _render(
    request: Request,
    template_name: str,
    context: dict[str, Any],
    *,
    csrf_token: str,
    new_csrf: bool,
    settings: Settings,
    status_code: int = 200,
) -> Response:
    response = templates.TemplateResponse(
        request=request,
        name=template_name,
        context=context,
        status_code=status_code,
    )
    if new_csrf:
        set_csrf_cookie(response, csrf_token, settings)
    return response


def _login_redirect(request: Request) -> RedirectResponse:
    next_url = request.url.path
    if request.url.query:
        next_url = f"{next_url}?{request.url.query}"
    return RedirectResponse(
        f"/ui/login?next={quote(next_url, safe='/')}",
        status_code=303,
    )


def _error_page(
    request: Request,
    settings: Settings,
    employee: AuthenticatedEmployee | None,
    *,
    title: str,
    message: str,
    status_code: int,
) -> Response:
    csrf_token, new_csrf = csrf_token_for_request(request)
    context = _base_context(request, settings, employee, csrf_token)
    context.update({"title": title, "message": message})
    return _render(
        request,
        "error.html",
        context,
        csrf_token=csrf_token,
        new_csrf=new_csrf,
        settings=settings,
        status_code=status_code,
    )


@router.get("/login", response_class=HTMLResponse)
async def login_page(
    request: Request,
    next: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)
    existing = await read_web_employee(request, session, settings)
    if existing is not None:
        return RedirectResponse("/ui/", status_code=303)
    csrf_token, new_csrf = csrf_token_for_request(request)
    context = _base_context(request, settings, None, csrf_token)
    context.update(
        {
            "next": safe_next_url(next),
            "error": None,
            "email": "",
            "demo_accounts": demo_accounts(settings) if settings.public_demo else [],
        }
    )
    return _render(
        request,
        "login.html",
        context,
        csrf_token=csrf_token,
        new_csrf=new_csrf,
        settings=settings,
    )


@router.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
    csrf_token: Annotated[str | None, Form()] = None,
    next: Annotated[str | None, Form()] = None,
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)

    def render_login_error(message: str, status_code: int, email_value: str) -> Response:
        token, new_token = csrf_token_for_request(request)
        context = _base_context(request, settings, None, token)
        context.update(
            {
                "next": safe_next_url(next),
                "error": message,
                "email": email_value,
                "demo_accounts": demo_accounts(settings) if settings.public_demo else [],
            }
        )
        return _render(
            request,
            "login.html",
            context,
            csrf_token=token,
            new_csrf=new_token,
            settings=settings,
            status_code=status_code,
        )

    if not verify_csrf(request, csrf_token):
        return render_login_error(
            "Session de formulaire expirée. Rechargez la page et réessayez.", 400, ""
        )

    email_normalized = email.strip().lower()
    employee = await session.scalar(
        select(Employee).where(Employee.email == email_normalized)
    )
    trace_id = get_trace_id() or uuid.uuid4().hex
    if (
        employee is None
        or not employee.active
        or not verify_password(password, employee.password_hash)
    ):
        digest = hashlib.sha256(email_normalized.encode("utf-8")).hexdigest()[:16]
        await record_audit_event(
            session,
            actor="anonymous",
            action="auth.login_failed",
            subject_type="employee",
            subject_id=digest,
            payload={"reason": "invalid_credentials", "surface": "web_console"},
            trace_id=trace_id,
        )
        await session.commit()
        return render_login_error("Identifiants invalides.", 401, email_normalized)

    allowed = scopes_for_role(employee.role)
    granted = [scope for scope in Scope if scope in allowed]
    if not granted:
        return render_login_error(
            "Ce compte n'a aucun droit d'accès à la console.", 403, email_normalized
        )
    token, expires_in = create_access_token(
        user_id=str(employee.id),
        email=employee.email,
        role=employee.role,
        agency_id=employee.agency_id,
        scopes=[scope.value for scope in granted],
        settings=settings,
    )
    employee.last_login_at = utcnow()
    await record_audit_event(
        session,
        actor=str(employee.id),
        action="auth.login_succeeded",
        subject_type="employee",
        subject_id=str(employee.id),
        payload={
            "role": employee.role,
            "scopes": [scope.value for scope in granted],
            "surface": "web_console",
        },
        trace_id=trace_id,
    )
    await session.commit()
    response = RedirectResponse(safe_next_url(next), status_code=303)
    set_session_cookies(
        response,
        access_token=token,
        expires_in=expires_in,
        settings=settings,
    )
    return response


@router.post("/logout")
async def logout(
    request: Request,
    csrf_token: Annotated[str | None, Form()] = None,
) -> Response:
    settings = app_settings(request)
    if not verify_csrf(request, csrf_token):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")
    response = RedirectResponse("/ui/login", status_code=303)
    clear_session_cookies(response, settings)
    return response


@router.get("/", response_class=HTMLResponse)
async def dashboard_page(
    request: Request,
    days: Annotated[int, Query(ge=1, le=3650)] = 30,
    notice: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)
    employee = await read_web_employee(request, session, settings)
    if employee is None:
        return _login_redirect(request)
    csrf_token, new_csrf = csrf_token_for_request(request)
    metrics = await load_dashboard_metrics(session, days=days)
    context = _base_context(request, settings, employee, csrf_token)
    context.update(
        {
            "metrics": metrics,
            "days": days,
            "day_options": (7, 30, 90, 365),
            "notice_text": DASHBOARD_NOTICES.get(notice or ""),
            "pending_approvals": await _pending_approval_count(session, employee),
        }
    )
    return _render(
        request,
        "dashboard.html",
        context,
        csrf_token=csrf_token,
        new_csrf=new_csrf,
        settings=settings,
    )


@router.get("/chat", response_class=HTMLResponse)
async def chat_page(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)
    employee = await read_web_employee(request, session, settings)
    if employee is None:
        return _login_redirect(request)
    csrf_token, new_csrf = csrf_token_for_request(request)
    context = _base_context(request, settings, employee, csrf_token)
    context["pending_approvals"] = await _pending_approval_count(session, employee)
    return _render(
        request,
        "chat.html",
        context,
        csrf_token=csrf_token,
        new_csrf=new_csrf,
        settings=settings,
    )


@router.post("/chat")
async def chat_submit(
    payload: ChatRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ChatResponse:
    settings = app_settings(request)
    employee = await read_web_employee(request, session, settings)
    if employee is None:
        raise HTTPException(
            status_code=401, detail="Session expirée. Veuillez vous reconnecter."
        )
    if not verify_csrf(request, request.headers.get(CSRF_HEADER)):
        raise HTTPException(status_code=403, detail="Jeton CSRF invalide.")
    limiter = cast(RateLimiter, request.app.state.rate_limiter)
    try:
        await limiter.check(str(employee.id), scope="api")
    except RateLimitExceededError as exc:
        raise rate_limit_exception(exc) from exc
    except RateLimitBackendError as exc:
        raise backend_unavailable_exception() from exc
    service = cast(AgentService, request.app.state.agent_service)
    try:
        return await service.chat(actor_from_employee(employee), payload)
    except ConversationNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Conversation introuvable.") from exc


@router.get("/approvals", response_class=HTMLResponse)
async def approvals_page(
    request: Request,
    notice: str | None = Query(default=None),
    error: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)
    employee = await read_web_employee(request, session, settings)
    if employee is None:
        return _login_redirect(request)
    if Scope.SUPERVISEUR not in employee.scopes:
        return _error_page(
            request,
            settings,
            employee,
            title="Accès refusé",
            message="La file des approbations est réservée aux superviseurs.",
            status_code=403,
        )
    pending = list(
        (
            await session.execute(
                select(ApprovalRequest)
                .where(ApprovalRequest.status == "pending")
                .order_by(ApprovalRequest.created_at.asc(), ApprovalRequest.id.asc())
                .limit(100)
            )
        ).scalars()
    )
    history = list(
        (
            await session.execute(
                select(ApprovalRequest)
                .where(ApprovalRequest.status != "pending")
                .order_by(
                    ApprovalRequest.decided_at.desc().nullslast(),
                    ApprovalRequest.created_at.desc(),
                )
                .limit(25)
            )
        ).scalars()
    )
    actor_ids = {
        actor_id
        for approval in [*pending, *history]
        for actor_id in (
            _parse_uuid(approval.decided_by),
            _parse_uuid(approval.first_approved_by),
            _parse_uuid(approval.requested_by),
        )
        if actor_id is not None
    }
    actor_labels: dict[str, str] = {}
    if actor_ids:
        employees = list(
            (
                await session.execute(
                    select(Employee).where(Employee.id.in_(actor_ids))
                )
            ).scalars()
        )
        actor_labels = {
            str(item.id): f"{item.full_name} ({item.email})" for item in employees
        }
    csrf_token, new_csrf = csrf_token_for_request(request)
    context = _base_context(request, settings, employee, csrf_token)
    context.update(
        {
            "pending": pending,
            "history": history,
            "actor_labels": actor_labels,
            "can_decide_own": employee.id,
            "notice_text": APPROVAL_NOTICES.get(notice or ""),
            "error_text": APPROVAL_ERRORS.get(error or ""),
            "pending_approvals": len(pending),
        }
    )
    return _render(
        request,
        "approvals.html",
        context,
        csrf_token=csrf_token,
        new_csrf=new_csrf,
        settings=settings,
    )


@router.post("/admin/reset-demo")
async def reset_demo(
    request: Request,
    csrf_token: Annotated[str | None, Form()] = None,
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)
    employee = await read_web_employee(request, session, settings)
    if employee is None:
        return _login_redirect(request)
    if not verify_csrf(request, csrf_token):
        return _error_page(
            request,
            settings,
            employee,
            title="Requête refusée",
            message="Jeton CSRF invalide ou expiré. Rechargez la page.",
            status_code=403,
        )
    if Scope.ADMIN not in employee.scopes:
        return _error_page(
            request,
            settings,
            employee,
            title="Accès refusé",
            message="La remise à zéro de la démo est réservée à l'administrateur.",
            status_code=403,
        )
    actor_id = str(employee.id)
    # Release the request session's read transaction before TRUNCATE.
    await session.rollback()
    limiter = cast(RateLimiter, request.app.state.rate_limiter)
    try:
        await limiter.check(actor_id, scope="api")
    except RateLimitExceededError:
        return RedirectResponse("/ui/?notice=rate_limited", status_code=303)
    except RateLimitBackendError:
        return RedirectResponse("/ui/?notice=unavailable", status_code=303)
    try:
        await reset_demo_data(
            settings,
            request.app.state.session_factory,
            request.app.state.redis,
            actor_id=actor_id,
        )
    except Exception:
        logger.exception("demo_reset_failed")
        return RedirectResponse("/ui/?notice=error", status_code=303)
    return RedirectResponse("/ui/?notice=demo_reset", status_code=303)


@public_router.get("/a-propos", response_class=HTMLResponse)
async def about_page(request: Request) -> Response:
    settings = cast(Settings, request.app.state.settings)
    employee: AuthenticatedEmployee | None = None
    pending_approvals = 0
    session_factory = getattr(request.app.state, "session_factory", None)
    if settings.console_enabled and session_factory is not None:
        async with session_factory() as session:
            employee = await read_web_employee(request, session, settings)
            if employee is not None:
                pending_approvals = await _pending_approval_count(session, employee)
    csrf_token, new_csrf = csrf_token_for_request(request)
    context = _base_context(request, settings, employee, csrf_token)
    context["pending_approvals"] = pending_approvals
    return _render(
        request,
        "about.html",
        context,
        csrf_token=csrf_token,
        new_csrf=new_csrf,
        settings=settings,
    )


@router.get("/traces", response_class=HTMLResponse)
async def traces_page(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)
    employee = await read_web_employee(request, session, settings)
    if employee is None:
        return _login_redirect(request)
    can_view_all = (
        Scope.SUPERVISEUR in employee.scopes or Scope.ADMIN in employee.scopes
    )
    traces = await load_recent_runs(
        session,
        limit=50,
        employee_id=None if can_view_all else employee.id,
    )
    csrf_token, new_csrf = csrf_token_for_request(request)
    context = _base_context(request, settings, employee, csrf_token)
    context.update(
        {
            "traces": traces,
            "pending_approvals": await _pending_approval_count(session, employee),
        }
    )
    return _render(
        request,
        "traces.html",
        context,
        csrf_token=csrf_token,
        new_csrf=new_csrf,
        settings=settings,
    )


@router.post("/approvals/{approval_id}/decision")
async def approval_decision(
    approval_id: uuid.UUID,
    request: Request,
    decision: Annotated[str, Form()],
    reason: Annotated[str | None, Form(max_length=500)] = None,
    csrf_token: Annotated[str | None, Form()] = None,
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)
    employee = await read_web_employee(request, session, settings)
    if employee is None:
        return _login_redirect(request)
    if not verify_csrf(request, csrf_token):
        return _error_page(
            request,
            settings,
            employee,
            title="Requête refusée",
            message="Jeton CSRF invalide ou expiré. Rechargez la page.",
            status_code=403,
        )
    if Scope.SUPERVISEUR not in employee.scopes:
        return _error_page(
            request,
            settings,
            employee,
            title="Accès refusé",
            message="La validation des actions sensibles est réservée aux superviseurs.",
            status_code=403,
        )
    if decision not in {"approved", "rejected"}:
        return _error_page(
            request,
            settings,
            employee,
            title="Décision invalide",
            message="La décision doit être « approuver » ou « refuser ».",
            status_code=400,
        )
    limiter = cast(RateLimiter, request.app.state.rate_limiter)
    try:
        await limiter.check(str(employee.id), scope="api")
    except RateLimitExceededError:
        return RedirectResponse(
            "/ui/approvals?error=rate_limited", status_code=303
        )
    except RateLimitBackendError:
        return RedirectResponse(
            "/ui/approvals?error=unavailable", status_code=303
        )

    cleaned_reason = reason.strip()[:500] if reason and reason.strip() else None
    service = cast(AgentService, request.app.state.agent_service)
    try:
        result = await service.decide(
            actor_from_employee(employee),
            approval_id,
            cast(Literal["approved", "rejected"], decision),
            cleaned_reason,
        )
    except ApprovalNotFoundError:
        return RedirectResponse("/ui/approvals?error=not_found", status_code=303)
    except ApprovalForbiddenError:
        return RedirectResponse("/ui/approvals?error=forbidden", status_code=303)
    except (ApprovalExpiredError, ApprovalConflictError):
        return RedirectResponse("/ui/approvals?error=conflict", status_code=303)
    except AgentServiceError:
        return RedirectResponse("/ui/approvals?error=unavailable", status_code=303)

    notice = (
        "rejected"
        if decision == "rejected"
        else ("already" if result.already_decided else "approved")
    )
    if result.approval.run_id is not None:
        return RedirectResponse(
            f"/ui/trace/{result.approval.run_id}?notice={notice}",
            status_code=303,
        )
    return RedirectResponse(f"/ui/approvals?notice={notice}", status_code=303)


@router.get("/trace/{run_id}", response_class=HTMLResponse)
async def trace_page(
    run_id: uuid.UUID,
    request: Request,
    notice: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)
    employee = await read_web_employee(request, session, settings)
    if employee is None:
        return _login_redirect(request)
    run = await session.get(AgentRun, run_id)
    if run is None:
        return _error_page(
            request,
            settings,
            employee,
            title="Trace introuvable",
            message="Cette demande n'existe pas ou a été supprimée.",
            status_code=404,
        )
    allowed = (
        run.employee_id == employee.id
        or Scope.SUPERVISEUR in employee.scopes
        or Scope.ADMIN in employee.scopes
    )
    if not allowed:
        return _error_page(
            request,
            settings,
            employee,
            title="Accès refusé",
            message="Vous n'avez pas accès à la trace de cette demande.",
            status_code=403,
        )
    trace = await load_trace_view(session, run)
    csrf_token, new_csrf = csrf_token_for_request(request)
    context = _base_context(request, settings, employee, csrf_token)
    context.update(
        {
            "trace": trace,
            "notice_text": APPROVAL_NOTICES.get(notice or ""),
            "approval_view": (
                ApprovalView.from_model(trace.approval)
                if trace.approval is not None
                else None
            ),
            "pending_approvals": await _pending_approval_count(session, employee),
        }
    )
    return _render(
        request,
        "trace.html",
        context,
        csrf_token=csrf_token,
        new_csrf=new_csrf,
        settings=settings,
    )


@router.get("/documents/{document_id}", response_class=HTMLResponse)
async def document_page(
    document_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> Response:
    settings = app_settings(request)
    employee = await read_web_employee(request, session, settings)
    if employee is None:
        return _login_redirect(request)
    document = await session.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.status == "active",
        )
    )
    if document is None:
        return _error_page(
            request,
            settings,
            employee,
            title="Document introuvable",
            message="Ce document du corpus est introuvable ou archivé.",
            status_code=404,
        )
    corpus_path = Path(settings.corpus_dir)
    corpus_root = (
        corpus_path if corpus_path.is_absolute() else PROJECT_ROOT / corpus_path
    ).resolve()
    document_path = Path(document.path)
    if not document_path.is_absolute():
        document_path = PROJECT_ROOT / document_path
    document_path = document_path.resolve()
    if (
        not document_path.is_relative_to(corpus_root)
        or not document_path.is_file()
    ):
        return _error_page(
            request,
            settings,
            employee,
            title="Document introuvable",
            message="Le fichier source du document est introuvable.",
            status_code=404,
        )
    try:
        corpus_file = load_corpus_file(document_path)
    except (OSError, ValueError):
        return _error_page(
            request,
            settings,
            employee,
            title="Document illisible",
            message="Le fichier source du document n'a pas pu être lu.",
            status_code=404,
        )
    csrf_token, new_csrf = csrf_token_for_request(request)
    context = _base_context(request, settings, employee, csrf_token)
    context.update(
        {
            "document": document,
            "document_html": render_markdown(corpus_file.body),
            "effective_date": document.effective_date,
            "tags": document.tags,
            "pending_approvals": await _pending_approval_count(session, employee),
        }
    )
    return _render(
        request,
        "document.html",
        context,
        csrf_token=csrf_token,
        new_csrf=new_csrf,
        settings=settings,
    )


def _parse_uuid(raw: str | None) -> uuid.UUID | None:
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


@root_router.get("/")
async def root_redirect() -> RedirectResponse:
    return RedirectResponse("/ui/", status_code=303)
