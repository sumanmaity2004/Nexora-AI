"""
voice.py

Edge TTS narration generation.

Handles:
  - text -> MP3 generation via edge-tts
  - reliable, cross-platform path handling with pathlib
  - automatic creation of missing output directories
  - graceful retry if the TTS call fails transiently
"""

import asyncio
from pathlib import Path

import edge_tts

DEFAULT_VOICE = "en-US-GuyNeural"
DEFAULT_LANGUAGE = "english"

# ---------------------------------------------------------------------------
# LANGUAGE / VOICE CATALOG
# ---------------------------------------------------------------------------
# Maps a friendly language key -> display name, script family (used by
# agents/lesson_agent.py to decide whether on-screen text can also be
# localized -- our bundled fonts only render latin/cyrillic/greek glyphs)
# and a male/female Edge TTS neural voice. Narration AUDIO works for every
# language here regardless of script, since edge-tts synthesizes speech
# straight from Unicode text -- it never needs to be drawn with a font.
#
# NOTE on the Indian-language entries below: verified against Microsoft's
# live Edge TTS voice catalog via list_indian_voices.py. Punjabi (pa-IN)
# and Odia (or-IN) were initially added from memory but do NOT actually
# exist in Edge TTS's catalog -- they were removed after verification.
# The 10 Indian locales below (plus English-India) are confirmed real.
# If a voice name ever stops working, re-run list_indian_voices.py to
# check whether Microsoft renamed/retired it.
LANGUAGES = {
    "english":            {"name": "English (US)",        "script": "latin",      "voices": {"female": "en-US-JennyNeural",   "male": "en-US-GuyNeural"}},
    "english_uk":         {"name": "English (UK)",         "script": "latin",      "voices": {"female": "en-GB-SoniaNeural",   "male": "en-GB-RyanNeural"}},
    "english_in":         {"name": "English (India)",      "script": "latin",      "voices": {"female": "en-IN-NeerjaNeural",  "male": "en-IN-PrabhatNeural"}},
    "english_au":         {"name": "English (Australia)",  "script": "latin",      "voices": {"female": "en-AU-NatashaNeural", "male": "en-AU-WilliamNeural"}},

    # --- Indian languages ---------------------------------------------------
    "hindi":              {"name": "Hindi",                "script": "devanagari", "voices": {"female": "hi-IN-SwaraNeural",   "male": "hi-IN-MadhurNeural"}},
    "bengali":            {"name": "Bengali",               "script": "bengali",    "voices": {"female": "bn-IN-TanishaaNeural", "male": "bn-IN-BashkarNeural"}},
    "tamil":              {"name": "Tamil",                 "script": "tamil",      "voices": {"female": "ta-IN-PallaviNeural", "male": "ta-IN-ValluvarNeural"}},
    "telugu":             {"name": "Telugu",                "script": "telugu",     "voices": {"female": "te-IN-ShrutiNeural",  "male": "te-IN-MohanNeural"}},
    "marathi":            {"name": "Marathi",                "script": "devanagari", "voices": {"female": "mr-IN-AarohiNeural",  "male": "mr-IN-ManoharNeural"}},
    "gujarati":           {"name": "Gujarati",               "script": "gujarati",   "voices": {"female": "gu-IN-DhwaniNeural",  "male": "gu-IN-NiranjanNeural"}},
    "kannada":            {"name": "Kannada",                "script": "kannada",    "voices": {"female": "kn-IN-SapnaNeural",   "male": "kn-IN-GaganNeural"}},
    "malayalam":          {"name": "Malayalam",              "script": "malayalam",  "voices": {"female": "ml-IN-SobhanaNeural", "male": "ml-IN-MidhunNeural"}},
    "urdu_in":            {"name": "Urdu (India)",           "script": "arabic",     "voices": {"female": "ur-IN-GulNeural",     "male": "ur-IN-SalmanNeural"}},

    "spanish":            {"name": "Spanish (Spain)",      "script": "latin",      "voices": {"female": "es-ES-ElviraNeural",  "male": "es-ES-AlvaroNeural"}},
    "spanish_mx":         {"name": "Spanish (Mexico)",     "script": "latin",      "voices": {"female": "es-MX-DaliaNeural",   "male": "es-MX-JorgeNeural"}},
    "french":             {"name": "French",               "script": "latin",      "voices": {"female": "fr-FR-DeniseNeural",  "male": "fr-FR-HenriNeural"}},
    "german":             {"name": "German",               "script": "latin",      "voices": {"female": "de-DE-KatjaNeural",   "male": "de-DE-ConradNeural"}},
    "italian":            {"name": "Italian",               "script": "latin",      "voices": {"female": "it-IT-ElsaNeural",    "male": "it-IT-DiegoNeural"}},
    "portuguese_br":      {"name": "Portuguese (Brazil)",  "script": "latin",      "voices": {"female": "pt-BR-FranciscaNeural", "male": "pt-BR-AntonioNeural"}},
    "russian":            {"name": "Russian",               "script": "cyrillic",   "voices": {"female": "ru-RU-SvetlanaNeural", "male": "ru-RU-DmitryNeural"}},
    "arabic":             {"name": "Arabic",                "script": "arabic",     "voices": {"female": "ar-SA-ZariyahNeural", "male": "ar-SA-HamedNeural"}},
    "chinese":            {"name": "Chinese (Mandarin)",   "script": "cjk",        "voices": {"female": "zh-CN-XiaoxiaoNeural", "male": "zh-CN-YunxiNeural"}},
    "japanese":           {"name": "Japanese",              "script": "cjk",        "voices": {"female": "ja-JP-NanamiNeural",  "male": "ja-JP-KeitaNeural"}},
    "korean":             {"name": "Korean",                 "script": "cjk",        "voices": {"female": "ko-KR-SunHiNeural",   "male": "ko-KR-InJoonNeural"}},
    "turkish":            {"name": "Turkish",                "script": "latin",      "voices": {"female": "tr-TR-EmelNeural",    "male": "tr-TR-AhmetNeural"}},
    "indonesian":         {"name": "Indonesian",             "script": "latin",      "voices": {"female": "id-ID-GadisNeural",   "male": "id-ID-ArdiNeural"}},
    "vietnamese":         {"name": "Vietnamese",             "script": "latin",      "voices": {"female": "vi-VN-HoaiMyNeural",  "male": "vi-VN-NamMinhNeural"}},
    "dutch":              {"name": "Dutch",                  "script": "latin",      "voices": {"female": "nl-NL-FennaNeural",   "male": "nl-NL-MaartenNeural"}},
}


def list_languages():
    """Returns [(key, display_name), ...] sorted by display name, for
    building a CLI menu or a UI dropdown."""
    return sorted(((k, v["name"]) for k, v in LANGUAGES.items()), key=lambda kv: kv[1])


def resolve_voice(language: str = DEFAULT_LANGUAGE, gender: str = "female") -> str:
    """Resolves a (language, gender) pair to a concrete Edge TTS voice id.
    Falls back to English/female on any unrecognized input rather than
    raising, so a typo never blocks a whole render."""
    key = (language or DEFAULT_LANGUAGE).strip().lower().replace(" ", "_").replace("-", "_")
    gender = (gender or "female").strip().lower()
    entry = LANGUAGES.get(key, LANGUAGES[DEFAULT_LANGUAGE])
    voices = entry["voices"]
    return voices.get(gender, voices.get("female", next(iter(voices.values()))))


def language_script(language: str = DEFAULT_LANGUAGE) -> str:
    """Returns the script family ('latin', 'cyrillic', 'devanagari', 'arabic',
    'cjk', ...) for a language key, used to decide whether on-screen text can
    safely be localized too (our bundled fonts only render latin/cyrillic)."""
    key = (language or DEFAULT_LANGUAGE).strip().lower().replace(" ", "_").replace("-", "_")
    return LANGUAGES.get(key, LANGUAGES[DEFAULT_LANGUAGE])["script"]


async def _synthesize(text: str, output_path: Path, voice: str):
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(str(output_path))


def generate_narration(text: str, output_path, voice: str = DEFAULT_VOICE, retries: int = 2) -> Path:
    """Generates narration audio for `text` and saves it to `output_path`
    (any missing parent directories are created automatically). Returns the
    Path to the generated MP3.

    Never produces an invalid path like `output\\test_voice.mp3` when the
    output directory doesn't exist -- the directory is always created
    first via `Path.mkdir(parents=True, exist_ok=True)`.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    clean_text = (text or "").strip()
    if not clean_text:
        clean_text = "No narration was provided for this scene."

    last_error = None
    for attempt in range(retries + 1):
        try:
            asyncio.run(_synthesize(clean_text, output_path, voice))
            if output_path.exists() and output_path.stat().st_size > 0:
                return output_path
            raise RuntimeError("Edge TTS produced an empty audio file.")
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            print(f"⚠  Voice generation attempt {attempt + 1} failed: {exc}")

    raise RuntimeError(f"Failed to generate narration audio after {retries + 1} attempts: {last_error}")


if __name__ == "__main__":
    # quick manual smoke test: `python voice.py`
    test_path = Path("output") / "test_voice.mp3"
    generate_narration("This is a test of the AI Technical Classroom Tutor voice system.", test_path)
    print(f"✓ Wrote {test_path.resolve()}")