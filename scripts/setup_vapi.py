"""
CLI script to create or update the Vapi Assistant & custom tools for this salon.

Usage:
    python -m scripts.setup_vapi --server-url https://<your-public-host>/vapi/webhook
"""
import argparse
import asyncio
import sys

from app.config import get_settings
from app.services.vapi_service import sync_vapi_assistant


async def main() -> int:
    settings = get_settings()
    default_url = (
        f"{settings.public_base_url.rstrip('/')}/vapi/webhook"
        if settings.public_base_url
        else ""
    )

    parser = argparse.ArgumentParser(description="Create or update the Vapi Voice Receptionist assistant.")
    parser.add_argument(
        "--server-url",
        default=default_url,
        help="Public HTTPS URL to /vapi/webhook (e.g. https://abc.ngrok-free.app/vapi/webhook)",
    )
    parser.add_argument(
        "--assistant-id",
        default="",
        help="Existing Vapi Assistant ID to update (defaults to VAPI_ASSISTANT_ID in .env)",
    )
    args = parser.parse_args()

    if not args.server_url:
        print("Error: --server-url (or PUBLIC_BASE_URL in .env) is required.", file=sys.stderr)
        return 1

    try:
        assistant = await sync_vapi_assistant(
            server_url=args.server_url,
            assistant_id=args.assistant_id or None,
        )
    except Exception as exc:
        print(f"Failed to sync Vapi assistant: {exc}", file=sys.stderr)
        return 1

    assistant_id = assistant.get("id", "")
    print("Vapi Assistant synced successfully!")
    print(f"  Assistant ID : {assistant_id}")
    print(f"  Name         : {assistant.get('name')}")
    print(f"  Webhook URL  : {args.server_url}")
    if assistant_id and assistant_id != settings.vapi_assistant_id:
        print(f"\nAdd this to your .env:\n  VAPI_ASSISTANT_ID={assistant_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
