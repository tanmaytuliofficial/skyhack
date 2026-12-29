/**
 * Air Strings — Karplus-Strong plucked-string synthesizer & gesture-string engine for BUDDY.
 * Reuses BUDDY's exact pinch hysteresis constants from gesture_math.js.
 * Pure Web Audio (zero audio files!) + fast frame-to-frame segment-crossing pluck detection.
 */

import { PINCH_ON_THRESHOLD, PINCH_OFF_THRESHOLD, computePinchRatio, computeCursorMidpoint } from "./gesture_math.js";

export const MAX_STRINGS = 8;
export const PLUCK_COOLDOWN_MS = 160;
export const MIN_STRING_LEN = 0.06;
export const STRUM_TIPS = [8, 12, 16, 20]; // Index, middle, ring, pinky

// 2.5-octave Sargam / Major Pentatonic scale in C (Sa, Re, Ga, Pa, Dha)
export const SARGAM_SCALE = [
  { freq: 130.81, sargam: "Sa", western: "C3", label: "Sa · C3" },
  { freq: 146.83, sargam: "Re", western: "D3", label: "Re · D3" },
  { freq: 164.81, sargam: "Ga", western: "E3", label: "Ga · E3" },
  { freq: 196.00, sargam: "Pa", western: "G3", label: "Pa · G3" },
  { freq: 220.00, sargam: "Dha", western: "A3", label: "Dha · A3" },
  { freq: 261.63, sargam: "Sa", western: "C4", label: "Sa · C4" },
  { freq: 293.66, sargam: "Re", western: "D4", label: "Re · D4" },
  { freq: 329.63, sargam: "Ga", western: "E4", label: "Ga · E4" },
  { freq: 392.00, sargam: "Pa", western: "G4", label: "Pa · G4" },
  { freq: 440.00, sargam: "Dha", western: "A4", label: "Dha · A4" },
  { freq: 523.25, sargam: "Sa", western: "C5", label: "Sa · C5" },
  { freq: 587.33, sargam: "Re", western: "D5", label: "Re · D5" },
  { freq: 659.25, sargam: "Ga", western: "E5", label: "Ga · E5" },
];

function _cross(o, a, b) {
  return (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
}

/** Exact 2D segment intersection: detects fast strums passing completely across a string between frames. */
export function segmentsIntersect(a, b, c, d) {
  const d1 = _cross(c, d, a);
  const d2 = _cross(c, d, b);
  const d3 = _cross(a, b, c);
  const d4 = _cross(a, b, d);
  if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0))) {
    return true;
  }
  const eps = 1e-6;
  const onSeg = (p, q, r) =>
    Math.min(p.x, r.x) - eps <= q.x && q.x <= Math.max(p.x, r.x) + eps &&
    Math.min(p.y, r.y) - eps <= q.y && q.y <= Math.max(p.y, r.y) + eps;
  if (Math.abs(d1) < eps && onSeg(c, a, d)) return true;
  if (Math.abs(d2) < eps && onSeg(c, b, d)) return true;
  if (Math.abs(d3) < eps && onSeg(a, c, b)) return true;
  if (Math.abs(d4) < eps && onSeg(a, d, b)) return true;
  return false;
}

/** Shorter string -> higher pitch, longer string -> lower pitch, snapped to Sargam pentatonic scale. */
export function lengthToNote(normLen) {
  const minL = 0.08;
  const maxL = 0.72;
  const t = Math.max(0, Math.min(1, (normLen - minL) / (maxL - minL)));
  const idx = Math.round((1 - t) * (SARGAM_SCALE.length - 1));
  return SARGAM_SCALE[idx];
}

/** Map fingertip crossing speed (normalized units / sec) -> gain velocity [0.18, 1.0]. */
export function speedToVolume(speedPerSec) {
  const clamped = Math.max(0, Math.min(1, (speedPerSec - 0.15) / 2.4));
  return Number((0.18 + clamped * 0.82).toFixed(3));
}

/**
 * Real Karplus-Strong plucked-string waveform synthesis (zero audio files!).
 * Uses shaped noise burst + averaging low-pass feedback delay line with decay.
 */
export function synthesizeKarplusStrongSamples(freq, sampleRate = 44100, durationSec = 2.0, velocity = 0.8) {
  const f = Math.max(55, Math.min(2000, Number(freq) || 261.63));
  const sr = Math.max(8000, Number(sampleRate) || 44100);
  const total = Math.floor(sr * Math.max(0.25, durationSec));
  const out = new Float32Array(total);
  const periodFloat = sr / f;
  const delayLen = Math.max(2, Math.floor(periodFloat));
  const ring = new Float32Array(delayLen);

  // Seed delay line with warm slightly-smoothed white noise burst
  let prevNoise = 0;
  for (let i = 0; i < delayLen; i++) {
    const white = Math.random() * 2 - 1;
    // Higher velocity adds sharper brighter pluck harmonics
    const bright = 0.35 + Math.max(0, Math.min(1, velocity)) * 0.6;
    const sample = white * bright + prevNoise * (1 - bright);
    ring[i] = sample;
    prevNoise = sample;
  }

  // Frequency-balanced decay keeps bass & treble notes ringing naturally
  const decay = Math.min(0.9965, 0.991 + (f > 300 ? 0.0028 : 0.0042));
  let ptr = 0;
  let peak = 1e-4;
  for (let i = 0; i < total; i++) {
    const s0 = ring[ptr];
    const nextPtr = (ptr + 1) % delayLen;
    const s1 = ring[nextPtr];
    out[i] = s0;
    const ap = Math.abs(s0);
    if (ap > peak) peak = ap;
    ring[ptr] = decay * 0.5 * (s0 + s1);
    ptr = nextPtr;
  }

  // Peak-normalize to requested velocity + gentle tail fade-out (prevents click)
  const scale = (0.78 * Math.max(0.15, Math.min(1.0, velocity))) / peak;
  const fadeSamples = Math.min(total, Math.floor(sr * 0.08));
  for (let i = 0; i < total; i++) {
    let env = 1.0;
    if (i > total - fadeSamples) env = (total - i) / fadeSamples;
    out[i] *= scale * env;
  }
  return out;
}

export class AirStringsEngine {
  constructor() {
    this.strings = [];
    this.nextId = 1;
    this.isPinched = false;
    this.draft = null;
    this.prevTips = null;
    this.prevMs = 0;

    // Loop recorder state
    this.recording = false;
    this.playingLoop = false;
    this.recStartMs = 0;
    this.loopDurationMs = 0;
    this.loopEvents = [];
    this.loopPlayStartMs = 0;
    this.lastLoopOffsetMs = 0;

    this.audioCtx = null;
    this.masterGain = null;
    this.bufferCache = new Map();
    this.lastStatus = "Pinch & drag to draw a string (max 8)";
  }

  ensureAudio() {
    if (typeof window === "undefined") return null;
    if (!this.audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      this.audioCtx = new AC();
      this.masterGain = this.audioCtx.createGain();
      this.masterGain.gain.value = 0.85;
      this.masterGain.connect(this.audioCtx.destination);
    }
    if (this.audioCtx.state === "suspended") {
      this.audioCtx.resume().catch(() => {});
    }
    return this.audioCtx;
  }

  _getPluckBuffer(freq) {
    const ctx = this.ensureAudio();
    if (!ctx) return null;
    const key = freq.toFixed(2);
    if (this.bufferCache.has(key)) return this.bufferCache.get(key);
    const samples = synthesizeKarplusStrongSamples(freq, ctx.sampleRate, 2.2, 0.9);
    const buf = ctx.createBuffer(1, samples.length, ctx.sampleRate);
    buf.getChannelData(0).set(samples);
    this.bufferCache.set(key, buf);
    return buf;
  }

  playNote(freq, velocity = 0.8) {
    const ctx = this.ensureAudio();
    const buf = this._getPluckBuffer(freq);
    if (!ctx || !buf || !this.masterGain) return;
    const src = ctx.createBufferSource();
    const gain = ctx.createGain();
    src.buffer = buf;
    // Slight brightness/volume scaling from finger velocity
    gain.gain.value = Math.max(0.15, Math.min(1.0, velocity));
    src.connect(gain);
    gain.connect(this.masterGain);
    src.start(ctx.currentTime);
  }

  addString(a, b) {
    const len = Math.hypot(b.x - a.x, b.y - a.y);
    if (len < MIN_STRING_LEN) return null;
    if (this.strings.length >= MAX_STRINGS) {
      this.lastStatus = "Max 8 strings reached — press Clear";
      return null;
    }
    const note = lengthToNote(len);
    const s = {
      id: this.nextId++,
      a: { x: a.x, y: a.y },
      b: { x: b.x, y: b.y },
      note,
      lastPluckMs: -9999,
      pluckVel: 0,
    };
    this.strings.push(s);
    this.lastStatus = `Added ${note.label} (${this.strings.length}/${MAX_STRINGS})`;
    return s;
  }

  triggerPluck(s, velocity, nowMs, fromLoop = false) {
    s.lastPluckMs = nowMs;
    s.pluckVel = Math.max(0.18, Math.min(1.0, velocity));
    this.playNote(s.note.freq, s.pluckVel);
    if (!fromLoop && this.recording) {
      this.loopEvents.push({
        tMs: Math.max(0, nowMs - this.recStartMs),
        stringId: s.id,
        velocity: s.pluckVel,
      });
    }
    this.lastStatus = `Plucked ${s.note.label} · ${Math.round(s.pluckVel * 100)}%`;
  }

  toggleLoopRecord(nowMs) {
    this.ensureAudio();
    if (!this.recording) {
      this.loopEvents = [];
      this.recording = true;
      this.playingLoop = false;
      this.recStartMs = nowMs;
      this.lastStatus = "Recording loop… strum your strings!";
      return "recording";
    }
    this.recording = false;
    const elapsed = Math.max(800, nowMs - this.recStartMs);
    this.loopDurationMs = elapsed;
    if (this.loopEvents.length > 0) {
      this.playingLoop = true;
      this.loopPlayStartMs = nowMs;
      this.lastLoopOffsetMs = -1;
      this.lastStatus = `Looping ${this.loopEvents.length} notes (${(elapsed / 1000).toFixed(1)}s)`;
      return "playing";
    }
    this.playingLoop = false;
    this.lastStatus = "Loop empty — record again";
    return "idle";
  }

  stopLoop() {
    this.recording = false;
    this.playingLoop = false;
    this.lastStatus = "Loop stopped";
  }

  clearAll() {
    this.strings = [];
    this.draft = null;
    this.prevTips = null;
    this.loopEvents = [];
    this.recording = false;
    this.playingLoop = false;
    this.lastStatus = "Cleared — pinch & drag to draw strings";
  }

  resetTracking() {
    this.isPinched = false;
    this.draft = null;
    this.prevTips = null;
    this.prevMs = 0;
  }

  /** Advance loop playback clock independently of hand presence. */
  tick(nowMs) {
    if (!this.playingLoop || this.loopDurationMs <= 0 || this.loopEvents.length === 0) return;
    const offset = (nowMs - this.loopPlayStartMs) % this.loopDurationMs;
    const wrapped = offset < this.lastLoopOffsetMs;
    for (const ev of this.loopEvents) {
      const hit = wrapped
        ? (ev.tMs > this.lastLoopOffsetMs || ev.tMs <= offset)
        : (ev.tMs > this.lastLoopOffsetMs && ev.tMs <= offset);
      if (!hit) continue;
      const str = this.strings.find((s) => s.id === ev.stringId);
      if (str) this.triggerPluck(str, ev.velocity, nowMs, true);
    }
    this.lastLoopOffsetMs = offset;
  }

  /** Process one MediaPipe hand frame (mirrored normalized coordinates). */
  updateHand(lm, nowMs) {
    const ratio = computePinchRatio(lm);
    const wasPinched = this.isPinched;
    this.isPinched = wasPinched ? ratio <= PINCH_OFF_THRESHOLD : ratio < PINCH_ON_THRESHOLD;
    const pinchPt = computeCursorMidpoint(lm, true);

    // Drawing mode: pinch & drag anchors a string
    if (this.isPinched) {
      if (!wasPinched) {
        if (this.strings.length < MAX_STRINGS) {
          this.draft = { a: { ...pinchPt }, b: { ...pinchPt } };
          this.lastStatus = "Drag to stretch string, release to place";
        } else {
          this.lastStatus = "Max 8 strings reached — press Clear";
        }
      } else if (this.draft) {
        this.draft.b = { ...pinchPt };
      }
      this.prevTips = null;
      this.prevMs = nowMs;
      return { drawing: true, status: this.lastStatus, count: this.strings.length };
    }

    // Pinch released -> commit drafted string
    if (wasPinched && this.draft) {
      this.addString(this.draft.a, this.draft.b);
      this.draft = null;
    }

    // Fast-strum detection across previous->current fingertip segments
    const curTips = STRUM_TIPS.map((i) => ({ x: 1 - lm[i].x, y: lm[i].y }));
    const dtSec = this.prevMs > 0 ? Math.max(0.016, (nowMs - this.prevMs) / 1000) : 0.066;

    if (this.prevTips && this.strings.length > 0) {
      for (const s of this.strings) {
        if (nowMs - s.lastPluckMs < PLUCK_COOLDOWN_MS) continue;
        for (let t = 0; t < curTips.length; t++) {
          const p0 = this.prevTips[t];
          const p1 = curTips[t];
          const segDist = Math.hypot(p1.x - p0.x, p1.y - p0.y);
          if (segDist < 0.004) continue;
          if (segmentsIntersect(p0, p1, s.a, s.b)) {
            const vel = speedToVolume(segDist / dtSec);
            this.triggerPluck(s, vel, nowMs, false);
            break;
          }
        }
      }
    }

    this.prevTips = curTips;
    this.prevMs = nowMs;
    return { drawing: false, status: this.lastStatus, count: this.strings.length };
  }

  /** Render glowing vibrating monochrome strings + preview draft onto the HUD overlay canvas. */
  render(ctx, width, height, nowMs) {
    ctx.clearRect(0, 0, width, height);

    const drawNotePill = (cx, cy, text, bright) => {
      ctx.save();
      ctx.font = "600 10px 'Chakra Petch', sans-serif";
      const tw = ctx.measureText(text).width;
      const pw = tw + 12;
      ctx.fillStyle = bright ? "rgba(255,255,255,0.95)" : "rgba(8,8,10,0.82)";
      ctx.strokeStyle = bright ? "#ffffff" : "rgba(255,255,255,0.28)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(cx - pw / 2, cy - 9, pw, 18, 9);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = bright ? "#050505" : "#e4e4e7";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(text, cx, cy);
      ctx.restore();
    };

    for (const s of this.strings) {
      const x1 = s.a.x * width;
      const y1 = s.a.y * height;
      const x2 = s.b.x * width;
      const y2 = s.b.y * height;
      const mx = (x1 + x2) * 0.5;
      const my = (y1 + y2) * 0.5;
      const dx = x2 - x1;
      const dy = y2 - y1;
      const len = Math.max(1, Math.hypot(dx, dy));
      const nx = -dy / len;
      const ny = dx / len;

      const ageSec = Math.max(0, (nowMs - s.lastPluckMs) / 1000);
      const energy = ageSec < 1.6 ? s.pluckVel * Math.exp(-ageSec * 3.4) : 0;
      const vibAmp = energy * 24 * Math.sin(ageSec * (s.note.freq * 0.24));

      ctx.save();
      if (energy > 0.03) {
        ctx.shadowColor = "rgba(255,255,255,0.92)";
        ctx.shadowBlur = 18 * energy;
        // Expanding pluck ripple halo
        const r = 10 + ageSec * 72;
        ctx.strokeStyle = `rgba(255,255,255,${(energy * 0.35).toFixed(3)})`;
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.arc(mx, my, r, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.strokeStyle = energy > 0.04 ? "#ffffff" : "rgba(240,240,245,0.68)";
      ctx.lineWidth = energy > 0.04 ? 2.4 + energy * 1.4 : 1.6;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.quadraticCurveTo(mx + nx * vibAmp, my + ny * vibAmp, x2, y2);
      ctx.stroke();
      ctx.restore();

      // Anchor pins
      for (const pt of [[x1, y1], [x2, y2]]) {
        ctx.fillStyle = energy > 0.04 ? "#ffffff" : "#d4d4d8";
        ctx.beginPath();
        ctx.arc(pt[0], pt[1], 3.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = "rgba(255,255,255,0.35)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(pt[0], pt[1], 7, 0, Math.PI * 2);
        ctx.stroke();
      }

      drawNotePill(mx, my - 16, s.note.label, energy > 0.14);
    }

    // Live preview dashed string while pinch-dragging
    if (this.draft) {
      const x1 = this.draft.a.x * width;
      const y1 = this.draft.a.y * height;
      const x2 = this.draft.b.x * width;
      const y2 = this.draft.b.y * height;
      const len = Math.hypot(this.draft.b.x - this.draft.a.x, this.draft.b.y - this.draft.a.y);
      ctx.save();
      ctx.setLineDash([5, 5]);
      ctx.strokeStyle = "rgba(255,255,255,0.85)";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
      ctx.restore();
      if (len >= MIN_STRING_LEN) {
        drawNotePill((x1 + x2) * 0.5, (y1 + y2) * 0.5 - 16, lengthToNote(len).label, true);
      }
    }
  }
}
