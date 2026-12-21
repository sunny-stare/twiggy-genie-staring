"""FastAPI application entrypoint with health, eval token, and authenticated /mcp prototype."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.security import create_access_token, decode_access_token
from app.mcp.registry import REQUIRED_TOOLS, prototype_ping

app = FastAPI(title="Twiggy Genie API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def require_bearer_user(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Missing Bearer token"},
        )
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Empty Bearer token"},
        )
    try:
        return decode_access_token(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Invalid or expired token"},
        ) from exc


class EvalTokenRequest(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int | None = Field(default=500, ge=0)


class EvalTokenResponse(BaseModel):
    token: str


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.1.0"}


@app.post("/api/eval/token", response_model=EvalTokenResponse)
def issue_eval_token(payload: EvalTokenRequest) -> EvalTokenResponse:
    """M0.3 prototype: mints a fresh isolated subject token per call (DB persistence in M1.1)."""
    user_id = f"eval-{uuid.uuid4().hex}"
    token = create_access_token(
        subject=user_id,
        extra={
            "scope": "eval",
            "diet": payload.diet,
            "allergens": [a.strip().lower() for a in payload.allergens if a.strip()],
            "city": payload.city.strip(),
            "budget": payload.budget,
        },
        minutes=settings.eval_token_expire_minutes,
    )
    return EvalTokenResponse(token=token)


@app.get("/mcp")
def mcp_info(
    claims: Annotated[dict[str, Any], Depends(require_bearer_user)],
) -> dict[str, Any]:
    """Authenticated /mcp prototype discovery endpoint (Streamable HTTP MCP SDK wired in M2.3)."""
    return {
        "protocol": "mcp",
        "path": settings.mcp_path,
        "tools": list(REQUIRED_TOOLS),
        "probe": prototype_ping(owner_id=str(claims["sub"])),
    }
