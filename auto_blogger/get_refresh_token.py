"""One-time helper to generate a Blogger API v3 OAuth2 refresh token.

Usage:
  1. Create an OAuth 2.0 Client ID (Desktop app or Web app with http://localhost:8080/callback)
     in Google Cloud Console with the "Blogger API" enabled.
  2. Run: python -m auto_blogger.get_refresh_token
"""

import http.server
import urllib.parse
import webbrowser
import requests

SCOPE = "https://www.googleapis.com/auth/blogger"
REDIRECT_URI = "http://localhost:8080/callback"


def main() -> None:
    client_id = input("Enter BLOGGER_CLIENT_ID: ").strip()
    client_secret = input("Enter BLOGGER_CLIENT_SECRET: ").strip()

    auth_code_holder = {"code": None}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(parsed.query)
            if "code" in params:
                auth_code_holder["code"] = params["code"][0]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Authorization complete! You can close this tab and return to the terminal.")
            else:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"Missing code parameter.")

        def log_message(self, format, *args):
            pass

    auth_url = (
        "https://accounts.google.com/o/oauth2/v2/auth?"
        + urllib.parse.urlencode(
            {
                "client_id": client_id,
                "redirect_uri": REDIRECT_URI,
                "response_type": "code",
                "scope": SCOPE,
                "access_type": "offline",
                "prompt": "consent",
            }
        )
    )

    server = http.server.HTTPServer(("localhost", 8080), Handler)
    print("\nOpening browser for Google OAuth consent...")
    webbrowser.open(auth_url)
    while auth_code_holder["code"] is None:
        server.handle_request()

    resp = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "code": auth_code_holder["code"],
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        },
        timeout=30,
    )
    resp.raise_for_status()
    tokens = resp.json()
    print("\n=== SAVE THIS AS GITHUB SECRET: BLOGGER_REFRESH_TOKEN ===")
    print(tokens.get("refresh_token", "No refresh_token returned — ensure prompt=consent was used."))


if __name__ == "__main__":
    main()
