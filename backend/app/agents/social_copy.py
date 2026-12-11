"""Social copy - the Facebook post (title, caption, hashtags) that accompanies an approved Reel.

Side work after human approval: it reads the approved story and its 7 scenes and never changes them or the
project status. One small request; the reply is checked by SocialCopyOutput (Bangla title and caption, 2-5
caption lines without hashtags, 5-12 clean hashtags mixing Bangla and English).
"""

from __future__ import annotations

from app.agents.story_generator import StructuredLLM
from app.schemas.ai_outputs import (
    SOCIAL_CAPTION_LINES,
    SOCIAL_CAPTION_MAX,
    SOCIAL_HASHTAGS,
    SOCIAL_TITLE_MAX,
    SocialCopyOutput,
)
from app.services.llm.ollama_client import StructuredResult

SYSTEM = f"""You are a Bangla social media editor. You write the Facebook post that accompanies a short, emotional
vertical video (a Facebook Reel). The user describes the Reel's story and its narration.

Rules:
- title: a short, touching Bangla headline in Bengali script, at most {SOCIAL_TITLE_MAX} characters, no hashtags.
- caption: {SOCIAL_CAPTION_LINES[0]} to {SOCIAL_CAPTION_LINES[1]} short lines of natural Bangla (Bengali script), \
separated by "\\n", at most {SOCIAL_CAPTION_MAX} characters in total.
  Line 1 is an emotional hook that makes people stop scrolling.
  The middle line(s) touch the story's feeling or message WITHOUT giving away the ending.
  The last line is a gentle call to action, e.g. invite viewers to share their own experience in the comments
  or to share the video with someone they love. Never beg for likes or followers.
  No hashtags in the caption. At most two emojis. Do not invent facts that are not in the story.
- hashtags: {SOCIAL_HASHTAGS[0]} to {SOCIAL_HASHTAGS[1]} hashtags. Each is "#" followed by one word or joined words \
WITHOUT spaces.
  Mix Bangla hashtags (Bengali script) and English hashtags, e.g. #মায়েরভালোবাসা #বাংলাগল্প #BanglaStory #reels.
  No duplicates.
- Reply with ONLY one JSON object:
  {{"title": "...", "caption": "line 1\\nline 2\\nline 3", "hashtags": ["#...", "#..."]}}"""


class SocialCopyAgent:
    name = "social_copy"

    def __init__(self, llm: StructuredLLM, temperature: float = 0.7):
        self.llm = llm
        self.temperature = temperature

    @staticmethod
    def build_messages(story: dict, scenes: list[dict]) -> list[dict[str, str]]:
        narration = "\n".join(f"{s['scene_number']}. {s.get('narration', '')}"
                              for s in sorted(scenes, key=lambda x: x["scene_number"]))
        user = (
            f"Story title: {story.get('title', '')}\n"
            f"Category: {story.get('category', '')}\n"
            f"Target audience: {story.get('target_audience', '')}\n"
            f"Hook: {story.get('hook', '')}\n"
            f"Summary: {story.get('summary', '')}\n"
            f"Emotional climax: {story.get('emotional_climax', '')}\n"
            f"Moral message: {story.get('moral_message', '')}\n\n"
            f"Narration of the Reel, scene by scene:\n{narration}\n\n"
            "Write the Facebook post for this Reel as the JSON object described above."
        )
        return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]

    def run(self, story: dict, scenes: list[dict]) -> StructuredResult:
        return self.llm.generate_structured(self.build_messages(story, scenes), SocialCopyOutput,
                                            temperature=self.temperature, max_tokens=1500, max_attempts=2)
