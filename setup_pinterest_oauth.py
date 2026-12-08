"""
One-time Pinterest OAuth 2.0 helper script for AuraArt Scheduler.

Run locally on your computer:
    pip install requests
    python setup_pinterest_oauth.py

Make sure `http://localhost:8080/callback` is added under Redirect URIs
in your Pinterest Developer app's Configure tab before running.
"""

import base64
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests

REDIRECT_URI = "http://localhost:8080/callback"
SCOPES = "boards:read,boards:write,pins:read,pins:write"

auth_code_holder = {"code": None, "error": None}


class CallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/callback":
            self.send_response(404)
            self.end_headers()
            return

        params = urllib.parse.parse_qs(parsed.query)
        auth_code_holder["code"] = params.get("code", [None])[0]
        auth_code_holder["error"] = params.get("error", [None])[0]

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        if auth_code_holder["code"]:
            self.wfile.write(
                b"<h2>Authorization complete!</h2><p>You can close this tab and return to your terminal.</p>"
            )
        else:
            self.wfile.write(
                b"<h2>Authorization failed.</h2><p>Return to your terminal for details.</p>"
            )

    def log_message(self, format, *args):
        return  # Keep terminal output clean


def main() -> None:
    print("=== Pinterest OAuth 2.0 Setup Helper ===\n")
    env_choice = input("Environment? Type 'sandbox' or 'production' [sandbox]: ").strip().lower()
    env_mode = "production" if env_choice == "production" else "sandbox"
    api_base = (
        "https://api.pinterest.com/v5"
        if env_mode == "production"
        else "https://api-sandbox.pinterest.com/v5"
    )

    app_id = input("Enter your Pinterest App ID: ").strip()
    app_secret = input("Enter your Pinterest App Secret: ").strip()

    auth_url = (
        "https://www.pinterest.com/oauth/?"
        + urllib.parse.urlencode(
            {
                "client_id": app_id,
                "redirect_uri": REDIRECT_URI,
                "response_type": "code",
                "scope": SCOPES,
            }
        )
    )

    print("\nOpening Pinterest login in your browser...")
    print(f"If it does not open automatically, visit:\n{auth_url}\n")
    webbrowser.open(auth_url)

    server = HTTPServer(("localhost", 8080), CallbackHandler)
    print("Waiting for Pinterest redirect on http://localhost:8080/callback ...")
    while auth_code_holder["code"] is None and auth_code_holder["error"] is None:
        server.handle_request()
    server.server_close()

    if auth_code_holder["error"]:
        print(f"OAuth error: {auth_code_holder['error']}")
        return

    code = auth_code_holder["code"]
    print("\nAuthorization code received! Exchanging for tokens...")

    basic_auth = base64.b64encode(f"{app_id}:{app_secret}".encode("utf-8")).decode("utf-8")
    token_resp = requests.post(
        f"{api_base}/oauth/token",
        headers={
            "Authorization": f"Basic {basic_auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
        },
        timeout=30,
    )
    token_resp.raise_for_status()
    tokens = token_resp.json()
    access_token = tokens["access_token"]
    refresh_token = tokens.get("refresh_token", "")

    print("\nFetching your Pinterest boards...")
    boards_resp = requests.get(
        f"{api_base}/boards",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=30,
    )
    boards_resp.raise_for_status()
    boards = boards_resp.json().get("items", [])

    board_id = ""
    if boards:
        print("\nExisting boards:")
        for idx, b in enumerate(boards, 1):
            print(f"  {idx}. {b.get('name')}  (ID: {b.get('id')})")
        pick = input("\nEnter board number to use, or press Enter to create a new board: ").strip()
        if pick.isdigit() and 1 <= int(pick) <= len(boards):
            board_id = boards[int(pick) - 1]["id"]

    if not board_id:
        new_name = input("New board name [AuraArt Daily]: ").strip() or "AuraArt Daily"
        create_resp = requests.post(
            f"{api_base}/boards",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={
                "name": new_name,
                "description": "Daily AI-generated visual artwork",
                "privacy": "PUBLIC",
            },
            timeout=30,
        )
        create_resp.raise_for_status()
        board_id = create_resp.json()["id"]
        print(f"Created board '{new_name}' with ID: {board_id}")

    print("\n" + "=" * 55)
    print("COPY THESE INTO GITHUB -> SETTINGS -> SECRETS -> ACTIONS")
    print("=" * 55)
    print(f"PINTEREST_APP_ID        = {app_id}")
    print(f"PINTEREST_APP_SECRET    = {app_secret}")
    print(f"PINTEREST_REFRESH_TOKEN = {refresh_token}")
    print(f"PINTEREST_BOARD_ID      = {board_id}")
    print("=" * 55)


if __name__ == "__main__":
    main()
