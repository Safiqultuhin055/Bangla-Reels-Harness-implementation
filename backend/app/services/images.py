"""Scene image providers.

- PlaceholderImageProvider: local, instant, clearly-labelled gradient cards. Lets the full pipeline
  run on any PC without a GPU; they are NOT AI images and the UI/manifest says so.
- ComfyUIImageProvider: calls a running ComfyUI server (http API) with a user-supplied workflow.
- Uploaded images are handled by media_service (validated, then cropped to 9:16).
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import logging
import random
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from app.core.config import get_settings

logger = logging.getLogger(__name__)

TARGET_W, TARGET_H = 1080, 1920
NEGATIVE_PROMPT = (
    "text, letters, watermark, logo, signature, deformed hands, extra fingers, blurry, lowres, "
    "nsfw, gore, disfigured, duplicate characters"
)


class ImageGenerationError(RuntimeError):
    pass


@dataclass
class SceneImageRequest:
    project_id: uuid.UUID
    scene_number: int
    visual_prompt: str
    mood: str
    visual_style: str = ""


@dataclass
class GeneratedImage:
    path: Path
    provider: str
    width: int
    height: int
    details: dict


class ImageProvider(Protocol):
    name: str

    def generate(self, request: SceneImageRequest, out_path: Path) -> GeneratedImage: ...


def fit_to_vertical(img: Image.Image, width: int = TARGET_W, height: int = TARGET_H) -> Image.Image:
    """Center-crop + resize any image to exactly width x height (9:16)."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    return ImageOps.fit(img, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))


# --------------------------------------------------------------------------- placeholder
_MOOD_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    "sad": ((20, 30, 60), (90, 110, 150)),
    "melanch": ((25, 30, 55), (110, 100, 140)),
    "hope": ((40, 70, 110), (240, 190, 120)),
    "warm": ((90, 40, 30), (245, 180, 110)),
    "happy": ((240, 150, 60), (255, 225, 150)),
    "joy": ((235, 140, 70), (255, 230, 160)),
    "tense": ((30, 15, 20), (130, 40, 40)),
    "dark": ((10, 10, 20), (60, 60, 90)),
    "love": ((110, 30, 60), (245, 150, 170)),
    "nostalg": ((70, 50, 40), (210, 170, 120)),
    "peace": ((30, 80, 90), (170, 220, 210)),
}


def _palette(mood: str, seed: int) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    m = (mood or "").lower()
    for key, pal in _MOOD_PALETTES.items():
        if key in m:
            return pal
    rnd = random.Random(seed)
    top = tuple(rnd.randint(15, 80) for _ in range(3))
    bottom = tuple(rnd.randint(120, 230) for _ in range(3))
    return top, bottom  # type: ignore[return-value]


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for candidate in ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


class PlaceholderImageProvider:
    name = "placeholder"

    def generate(self, request: SceneImageRequest, out_path: Path) -> GeneratedImage:
        seed = int(hashlib.sha256(f"{request.project_id}:{request.scene_number}".encode()).hexdigest()[:8], 16)
        top, bottom = _palette(request.mood, seed)
        w, h = TARGET_W, TARGET_H
        grad = Image.new("RGB", (1, 256))
        for y in range(256):
            t = y / 255
            grad.putpixel((0, y), tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)))
        img = grad.resize((w, h), Image.Resampling.BICUBIC)

        # soft "bokeh" circles for depth
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        rnd = random.Random(seed)
        for _ in range(14):
            r = rnd.randint(60, 220)
            x, y = rnd.randint(-50, w + 50), rnd.randint(-50, h + 50)
            draw.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, rnd.randint(10, 35)))
        overlay = overlay.filter(ImageFilter.GaussianBlur(30))
        img = Image.alpha_composite(img.convert("RGBA"), overlay)

        draw = ImageDraw.Draw(img)
        draw.text((w / 2, h * 0.40), f"SCENE {request.scene_number}", font=_font(110), fill=(255, 255, 255, 235),
                  anchor="mm")
        mood = (request.mood or "").strip()[:40]
        if mood:
            draw.text((w / 2, h * 0.40 + 120), mood.upper(), font=_font(46), fill=(255, 255, 255, 200), anchor="mm")
        draw.rounded_rectangle((w / 2 - 250, 90, w / 2 + 250, 160), radius=30, fill=(0, 0, 0, 110))
        draw.text((w / 2, 125), "PLACEHOLDER IMAGE", font=_font(38), fill=(255, 220, 120, 255), anchor="mm")

        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.convert("RGB").save(out_path, "PNG", optimize=True)
        return GeneratedImage(path=out_path, provider=self.name, width=w, height=h,
                              details={"placeholder": True, "seed": seed})


# --------------------------------------------------------------------------- ComfyUI
DEFAULT_COMFY_WORKFLOW: dict = {
    "3": {
        "class_type": "KSampler",
        "inputs": {
            "seed": "{{SEED}}", "steps": 25, "cfg": 7.0, "sampler_name": "euler_ancestral", "scheduler": "normal",
            "denoise": 1.0, "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0],
        },
    },
    "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "{{CHECKPOINT}}"}},
    "5": {"class_type": "EmptyLatentImage", "inputs": {"width": "{{WIDTH}}", "height": "{{HEIGHT}}", "batch_size": 1}},
    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{POSITIVE_PROMPT}}", "clip": ["4", 1]}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "{{NEGATIVE_PROMPT}}", "clip": ["4", 1]}},
    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
    "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "bangla_reels", "images": ["8", 0]}},
}


def _fill_placeholders(node: Any, values: dict) -> Any:
    if isinstance(node, dict):
        return {k: _fill_placeholders(v, values) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill_placeholders(v, values) for v in node]
    if isinstance(node, str):
        if node in values:  # whole-value placeholder keeps the native type (int seed/width)
            return values[node]
        for key, val in values.items():
            if key in node:
                node = node.replace(key, str(val))
        return node
    return node


class ComfyUIImageProvider:
    name = "comfyui"

    def __init__(self, base_url: str | None = None, workflow_path: str | None = None, timeout: float | None = None,
                 checkpoint: str = "v1-5-pruned-emaonly.safetensors", gen_width: int = 576, gen_height: int = 1024,
                 client: httpx.Client | None = None):
        settings = get_settings()
        self.base_url = (base_url or settings.comfyui_url).rstrip("/")
        self.workflow_path = workflow_path if workflow_path is not None else settings.comfyui_workflow_path
        self.timeout = timeout or settings.comfyui_timeout_seconds
        self.checkpoint = checkpoint
        self.gen_width, self.gen_height = gen_width, gen_height
        self._client = client

    def _workflow(self) -> dict:
        if self.workflow_path:
            return json.loads(Path(self.workflow_path).read_text(encoding="utf-8"))
        return copy.deepcopy(DEFAULT_COMFY_WORKFLOW)

    def is_available(self) -> bool:
        try:
            with self._http() as client:
                return client.get(f"{self.base_url}/system_stats", timeout=5).status_code == 200
        except httpx.HTTPError:
            return False

    def _http(self) -> httpx.Client:
        return self._client or httpx.Client(timeout=30)

    def generate(self, request: SceneImageRequest, out_path: Path) -> GeneratedImage:
        seed = int(hashlib.sha256(f"{request.project_id}:{request.scene_number}".encode()).hexdigest()[:8], 16)
        positive = f"{request.visual_prompt}. {request.visual_style}. vertical composition, cinematic, highly detailed"
        workflow = _fill_placeholders(
            self._workflow(),
            {
                "{{POSITIVE_PROMPT}}": positive,
                "{{NEGATIVE_PROMPT}}": NEGATIVE_PROMPT,
                "{{SEED}}": seed,
                "{{WIDTH}}": self.gen_width,
                "{{HEIGHT}}": self.gen_height,
                "{{CHECKPOINT}}": self.checkpoint,
            },
        )
        client = self._http()
        try:
            resp = client.post(f"{self.base_url}/prompt", json={"prompt": workflow, "client_id": str(uuid.uuid4())})
            if resp.status_code != 200:
                raise ImageGenerationError(
                    f"ComfyUI rejected the workflow (HTTP {resp.status_code}): {resp.text[:300]}"
                )
            prompt_id = resp.json().get("prompt_id")
            if not prompt_id:
                raise ImageGenerationError("ComfyUI did not return a prompt_id")
            deadline = time.monotonic() + self.timeout
            image_ref = None
            while time.monotonic() < deadline:
                hist = client.get(f"{self.base_url}/history/{prompt_id}")
                if hist.status_code == 200 and prompt_id in hist.json():
                    outputs = hist.json()[prompt_id].get("outputs", {})
                    for node_out in outputs.values():
                        if node_out.get("images"):
                            image_ref = node_out["images"][0]
                            break
                    if image_ref:
                        break
                    status = hist.json()[prompt_id].get("status", {})
                    if status.get("status_str") == "error":
                        raise ImageGenerationError("ComfyUI reported an execution error")
                time.sleep(1.5)
            if not image_ref:
                raise ImageGenerationError(f"ComfyUI did not finish within {self.timeout:.0f}s")
            view = client.get(
                f"{self.base_url}/view",
                params={"filename": image_ref["filename"], "subfolder": image_ref.get("subfolder", ""),
                        "type": image_ref.get("type", "output")},
            )
            if view.status_code != 200:
                raise ImageGenerationError(f"Could not download ComfyUI image (HTTP {view.status_code})")
            img = fit_to_vertical(Image.open(io.BytesIO(view.content)))
        except httpx.HTTPError as exc:
            raise ImageGenerationError(f"Could not reach ComfyUI at {self.base_url}: {type(exc).__name__}") from exc
        finally:
            if self._client is None:
                client.close()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, "PNG", optimize=True)
        return GeneratedImage(path=out_path, provider=self.name, width=img.width, height=img.height,
                              details={"seed": seed, "prompt_id": prompt_id})


def get_image_provider(name: str) -> ImageProvider:
    if name == "comfyui":
        return ComfyUIImageProvider()
    if name == "placeholder":
        return PlaceholderImageProvider()
    raise ImageGenerationError(f"Unknown image provider '{name}'")
