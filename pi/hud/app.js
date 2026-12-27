(() => {
  const stage = document.getElementById("stage");
  const visor = document.getElementById("visor");
  const stateLabel = document.getElementById("stateLabel");
  const captionText = document.getElementById("captionText");
  const answerText = document.getElementById("answerText");
  const clockBig = document.getElementById("clockBig");
  const clockMeta = document.getElementById("clockMeta");
  const clockModePill = document.getElementById("clockModePill");
  const pcStatus = document.getElementById("pcStatus");
  const piStatus = document.getElementById("piStatus");
  const miniTelemetry = document.getElementById("miniTelemetry");
  const clockEl = document.getElementById("clock");
  const micBar = document.getElementById("micBar");
  const chips = Array.from(document.querySelectorAll(".chip"));

  const DEFAULT_CAPTIONS = {
    STANDBY: "Ready — tap visor to react",
    LISTENING: "Listening...",
    PROCESSING: "Thinking...",
    PLANNING: "Planning next step...",
    EXECUTING: "Executing action...",
    SPEAKING: "Answering...",
    HAPPY: "Yay!",
    LOVE: "Love you!",
    ANGRY: "Grr!",
    SAD: "Aww...",
    SURPRISED: "WHOA!!",
    WINK: "Got you!",
    SLEEPY: "Zzz...",
    COOL: "Too cool!",
    ERROR: "Oops!",
  };

  const TAP_CYCLE = ["HAPPY", "LOVE", "WINK", "COOL", "SURPRISED", "ANGRY", "SAD", "SLEEPY"];
  let tapIdx = 0;
  let currentState = "STANDBY";
  let revertTimer = null;
  let answerTimer = null;
  let clockModeActive = false;
  let lastActivityMs = Date.now();
  let lastTelemetryStr = "CPU --% · RAM --%";
  let lastWsMsgMs = Date.now();
  let lastTransientStateMs = 0;

  function setState(state, detail, temporaryMs = 0) {
    const next = (state || "STANDBY").toUpperCase();
    if (revertTimer) { clearTimeout(revertTimer); revertTimer = null; }
    stage.dataset.state = next;
    stateLabel.textContent = next;
    captionText.textContent = detail || DEFAULT_CAPTIONS[next] || "";
    chips.forEach((c) => c.classList.toggle("active", c.dataset.react === next));
    if (["PROCESSING", "PLANNING", "EXECUTING"].includes(next)) {
      lastTransientStateMs = Date.now();
    } else {
      lastTransientStateMs = 0;
    }
    if (temporaryMs > 0) {
      revertTimer = setTimeout(() => setState(currentState), temporaryMs);
    } else {
      currentState = next;
    }
  }

  function hideAnswer() {
    if (answerTimer) { clearTimeout(answerTimer); answerTimer = null; }
    visor.classList.remove("show-answer");
    answerText.textContent = "";
  }

  function setClockMode(active, label = "FOCUS MODE") {
    clockModeActive = Boolean(active);
    if (clockModeActive) {
      hideAnswer();
      if (clockModePill) clockModePill.textContent = label;
      visor.classList.add("show-clock");
      stage.dataset.state = "CLOCK";
      stateLabel.textContent = "CLOCK";
      captionText.textContent = "Tap visor or say 'normal mode' to exit";
      updateClock();
    } else {
      visor.classList.remove("show-clock");
      setState("STANDBY");
    }
  }

  function showAnswerOnVisor(text, expr = "SPEAKING", durationMs = 5000) {
    if (!text) return;
    hideAnswer();
    answerText.textContent = text;
    visor.classList.add("show-answer");
    currentState = "STANDBY";
    stage.dataset.state = expr;
    stateLabel.textContent = expr;
    captionText.textContent = text;
    chips.forEach((c) => c.classList.toggle("active", c.dataset.react === expr));
    if (revertTimer) { clearTimeout(revertTimer); revertTimer = null; }
    answerTimer = setTimeout(() => {
      hideAnswer();
      setState("STANDBY");
    }, durationMs);
  }

  // Natural periodic blink in STANDBY
  function scheduleBlink() {
    const wait = 2800 + Math.random() * 3400;
    setTimeout(() => {
      if (stage.dataset.state === "STANDBY" && !visor.classList.contains("show-answer")) {
        visor.classList.add("blink");
        setTimeout(() => visor.classList.remove("blink"), 140);
      }
      scheduleBlink();
    }, wait);
  }
  scheduleBlink();

  // Live clock (updates both header clock & giant Desk Clock overlay)
  function updateClock() {
    const now = new Date();
    clockEl.textContent = now.toTimeString().slice(0, 8);
    if (clockBig) {
      let h = now.getHours();
      const ampm = h >= 12 ? "PM" : "AM";
      h = h % 12 || 12;
      const mm = String(now.getMinutes()).padStart(2, "0");
      clockBig.textContent = `${h}:${mm} ${ampm}`;
    }
    if (clockMeta) {
      const dateStr = now.toLocaleDateString("en-US", { weekday: "short", day: "numeric", month: "short" });
      clockMeta.textContent = `${dateStr} · ${lastTelemetryStr}`;
    }
  }
  setInterval(updateClock, 1000);
  updateClock();

  // Idle Desk Companion — living moods after 35s idle
  setInterval(() => {
    if (clockModeActive || visor.classList.contains("show-answer")) return;
    if (stage.dataset.state !== "STANDBY") return;
    if ((Date.now() - lastActivityMs) < 35000) return;
    const hr = new Date().getHours();
    if (hr >= 23 || hr < 6) {
      setState("SLEEPY", "Zzz... resting", 8000);
    } else if (Math.random() < 0.45) {
      setState("WINK", "Still here!", 1600);
    } else {
      setState("HAPPY", "Ready anytime", 1600);
    }
  }, 18000);

  // Tap visor -> exit clock/answer OR cycle fun expressions!
  visor.addEventListener("click", () => {
    lastActivityMs = Date.now();
    if (clockModeActive) {
      setClockMode(false);
      return;
    }
    if (visor.classList.contains("show-answer")) {
      hideAnswer();
      return;
    }
    const expr = TAP_CYCLE[tapIdx % TAP_CYCLE.length];
    tapIdx += 1;
    setState(expr, DEFAULT_CAPTIONS[expr], 2200);
  });

  // Reaction preview chips & keyboard shortcuts
  chips.forEach((chip) => {
    chip.addEventListener("click", () => {
      visor.classList.remove("show-answer");
      setState(chip.dataset.react);
    });
  });
  const KEY_MAP = {
    "1": "STANDBY",
    "2": "LISTENING",
    "3": "PROCESSING",
    "4": "PLANNING",
    "5": "EXECUTING",
    "6": "HAPPY",
    "7": "LOVE",
    "8": "ANGRY",
    "9": "SAD",
    "0": "SURPRISED",
    "w": "WINK",
    "c": "COOL",
    "z": "SLEEPY",
    "e": "ERROR",
  };
  document.addEventListener("keydown", (e) => {
    const k = e.key.toLowerCase();
    if (KEY_MAP[k]) {
      visor.classList.remove("show-answer");
      setState(KEY_MAP[k]);
    }
  });

  // WebSocket to PC Hub
  let ws = null;
  function wsUrl() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.SKYDIVE_HUB_HOST || location.host || "127.0.0.1:9000";
    return `${proto}//${host}/ws/hud`;
  }

  function send(type, payload = {}) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type, source: "pi_hud", payload }));
    }
  }

  // Anti-freeze Watchdog: reconnect dead WS + auto-recover stuck PROCESSING/EXECUTING states
  setInterval(() => {
    const now = Date.now();
    if (ws && ws.readyState === WebSocket.OPEN && (now - lastWsMsgMs) > 25000) {
      try { ws.close(); } catch {}
    }
    if (lastTransientStateMs > 0 && (now - lastTransientStateMs) > 15000) {
      lastTransientStateMs = 0;
      if (!clockModeActive && !visor.classList.contains("show-answer")) {
        setState("STANDBY", "Recovered — ready");
      }
    }
  }, 5000);

  function connect() {
    try {
      ws = new WebSocket(wsUrl());
    } catch {
      setTimeout(connect, 3000);
      return;
    }
    ws.onopen = () => {
      lastWsMsgMs = Date.now();
      pcStatus.textContent = "PC: ON";
      pcStatus.classList.remove("offline");
    };
    ws.onclose = () => {
      pcStatus.textContent = "PC: OFF";
      pcStatus.classList.add("offline");
      setTimeout(connect, 2000);
    };
    ws.onmessage = (ev) => {
      lastWsMsgMs = Date.now();
      const msg = JSON.parse(ev.data);
      const p = msg.payload || {};

      if (msg.type === "telemetry") {
        lastTelemetryStr = `CPU ${Math.round(p.cpu_percent || 0)}% · RAM ${Math.round(p.ram_percent || 0)}%`;
        miniTelemetry.textContent = lastTelemetryStr;
        piStatus.textContent = p.pi_online ? "PI: ON" : "PI: OFF";
        piStatus.classList.toggle("offline", !p.pi_online);
      } else if (msg.type === "device_status") {
        piStatus.textContent = p.pi_online ? "PI: ON" : "PI: OFF";
        piStatus.classList.toggle("offline", !p.pi_online);
      } else if (msg.type === "state_change") {
        const next = (p.state || "STANDBY").toUpperCase();
        if (next === "LISTENING" || next === "PROCESSING" || next === "EXECUTING") {
          lastActivityMs = Date.now();
          hideAnswer();
        }
        if (!clockModeActive && !visor.classList.contains("show-answer")) {
          setState(next, p.detail || p.command || "");
        }
      } else if (msg.type === "audio_level") {
        const rms = Math.min(1, Number(p.rms || 0) * 6);
        micBar.style.transform = `scaleX(${Math.max(0.08, rms).toFixed(3)})`;
      } else if (msg.type === "transcript") {
        lastActivityMs = Date.now();
        if (p.text) {
          hideAnswer();
          captionText.textContent = `"${p.text}"`;
        }
      } else if (msg.type === "action_result") {
        lastActivityMs = Date.now();
        const ok = p.ok !== false && p.status !== "error";
        const expr = p.expression || (ok ? "HAPPY" : "ERROR");
        if (p.mode === "focus" || p.mode === "clock" || expr === "CLOCK") {
          setClockMode(true, p.mode === "focus" ? "FOCUS MODE" : "DESK CLOCK");
        } else if (p.mode === "normal") {
          setClockMode(false);
        } else if (p.hold_expression) {
          visor.classList.remove("show-clock");
          clockModeActive = false;
          hideAnswer();
          setState(expr, p.message || "");
        } else if (p.show_answer && p.message) {
          visor.classList.remove("show-clock");
          clockModeActive = false;
          showAnswerOnVisor(p.message, expr, 5000);
        } else {
          hideAnswer();
          if (!clockModeActive) setState(expr, p.message || (ok ? "Done!" : "Failed"), 2200);
        }
      }
    };
  }

  document.getElementById("btnListen").onclick = () => {
    visor.classList.remove("show-answer");
    setState("LISTENING", "Listening...");
    send("start_listening");
  };
  document.getElementById("btnStop").onclick = () => {
    visor.classList.remove("show-answer");
    setState("STANDBY", "Stopped");
    send("stop");
  };
  document.getElementById("btnStatus").onclick = () => send("request_status");
  document.getElementById("btnClear").onclick = () => {
    visor.classList.remove("show-answer");
    setState("STANDBY", "Cleared");
    send("clear_logs");
  };

  setState("STANDBY");

  // Fix Chromium minimum-window-width overflow on tiny 320x240 Pi LCDs
  function fitToPhysicalScreen() {
    const sw = window.screen ? window.screen.width : window.innerWidth;
    const sh = window.screen ? window.screen.height : window.innerHeight;
    if (sw > 0 && sh > 0 && (window.innerWidth > sw + 4 || window.innerHeight > sh + 4)) {
      stage.style.width = `${sw}px`;
      stage.style.height = `${sh}px`;
      stage.style.maxWidth = `${sw}px`;
      stage.style.maxHeight = `${sh}px`;
      document.body.classList.add("compact-pi");
    } else {
      stage.style.width = "";
      stage.style.height = "";
      stage.style.maxWidth = "";
      stage.style.maxHeight = "";
    }
  }
  function reportViewport() {
    try {
      const sr = stage.getBoundingClientRect();
      const vr = visor.getBoundingClientRect();
      const br = document.querySelector(".topbar").getBoundingClientRect();
      fetch("/api/pi_debug", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          innerW: window.innerWidth,
          innerH: window.innerHeight,
          screenW: window.screen.width,
          screenH: window.screen.height,
          dpr: window.devicePixelRatio,
          stage: [Math.round(sr.left), Math.round(sr.top), Math.round(sr.width), Math.round(sr.height)],
          topbar: [Math.round(br.left), Math.round(br.top), Math.round(br.width), Math.round(br.height)],
          visor: [Math.round(vr.left), Math.round(vr.top), Math.round(vr.width), Math.round(vr.height)],
          compact: document.body.classList.contains("compact-pi"),
          ua: navigator.userAgent.slice(0, 60),
        }),
      }).catch(() => {});
    } catch {}
  }

  window.addEventListener("resize", () => { fitToPhysicalScreen(); reportViewport(); });
  fitToPhysicalScreen();
  setTimeout(reportViewport, 400);

  connect();
})();
