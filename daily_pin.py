import base64
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from google import genai
from google.genai import types

HISTORY_FILE = Path("history.json")
DEFAULT_NICHE = (
    "minimalist aesthetic wall art, cozy botanical interior decor, "
    "and serene atmospheric landscapes"
)
DEFAULT_LINK = "https://artshoplk01-afk.github.io/aily-visuals-studio/"


def get_env(name: str, required: bool = True, default: str = "") -> str:
    value = os.getenv(name, default).strip()
    if required and not value:
        print(f"Missing required environment variable: {name}", file=sys.stderr)
        sys.exit(1)
    return value


def load_recent_titles(limit: int = 30) -> list[str]:
    if not HISTORY_FILE.exists():
        return []
    try:
        entries = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return [e.get("title", "") for e in entries[-limit:] if e.get("title")]
    except json.JSONDecodeError:
        return []


def save_history(entry: dict) -> None:
    entries = []
    if HISTORY_FILE.exists():
        try:
            entries = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            entries = []
    entries.append(entry)
    HISTORY_FILE.write_text(
        json.dumps(entries[-200:], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def generate_daily_concept(client: genai.Client, niche: str, recent_titles: list[str]) -> dict:
    """Use Gemini to invent a fresh, non-repeating Pinterest Pin concept."""
    avoid_text = ", ".join(recent_titles) if recent_titles else "None yet"
    instruction = (
        f"Create one fresh, scroll-stopping Pinterest Pin concept in this niche: {niche}.\n"
        f"Avoid repeating or closely copying these recent titles: {avoid_text}.\n"
        "Return valid JSON with exactly these 4 string keys:\n"
        "- title: catchy Pinterest title (max 90 chars)\n"
        "- description: engaging Pinterest description with 3-5 relevant hashtags (max 500 chars)\n"
        "- alt_text: clear accessibility description of the image (max 300 chars)\n"
        "- prompt: rich, vivid vertical 2:3 image generation prompt (no text overlays, no watermarks)"
    )
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=instruction,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.95,
        ),
    )
    data = json.loads(response.text)
    for key in ("title", "description", "alt_text", "prompt"):
        if not data.get(key):
            raise RuntimeError(f"Gemini concept JSON missing key: {key}")
    return data


def generate_pin_image_b64(client: genai.Client, prompt: str) -> str:
    """Generate a 2:3 vertical 2K JPEG image using Gemini Nano Banana 2.1."""
    interaction = client.interactions.create(
        model="gemini-nano-banana-2.1",
        input=prompt,
        response_format={
            "type": "image",
            "mime_type": "image/jpeg",
            "aspect_ratio": "2:3",
            "image_size": "2K",
        },
    )
    if not interaction.output_image or not interaction.output_image.data:
        raise RuntimeError("Gemini Nano Banana 2.1 did not return an image.")
    return interaction.output_image.data


def refresh_pinterest_access_token(
    base_url: str, app_id: str, app_secret: str, refresh_token: str
) -> str:
    """Exchange a Pinterest OAuth 2.0 refresh token for a fresh access token."""
    basic_auth = base64.b64encode(f"{app_id}:{app_secret}".encode("utf-8")).decode("utf-8")
    resp = requests.post(
        f"{base_url}/oauth/token",
        headers={
            "Authorization": f"Basic {basic_auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def publish_pin(
    base_url: str,
    access_token: str,
    board_id: str,
    image_b64: str,
    concept: dict,
    link: str,
) -> dict:
    """Publish an image Pin to Pinterest API v5."""
    payload = {
        "board_id": board_id,
        "title": concept["title"][:100],
        "description": concept["description"][:800],
        "alt_text": concept["alt_text"][:500],
        "media_source": {
            "source_type": "image_base64",
            "content_type": "image/jpeg",
            "data": image_b64,
        },
    }
    if link:
        payload["link"] = link

    resp = requests.post(
        f"{base_url}/pins",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()


def main() -> None:
    get_env("GEMINI_API_KEY")
    niche = get_env("PIN_NICHE", required=False, default=DEFAULT_NICHE)
    link = get_env("PIN_LINK", required=False, default=DEFAULT_LINK)
    env_mode = get_env("PINTEREST_ENV", required=False, default="sandbox").lower()
    base_url = (
        "https://api.pinterest.com/v5"
        if env_mode == "production"
        else "https://api-sandbox.pinterest.com/v5"
    )

    board_id = get_env("PINTEREST_BOARD_ID")
    direct_token = get_env("PINTEREST_ACCESS_TOKEN", required=False)

    if direct_token:
        access_token = direct_token
    else:
        app_id = get_env("PINTEREST_APP_ID")
        app_secret = get_env("PINTEREST_APP_SECRET")
        refresh_token = get_env("PINTEREST_REFRESH_TOKEN")
        access_token = refresh_pinterest_access_token(
            base_url, app_id, app_secret, refresh_token
        )

    client = genai.Client()
    recent_titles = load_recent_titles()

    print("1/3 Inventing today's Pin concept with Gemini...")
    concept = generate_daily_concept(client, niche, recent_titles)
    print(f"    Title: {concept['title']}")

    print("2/3 Generating 2:3 vertical image with Nano Banana 2.1...")
    image_b64 = generate_pin_image_b64(client, concept["prompt"])

    print(f"3/3 Publishing Pin to Pinterest ({env_mode})...")
    result = publish_pin(base_url, access_token, board_id, image_b64, concept, link)
    pin_id = result.get("id", "unknown")
    print(f"Published Pin ID: {pin_id}")

    save_history(
        {
            "date": datetime.now(timezone.utc).isoformat(),
            "env": env_mode,
            "pin_id": pin_id,
            "title": concept["title"],
            "prompt": concept["prompt"],
        }
    )


if __name__ == "__main__":
    main()