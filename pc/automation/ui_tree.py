"""NOCA-pattern Windows UI Automation Computer Controller (Persistent Worker + State-Bound Refs).

Key engineering ideas imported from NVIDIA-Labs Open Computer Agent (NOCA, arXiv:2612.29645):
1. Persistent worker session (loads UIAutomationClient + Per-Monitor-v2 DPI awareness ONCE -> fast warm reads).
2. State-bound snapshots (unique `state_id` + `hwnd` + `title` + `ref`/uia_id).
3. Preflight reconciliation (`reconcile_ref(state_id, uia_id)` blocks stale clicks if the window changed!).
4. Zero Docker, zero WSL2, zero extra pip packages — runs natively on Windows 10/11.
"""

from __future__ import annotations

import atexit
from collections import OrderedDict
import ctypes
import json
import re
import subprocess
import threading
import time
import uuid
from typing import Any

_INTERACTIVE_ROLES = {
    "Button",
    "Edit",
    "Hyperlink",
    "MenuItem",
    "TabItem",
    "ComboBox",
    "ListItem",
    "CheckBox",
    "RadioButton",
    "TreeItem",
    "SplitButton",
}

_PS_WORKER_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
if (-not ('BuddyUIAHost' -as [type])) {
  Add-Type -Name BuddyUIAHost -Namespace B -MemberDefinition @'
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
'@
}
# Per-Monitor-v2 DPI awareness (-4) so screenshot & UIA pixel bounds always align (NOCA DPI rule)
try { [void][B.BuddyUIAHost]::SetProcessDpiAwarenessContext([IntPtr](-4)) } catch {}

$cond = New-Object System.Windows.Automation.PropertyCondition(
  [System.Windows.Automation.AutomationElement]::IsOffscreenProperty, $false
)

[Console]::Out.WriteLine('READY')
[Console]::Out.Flush()

while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line -or $line -eq 'QUIT') { break }
  $parts = $line.Split(' ')
  $cmd = $parts[0]
  try {
    $fg = [B.BuddyUIAHost]::GetForegroundWindow()
    if ($cmd -eq 'FG') {
      $t = ''
      if ($fg -ne [IntPtr]::Zero) {
        try {
          $w = [System.Windows.Automation.AutomationElement]::FromHandle($fg)
          $t = [string]$w.Current.Name
        } catch {}
      }
      [Console]::Out.WriteLine((@{ ok = $true; hwnd = [int64]$fg; title = $t } | ConvertTo-Json -Compress))
      [Console]::Out.Flush()
      continue
    }

    $maxOut = 160
    if ($parts.Length -ge 2) {
      [void][int]::TryParse($parts[1], [ref]$maxOut)
    }
    if ($fg -eq [IntPtr]::Zero) {
      [Console]::Out.WriteLine((@{ ok = $true; title = ''; hwnd = 0; elements = @() } | ConvertTo-Json -Compress))
      [Console]::Out.Flush()
      continue
    }
    $win = [System.Windows.Automation.AutomationElement]::FromHandle($fg)
    $title = [string]$win.Current.Name
    $items = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
    $out = New-Object System.Collections.Generic.List[object]
    foreach ($el in $items) {
      if ($out.Count -ge $maxOut) { break }
      try {
        $c = $el.Current
        $name = ([string]$c.Name).Trim()
        if (-not $name -or $name.Length -gt 120) { continue }
        $role = ([string]$c.ControlType.ProgrammaticName) -replace '^ControlType\.', ''
        if ($role -notmatch '^(Button|Edit|Hyperlink|MenuItem|TabItem|ComboBox|ListItem|CheckBox|RadioButton|TreeItem|SplitButton)$') { continue }
        if (-not $c.IsEnabled) { continue }
        $r = $c.BoundingRectangle
        if ([double]::IsInfinity($r.Width) -or [double]::IsNaN($r.Width) -or $r.Width -lt 6 -or $r.Height -lt 6) { continue }
        if ($r.Width -gt 1800 -and $r.Height -gt 900) { continue }
        $x = [int]$r.X; $y = [int]$r.Y; $w = [int]$r.Width; $h = [int]$r.Height
        $out.Add(@{
          role = $role
          name = $name
          x = $x; y = $y; w = $w; h = $h
          cx = $x + [int]($w / 2)
          cy = $y + [int]($h / 2)
        })
      } catch { continue }
    }
    [Console]::Out.WriteLine((@{ ok = $true; title = $title; hwnd = [int64]$fg; elements = $out } | ConvertTo-Json -Depth 4 -Compress))
    [Console]::Out.Flush()
  } catch {
    [Console]::Out.WriteLine((@{ ok = $false; error = $_.Exception.Message } | ConvertTo-Json -Compress))
    [Console]::Out.Flush()
  }
}
"""

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SNAPSHOT_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_MAX_SNAPSHOTS = 8
_WORKER_LOCK = threading.Lock()
_WORKER_PROC: subprocess.Popen[str] | None = None


def _get_fg_hwnd_fast() -> int:
    try:
        return int(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return 0


def _get_fg_title_fast(hwnd: int) -> str:
    if not hwnd:
        return ""
    try:
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ""


def _ensure_worker_locked() -> subprocess.Popen[str] | None:
    global _WORKER_PROC
    if _WORKER_PROC is not None and _WORKER_PROC.poll() is None:
        return _WORKER_PROC
    try:
        proc = subprocess.Popen(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                _PS_WORKER_SCRIPT,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        # Wait for READY handshake (cold start happens ONCE for the whole app lifetime!)
        ready_line = proc.stdout.readline().strip() if proc.stdout else ""
        if ready_line != "READY":
            proc.kill()
            return None
        _WORKER_PROC = proc
        return proc
    except Exception:
        _WORKER_PROC = None
        return None


def stop_worker() -> None:
    """Cleanly shut down the persistent PowerShell UIA worker."""
    global _WORKER_PROC
    with _WORKER_LOCK:
        proc = _WORKER_PROC
        _WORKER_PROC = None
        if proc is not None and proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.write("QUIT\n")
                    proc.stdin.flush()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


atexit.register(stop_worker)


def _norm_tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall((text or "").lower()))


def score_element_match(query: str, name: str, role: str = "") -> float:
    """Pure fuzzy similarity scorer (0..1) matching a spoken UI target to an OS control."""
    q = re.sub(r"\s+", " ", (query or "").strip().lower())
    n = re.sub(r"\s+", " ", (name or "").strip().lower())
    if not q or not n:
        return 0.0
    if q == n:
        base = 1.0
    elif n.startswith(q):
        base = 0.88 - min(0.18, max(0, len(n) - len(q)) * 0.006)
    elif q in n:
        base = 0.78 - min(0.20, max(0, len(n) - len(q)) * 0.004)
    elif n in q and len(n) >= 3:
        base = 0.62
    else:
        qt = _norm_tokens(q)
        nt = _norm_tokens(n)
        if not qt or not nt:
            return 0.0
        inter = len(qt & nt)
        if inter == 0:
            return 0.0
        recall = inter / len(qt)
        prec = inter / len(nt)
        base = (0.68 * recall) + (0.22 * prec)
    if role in ("Button", "Hyperlink", "TabItem", "MenuItem", "SplitButton"):
        base += 0.04
    elif role == "Edit" and any(w in q for w in ("search", "box", "input", "field", "address", "message", "type")):
        base += 0.06
    return min(1.0, round(base, 4))


def filter_and_dedupe_elements(raw_elements: list[dict[str, Any]], max_items: int = 80) -> list[dict[str, Any]]:
    """Keep valid unique interactive controls and assign stable 1-based uia_id indices."""
    seen: set[tuple[str, str, int, int]] = set()
    cleaned: list[dict[str, Any]] = []
    for el in raw_elements or []:
        if not isinstance(el, dict):
            continue
        name = str(el.get("name", "")).strip()
        role = str(el.get("role", "")).strip()
        if not name or (role and role not in _INTERACTIVE_ROLES):
            continue
        try:
            cx = int(el.get("cx", 0))
            cy = int(el.get("cy", 0))
            w = int(el.get("w", 0))
            h = int(el.get("h", 0))
        except (TypeError, ValueError):
            continue
        if w < 6 or h < 6:
            continue
        sig = (role, name.lower(), cx // 8, cy // 8)
        if sig in seen:
            continue
        seen.add(sig)
        cleaned.append(
            {
                "id": len(cleaned) + 1,
                "role": role,
                "name": name,
                "x": int(el.get("x", cx - w // 2)),
                "y": int(el.get("y", cy - h // 2)),
                "w": w,
                "h": h,
                "cx": cx,
                "cy": cy,
            }
        )
        if len(cleaned) >= max_items:
            break
    return cleaned


def _query_worker_line(cmd_line: str, timeout_sec: float = 4.5) -> str | None:
    """Send one command line to the persistent PowerShell worker with timeout guard."""
    with _WORKER_LOCK:
        proc = _ensure_worker_locked()
        if proc is None or proc.stdin is None or proc.stdout is None:
            return None
        result: list[str] = []
        err: list[Exception] = []

        def _io() -> None:
            try:
                proc.stdin.write(cmd_line + "\n")
                proc.stdin.flush()
                result.append(proc.stdout.readline())
            except Exception as exc:
                err.append(exc)

        th = threading.Thread(target=_io, daemon=True)
        th.start()
        th.join(timeout=timeout_sec)
        if th.is_alive() or err or not result:
            # Hung worker -> kill cleanly so next call spawns a fresh worker
            try:
                proc.kill()
            except Exception:
                pass
            global _WORKER_PROC
            _WORKER_PROC = None
            return None
        return result[0].strip()


def get_ui_snapshot(max_elements: int = 90, timeout_sec: float = 5.0) -> dict[str, Any]:
    """Capture a state-bound snapshot of the active window's interactive UI Automation tree."""
    t0 = time.time()
    limit_raw = max(20, min(200, int(max_elements) * 2))
    raw_line = _query_worker_line(f"SNAP {limit_raw}", timeout_sec=timeout_sec)
    if not raw_line:
        return {"ok": False, "state_id": "", "title": "", "hwnd": 0, "elements": [], "ms": int((time.time() - t0) * 1000)}
    try:
        data = json.loads(raw_line)
        if not data.get("ok"):
            return {"ok": False, "state_id": "", "title": "", "hwnd": 0, "elements": [], "error": str(data.get("error", "")), "ms": int((time.time() - t0) * 1000)}
        elems = data.get("elements") or []
        if isinstance(elems, dict):
            elems = [elems]
        cleaned = filter_and_dedupe_elements(elems, max_items=max_elements)
        state_id = f"st_{uuid.uuid4().hex[:10]}"
        snap = {
            "ok": True,
            "state_id": state_id,
            "ts": round(time.time(), 3),
            "title": str(data.get("title", "")),
            "hwnd": int(data.get("hwnd", 0) or 0),
            "elements": cleaned,
            "ms": int((time.time() - t0) * 1000),
        }
        _SNAPSHOT_CACHE[state_id] = snap
        while len(_SNAPSHOT_CACHE) > _MAX_SNAPSHOTS:
            _SNAPSHOT_CACHE.popitem(last=False)
        return snap
    except Exception as exc:
        return {"ok": False, "state_id": "", "title": "", "hwnd": 0, "elements": [], "error": str(exc)[:120], "ms": int((time.time() - t0) * 1000)}


def reconcile_ref(
    state_id: str,
    uia_id: int,
    max_age_sec: float = 12.0,
) -> tuple[bool, dict[str, Any] | None, str]:
    """NOCA state-bound preflight check: verify the live window STILL matches what the agent saw!"""
    snap = _SNAPSHOT_CACHE.get(state_id)
    if not snap:
        return False, None, "Snapshot expired or unknown."
    age = time.time() - float(snap.get("ts", 0))
    if age > max_age_sec:
        return False, None, f"Snapshot stale ({age:.1f}s old) — re-observing."
    target = next((e for e in snap.get("elements", []) if int(e["id"]) == int(uia_id)), None)
    if not target:
        return False, None, f"Control #{uia_id} not found in snapshot {state_id}."
    live_hwnd = _get_fg_hwnd_fast()
    snap_hwnd = int(snap.get("hwnd", 0) or 0)
    if snap_hwnd and live_hwnd and live_hwnd != snap_hwnd:
        return False, None, "Foreground window changed since observation — aborted stale click."
    live_title = _get_fg_title_fast(live_hwnd)
    snap_title = str(snap.get("title", ""))
    if snap_title and live_title and live_title != snap_title:
        return False, None, f"Window title changed ('{snap_title[:24]}' -> '{live_title[:24]}') — aborted stale click."
    return True, target, "OK"


def find_element(
    query: str,
    elements: list[dict[str, Any]] | None = None,
    min_score: float = 0.62,
) -> tuple[dict[str, Any] | None, float]:
    """Find the best matching UI element by name from the active window accessibility tree."""
    if elements is None:
        snap = get_ui_snapshot(max_elements=100)
        if not snap.get("ok"):
            return None, 0.0
        elements = snap.get("elements", [])
    best_el: dict[str, Any] | None = None
    best_score = 0.0
    for el in elements:
        sc = score_element_match(query, str(el.get("name", "")), str(el.get("role", "")))
        if sc > best_score:
            best_score = sc
            best_el = el
    if best_el is None or best_score < min_score:
        return None, best_score
    return best_el, best_score


def format_ui_digest(elements: list[dict[str, Any]], limit: int = 45) -> str:
    """Compact indexed accessibility list for NOCA-pattern hybrid planning."""
    lines: list[str] = []
    for el in (elements or [])[:limit]:
        name = str(el.get("name", "")).replace("\n", " ").strip()[:54]
        lines.append(f"[{el['id']}] {el['role']} \"{name}\" @({el['cx']},{el['cy']})")
    return "\n".join(lines)
