"""Check the deployment without logging tokens or using real customer data."""

import argparse
import os
import time
from urllib.parse import urlsplit

import httpx

SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "content-security-policy": "frame-ancestors 'none'",
    "strict-transport-security": "max-age=31536000",
}


def check_security_headers(response: httpx.Response) -> None:
    for name, expected in SECURITY_HEADERS.items():
        if expected not in response.headers.get(name, ""):
            raise SystemExit(f"{response.url.path}: missing or invalid {name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--expect-eval-token", action="store_true")
    parser.add_argument("--public-only", action="store_true")
    args = parser.parse_args()
    if args.public_only and not args.production:
        parser.error("--public-only requires --production")
    if args.public_only and args.expect_eval_token:
        parser.error("--expect-eval-token requires authenticated checks")
    url = urlsplit(args.url)
    if url.scheme != "https" and not (
        url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1"}
    ):
        parser.error("Use HTTPS for public deployments.")

    with httpx.Client(base_url=args.url, timeout=90) as client:
        started = time.monotonic()
        response = client.get("/health")
        response.raise_for_status()
        if response.json().get("status") != "ok":
            raise SystemExit("Unexpected health response")
        print(f"Health endpoint reached in {time.monotonic() - started:.2f}s")

        if args.production:
            check_security_headers(response)
            page = client.get("/")
            page.raise_for_status()
            check_security_headers(page)
            print("Caddy security headers passed for the SPA and health API")

        response = client.get("/mcp")
        if response.status_code != 401:
            raise SystemExit("Unauthenticated /mcp did not return 401")
        response = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
        )
        expected = 404 if args.production and not args.expect_eval_token else 200
        if response.status_code != expected:
            raise SystemExit(
                f"Evaluation token route returned {response.status_code}, expected {expected}"
            )
        if response.status_code == 404:
            email = os.environ.get("SMOKE_EMAIL")
            password = os.environ.get("SMOKE_PASSWORD")
            if args.public_only:
                print("Production eval gate passed (public checks only)")
                return
            if not email or not password:
                raise SystemExit("Set SMOKE_EMAIL and SMOKE_PASSWORD for authenticated checks")
            response = client.post("/api/auth/login", json={"email": email, "password": password})
        response.raise_for_status()
        headers = {"Authorization": f"Bearer {response.json()['token']}"}
        try:
            response = client.get("/mcp", headers=headers)
            response.raise_for_status()
            result = response.json()
            if result.get("path") != "/mcp" or not (
                result.get("tools") and result.get("probe", {}).get("ok")
            ):
                raise SystemExit("Unexpected /mcp prototype response")
            print("Authenticated /mcp discovery and prototype probe passed")

            if args.production:
                response = client.post(
                    "/mcp",
                    headers={**headers, "Accept": "application/json, text/event-stream"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                )
                response.raise_for_status()
                if not response.json().get("result", {}).get("tools"):
                    raise SystemExit("MCP tools/list returned no tools")
                print("Authenticated Streamable HTTP MCP tools/list passed")

            with client.stream("GET", "/api/ops/stream", headers=headers) as stream:
                stream.raise_for_status()
                if not stream.headers.get("content-type", "").startswith("text/event-stream"):
                    raise SystemExit("Unexpected stream content type")
                events = [(line, time.monotonic()) for line in stream.iter_lines() if line]
            if [line for line, _ in events] != [
                'data: {"probe":"start"}',
                'data: {"probe":"done"}',
            ]:
                raise SystemExit("Unexpected streaming response")
            gap = events[1][1] - events[0][1]
            if gap < 0.5:
                raise SystemExit("Proxy appears to buffer events")
            print(f"Two SSE events arrived {gap:.2f}s apart")
        finally:
            client.post("/api/auth/logout", headers=headers).raise_for_status()


if __name__ == "__main__":
    main()
