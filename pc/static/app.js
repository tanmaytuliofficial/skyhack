import { GestureStateMachine, DWELL_CLICK_MS, COOLDOWN_MS } from "/static/gesture_math.js?v=4";

const HAND_CONNECTIONS = [
  [0, 1], [1, 2], [2, 3], [3, 4],
  [0, 5], [5, 6], [6, 7], [7, 8],
  [5, 9], [9, 10], [10, 11], [11, 12],
  [9, 13], [13, 14], [14, 15], [15, 16],
  [13, 17], [17, 18], [18, 19], [19, 20],
  [0, 17],
];

const DIAL_ARC_LEN = 179; // 270° of r=38 circumference (239)
const CURSOR_RING_LEN = 126; // 2 * pi * r=20 circumference (125.66)
const MAX_FPS_MS = 1000 / 15; // Strict 15 FPS cap to protect CPU

// DOM references
const camStage = document.getElementById("camStage");
const stateLabel = document.getElementById("stateLabel");
const stateDetail = document.getElementById("stateDetail");
const piStatus = document.getElementById("piStatus");
const pcStatus = document.getElementById("pcStatus");
const clockEl = document.getElementById("clock");
const logList = document.getElementById("logList");
const waveCanvas = document.getElementById("waveform");
const waveCtx = waveCanvas.getContext("2d");
const webcamEl = document.getElementById("webcam");
const skelCanvas = document.getElementById("skeletonCanvas");
const skelCtx = skelCanvas.getContext("2d");
const camStandby = document.getElementById("camStandby");
const btnCamToggle = document.getElementById("btnCamToggle");
const camToggleLabel = document.getElementById("camToggleLabel");
const perfBadge = document.getElementById("perfBadge");
const gestureChip = document.getElementById("gestureChip");
const targetChip = document.getElementById("targetChip");
const targetPcBtn = document.getElementById("targetPc");
const targetPiBtn = document.getElementById("targetPi");
const targetNote = document.getElementById("targetNote");
const piOfflineBanner = document.getElementById("piOfflineBanner");
const tabCmds = document.getElementById("tabCmds");
const tabPi = document.getElementById("tabPi");
const panelCmds = document.getElementById("panelCmds");
const panelPi = document.getElementById("panelPi");
const leftPanelTitle = document.getElementById("leftPanelTitle");
const pinchCursor = document.getElementById("pinchCursor");
const cursorProgress = document.getElementById("cursorProgress");
const btnListen = document.getElementById("btnListen");

// App state
let targetDevice = "pc";
let piOnline = false;
let activePanel = 0; // 0 = PC Command tiles, 1 = Pi & Faces tiles
let lastHoverEl = null;

// ---- Real microphone level ring buffer (ZERO fake data) ----
const waveHistory = new Array(40).fill(0);
function drawWaveform() {
  const w = waveCanvas.width;
  const h = waveCanvas.height;
  waveCtx.clearRect(0, 0, w, h);
  waveCtx.strokeStyle = "#e4e4e7";
  waveCtx.lineWidth = 1.6;
  waveCtx.beginPath();
  const mid = h / 2;
  const step = w / (waveHistory.length - 1);
  for (let i = 0; i < waveHistory.length; i++) {
    const amp = Math.min(1, waveHistory[i] * 3.5) * (h * 0.42);
    const y = i % 2 === 0 ? mid - amp : mid + amp;
    if (i === 0) waveCtx.moveTo(0, mid);
    else waveCtx.lineTo(i * step, y);
  }
  waveCtx.stroke();
}
drawWaveform();

function updateClock() {
  clockEl.textContent = new Date().toTimeString().slice(0, 8);
}
setInterval(updateClock, 1000);
updateClock();

function addLog(level, message) {
  const div = document.createElement("div");
  div.className = "log-item " + (level || "info");
  const ts = new Date().toTimeString().slice(0, 8);
  div.textContent = `[${ts}] ${message}`;
  logList.prepend(div);
  while (logList.children.length > 60) logList.removeChild(logList.lastChild);
}

function setHudState(state, detail) {
  const st = state || "STANDBY";
  camStage.dataset.state = st;
  stateLabel.textContent = st;
  if (detail) {
    stateDetail.textContent = detail;
  } else if (!camOn && st === "STANDBY") {
    stateDetail.textContent = "Camera off · 0% idle load";
  } else {
    stateDetail.textContent = "";
  }
}

// ---- WebSocket to existing aiohttp backend ----
let ws = null;
function wsUrl() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const host = window.SKYDIVE_HUB_HOST || location.host;
  return `${proto}//${host}/ws/hud`;
}

function send(type, payload = {}) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type, source: "hud", payload }));
  }
}

function sendGestureAction(action, extra = {}) {
  send("gesture_action", { action, target: targetDevice, ...extra });
}

function setPiOnline(online) {
  piOnline = Boolean(online);
  piStatus.classList.toggle("offline", !piOnline);
  piStatus.title = piOnline ? "Raspberry Pi online" : "Raspberry Pi offline";

  // Disable Pi-only tiles & show clear reason whenever Pi is offline
  const piTiles = document.querySelectorAll("[data-pi-only='true']");
  piTiles.forEach((btn) => {
    btn.disabled = !piOnline;
    btn.title = piOnline ? "Send to Raspberry Pi" : "Pi is offline — connect Raspberry Pi first.";
  });
  piOfflineBanner.hidden = piOnline || activePanel !== 1;
  updateTargetUI();
}

function updateTargetUI() {
  targetPcBtn.classList.toggle("active", targetDevice === "pc");
  targetPiBtn.classList.toggle("active", targetDevice === "pi");
  targetChip.textContent = targetDevice.toUpperCase();
  if (targetDevice === "pi" && !piOnline) {
    targetNote.textContent = "Pi offline — reconnect Pi or switch to PC";
    targetNote.classList.add("warn");
  } else if (targetDevice === "pi") {
    targetNote.textContent = "Active target: Raspberry Pi visor";
    targetNote.classList.remove("warn");
  } else {
    targetNote.textContent = "Active target: Windows PC";
    targetNote.classList.remove("warn");
  }
}

function setTarget(dev) {
  targetDevice = dev === "pi" ? "pi" : "pc";
  if (targetDevice === "pi" && !piOnline) {
    addLog("warn", "Pi is offline — Pi tiles disabled until Raspberry Pi connects.");
  }
  updateTargetUI();
}

function switchPanel(idx) {
  activePanel = idx === 1 ? 1 : 0;
  panelCmds.hidden = activePanel !== 0;
  panelPi.hidden = activePanel !== 1;
  tabCmds.classList.toggle("active", activePanel === 0);
  tabPi.classList.toggle("active", activePanel === 1);
  leftPanelTitle.textContent = activePanel === 0 ? "ACTIONS" : "PI VISOR";
  piOfflineBanner.hidden = piOnline || activePanel !== 1;
}

targetPcBtn.addEventListener("click", () => setTarget("pc"));
targetPiBtn.addEventListener("click", () => setTarget("pi"));
tabCmds.addEventListener("click", () => switchPanel(0));
tabPi.addEventListener("click", () => switchPanel(1));

// Action tiles -> strictly whitelisted gesture_action JSON
document.querySelectorAll(".tile").forEach((tile) => {
  tile.addEventListener("click", () => {
    if (tile.disabled) return;
    const action = tile.dataset.action;
    if (!action) return;
    tile.classList.add("grabbed");
    setTimeout(() => tile.classList.remove("grabbed"), 220);
    if (action === "clear_logs") {
      send("clear_logs");
      return;
    }
    sendGestureAction(action);
  });
});

// ---- Rotary Dials (Volume & Brightness: mouse drag + pinch vertical drag) ----
const dialState = {
  volume: { value: 50, el: document.getElementById("dialVolume"), arc: document.getElementById("arcVolume"), label: document.getElementById("valVolume"), lastSentVal: 50, lastSendMs: 0 },
  brightness: { value: 70, el: document.getElementById("dialBrightness"), arc: document.getElementById("arcBrightness"), label: document.getElementById("valBrightness"), lastSentVal: 70, lastSendMs: 0 },
};

function renderDial(name, val) {
  const d = dialState[name];
  if (!d) return;
  const clamped = Math.max(0, Math.min(100, Math.round(val)));
  d.value = clamped;
  d.el.dataset.value = String(clamped);
  d.el.setAttribute("aria-valuenow", String(clamped));
  d.label.textContent = `${clamped}`;
  const arcLen = (clamped / 100) * DIAL_ARC_LEN;
  d.arc.style.strokeDasharray = `${arcLen.toFixed(1)} 239`;
}
renderDial("volume", 50);
renderDial("brightness", 70);

function emitDialValue(name, force = false) {
  const d = dialState[name];
  if (!d) return;
  const now = Date.now();
  if (!force && now - d.lastSendMs < 220) return;
  if (name === "volume") {
    const diff = d.value - d.lastSentVal;
    const steps = Math.max(-5, Math.min(5, Math.round(diff / 4)));
    if (steps === 0) return;
    d.lastSentVal = d.value;
    d.lastSendMs = now;
    sendGestureAction("set_volume", { value: d.value, delta: steps });
  } else if (name === "brightness") {
    if (d.value === d.lastSentVal && !force) return;
    d.lastSentVal = d.value;
    d.lastSendMs = now;
    sendGestureAction("set_brightness", { value: d.value });
  }
}

// Mouse vertical drag support on dials
let mouseDial = null;
let mouseDialStartY = 0;
let mouseDialStartVal = 0;
Object.entries(dialState).forEach(([name, d]) => {
  d.el.addEventListener("pointerdown", (e) => {
    mouseDial = name;
    mouseDialStartY = e.clientY;
    mouseDialStartVal = d.value;
    d.el.classList.add("grabbed");
    d.el.setPointerCapture(e.pointerId);
  });
  d.el.addEventListener("pointermove", (e) => {
    if (mouseDial !== name) return;
    const deltaY = mouseDialStartY - e.clientY;
    renderDial(name, mouseDialStartVal + deltaY * 0.55);
    emitDialValue(name, false);
  });
  const endMouseDial = () => {
    if (mouseDial !== name) return;
    d.el.classList.remove("grabbed");
    emitDialValue(name, true);
    mouseDial = null;
  };
  d.el.addEventListener("pointerup", endMouseDial);
  d.el.addEventListener("pointercancel", endMouseDial);
});

// ---- WebSocket connection ----
function connect() {
  ws = new WebSocket(wsUrl());
  ws.onopen = () => {
    pcStatus.classList.remove("offline");
    pcStatus.title = "PC Hub online";
    addLog("info", "Connected to BUDDY by HackLab.");
  };
  ws.onclose = () => {
    pcStatus.classList.add("offline");
    pcStatus.title = "PC Hub offline";
    setPiOnline(false);
    setTimeout(connect, 2500);
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    const p = msg.payload || {};

    if (msg.type === "telemetry") {
      document.getElementById("cpuVal").textContent = `${p.cpu_percent}%`;
      document.getElementById("cpuBar").style.width = `${p.cpu_percent}%`;
      document.getElementById("ramVal").textContent = `${p.ram_percent}%`;
      document.getElementById("ramBar").style.width = `${p.ram_percent}%`;
      document.getElementById("ramSub").textContent = `${p.ram_used_gb}/${p.ram_total_gb}G`;
      document.getElementById("diskVal").textContent = `C:${p.disk_c_free_gb} G:${p.disk_g_free_gb}G`;
      document.getElementById("netVal").textContent = `${Math.round(Number(p.net_sent_kbps || 0))}/${Math.round(Number(p.net_recv_kbps || 0))}K`;
      document.getElementById("uptimeVal").textContent = `${Math.floor(p.uptime_sec)}s`;
      setPiOnline(p.pi_online);
    } else if (msg.type === "device_status") {
      setPiOnline(p.pi_online);
    } else if (msg.type === "state_change") {
      setHudState(p.state || "STANDBY", p.detail || "");
      if (p.command) document.getElementById("currentCommand").textContent = p.command;
    } else if (msg.type === "audio_level") {
      const rms = Number(p.rms || 0);
      document.getElementById("micRms").textContent = rms.toFixed(3);
      waveHistory.push(rms);
      waveHistory.shift();
      drawWaveform();
    } else if (msg.type === "transcript") {
      document.getElementById("lastTranscript").textContent = p.text || "—";
    } else if (msg.type === "action_result") {
      document.getElementById("agentActivity").textContent = `${p.agent || "agent"}: ${p.message || ""}`;
    } else if (msg.type === "log") {
      addLog(p.level, p.message);
    } else if (msg.type === "clear_logs") {
      logList.innerHTML = "";
    }
  };
}

// ---- Preserved Hands-free Auto-VAD PC Microphone (/api/voice) ----
let pcStream = null;
let audioCtx = null;
let analyser = null;
let mediaRecorder = null;
let recChunks = [];
let pcListening = false;
let isSpeaking = false;
let isUploading = false;
let lastSpeechMs = 0;
let speechStartMs = 0;
let vadTimer = null;
let vadWorker = null;
let peakRms = 0;
let loudFrames = 0;
const VAD_THRESHOLD = 0.012;
const PEAK_MIN_RMS = 0.018;
const MIN_LOUD_FRAMES = 2;
const SILENCE_MS = 620;
const MIN_SPEECH_MS = 260;

function startUtteranceRecorder() {
  if (!pcStream || (mediaRecorder && mediaRecorder.state === "recording")) return;
  recChunks = [];
  peakRms = 0;
  loudFrames = 0;
  try {
    mediaRecorder = new MediaRecorder(pcStream, {
      mimeType: "audio/webm;codecs=opus",
      audioBitsPerSecond: 24000,
    });
  } catch {
    mediaRecorder = new MediaRecorder(pcStream);
  }
  mediaRecorder.ondataavailable = (e) => { if (e.data.size > 0) recChunks.push(e.data); };
  mediaRecorder.onstop = async () => {
    const duration = Date.now() - speechStartMs;
    if (recChunks.length === 0 || duration < MIN_SPEECH_MS || peakRms < PEAK_MIN_RMS || loudFrames < MIN_LOUD_FRAMES) {
      if (duration >= MIN_SPEECH_MS && peakRms >= 0.008) {
        addLog("warn", `Mic too quiet (peak=${peakRms.toFixed(3)}) — speak closer or hold Caps Lock 0.3s.`);
      }
      return;
    }
    const blob = new Blob(recChunks, { type: "audio/webm" });
    isUploading = true;
    setHudState("PROCESSING", "Transcribing...");
    try {
      const fd = new FormData();
      fd.append("audio", blob, "vad.webm");
      const res = await fetch("/api/voice", { method: "POST", body: fd });
      const d = await res.json();
      if (d.transcript) document.getElementById("lastTranscript").textContent = d.transcript;
    } catch (err) {
      addLog("error", "Voice upload failed: " + err);
    } finally {
      isUploading = false;
      if (pcListening) setHudState("LISTENING", "Speak anytime — auto-VAD");
    }
  };
  speechStartMs = Date.now();
  mediaRecorder.start();
}

function pumpPcMicLevel() {
  if (!pcListening || !analyser) return;
  if (audioCtx && audioCtx.state === "suspended") {
    audioCtx.resume().catch(() => {});
  }
  const data = new Uint8Array(analyser.fftSize);
  analyser.getByteTimeDomainData(data);
  let sumSq = 0;
  for (let i = 0; i < data.length; i++) {
    const v = (data[i] - 128) / 128;
    sumSq += v * v;
  }
  const rms = Math.sqrt(sumSq / data.length);
  document.getElementById("micRms").textContent = rms.toFixed(3);
  waveHistory.push(rms);
  waveHistory.shift();
  if (!document.hidden) drawWaveform();

  const now = Date.now();
  if (!isUploading) {
    if (rms >= VAD_THRESHOLD) {
      lastSpeechMs = now;
      if (rms > peakRms) peakRms = rms;
      loudFrames += 1;
      if (!isSpeaking) {
        isSpeaking = true;
        startUtteranceRecorder();
      }
    } else if (isSpeaking && (now - lastSpeechMs) >= SILENCE_MS) {
      isSpeaking = false;
      if (mediaRecorder && mediaRecorder.state === "recording") {
        mediaRecorder.stop();
      }
    }
  }
}

function stopPcMic() {
  pcListening = false;
  isSpeaking = false;
  if (vadWorker) { try { vadWorker.postMessage("stop"); vadWorker.terminate(); } catch {} vadWorker = null; }
  if (vadTimer) { clearInterval(vadTimer); vadTimer = null; }
  if (mediaRecorder && mediaRecorder.state === "recording") {
    mediaRecorder.onstop = null;
    try { mediaRecorder.stop(); } catch {}
  }
  if (pcStream) { pcStream.getTracks().forEach((t) => t.stop()); pcStream = null; }
  if (audioCtx) { audioCtx.close().catch(() => {}); audioCtx = null; }
  analyser = null;
  btnListen.textContent = "Listen";
  btnListen.classList.remove("active-amber");
}

function startBackgroundVadTicker() {
  // Dedicated Web Worker timer resists Chrome background-tab setInterval throttling!
  try {
    const code = "let id=null;onmessage=e=>{if(e.data==='start'){clearInterval(id);id=setInterval(()=>postMessage(1),60);}else{clearInterval(id);id=null;}};";
    const blobUrl = URL.createObjectURL(new Blob([code], { type: "application/javascript" }));
    vadWorker = new Worker(blobUrl);
    URL.revokeObjectURL(blobUrl);
    vadWorker.onmessage = pumpPcMicLevel;
    vadWorker.postMessage("start");
  } catch {
    vadTimer = setInterval(pumpPcMicLevel, 60);
  }
}

document.addEventListener("visibilitychange", () => {
  if (pcListening && audioCtx && audioCtx.state === "suspended") {
    audioCtx.resume().catch(() => {});
  }
});

async function startPcMic() {
  if (pcListening) return;
  try {
    pcStream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const src = audioCtx.createMediaStreamSource(pcStream);
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;
    src.connect(analyser);

    pcListening = true;
    btnListen.textContent = "Listening";
    btnListen.classList.add("active-amber");
    setHudState("LISTENING", "Speak anytime — auto-VAD");
    addLog("info", "Hands-free Auto-VAD mic active (background-safe).");
    startBackgroundVadTicker();
  } catch (err) {
    addLog("error", "PC mic error: " + err.message);
    setHudState("ERROR", "Mic permission denied");
  }
}

btnListen.onclick = () => (pcListening ? stopPcMic() : startPcMic());
document.getElementById("btnStop").onclick = () => {
  stopPcMic();
  send("stop");
};
document.getElementById("btnStatus").onclick = () => send("request_status");
document.getElementById("btnClear")?.addEventListener("click", () => send("clear_logs"));

const cmdInput = document.getElementById("cmdInput");
function submitCmd() {
  const val = cmdInput.value.trim();
  if (!val) return;
  cmdInput.value = "";
  send("command", { text: val });
}
document.getElementById("sendCmdBtn").onclick = submitCmd;
cmdInput.addEventListener("keydown", (e) => { if (e.key === "Enter") submitCmd(); });

// ---- MediaPipe Hand Landmarker (640x480, max 15 FPS, 1 hand, GPU delegate w/ CPU fallback) ----
const fsm = new GestureStateMachine();
let camStream = null;
let camOn = false;
let handLandmarker = null;
let activeDelegate = "GPU";
let rafId = null;
let lastFrameMs = 0;
let lastVideoTime = -1;
let grabbedDial = null;
let grabStartY = 0;
let grabStartVal = 0;
let dwellEl = null;
let dwellStartMs = 0;
let dwellFiredForEl = null;
let lastDwellClickMs = 0;

function resetDwell() {
  dwellEl = null;
  dwellStartMs = 0;
  dwellFiredForEl = null;
}

async function ensureHandLandmarker() {
  if (handLandmarker) return handLandmarker;
  perfBadge.textContent = "LOADING MEDIAPIPE...";
  const vision = await import("https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs");
  const fileset = await vision.FilesetResolver.forVisionTasks(
    "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm"
  );
  try {
    handLandmarker = await vision.HandLandmarker.createFromOptions(fileset, {
      baseOptions: {
        modelAssetPath:
          "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
        delegate: "GPU",
      },
      runningMode: "VIDEO",
      numHands: 1,
      minHandDetectionConfidence: 0.55,
      minHandPresenceConfidence: 0.55,
      minTrackingConfidence: 0.5,
    });
    activeDelegate = "GPU";
  } catch {
    handLandmarker = await vision.HandLandmarker.createFromOptions(fileset, {
      baseOptions: {
        modelAssetPath:
          "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
        delegate: "CPU",
      },
      runningMode: "VIDEO",
      numHands: 1,
    });
    activeDelegate = "CPU";
  }
  addLog("info", `Hand tracker ready (${activeDelegate} delegate, 1 hand, 15 FPS cap).`);
  return handLandmarker;
}

function drawSkeleton(lm, isActive) {
  const w = skelCanvas.width;
  const h = skelCanvas.height;
  skelCtx.clearRect(0, 0, w, h);
  if (!lm) return;
  const stroke = isActive ? "#ffffff" : "#d4d4d8";
  skelCtx.strokeStyle = stroke;
  skelCtx.lineWidth = isActive ? 3 : 2.2;
  skelCtx.beginPath();
  for (const [a, b] of HAND_CONNECTIONS) {
    // Mirror X to match mirrored webcam video
    skelCtx.moveTo((1 - lm[a].x) * w, lm[a].y * h);
    skelCtx.lineTo((1 - lm[b].x) * w, lm[b].y * h);
  }
  skelCtx.stroke();
  skelCtx.fillStyle = isActive ? "#ffffff" : "#a1a1aa";
  for (let i = 0; i < lm.length; i++) {
    const r = i === 4 || i === 8 ? 5 : 3;
    skelCtx.beginPath();
    skelCtx.arc((1 - lm[i].x) * w, lm[i].y * h, r, 0, Math.PI * 2);
    skelCtx.fill();
  }
}

function setGestureBadge(text, amber = false) {
  gestureChip.textContent = text;
  gestureChip.classList.toggle("active-amber", amber);
}

function clearHover() {
  if (lastHoverEl) {
    lastHoverEl.classList.remove("hover-pinch");
    lastHoverEl = null;
  }
}

function handleGestureFrame(lm, nowMs) {
  const ev = fsm.update(lm, nowMs);
  const px = ev.cursor.x * window.innerWidth;
  const py = ev.cursor.y * window.innerHeight;
  pinchCursor.style.left = `${px}px`;
  pinchCursor.style.top = `${py}px`;
  pinchCursor.classList.add("visible");
  pinchCursor.classList.toggle("pinched", ev.isPinched || Boolean(grabbedDial));
  camStage.classList.toggle("active-grab", ev.isPinched || Boolean(grabbedDial));

  // Hit test element under pointer (index tip normally, midpoint while pinched)
  const el = document.elementFromPoint(px, py);
  const interactive = el ? el.closest(".tile, .dial, .btn, .target-btn, .panel-tab, .cam-toggle") : null;
  if (interactive !== lastHoverEl) {
    clearHover();
    if (interactive && !interactive.disabled) {
      interactive.classList.add("hover-pinch");
      lastHoverEl = interactive;
    }
  }

  // Clickable dwell targets (exclude dials so dials remain Pinch + Drag)
  const dwellTarget = el ? el.closest(".tile, .btn, .target-btn, .panel-tab, .cam-toggle") : null;
  let dwellProgress = 0;
  if (ev.canDwell && dwellTarget && !dwellTarget.disabled && !grabbedDial) {
    if (dwellTarget !== dwellEl) {
      dwellEl = dwellTarget;
      dwellStartMs = nowMs;
      dwellFiredForEl = null;
    }
    if (dwellFiredForEl !== dwellTarget) {
      dwellProgress = Math.min(1, (nowMs - dwellStartMs) / DWELL_CLICK_MS);
      if (dwellProgress >= 1 && nowMs - lastDwellClickMs >= COOLDOWN_MS) {
        dwellFiredForEl = dwellTarget;
        lastDwellClickMs = nowMs;
        cursorProgress.style.strokeDasharray = `0 ${CURSOR_RING_LEN}`;
        drawSkeleton(lm, true);
        setGestureBadge("CLICK", true);
        dwellTarget.click();
        return;
      }
    }
  } else {
    resetDwell();
  }

  const ringProgress = Math.max(ev.holdProgress, dwellProgress);
  const ringDash = ringProgress > 0 ? ringProgress * CURSOR_RING_LEN : 0;
  cursorProgress.style.strokeDasharray = `${ringDash.toFixed(1)} ${CURSOR_RING_LEN}`;

  drawSkeleton(lm, ev.isPinched || Boolean(grabbedDial) || ringProgress > 0);

  // Pinch + vertical drag on Volume / Brightness dial (plus click fallback)
  if (ev.pinchStart) {
    resetDwell();
    const dialEl = el ? el.closest(".dial") : null;
    if (dialEl) {
      grabbedDial = dialEl.dataset.dial;
      grabStartY = py;
      grabStartVal = dialState[grabbedDial].value;
      dialEl.classList.add("grabbed");
      setGestureBadge(`DRAG ${grabbedDial.toUpperCase()}`, true);
      return;
    }
    if (interactive && !interactive.disabled) {
      setGestureBadge("CLICK", true);
      interactive.click();
    } else {
      setGestureBadge(`PINCH ${ev.ratio.toFixed(2)}`, true);
    }
    return;
  }

  if (grabbedDial && ev.isPinched) {
    const deltaY = grabStartY - py;
    renderDial(grabbedDial, grabStartVal + deltaY * 0.45);
    emitDialValue(grabbedDial, false);
    setGestureBadge(`${grabbedDial.toUpperCase()} ${dialState[grabbedDial].value}%`, true);
    return;
  }

  if (ev.pinchEnd && grabbedDial) {
    dialState[grabbedDial].el.classList.remove("grabbed");
    emitDialValue(grabbedDial, true);
    grabbedDial = null;
  }

  // Gesture triggers
  if (ev.trigger === "open_palm") {
    resetDwell();
    setGestureBadge("PALM · LISTEN", true);
    if (targetDevice === "pi") {
      sendGestureAction("start_listening");
    } else {
      startPcMic();
      sendGestureAction("start_listening");
    }
    return;
  }
  if (ev.trigger === "fist") {
    resetDwell();
    setGestureBadge("FIST · STOP", true);
    stopPcMic();
    sendGestureAction("stop");
    return;
  }
  if (ev.trigger === "thumbs_up") {
    resetDwell();
    setGestureBadge("PLAY / PAUSE", true);
    sendGestureAction("play_pause");
    return;
  }
  if (ev.trigger === "swipe_left" || ev.trigger === "swipe_right") {
    resetDwell();
    switchPanel(activePanel === 0 ? 1 : 0);
    setGestureBadge(activePanel === 0 ? "PANEL · PC" : "PANEL · PI", true);
    return;
  }

  if (dwellProgress > 0) {
    setGestureBadge(`HOVER ${Math.round(dwellProgress * 100)}%`, true);
  } else if (ev.holdType) {
    setGestureBadge(`${ev.poseName} ${Math.round(ev.holdProgress * 100)}%`, true);
  } else {
    setGestureBadge(ev.poseName, ev.isPinched);
  }
}

let fpsCounter = 0;
let fpsWindowStart = performance.now();

function trackLoop(nowMs) {
  if (!camOn) return;
  rafId = requestAnimationFrame(trackLoop);
  if (nowMs - lastFrameMs < MAX_FPS_MS) return; // Strict 15 FPS cap
  lastFrameMs = nowMs;

  if (webcamEl.readyState < 2 || webcamEl.currentTime === lastVideoTime || !handLandmarker) return;
  lastVideoTime = webcamEl.currentTime;

  const results = handLandmarker.detectForVideo(webcamEl, nowMs);
  fpsCounter += 1;
  if (nowMs - fpsWindowStart >= 1000) {
    perfBadge.textContent = `${fpsCounter} FPS · ${activeDelegate}`;
    fpsCounter = 0;
    fpsWindowStart = nowMs;
  }

  if (results && results.landmarks && results.landmarks.length > 0) {
    handleGestureFrame(results.landmarks[0], nowMs);
  } else {
    skelCtx.clearRect(0, 0, skelCanvas.width, skelCanvas.height);
    pinchCursor.classList.remove("visible", "pinched");
    camStage.classList.remove("active-grab");
    cursorProgress.style.strokeDasharray = `0 ${CURSOR_RING_LEN}`;
    clearHover();
    resetDwell();
    if (grabbedDial) {
      dialState[grabbedDial].el.classList.remove("grabbed");
      grabbedDial = null;
    }
    setGestureBadge("NO HAND", false);
  }
}

function stopCamera() {
  camOn = false;
  if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
  if (camStream) { camStream.getTracks().forEach((t) => t.stop()); camStream = null; }
  webcamEl.srcObject = null;
  webcamEl.classList.remove("live");
  camStandby.classList.remove("hidden");
  skelCtx.clearRect(0, 0, skelCanvas.width, skelCanvas.height);
  pinchCursor.classList.remove("visible", "pinched");
  camStage.classList.remove("active-grab");
  btnCamToggle.classList.remove("active");
  btnCamToggle.setAttribute("aria-pressed", "false");
  camToggleLabel.textContent = "CAMERA OFF";
  perfBadge.textContent = "15 FPS CAP";
  setGestureBadge("IDLE", false);
  fsm.reset();
  clearHover();
  resetDwell();
  if (grabbedDial) {
    dialState[grabbedDial].el.classList.remove("grabbed");
    grabbedDial = null;
  }
  cursorProgress.style.strokeDasharray = `0 ${CURSOR_RING_LEN}`;
}

async function acquireCameraStream() {
  const attempts = [
    { video: { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15, max: 15 }, facingMode: "user" }, audio: false },
    { video: { width: { ideal: 640 }, height: { ideal: 480 } }, audio: false },
    { video: true, audio: false },
  ];
  let lastErr = null;
  for (let i = 0; i < attempts.length; i++) {
    try {
      return await navigator.mediaDevices.getUserMedia(attempts[i]);
    } catch (err) {
      lastErr = err;
      const msg = String(err?.message || err);
      const retryable = err?.name === "NotReadableError" || err?.name === "AbortError" || err?.name === "OverconstrainedError" || /could not start video source/i.test(msg);
      if (!retryable || i === attempts.length - 1) break;
      perfBadge.textContent = "RETRYING CAM...";
      await new Promise((r) => setTimeout(r, 450));
    }
  }
  throw lastErr;
}

async function startCamera() {
  try {
    camStream = await acquireCameraStream();
    webcamEl.srcObject = camStream;
    await webcamEl.play();
    webcamEl.classList.add("live");
    camStandby.classList.add("hidden");
    btnCamToggle.classList.add("active");
    btnCamToggle.setAttribute("aria-pressed", "true");
    camToggleLabel.textContent = "CAMERA ON";
    camOn = true;
    await ensureHandLandmarker();
    lastFrameMs = 0;
    fpsCounter = 0;
    fpsWindowStart = performance.now();
    rafId = requestAnimationFrame(trackLoop);
  } catch (err) {
    stopCamera();
    const rawMsg = err?.message || String(err);
    const busy = err?.name === "NotReadableError" || /could not start video source/i.test(rawMsg);
    addLog("error", busy ? "Camera busy — close any other tab/app using webcam, wait 3s, and retry." : "Camera/MediaPipe error: " + rawMsg);
    perfBadge.textContent = busy ? "CAM BUSY" : "CAM ERROR";
  }
}

btnCamToggle.addEventListener("click", () => (camOn ? stopCamera() : startCamera()));
window.addEventListener("pagehide", () => { stopCamera(); stopPcMic(); });
window.addEventListener("beforeunload", () => { stopCamera(); stopPcMic(); });

// ---- Connect Your Phone Modal (Unique Device Code + PIN for worldwide access!) ----
const btnPhonePair = document.getElementById("btnPhonePair");
const pairModal = document.getElementById("pairModal");
const pairClose = document.getElementById("pairClose");
const pairCode = document.getElementById("pairCode");
const pairPin = document.getElementById("pairPin");
const pairStatus = document.getElementById("pairStatus");
const pairCopyBtn = document.getElementById("pairCopyBtn");
const pairResetBtn = document.getElementById("pairResetBtn");
let lastPairInfo = null;

function renderPairInfo(d) {
  lastPairInfo = d;
  pairCode.textContent = d.device_code || "BDY-····-····";
  pairPin.textContent = d.pin || "······";
  if (d.relay_connected) {
    pairStatus.textContent = d.phones_connected > 0
      ? `Cloud relay connected · ${d.phones_connected} phone(s) live!`
      : "Cloud relay connected · Ready worldwide";
  } else {
    pairStatus.textContent = d.last_error ? `Reconnecting… (${d.last_error})` : "Connecting to cloud relay…";
  }
}

async function openPairModal() {
  pairModal.hidden = false;
  pairStatus.textContent = "Checking cloud relay…";
  try {
    const r = await fetch("/api/phone_pair");
    if (!r.ok) {
      pairStatus.textContent = "Open this panel directly on your PC.";
      return;
    }
    renderPairInfo(await r.json());
  } catch {
    pairStatus.textContent = "Could not load pairing details.";
  }
}
btnPhonePair?.addEventListener("click", openPairModal);
pairClose?.addEventListener("click", () => { pairModal.hidden = true; });
pairModal?.addEventListener("click", (e) => { if (e.target === pairModal) pairModal.hidden = true; });
pairCopyBtn?.addEventListener("click", async () => {
  if (!lastPairInfo) return;
  const txt = `BUDDY Phone: ${lastPairInfo.phone_url}\nDevice Code: ${lastPairInfo.device_code}\nPIN: ${lastPairInfo.pin}`;
  try {
    await navigator.clipboard.writeText(txt);
    pairCopyBtn.textContent = "Copied!";
    setTimeout(() => { pairCopyBtn.textContent = "Copy Details"; }, 1400);
  } catch {}
});
pairResetBtn?.addEventListener("click", async () => {
  if (!confirm("Generate a new 6-digit PIN and disconnect currently paired phones?")) return;
  const r = await fetch("/api/phone_pair/reset", { method: "POST" });
  if (r.ok) renderPairInfo(await r.json());
});

// Safe test handle for verification
window.BUDDY_UI = {
  setPiOnline,
  setTarget,
  switchPanel,
  renderDial,
  getState: () => ({ targetDevice, piOnline, activePanel, camOn, volume: dialState.volume.value, brightness: dialState.brightness.value }),
};

setPiOnline(false);
switchPanel(0);
connect();
