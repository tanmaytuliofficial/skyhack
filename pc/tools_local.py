"""Safe 0ms offline math/unit converter (AST-based, zero eval!) and timer parser."""

from __future__ import annotations

import ast
import operator
import re

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 12:
            raise ValueError("Exponent too large")
        return float(_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return float(_OPS[type(node.op)](_eval_node(node.operand)))
    raise ValueError("Unsupported expression")


def _fmt(val: float) -> str:
    if abs(val - round(val)) < 1e-9:
        return f"{int(round(val)):,}"
    return f"{val:,.4f}".rstrip("0").rstrip(".")


def safe_calc_or_convert(text: str) -> str | None:
    """Return instant offline answer for math/percentages/conversions, or None if not math."""
    raw = (text or "").strip().lower().rstrip("?.,!")
    if not raw:
        return None

    # 1) Percentage: "what is 15% of 2400" / "15 percent of 2400"
    m_pct = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s+of\s+(\d+(?:\.\d+)?)", raw)
    if m_pct:
        p, base = float(m_pct.group(1)), float(m_pct.group(2))
        return f"{_fmt(p)}% of {_fmt(base)} = {_fmt((p / 100.0) * base)}"

    # 2) Unit conversions
    m_conv = re.search(
        r"(-?\d+(?:\.\d+)?)\s*(km|kilometers?|m|meters?|cm|in|inches?|ft|feet|mi|miles?|kg|kilograms?|g|grams?|lbs?|pounds?|c|celsius|f|fahrenheit|hrs?|hours?|min|minutes?)\s+(?:to|in|into)\s+(km|kilometers?|m|meters?|cm|in|inches?|ft|feet|mi|miles?|kg|kilograms?|g|grams?|lbs?|pounds?|c|celsius|f|fahrenheit|hrs?|hours?|min|minutes?|sec|seconds?)",
        raw,
    )
    if m_conv:
        val = float(m_conv.group(1))
        u1 = m_conv.group(2).rstrip("s")
        u2 = m_conv.group(3).rstrip("s")
        alias = {
            "kilometer": "km", "meter": "m", "inche": "in", "feet": "ft",
            "mile": "mi", "kilogram": "kg", "gram": "g", "pound": "lb",
            "celsius": "c", "fahrenheit": "f", "hour": "hr", "minute": "min", "second": "sec",
        }
        u1 = alias.get(u1, u1)
        u2 = alias.get(u2, u2)
        if u1 == "c" and u2 == "f":
            return f"{_fmt(val)}°C = {_fmt(val * 9 / 5 + 32)}°F"
        if u1 == "f" and u2 == "c":
            return f"{_fmt(val)}°F = {_fmt((val - 32) * 5 / 9)}°C"
        factors = {
            ("km", "m"): 1000.0, ("m", "km"): 0.001,
            ("m", "cm"): 100.0, ("cm", "m"): 0.01,
            ("cm", "in"): 1 / 2.54, ("in", "cm"): 2.54,
            ("ft", "cm"): 30.48, ("cm", "ft"): 1 / 30.48,
            ("mi", "km"): 1.60934, ("km", "mi"): 0.621371,
            ("kg", "g"): 1000.0, ("g", "kg"): 0.001,
            ("kg", "lb"): 2.20462, ("lb", "kg"): 0.453592,
            ("hr", "min"): 60.0, ("min", "sec"): 60.0, ("hr", "sec"): 3600.0,
        }
        if (u1, u2) in factors:
            return f"{_fmt(val)} {u1} = {_fmt(val * factors[(u1, u2)])} {u2}"

    # 3) Plain arithmetic ("what is 45 * 18", "calc 120 + 350", "45 times 18")
    expr = re.sub(r"^(?:what\s+is|whats|calculate|calc|compute|solve)\s+", "", raw)
    expr = expr.replace("×", "*").replace("÷", "/").replace(" x ", " * ")
    expr = re.sub(r"\btimes\b|\bmultiplied by\b", "*", expr)
    expr = re.sub(r"\bplus\b", "+", expr)
    expr = re.sub(r"\bminus\b", "-", expr)
    expr = re.sub(r"\bdivided by\b", "/", expr)
    if re.fullmatch(r"[\d\s+\-*/().%]+", expr) and re.search(r"[+\-*/%]", expr) and re.search(r"\d", expr):
        try:
            tree = ast.parse(expr, mode="eval")
            res = _eval_node(tree.body)
            return f"{expr.strip()} = {_fmt(res)}"
        except Exception:
            return None
    return None


def parse_timer_command(text: str) -> tuple[str, int, str] | None:
    """Return ('start', seconds, label) | ('status', 0, '') | ('cancel', 0, '') | None."""
    raw = (text or "").strip()
    low = re.sub(r"[^\w\s]", "", raw.lower()).strip()

    if low in ("cancel timer", "stop timer", "clear timer", "delete timer", "cancel timers", "timer band kar"):
        return ("cancel", 0, "")
    if any(k in low for k in ("timer status", "time left", "how much time left", "active timers", "my timers", "kitna time bacha")):
        return ("status", 0, "")

    m = re.match(
        r"^(?:set\s+(?:a\s+)?timer(?:\s+for)?|timer(?:\s+for)?|remind\s+me\s+in|set\s+(?:a\s+)?reminder\s+(?:for|in))\s+(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours|m|min|mins|minute|minutes|s|sec|secs|second|seconds)(?:\s+(?:to|for|about)\s+(.+))?$",
        low,
    )
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2)
    label = (m.group(3) or "Timer").strip().capitalize()
    if unit.startswith("h"):
        secs = int(round(num * 3600))
    elif unit.startswith("m"):
        secs = int(round(num * 60))
    else:
        secs = int(round(num))
    return ("start", max(1, secs), label)
