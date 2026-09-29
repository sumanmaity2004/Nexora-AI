"""
list_indian_voices.py

Prints every Edge TTS voice whose locale is an Indian language, straight
from Microsoft's live catalog. Run this once after updating voice.py's
LANGUAGES dict to confirm the exact voice IDs are still correct --
Microsoft occasionally renames/adds/retires neural voices.

Run from the project root (needs internet access -- this calls Microsoft's
Edge TTS endpoint, the same one narration generation uses):
    python list_indian_voices.py
"""

import asyncio

import edge_tts

# locale prefixes for every Indian language currently in voice.py
INDIAN_LOCALE_PREFIXES = (
    "hi-IN", "bn-IN", "ta-IN", "te-IN", "mr-IN", "gu-IN",
    "kn-IN", "ml-IN", "ur-IN", "en-IN",
)


async def main():
    voices = await edge_tts.list_voices()
    matches = [v for v in voices if v["Locale"].startswith(INDIAN_LOCALE_PREFIXES)]
    matches.sort(key=lambda v: (v["Locale"], v["Gender"]))

    if not matches:
        print("No Indian-language voices returned -- check your internet connection.")
        return

    current_locale = None
    for v in matches:
        if v["Locale"] != current_locale:
            current_locale = v["Locale"]
            print(f"\n{current_locale}")
        print(f"  {v['ShortName']:<28} {v['Gender']}")

    print(f"\n{len(matches)} voices found. Compare each ShortName against the")
    print("corresponding entry in voice.py's LANGUAGES dict and fix any mismatch.")


if __name__ == "__main__":
    asyncio.run(main())