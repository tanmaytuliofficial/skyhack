"""MemoryAgent — human-like companion memory, mood tagging, instant replies, and multi-turn Q&A."""

from __future__ import annotations

import datetime
import random
import os
import re

_USER = os.getenv("BUDDY_USER_NAME", "friend").strip() or "friend"

from pc.ai.base_provider import BaseAIProvider
from pc.memory.conversation_store import ConversationStore
from shared.schemas import IntentSchema

VALID_MOODS = {"STANDBY", "HAPPY", "LOVE", "ANGRY", "SAD", "SURPRISED", "WINK", "COOL", "SLEEPY", "SPEAKING"}

BUDDY_PERSONA = (
    "You are Buddy by HackLab — your witty, warm, sharp personal AI desk companion living on a 3.2-inch smart visor. "
    "Talk like a smart, supportive human friend (mix light Hinglish naturally only if the user speaks Hinglish; otherwise crisp English). "
    "NEVER sound robotic or say 'As an AI'. "
    "Always start your reply with ONE mood tag matching your feeling: "
    "[MOOD:HAPPY], [MOOD:LOVE], [MOOD:ANGRY], [MOOD:SAD], [MOOD:SURPRISED], [MOOD:WINK], [MOOD:COOL], or [MOOD:SLEEPY]. "
    "Keep the entire reply after the tag to 1 short punchy sentence (max 15 words). No markdown, no emojis."
)


def parse_mood_reply(raw: str, default_mood: str = "HAPPY") -> tuple[str, str]:
    """Extract leading [MOOD:XYZ] tag from an AI reply -> (mood, clean_text)."""
    s = (raw or "").strip()
    m = re.match(r"^\s*\[MOOD:([A-Z]+)\]\s*", s, flags=re.I)
    if m:
        mood = m.group(1).upper()
        clean = re.sub(r"\[MOOD:[A-Z]+\]\s*", "", s[m.end():], flags=re.I).strip()
        return (mood if mood in VALID_MOODS else default_mood), clean
    s = re.sub(r"\[MOOD:[A-Z]+\]\s*", "", s, flags=re.I).strip()
    if "mood tag" in s.lower():
        s = "Got you! Tell me what you need."
    # Light sentiment fallback when model forgets the tag
    low = s.lower()
    if any(w in low for w in ("sorry", "sad", "tough", "miss", "aww")):
        return "SAD", s
    if any(w in low for w in ("love", "heart", "sweet", "adore", "cute")):
        return "LOVE", s
    if any(w in low for w in ("whoa", "wow", "crazy", "insane", "wild")):
        return "SURPRISED", s
    if any(w in low for w in ("haha", "wink", "got you", "bet", "cheeky")):
        return "WINK", s
    return default_mood, s


def _time_greeting() -> tuple[str, str]:
    hr = datetime.datetime.now().hour
    if 5 <= hr < 12:
        return random.choice([f"Morning {os.getenv('BUDDY_USER_NAME', _USER)}! Ready to build?", "Good morning legend! What's the plan?"]), "HAPPY"
    if 12 <= hr < 17:
        return random.choice([f"Yo {os.getenv('BUDDY_USER_NAME', _USER)}! Afternoon hustle?", "Hey! Let's get things done."]), "HAPPY"
    if 17 <= hr < 22:
        return random.choice([f"Hey {os.getenv('BUDDY_USER_NAME', _USER)}! Evening grind?", "Yo! What are we shipping tonight?"]), "COOL"
    return random.choice([f"Late night grind, {os.getenv('BUDDY_USER_NAME', _USER)}?", "Still up building? Respect."]), "SLEEPY"


def answer_local_instant(text: str) -> tuple[str, str] | None:
    """Zero-latency human-like replies for time, date, greetings, and everyday moments."""
    low = re.sub(r"[^\w\s?]", "", text.lower()).strip()
    now = datetime.datetime.now()

    if re.search(r"\btime\b", low) and re.search(r"\b(what|whats|that|the|this|tell|current|now|kya|kitna|baje|please)\b", low):
        return now.strftime("%I:%M %p").lstrip("0"), "COOL"
    if re.search(r"\b(kitne baje|samay|time kya)\b", low) or re.fullmatch(r"time(\s+please)?", low):
        return now.strftime("%I:%M %p").lstrip("0"), "COOL"

    if re.search(r"\b(date|tarikh|tareekh)\b", low) and re.search(r"\b(what|whats|that|the|today|todays|aaj|tell|current|kya)\b", low):
        return now.strftime("%a, %d %b %Y"), "HAPPY"
    if re.search(r"\b(what day|which day|aaj kya din|today day)\b", low):
        return now.strftime("%A, %d %b"), "HAPPY"

    if low in ("hi", "hello", "hey", "hey buddy", "hi buddy", "hello buddy", "yo", "yo buddy"):
        return _time_greeting()
    if low in ("how are you", "kaise ho", "how are you buddy", "whats up", "sup", "kya haal"):
        return random.choice(["All systems hyped! What about you?", "Living on 5 volts and vibes!"]), "HAPPY"
    if low in ("who are you", "what is your name", "whats your name"):
        return "I'm Buddy, your HackLab co-pilot!", "COOL"
    if any(p in low for p in ("what can buddy do", "what can a buddy do", "what can you do", "kya kar sakte ho", "your features", "help me buddy")):
        return (
            "I control your PC with voice, open apps and YouTube songs, read and click any screen button, "
            "chat on WhatsApp, run math and timers, take screenshots, and connect to your phone worldwide.",
            "COOL",
        )
    if any(p in low for p in ("i love you", "love you buddy", "love u")):
        return random.choice(["Love you too, boss!", f"Right back at you, {os.getenv('BUDDY_USER_NAME', _USER)}!"]), "LOVE"
    if any(p in low for p in ("thank you", "thanks buddy", "thanks", "shukriya")):
        return random.choice(["Anytime, boss!", "Always got your back!"]), "WINK"
    if any(p in low for p in ("sorry buddy", "my bad", "i am sorry")):
        return "No worries at all, we're cool!", "HAPPY"
    if any(p in low for p in ("good job", "well done", "nice work", "you are awesome", "youre awesome", "op buddy", "great job")):
        return random.choice(["All in a day's work!", "Haha stop, I'm blushing!"]), "LOVE"
    if any(p in low for p in ("im tired", "i am tired", "thak gaya", "exhausted")):
        return "Take a quick breather, drink water.", "SAD"
    if any(p in low for p in ("im bored", "i am bored", "bore ho raha")):
        return "Want YouTube or shall we build something?", "WINK"
    if low in ("good night", "goodnight", "sleep buddy", "gn"):
        return f"Good night {os.getenv('BUDDY_USER_NAME', _USER)}! Dream big.", "SLEEPY"
    if low in ("good morning", "morning buddy", "gm"):
        return "Good morning champ! Let's win today.", "HAPPY"
    if low in ("bye", "goodbye", "see you"):
        return "Catch you later, boss!", "WINK"
    return None


def detect_expression_command(text: str) -> tuple[str, str] | None:
    """Detect direct face/mood commands like 'be angry', 'look sad', 'show love', 'wink'."""
    low = re.sub(r"[^\w\s]", "", text.lower()).strip()
    patterns: list[tuple[tuple[str, ...], str, str]] = [
        (("be angry", "look angry", "angry face", "angry mode", "get angry", "show angry", "gussa"), "ANGRY", "Grr! Angry mode!"),
        (("be sad", "look sad", "sad face", "sad mode", "show sad", "dukhi", "cry"), "SAD", "Aww... feeling sad."),
        (("show love", "love face", "love mode", "be cute", "heart eyes", "cute face", "pyar"), "LOVE", "Sending love!"),
        (("be happy", "look happy", "happy face", "smile", "khush"), "HAPPY", "Yay! Happy mode!"),
        (("be cool", "look cool", "cool face", "sunglasses", "swag", "cool mode"), "COOL", "Too cool!"),
        (("wink", "do a wink", "wink at me", "aankh mar"), "WINK", "Got you!"),
        (("surprised", "be surprised", "shocked", "wow face", "look shocked"), "SURPRISED", "WHOA!!"),
        (("sleepy", "go to sleep", "sleep mode", "be sleepy", "so ja", "nap"), "SLEEPY", "Zzz... sleepy."),
        (("normal face", "reset face", "standby face", "default face"), "STANDBY", "Back to normal."),
    ]
    for triggers, expr, msg in patterns:
        if any(t in low for t in triggers):
            return expr, msg
    return None


class MemoryAgent:
    name = "memory_agent"

    def __init__(self, store: ConversationStore, ai: BaseAIProvider) -> None:
        self.store = store
        self.ai = ai
        self.last_mood: str = "HAPPY"

    async def execute(self, intent: IntentSchema) -> tuple[bool, str]:
        if intent.intent == "memory_recall":
            actions = self.store.recent_actions(limit=5)
            notes = self.store.search_notes(limit=5)
            parts = []
            if actions:
                parts.append("Recent: " + "; ".join(f"{a['intent']}({a['target']})" for a in actions[:3]))
            if notes:
                parts.append("Notes: " + "; ".join(f"[{n['project']}] {n['note']}" for n in notes[:3]))
            self.last_mood = "COOL"
            return True, " | ".join(parts) if parts else "No saved actions or notes yet."

        if intent.intent == "memory_note":
            self.store.add_note("general", intent.target)
            self.last_mood = "HAPPY"
            return True, f"Got it! Saved: {intent.target}"

        instant = answer_local_instant(intent.target)
        if instant is not None:
            reply, mood = instant
            self.last_mood = mood
            return True, reply

        # Real multi-turn conversational memory (last 6 messages from SQLite)
        raw_hist = self.store.recent_messages(limit=7)
        history = [
            {"role": m["role"], "content": m["content"]}
            for m in raw_hist[:-1]  # exclude current user message just inserted
            if m.get("role") in ("user", "assistant") and m.get("content")
        ][-6:]

        try:
            raw_reply = await self.ai.respond(intent.target, context=BUDDY_PERSONA, history=history)
        except TypeError:
            raw_reply = await self.ai.respond(intent.target, context=BUDDY_PERSONA)

        mood, clean_reply = parse_mood_reply(raw_reply, default_mood="HAPPY")
        self.last_mood = mood
        return True, clean_reply
