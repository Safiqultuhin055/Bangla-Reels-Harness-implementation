"""Test doubles. Used ONLY by the automated test-suite - never selectable in the application."""

from __future__ import annotations

import json
import threading
import time
import wave
from pathlib import Path

from app.schemas.ai_outputs import (
    NarrationFixOutput,
    QAReviewOutput,
    SocialCopyOutput,
    StoryboardOutput,
    StoryOutput,
)
from app.services import ffmpeg
from app.services.bangla import word_count
from app.services.llm.ollama_client import LLMError, LLMResult, StructuredResult
from app.services.tts.engines import EngineStatus, SynthesisResult, TTSError

STORY = {
    "title": "মায়ের শেষ চিঠি",
    "category": "পারিবারিক",
    "target_audience": "প্রবাসী ও তাদের পরিবার",
    "hook": "একটি পুরনো চিঠি বদলে দিল রাহাতের পুরো জীবন।",
    "summary": "প্রবাসী রাহাত মায়ের মৃত্যুর পর গ্রামে ফিরে একটি না-পাঠানো চিঠি খুঁজে পায়। চিঠিতে লুকিয়ে ছিল মায়ের নীরব ত্যাগের গল্প।",
    "full_story": (
        "রাহাত দশ বছর ধরে দুবাইয়ে কাজ করে। প্রতি মাসে সে বাড়িতে টাকা পাঠাত, কিন্তু মায়ের সাথে কথা বলার সময় হতো না। "
        "মা ফোনে সবসময় বলতেন, আমি ভালো আছি বাবা, তুই খেয়েছিস তো? এক শীতের সকালে খবর এল, মা আর নেই। "
        "রাহাত গ্রামে ফিরে এসে মায়ের পুরনো ট্রাঙ্ক খুলল। সেখানে একটি চিঠি পেল, যা মা কখনো পাঠাননি। "
        "চিঠিতে লেখা ছিল, তুই যে টাকা পাঠাতিস, আমি তার এক পয়সাও খরচ করিনি। সব জমিয়ে রেখেছি তোর জন্য। "
        "আমি শুধু চেয়েছিলাম তুই একবার এসে আমার পাশে বসিস। রাহাতের চোখ ভিজে গেল। "
        "সেই জমানো টাকায় রাহাত গ্রামে একটি ছোট স্কুল গড়ল, নাম দিল মায়ের নামে।"
    ),
    "emotional_climax": "মায়ের চিঠি পড়ে রাহাত বুঝল, মা টাকা নয়, শুধু তার সময় চেয়েছিলেন।",
    "ending": "জমানো টাকায় রাহাত মায়ের নামে গ্রামে একটি স্কুল গড়ল।",
    "moral_message": "বাবা-মাকে টাকার চেয়ে বেশি প্রয়োজন আমাদের সময় আর ভালোবাসা।",
    "visual_style": "cinematic realism, warm golden light, rural Bangladesh, soft film grain, 35mm",
}

_NARRATION = [
    "একটি না-পাঠানো চিঠি বদলে দিল রাহাতের জীবন।",
    "রাহাত দশ বছর ধরে দুবাইয়ে কাজ করে। প্রতি মাসে টাকা পাঠায়, কিন্তু মায়ের সাথে কথা বলার সময় পায় না।",
    "মা ফোনে সবসময় বলতেন, আমি ভালো আছি বাবা। তুই খেয়েছিস তো? রাহাত শুধু বলত, পরে কথা বলব মা।",
    "এক শীতের সকালে খবর এল, মা আর নেই। রাহাত ছুটে এল গ্রামে, কিন্তু অনেক দেরি হয়ে গেছে।",
    "মায়ের পুরনো ট্রাঙ্কে সে একটি চিঠি পেল। মা লিখেছিলেন, তোর পাঠানো সব টাকা জমিয়ে রেখেছি।",
    "আমি শুধু চেয়েছিলাম তুই একবার এসে আমার পাশে বসিস। চিঠি পড়ে রাহাতের চোখ ভিজে গেল।",
    "মায়ের নামে গড়া স্কুলে আজ হাসে শত শিশু।",
]
_SUBTITLES = ["না-পাঠানো চিঠি", "দূরত্বের দশ বছর", "পরে কথা বলব মা", "অনেক দেরি", "জমানো ভালোবাসা", "শুধু একটু সময়",
              "মায়ের নামে স্কুল"]
_VISUALS = [
    "close-up of an old folded letter on a wooden trunk, warm window light, dust in the air",
    "young Bangladeshi man in a work uniform on a Dubai construction site at dusk, looking at his phone",
    "elderly Bangladeshi mother in a white sari holding a keypad phone in a village courtyard",
    "foggy winter morning, young man running along a village dirt road towards a tin-roof house",
    "young man kneeling beside an open tin trunk in a dim room, holding a handwritten letter",
    "tearful young man reading a letter on a veranda, mother's empty chair beside him",
    "children smiling in front of a small village school with a sign, golden hour",
]
_CAMERA = ["slow zoom in", "pan right", "static close-up", "pan left", "slow zoom in", "slow zoom out", "tilt up"]


LONG_NARRATION = " ".join(["মা তার ছেলের জন্য প্রতিদিন অপেক্ষা করছিল"] * 3)  # 21 words: far too long for 5 s
SHORT_FIX = "মা আজও ছেলের পথ চেয়ে থাকেন।"


def storyboard(long_scenes: tuple[int, ...] = ()) -> dict:
    board = _storyboard()
    for scene in board["scenes"]:
        if scene["scene_number"] in long_scenes:
            scene["narration"] = LONG_NARRATION
    return board


def _storyboard() -> dict:
    return {"scenes": [
        {
            "scene_number": i + 1,
            "description": f"Scene {i + 1} of Rahat's story",
            "visual_prompt": _VISUALS[i],
            "character_description": "Rahat: 30-year-old Bangladeshi man, short black hair, light beard; "
                                     "Mother: 65, white sari",
            "camera_direction": _CAMERA[i],
            "lighting": "soft warm natural light",
            "mood": ["mysterious", "lonely", "warm", "sad", "nostalgic", "heartbroken", "hopeful"][i],
            "narration": _NARRATION[i],
            "subtitle_text": _SUBTITLES[i],
            "transition": "fade" if i % 2 == 0 else "dissolve",
        }
        for i in range(7)
    ]}


GOOD_QA = {
    "emotional_quality": 8, "story_consistency": 8, "bangla_grammar": 9, "scene_continuity": 8,
    "narration_quality": 8, "is_safe": True, "safety_notes": "", "issues": [], "summary": "Strong, moving story.",
}
BAD_QA = {
    "emotional_quality": 4, "story_consistency": 6, "bangla_grammar": 7, "scene_continuity": 6,
    "narration_quality": 5, "is_safe": True, "safety_notes": "",
    "issues": [{"severity": "major", "category": "emotion", "scene_number": None,
                "description": "The hook is weak and the climax is rushed.", "suggestion": "Strengthen the hook."}],
    "summary": "Needs a stronger hook.",
}

# Facebook post copy. The last hashtag repeats "#BanglaStory" in another case: the validator drops it (6 remain).
SOCIAL_COPY = {
    "title": "মায়ের না-পাঠানো চিঠি",
    "caption": "একটি চিঠি, যা মা কখনো পাঠাননি।\n"
               "প্রবাসে থাকা রাহাত জানত না, মা তার জন্য কী জমিয়ে রেখেছিলেন।\n"
               "আপনার মায়ের সাথে শেষ কবে মন খুলে কথা বলেছেন? কমেন্টে লিখুন, আর প্রিয়জনের সাথে শেয়ার করুন।",
    "hashtags": ["#মায়েরভালোবাসা", "#প্রবাসজীবন", "#বাংলাগল্প", "#BanglaStory", "#reels", "#MotherLove",
                 "#banglastory"],
}


class FakeLLM:
    """Returns canned, validator-passing outputs and records every call."""

    def __init__(self, *, qa_fail_times: int = 0, fail_story_with: LLMError | None = None,
                 long_scenes: tuple[int, ...] = (), fix_narration: bool = True,
                 fail_social_with: LLMError | None = None):
        self.calls: list[tuple[str, list[dict]]] = []
        self.long_scenes = long_scenes
        self.fix_narration = fix_narration
        self.qa_fail_times = qa_fail_times
        self.fail_story_with = fail_story_with
        self.fail_social_with = fail_social_with
        self.model = "fake-model"

    def generate_structured(self, messages, schema, *, temperature=0.7, max_tokens=6000, max_attempts=3):
        self.calls.append((schema.__name__, messages))
        if schema is StoryOutput:
            if self.fail_story_with is not None:
                raise self.fail_story_with
            payload = STORY
        elif schema is StoryboardOutput:
            payload = storyboard(self.long_scenes)
        elif schema is NarrationFixOutput:  # returns a fix for every scene; the agent applies only its targets
            line = SHORT_FIX if self.fix_narration else LONG_NARRATION
            payload = {"scenes": [{"scene_number": n, "narration": line} for n in range(1, 8)]}
        elif schema is QAReviewOutput:
            qa_calls = sum(1 for name, _ in self.calls if name == "QAReviewOutput")
            payload = BAD_QA if qa_calls <= self.qa_fail_times else GOOD_QA
        elif schema is SocialCopyOutput:
            if self.fail_social_with is not None:
                raise self.fail_social_with
            payload = SOCIAL_COPY
        else:  # pragma: no cover
            raise AssertionError(f"unexpected schema {schema}")
        raw = json.dumps(payload, ensure_ascii=False)
        data = schema.model_validate(payload)
        return StructuredResult(data=data, attempts=1,
                                results=[LLMResult(text=raw, model=self.model, prompt_tokens=100, completion_tokens=200,
                                                   latency_ms=5)], last_raw=raw)

    def count(self, schema_name: str) -> int:
        return sum(1 for name, _ in self.calls if name == schema_name)


class FakeTTS:
    """Test-only engine: a sine tone whose length follows normal Bangla speaking pace."""

    name = "fake-test-tts"
    max_concurrency = 1

    def __init__(self, available: bool = True):
        self.available = available
        self.calls = 0
        self.active = 0  # synthesize() calls running right now
        self.peak = 0    # most calls that ever ran at the same time
        self._lock = threading.Lock()

    def status(self) -> EngineStatus:
        return EngineStatus(self.name, self.available, "test tone generator" if self.available else "disabled in test",
                            "n/a", "n/a")

    def _enter(self) -> None:
        with self._lock:
            self.calls += 1
            self.active += 1
            self.peak = max(self.peak, self.active)

    def _leave(self) -> None:
        with self._lock:
            self.active -= 1

    @staticmethod
    def _duration(text: str, speed: float) -> float:
        return round(word_count(text) / 2.2 / speed + 0.4, 2)

    def synthesize(self, text: str, out_path: Path, speed: float = 1.0) -> SynthesisResult:
        self._enter()
        try:
            duration = self._duration(text, speed)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            ffmpeg.run_ffmpeg(["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}", "-ar", "16000",
                               "-ac", "1", str(out_path)])
            return SynthesisResult(out_path, ffmpeg.audio_duration(out_path), 16000, "test-tone")
        finally:
            self._leave()


class SlowFakeTTS(FakeTTS):
    """Network-like test engine: each call waits `delay` seconds (like a cloud request), then writes a silent WAV
    without FFmpeg. Narrations listed in `failures` raise TTSError after waiting that many seconds."""

    name = "fake-slow-tts"

    def __init__(self, delay: float = 0.3, max_concurrency: int = 3, failures: dict[str, float] | None = None):
        super().__init__()
        self.delay = delay
        self.max_concurrency = max_concurrency
        self.failures = dict(failures or {})

    def synthesize(self, text: str, out_path: Path, speed: float = 1.0) -> SynthesisResult:
        self._enter()
        try:
            if text in self.failures:
                time.sleep(self.failures[text])
                raise TTSError("simulated network failure")
            time.sleep(self.delay)
            duration = self._duration(text, speed)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(out_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(bytes(2 * int(duration * 16000)))
            return SynthesisResult(out_path, duration, 16000, "test-slow")
        finally:
            self._leave()
