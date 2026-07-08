"""Tiny terminal client: `stewtrader "buy 0.1 EURUSD sl 1.085"` — shows the
parsed order and asks y/n before confirming."""

import argparse
import json
import os
import sys

import httpx


def main():
    parser = argparse.ArgumentParser(prog="stewtrader")
    parser.add_argument("instruction", nargs="+", help="natural-language trading instruction")
    parser.add_argument("--url", default=os.environ.get("STEWTRADER_URL", "http://localhost:8080"))
    parser.add_argument("--yes", action="store_true", help="auto-confirm without prompting")
    args = parser.parse_args()

    headers = {}
    if api_key := os.environ.get("STEWTRADER_API_KEY", ""):
        headers["x-api-key"] = api_key

    with httpx.Client(base_url=args.url, headers=headers, timeout=120) as client:
        resp = client.post("/instruct", json={"instruction": " ".join(args.instruction)})
        resp.raise_for_status()
        body = resp.json()
        print(json.dumps(body, indent=2))

        if body["status"] != "needs_confirmation":
            return
        if not args.yes:
            answer = input(f"\nExecute: {body['summary']}? [y/N] ").strip().lower()
            if answer != "y":
                print("aborted (confirmation will expire on its own)")
                sys.exit(1)
        resp = client.post(f"/confirm/{body['confirmation_id']}")
        resp.raise_for_status()
        print(json.dumps(resp.json(), indent=2))


if __name__ == "__main__":
    main()
