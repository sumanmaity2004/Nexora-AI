"""
google_auth.py

Google OAuth 2.0 (Gmail) sign-in helper for Streamlit.

Configuration lookup order:
  1. Environment variables / .env:
       GOOGLE_CLIENT_ID
       GOOGLE_CLIENT_SECRET
       GOOGLE_REDIRECT_URI   (default: http://localhost:8501)
  2. Streamlit secrets (`st.secrets["google"]` or top-level keys)
  3. A local `client_secret.json` file downloaded from Google Cloud Console
     (OAuth 2.0 Client ID -> Web application).

Uses the recommended non-sensitive `drive.file` scope so the app can create,
list, download, and delete ONLY the video/lesson files it creates inside each
user's own Google Drive (never touching their other Drive files).
"""

import html
import json
import os
import secrets
import time
from pathlib import Path
from typing import Optional

import streamlit as st
from dotenv import load_dotenv
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from ui_theme import apply_theme, render_hero, render_feature_cards

load_dotenv()

# Google sometimes normalizes scope order/aliases on token return; relax strict
# string-matching so oauthlib does not raise a false ScopeChanged warning.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/drive.file",
]

DEFAULT_REDIRECT_URI = "http://localhost:8501"
CLIENT_SECRET_FILE = Path("client_secret.json")
STATE_TTL_SECONDS = 900  # 15 minutes


@st.cache_resource
def _pending_oauth_states() -> dict:
    """In-memory server-side store mapping OAuth `state` -> `{verifier, created_at}`.

    Streamlit starts a fresh session when the browser redirects back from Google
    to `?code=...&state=...`, so PKCE verifiers cannot live in `st.session_state`.
    Keeping them here validates CSRF `state` and preserves PKCE across the
    redirect while staying safe for concurrent users.
    """
    return {}


def _prune_expired_states(store: dict) -> None:
    now = time.time()
    expired = [k for k, v in store.items() if now - v.get("created_at", 0) > STATE_TTL_SECONDS]
    for k in expired:
        store.pop(k, None)


def _get_secret(key: str) -> Optional[str]:
    try:
        if "google" in st.secrets and key in st.secrets["google"]:
            return str(st.secrets["google"][key]).strip() or None
        if key in st.secrets:
            return str(st.secrets[key]).strip() or None
    except Exception:  # noqa: BLE001 - secrets.toml may not exist locally
        pass
    return None


def get_oauth_config() -> Optional[dict]:
    """Returns `{"client_config": ..., "redirect_uri": ...}` or None if unset."""
    client_id = (
        os.environ.get("GOOGLE_CLIENT_ID", "").strip()
        or _get_secret("GOOGLE_CLIENT_ID")
        or _get_secret("client_id")
    )
    client_secret = (
        os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
        or _get_secret("GOOGLE_CLIENT_SECRET")
        or _get_secret("client_secret")
    )
    redirect_uri = (
        os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
        or _get_secret("GOOGLE_REDIRECT_URI")
        or _get_secret("redirect_uri")
        or DEFAULT_REDIRECT_URI
    )

    if client_id and client_secret:
        client_config = {
            "web": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        }
        return {"client_config": client_config, "redirect_uri": redirect_uri}

    if CLIENT_SECRET_FILE.exists():
        try:
            raw = json.loads(CLIENT_SECRET_FILE.read_text(encoding="utf-8"))
            section = raw.get("web") or raw.get("installed")
            if section and section.get("client_id") and section.get("client_secret"):
                uris = section.get("redirect_uris") or []
                resolved_redirect = (
                    os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
                    or _get_secret("GOOGLE_REDIRECT_URI")
                    or (uris[0] if uris else DEFAULT_REDIRECT_URI)
                )
                client_config = {"web": dict(section, redirect_uris=[resolved_redirect])}
                return {"client_config": client_config, "redirect_uri": resolved_redirect}
        except Exception:  # noqa: BLE001 - handled gracefully by the login screen
            return None

    return None


def _build_flow(config: dict, state: Optional[str] = None, code_verifier: Optional[str] = None) -> Flow:
    redirect_uri = config["redirect_uri"]
    # Allow plain HTTP only for local development (oauthlib enforces HTTPS otherwise).
    if redirect_uri.startswith(("http://localhost", "http://127.0.0.1")):
        os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")
    flow = Flow.from_client_config(
        config["client_config"],
        scopes=SCOPES,
        state=state,
        autogenerate_code_verifier=(code_verifier is None),
    )
    flow.redirect_uri = redirect_uri
    if code_verifier is not None:
        flow.code_verifier = code_verifier
    return flow


def _fetch_user_info(creds: Credentials) -> dict:
    service = build("oauth2", "v2", credentials=creds, cache_discovery=False)
    info = service.userinfo().get().execute()
    return {
        "email": info.get("email", ""),
        "name": info.get("name") or info.get("email", "User"),
        "picture": info.get("picture", ""),
        "sub": info.get("id", ""),
    }


def _credentials_to_dict(creds: Credentials) -> dict:
    return {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes) if creds.scopes else list(SCOPES),
    }


def get_credentials() -> Optional[Credentials]:
    """Returns valid Google OAuth Credentials for the current user, refreshing
    automatically if expired, or None if not signed in / refresh failed."""
    data = st.session_state.get("google_creds")
    if not data:
        return None

    creds = Credentials(
        token=data.get("token"),
        refresh_token=data.get("refresh_token"),
        token_uri=data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=data.get("client_id"),
        client_secret=data.get("client_secret"),
        scopes=data.get("scopes", SCOPES),
    )

    if creds.valid:
        return creds

    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            st.session_state["google_creds"] = _credentials_to_dict(creds)
            return creds
        except Exception:  # noqa: BLE001 - force clean re-login
            logout()
            return None

    return None


def get_current_user() -> Optional[dict]:
    """Returns `{"email", "name", "picture", "sub"}` for the signed-in user."""
    if get_credentials() is None:
        return None
    return st.session_state.get("google_user")


def logout(on_logout=None) -> None:
    """Signs the user out and clears all user-scoped session state."""
    user = st.session_state.get("google_user")
    if on_logout and user and user.get("email"):
        try:
            on_logout(user["email"])
        except Exception:  # noqa: BLE001 - never block sign-out on cache cleanup
            pass

    for key in [
        "google_creds",
        "google_user",
        "google_auth_url",
        "google_oauth_state",
        "groq_api_key",
        "groq_connected",
        "gdrive_folder_id",
        "gdrive_videos",
        "gdrive_videos_loaded",
        "gdrive_zip_bytes",
        "gdrive_zip_count",
        "lesson_by_run",
        "selected_run_name",
        "lesson",
        "video_path",
        "quiz_by_run",
        "quiz_answers_by_run",
        "quiz_submitted_by_run",
        "study_by_run",
        "study_fc_order",
        "study_fc_pos",
        "study_fc_show",
    ]:
        st.session_state.pop(key, None)


def _handle_oauth_callback(config: dict) -> Optional[str]:
    """Processes `?code=...&state=...` when Google redirects back.
    Returns an error message string if sign-in failed, else None."""
    params = st.query_params

    if "error" in params:
        err = params.get("error")
        st.query_params.clear()
        return f"Google sign-in was cancelled or denied ({err})."

    code = params.get("code")
    state = params.get("state")
    if not code:
        return None

    store = _pending_oauth_states()
    _prune_expired_states(store)

    entry = store.pop(state, None) if state else None
    if entry is None:
        st.query_params.clear()
        return "Sign-in session expired or did not match. Please click Sign in with Google again."

    try:
        flow = _build_flow(config, state=state, code_verifier=entry.get("verifier"))
        flow.fetch_token(code=code)
        creds = flow.credentials
        user_info = _fetch_user_info(creds)

        st.session_state["google_creds"] = _credentials_to_dict(creds)
        st.session_state["google_user"] = user_info
        st.session_state.pop("google_auth_url", None)
        st.session_state.pop("google_oauth_state", None)
        st.query_params.clear()
        st.rerun()
    except Exception as exc:  # noqa: BLE001 - surface OAuth failure cleanly
        st.query_params.clear()
        return f"Could not complete Google sign-in: {exc}"

    return None


def _get_or_create_auth_url(config: dict) -> str:
    store = _pending_oauth_states()
    _prune_expired_states(store)

    existing_url = st.session_state.get("google_auth_url")
    existing_state = st.session_state.get("google_oauth_state")
    if existing_url and existing_state and existing_state in store:
        return existing_url

    state = secrets.token_urlsafe(32)
    flow = _build_flow(config, state=state)
    auth_url, returned_state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="select_account consent",
    )
    store[returned_state] = {
        "verifier": getattr(flow, "code_verifier", None),
        "created_at": time.time(),
    }
    st.session_state["google_auth_url"] = auth_url
    st.session_state["google_oauth_state"] = returned_state
    return auth_url


def _render_google_button(auth_url: str) -> None:
    st.markdown(
        f"""
        <style>
        .g-signin-wrap {{
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: 12px;
            margin: 1.6rem 0 0.85rem 0;
        }}
        .g-signin-btn {{
            display: inline-flex;
            align-items: center;
            gap: 12px;
            background: #FFFFFF;
            color: #0F172A !important;
            border: 1px solid rgba(255, 255, 255, 0.9);
            border-radius: 12px;
            padding: 14px 30px;
            font-size: 15.5px;
            font-weight: 700;
            text-decoration: none !important;
            box-shadow: 0 10px 30px rgba(99, 102, 241, 0.25), 0 2px 6px rgba(0, 0, 0, 0.18);
            transition: transform 0.15s ease, box-shadow 0.18s ease, background 0.15s ease;
        }}
        .g-signin-btn:hover {{
            background: #F8FAFC;
            transform: translateY(-2px);
            box-shadow: 0 14px 36px rgba(99, 102, 241, 0.38), 0 4px 10px rgba(0, 0, 0, 0.22);
        }}
        .g-privacy-note {{
            text-align: center;
            font-size: 0.8rem;
            color: #94A3B8;
            line-height: 1.5;
            max-width: 560px;
            margin: 0.25rem auto 0 auto;
        }}
        .g-privacy-note a {{
            color: #818CF8 !important;
            text-decoration: none;
        }}
        .g-privacy-note a:hover {{
            text-decoration: underline;
        }}
        </style>
        <div class="g-signin-wrap">
            <a class="g-signin-btn" href="{auth_url}" target="_blank" rel="noopener noreferrer">
                <svg width="20" height="20" viewBox="0 0 48 48" aria-hidden="true">
                    <path fill="#FFC107" d="M43.6 20.1H42V20H24v8h11.3c-1.6 4.7-6.1 8-11.3 8-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 8 3l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.6-.4-3.9z"/>
                    <path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 8 3l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z"/>
                    <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z"/>
                    <path fill="#1976D2" d="M43.6 20.1H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.6-.4-3.9z"/>
                </svg>
                Continue with Google
            </a>
        </div>
        """,
        unsafe_allow_html=True,
    )


def require_google_login() -> dict:
    """Gates the page behind Gmail / Google OAuth sign-in.

    When signed in, returns `{"email", "name", "picture", "sub"}`.
    When signed out, renders the login screen and calls `st.stop()`.
    """
    apply_theme()
    config = get_oauth_config()

    if config is not None and get_credentials() is None:
        oauth_error = _handle_oauth_callback(config)
    else:
        oauth_error = None

    user = get_current_user()
    if user is not None:
        return user

    render_hero(
        badge="✨ Nexora AI · Learning Studio",
        title="Turn any topic or PDF into narrated lesson videos",
        subtitle=(
            "Create animated classroom videos, quizzes, flashcards, notes, and flowcharts "
            "in minutes. Sign in with Gmail so every video saves privately to your own Google Drive."
        ),
        pills=[
            ("🔐 Private per-user Drive", "green"),
            ("🔑 Bring your own Groq key", "indigo"),
            ("🌍 Multi-language narration", "cyan"),
        ],
    )

    render_feature_cards([
        ("🎬", "Animated AI Lessons", "Break any topic or document into chapters with narrated, visual classroom videos."),
        ("☁️", "Your Own Google Drive", "Every generated MP4 and lesson file lives inside your personal Drive folder."),
        ("📚", "Complete Study Suite", "Get auto-generated quizzes, flashcards, notes, flowcharts, and Document Q&A."),
    ])

    if config is None:
        st.error("Google Sign-In is not configured yet.")
        st.markdown(
            """
            Add these values to your `.env` file (or `.streamlit/secrets.toml` on Streamlit Cloud),
            or place `client_secret.json` in the project root:

            ```env
            GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
            GOOGLE_CLIENT_SECRET=your-client-secret
            GOOGLE_REDIRECT_URI=http://localhost:8501
            ```

            See the **Google Login & Google Drive setup** section in `README.md` for step-by-step
            Google Cloud Console instructions.
            """
        )
        st.stop()

    if oauth_error:
        st.error(f"❌ {oauth_error}")

    auth_url = _get_or_create_auth_url(config)
    _render_google_button(auth_url)

    st.markdown(
        """
        <p class="g-privacy-note">
            🔒 We only request your email/profile and <code>drive.file</code> access for files created
            by this app — we never see your other Drive files.
            · <a href="?page=privacy" target="_blank" rel="noopener">Privacy Policy</a>
        </p>
        """,
        unsafe_allow_html=True,
    )
    st.stop()


def render_account_sidebar(on_logout=None, key_prefix: str = "acct") -> None:
    """Displays the signed-in Gmail user badge and Sign out button in the sidebar."""
    user = get_current_user()
    if not user:
        return

    name = html.escape(user.get("name") or "User")
    email = html.escape(user.get("email") or "")
    picture = (user.get("picture") or "").strip()
    initial = html.escape((user.get("name") or user.get("email") or "U")[:1].upper())

    if picture:
        avatar_html = f'<img class="nx-acct-avatar" src="{html.escape(picture)}" alt="avatar" />'
    else:
        avatar_html = f'<div class="nx-acct-avatar-fallback">{initial}</div>'

    with st.sidebar:
        st.markdown(
            f"""
            <div class="nx-acct-card">
                {avatar_html}
                <div class="nx-acct-meta">
                    <div class="nx-acct-name">{name}</div>
                    <div class="nx-acct-email">{email}</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("🚪 Sign out", use_container_width=True, key=f"{key_prefix}_signout"):
            logout(on_logout=on_logout)
            st.rerun()
        st.markdown("---")
