"""BrowserAgent — safe URL opening, Google search, and YouTube search."""

from __future__ import annotations

from pc.automation.browser_controller import BrowserController
from shared.schemas import IntentSchema


class BrowserAgent:
    name = "browser_agent"

    def __init__(self, browser: BrowserController) -> None:
        self.browser = browser

    async def execute(self, intent: IntentSchema) -> tuple[bool, str]:
        want_new_tab = bool((intent.params or {}).get("new_tab", False))
        if intent.intent == "open_url":
            return self.browser.open_url(intent.target, new_tab=want_new_tab)
        if intent.intent == "search_web":
            return self.browser.search_web(intent.target, new_tab=want_new_tab)
        if intent.intent == "search_youtube":
            autoplay = bool((intent.params or {}).get("autoplay", False))
            return self.browser.search_youtube(intent.target, new_tab=want_new_tab, autoplay=autoplay)
        if intent.intent == "click_first_video":
            return self.browser.click_first_video()
        if intent.intent == "click_video_number":
            return self.browser.click_video_number(int(intent.target or "1"))
        if intent.intent == "scroll_page":
            return self.browser.scroll_page(intent.target or "down")
        if intent.intent == "find_and_click":
            return self.browser.find_and_click(intent.target)
        if intent.intent == "browser_hotkey":
            return self.browser.browser_hotkey(intent.target)
        if intent.intent == "type_text":
            return self.browser.type_text(intent.target)
        if intent.intent == "compose_email":
            return self.browser.compose_email()
        if intent.intent == "fill_email_field":
            return self.browser.fill_email_field(intent.target)
        if intent.intent == "whatsapp_open_chat":
            return self.browser.whatsapp_open_chat(intent.target)
        if intent.intent == "whatsapp_draft":
            return self.browser.whatsapp_draft_message(intent.target)
        if intent.intent == "whatsapp_send":
            return self.browser.whatsapp_send()
        if intent.intent == "web_act":
            return self.browser.execute_web_goal(intent.target)
        return False, f"BrowserAgent does not handle intent '{intent.intent}'."
