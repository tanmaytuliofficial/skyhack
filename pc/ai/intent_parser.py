"""Deterministic offline intent parser producing structured IntentSchema JSON."""

from __future__ import annotations

import re

from shared.schemas import IntentSchema


_SITE_ALIASES = {
    "gmail": "mail.google.com",
    "email": "mail.google.com",
    "mail": "mail.google.com",
    "inbox": "mail.google.com",
    "drive": "drive.google.com",
    "docs": "docs.google.com",
    "sheets": "sheets.google.com",
    "calendar": "calendar.google.com",
    "maps": "maps.google.com",
    "meet": "meet.google.com",
    "gemini": "gemini.google.com",
    "chatgpt": "chatgpt.com",
    "claude": "claude.ai",
    "whatsapp": "web.whatsapp.com",
    "twitter": "x.com",
    "x": "x.com",
    "yt": "youtube.com",
    "youtube": "youtube.com",
    "ytstudio": "studio.youtube.com",
    "insta": "instagram.com",
    "instagram": "instagram.com",
    "github": "github.com",
    "linkedin": "linkedin.com",
    "reddit": "reddit.com",
    "google": "google.com",
    "facebook": "facebook.com",
    "netflix": "netflix.com",
    "notion": "notion.so",
    "figma": "figma.com",
    "canva": "canva.com",
    "spotify": "open.spotify.com",
    "discord": "discord.com/app",
    "telegram": "web.telegram.org",
}


_PHONETIC_FIXES: list[tuple[str, str]] = [
    (r"\b(?:dot\s+tech|dot\s+tac|dot\s+tak)\b", ".tech"),
    (r"\.(?:tac|tak|tec|tek)\b", ".tech"),
    (r"\b(?:hack\s+lab|haklab)\b", "hacklab"),
    (r"\b(?:anti[\s-]+gravity|empty[\s-]+gravity|auntie[\s-]+gravity|integrity|antigrafiti)\b", "antigravity"),
    (r"\b(?:chat\s*g[ae]?pt|chat\s*g\.?p\.?t|dp\s*key)\b", "chatgpt"),
    (r"\bopal[,\s]+whatsapp\b", "open whatsapp"),
    (r"\b(?:you\s+tube|u\s+tube)\b", "youtube"),
    (r"\bclose\s+(?:dab|tab\.?|the\s+tab|tap|cab|lab|tag)\b", "close tab"),
    (r"\bclosed\s+tab\b", "close tab"),
    (r"\bnew\s+(?:dab|tap|cab|tag)\b", "new tab"),
    (r"\bscroll\s+town\b", "scroll down"),
    (r"\bgit\s+hub\b", "github"),
    (r"\binsta\s+gram\b", "instagram"),
    (r"\bwhats\s+app\b", "whatsapp"),
    (r"\bvs\s+code\b", "vscode"),
    (r"\bg[\s-]*mail\b", "gmail"),
    (r"\be[\s-]*mail\b", "email"),
    (r"\bdetail\b", "gmail"),
]


def apply_learned_corrections(text: str, corrections: dict[str, str]) -> str:
    """Apply user-taught phonetic corrections (e.g. {'misheard': 'Correct Name'}) case-insensitively."""
    s = text
    for wrong, right in sorted((corrections or {}).items(), key=lambda kv: -len(kv[0])):
        w = (wrong or "").strip()
        r = (right or "").strip()
        if len(w) >= 2 and r:
            s = re.sub(rf"\b{re.escape(w)}\b", r, s, flags=re.IGNORECASE)
    return s


def clean_transcript(text: str) -> str:
    """Strip filler words, fix personal phonetic mishearings, and clean punctuation."""
    s = (text or "").strip()
    s = re.sub(r"[\s.,!?;:]+$", "", s).strip()
    # Convert spoken email syntax ("at the rate gmail dot com" -> "@example.com")
    s = re.sub(r"\s+(?:at\s+the\s+rate|at\s+rate)\s+", "@", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+dot\s+(com|in|org|io|tech|net|dev|ai|co)\b", r".\1", s, flags=re.IGNORECASE)
    # Remove stray spaces right before/after @ in spoken emails
    s = re.sub(r"\s*@\s*", "@", s)
    # Collapse spaces inside email username right before @
    s = re.sub(
        r"\b(to|recipient|recipients|mail\s+to|email\s+to)\s+([a-z0-9._%+-]+)\s+([a-z0-9._%+-]+)@",
        lambda m: f"{m.group(1)} {m.group(2)}{m.group(3)}@",
        s,
        flags=re.IGNORECASE,
    )
    # Apply phonetic fixes for user's brands/projects
    for pattern, repl in _PHONETIC_FIXES:
        s = re.sub(pattern, repl, s, flags=re.IGNORECASE)
    # Remove stray spaces before dot-extensions ("hacklab .tech" -> "hacklab.tech")
    s = re.sub(r"\s+(\.(?:tech|com|org|in|dev|io|ai|app|net|co)\b)", r"\1", s, flags=re.IGNORECASE)
    # Strip leading spoken fillers repeatedly
    filler_re = re.compile(
        r"^(?:uh+|um+|er+|ah+|hmm+|ok(?:ay)?|bro|hey|hi|yo|skyhack|skydive|jarvis|please|can you|could you|just|again|one more|once more|now|and)[,\s]+",
        re.IGNORECASE,
    )
    for _ in range(4):
        new_s = filler_re.sub("", s).strip()
        if new_s == s:
            break
        s = new_s
    return re.sub(r"[\s.,!?;:]+$", "", s).strip()


def parse_intent_local(text: str) -> IntentSchema:
    raw = clean_transcript(text)
    low = raw.lower()

    if not raw:
        return IntentSchema(intent="empty", risk="low", agent="system_agent")

    # Emergency stop / cancel
    if low in ("stop", "stop everything", "cancel", "abort", "halt"):
        return IntentSchema(intent="stop_all", risk="low", agent="system_agent")

    # Universal website agent explicit triggers ("on this page ...", "is page par ...", "search here for ...")
    m_web_act = re.match(
        r"^(?:on\s+this\s+(?:page|site|website|tab)|is\s+(?:page|site|website|tab)\s+(?:par|pe|mein))\s*[,:\s]+(.+)$",
        raw,
        flags=re.I,
    )
    if m_web_act:
        return IntentSchema(intent="web_act", target=m_web_act.group(1).strip(), risk="low", agent="browser_agent")
    m_search_here = re.match(r"^(?:search\s+here\s+(?:for\s+)?|find\s+on\s+this\s+page\s+)(.+)$", raw, flags=re.I)
    if m_search_here:
        return IntentSchema(intent="web_act", target=f"search for {m_search_here.group(1).strip()} in this website's search box and press enter", risk="low", agent="browser_agent")

    # Instant 1-word site shortcuts ("whatsapp", "youtube", "gmail", "insta", "github", etc.)
    _bare_site = low.replace(" ", "")
    if _bare_site in _SITE_ALIASES and _bare_site not in ("x", "mail"):
        return IntentSchema(intent="open_url", target=_SITE_ALIASES[_bare_site], risk="low", agent="browser_agent")

    # Instant high-frequency web creation shortcuts (0.5s instead of multi-step Vision clicks)
    if re.match(r"^(?:(?:open|create|make|start|new)\s+(?:a\s+)?(?:new\s+)?(?:repo|repository)|naya\s+repo(?:sitory)?|repo\s+banao)$", low):
        return IntentSchema(intent="open_url", target="https://github.com/new", risk="low", agent="browser_agent")
    if low in ("new doc", "new google doc", "create doc", "new document"):
        return IntentSchema(intent="open_url", target="https://docs.new", risk="low", agent="browser_agent")
    if low in ("new sheet", "new google sheet", "create sheet", "new spreadsheet"):
        return IntentSchema(intent="open_url", target="https://sheets.new", risk="low", agent="browser_agent")
    if low in ("new slide", "new slides", "new presentation"):
        return IntentSchema(intent="open_url", target="https://slides.new", risk="low", agent="browser_agent")

    # Universal send ("bhej de" / "send" / "send it") -> active app (WhatsApp, Antigravity, Discord, ChatGPT, Gmail!)
    if low in ("bhej de", "bhej do", "ye bhej de", "isko bhej de", "send it", "send", "send this", "send message", "send kar de", "send kardo", "message bhej de", "msg bhej de"):
        return IntentSchema(intent="edit_key", target="smart_send", risk="low", agent="system_agent")
    if low in ("whatsapp pe bhej", "whatsapp pe bhej de", "send on whatsapp"):
        return IntentSchema(intent="whatsapp_send", target="", risk="low", agent="browser_agent")

    m_wa_msg = re.match(
        r"^(?:ye\s+message\s+likhna\s+hai|ye\s+message\s+likh\s+de|ye\s+message\s+likh|message\s+likhna\s+hai|message\s+likh\s+de|message\s+likh|msg\s+likh|ye\s+likh\s+de|ye\s+likh|write\s+message|type\s+message|draft\s+message)[,:\s]+(.+)$",
        raw,
        flags=re.I,
    )
    if m_wa_msg:
        return IntentSchema(intent="whatsapp_draft", target=m_wa_msg.group(1).strip(), risk="low", agent="browser_agent")

    m_wa_chat = re.match(
        r"^(?:(?:open|go\s+to|switch\s+to)\s+(?:the\s+)?(?:whatsapp\s+)?(?:group|chat)\s*[,:\-\s]+(?:called\s+|named\s+)?(.+)|(?:go\s+to|switch\s+to|open)\s+(.+?)\s+(?:group|chat)(?:\s+on\s+whatsapp)?|(.+?)\s+(?:group|chat)\s+(?:mein\s+ja(?:a|o)?|me\s+ja(?:a|o)?|pe\s+ja(?:a|o)?|khol(?:o)?|open\s+kar(?:o)?))$",
        raw,
        flags=re.I,
    )
    if m_wa_chat:
        cname = next((g for g in m_wa_chat.groups() if g), "").strip(" .,!?;:-")
        cname = re.sub(r"^(?:whatsapp\s+(?:pe|par|on)\s+|is\s+|the\s+|my\s+)", "", cname, flags=re.I).strip(" .,!?;:-")
        if cname and cname.lower() not in ("this", "is", "it", "us", "my", "a", "new"):
            return IntentSchema(intent="whatsapp_open_chat", target=cname, risk="low", agent="browser_agent")

    # Telemetry / system status (word boundaries so "instagram" / "telegram" don't match "ram"!)
    if re.search(r"\b(?:cpu|ram|memory usage|system status|pc status|telemetry)\b", low):
        return IntentSchema(intent="system_status", risk="low", agent="system_agent")

    # List / focus windows (never swallow compound multi-action sentences like "go to email and compose...")
    if "list windows" in low or "open windows" in low:
        return IntentSchema(intent="list_windows", risk="low", agent="system_agent")
    m_focus = re.match(r"^(?:focus|switch to|go to|bring up|show)\s+(?:my\s+|the\s+)?(.+)$", low)
    if m_focus:
        ft = m_focus.group(1).strip()
        is_compound = bool(re.search(r"\b(?:and|then|compose|draft|search|play|type|write|send|scroll|close|click|open)\b|,", ft))
        ft_key = ft.replace(" ", "")
        if not is_compound:
            if ft_key in _SITE_ALIASES:
                return IntentSchema(intent="open_url", target=_SITE_ALIASES[ft_key], risk="low", agent="browser_agent")
            if "." in ft and " " not in ft:
                return IntentSchema(intent="open_url", target=ft, risk="low", agent="browser_agent")
            if ft not in ("downloads", "history", "clock", "desktop", "my screen", "screen", "love", "anger", "sad", "happy"):
                return IntentSchema(intent="focus_window", target=ft, risk="low", agent="system_agent")

    # Open application (known core apps OR fallback dynamic lookup handled by windows_controller)
    m_app = re.match(
        r"^(?:skydive[,\s]+)?(?:open|launch|start)\s+(chrome|antigravity|anti-gravity|anti gravity|notepad|explorer|vscode|vs code|code|terminal|obsidian|calculator|paint|discord|spotify|obs|telegram)$",
        low,
    )
    if m_app:
        app = m_app.group(1).replace("-", "").replace(" ", "")
        return IntentSchema(intent="open_application", target=app, risk="low", agent="system_agent")

    # Browser scroll & click actions
    if "scroll down" in low or "neeche scroll" in low:
        return IntentSchema(intent="scroll_page", target="down", risk="low", agent="browser_agent")
    if "scroll up" in low or "upar scroll" in low:
        return IntentSchema(intent="scroll_page", target="up", risk="low", agent="browser_agent")
    if low in ("press enter", "hit enter", "enter", "enter maar", "enter maro", "enter daba", "enter dabao"):
        return IntentSchema(intent="edit_key", target="enter", risk="low", agent="system_agent")
    if "close all tabs" in low or "close other tabs" in low:
        return IntentSchema(intent="browser_hotkey", target="close_other_tabs", risk="medium", agent="browser_agent")
    if low in ("close tab", "close this tab"):
        return IntentSchema(intent="browser_hotkey", target="close_tab", risk="low", agent="browser_agent")
    if low in ("reopen tab", "undo close tab"):
        return IntentSchema(intent="browser_hotkey", target="reopen_tab", risk="low", agent="browser_agent")
    if low in ("next tab", "switch tab"):
        return IntentSchema(intent="browser_hotkey", target="next_tab", risk="low", agent="browser_agent")
    if low in ("previous tab", "prev tab"):
        return IntentSchema(intent="browser_hotkey", target="prev_tab", risk="low", agent="browser_agent")
    if low in ("new tab", "open new tab"):
        return IntentSchema(intent="browser_hotkey", target="new_tab", risk="low", agent="browser_agent")
    if low in ("go back", "back"):
        return IntentSchema(intent="browser_hotkey", target="back", risk="low", agent="browser_agent")
    if low in ("refresh", "reload", "refresh page"):
        return IntentSchema(intent="browser_hotkey", target="refresh", risk="low", agent="browser_agent")
    if low in ("history", "open history"):
        return IntentSchema(intent="browser_hotkey", target="history", risk="low", agent="browser_agent")
    if low in ("downloads", "open downloads"):
        return IntentSchema(intent="browser_hotkey", target="downloads", risk="low", agent="browser_agent")
    if low in ("bookmark", "bookmark this", "bookmark page", "save bookmark"):
        return IntentSchema(intent="browser_hotkey", target="bookmark", risk="low", agent="browser_agent")
    if low in ("incognito", "open incognito", "private tab", "new incognito"):
        return IntentSchema(intent="browser_hotkey", target="incognito", risk="low", agent="browser_agent")
    if low in ("zoom in", "make bigger"):
        return IntentSchema(intent="browser_hotkey", target="zoom_in", risk="low", agent="browser_agent")
    if low in ("zoom out", "make smaller"):
        return IntentSchema(intent="browser_hotkey", target="zoom_out", risk="low", agent="browser_agent")
    if low in ("reset zoom", "normal zoom"):
        return IntentSchema(intent="browser_hotkey", target="reset_zoom", risk="low", agent="browser_agent")
    if low in ("scroll to top", "go to top", "top of page", "up up"):
        return IntentSchema(intent="browser_hotkey", target="scroll_top", risk="low", agent="browser_agent")
    if low in ("scroll to bottom", "go to bottom", "bottom of page"):
        return IntentSchema(intent="browser_hotkey", target="scroll_bottom", risk="low", agent="browser_agent")
    if low in ("copy url", "copy link", "copy page link", "link copy kar"):
        return IntentSchema(intent="browser_hotkey", target="copy_url", risk="low", agent="browser_agent")
    if low in ("skip forward", "forward 10", "forward 10 seconds", "skip ahead", "aage badhao"):
        return IntentSchema(intent="browser_hotkey", target="yt_forward", risk="low", agent="browser_agent")
    if low in ("rewind", "rewind 10", "back 10 seconds", "peeche karo"):
        return IntentSchema(intent="browser_hotkey", target="yt_rewind", risk="low", agent="browser_agent")
    if low in ("captions", "subtitles", "toggle captions", "turn on captions"):
        return IntentSchema(intent="browser_hotkey", target="yt_captions", risk="low", agent="browser_agent")
    if low in ("speed up", "faster", "play faster"):
        return IntentSchema(intent="browser_hotkey", target="yt_speed_up", risk="low", agent="browser_agent")
    if low in ("slow down", "slower", "play slower"):
        return IntentSchema(intent="browser_hotkey", target="yt_slow_down", risk="low", agent="browser_agent")
    if low in ("theater mode", "theatre mode"):
        return IntentSchema(intent="browser_hotkey", target="yt_theater", risk="low", agent="browser_agent")
    if low in ("miniplayer", "mini player"):
        return IntentSchema(intent="browser_hotkey", target="yt_mini", risk="low", agent="browser_agent")
    m_find = re.match(r"^(?:find\s+word|find\s+text|highlight)\s+(.+)$", raw, flags=re.I)
    if m_find:
        return IntentSchema(intent="browser_hotkey", target=f"find_text:{m_find.group(1).strip()}", risk="low", agent="browser_agent")

    # Dev / Windows global power shortcuts (safe — zero destructive actions!)
    if low in ("save file", "save this", "save"):
        return IntentSchema(intent="edit_key", target="ctrl+s", risk="low", agent="system_agent")
    if low in ("format code", "format document", "prettify code"):
        return IntentSchema(intent="edit_key", target="shift+alt+f", risk="low", agent="system_agent")
    if low in ("comment line", "toggle comment"):
        return IntentSchema(intent="edit_key", target="ctrl+/", risk="low", agent="system_agent")
    if low in ("switch window", "alt tab", "previous window"):
        return IntentSchema(intent="edit_key", target="alt+tab", risk="low", agent="system_agent")
    if low in ("show desktop", "minimize all", "hide all windows"):
        return IntentSchema(intent="edit_key", target="win+d", risk="low", agent="system_agent")
    if low in ("snip screen", "snipping tool", "take snip", "region screenshot"):
        return IntentSchema(intent="edit_key", target="win+shift+s", risk="low", agent="system_agent")
    if low in ("emoji", "emoji panel", "open emoji"):
        return IntentSchema(intent="edit_key", target="win+.", risk="low", agent="system_agent")
    if low in ("task manager", "open task manager"):
        return IntentSchema(intent="edit_key", target="ctrl+shift+esc", risk="low", agent="system_agent")
    m_click = re.match(r"^(?:click|press|tap)\s+(?:on\s+)?(?:the\s+)?(.+?)(?:\s+button|\s+link)?$", raw, flags=re.I)
    if m_click and "first video" not in low:
        return IntentSchema(intent="find_and_click", target=m_click.group(1).strip(), risk="low", agent="browser_agent")

    # Gmail Compose field fillers (no new tabs!)
    m_subj = re.match(r"^(?:subject|title)[:\s]+(.+)$", raw, flags=re.I)
    if m_subj:
        return IntentSchema(intent="fill_email_field", target=f"subject:{m_subj.group(1).strip()}", risk="low", agent="browser_agent")
    m_body = re.match(r"^(?:body|message|content)[:\s]+(.+)$", raw, flags=re.I)
    if m_body:
        return IntentSchema(intent="fill_email_field", target=f"body:{m_body.group(1).strip()}", risk="low", agent="browser_agent")
    m_to = re.match(r"^(?:send\s+(?:the\s+)?(?:mail|email)\s+to|to|recipient|recipients)[:\s]+(\S+@\S+\.\S+)$", raw, flags=re.I)
    if m_to:
        return IntentSchema(intent="fill_email_field", target=f"to:{m_to.group(1).strip()}", risk="low", agent="browser_agent")
    m_bare_email = re.match(r"^([a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})$", raw, flags=re.I)
    if m_bare_email:
        return IntentSchema(intent="fill_email_field", target=f"to:{m_bare_email.group(1).strip()}", risk="low", agent="browser_agent")

    # Foreground editing keys (NO Chrome focus steal! Works in Antigravity, Word, Notepad, Chrome, etc.)
    if re.search(r"^(?:press\s+)?(?:backspace|back\s*space|delete\s+last\s+(?:letter|character|char)|erase\s+that|remove\s+last)$", low):
        return IntentSchema(intent="edit_key", target="backspace", risk="low", agent="system_agent")
    if re.search(r"^(?:delete\s+(?:last\s+)?word|erase\s+(?:last\s+)?word|clear\s+(?:last\s+)?word|ctrl\s*\+?\s*backspace)$", low):
        return IntentSchema(intent="edit_key", target="ctrl+backspace", risk="low", agent="system_agent")
    if re.search(r"^(?:clear\s+all|delete\s+all|erase\s+all|select\s+all\s+and\s+delete|clear\s+text|clear\s+box)$", low):
        return IntentSchema(intent="edit_key", target="clear_all", risk="low", agent="system_agent")
    if re.search(r"^(?:undo|undo\s+that|wapas\s+lao)$", low):
        return IntentSchema(intent="edit_key", target="ctrl+z", risk="low", agent="system_agent")
    if re.search(r"^(?:redo|redo\s+that)$", low):
        return IntentSchema(intent="edit_key", target="ctrl+y", risk="low", agent="system_agent")
    if low in ("select all", "select everything"):
        return IntentSchema(intent="edit_key", target="ctrl+a", risk="low", agent="system_agent")
    if low in ("copy", "copy that", "copy this", "copy kar", "copy kar de"):
        return IntentSchema(intent="edit_key", target="ctrl+c", risk="low", agent="system_agent")
    if re.match(r"^(?:yaha+n?\s+)?paste(?:\s+(?:it|that|this|here|kar|karo|kar\s+de|kar\s+do|kardo))?(?:\s+yaha+n?)?$", low):
        return IntentSchema(intent="edit_key", target="ctrl+v", risk="low", agent="system_agent")
    if low in ("select all and paste", "replace with paste", "overwrite with paste"):
        return IntentSchema(intent="edit_key", target="replace_paste", risk="low", agent="system_agent")
    if low in ("paste and send", "paste karke bhej de", "paste and send it"):
        return IntentSchema(intent="edit_key", target="paste_send", risk="low", agent="system_agent")
    if low in ("new line", "next line", "shift enter"):
        return IntentSchema(intent="edit_key", target="shift+enter", risk="low", agent="system_agent")
    if re.match(r"^(?:backspace)\s+(\d+|two|three|four|five)$", low):
        cnt = re.match(r"^(?:backspace)\s+(\d+|two|three|four|five)$", low).group(1)
        word_map = {"two": "2", "three": "3", "four": "4", "five": "5"}
        return IntentSchema(intent="edit_key", target=f"backspace:{word_map.get(cnt, cnt)}", risk="low", agent="system_agent")

    # Type text into active input (supports "type, hello", "type there hello", "write: hello", etc.)
    m_type = re.match(r"^(?:type|write|dictate|enter\s+text)(?:\s+(?:there|here|this))?[,:\s]+(.+)$", raw, flags=re.I)
    if m_type and "email" not in low[:15]:
        return IntentSchema(intent="type_text", target=m_type.group(1).strip(), risk="low", agent="browser_agent")

    # Real media & volume controls (CHECK BEFORE "youtube" search!)
    if any(k in low for k in ("stop youtube", "pause youtube", "stop video", "pause video", "play pause", "resume video", "pause the video", "stop the video")):
        return IntentSchema(intent="media_control", target="play_pause", risk="low", agent="system_agent")
    if any(k in low for k in ("volume up", "increase volume", "louder", "turn up volume", "raise volume")):
        return IntentSchema(intent="media_control", target="volume_up", risk="low", agent="system_agent")
    if any(k in low for k in ("volume down", "decrease volume", "quieter", "lower volume", "turn down volume")):
        return IntentSchema(intent="media_control", target="volume_down", risk="low", agent="system_agent")
    if low in ("mute", "unmute", "mute audio", "mute sound", "mute pc"):
        return IntentSchema(intent="media_control", target="mute", risk="low", agent="system_agent")
    if any(k in low for k in ("next track", "next song", "skip song")):
        return IntentSchema(intent="media_control", target="next_track", risk="low", agent="system_agent")

    # Window minimize / maximize
    if low in ("minimize", "minimize window", "minimize this", "minimise", "minimise window", "hide window"):
        return IntentSchema(intent="minimize_window", risk="low", agent="system_agent")
    if low in ("maximize", "maximize window", "maximize this", "maximise", "maximise window"):
        return IntentSchema(intent="maximize_window", risk="low", agent="system_agent")

    # Hinglish natural shortcuts ("yt khol", "mail khol", "video rok", "awaz badhao", "neeche kar", etc.)
    m_khol = re.match(r"^([a-z0-9\s]+?)\s+(?:khol|kholo|khol\s+do|chalu\s+kar|chalu\s+karo|lagao)$", low)
    if m_khol:
        thing = m_khol.group(1).replace("my ", "").replace("the ", "").strip()
        tk = thing.replace(" ", "")
        if tk in _SITE_ALIASES:
            return IntentSchema(intent="open_url", target=_SITE_ALIASES[tk], risk="low", agent="browser_agent")
        if tk in ("chrome", "antigravity", "notepad", "explorer", "vscode", "code", "terminal", "obs", "calculator", "paint"):
            return IntentSchema(intent="open_application", target=tk, risk="low", agent="system_agent")
    if low in ("video rok", "video roko", "gaana rok", "gaana roko", "song rok", "rok do"):
        return IntentSchema(intent="media_control", target="play_pause", risk="low", agent="system_agent")
    if low in ("awaz badhao", "awaz tej karo", "volume badhao"):
        return IntentSchema(intent="media_control", target="volume_up", risk="low", agent="system_agent")
    if low in ("awaz kam karo", "volume kam karo", "dheere karo"):
        return IntentSchema(intent="media_control", target="volume_down", risk="low", agent="system_agent")
    if low in ("mute kar", "mute karo", "chup kar"):
        return IntentSchema(intent="media_control", target="mute", risk="low", agent="system_agent")
    if low in ("neeche kar", "neeche karo", "niche scroll"):
        return IntentSchema(intent="scroll_page", target="down", risk="low", agent="browser_agent")
    if low in ("upar kar", "upar karo"):
        return IntentSchema(intent="scroll_page", target="up", risk="low", agent="browser_agent")
    if low in ("tab band kar", "tab band karo", "ye tab band kar"):
        return IntentSchema(intent="browser_hotkey", target="close_tab", risk="low", agent="browser_agent")
    if low in ("naya tab", "naya tab khol"):
        return IntentSchema(intent="browser_hotkey", target="new_tab", risk="low", agent="browser_agent")
    if low in ("peeche jao", "piche jao"):
        return IntentSchema(intent="browser_hotkey", target="back", risk="low", agent="browser_agent")
    if low in ("reload kar", "refresh kar"):
        return IntentSchema(intent="browser_hotkey", target="refresh", risk="low", agent="browser_agent")
    if low in ("sab hata", "sab mitao", "sab delete kar"):
        return IntentSchema(intent="edit_key", target="clear_all", risk="low", agent="system_agent")
    if low in ("ek word hata", "word hata"):
        return IntentSchema(intent="edit_key", target="ctrl+backspace", risk="low", agent="system_agent")

    # Play / click the 1st, 2nd, or 3rd video card on YouTube
    if any(k in low for k in ("second video", "2nd video", "video 2", "video number 2", "play second", "play 2nd")):
        return IntentSchema(intent="click_video_number", target="2", risk="low", agent="browser_agent")
    if any(k in low for k in ("third video", "3rd video", "video 3", "video number 3", "play third", "play 3rd")):
        return IntentSchema(intent="click_video_number", target="3", risk="low", agent="browser_agent")
    if any(k in low for k in ("first video", "1st video", "click first", "play first", "video 1", "video number 1")):
        return IntentSchema(intent="click_video_number", target="1", risk="low", agent="browser_agent")

    # YouTube search or direct play ("play X on youtube" -> autoplay=True!)
    if "youtube" in low:
        want_play = bool(re.match(r"^(?:play|chalao)\b", raw, flags=re.I))
        m_yt_before = re.match(r"^(?:search(?:\s+for)?|find|look\s+up|play|chalao)\s+(.+?)\s+(?:in|on)\s+youtube$", raw, flags=re.I)
        if m_yt_before:
            q = m_yt_before.group(1)
        else:
            q = re.sub(r".*youtube(?:\s+and\s+search(?:\s+for)?|\s+search(?:\s+for)?|\s+for)?\s*", "", raw, flags=re.I)
        q = re.sub(r"^[\s.,!?;:]+|[\s.,!?;:]+$", "", q)
        return IntentSchema(intent="search_youtube", target=q, risk="low", agent="browser_agent", params={"autoplay": want_play})

    # Smart "play <song/topic>" (when not video 1/2/3 or pause) -> resolve top YouTube video & autoplay!
    m_play_yt = re.match(r"^(?:play|chalao)\s+(.+)$", raw, flags=re.I)
    if m_play_yt:
        pq = m_play_yt.group(1).strip()
        if pq.lower() not in ("pause", "video", "music", "it", "this", "first video", "second video", "third video", "1st video", "2nd video", "3rd video"):
            return IntentSchema(intent="search_youtube", target=pq, risk="low", agent="browser_agent", params={"autoplay": True})

    # Web search
    m_search = re.match(r"^(?:skydive[,\s]+)?(?:search(?:\s+for)?|google)\s+(.+)$", raw, flags=re.I)
    if m_search:
        return IntentSchema(intent="search_web", target=m_search.group(1).strip(), risk="low", agent="browser_agent")

    # Open bare domain (e.g. just saying "example.com" or "github.com")
    m_bare_url = re.match(r"^(https?://\S+|[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|in|dev|io|tech|ai|app|net|co)\S*)$", raw, flags=re.I)
    if m_bare_url:
        return IntentSchema(intent="open_url", target=m_bare_url.group(1).strip().lower(), risk="low", agent="browser_agent")

    # Open explicit URL
    m_url = re.match(r"^(?:skydive[,\s]+)?open\s+(https?://\S+|\S+\.(?:com|org|in|dev|io|tech|ai|app|net|co)\S*)$", raw, flags=re.I)
    if m_url:
        return IntentSchema(intent="open_url", target=m_url.group(1).strip(), risk="low", agent="browser_agent")

    # Smart "open <anything>" — strip filler 'my'/'the', never Google 'chat, ...' / 'group, ...'
    m_any = re.match(r"^(?:skydive[,\s]+)?open\s+(?:my\s+|the\s+)?(.+)$", raw, flags=re.I)
    if m_any and "folder" not in low and "file" not in low:
        target = m_any.group(1).strip()
        t_low = target.lower().replace(" ", "")
        if re.match(r"^(?:chat|group|dm|message)\b[,:\-\s]*", target, flags=re.I):
            cleaned_chat = re.sub(r"^(?:chat|group|dm|message)\b[,:\-\s]*", "", target, flags=re.I).strip(" .,!?;:")
            if cleaned_chat:
                return IntentSchema(intent="whatsapp_open_chat", target=cleaned_chat, risk="low", agent="browser_agent")
        if t_low in _SITE_ALIASES:
            return IntentSchema(intent="open_url", target=_SITE_ALIASES[t_low], risk="low", agent="browser_agent")
        if " " not in target and re.match(r"^[a-z0-9-]+$", t_low):
            return IntentSchema(intent="open_url", target=f"{t_low}.com", risk="low", agent="browser_agent")
        return IntentSchema(intent="search_web", target=target, risk="low", agent="browser_agent")

    # File & folder commands
    m_mkdir = re.match(r"^(?:skydive[,\s]+)?create\s+(?:a\s+)?folder\s+(?:called|named)?\s*(.+)$", raw, flags=re.I)
    if m_mkdir:
        return IntentSchema(intent="create_folder", target=m_mkdir.group(1).strip(), risk="low", agent="file_agent")
    if "list files" in low or "show files" in low:
        return IntentSchema(intent="list_files", target=__import__("os").getenv("SKYDIVE_ROOT", "."), risk="low", agent="file_agent")
    if any(k in low for k in ("find file", "latest project document", "search file")):
        q = re.sub(r"^(?:find file|search file|find)\s*", "", raw, flags=re.I).strip()
        return IntentSchema(intent="search_files", target=q, risk="low", agent="file_agent")

    # Memory commands
    if any(k in low for k in ("yesterday", "what did we work on", "recent actions", "recall", "history")):
        return IntentSchema(intent="memory_recall", target=raw, risk="low", agent="memory_agent")
    m_note = re.match(r"^(?:remember|note|save note)[:\s]+(.+)$", raw, flags=re.I)
    if m_note:
        return IntentSchema(intent="memory_note", target=m_note.group(1).strip(), risk="low", agent="memory_agent")

    # Compose / open email inside existing Gmail tab when open
    if any(k in low for k in ("compose", "new email", "write email", "draft email")):
        return IntentSchema(intent="compose_email", risk="low", agent="browser_agent")

    # High-risk commands (flagged for confirmation — deletes, shutdown, restart)
    if any(k in low for k in ("delete ", "remove file")):
        return IntentSchema(intent="delete_file", target=raw, risk="high", requires_confirmation=True, agent="file_agent")
    if any(k in low for k in ("shutdown", "shut down")):
        return IntentSchema(intent="shutdown_pc", risk="high", requires_confirmation=True, agent="system_agent")
    if "restart" in low:
        return IntentSchema(intent="restart_pc", risk="high", requires_confirmation=True, agent="system_agent")

    return IntentSchema(intent="general_query", target=raw, risk="low", agent="memory_agent")
