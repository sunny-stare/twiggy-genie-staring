"""Check the deployment without logging tokens or using real customer data."""

import argparse
import time
from urllib.parse import urlsplit

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    args = parser.parse_args()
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

        response = client.get("/mcp")
        if response.status_code != 401:
            raise SystemExit("Unauthenticated /mcp did not return 401")
        response = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
        )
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
