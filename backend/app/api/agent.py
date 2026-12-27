"""M3.2 owner-scoped REST endpoints for Genie agent sessions and turns."""

from __future__ import annotations

import asyncio
import json
import logging
from functools import lru_cache
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.consent import check_preview_freshness, make_event, record_first_high_value_approval
from app.agent.controller import AgentController, create_session, get_owned_session
from app.agent.mcp_client import StreamableHTTPMCPClient
from app.agent.providers import PROVIDER_ENDPOINTS, EvalRequestPacer, ProviderConfig, ProviderName
from app.api.auth import current_user_session
from app.core.config import settings
from app.core.database import SessionLocal, get_db
from app.models.agent import AgentSession
from app.models.identity import User, UserSession
from app.schemas.order import PlaceOrderRequest
from app.services import checkout as checkout_svc

router = APIRouter(prefix="/api/agent", tags=["agent"])
logger = logging.getLogger(__name__)
NVIDIA_HARD_CEILING_RPM = 35


class SendMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)


class ApprovePreviewRequest(BaseModel):
    confirmation_id: str = Field(..., min_length=1, max_length=64)
    cart_version: int = Field(..., ge=1)
    profile_version: int = Field(..., ge=1)
    second_approval_challenge: str | None = Field(default=None, min_length=1, max_length=64)


def _api_key_for(provider: str) -> str:
    if provider == "gemini":
        return settings.gemini_api_key
    if provider == "nvidia":
        return settings.nvidia_api_key
    if provider == "openrouter":
        return settings.openrouter_api_key
    return ""


@lru_cache(maxsize=1)
def _nvidia_pacer(rpm: int) -> EvalRequestPacer:
    return EvalRequestPacer(rpm)


def _pacer_for(provider: str) -> EvalRequestPacer | None:
    if provider == "nvidia" and settings.llm_nvidia_rpm > 0:
        effective_rpm = min(settings.llm_nvidia_rpm, NVIDIA_HARD_CEILING_RPM)
        if settings.llm_nvidia_rpm > NVIDIA_HARD_CEILING_RPM:
            logger.warning(
                "llm_nvidia_rpm=%d capped to hard ceiling %d (below 40 RPM rolling limit)",
                settings.llm_nvidia_rpm,
                NVIDIA_HARD_CEILING_RPM,
            )
        return _nvidia_pacer(effective_rpm)
    return None


def _build_default_controller() -> AgentController:
    primary: ProviderConfig | None = None
    fallback_configs: list[ProviderConfig] = []
    if settings.llm_provider in PROVIDER_ENDPOINTS and settings.llm_model:
        primary = ProviderConfig(
            provider=cast(ProviderName, settings.llm_provider),
            model=settings.llm_model,
            api_key=_api_key_for(settings.llm_provider),
            eval_pacer=_pacer_for(settings.llm_provider),
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
    raw_chain = (settings.llm_fallback_chain or "").strip()
    if raw_chain:
        for entry in raw_chain.split(","):
            item = entry.strip()
            if ":" not in item:
                continue
            prov, model = item.split(":", 1)
            prov = prov.strip()
            model = model.strip()
            if prov in PROVIDER_ENDPOINTS and model:
                fallback_configs.append(
                    ProviderConfig(
                        provider=cast(ProviderName, prov),
                        model=model,
                        api_key=_api_key_for(prov),
                        eval_pacer=_pacer_for(prov),
                        timeout_seconds=settings.llm_timeout_seconds,
                        max_retries=0,
                    )
                )
    elif settings.llm_fallback_provider in PROVIDER_ENDPOINTS and settings.llm_fallback_model:
        fallback_configs.append(
            ProviderConfig(
                provider=cast(ProviderName, settings.llm_fallback_provider),
                model=settings.llm_fallback_model,
                api_key=_api_key_for(settings.llm_fallback_provider),
                eval_pacer=_pacer_for(settings.llm_fallback_provider),
                timeout_seconds=settings.llm_timeout_seconds,
                max_retries=0,
            )
        )
    return AgentController(
        primary_config=primary,
        fallback_configs=fallback_configs,
        max_tool_calls_per_turn=settings.mcp_max_tool_calls_per_turn,
    )


def _serialize_session(session: AgentSession) -> dict[str, Any]:
    return {
        "session_id": session.id,
        "state": session.state,
        "turn_count": session.turn_count,
        "pending_confirmation_id": session.pending_confirmation_id,
        "active_restrictions": json.loads(session.active_restrictions_json or "{}"),
        "referenced_ids": json.loads(session.referenced_ids_json or "{}"),
        "messages": [
            {
                "id": m.id,
                "turn_index": m.turn_index,
                "role": m.role,
                "content": m.content,
                "tool_call_id": m.tool_call_id,
            }
            for m in session.messages
        ],
        "tool_runs": [
            {
                "id": r.id,
                "turn_index": r.turn_index,
                "tool_name": r.tool_name,
                "arguments": json.loads(r.arguments_json or "{}"),
                "status": r.status,
                "result": json.loads(r.result_json or "{}"),
                "error_code": r.error_code,
                "latency_ms": r.latency_ms,
                "provider": r.provider,
                "model": r.model,
            }
            for r in session.tool_runs
        ],
    }


def _serialize_session_summary(session: AgentSession) -> dict[str, Any]:
    first_user = next(
        (m.content.strip() for m in session.messages if m.role == "user" and m.content.strip()),
        "",
    )
    title = (first_user[:52] + "…") if len(first_user) > 52 else (first_user or "New conversation")
    has_order = any(
        r.tool_name == "place_order" and r.status == "ok" for r in session.tool_runs
    )
    return {
        "session_id": session.id,
        "title": title,
        "state": session.state,
        "turn_count": session.turn_count,
        "pending_confirmation_id": session.pending_confirmation_id,
        "has_order": has_order,
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "updated_at": session.updated_at.isoformat() if session.updated_at else None,
    }


@router.get("/sessions")
def list_agent_sessions(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
    limit: int = Query(default=20, ge=1, le=50),
) -> list[dict[str, Any]]:
    user, _ = us
    rows = db.scalars(
        select(AgentSession)
        .where(AgentSession.user_id == user.id)
        .order_by(AgentSession.updated_at.desc())
        .limit(limit)
    ).all()
    return [_serialize_session_summary(s) for s in rows]


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_agent_session(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    user, _ = us
    session = create_session(db, user)
    return _serialize_session(session)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_agent_session(
    session_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> None:
    user, _ = us
    session = get_owned_session(db, user, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Agent session not found"},
        )
    db.delete(session)
    db.commit()


@router.get("/sessions/{session_id}")
def get_agent_session(
    session_id: str,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    user, _ = us
    session = get_owned_session(db, user, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Agent session not found"},
        )
    return _serialize_session(session)


@router.post("/sessions/{session_id}/messages")
async def send_agent_message(
    session_id: str,
    body: SendMessageRequest,
    request: Request,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    user, _ = us
    session = get_owned_session(db, user, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Agent session not found"},
        )
    auth_header = request.headers.get("authorization", "")
    bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
    internal_mcp_url = (
        settings.mcp_internal_url.strip()
        or f"http://127.0.0.1:{settings.app_port}{settings.mcp_path}"
    )
    mcp_client = StreamableHTTPMCPClient(
        mcp_url=internal_mcp_url,
        bearer_token=bearer,
        timeout_seconds=15.0,
    )
    controller = _build_default_controller()
    result = await controller.run_turn(db, session, mcp_client, body.message)
    return {
        "session_id": result.session_id,
        "turn_index": result.turn_index,
        "state": result.state,
        "reply": result.reply,
        "pending_confirmation_id": result.pending_confirmation_id,
        "active_restrictions": result.active_restrictions,
        "referenced_ids": result.referenced_ids,
        "tool_runs": result.tool_runs,
        "events": result.events,
        "terminated_reason": result.terminated_reason,
        "error": result.error,
    }


@router.post("/sessions/{session_id}/messages/stream")
async def stream_agent_message(
    session_id: str,
    body: SendMessageRequest,
    request: Request,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> StreamingResponse:
    """G1 SSE turn endpoint: streams live tool-call events and reply deltas."""
    user, _ = us
    session = get_owned_session(db, user, session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Agent session not found"},
        )
    user_id = user.id
    bind = db.get_bind()
    auth_header = request.headers.get("authorization", "")
    bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
    internal_mcp_url = (
        settings.mcp_internal_url.strip()
        or f"http://127.0.0.1:{settings.app_port}{settings.mcp_path}"
    )
    message_text = body.message
    # Release request-scoped DB session before holding the streaming response open.
    db.close()

    def _sse(event_name: str, data: dict[str, Any]) -> str:
        return f"event: {event_name}\ndata: {json.dumps(data, default=str)}\n\n"

    async def event_generator():
        queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

        async def _push(ev: dict[str, Any]) -> None:
            name = str(ev.get("event", "message"))
            payload = {k: v for k, v in ev.items() if k != "event"}
            await queue.put((name, payload))

        async def _run() -> None:
            try:
                with SessionLocal(bind=bind) as turn_db:
                    turn_user = turn_db.get(User, user_id)
                    if turn_user is None:
                        await queue.put(
                            ("error", {"code": "UNAUTHORIZED", "message": "User not found"})
                        )
                        return
                    turn_session = get_owned_session(turn_db, turn_user, session_id)
                    if turn_session is None:
                        await queue.put(
                            ("error", {"code": "NOT_FOUND", "message": "Agent session not found"})
                        )
                        return
                    await queue.put(
                        (
                            "turn_started",
                            {
                                "session_id": turn_session.id,
                                "turn_index": turn_session.turn_count + 1,
                            },
                        )
                    )
                    mcp_client = StreamableHTTPMCPClient(
                        mcp_url=internal_mcp_url,
                        bearer_token=bearer,
                        timeout_seconds=15.0,
                    )
                    controller = _build_default_controller()
                    result = await controller.run_turn(
                        turn_db,
                        turn_session,
                        mcp_client,
                        message_text,
                        on_event=_push,
                    )
                    await queue.put(
                        (
                            "turn_completed",
                            {
                                "session_id": result.session_id,
                                "turn_index": result.turn_index,
                                "state": result.state,
                                "reply": result.reply,
                                "pending_confirmation_id": result.pending_confirmation_id,
                                "active_restrictions": result.active_restrictions,
                                "referenced_ids": result.referenced_ids,
                                "tool_runs": result.tool_runs,
                                "events": result.events,
                                "terminated_reason": result.terminated_reason,
                                "error": result.error,
                            },
                        )
                    )
            except Exception as exc:
                await queue.put(
                    (
                        "error",
                        {
                            "code": "STREAM_ERROR",
                            "message": f"Assistant stream interrupted ({type(exc).__name__})",
                        },
                    )
                )
            finally:
                await queue.put(None)

        task = asyncio.create_task(_run())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                name, payload = item
                yield _sse(name, payload)
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/sessions/{session_id}/approve")
def approve_agent_preview(
    session_id: str,
    body: ApprovePreviewRequest,
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Authoritative UI button event tied to displayed confirmation_id and versions."""
    user, _ = us
    # Serialize writes to the pending approval so concurrent first requests share one challenge.
    session = db.scalar(
        select(AgentSession)
        .where(AgentSession.id == session_id, AgentSession.user_id == user.id)
        .with_for_update()
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "Agent session not found"},
        )
    if session.pending_confirmation_id != body.confirmation_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "CONFIRMATION_MISMATCH",
                "message": "Confirmation ID does not match this session's pending preview.",
            },
        )
    fresh = check_preview_freshness(
        db,
        user,
        body.confirmation_id,
        displayed_cart_version=body.cart_version,
        displayed_profile_version=body.profile_version,
    )
    if not fresh.ok or fresh.confirmation is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": fresh.code or "STALE_PREVIEW",
                "message": fresh.message or "Preview is no longer valid.",
            },
        )

    refs = json.loads(session.referenced_ids_json or "{}")
    snap = refs.get("pending_preview") if isinstance(refs.get("pending_preview"), dict) else {}
    conf = fresh.confirmation

    if conf.high_value_required:
        challenge = (
            snap.get("second_approval_challenge")
            if snap.get("confirmation_id") == conf.id
            else None
        )
        if body.second_approval_challenge is None:
            if not challenge:
                refs["pending_preview"] = record_first_high_value_approval(
                    snap, conf.id, session.turn_count
                )
                session.state = "HIGH_VALUE_PENDING"
                session.referenced_ids_json = json.dumps(refs)
                db.commit()
            return {
                "session_id": session.id,
                "state": "HIGH_VALUE_PENDING",
                "requires_second_approval": True,
                "confirmation_id": conf.id,
                "events": [
                    make_event(
                        "consent_required",
                        reason="HIGH_VALUE_SECOND_APPROVAL_REQUIRED",
                        confirmation_id=conf.id,
                    )
                ],
            }
        if body.second_approval_challenge != challenge:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "SECOND_APPROVAL_MISMATCH",
                    "message": "Review the high-value approval step again before confirming.",
                },
            )
        checkout_svc.approve_high_value(db, user, conf.id)

    order = checkout_svc.place_order(db, user, PlaceOrderRequest(confirmation_id=conf.id))
    session.state = "ORDER_PLACED"
    session.pending_confirmation_id = None
    refs.pop("pending_preview", None)
    refs["last_order_id"] = order.id
    session.referenced_ids_json = json.dumps(refs)
    db.commit()
    return {
        "session_id": session.id,
        "state": session.state,
        "requires_second_approval": False,
        "order": order.model_dump(mode="json"),
        "events": [make_event("order_status", order_id=order.id, status=order.status)],
    }
