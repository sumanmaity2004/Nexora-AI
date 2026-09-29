"""
video/theme.py

Centralized style configuration for the AI Technical Classroom Tutor.
Every renderer imports colors, fonts and layout constants from here so
the visual language stays consistent across the whole video.
"""

from pathlib import Path
import hashlib
import random
import matplotlib

# ---------------------------------------------------------------------------
# CANVAS
# ---------------------------------------------------------------------------
WIDTH = 1280
HEIGHT = 720
FPS = 30


# Matplotlib RGBA tuples (0-1) derived from hex, since some renderers use
# matplotlib directly.
def hex_to_rgb(hex_color: str):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


# ---------------------------------------------------------------------------
# PALETTES
# ---------------------------------------------------------------------------
# Every generated video picks ONE of these palettes so that back-to-back
# renders (different topics, or even re-runs of the same topic) don't all
# come out looking like the exact same clip. Every renderer module reads
# colors as `theme.ACCENT`, `theme.BACKGROUND`, etc. (live attribute
# lookups, not copied at import time), so calling `apply_palette()` before
# rendering re-colors the *entire* pipeline with no other code changes.
PALETTES = {
    "midnight": dict(
        BACKGROUND="#0b1220", BACKGROUND_2="#111c30", BOARD="#16233b", BOARD_EDGE="#22314d",
        PRIMARY_TEXT="#f3f6fb", SECONDARY_TEXT="#9fb0cc",
        ACCENT="#38bdf8", ACCENT_2="#818cf8", CHALK_YELLOW="#fbbf24",
        SUCCESS="#34d399", WARNING="#f87171", FORMULA="#fde68a",
        CODE_BG="#0a0f1c", CODE_TEXT="#e5e9f0", CODE_KEYWORD="#38bdf8",
        CODE_STRING="#34d399", CODE_COMMENT="#64748b", CODE_NUMBER="#fbbf24",
        GRID_LINE="#243350",
    ),
    "emerald": dict(
        BACKGROUND="#08160f", BACKGROUND_2="#0e2318", BOARD="#12301f", BOARD_EDGE="#1f452f",
        PRIMARY_TEXT="#f2fbf5", SECONDARY_TEXT="#a3c9b1",
        ACCENT="#34d399", ACCENT_2="#a3e635", CHALK_YELLOW="#fde047",
        SUCCESS="#4ade80", WARNING="#fb7185", FORMULA="#bef264",
        CODE_BG="#071410", CODE_TEXT="#e7f7ee", CODE_KEYWORD="#34d399",
        CODE_STRING="#a3e635", CODE_COMMENT="#5b8672", CODE_NUMBER="#fde047",
        GRID_LINE="#1d3a29",
    ),
    "violet": dict(
        BACKGROUND="#140b24", BACKGROUND_2="#1e1236", BOARD="#271a44", BOARD_EDGE="#3a2860",
        PRIMARY_TEXT="#f7f3ff", SECONDARY_TEXT="#c1b0e0",
        ACCENT="#a78bfa", ACCENT_2="#f472b6", CHALK_YELLOW="#facc15",
        SUCCESS="#4ade80", WARNING="#fb7185", FORMULA="#fbcfe8",
        CODE_BG="#100a1f", CODE_TEXT="#f1ecfb", CODE_KEYWORD="#a78bfa",
        CODE_STRING="#f472b6", CODE_COMMENT="#7c6a9c", CODE_NUMBER="#facc15",
        GRID_LINE="#33234f",
    ),
    "amber": dict(
        BACKGROUND="#1c1206", BACKGROUND_2="#2a1c0a", BOARD="#3a2810", BOARD_EDGE="#54391a",
        PRIMARY_TEXT="#fff7ec", SECONDARY_TEXT="#d9b88f",
        ACCENT="#fb923c", ACCENT_2="#fbbf24", CHALK_YELLOW="#fde047",
        SUCCESS="#84cc16", WARNING="#f87171", FORMULA="#fed7aa",
        CODE_BG="#180f05", CODE_TEXT="#fdf1e2", CODE_KEYWORD="#fb923c",
        CODE_STRING="#84cc16", CODE_COMMENT="#8a6f52", CODE_NUMBER="#fde047",
        GRID_LINE="#4a3216",
    ),
    "crimson": dict(
        BACKGROUND="#170a0d", BACKGROUND_2="#241014", BOARD="#341620", BOARD_EDGE="#4c1f2c",
        PRIMARY_TEXT="#fdf2f4", SECONDARY_TEXT="#d9a8b3",
        ACCENT="#fb7185", ACCENT_2="#f97316", CHALK_YELLOW="#fbbf24",
        SUCCESS="#34d399", WARNING="#ef4444", FORMULA="#fecdd3",
        CODE_BG="#130810", CODE_TEXT="#fbeef1", CODE_KEYWORD="#fb7185",
        CODE_STRING="#34d399", CODE_COMMENT="#8a5d68", CODE_NUMBER="#fbbf24",
        GRID_LINE="#3f1c25",
    ),
    "ocean": dict(
        BACKGROUND="#061620", BACKGROUND_2="#0b2434", BOARD="#0f3247", BOARD_EDGE="#17475f",
        PRIMARY_TEXT="#eefbff", SECONDARY_TEXT="#9dc9dc",
        ACCENT="#22d3ee", ACCENT_2="#3b82f6", CHALK_YELLOW="#fde047",
        SUCCESS="#2dd4bf", WARNING="#fb7185", FORMULA="#a5f3fc",
        CODE_BG="#04101a", CODE_TEXT="#e4f7fb", CODE_KEYWORD="#22d3ee",
        CODE_STRING="#2dd4bf", CODE_COMMENT="#5d8598", CODE_NUMBER="#fde047",
        GRID_LINE="#123449",
    ),
    "graphite": dict(
        BACKGROUND="#0e0f11", BACKGROUND_2="#17181b", BOARD="#1f2125", BOARD_EDGE="#2e3136",
        PRIMARY_TEXT="#f5f6f7", SECONDARY_TEXT="#a9adb4",
        ACCENT="#e2e8f0", ACCENT_2="#facc15", CHALK_YELLOW="#facc15",
        SUCCESS="#4ade80", WARNING="#f87171", FORMULA="#fde68a",
        CODE_BG="#0a0b0d", CODE_TEXT="#e8eaed", CODE_KEYWORD="#e2e8f0",
        CODE_STRING="#4ade80", CODE_COMMENT="#6b7280", CODE_NUMBER="#facc15",
        GRID_LINE="#26282c",
    ),
    "rose_gold": dict(
        BACKGROUND="#1a1013", BACKGROUND_2="#26181c", BOARD="#332025", BOARD_EDGE="#4a2e34",
        PRIMARY_TEXT="#fdf4f1", SECONDARY_TEXT="#d9b3ae",
        ACCENT="#fda4af", ACCENT_2="#e0b873", CHALK_YELLOW="#fcd34d",
        SUCCESS="#86efac", WARNING="#f87171", FORMULA="#f5d0c5",
        CODE_BG="#150d0f", CODE_TEXT="#fbeeeb", CODE_KEYWORD="#fda4af",
        CODE_STRING="#86efac", CODE_COMMENT="#8f6d6a", CODE_NUMBER="#fcd34d",
        GRID_LINE="#3c262b",
    ),

    # --- New, more eye-catching palettes -----------------------------------

    "sunset_blaze": dict(
        BACKGROUND="#1a0e12", BACKGROUND_2="#2b121a", BOARD="#3a1a22", BOARD_EDGE="#57232e",
        PRIMARY_TEXT="#fff6ee", SECONDARY_TEXT="#e2ab8f",
        ACCENT="#ff7849", ACCENT_2="#ffb703", CHALK_YELLOW="#ffd166",
        SUCCESS="#8ac926", WARNING="#ef476f", FORMULA="#ffc49b",
        CODE_BG="#150a0d", CODE_TEXT="#fdece1", CODE_KEYWORD="#ff7849",
        CODE_STRING="#8ac926", CODE_COMMENT="#9c6e5e", CODE_NUMBER="#ffd166",
        GRID_LINE="#452029",
    ),
    "neon_cyberpunk": dict(
        BACKGROUND="#08060f", BACKGROUND_2="#100c1e", BOARD="#181230", BOARD_EDGE="#261a47",
        PRIMARY_TEXT="#f4f1ff", SECONDARY_TEXT="#b6a9e0",
        ACCENT="#ff2fd0", ACCENT_2="#00f5ff", CHALK_YELLOW="#f9f871",
        SUCCESS="#39ff14", WARNING="#ff3860", FORMULA="#00f5ff",
        CODE_BG="#0a0715", CODE_TEXT="#eae4ff", CODE_KEYWORD="#ff2fd0",
        CODE_STRING="#39ff14", CODE_COMMENT="#6e5e94", CODE_NUMBER="#f9f871",
        GRID_LINE="#241a3f",
    ),
    "aurora": dict(
        BACKGROUND="#050f14", BACKGROUND_2="#0a1c22", BOARD="#0f2b30", BOARD_EDGE="#173f42",
        PRIMARY_TEXT="#effffb", SECONDARY_TEXT="#93d3c4",
        ACCENT="#2dffb0", ACCENT_2="#7b61ff", CHALK_YELLOW="#eaff6b",
        SUCCESS="#2dffb0", WARNING="#ff6b81", FORMULA="#b9f5df",
        CODE_BG="#040d12", CODE_TEXT="#e4fbf5", CODE_KEYWORD="#2dffb0",
        CODE_STRING="#7b61ff", CODE_COMMENT="#4f7c73", CODE_NUMBER="#eaff6b",
        GRID_LINE="#123a3a",
    ),
    "cherry_blossom": dict(
        BACKGROUND="#170c16", BACKGROUND_2="#241322", BOARD="#33192f", BOARD_EDGE="#4a2444",
        PRIMARY_TEXT="#fff2fa", SECONDARY_TEXT="#dcaacd",
        ACCENT="#ff8fc7", ACCENT_2="#ffd6e8", CHALK_YELLOW="#ffe29a",
        SUCCESS="#a0e7a0", WARNING="#ff6b81", FORMULA="#ffc4e1",
        CODE_BG="#120a11", CODE_TEXT="#fbeaf5", CODE_KEYWORD="#ff8fc7",
        CODE_STRING="#a0e7a0", CODE_COMMENT="#8c6684", CODE_NUMBER="#ffe29a",
        GRID_LINE="#3a1f36",
    ),
    "arctic_glow": dict(
        BACKGROUND="#04121c", BACKGROUND_2="#08202f", BOARD="#0d2f42", BOARD_EDGE="#15455e",
        PRIMARY_TEXT="#eefbff", SECONDARY_TEXT="#8fc3da",
        ACCENT="#5ee7ff", ACCENT_2="#c8f4ff", CHALK_YELLOW="#ffe66d",
        SUCCESS="#69f0c4", WARNING="#ff6b6b", FORMULA="#c8f4ff",
        CODE_BG="#031019", CODE_TEXT="#e2f6fb", CODE_KEYWORD="#5ee7ff",
        CODE_STRING="#69f0c4", CODE_COMMENT="#4d7f92", CODE_NUMBER="#ffe66d",
        GRID_LINE="#0f3a4f",
    ),
    "galaxy": dict(
        BACKGROUND="#07061a", BACKGROUND_2="#0d0b2b", BOARD="#151140", BOARD_EDGE="#231b5c",
        PRIMARY_TEXT="#f2f0ff", SECONDARY_TEXT="#a8a0d9",
        ACCENT="#8f6dff", ACCENT_2="#ff5ec4", CHALK_YELLOW="#ffd93d",
        SUCCESS="#5cf29a", WARNING="#ff5e7a", FORMULA="#c9baff",
        CODE_BG="#060514", CODE_TEXT="#e8e4ff", CODE_KEYWORD="#8f6dff",
        CODE_STRING="#5cf29a", CODE_COMMENT="#6a629c", CODE_NUMBER="#ffd93d",
        GRID_LINE="#1c1750",
    ),
    "tropical_punch": dict(
        BACKGROUND="#081a14", BACKGROUND_2="#0e2b1f", BOARD="#123c2a", BOARD_EDGE="#1c573d",
        PRIMARY_TEXT="#f2fff6", SECONDARY_TEXT="#9fd9b6",
        ACCENT="#00e0a4", ACCENT_2="#ffd23f", CHALK_YELLOW="#ffd23f",
        SUCCESS="#00e0a4", WARNING="#ff5d5d", FORMULA="#c6ffe0",
        CODE_BG="#07160f", CODE_TEXT="#e7fbef", CODE_KEYWORD="#00e0a4",
        CODE_STRING="#ffd23f", CODE_COMMENT="#598c72", CODE_NUMBER="#ffd23f",
        GRID_LINE="#1a4531",
    ),
}

PALETTE_NAMES = list(PALETTES.keys())
CURRENT_PALETTE = "midnight"

# Seed with the default palette's values as module-level constants so the
# module still works even if apply_palette() is never called.
for _k, _v in PALETTES["midnight"].items():
    globals()[_k] = _v


def apply_palette(name: str) -> str:
    """Re-colors the entire video pipeline by overwriting this module's
    color constants in place. Every renderer does `from . import theme`
    and reads `theme.ACCENT` etc. at call time, so this takes effect
    globally without touching any other file."""
    global CURRENT_PALETTE
    if name not in PALETTES:
        name = "midnight"
    for key, value in PALETTES[name].items():
        globals()[key] = value
    CURRENT_PALETTE = name

    # keep the matplotlib-friendly RGBA tuples in sync with the new palette
    global MPL_BACKGROUND, MPL_BOARD, MPL_PRIMARY_TEXT, MPL_ACCENT
    global MPL_FORMULA, MPL_GRID, MPL_SUCCESS, MPL_WARNING
    MPL_BACKGROUND = hex_to_rgb(BACKGROUND)
    MPL_BOARD = hex_to_rgb(BOARD)
    MPL_PRIMARY_TEXT = hex_to_rgb(PRIMARY_TEXT)
    MPL_ACCENT = hex_to_rgb(ACCENT)
    MPL_FORMULA = hex_to_rgb(FORMULA)
    MPL_GRID = hex_to_rgb(GRID_LINE)
    MPL_SUCCESS = hex_to_rgb(SUCCESS)
    MPL_WARNING = hex_to_rgb(WARNING)
    return name


def select_palette(topic: str = None, explicit: str = None, output_dir=None) -> str:
    """Picks a palette for this render and applies it.

    - `explicit`, if given and valid, always wins (lets a user pin a look
      with --theme).
    - Otherwise picks randomly, avoiding an immediate repeat of whichever
      palette was used last time (tracked in a small marker file inside
      `output_dir`), so consecutive videos reliably look different from
      each other instead of "randomly" landing on the same one twice.
    """
    if explicit:
        key = explicit.strip().lower().replace(" ", "_")
        if key in PALETTES:
            return apply_palette(key)

    last = None
    marker = None
    if output_dir is not None:
        marker = Path(output_dir) / ".last_theme"
        try:
            if marker.exists():
                last = marker.read_text(encoding="utf-8").strip()
        except Exception:
            last = None

    choices = [p for p in PALETTE_NAMES if p != last] or PALETTE_NAMES
    # deterministic-looking but varied: mix topic text into the RNG seed so
    # the same topic doesn't always land on the same palette by pure luck,
    # while still being reproducible-ish per process run.
    seed_src = f"{topic or ''}-{random.random()}"
    rng = random.Random(hashlib.sha256(seed_src.encode("utf-8")).hexdigest())
    chosen = rng.choice(choices)

    if marker is not None:
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(chosen, encoding="utf-8")
        except Exception:
            pass

    return apply_palette(chosen)

# ---------------------------------------------------------------------------
# FONTS
# ---------------------------------------------------------------------------
# matplotlib ships DejaVu Sans / DejaVu Sans Mono, which is reliable across
# platforms without needing any system fonts to be installed.
_MPL_DATA = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
FONT_REGULAR = str(_MPL_DATA / "DejaVuSans.ttf")
FONT_BOLD = str(_MPL_DATA / "DejaVuSans-Bold.ttf")
FONT_MONO = str(_MPL_DATA / "DejaVuSansMono.ttf")
FONT_MONO_BOLD = str(_MPL_DATA / "DejaVuSansMono-Bold.ttf")
FONT_OBLIQUE = str(_MPL_DATA / "DejaVuSans-Oblique.ttf")

# ---------------------------------------------------------------------------
# LAYOUT
# ---------------------------------------------------------------------------
MARGIN = 64
BOARD_PADDING = 48
TITLE_SIZE = 54
SUBTITLE_SIZE = 30
BODY_SIZE = 30
SMALL_SIZE = 22
CODE_SIZE = 26

# Minimum / default scene duration bounds (seconds) used before narration
# audio length is known.
DEFAULT_SCENE_DURATION = 8
MIN_SCENE_DURATION = 3
MAX_SCENE_DURATION = 45
AUDIO_PADDING = 0.7