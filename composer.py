"""
composer.py

Orchestrates the full per-scene pipeline and the final assembly:

    scene JSON -> narration audio (Edge TTS) -> actual narration duration
                -> silent visual clip rendered to that duration
                -> merge audio + video -> scene_N.mp4
    all scene_N.mp4 -> concatenated (with crossfade transitions) -> output/final_lesson.mp4

A failure in any single scene (audio OR visual) is caught, logged, and
skipped -- the rest of the lesson still renders. The final video is only
built if at least one scene succeeded.
"""

import os
from pathlib import Path

from video import renderer, theme
from video import audio as audio_module

# How long consecutive scenes overlap/blend into each other. Every scene
# is already tagged "transition": "fade" by the lesson agent -- this is
# what actually makes use of that field, so back-to-back scenes blend
# instead of hard-cutting like a slideshow.
TRANSITION_DURATION = 0.5


def render_lesson(lesson: dict, output_dir="output", theme_name: str = None, on_progress=None) -> Path:
    """`on_progress`, if given, is called as on_progress(scene_id, total_scenes,
    scene_title, success) right after each scene finishes (success or failure)
    -- lets a caller (e.g. a Streamlit progress bar) show live % completion
    instead of only finding out at the very end."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    scenes = lesson.get("scenes") or []
    if not scenes:
        raise RuntimeError("Lesson has zero scenes -- nothing to render.")

    # Pick a color palette for THIS video. Randomized (avoiding an immediate
    # repeat of the previous run's palette) unless the caller pins one via
    # `theme_name` / --theme, so consecutive generations look visually
    # distinct from each other instead of every video sharing one fixed
    # navy-blue look.
    chosen_palette = theme.select_palette(
        topic=lesson.get("topic"), explicit=theme_name, output_dir=output_dir,
    )
    print(f"🎨 Theme: {chosen_palette}  (pass --theme to pin one, e.g. --theme {chosen_palette})")

    final_scene_paths = []
    succeeded = 0

    print("\nRENDERING VIDEO\n")

    for raw_scene in scenes:
        scene = renderer.validate_scene(raw_scene)
        scene_id = scene["id"]
        label = f"Scene {scene_id}/{len(scenes)} ({scene['type']}) — {scene['title']}"
        scene_success = False
        try:
            # 1) narration audio first, so we know its real duration
            audio_path = audio_module.generate_narration_audio(scene, output_dir)
            narration_duration = audio_module.get_narration_duration(audio_path)
            scene["duration"] = max(
                theme.MIN_SCENE_DURATION,
                min(narration_duration + theme.AUDIO_PADDING, theme.MAX_SCENE_DURATION),
            )

            # 2) render the silent visual clip to match that duration
            silent_path = output_dir / f"scene_{scene_id}_silent.mp4"
            renderer.render_scene(scene, silent_path)

            # 3) merge audio + video into the final per-scene file
            final_path = output_dir / f"scene_{scene_id}.mp4"
            audio_module.merge_audio_video(silent_path, audio_path, final_path)

            final_scene_paths.append(final_path)
            succeeded += 1
            scene_success = True
            print(f"{label} ✓")
        except Exception as exc:  # noqa: BLE001 - keep the pipeline alive
            print(f"{label} ❌\n   Error: {exc}")
        finally:
            if on_progress:
                try:
                    on_progress(scene_id, len(scenes), scene["title"], scene_success)
                except Exception:  # noqa: BLE001 - a broken UI callback must never kill the render
                    pass

    print(f"\nSuccessfully rendered: {succeeded} / {len(scenes)} scenes")

    if not final_scene_paths:
        raise RuntimeError(
            "Zero scenes rendered successfully. Stopping -- check the errors above."
        )

    print("\nCOMBINING VIDEO\n")
    final_video_path = output_dir / "final_lesson.mp4"
    concatenate_scenes(final_scene_paths, final_video_path)
    print(f"✓ Final video created: {final_video_path}")
    return final_video_path


def _ffprobe_info(path):
    """Fast, metadata-only probe (no frame decoding) -- returns
    (duration_seconds, has_audio)."""
    import subprocess
    import json

    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_entries", "format=duration", "-show_streams", str(path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    duration = float(data["format"]["duration"])
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    return duration, has_audio


def _xfade_concatenate(scene_paths, output_path, transition_duration: float, fps: int):
    """Combines scenes with a single native-ffmpeg filter_complex chain of
    xfade (video) + acrossfade (audio) transitions, run as ONE ffmpeg
    process. This is the fast path: MoviePy's CompositeVideoClip approach
    (see `_moviepy_crossfade_concatenate` below) pipes every frame of the
    whole video through Python to blend it, which is the actual bottleneck
    in "combining" a lesson -- not the final encode. Doing the blend
    natively inside ffmpeg instead skips that Python-per-frame overhead
    entirely.

    Only handles the common case where every scene has its own narration
    audio (true whenever TTS succeeded for all scenes) so the audio
    crossfade chain lines up 1:1 with the video one. If any scene is
    missing audio, raises so the caller falls back to the always-correct
    (if slower) MoviePy path instead of risking a desynced audio track.
    """
    import subprocess

    n = len(scene_paths)
    infos = [_ffprobe_info(p) for p in scene_paths]
    durations = [d for d, _ in infos]
    has_audio = [a for _, a in infos]

    if not all(has_audio):
        raise RuntimeError("not every scene has an audio stream -- skipping the fast xfade path")

    if n == 1:
        # nothing to transition between -- just copy the one clip through.
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(scene_paths[0]), "-c", "copy", str(output_path)],
            check=True, capture_output=True, text=True,
        )
        return output_path

    inputs = []
    for p in scene_paths:
        inputs += ["-i", str(p)]

    filter_parts = []
    v_label = "0:v"
    a_label = "0:a"
    cumulative = durations[0]
    for i in range(1, n):
        offset = max(cumulative - transition_duration, 0.0)
        v_out, a_out = f"v{i}", f"a{i}"
        filter_parts.append(
            f"[{v_label}][{i}:v]xfade=transition=fade:duration={transition_duration}:offset={offset:.3f}[{v_out}]"
        )
        filter_parts.append(f"[{a_label}][{i}:a]acrossfade=d={transition_duration}[{a_out}]")
        v_label, a_label = v_out, a_out
        cumulative = cumulative - transition_duration + durations[i]

    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", ";".join(filter_parts),
        "-map", f"[{v_label}]", "-map", f"[{a_label}]",
        "-c:v", "libx264", "-preset", "ultrafast", "-r", str(fps),
        "-c:a", "aac",
        str(output_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return output_path


def _moviepy_crossfade_concatenate(clips, transition_duration: float):
    """Overlaps consecutive scenes by `transition_duration` seconds with a
    video crossfade + audio fade, so one scene blends into the next
    instead of a hard slideshow-style cut. If a single scene has no audio
    (a failed narration that still produced a silent clip), it's handled
    gracefully -- no crash, just no audio fade for that clip."""
    from moviepy import CompositeVideoClip, CompositeAudioClip, vfx, afx

    positioned_video = []
    positioned_audio = []
    cursor = 0.0

    for i, clip in enumerate(clips):
        if i == 0:
            v = clip
            start = 0.0
        else:
            start = max(cursor - transition_duration, 0.0)
            v = clip.with_effects([vfx.CrossFadeIn(transition_duration)])

        positioned_video.append(v.with_start(start))

        if clip.audio is not None:
            a = clip.audio
            if i != 0:
                a = a.with_effects([afx.AudioFadeIn(transition_duration)])
            positioned_audio.append(a.with_start(start))

        cursor = start + clip.duration

    total_size = clips[0].size
    final_video = CompositeVideoClip(positioned_video, size=total_size).with_duration(cursor)

    if positioned_audio:
        final_audio = CompositeAudioClip(positioned_audio)
        final_video = final_video.with_audio(final_audio)

    return final_video


def concatenate_scenes(scene_paths, output_path, transition_duration: float = TRANSITION_DURATION) -> Path:
    import tempfile
    import uuid

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    for p in scene_paths:
        dur, has_audio = _ffprobe_info(p)
        print(f"   ↳ {Path(p).name}: duration={dur:.2f}s, has_audio={has_audio}")

    try:
        _xfade_concatenate(scene_paths, output_path, transition_duration, theme.FPS)
        print(f"   ↳ crossfade transitions applied natively via ffmpeg ({transition_duration}s between scenes) — fast path")
        dur, has_audio = _ffprobe_info(output_path)
        if has_audio:
            print(f"\n✓ final_lesson.mp4 confirmed to have an audio track ({dur:.2f}s)")
        else:
            print(f"\n⚠  WARNING: final_lesson.mp4 was written WITHOUT an audio track!")
        return output_path
    except Exception as exc:  # noqa: BLE001 - fall back to the slower but always-correct MoviePy path
        print(f"⚠  Fast native crossfade failed ({exc}); falling back to MoviePy compositing.")

    from moviepy import VideoFileClip, concatenate_videoclips

    clips = [VideoFileClip(str(p)) for p in scene_paths]

    # explicit ASCII temp-audio path in the OS temp dir, not the project
    # folder -- avoids ffmpeg path issues on Windows paths with spaces or
    # parentheses (e.g. "D:\files (1)\AI_Technical_Tutor").
    temp_audio_path = str(Path(tempfile.gettempdir()) / f"tutor_final_audio_{uuid.uuid4().hex}.m4a")

    try:
        final = _moviepy_crossfade_concatenate(clips, transition_duration)
        print(f"   ↳ crossfade transitions applied ({transition_duration}s between scenes)")
    except Exception as exc:  # noqa: BLE001 - never let a transition bug break the whole video
        print(f"⚠  Crossfade transition failed ({exc}); falling back to hard cuts.")
        final = concatenate_videoclips(clips, method="compose")

    try:
        final.write_videofile(
            str(output_path), fps=theme.FPS, codec="libx264", audio_codec="aac",
            temp_audiofile=temp_audio_path, remove_temp=True,
            logger=None,
            # "ultrafast" trades a slightly larger file for a MUCH faster
            # encode than the old "medium" preset. Also hand ffmpeg every
            # CPU core instead of the single-thread default.
            preset="ultrafast",
            threads=os.cpu_count() or 4,
        )
        final.close()
    finally:
        for clip in clips:
            clip.close()

    check_clip = VideoFileClip(str(output_path))
    if check_clip.audio is None:
        print(f"\n⚠  WARNING: final_lesson.mp4 was written WITHOUT an audio track!")
    else:
        print(f"\n✓ final_lesson.mp4 confirmed to have an audio track ({check_clip.duration:.2f}s)")
    check_clip.close()

    return output_path