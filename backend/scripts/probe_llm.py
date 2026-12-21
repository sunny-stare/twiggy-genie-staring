"""Run one synthetic inference on a model covered by the account's free allowance."""

import argparse
import os
import time

import httpx

PROVIDERS = {
    "gemini": (
        "GEMINI_API_KEY",
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    ),
    "nvidia": ("NVIDIA_API_KEY", "https://integrate.api.nvidia.com/v1/chat/completions"),
    "openrouter": ("OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/chat/completions"),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=PROVIDERS)
    parser.add_argument("model", help="Exact model ID confirmed for the account's free allowance")
    args = parser.parse_args()

    if args.provider == "openrouter" and not args.model.endswith(":free"):
        parser.error("Use an exact OpenRouter model ID ending in :free.")
    key_name, endpoint = PROVIDERS[args.provider]
    key = os.environ.get(key_name)
    if not key:
        parser.error(f"Set {key_name} in the current secret environment.")

    started = time.monotonic()
    try:
        response = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": args.model,
                "messages": [{"role": "user", "content": "Reply with the single word READY."}],
                "max_tokens": 32,
            },
            timeout=30,
        )
        response.raise_for_status()
        result = response.json()
        content = result["choices"][0]["message"]["content"]
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as error:
        detail = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else (
            type(error).__name__
        )
        raise SystemExit(f"{args.provider} probe failed ({detail})") from None

    if not isinstance(content, str) or content.strip().rstrip(".") != "READY":
        raise SystemExit(f"{args.provider} returned an unexpected completion")
    print(f"{args.provider} {args.model}: passed in {time.monotonic() - started:.2f}s")


if __name__ == "__main__":
    main()
