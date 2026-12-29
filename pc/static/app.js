import { GestureStateMachine, DWELL_CLICK_MS, COOLDOWN_MS } from "/static/gesture_math.js?v=4";
import { AirStringsEngine, MAX_STRINGS } from "/static/air_strings.js?v=2";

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
const stringsCanvas = document.getElementById("stringsCanvas");
const stringsCtx = stringsCanvas ? stringsCanvas.getContext("2d") : null;
const airStringsBar = document.getElementById("airStringsBar");
const tileAirStrings = document.getElementById("tileAirStrings");
const airStringsLbl = document.getElementById("airStringsLbl");
const asCount = document.getElementById("asCount");
const asRecBtn = document.getElementById("asRecBtn");
const asStopLoopBtn = document.getElementById("asStopLoopBtn");
const asClearBtn = document.getElementById("asClearBtn");
const asExitBtn = document.getElementById("asExitBtn");
const airStrings = new AirStringsEngine();
let airStringsMode = false;
let stringsAnimRaf = null;
const camStandby = document.getElementById("camStandby");
const btnCamToggle = document.getElementById("btnCamToggle");
const camToggleLabel = document.getElementById("camToggleLabel");
const btnFullTrack = document.getElementById("btnFullTrack");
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
    if (action === "airkeys_toggle") {
      // Auto-release HUD webcam & leave Air Strings before launching AirKeys
      if (airStringsMode) setAirStringsMode(false);
      stopCamera();
      sendGestureAction("airkeys_toggle");
      return;
    }
    if (action === "air_strings_toggle") {
      setAirStringsMode(!airStringsMode);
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
      pushTelemetrySpark(Number(p.cpu_percent || 0), Number(p.ram_percent || 0));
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
      if (p.agent === "airkeys") {
        const akTile = document.getElementById("tileAirKeys");
        const akLbl = document.getElementById("airKeysLbl");
        const running = Boolean(p.airkeys_running);
        if (akTile) akTile.classList.toggle("airkeys-active", running);
        if (akLbl) akLbl.textContent = running ? "AirKeys ON" : "AirKeys";
      }
    } else if (msg.type === "tts_state") {
      if (p.speaking) {
        ttsMutedUntil = Number.POSITIVE_INFINITY;
        // Abort any partial recording so BUDDY's own speaker output is never sent back!
        isSpeaking = false;
        if (mediaRecorder && mediaRecorder.state === "recording") {
          mediaRecorder.onstop = null;
          try { mediaRecorder.stop(); } catch {}
        }
        recChunks = [];
      } else {
        ttsMutedUntil = Date.now() + Number(p.cooldown_ms || 1500);
      }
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
let ttsMutedUntil = 0;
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
  if (now < ttsMutedUntil) {
    // Hard echo-gate while BUDDY speaks aloud (+ 1.5s speaker tail cooldown)
    isSpeaking = false;
    return;
  }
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

// ---- MediaPipe Full Biometric Suite: 2 Hands + Face Mesh (478 pts) + Upper-Body Pose (33 pts) ----
const POSE_CONNECTIONS = [
  [11, 12], [11, 13], [13, 15], [12, 14], [14, 16], // Shoulders + both arms
  [11, 23], [12, 24], [23, 24], // Torso box
];
const fsm = new GestureStateMachine();
let camStream = null;
let camOn = false;
let fullTrackEnabled = true;
let visionMod = null;
let visionFileset = null;
let handLandmarker = null;
let faceLandmarker = null;
let poseLandmarker = null;
let loadingExtras = false;
let cachedFace = null;
let cachedFaceTag = "";
let cachedPose = null;
let trackTick = 0;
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

if (btnFullTrack) {
  btnFullTrack.addEventListener("click", () => {
    fullTrackEnabled = !fullTrackEnabled;
    btnFullTrack.classList.toggle("active", fullTrackEnabled);
    btnFullTrack.setAttribute("aria-pressed", fullTrackEnabled ? "true" : "false");
    btnFullTrack.textContent = fullTrackEnabled ? "FULL TRACK" : "2H ONLY";
    if (!fullTrackEnabled) {
      cachedFace = null;
      cachedPose = null;
      cachedFaceTag = "";
    } else if (camOn) {
      ensureExtraTrackers();
    }
    addLog("info", fullTrackEnabled ? "Biometric tracking: 2 Hands + Face + Body Pose." : "Switched to 2 Hands only (max FPS).");
  });
}

async function ensureExtraTrackers() {
  if (loadingExtras || !visionMod || !visionFileset) return;
  if (faceLandmarker && poseLandmarker) return;
  loadingExtras = true;
  try {
    if (!faceLandmarker && visionMod.FaceLandmarker) {
      try {
        faceLandmarker = await visionMod.FaceLandmarker.createFromOptions(visionFileset, {
          baseOptions: {
            modelAssetPath:
              "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
            delegate: "GPU",
          },
          runningMode: "VIDEO",
          numFaces: 1,
          outputFaceBlendshapes: true,
        });
      } catch {
        faceLandmarker = await visionMod.FaceLandmarker.createFromOptions(visionFileset, {
          baseOptions: {
            modelAssetPath:
              "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
            delegate: "CPU",
          },
          runningMode: "VIDEO",
          numFaces: 1,
          outputFaceBlendshapes: true,
        });
      }
      addLog("info", "Face Mesh tracker ready (478 landmarks + expressions).");
    }
    if (!poseLandmarker && visionMod.PoseLandmarker) {
      try {
        poseLandmarker = await visionMod.PoseLandmarker.createFromOptions(visionFileset, {
          baseOptions: {
            modelAssetPath:
              "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
            delegate: "GPU",
          },
          runningMode: "VIDEO",
          numPoses: 1,
        });
      } catch {
        poseLandmarker = await visionMod.PoseLandmarker.createFromOptions(visionFileset, {
          baseOptions: {
            modelAssetPath:
              "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
            delegate: "CPU",
          },
          runningMode: "VIDEO",
          numPoses: 1,
        });
      }
      addLog("info", "Full-body Pose tracker ready (33 landmarks).");
    }
  } catch (err) {
    addLog("warn", "Optional Face/Pose model skipped: " + (err?.message || err));
  } finally {
    loadingExtras = false;
  }
}

async function ensureHandLandmarker() {
  if (handLandmarker) {
    if (fullTrackEnabled) ensureExtraTrackers();
    return handLandmarker;
  }
  perfBadge.textContent = "LOADING TRACKERS...";
  visionMod = await import("https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs");
  visionFileset = await visionMod.FilesetResolver.forVisionTasks(
    "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm"
  );
  try {
    handLandmarker = await visionMod.HandLandmarker.createFromOptions(visionFileset, {
      baseOptions: {
        modelAssetPath:
          "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
        delegate: "GPU",
      },
      runningMode: "VIDEO",
      numHands: 2,
      minHandDetectionConfidence: 0.5,
      minHandPresenceConfidence: 0.5,
      minTrackingConfidence: 0.5,
    });
    activeDelegate = "GPU";
  } catch {
    handLandmarker = await visionMod.HandLandmarker.createFromOptions(visionFileset, {
      baseOptions: {
        modelAssetPath:
          "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
        delegate: "CPU",
      },
      runningMode: "VIDEO",
      numHands: 2,
    });
    activeDelegate = "CPU";
  }
  addLog("info", `Hand tracker ready (${activeDelegate}, 2 hands). Loading Face + Body Pose...`);
  if (fullTrackEnabled) ensureExtraTrackers();
  return handLandmarker;
}

function drawBiometricConnections(lm, conns, w, h, stroke, lineWidth) {
  if (!conns || !lm) return;
  skelCtx.strokeStyle = stroke;
  skelCtx.lineWidth = lineWidth;
  skelCtx.beginPath();
  for (const c of conns) {
    const a = c.start !== undefined ? c.start : c[0];
    const b = c.end !== undefined ? c.end : c[1];
    if (!lm[a] || !lm[b]) continue;
    skelCtx.moveTo((1 - lm[a].x) * w, lm[a].y * h);
    skelCtx.lineTo((1 - lm[b].x) * w, lm[b].y * h);
  }
  skelCtx.stroke();
}

function drawBiometricOverlay(allHands, isActive) {
  const w = skelCanvas.width;
  const h = skelCanvas.height;
  skelCtx.clearRect(0, 0, w, h);

  // 1) Body Pose Skeleton (subtle tactical titanium wireframe connecting shoulders/arms/torso)
  if (cachedPose && cachedPose.length >= 25) {
    skelCtx.strokeStyle = "rgba(228,228,231,0.42)";
    skelCtx.lineWidth = 2.0;
    skelCtx.beginPath();
    for (const [a, b] of POSE_CONNECTIONS) {
      const pa = cachedPose[a];
      const pb = cachedPose[b];
      if (!pa || !pb || (pa.visibility !== undefined && pa.visibility < 0.35)) continue;
      skelCtx.moveTo((1 - pa.x) * w, pa.y * h);
      skelCtx.lineTo((1 - pb.x) * w, pb.y * h);
    }
    skelCtx.stroke();
    skelCtx.fillStyle = "rgba(255,255,255,0.58)";
    for (const i of [11, 12, 13, 14, 15, 16, 23, 24]) {
      const p = cachedPose[i];
      if (!p || (p.visibility !== undefined && p.visibility < 0.35)) continue;
      skelCtx.beginPath();
      skelCtx.arc((1 - p.x) * w, p.y * h, 4, 0, Math.PI * 2);
      skelCtx.fill();
    }
  }

  // 2) Face Mesh Biometric Scan (oval, brows, eyes, irises, lips + corner lock bracket)
  if (cachedFace && cachedFace.length >= 468 && visionMod && visionMod.FaceLandmarker) {
    const FL = visionMod.FaceLandmarker;
    drawBiometricConnections(cachedFace, FL.FACE_LANDMARKS_FACE_OVAL, w, h, "rgba(255,255,255,0.45)", 1.2);
    drawBiometricConnections(cachedFace, FL.FACE_LANDMARKS_LEFT_EYEBROW, w, h, "rgba(255,255,255,0.68)", 1.2);
    drawBiometricConnections(cachedFace, FL.FACE_LANDMARKS_RIGHT_EYEBROW, w, h, "rgba(255,255,255,0.68)", 1.2);
    drawBiometricConnections(cachedFace, FL.FACE_LANDMARKS_LEFT_EYE, w, h, "rgba(255,255,255,0.85)", 1.2);
    drawBiometricConnections(cachedFace, FL.FACE_LANDMARKS_RIGHT_EYE, w, h, "rgba(255,255,255,0.85)", 1.2);
    drawBiometricConnections(cachedFace, FL.FACE_LANDMARKS_LIPS, w, h, "rgba(244,244,245,0.72)", 1.1);
    drawBiometricConnections(cachedFace, FL.FACE_LANDMARKS_LEFT_IRIS, w, h, "#ffffff", 1.1);
    drawBiometricConnections(cachedFace, FL.FACE_LANDMARKS_RIGHT_IRIS, w, h, "#ffffff", 1.1);

    // Subtle Stark corner lock box around the face
    let minX = 1, maxX = 0, minY = 1, maxY = 0;
    for (let i = 0; i < 468; i += 4) {
      const mx = 1 - cachedFace[i].x;
      const my = cachedFace[i].y;
      if (mx < minX) minX = mx;
      if (mx > maxX) maxX = mx;
      if (my < minY) minY = my;
      if (my > maxY) maxY = my;
    }
    const bx1 = minX * w - 10, by1 = minY * h - 10;
    const bx2 = maxX * w + 10, by2 = maxY * h + 10;
    const bl = 14;
    skelCtx.strokeStyle = "rgba(255,255,255,0.55)";
    skelCtx.lineWidth = 1.4;
    skelCtx.beginPath();
    skelCtx.moveTo(bx1, by1 + bl); skelCtx.lineTo(bx1, by1); skelCtx.lineTo(bx1 + bl, by1);
    skelCtx.moveTo(bx2 - bl, by1); skelCtx.lineTo(bx2, by1); skelCtx.lineTo(bx2, by1 + bl);
    skelCtx.moveTo(bx1, by2 - bl); skelCtx.lineTo(bx1, by2); skelCtx.lineTo(bx1 + bl, by2);
    skelCtx.moveTo(bx2 - bl, by2); skelCtx.lineTo(bx2, by2); skelCtx.lineTo(bx2, by2 - bl);
    skelCtx.stroke();

    skelCtx.font = "600 10px 'Chakra Petch', sans-serif";
    skelCtx.fillStyle = "rgba(255,255,255,0.88)";
    skelCtx.fillText(cachedFaceTag || "FACE LOCK", bx1 + 2, Math.max(14, by1 - 5));
  }

  // 3) Both Hands Skeletons (glowing crisp white/silver bones + fingertip reticles)
  if (!allHands || allHands.length === 0) return;
  for (let hIdx = 0; hIdx < allHands.length; hIdx++) {
    const lm = allHands[hIdx];
    const stroke = isActive ? "#ffffff" : (hIdx === 0 ? "#f4f4f5" : "#d4d4d8");
    skelCtx.strokeStyle = stroke;
    skelCtx.lineWidth = isActive ? 2.8 : 2.1;
    skelCtx.beginPath();
    for (const [a, b] of HAND_CONNECTIONS) {
      skelCtx.moveTo((1 - lm[a].x) * w, lm[a].y * h);
      skelCtx.lineTo((1 - lm[b].x) * w, lm[b].y * h);
    }
    skelCtx.stroke();
    skelCtx.fillStyle = isActive ? "#ffffff" : "#e4e4e7";
    for (let i = 0; i < lm.length; i++) {
      const r = i === 4 || i === 8 || i === 12 || i === 16 || i === 20 ? 4.5 : 2.4;
      skelCtx.beginPath();
      skelCtx.arc((1 - lm[i].x) * w, lm[i].y * h, r, 0, Math.PI * 2);
      skelCtx.fill();
    }
  }
}

function drawSkeleton(lm, isActive) {
  drawBiometricOverlay(lm ? [lm] : [], isActive);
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

function updateAirStringsUi() {
  if (asCount) asCount.textContent = `${airStrings.strings.length} / ${MAX_STRINGS}`;
  if (asRecBtn) {
    asRecBtn.textContent = airStrings.recording ? "Stop & Play" : (airStrings.playingLoop ? "Re-Record" : "Rec Loop");
    asRecBtn.classList.toggle("active", airStrings.recording || airStrings.playingLoop);
  }
}

function stringsAnimLoop(nowMs) {
  if (!airStringsMode) {
    stringsAnimRaf = null;
    return;
  }
  stringsAnimRaf = requestAnimationFrame(stringsAnimLoop);
  airStrings.tick(nowMs);
  if (stringsCtx && stringsCanvas) {
    airStrings.render(stringsCtx, stringsCanvas.width, stringsCanvas.height, nowMs);
  }
  updateAirStringsUi();
}

function setAirStringsMode(on) {
  airStringsMode = Boolean(on);
  if (tileAirStrings) tileAirStrings.classList.toggle("airkeys-active", airStringsMode);
  if (airStringsLbl) airStringsLbl.textContent = airStringsMode ? "Strings ON" : "Air Strings";
  if (airStringsBar) airStringsBar.hidden = !airStringsMode;
  if (airStringsMode) {
    airStrings.ensureAudio();
    airStrings.resetTracking();
    clearHover();
    resetDwell();
    pinchCursor.classList.remove("visible", "pinched");
    if (!camOn) startCamera();
    if (!stringsAnimRaf) stringsAnimRaf = requestAnimationFrame(stringsAnimLoop);
    setGestureBadge("AIR STRINGS", true);
    addLog("info", "Air Strings ON — pinch & drag to draw (max 8), swipe to pluck. Other gestures paused.");
  } else {
    airStrings.stopLoop();
    airStrings.resetTracking();
    if (stringsAnimRaf) { cancelAnimationFrame(stringsAnimRaf); stringsAnimRaf = null; }
    if (stringsCtx && stringsCanvas) stringsCtx.clearRect(0, 0, stringsCanvas.width, stringsCanvas.height);
    setGestureBadge("IDLE", false);
  }
  updateAirStringsUi();
}

asRecBtn?.addEventListener("click", () => {
  airStrings.toggleLoopRecord(performance.now());
  updateAirStringsUi();
});
asStopLoopBtn?.addEventListener("click", () => {
  airStrings.stopLoop();
  updateAirStringsUi();
});
asClearBtn?.addEventListener("click", () => {
  airStrings.clearAll();
  updateAirStringsUi();
});
asExitBtn?.addEventListener("click", () => setAirStringsMode(false));

function handleGestureFrame(allHands, nowMs) {
  // While Air Strings mode is ON, BOTH hands draw & strum; ALL other gesture actions are disabled!
  if (airStringsMode) {
    pinchCursor.classList.remove("visible", "pinched");
    clearHover();
    resetDwell();
    const info = airStrings.updateHands(allHands, nowMs);
    drawBiometricOverlay(allHands, info.drawing);
    setGestureBadge(info.drawing ? "DRAW STRING" : `STRINGS ${info.count}/${MAX_STRINGS}`, info.drawing);
    updateAirStringsUi();
    return;
  }
  const lm = allHands[0];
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
        drawBiometricOverlay(allHands, true);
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

  drawBiometricOverlay(allHands, ev.isPinched || Boolean(grabbedDial) || ringProgress > 0);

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

  trackTick += 1;
  const results = handLandmarker.detectForVideo(webcamEl, nowMs);
  const allHands = (results && results.landmarks) ? results.landmarks : [];

  // Staggered Face Mesh (every 2nd frame) & Body Pose (every 3rd frame) keeps GPU smooth!
  if (fullTrackEnabled) {
    if (faceLandmarker && (trackTick % 2 === 0)) {
      const fRes = faceLandmarker.detectForVideo(webcamEl, nowMs);
      cachedFace = (fRes && fRes.faceLandmarks && fRes.faceLandmarks.length > 0) ? fRes.faceLandmarks[0] : null;
      cachedFaceTag = "FACE LOCK";
      if (cachedFace && fRes.faceBlendshapes && fRes.faceBlendshapes.length > 0) {
        const cats = fRes.faceBlendshapes[0].categories || [];
        const score = (n) => (cats.find((c) => c.categoryName === n)?.score || 0);
        if ((score("mouthSmileLeft") + score("mouthSmileRight")) * 0.5 > 0.42) cachedFaceTag = "FACE · SMILE";
        else if (score("jawOpen") > 0.45) cachedFaceTag = "FACE · OPEN";
        else if (score("eyeBlinkLeft") > 0.5 && score("eyeBlinkRight") > 0.5) cachedFaceTag = "FACE · BLINK";
      }
    }
    if (poseLandmarker && (trackTick % 3 === 0)) {
      const pRes = poseLandmarker.detectForVideo(webcamEl, nowMs);
      cachedPose = (pRes && pRes.landmarks && pRes.landmarks.length > 0) ? pRes.landmarks[0] : null;
    }
  }

  fpsCounter += 1;
  if (nowMs - fpsWindowStart >= 1000) {
    const tags = [`${allHands.length}H`];
    if (cachedFace) tags.push("F");
    if (cachedPose) tags.push("B");
    perfBadge.textContent = `${fpsCounter} FPS · ${activeDelegate} · ${tags.join("+")}`;
    fpsCounter = 0;
    fpsWindowStart = nowMs;
  }

  if (allHands.length > 0) {
    handleGestureFrame(allHands, nowMs);
  } else {
    drawBiometricOverlay([], false);
    pinchCursor.classList.remove("visible", "pinched");
    camStage.classList.remove("active-grab");
    cursorProgress.style.strokeDasharray = `0 ${CURSOR_RING_LEN}`;
    clearHover();
    resetDwell();
    if (grabbedDial) {
      dialState[grabbedDial].el.classList.remove("grabbed");
      grabbedDial = null;
    }
    const bioStatus = cachedFace && cachedPose ? "FACE + BODY" : (cachedFace ? "FACE LOCK" : (cachedPose ? "BODY LOCK" : "NO HAND"));
    setGestureBadge(airStringsMode ? `STRINGS ${airStrings.strings.length}/${MAX_STRINGS}` : bioStatus, airStringsMode);
    if (airStringsMode) airStrings.resetTracking();
  }
}

function stopCamera() {
  camOn = false;
  if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
  if (camStream) { camStream.getTracks().forEach((t) => t.stop()); camStream = null; }
  webcamEl.srcObject = null;
  webcamEl.classList.remove("live");
  camStandby.classList.remove("hidden");
  cachedFace = null;
  cachedPose = null;
  cachedFaceTag = "";
  trackTick = 0;
  lastVideoTime = -1;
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
  setAirStringsMode,
  airStrings,
  getState: () => ({ targetDevice, piOnline, activePanel, camOn, airStringsMode, volume: dialState.volume.value, brightness: dialState.brightness.value }),
};

// ---- Full-Screen BUDDY Tactical Environment + Live Oscilloscope (<= 24 FPS, pauses when hidden/cam on) ----
const ambientCanvas = document.getElementById("ambientCanvas");
const ambientCtx = ambientCanvas ? ambientCanvas.getContext("2d") : null;
const starkCanvas = document.getElementById("starkCanvas");
const starkCtx = starkCanvas ? starkCanvas.getContext("2d") : null;
const sysSpark = document.getElementById("sysSpark");
const sparkCtx = sysSpark ? sysSpark.getContext("2d") : null;
const bladeCpu = document.getElementById("bladeCpu");
const bladeCpuVal = document.getElementById("bladeCpuVal");
const bladeRam = document.getElementById("bladeRam");
const bladeRamVal = document.getElementById("bladeRamVal");
const dockEnergyBar = document.getElementById("dockEnergyBar");
const reactorReticle = document.getElementById("reactorReticle");
const reactorCore = document.getElementById("reactorCore");
const vtCoords = document.getElementById("vtCoords");
const vtLink = document.getElementById("vtLink");
const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const cpuHistory = new Array(36).fill(0);
const ramHistory = new Array(36).fill(0);
const pulseRings = [];
let pointerNormX = 0.5;
let pointerNormY = 0.5;

function spawnPulseRing(strength = 1) {
  if (reducedMotion || pulseRings.length > 4) return;
  pulseRings.push({ r: 40, alpha: 0.28 * Math.min(1.5, strength), speed: 6.5 + strength * 2 });
}

function pushTelemetrySpark(cpu, ram) {
  const c = Math.max(0, Math.min(100, cpu));
  const r = Math.max(0, Math.min(100, ram));
  cpuHistory.push(c);
  cpuHistory.shift();
  ramHistory.push(r);
  ramHistory.shift();
  if (bladeCpu) bladeCpu.style.height = `${c}%`;
  if (bladeCpuVal) bladeCpuVal.textContent = String(Math.round(c)).padStart(2, "0");
  if (bladeRam) bladeRam.style.height = `${r}%`;
  if (bladeRamVal) bladeRamVal.textContent = String(Math.round(r)).padStart(2, "0");
  drawSpark();
}

function drawSpark() {
  if (!sparkCtx || !sysSpark) return;
  const w = sysSpark.width;
  const h = sysSpark.height;
  sparkCtx.clearRect(0, 0, w, h);

  // Faint horizontal guide lines
  sparkCtx.strokeStyle = "rgba(255,255,255,0.06)";
  sparkCtx.lineWidth = 1;
  for (let g = 1; g < 3; g++) {
    const gy = (h / 3) * g;
    sparkCtx.beginPath();
    sparkCtx.moveTo(0, gy);
    sparkCtx.lineTo(w, gy);
    sparkCtx.stroke();
  }

  const step = w / (cpuHistory.length - 1);

  // RAM dashed trace
  sparkCtx.save();
  sparkCtx.setLineDash([3, 3]);
  sparkCtx.strokeStyle = "rgba(180,180,192,0.52)";
  sparkCtx.lineWidth = 1.2;
  sparkCtx.beginPath();
  ramHistory.forEach((v, i) => {
    const y = h - 3 - (v / 100) * (h - 6);
    if (i === 0) sparkCtx.moveTo(0, y);
    else sparkCtx.lineTo(i * step, y);
  });
  sparkCtx.stroke();
  sparkCtx.restore();

  // CPU solid glowing trace + subtle fill
  const grad = sparkCtx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, "rgba(255,255,255,0.22)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  sparkCtx.beginPath();
  cpuHistory.forEach((v, i) => {
    const y = h - 3 - (v / 100) * (h - 6);
    if (i === 0) sparkCtx.moveTo(0, y);
    else sparkCtx.lineTo(i * step, y);
  });
  sparkCtx.strokeStyle = "#fafafa";
  sparkCtx.lineWidth = 1.6;
  sparkCtx.stroke();
  sparkCtx.lineTo(w, h);
  sparkCtx.lineTo(0, h);
  sparkCtx.closePath();
  sparkCtx.fillStyle = grad;
  sparkCtx.fill();
}
drawSpark();

// Full-screen neural constellation nodes (live around margins & behind glass panels)
const AMB_NODES = Array.from({ length: 42 }, (_, i) => ({
  x: ((i * 197.3) % 100) / 100,
  y: ((i * 73.1 + 11) % 100) / 100,
  vx: (((i % 7) - 3) * 0.00018) || 0.00014,
  vy: (((i % 5) - 2) * 0.00015) || -0.00012,
  size: 1.0 + (i % 3) * 0.65,
}));

let lastStarkDraw = 0;
let starkAngle = 0;
const STARK_PARTICLES = Array.from({ length: 32 }, (_, i) => ({
  angle: (Math.PI * 2 * i) / 32,
  radius: 0.40 + (i % 5) * 0.095,
  speed: (i % 2 === 0 ? 1 : -1) * (0.002 + (i % 4) * 0.0009),
  size: 1 + (i % 3) * 0.5,
  alpha: 0.16 + (i % 4) * 0.10,
}));

function sizeCanvases() {
  if (ambientCanvas) {
    const aw = Math.max(640, window.innerWidth);
    const ah = Math.max(480, window.innerHeight);
    if (ambientCanvas.width !== aw || ambientCanvas.height !== ah) {
      ambientCanvas.width = aw;
      ambientCanvas.height = ah;
    }
  }
  if (starkCanvas && camStage) {
    const r = camStage.getBoundingClientRect();
    const w = Math.max(320, Math.round(r.width));
    const h = Math.max(240, Math.round(r.height));
    if (starkCanvas.width !== w || starkCanvas.height !== h) {
      starkCanvas.width = w;
      starkCanvas.height = h;
    }
  }
}

function drawAmbientField(nowMs, latestRms) {
  if (!ambientCtx || !ambientCanvas) return;
  const w = ambientCanvas.width;
  const h = ambientCanvas.height;
  const cx = w * 0.5;
  const cy = h * 0.48;
  ambientCtx.clearRect(0, 0, w, h);

  // Full-width 3D perspective floor grid spanning edge-to-edge behind ALL panels!
  const horizonY = h * 0.62;
  ambientCtx.strokeStyle = "rgba(255,255,255,0.055)";
  ambientCtx.lineWidth = 1;
  for (let i = -14; i <= 14; i++) {
    ambientCtx.beginPath();
    ambientCtx.moveTo(cx + i * 44, horizonY);
    ambientCtx.lineTo(cx + i * 240, h + 20);
    ambientCtx.stroke();
  }
  const scrollOff = (nowMs * 0.015) % 28;
  for (let r = 0; r < 8; r++) {
    const t = r / 8;
    const yy = horizonY + (t * t) * (h - horizonY + 30) + scrollOff * (t + 0.15);
    if (yy < h + 4) {
      ambientCtx.strokeStyle = `rgba(255,255,255,${(0.02 + t * 0.055).toFixed(3)})`;
      ambientCtx.beginPath();
      ambientCtx.moveTo(0, yy);
      ambientCtx.lineTo(w, yy);
      ambientCtx.stroke();
    }
  }

  // Subtle giant full-screen framing arc rings extending past left/right panels
  ambientCtx.strokeStyle = "rgba(255,255,255,0.045)";
  ambientCtx.lineWidth = 1;
  for (const rad of [Math.min(w, h) * 0.48, Math.min(w, h) * 0.64, Math.min(w, h) * 0.80]) {
    ambientCtx.beginPath();
    ambientCtx.arc(cx, cy, rad, 0, Math.PI * 2);
    ambientCtx.stroke();
  }

  // Drifting neural constellation mesh behind EVERY panel
  const shiftX = (pointerNormX - 0.5) * -18;
  const shiftY = (pointerNormY - 0.5) * -12;
  for (const n of AMB_NODES) {
    n.x += n.vx;
    n.y += n.vy;
    if (n.x < 0 || n.x > 1) n.vx *= -1;
    if (n.y < 0 || n.y > 1) n.vy *= -1;
  }
  for (let i = 0; i < AMB_NODES.length; i++) {
    const ax = AMB_NODES[i].x * w + shiftX;
    const ay = AMB_NODES[i].y * h + shiftY;
    for (let j = i + 1; j < AMB_NODES.length; j++) {
      const bx = AMB_NODES[j].x * w + shiftX;
      const by = AMB_NODES[j].y * h + shiftY;
      const d = Math.hypot(ax - bx, ay - by);
      if (d < 165) {
        ambientCtx.strokeStyle = `rgba(255,255,255,${((1 - d / 165) * 0.12).toFixed(3)})`;
        ambientCtx.lineWidth = 0.8;
        ambientCtx.beginPath();
        ambientCtx.moveTo(ax, ay);
        ambientCtx.lineTo(bx, by);
        ambientCtx.stroke();
      }
    }
    ambientCtx.fillStyle = "rgba(255,255,255,0.42)";
    ambientCtx.beginPath();
    ambientCtx.arc(ax, ay, AMB_NODES[i].size, 0, Math.PI * 2);
    ambientCtx.fill();
  }

  // Expanding full-screen radar pulse wave (periodic + audio spikes!)
  if (latestRms > 0.03 && Math.random() < 0.18) spawnPulseRing(1.2);
  if (pulseRings.length === 0 && (nowMs % 4200) < 60) spawnPulseRing(0.8);
  for (let i = pulseRings.length - 1; i >= 0; i--) {
    const p = pulseRings[i];
    p.r += p.speed;
    p.alpha *= 0.968;
    if (p.alpha < 0.01 || p.r > Math.hypot(w, h) * 0.65) {
      pulseRings.splice(i, 1);
      continue;
    }
    ambientCtx.strokeStyle = `rgba(255,255,255,${p.alpha.toFixed(3)})`;
    ambientCtx.lineWidth = 1.4;
    ambientCtx.beginPath();
    ambientCtx.arc(cx, cy, p.r, 0, Math.PI * 2);
    ambientCtx.stroke();
  }
}

function drawStarkBackdrop(nowMs) {
  requestAnimationFrame(drawStarkBackdrop);
  if (reducedMotion || document.hidden || camOn) return;
  if (nowMs - lastStarkDraw < 42) return; // Strict ~24 FPS idle cap
  lastStarkDraw = nowMs;
  sizeCanvases();

  const latestRms = waveHistory[waveHistory.length - 1] || 0;
  drawAmbientField(nowMs, latestRms);

  if (dockEnergyBar) {
    dockEnergyBar.style.width = `${Math.min(100, latestRms * 1100)}%`;
  }

  if (!starkCtx || !starkCanvas) return;
  const w = starkCanvas.width;
  const h = starkCanvas.height;
  const cx = w * 0.5;
  const cy = h * 0.5;
  const baseR = Math.min(w, h) * 0.40;
  starkCtx.clearRect(0, 0, w, h);

  // Real audio-reactive radial equalizer around the reactor core
  const burstCount = 48;
  const ringR = baseR * 0.98;
  for (let i = 0; i < burstCount; i++) {
    const a = (Math.PI * 2 * i) / burstCount + starkAngle * 0.35;
    const histVal = waveHistory[i % waveHistory.length] || 0;
    const idleWave = (Math.sin(nowMs * 0.0022 + i * 0.55) * 0.5 + 0.5) * 6;
    const barLen = idleWave + Math.min(42, histVal * 170 + latestRms * 60);
    const x1 = cx + Math.cos(a) * ringR;
    const y1 = cy + Math.sin(a) * ringR;
    const x2 = cx + Math.cos(a) * (ringR + barLen);
    const y2 = cy + Math.sin(a) * (ringR + barLen);
    starkCtx.strokeStyle = histVal > 0.015 ? "rgba(255,255,255,0.82)" : "rgba(255,255,255,0.20)";
    starkCtx.lineWidth = histVal > 0.015 ? 2.2 : 1.2;
    starkCtx.beginPath();
    starkCtx.moveTo(x1, y1);
    starkCtx.lineTo(x2, y2);
    starkCtx.stroke();
  }

  // Orbiting platinum plasma sparks inside stage
  starkAngle += 0.004;
  for (const p of STARK_PARTICLES) {
    p.angle += p.speed;
    const px = cx + Math.cos(p.angle) * (Math.min(w, h) * p.radius);
    const py = cy + Math.sin(p.angle) * (Math.min(w, h) * p.radius * 0.88);
    starkCtx.fillStyle = `rgba(255,255,255,${p.alpha})`;
    starkCtx.beginPath();
    starkCtx.arc(px, py, p.size, 0, Math.PI * 2);
    starkCtx.fill();
  }

  if (reactorCore) {
    const sc = 1 + Math.min(0.12, latestRms * 1.5);
    reactorCore.style.transform = `scale(${sc.toFixed(3)})`;
  }
}

if (!reducedMotion) {
  requestAnimationFrame(drawStarkBackdrop);
}

// Gentle global parallax tracking across the entire cockpit
document.addEventListener("pointermove", (e) => {
  pointerNormX = e.clientX / Math.max(1, window.innerWidth);
  pointerNormY = e.clientY / Math.max(1, window.innerHeight);
  if (reactorReticle && !reducedMotion) {
    const nx = pointerNormX - 0.5;
    const ny = pointerNormY - 0.5;
    reactorReticle.style.transform = `translate3d(${(nx * 18).toFixed(1)}px, ${(ny * 12).toFixed(1)}px, 0)`;
    if (vtCoords) {
      vtCoords.textContent = `${(pointerNormX * 100).toFixed(1).padStart(5, "0")} · ${(pointerNormY * 100).toFixed(1).padStart(5, "0")}`;
    }
  }
});

// Pulse wave when any action tile or Send button is pressed
document.querySelectorAll(".tile, #sendCmdBtn").forEach((el) => {
  el.addEventListener("click", () => spawnPulseRing(1.3));
});

// Guarantee boot overlay clears promptly even under heavy CPU load
const bootFlashEl = document.getElementById("bootFlash");
if (bootFlashEl) {
  setTimeout(() => { bootFlashEl.remove(); }, 1050);
}

// Update subtle header relay etching silently on load
fetch("/api/phone_pair").then((r) => (r.ok ? r.json() : null)).then((d) => {
  if (d && vtLink) {
    vtLink.textContent = d.relay_connected ? "RELAY // ONLINE" : "RELAY // LINKING";
  }
}).catch(() => {});

setPiOnline(false);
switchPanel(0);
connect();
