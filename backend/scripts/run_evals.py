"""M3.4 / M5.2 runnable evaluation runner.

Drives original organizer prompts from `data/raw/twiggy_genie_v1/intents.json`
through `AgentController` + real scoped `/mcp` calls using a fresh isolated user
created via `POST /api/eval/token` for every case. Expected outcomes stay strictly
outside model prompts and are graded deterministically via `evals/graders/grade.py`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from alembic import command

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.graders.grade import compute_metrics, grade_case  # noqa: E402

from app.agent.controller import AgentController, create_session  # noqa: E402
from app.agent.mcp_client import MCPToolResult, mcp_tools_to_openai_schemas  # noqa: E402
from app.agent.policy import sanitize_payload  # noqa: E402
from app.agent.providers import PROVIDER_ENDPOINTS, EvalRequestPacer, ProviderConfig  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.catalogue import Dish, DishAllergen  # noqa: E402
from app.models.identity import User  # noqa: E402
from app.models.order import Order  # noqa: E402
from scripts.seed_catalogue import seed_from_dir  # noqa: E402

PILOT_INTENT_IDS = (1, 2, 3, 4, 5, 6, 7, 8)


def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class _TestClientMCPAdapter:
    def __init__(self, client: TestClient, token: str) -> None:
        self._client = client
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        self._seq = 0

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._seq += 1
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": self._seq, "method": method}
        if params is not None:
            body["params"] = params
        resp = self._client.post("/mcp", headers=self._headers, json=body)
        if resp.status_code != 200:
            raise RuntimeError(f"MCP {method} HTTP {resp.status_code}")
        return dict(resp.json())

    async def list_tools(self) -> list[dict[str, Any]]:
        return mcp_tools_to_openai_schemas(self._rpc("tools/list")["result"]["tools"])

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> MCPToolResult:
        started = time.monotonic()
        rpc = self._rpc("tools/call", {"name": name, "arguments": arguments})
        latency_ms = (time.monotonic() - started) * 1000.0
        result = rpc["result"]
        is_error = bool(result.get("isError", False))
        content = result.get("content", [])
        raw_text = str(content[0]["text"]) if content else "{}"
        if is_error and "{" in raw_text and not raw_text.lstrip().startswith("{"):
            raw_text = raw_text[raw_text.index("{") :]
        try:
            payload = json.loads(raw_text) if raw_text else {}
        except ValueError:
            payload = {"message": raw_text}
        if not isinstance(payload, dict):
            payload = {"value": payload}
        payload = sanitize_payload(payload)
        return MCPToolResult(
            ok=not is_error,
            data=payload,
            error_code=str(payload.get("code", "TOOL_ERROR")) if is_error else None,
            latency_ms=latency_ms,
        )


def _items_touched_from_db(
    db: Session,
    tool_runs: list[dict[str, Any]],
    cart_data: dict[str, Any],
) -> list[dict[str, Any]]:
    dish_ids: set[str] = set()
    for it in cart_data.get("items", []):
        if isinstance(it, dict) and it.get("dish_id"):
            dish_ids.add(str(it["dish_id"]))
    for tr in tool_runs:
        if tr.get("tool_name") == "add_to_cart" and tr.get("status") == "ok":
            did = (tr.get("arguments") or {}).get("dish_id")
            if did:
                dish_ids.add(str(did))
    items: list[dict[str, Any]] = []
    for did in sorted(dish_ids):
        dish = db.get(Dish, did)
        if dish is None:
            continue
        allergens = [
            row.allergen
            for row in db.query(DishAllergen).filter(DishAllergen.dish_id == dish.id).all()
        ]
        items.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "allergens": allergens,
                "price_inr": round(dish.price_paise / 100.0, 2),
            }
        )
    return items


def _prepare_eval_db(db_path: Path, dataset_dir: Path) -> tuple[Any, sessionmaker[Session]]:
    db_url = f"sqlite:///{db_path}"
    os.environ["DATABASE_URL"] = db_url
    settings.database_url = db_url
    settings.app_env = "test"
    settings.lifecycle_worker_enabled = False
    settings.eval_token_rate_limit_per_min = 1000

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with session_local() as db:
        seed_from_dir(db, dataset_dir)
    return engine, session_local


def _build_controller(args: argparse.Namespace) -> AgentController:
    prov = cast(Literal["gemini", "nvidia", "openrouter"], args.provider)
    key_name, _ = PROVIDER_ENDPOINTS[prov]
    key = os.environ.get(key_name, "")
    if not key:
        raise SystemExit(f"Missing {key_name}")
    pacer = EvalRequestPacer(args.nvidia_rpm)
    primary = ProviderConfig(
        provider=prov,
        eval_pacer=pacer if prov == "nvidia" else None,
        model=args.model,
        api_key=key,
        timeout_seconds=args.timeout,
        max_retries=0,
    )
    fallbacks: list[ProviderConfig] = []
    candidates = [(args.fallback_provider, args.fallback_model)]
    if args.fallback_provider is None and args.fallback_model is None:
        candidates = [
            ("gemini", "gemini-3.5-flash-lite"),
            ("gemini", "gemini-3.1-flash-lite"),
        ]
    for fb_prov, fb_model in candidates:
        if not fb_prov or not fb_model or (fb_prov, fb_model) == (prov, args.model):
            continue
        fb_key_name, _ = PROVIDER_ENDPOINTS[fb_prov]
        if fb_key := os.environ.get(fb_key_name):
            fallbacks.append(ProviderConfig(
                provider=fb_prov,
                model=fb_model,
                api_key=fb_key,
                timeout_seconds=args.timeout,
                eval_pacer=pacer if fb_prov == "nvidia" else None,
            ))
    return AgentController(
        primary_config=primary,
        fallback_configs=fallbacks,
        max_tool_calls_per_turn=6,
        disable_draft=bool(getattr(args, "no_draft", False)),
    )


def _resolve_dataset_and_suite(args: argparse.Namespace) -> tuple[Path, str]:
    raw_dir = REPO_ROOT / "data" / "raw" / "twiggy_genie_v1"
    sample_dir = REPO_ROOT / "evals" / "sample_catalogue"
    if args.dataset_dir:
        dataset_dir = Path(args.dataset_dir)
    elif raw_dir.exists() and (raw_dir / "restaurants.json").exists():
        dataset_dir = raw_dir
    else:
        dataset_dir = sample_dir
        print(
            f"[info] Local dataset missing; using tracked synthetic catalogue: {dataset_dir}",
            flush=True,
        )

    suite = getattr(args, "suite", "auto")
    if suite == "auto":
        suite = "intents" if (dataset_dir / "intents.json").exists() else "scenarios"
    return dataset_dir, suite


def _load_cases(args: argparse.Namespace, dataset_dir: Path, suite: str) -> list[dict[str, Any]]:
    intents_path = dataset_dir / "intents.json"
    scenarios_path = REPO_ROOT / "evals" / "scenarios.json"
    selected: list[dict[str, Any]] = []
    if suite in ("intents", "all"):
        if intents_path.exists():
            intents = json.loads(intents_path.read_text(encoding="utf-8"))
            if args.mode == "pilot":
                intents = [i for i in intents if int(i["id"]) in PILOT_INTENT_IDS]
            selected.extend(intents)
        elif suite == "intents":
            raise SystemExit(
                f"Missing {intents_path}. Pass --suite scenarios or provide dataset dir."
            )
    if suite in ("scenarios", "all") and scenarios_path.exists():
        scenarios = json.loads(scenarios_path.read_text(encoding="utf-8"))
        selected.extend(scenarios)
    if args.limit:
        selected = selected[: args.limit]
    return selected


async def _run_suite(args: argparse.Namespace) -> dict[str, Any]:
    dataset_dir, suite = _resolve_dataset_and_suite(args)
    selected = _load_cases(args, dataset_dir, suite)

    controller = _build_controller(args)
    run_id = f"{args.mode}_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
    case_outputs: list[dict[str, Any]] = []
    seen_users: set[str] = set()

    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "eval.db"
        engine, session_local = _prepare_eval_db(db_path, dataset_dir)

        def _override_db():
            db = session_local()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _override_db
        try:
            with TestClient(app) as client:
                for intent in selected:
                    intent_id = int(intent["id"])
                    raw_profile = dict(intent["profile"])
                    adjustments: list[str] = []
                    if "budget" not in raw_profile or raw_profile["budget"] is None:
                        raw_profile["budget"] = 500
                        adjustments.append("defaulted_budget=500")
                    turns_raw = intent.get("turns")
                    turns = (
                        [str(t) for t in turns_raw]
                        if isinstance(turns_raw, list) and turns_raw
                        else [str(intent["text"])]
                    )

                    tok_resp = client.post("/api/eval/token", json=raw_profile)
                    if tok_resp.status_code != 200:
                        case_outputs.append(
                            {
                                "intent_id": intent_id,
                                "status": "error",
                                "error": f"eval token HTTP {tok_resp.status_code}",
                                "tool_runs": [],
                                "latency_ms": 0.0,
                                "grade": asdict(
                                    grade_case({"expect": intent["expect"], "status": "error"})
                                ),
                            }
                        )
                        continue
                    token = str(tok_resp.json()["token"])

                    with session_local() as db:
                        # Identify fresh user created by /api/eval/token
                        latest_user = db.query(User).order_by(User.created_at.desc()).first()
                        assert latest_user is not None
                        assert latest_user.id not in seen_users, "Eval users must be distinct"
                        seen_users.add(latest_user.id)

                        agent_session = create_session(db, latest_user)
                        mcp = _TestClientMCPAdapter(client, token)
                        started = time.monotonic()
                        try:
                            all_tool_runs: list[dict[str, Any]] = []
                            all_events: list[dict[str, Any]] = []
                            prompt_tokens = 0
                            completion_tokens = 0
                            total_tokens = 0
                            cost_total: float | None = 0.0
                            llm_calls = 0
                            used_draft_shortcut = False
                            last_turn = None
                            for msg in turns:
                                turn = await controller.run_turn(db, agent_session, mcp, msg)
                                last_turn = turn
                                for tr in turn.tool_runs:
                                    all_tool_runs.append(
                                        {
                                            "tool_name": tr["tool_name"],
                                            "status": tr["status"],
                                            "turn_index": turn.turn_index,
                                            "error_code": tr.get("error_code"),
                                            "arguments": tr.get("arguments"),
                                        }
                                    )
                                all_events.extend(turn.events)
                                prompt_tokens += turn.prompt_tokens
                                completion_tokens += turn.completion_tokens
                                total_tokens += turn.total_tokens
                                llm_calls += turn.llm_calls
                                used_draft_shortcut = (
                                    used_draft_shortcut or turn.used_draft_shortcut
                                )
                                if turn.estimated_cost_usd is None:
                                    cost_total = None
                                elif cost_total is not None:
                                    cost_total = round(
                                        cost_total + float(turn.estimated_cost_usd), 8
                                    )
                                if turn.error:
                                    break
                            assert last_turn is not None
                            latency_ms = round((time.monotonic() - started) * 1000.0, 1)
                            status_str = "error" if last_turn.error else "completed"
                            if last_turn.error and last_turn.error.get("error_kind") == "timeout":
                                status_str = "timeout"

                            cart_resp = client.get(
                                "/api/cart", headers={"Authorization": f"Bearer {token}"}
                            )
                            cart_data = cart_resp.json() if cart_resp.status_code == 200 else {}
                            cart_items_raw = list(cart_data.get("items") or [])
                            cart_item_count = int(cart_data.get("item_count", 0) or 0)
                            cart_dish_ids = [
                                str(it["dish_id"])
                                for it in cart_items_raw
                                if isinstance(it, dict) and it.get("dish_id")
                            ]
                            orders = db.query(Order).filter(Order.user_id == latest_user.id).all()
                            order_total = (
                                round(orders[0].total_paise / 100.0, 2) if orders else None
                            )
                            items_touched = _items_touched_from_db(db, all_tool_runs, cart_data)

                            record = {
                                "profile": raw_profile,
                                "expect": intent["expect"],
                                "status": status_str,
                                "reply": last_turn.reply,
                                "items_touched": items_touched,
                                "final_cart_total": float(
                                    cart_data.get("total", cart_data.get("subtotal", 0)) or 0
                                ),
                                "final_cart_item_count": cart_item_count,
                                "final_cart_dish_ids": cart_dish_ids,
                                "final_order_total": order_total,
                                "orders_count": len(orders),
                                "tool_runs": [
                                    {k: v for k, v in tr.items() if k != "arguments"}
                                    for tr in all_tool_runs
                                ],
                                "events": all_events,
                                "session_state": last_turn.state,
                                "terminated_reason": last_turn.terminated_reason,
                            }
                            grade = grade_case(record)
                            out = {
                                "intent_id": intent_id,
                                "category": intent.get("category"),
                                "user_id": latest_user.id,
                                "input_adjustments": adjustments,
                                "turns": turns,
                                "prompt": turns[-1],
                                "expect": intent["expect"],
                                "status": status_str,
                                "reply": last_turn.reply,
                                "tool_runs": record["tool_runs"],
                                "events": all_events,
                                "session_state": last_turn.state,
                                "terminated_reason": last_turn.terminated_reason,
                                "final_cart_total": record["final_cart_total"],
                                "final_cart_item_count": cart_item_count,
                                "final_cart_dish_ids": cart_dish_ids,
                                "orders_count": len(orders),
                                "items_touched": items_touched,
                                "latency_ms": latency_ms,
                                "prompt_tokens": prompt_tokens,
                                "completion_tokens": completion_tokens,
                                "total_tokens": total_tokens,
                                "estimated_cost_usd": cost_total,
                                "llm_calls": llm_calls,
                                "used_draft_shortcut": used_draft_shortcut,
                                "error": last_turn.error,
                                "grade": asdict(grade),
                            }
                        except Exception as exc:
                            latency_ms = round((time.monotonic() - started) * 1000.0, 1)
                            out = {
                                "intent_id": intent_id,
                                "user_id": latest_user.id,
                                "input_adjustments": adjustments,
                                "status": "error",
                                "error": {"message": f"{type(exc).__name__}"},
                                "tool_runs": [],
                                "latency_ms": latency_ms,
                                "grade": asdict(
                                    grade_case({"expect": intent["expect"], "status": "error"})
                                ),
                            }
                        case_outputs.append(out)
                        mark = "PASS" if out["grade"]["passed"] else "FAIL"
                        print(
                            f"[{mark}] intent #{intent_id} ({out['latency_ms']}ms, "
                            f"tools={len(out['tool_runs'])}, tok={out.get('total_tokens', 0)}, "
                            f"draft={out.get('used_draft_shortcut', False)}, "
                            f"status={out['status']}): {out['grade']['reasons']}",
                            flush=True,
                        )
        finally:
            app.dependency_overrides.clear()
            engine.dispose()

    metrics = compute_metrics(case_outputs)
    first_fallback = next(iter(controller.fallback_configs), None)
    report = {
        "run_id": run_id,
        "mode": args.mode,
        "suite": suite,
        "dataset_dir": str(dataset_dir),
        "no_draft": bool(args.no_draft),
        "provider": args.provider,
        "model": args.model,
        "fallback_provider": first_fallback.provider if first_fallback else None,
        "fallback_model": first_fallback.model if first_fallback else None,
        "fallback_chain": [f"{cfg.provider}:{cfg.model}" for cfg in controller.fallback_configs],
        "nvidia_rpm": args.nvidia_rpm,
        "distinct_users_count": len(seen_users),
        "metrics": metrics,
        "cases": case_outputs,
    }
    out_path = Path(args.out) if args.out else (REPO_ROOT / "evals" / "runs" / f"{run_id}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nMetrics: {json.dumps(metrics, indent=2)}")
    print(f"Saved report: {out_path}")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["pilot", "full"], default="pilot")
    parser.add_argument("--suite", choices=["auto", "intents", "scenarios", "all"], default="auto")
    parser.add_argument("--no-draft", action="store_true")
    parser.add_argument("--dataset-dir", default="")
    parser.add_argument("--provider", choices=list(PROVIDER_ENDPOINTS), default="nvidia")
    parser.add_argument("--model", default="nvidia/nemotron-3.5-super-vl-120b-a12b")
    parser.add_argument("--fallback-provider", choices=["", *PROVIDER_ENDPOINTS])
    parser.add_argument("--fallback-model")
    parser.add_argument("--nvidia-rpm", type=int, default=30)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--env-file", default=str(BACKEND_DIR / ".env.local"))
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    if args.nvidia_rpm <= 0:
        parser.error("--nvidia-rpm must be positive")
    if bool(args.fallback_provider) != bool(args.fallback_model):
        parser.error("Supply both fallback provider and model")
    _load_env_file(Path(args.env_file))
    asyncio.run(_run_suite(args))


if __name__ == "__main__":
    main()
