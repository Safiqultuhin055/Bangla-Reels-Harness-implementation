"""Uploads, storage safety, FFmpeg rendering and final video QA."""

from __future__ import annotations

import io
import uuid

import pytest
from PIL import Image

from app.agents.video_qa import FinalVideoQAAgent, VideoExpectations
from app.services import ffmpeg, storage
from app.services.images import PlaceholderImageProvider, SceneImageRequest
from app.services.renderer import RenderOptions, RenderScene, VideoRenderer, plan_timeline, xfade_name
from app.services.timing import build_timing
from tests.conftest import auth
from tests.test_api import BRIEF

API = "/api/v1"


def _png(w: int = 800, h: int = 1200, color=(200, 120, 80)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def _awaiting_project(client, editor):
    pid = client.post(f"{API}/projects", json=BRIEF, headers=auth(editor)).json()["id"]
    client.post(f"{API}/projects/{pid}/generate-story", headers=auth(editor))
    return pid, client.get(f"{API}/projects/{pid}", headers=auth(editor)).json()


# --------------------------------------------------------------------------- storage
@pytest.mark.parametrize("bad", ["../secret.txt", "images/../../x", "C:/Windows/win.ini", "/etc/passwd", ""])
def test_storage_rejects_traversal(bad):
    with pytest.raises(storage.StorageError):
        storage.resolve(bad)


# --------------------------------------------------------------------------- uploads
def test_scene_image_upload_is_validated_and_cropped(client, editor, fakes):
    pid, d = _awaiting_project(client, editor)
    sid = d["story"]["scenes"][2]["id"]
    url = f"{API}/projects/{pid}/scenes/{sid}/image"

    r = client.post(url, files={"file": ("photo.png", _png(), "image/png")}, headers=auth(editor))
    assert r.status_code == 201, r.text
    assert r.json()["image_provider"] == "upload"
    img = client.get(r.json()["image_url"])
    assert Image.open(io.BytesIO(img.content)).size == (1080, 1920)

    fake = client.post(url, files={"file": ("evil.png", b"<?php echo 1; ?>", "image/png")}, headers=auth(editor))
    assert fake.status_code == 422 and fake.json()["error"]["code"] == "invalid_upload"
    tiny = client.post(url, files={"file": ("t.png", _png(100, 100), "image/png")}, headers=auth(editor))
    assert tiny.status_code == 422
    gif = io.BytesIO()
    Image.new("RGB", (900, 900)).save(gif, "GIF")
    resp = client.post(url, files={"file": ("a.gif", gif.getvalue(), "image/gif")}, headers=auth(editor))
    assert resp.status_code == 422


def test_uploaded_image_is_kept_by_media_production(client, editor, fakes, preview_quality):
    pid, d = _awaiting_project(client, editor)
    sid = d["story"]["scenes"][0]["id"]
    client.post(f"{API}/projects/{pid}/scenes/{sid}/image", files={"file": ("p.png", _png(), "image/png")},
                headers=auth(editor))
    client.post(f"{API}/projects/{pid}/approve", json={}, headers=auth(editor))
    d = client.get(f"{API}/projects/{pid}", headers=auth(editor)).json()
    assert d["status"] == "completed", d["status_message"]
    assert d["story"]["scenes"][0]["image_provider"] == "upload"
    assert d["media"]["placeholder_images"] == 6


def test_upload_size_limit(client, editor, fakes, monkeypatch):
    pid, d = _awaiting_project(client, editor)
    from app.core.config import get_settings

    monkeypatch.setattr(type(get_settings()), "max_upload_bytes", property(lambda self: 1000))
    r = client.post(f"{API}/projects/{pid}/scenes/{d['story']['scenes'][0]['id']}/image",
                    files={"file": ("p.png", _png(), "image/png")}, headers=auth(editor))
    assert r.status_code == 413


def test_music_upload_validation(client, editor, fakes, tmp_path):
    pid, _ = _awaiting_project(client, editor)
    wav = tmp_path / "music.wav"
    ffmpeg.run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=220:duration=8", str(wav)])
    r = client.post(f"{API}/projects/{pid}/music", files={"file": ("song.wav", wav.read_bytes(), "audio/wav")},
                    headers=auth(editor))
    assert r.status_code == 201, r.text
    assert r.json()["duration_seconds"] == pytest.approx(8, abs=0.2)
    bad = client.post(f"{API}/projects/{pid}/music", files={"file": ("x.mp3", b"not audio", "audio/mpeg")},
                      headers=auth(editor))
    assert bad.status_code == 422
    exe = client.post(f"{API}/projects/{pid}/music", files={"file": ("x.exe", b"MZ", "application/octet-stream")},
                      headers=auth(editor))
    assert exe.status_code == 422
    assert client.delete(f"{API}/projects/{pid}/music", headers=auth(editor)).status_code == 204


# --------------------------------------------------------------------------- renderer
def _scenes(tmp_path, long_scene: int | None = None) -> list[RenderScene]:
    prov = PlaceholderImageProvider()
    pid = uuid.uuid4()
    out = []
    for slot in build_timing(60):
        n = slot.scene_number
        img = prov.generate(SceneImageRequest(pid, n, "prompt", "warm"), tmp_path / f"img{n}.png").path
        voice = tmp_path / f"v{n}.wav"
        dur = slot.duration + 2.5 if n == long_scene else slot.duration - 1.2
        ffmpeg.run_ffmpeg(["-f", "lavfi", "-i", f"sine=frequency={300 + n * 30}:duration={dur}", "-ar", "16000",
                           str(voice)])
        out.append(RenderScene(n, img, slot.duration, voice, ffmpeg.audio_duration(voice), "slow zoom in", "fade",
                               "মা প্রতিদিন ভোরে উঠে রান্না করতেন। কেউ জানত না।", "মায়ের ভালোবাসা"))
    return out


def test_plan_timeline_speeds_up_then_extends(tmp_path):
    opts = RenderOptions()
    scenes = [RenderScene(1, tmp_path / "a.png", 10, tmp_path / "a.wav", 10.0),
              RenderScene(2, tmp_path / "b.png", 10, tmp_path / "b.wav", 14.0)]
    plan = plan_timeline(scenes, opts)
    assert plan[0].tempo == pytest.approx(10 / 9.4, abs=1e-3) and plan[0].duration == 10
    assert plan[1].tempo == 1.25 and plan[1].duration > 10 and plan[1].extended_by > 0
    assert plan[1].start == plan[0].duration


def test_xfade_mapping():
    assert xfade_name("fade to black") == "fadeblack"
    assert xfade_name("Slide Left") == "slideleft"
    assert xfade_name("anything else") == "fade"


@pytest.mark.slow
def test_render_preview_and_validate(tmp_path):
    scenes = _scenes(tmp_path, long_scene=4)
    music = tmp_path / "music.wav"
    ffmpeg.run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=180:duration=15", "-ac", "2", str(music)])
    result = VideoRenderer(tmp_path / "job").render(scenes, RenderOptions(quality="preview", music_path=music),
                                                    tmp_path / "out.mp4")
    info = ffmpeg.media_info(result.output_path)
    assert (info.width, info.height) == (540, 960) and info.video_codec == "h264" and info.audio_codec == "aac"
    assert abs(info.duration - result.total_duration) < 0.3
    assert result.manifest["scene_order"] == list(range(1, 8)) and result.manifest["has_music"]
    assert result.manifest["scenes"][3]["tempo"] > 1.0
    assert {"narration_s", "clips_s", "compose_s"} <= set(result.timings)
    assert [t["scene"] for t in result.timings["scenes"]] == list(range(1, 8))

    expect = VideoExpectations(width=540, height=960, planned_duration=60, timeline_duration=result.total_duration)
    report = FinalVideoQAAgent().run(result.output_path, expect, result.manifest, result.srt_path)
    assert report["passed"], [c for c in report["checks"] if not c["passed"]]

    wrong = VideoExpectations(width=1080, height=1920, planned_duration=60, timeline_duration=result.total_duration,
                              full_decode=False)
    report = FinalVideoQAAgent().run(result.output_path, wrong, result.manifest, result.srt_path)
    assert not report["passed"]
    assert {c["name"] for c in report["checks"] if not c["passed"]} == {"resolution"}


def test_video_qa_detects_missing_and_corrupt_files(tmp_path):
    expect = VideoExpectations(width=540, height=960, planned_duration=60, timeline_duration=60)
    missing = FinalVideoQAAgent().run(tmp_path / "nope.mp4", expect, {}, None)
    assert not missing["passed"]
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"\x00" * 2048)
    corrupt = FinalVideoQAAgent().run(junk, expect, {}, None)
    assert not corrupt["passed"]
    assert any(c["name"] == "container_readable" and not c["passed"] for c in corrupt["checks"])
