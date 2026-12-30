"""
ui_theme.py

Shared visual design system for Nexora AI (AI Technical Classroom Tutor).
Injects modern CSS styling (typography, glassmorphic cards, gradient accents,
refined sidebar, buttons, tabs, flashcards, and empty states) without
changing any app behavior or keyboard-shortcut selectors.
"""

import html
import streamlit as st


def apply_theme() -> None:
    """Injects the global Nexora AI dark-slate CSS theme into the current page."""
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap');

        :root {
            --nx-bg: #0B0F19;
            --nx-surface: rgba(17, 24, 39, 0.78);
            --nx-surface-solid: #111827;
            --nx-surface-hover: rgba(30, 41, 59, 0.85);
            --nx-border: rgba(148, 163, 184, 0.16);
            --nx-border-strong: rgba(99, 102, 241, 0.45);
            --nx-text: #F8FAFC;
            --nx-muted: #94A3B8;
            --nx-primary: #6366F1;
            --nx-cyan: #22D3EE;
            --nx-emerald: #10B981;
            --nx-amber: #F59E0B;
            --nx-danger: #EF4444;
        }

        /* ---- App canvas & subtle ambient glow ---- */
        .stApp {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
            background:
                radial-gradient(ellipse 80% 50% at 15% -5%, rgba(99, 102, 241, 0.18), transparent 60%),
                radial-gradient(ellipse 60% 45% at 90% 5%, rgba(34, 211, 238, 0.10), transparent 55%),
                var(--nx-bg);
            color: var(--nx-text);
        }

        h1, h2, h3, h4 {
            font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
            letter-spacing: -0.02em;
        }

        /* Comfortable centered content width */
        .main .block-container {
            max-width: 920px;
            padding-top: 3.1rem;
            padding-bottom: 3rem;
        }

        /* Hide noisy default chrome */
        #MainMenu, footer { visibility: hidden; }
        header[data-testid="stHeader"] {
            background: rgba(11, 15, 25, 0.55);
            backdrop-filter: blur(10px);
        }

        /* ---- Sidebar ---- */
        section[data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0D1322 0%, #0A0E18 100%) !important;
            border-right: 1px solid var(--nx-border);
        }
        section[data-testid="stSidebar"] > div:first-child {
            padding-top: 1.25rem;
        }
        section[data-testid="stSidebar"] hr {
            border-color: var(--nx-border);
            margin: 1rem 0;
        }

        /* ---- Buttons ---- */
        .stButton > button,
        .stDownloadButton > button,
        .stLinkButton > a {
            border-radius: 10px !important;
            font-weight: 600 !important;
            transition: transform 0.14s ease, box-shadow 0.18s ease, border-color 0.18s ease, background 0.18s ease !important;
        }
        .stButton > button[kind="primary"],
        .stButton > button[data-testid="stBaseButton-primary"] {
            background: linear-gradient(135deg, #6366F1 0%, #4F46E5 55%, #06B6D4 100%) !important;
            border: 1px solid rgba(129, 140, 248, 0.35) !important;
            color: #FFFFFF !important;
            box-shadow: 0 6px 20px rgba(99, 102, 241, 0.28);
        }
        .stButton > button[kind="primary"]:hover,
        .stButton > button[data-testid="stBaseButton-primary"]:hover {
            transform: translateY(-1px);
            box-shadow: 0 10px 26px rgba(99, 102, 241, 0.42);
        }
        .stButton > button[kind="secondary"],
        .stButton > button[data-testid="stBaseButton-secondary"],
        .stDownloadButton > button,
        .stLinkButton > a {
            background: rgba(30, 41, 59, 0.65) !important;
            border: 1px solid var(--nx-border) !important;
            color: var(--nx-text) !important;
        }
        .stButton > button[kind="secondary"]:hover,
        .stButton > button[data-testid="stBaseButton-secondary"]:hover,
        .stDownloadButton > button:hover,
        .stLinkButton > a:hover {
            background: var(--nx-surface-hover) !important;
            border-color: var(--nx-border-strong) !important;
            transform: translateY(-1px);
        }
        .stButton > button:disabled {
            opacity: 0.48 !important;
            transform: none !important;
            box-shadow: none !important;
        }

        /* ---- Inputs & Selectors ---- */
        div[data-baseweb="input"] > div,
        div[data-baseweb="textarea"] > div,
        div[data-baseweb="select"] > div {
            background: rgba(15, 23, 42, 0.85) !important;
            border: 1px solid var(--nx-border) !important;
            border-radius: 10px !important;
            transition: border-color 0.15s ease, box-shadow 0.15s ease;
        }
        div[data-baseweb="input"] > div:focus-within,
        div[data-baseweb="textarea"] > div:focus-within,
        div[data-baseweb="select"] > div:focus-within {
            border-color: var(--nx-primary) !important;
            box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.2) !important;
        }

        /* File uploader drop zone */
        section[data-testid="stFileUploaderDropzone"] {
            background: rgba(15, 23, 42, 0.65) !important;
            border: 1.5px dashed rgba(99, 102, 241, 0.45) !important;
            border-radius: 12px !important;
        }

        /* ---- Tabs ---- */
        div[data-baseweb="tab-list"] {
            gap: 6px;
            background: rgba(15, 23, 42, 0.65);
            border: 1px solid var(--nx-border);
            padding: 5px;
            border-radius: 12px;
        }
        button[data-baseweb="tab"] {
            border-radius: 8px !important;
            padding: 8px 14px !important;
            font-weight: 600 !important;
            color: var(--nx-muted) !important;
            border: none !important;
        }
        button[data-baseweb="tab"][aria-selected="true"] {
            background: linear-gradient(135deg, rgba(99, 102, 241, 0.28), rgba(34, 211, 238, 0.16)) !important;
            color: #FFFFFF !important;
            box-shadow: inset 0 0 0 1px rgba(129, 140, 248, 0.35);
        }
        div[data-baseweb="tab-highlight"],
        div[data-baseweb="tab-border"] {
            display: none !important;
        }

        /* ---- Expanders, bordered containers, alerts ---- */
        div[data-testid="stExpander"] {
            background: var(--nx-surface) !important;
            border: 1px solid var(--nx-border) !important;
            border-radius: 12px !important;
            overflow: hidden;
        }
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background: linear-gradient(160deg, rgba(17, 24, 39, 0.92), rgba(15, 23, 42, 0.78)) !important;
            border: 1px solid var(--nx-border) !important;
            border-radius: 16px !important;
        }
        div[data-testid="stAlert"] {
            border-radius: 12px !important;
            border: 1px solid var(--nx-border) !important;
            backdrop-filter: blur(8px);
        }
        div[data-testid="stMetric"] {
            background: var(--nx-surface);
            border: 1px solid var(--nx-border);
            border-radius: 14px;
            padding: 14px 18px;
        }

        /* ---- Progress bar ---- */
        div[data-testid="stProgress"] > div > div > div > div {
            background: linear-gradient(90deg, #6366F1 0%, #22D3EE 100%) !important;
            border-radius: 999px;
        }

        /* ---- Custom Nexora components ---- */
        .nx-hero {
            position: relative;
            padding: 1.55rem 1.85rem;
            border-radius: 20px;
            background:
                radial-gradient(ellipse 90% 100% at 100% 0%, rgba(34, 211, 238, 0.14), transparent 55%),
                linear-gradient(145deg, rgba(30, 41, 59, 0.72) 0%, rgba(15, 23, 42, 0.90) 100%);
            border: 1px solid rgba(129, 140, 248, 0.25);
            box-shadow: 0 20px 50px rgba(0, 0, 0, 0.32), inset 0 1px 0 rgba(255, 255, 255, 0.06);
            margin-bottom: 1.1rem;
            overflow: hidden;
        }
        .nx-badge {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 4px 12px;
            border-radius: 999px;
            font-size: 0.75rem;
            font-weight: 700;
            letter-spacing: 0.04em;
            text-transform: uppercase;
            color: #A5B4FC;
            background: rgba(99, 102, 241, 0.16);
            border: 1px solid rgba(129, 140, 248, 0.32);
            margin-bottom: 0.8rem;
        }
        .nx-hero-title {
            font-family: 'Plus Jakarta Sans', 'Inter', sans-serif;
            font-size: clamp(1.7rem, 3.2vw, 2.35rem);
            font-weight: 800;
            line-height: 1.15;
            margin: 0 0 0.55rem 0;
            background: linear-gradient(135deg, #FFFFFF 0%, #C7D2FE 55%, #67E8F9 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .nx-hero-sub {
            color: var(--nx-muted);
            font-size: 0.98rem;
            line-height: 1.55;
            margin: 0;
            max-width: 680px;
        }
        .nx-pills {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin-top: 1.1rem;
        }
        .nx-pill {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 5px 11px;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 600;
            border: 1px solid var(--nx-border);
            background: rgba(15, 23, 42, 0.72);
            color: #CBD5E1;
        }
        .nx-pill-green { border-color: rgba(16, 185, 129, 0.38); color: #6EE7B7; background: rgba(16, 185, 129, 0.10); }
        .nx-pill-amber { border-color: rgba(245, 158, 11, 0.38); color: #FCD34D; background: rgba(245, 158, 11, 0.10); }
        .nx-pill-indigo { border-color: rgba(99, 102, 241, 0.42); color: #C7D2FE; background: rgba(99, 102, 241, 0.14); }
        .nx-pill-cyan { border-color: rgba(34, 211, 238, 0.38); color: #67E8F9; background: rgba(34, 211, 238, 0.10); }

        .nx-grid-3 {
            display: grid;
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 12px;
            margin: 1.1rem 0 1.4rem 0;
        }
        @media (max-width: 720px) {
            .nx-grid-3 { grid-template-columns: 1fr; }
        }
        .nx-card {
            background: rgba(17, 24, 39, 0.72);
            border: 1px solid var(--nx-border);
            border-radius: 14px;
            padding: 1rem 1.05rem;
            transition: border-color 0.18s ease, transform 0.18s ease;
        }
        .nx-card:hover {
            border-color: rgba(129, 140, 248, 0.42);
            transform: translateY(-2px);
        }
        .nx-card-icon {
            font-size: 1.35rem;
            margin-bottom: 0.45rem;
        }
        .nx-card-title {
            font-family: 'Plus Jakarta Sans', 'Inter', sans-serif;
            font-size: 0.94rem;
            font-weight: 700;
            color: #F8FAFC;
            margin: 0 0 0.25rem 0;
        }
        .nx-card-desc {
            font-size: 0.82rem;
            line-height: 1.45;
            color: var(--nx-muted);
            margin: 0;
        }

        /* Sidebar account card */
        .nx-acct-card {
            display: flex;
            align-items: center;
            gap: 11px;
            padding: 11px 12px;
            border-radius: 12px;
            background: linear-gradient(145deg, rgba(30, 41, 59, 0.72), rgba(15, 23, 42, 0.85));
            border: 1px solid var(--nx-border);
            margin-bottom: 10px;
        }
        .nx-acct-avatar {
            width: 38px;
            height: 38px;
            border-radius: 999px;
            object-fit: cover;
            border: 2px solid rgba(99, 102, 241, 0.65);
            flex-shrink: 0;
        }
        .nx-acct-avatar-fallback {
            width: 38px;
            height: 38px;
            border-radius: 999px;
            display: flex;
            align-items: center;
            justify-content: center;
            background: linear-gradient(135deg, #6366F1, #06B6D4);
            color: #fff;
            font-weight: 700;
            font-size: 0.95rem;
            flex-shrink: 0;
        }
        .nx-acct-meta { min-width: 0; }
        .nx-acct-name {
            font-size: 0.88rem;
            font-weight: 700;
            color: #F8FAFC;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .nx-acct-email {
            font-size: 0.73rem;
            color: var(--nx-muted);
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }

        /* Styled flashcard surface */
        .nx-flashcard {
            padding: 2rem 1.75rem;
            border-radius: 16px;
            background:
                radial-gradient(ellipse 75% 75% at 100% 0%, rgba(99, 102, 241, 0.16), transparent 60%),
                rgba(15, 23, 42, 0.92);
            border: 1px solid rgba(129, 140, 248, 0.28);
            text-align: center;
            margin: 0.75rem 0 1rem 0;
        }
        .nx-fc-label {
            font-size: 0.72rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            color: #818CF8;
            margin-bottom: 0.65rem;
        }
        .nx-fc-front {
            font-family: 'Plus Jakarta Sans', 'Inter', sans-serif;
            font-size: 1.32rem;
            font-weight: 700;
            color: #F8FAFC;
            line-height: 1.4;
        }
        .nx-fc-back {
            margin-top: 1.1rem;
            padding-top: 1rem;
            border-top: 1px solid var(--nx-border);
            font-size: 0.98rem;
            color: #6EE7B7;
            line-height: 1.55;
        }

        /* Custom subtle scrollbar */
        ::-webkit-scrollbar { width: 8px; height: 8px; }
        ::-webkit-scrollbar-track { background: transparent; }
        ::-webkit-scrollbar-thumb { background: rgba(148, 163, 184, 0.22); border-radius: 999px; }
        ::-webkit-scrollbar-thumb:hover { background: rgba(148, 163, 184, 0.38); }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_hero(badge: str, title: str, subtitle: str, pills: list[tuple[str, str]] | None = None) -> None:
    """Renders a modern gradient-accent hero banner.

    `pills` is an optional list of `(text, tone)` where `tone` is one of
    `"green"`, `"amber"`, `"indigo"`, `"cyan"`, or `""`.
    """
    pills_html = ""
    if pills:
        items = []
        for text, tone in pills:
            cls = f"nx-pill nx-pill-{tone}" if tone else "nx-pill"
            items.append(f'<span class="{cls}">{html.escape(text)}</span>')
        pills_html = f'<div class="nx-pills">{"".join(items)}</div>'

    st.markdown(
        f'<div class="nx-hero">'
        f'<div class="nx-badge">{html.escape(badge)}</div>'
        f'<h1 class="nx-hero-title">{html.escape(title)}</h1>'
        f'<p class="nx-hero-sub">{html.escape(subtitle)}</p>'
        f'{pills_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_feature_cards(cards: list[tuple[str, str, str]]) -> None:
    """Renders a 3-column grid of `(icon, title, description)` glass cards."""
    parts = [
        f'<div class="nx-card">'
        f'<div class="nx-card-icon">{html.escape(icon)}</div>'
        f'<div class="nx-card-title">{html.escape(title)}</div>'
        f'<p class="nx-card-desc">{html.escape(desc)}</p>'
        f'</div>'
        for icon, title, desc in cards
    ]
    # Keep on a single line (no 4-space indentation) so Markdown never treats cards as code blocks.
    st.markdown(f'<div class="nx-grid-3">{"".join(parts)}</div>', unsafe_allow_html=True)
