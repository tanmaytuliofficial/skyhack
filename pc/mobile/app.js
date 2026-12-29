(() => {
  const authScreen = document.getElementById("authScreen");
  const appShell = document.getElementById("appShell");
  const authForm = document.getElementById("authForm");
  const pinInput = document.getElementById("pinInput");
  const authErr = document.getElementById("authErr");
  const hdrState = document.getElementById("hdrState");
  const pcPill = document.getElementById("pcPill");
  const piPill = document.getElementById("piPill");
  const lastReply = document.getElementById("lastReply");
  const cmdInput = document.getElementById("cmdInput");
  const micBtn = document.getElementById("micBtn");
  const volSlider = document.getElementById("volSlider");
  const briSlider = document.getElementById("briSlider");
  const volVal = document.getElementById("volVal");
  const briVal = document.getElementById("briVal");
  const screenImg = document.getElementById("screenImg");
  const screenEmpty = document.getElementById("screenEmpty");
  const btnAutoScreen = document.getElementById("btnAutoScreen");
  const piBanner = document.getElementById("piBanner");
  const logFeed = document.getElementById("logFeed");
  const metaHost = document.getElementById("metaHost");
  const metaState = document.getElementById("metaState");
  const metaWs = document.getElementById("metaWs");
  const toastEl = document.getElementById("toast");
  const btnInstallApp = document.getElementById("btnInstallApp");

  let ws = null;
  let piOnline = false;
  let autoTimer = null;
  let toastTimer = null;
  let rec = null;
  let recStream = null;
  let recChunks = [];
  let deferredInstall = null;

  metaHost.textContent = location.host;

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/mobile/sw.js", { scope: "/mobile/" }).catch(() => {});
  }
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredInstall = e;
    btnInstallApp.hidden = false;
  });
  btnInstallApp.addEventListener("click", async () => {
    if (!deferredInstall) return;
    deferredInstall.prompt();
    await deferredInstall.userChoice.catch(() => {});
    deferredInstall = null;
    btnInstallApp.hidden = true;
  });

  function haptic(ms = 18) {
    if (navigator.vibrate) try { navigator.vibrate(ms); } catch {}
  }

  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.hidden = true; }, 2200);
  }

  function addLog(level, msg) {
    const row = document.createElement("div");
    row.className = "log-row " + (level || "info");
    const ts = new Date().toTimeString().slice(0, 8);
    row.textContent = `[${ts}] ${msg}`;
    logFeed.prepend(row);
    while (logFeed.children.length > 50) logFeed.removeChild(logFeed.lastChild);
  }

  function setPiState(online) {
    piOnline = Boolean(online);
    piPill.classList.toggle("offline", !piOnline);
    piBanner.textContent = piOnline
      ? "Raspberry Pi is online — tap any visor mood below."
      : "Raspberry Pi is offline — reconnect Pi to unlock visor controls.";
    document.querySelectorAll(".pi-btn, #btnPiListen").forEach((b) => {
      b.disabled = !piOnline;
    });
  }

  function applyTelemetry(p) {
    if (!p) return;
    document.getElementById("mCpu").textContent = `${p.cpu_percent}%`;
    document.getElementById("mCpuBar").style.width = `${p.cpu_percent}%`;
    document.getElementById("mRam").textContent = `${p.ram_percent}%`;
    document.getElementById("mRamBar").style.width = `${p.ram_percent}%`;
    document.getElementById("mDisk").textContent = `${p.disk_g_free_gb} GB`;
    const up = Math.floor(p.uptime_sec || 0);
    document.getElementById("mUp").textContent = up >= 3600 ? `${Math.floor(up / 3600)}h` : `${Math.floor(up / 60)}m`;
    setPiState(p.pi_online);
  }

  function showApp() {
    authScreen.hidden = true;
    appShell.hidden = false;
    connectWs();
    loadInitialStatus();
  }

  function showAuth(msg = "") {
    stopAutoScreen();
    if (ws) { try { ws.close(); } catch {} ws = null; }
    appShell.hidden = true;
    authScreen.hidden = false;
    if (msg) {
      authErr.textContent = msg;
      authErr.hidden = false;
    } else {
      authErr.hidden = true;
    }
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, { credentials: "same-origin", ...opts });
    if (res.status === 401) {
      showAuth("Session expired. Enter your pairing PIN.");
      throw new Error("Unauthorized");
    }
    return res;
  }

  async function loadInitialStatus() {
    try {
      const r = await api("/api/mobile/status");
      const d = await r.json();
      hdrState.textContent = d.state || "STANDBY";
      metaState.textContent = d.state || "STANDBY";
      applyTelemetry(d.telemetry);
      logFeed.innerHTML = "";
      (d.logs || []).slice().reverse().forEach((e) => {
        const row = document.createElement("div");
        row.className = "log-row " + (e.level || "info");
        row.textContent = e.message || "";
        logFeed.appendChild(row);
      });
    } catch {}
  }

  function connectWs() {
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(`${proto}//${location.host}/ws/mobile`);
    ws.onopen = () => {
      pcPill.classList.remove("offline");
      metaWs.textContent = "Live";
    };
    ws.onclose = (ev) => {
      pcPill.classList.add("offline");
      metaWs.textContent = "Reconnecting…";
      if (ev.code === 4001) {
        showAuth("Session expired. Enter your pairing PIN.");
        return;
      }
      if (!appShell.hidden) setTimeout(connectWs, 2500);
    };
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      const p = msg.payload || {};
      if (msg.type === "telemetry") applyTelemetry(p);
      else if (msg.type === "device_status") setPiState(p.pi_online);
      else if (msg.type === "state_change") {
        hdrState.textContent = p.state || "STANDBY";
        metaState.textContent = p.state || "STANDBY";
      } else if (msg.type === "action_result" && p.message) {
        lastReply.textContent = p.message;
      } else if (msg.type === "log" && p.message) {
        addLog(p.level, p.message);
      } else if (msg.type === "clear_logs") {
        logFeed.innerHTML = "";
      }
    };
  }

  // Auth submit
  authForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const secret = pinInput.value.trim();
    if (!secret) return;
    authErr.hidden = true;
    try {
      const r = await fetch("/api/mobile/auth", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ secret }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) {
        authErr.textContent = d.message || "Invalid PIN.";
        authErr.hidden = false;
        haptic(40);
        return;
      }
      pinInput.value = "";
      haptic(20);
      showApp();
    } catch {
      authErr.textContent = "Cannot reach PC Hub.";
      authErr.hidden = false;
    }
  });

  // Check existing session on load
  fetch("/api/mobile/status", { credentials: "same-origin" })
    .then((r) => (r.ok ? showApp() : showAuth()))
    .catch(() => showAuth());

  // Navigation tabs
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(btn.dataset.tab).classList.add("active");
      if (btn.dataset.tab === "viewScreen" && screenImg.hidden) refreshScreen();
      if (btn.dataset.tab !== "viewScreen") stopAutoScreen();
    });
  });

  async function savePcScreenshotToPhone() {
    lastReply.textContent = "Saving screenshot to phone…";
    try {
      const r = await api(`/api/mobile/screen?t=${Date.now()}`);
      if (!r.ok) { showToast("Screenshot failed."); return; }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `buddy_ss_${Date.now()}.jpg`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      lastReply.textContent = "Screenshot saved to phone!";
      showToast("Saved to phone!");
    } catch {}
  }

  // Command send
  async function runCommand(text) {
    const clean = (text || "").trim();
    if (!clean) return;
    if (/\b(screenshot|screen\s*shot|take\s+ss|ss\s+le)\b/i.test(clean)) {
      haptic(15);
      await savePcScreenshotToPhone();
      return;
    }
    lastReply.textContent = `Running: ${clean}`;
    haptic(15);
    try {
      const r = await api("/api/mobile/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: clean }),
      });
      const d = await r.json();
      lastReply.textContent = d.message || "Done.";
      showToast(d.message || "Done.");
    } catch {}
  }
  document.getElementById("sendBtn").addEventListener("click", () => {
    const v = cmdInput.value.trim();
    cmdInput.value = "";
    runCommand(v);
  });
  cmdInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      const v = cmdInput.value.trim();
      cmdInput.value = "";
      runCommand(v);
    }
  });

  // Action tiles & Pi buttons
  async function runAction(action, extra = {}) {
    haptic(18);
    try {
      const r = await api("/api/mobile/action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, ...extra }),
      });
      const d = await r.json();
      if (d.message) {
        lastReply.textContent = d.message;
        showToast(d.message);
      }
    } catch {}
  }
  document.querySelectorAll(".tile[data-action]").forEach((t) => {
    t.addEventListener("click", () => {
      if (t.disabled) return;
      const act = t.dataset.action;
      if (act === "screenshot") { savePcScreenshotToPhone(); return; }
      if (act === "lock_pc" && !confirm("Lock your PC screen now?")) return;
      runAction(act, { target: act.startsWith("pi_") ? "pi" : "pc" });
    });
  });
  document.getElementById("btnPiListen").addEventListener("click", () => runAction("start_listening", { target: "pi" }));
  document.querySelectorAll(".chip-btn[data-cmd]").forEach((b) => {
    b.addEventListener("click", () => runCommand(b.dataset.cmd));
  });

  // Sliders (Volume & Brightness)
  let lastVol = 50;
  let volTimer = null;
  volSlider.addEventListener("input", () => {
    const val = Number(volSlider.value);
    volVal.textContent = `${val}%`;
    clearTimeout(volTimer);
    volTimer = setTimeout(() => {
      const delta = Math.max(-5, Math.min(5, Math.round((val - lastVol) / 4)));
      if (delta !== 0) {
        lastVol = val;
        runAction("set_volume", { value: val, delta });
      }
    }, 180);
  });
  let briTimer = null;
  briSlider.addEventListener("input", () => {
    const val = Number(briSlider.value);
    briVal.textContent = `${val}%`;
    clearTimeout(briTimer);
    briTimer = setTimeout(() => runAction("set_brightness", { value: val }), 220);
  });

  // Push-to-talk Voice Mic on Phone
  async function togglePhoneMic() {
    if (rec && rec.state === "recording") {
      rec.stop();
      return;
    }
    try {
      recStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      recChunks = [];
      rec = new MediaRecorder(recStream);
      rec.ondataavailable = (e) => { if (e.data.size > 0) recChunks.push(e.data); };
      rec.onstop = async () => {
        micBtn.classList.remove("recording");
        recStream.getTracks().forEach((t) => t.stop());
        if (!recChunks.length) return;
        const blob = new Blob(recChunks, { type: "audio/webm" });
        lastReply.textContent = "Transcribing voice…";
        const fd = new FormData();
        fd.append("audio", blob, "mobile.webm");
        try {
          const r = await api("/api/mobile/voice", { method: "POST", body: fd });
          const d = await r.json();
          lastReply.textContent = d.transcript ? `"${d.transcript}" → ${d.message || ""}` : (d.message || "No speech heard.");
          showToast(d.message || "Done");
        } catch {}
      };
      rec.start();
      micBtn.classList.add("recording");
      haptic(25);
      lastReply.textContent = "Listening on phone… tap mic again to send.";
    } catch {
      showToast("Mic needs HTTPS or permission.");
    }
  }
  micBtn.addEventListener("click", togglePhoneMic);

  // Live Screen Viewer
  async function refreshScreen() {
    try {
      const r = await api(`/api/mobile/screen?t=${Date.now()}`);
      if (!r.ok) {
        showToast("Screen capture failed.");
        return;
      }
      const blob = await r.blob();
      const prevUrl = screenImg.dataset.objUrl;
      const objUrl = URL.createObjectURL(blob);
      screenImg.src = objUrl;
      screenImg.dataset.objUrl = objUrl;
      screenImg.hidden = false;
      screenEmpty.hidden = true;
      if (prevUrl) URL.revokeObjectURL(prevUrl);
    } catch {}
  }
  function stopAutoScreen() {
    if (autoTimer) {
      clearInterval(autoTimer);
      autoTimer = null;
      btnAutoScreen.textContent = "Auto 3s: OFF";
      btnAutoScreen.classList.remove("active");
    }
  }
  document.getElementById("btnRefreshScreen").addEventListener("click", refreshScreen);
  document.getElementById("btnSnapOpen").addEventListener("click", () => runCommand("what is on my screen"));
  btnAutoScreen.addEventListener("click", () => {
    if (autoTimer) {
      stopAutoScreen();
    } else {
      refreshScreen();
      autoTimer = setInterval(refreshScreen, 3000);
      btnAutoScreen.textContent = "Auto 3s: ON";
      btnAutoScreen.classList.add("active");
    }
  });

  // Logs & Settings
  document.getElementById("btnClearLogs").addEventListener("click", () => runAction("clear_logs"));
  document.getElementById("btnLogout").addEventListener("click", async () => {
    await fetch("/api/mobile/logout", { method: "POST", credentials: "same-origin" }).catch(() => {});
    showAuth("Signed out.");
  });
})();
