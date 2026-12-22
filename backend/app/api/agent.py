"""M3.2 owner-scoped REST endpoints for Genie agent sessions and turns."""

from __future__ import annotations

import json
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agent.controller import AgentController, create_session, get_owned_session
from app.agent.mcp_client import StreamableHTTPMCPClient
from app.agent.providers import PROVIDER_ENDPOINTS, ProviderConfig, ProviderName
from app.api.auth import current_user_session
from app.core.config import settings
from app.core.database import get_db
from app.models.agent import AgentSession
from app.models.identity import User, UserSession

router = APIRouter(prefix="/api/agent", tags=["agent"])


class SendMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)


def _api_key_for(provider: str) -> str:
    if provider == "gemini":
        return settings.gemini_api_key
    if provider == "nvidia":
        return settings.nvidia_api_key
    if provider == "openrouter":
        return settings.openrouter_api_key
    return ""


def _build_default_controller() -> AgentController:
    primary: ProviderConfig | None = None
    fallback: ProviderConfig | None = None
    if settings.llm_provider in PROVIDER_ENDPOINTS and settings.llm_model:
        primary = ProviderConfig(
            provider=cast(ProviderName, settings.llm_provider),
            model=settings.llm_model,
            api_key=_api_key_for(settings.llm_provider),
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
    if settings.llm_fallback_provider in PROVIDER_ENDPOINTS and settings.llm_fallback_model:
        fallback = ProviderConfig(
            provider=cast(ProviderName, settings.llm_fallback_provider),
            model=settings.llm_fallback_model,
            api_key=_api_key_for(settings.llm_fallback_provider),
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=0,
        )
    return AgentController(
        primary_config=primary,
        fallback_config=fallback,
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


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
def create_agent_session(
    us: Annotated[tuple[User, UserSession], Depends(current_user_session)],
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    user, _ = us
    session = create_session(db, user)
    return _serialize_session(session)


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
    base_url = str(request.base_url).rstrip("/")
    mcp_client = StreamableHTTPMCPClient(
        mcp_url=f"{base_url}{settings.mcp_path}",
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
        "terminated_reason": result.terminated_reason,
        "error": result.error,
    }
