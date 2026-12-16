"""One-time helper to generate an X OAuth 2.0 refresh_token (PKCE) for GitHub Secrets."""

import base64
import hashlib
import os
import secrets
import urllib.parse
import requests


def main() -> None:
    client_id = input("Enter X OAuth 2.0 Client ID: ").strip()
    client_secret = input("Enter X OAuth 2.0 Client Secret (leave blank if Public Client): ").strip()
    redirect_uri = input("Enter Redirect URI [http://localhost:8080/callback]: ").strip() or "http://localhost:8080/callback"

    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    state = secrets.token_urlsafe(16)

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "tweet.read tweet.write users.read offline.access",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_url = "https://x.com/i/oauth2/authorize?" + urllib.parse.urlencode(params)
    print("\n1. Open this URL in your browser and authorize your @SocialKitTools account:\n")
    print(auth_url)
    print("\n2. After authorizing, copy the FULL redirected URL from your browser address bar.")
    redirected = input("\nPaste redirected URL here: ").strip()

    parsed = urllib.parse.urlparse(redirected)
    code = (urllib.parse.parse_qs(parsed.query).get("code") or [""])[0]
    if not code:
        raise RuntimeError("Could not find 'code' in the pasted URL.")

    data = {
        "code": code,
        "grant_type": "authorization_code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
    }
    auth = (client_id, client_secret) if client_secret else None
    resp = requests.post(
        "https://api.x.com/2/oauth2/token",
        data=data,
        auth=auth,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=20,
    )
    resp.raise_for_status()
    tokens = resp.json()
    print("\nSuccess! Add these to GitHub Secrets:")
    print(f"X_CLIENT_ID = {client_id}")
    if client_secret:
        print(f"X_CLIENT_SECRET = {client_secret}")
    print(f"X_REFRESH_TOKEN = {tokens.get('refresh_token')}")


if __name__ == "__main__":
    main()
