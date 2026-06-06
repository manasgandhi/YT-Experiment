import os
import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from database import get_db

router = APIRouter()

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/youtube",
]


def _build_flow(redirect_uri: str) -> Flow:
    client_config = {
        "web": {
            "client_id": os.getenv("GOOGLE_CLIENT_ID"),
            "client_secret": os.getenv("GOOGLE_CLIENT_SECRET"),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [redirect_uri],
        }
    }
    flow = Flow.from_client_config(client_config, scopes=SCOPES)
    flow.redirect_uri = redirect_uri
    return flow


def _redirect_uri(request: Request) -> str:
    base = os.getenv("BASE_URL", "").rstrip("/")
    if base:
        return f"{base}/auth/callback"
    # Build from the incoming request (works for local dev)
    return str(request.base_url).rstrip("/") + "/auth/callback"


@router.get("/login")
async def auth_login(request: Request):
    flow = _build_flow(_redirect_uri(request))
    auth_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    request.session["oauth_state"] = state
    return RedirectResponse(auth_url)


@router.get("/callback")
async def auth_callback(request: Request):
    state = request.session.get("oauth_state")
    if not state:
        raise HTTPException(status_code=400, detail="Missing OAuth state")

    flow = _build_flow(_redirect_uri(request))
    flow.fetch_token(authorization_response=str(request.url))
    credentials = flow.credentials

    # Fetch Google user profile
    user_info_service = build("oauth2", "v2", credentials=credentials)
    user_info = user_info_service.userinfo().get().execute()

    user_id = user_info["id"]

    with get_db() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO users
                (id, email, name, picture, access_token, refresh_token, token_expiry, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                user_info.get("email"),
                user_info.get("name"),
                user_info.get("picture"),
                credentials.token,
                credentials.refresh_token,
                credentials.expiry.isoformat() if credentials.expiry else None,
                datetime.now().isoformat(),
            ),
        )
        session_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO sessions (session_id, user_id) VALUES (?, ?)",
            (session_id, user_id),
        )
        conn.commit()

    request.session["session_id"] = session_id
    request.session["user_id"] = user_id

    return RedirectResponse("/dashboard.html")


@router.get("/logout")
async def auth_logout(request: Request):
    request.session.clear()
    return RedirectResponse("/")


@router.get("/me")
async def auth_me(request: Request):
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    with get_db() as conn:
        user = conn.execute(
            "SELECT id, email, name, picture FROM users WHERE id = ?", (user_id,)
        ).fetchone()

    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    return {
        "id": user["id"],
        "email": user["email"],
        "name": user["name"],
        "picture": user["picture"],
    }
