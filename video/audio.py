"""video/audio.py - narration generation and audio/video merging.

This module is intentionally thin: the actual Edge TTS call lives in the
top-level `voice.py` module (per the project spec), and this module wires
that narration audio together with a rendered silent scene video clip.
"""

import os
from pathlib import Path

import sys

# allow `import voice` (the top-level module) regardless of CWD
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import voice as voice_module  # top-level voice.py (Edge TTS wrapper)


def get_narration_duration(audio_path) -> float:
    from moviepy import AudioFileClip

    clip = AudioFileClip(str(audio_path))
    duration = clip.duration
    clip.close()
    return duration


def generate_narration_audio(scene: dict, output_dir) -> Path:
    """Generates scene_<id>.mp3 for a scene's narration text and returns its path."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    text = (scene.get("narration") or scene.get("title") or "").strip()
    if not text:
        text = scene.get("title", "This scene has no narration.")
    audio_path = output_dir / f"scene_{scene.get('id')}.mp3"

    # IMPORTANT: read voice_module.DEFAULT_VOICE live, right here, rather
    # than relying on generate_narration()'s own default parameter value.
    # A function's default argument value is bound ONCE when the function
    # is defined (at module import time) -- so even after the frontend
    # does `voice_module.DEFAULT_VOICE = <chosen voice>`, the OLD frozen
    # default would silently keep winning if we never pass `voice=`
    # explicitly. This is what was causing every render to use the
    # original male voice regardless of the language/gender picked in
    # the UI.
    voice_module.generate_narration(text, audio_path, voice=voice_module.DEFAULT_VOICE)
    return audio_path


def merge_audio_video(video_path, audio_path, output_path) -> Path:
    """Merges narration audio onto a rendered (silent) scene video, producing
    scene_<id>.mp4. If the audio is slightly longer than the video
    (edge cases in TTS timing estimation), the video's last frame is
    held to cover the gap rather than cutting the narration short.

    Uses an explicit temp-audio path in the system temp directory (instead
    of MoviePy's default of writing next to the output file) because on
    Windows, project folders with spaces or parentheses in the path (e.g.
    `D:\\files (1)\\AI_Technical_Tutor`) can make MoviePy's default temp
    audio file silently fail to write, producing a video with no audio and
    no visible error.
    """
    import tempfile
    import uuid
    from moviepy import VideoFileClip, AudioFileClip

    video_path = str(video_path)
    audio_path = str(audio_path)
    output_path = str(output_path)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    video_clip = VideoFileClip(video_path)
    audio_clip = AudioFileClip(audio_path)

    print(f"   ↳ video duration={video_clip.duration:.2f}s, audio duration={audio_clip.duration:.2f}s, "
          f"video has_audio={video_clip.audio is not None}")

    if audio_clip.duration > video_clip.duration:
        # freeze the final frame to cover the extra narration time
        extra = audio_clip.duration - video_clip.duration
        from moviepy import ImageClip
        last_frame = video_clip.get_frame(max(video_clip.duration - 0.05, 0))
        freeze = ImageClip(last_frame).with_duration(extra)
        from moviepy import concatenate_videoclips
        video_clip = concatenate_videoclips([video_clip, freeze])

    final_clip = video_clip.with_audio(audio_clip)

    # write the temp audio track MoviePy needs into the OS temp dir, using
    # a plain ASCII filename with no spaces/parentheses, to sidestep any
    # path-escaping problems ffmpeg has on some Windows setups.
    temp_audio_path = str(Path(tempfile.gettempdir()) / f"tutor_audio_{uuid.uuid4().hex}.m4a")

    final_clip.write_videofile(
        output_path, fps=video_clip.fps or 30, codec="libx264", audio_codec="aac",
        temp_audiofile=temp_audio_path, remove_temp=True,
        logger=None, preset="ultrafast", threads=os.cpu_count() or 4,
    )

    # sanity check: confirm the written file actually contains an audio
    # stream, and print a loud warning if it doesn't, instead of failing
    # silently.
    check_clip = VideoFileClip(output_path)
    if check_clip.audio is None:
        print(f"   ⚠  WARNING: {output_path} was written WITHOUT an audio track!")
    check_clip.close()

    video_clip.close()
    audio_clip.close()
    final_clip.close()

    return Path(output_path)