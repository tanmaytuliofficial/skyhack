/**
 * Pure, testable gesture math for BUDDY Hand Landmarker.
 * Easier, zero-fatigue interaction model:
 * - Cursor = Index fingertip (lm[8]), mirrored (much steadier than thumb+index midpoint!).
 * - Dwell Click = Hover over any button/tile for 650 ms -> clean 1x click (no painful pinching!).
 * - Pinch = thumb-index / palm < 0.25, release > 0.40 (still supported for clicking & dragging dials!).
 * - Open palm held 700 ms = Start Listening.
 * - Fist held 700 ms = Stop.
 * - Peace sign (V) held 650 ms OR two-finger swipe = Switch Panel.
 * - Thumbs up held 600 ms = Play / Pause.
 * - EMA smoothing + 500 ms cooldown.
 */

export const PINCH_ON_THRESHOLD = 0.25;
export const PINCH_OFF_THRESHOLD = 0.40;
export const DWELL_CLICK_MS = 650;
export const HOLD_MS = 700;
export const PEACE_HOLD_MS = 650;
export const THUMBS_HOLD_MS = 600;
export const COOLDOWN_MS = 500;
export const SWIPE_MIN_DX = 0.14;
export const SWIPE_WINDOW_MS = 450;
export const EMA_ALPHA = 0.30; // Slightly smoother for effortless laser pointer

export function dist2d(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

export function computePalmSize(lm) {
  return Math.max(0.0001, dist2d(lm[0], lm[9]));
}

export function computePinchRatio(lm) {
  return dist2d(lm[4], lm[8]) / computePalmSize(lm);
}

export function computeIndexCursor(lm, mirrored = true) {
  // Single index fingertip (lm[8]) — far steadier & easier than pinching midpoint
  return { x: mirrored ? 1 - lm[8].x : lm[8].x, y: lm[8].y };
}

export function computeCursorMidpoint(lm, mirrored = true) {
  const mx = (lm[4].x + lm[8].x) * 0.5;
  const my = (lm[4].y + lm[8].y) * 0.5;
  return { x: mirrored ? 1 - mx : mx, y: my };
}

export function emaSmooth(prev, next, alpha = EMA_ALPHA) {
  if (!prev) return { x: next.x, y: next.y };
  return {
    x: prev.x + (next.x - prev.x) * alpha,
    y: prev.y + (next.y - prev.y) * alpha,
  };
}

export function fingerExtended(lm, tipIdx, pipIdx) {
  return dist2d(lm[0], lm[tipIdx]) > dist2d(lm[0], lm[pipIdx]) * 1.12;
}

export function countExtendedFingers(lm) {
  const index = fingerExtended(lm, 8, 6);
  const middle = fingerExtended(lm, 12, 10);
  const ring = fingerExtended(lm, 16, 14);
  const pinky = fingerExtended(lm, 20, 18);
  const thumb = dist2d(lm[4], lm[17]) > dist2d(lm[3], lm[17]) * 1.15;
  return {
    index,
    middle,
    ring,
    pinky,
    thumb,
    total: [thumb, index, middle, ring, pinky].filter(Boolean).length,
    nonThumb: [index, middle, ring, pinky].filter(Boolean).length,
  };
}

export function classifyPose(lm, wasPinched = false) {
  const ratio = computePinchRatio(lm);
  const isPinched = wasPinched ? ratio <= PINCH_OFF_THRESHOLD : ratio < PINCH_ON_THRESHOLD;
  const fingers = countExtendedFingers(lm);
  const isIndexPoint = !isPinched && fingers.index && !fingers.middle && !fingers.ring && !fingers.pinky;
  const isTwoFinger = !isPinched && fingers.index && fingers.middle && !fingers.ring && !fingers.pinky;
  const isOpenPalm = !isPinched && fingers.nonThumb === 4;
  const isFist = !isPinched && fingers.nonThumb === 0 && !fingers.thumb;
  // Thumbs up: all 4 non-thumb fingers curled, thumb clearly extended upward (smaller Y)
  const isThumbsUp =
    !isPinched &&
    fingers.nonThumb === 0 &&
    fingers.thumb &&
    lm[4].y < lm[3].y - 0.025 &&
    lm[4].y < lm[5].y;
  // Allow fist even when thumb wraps sideways across fingers (not pointing upward)
  const isAnyFist = isFist || (!isPinched && fingers.nonThumb === 0 && !isThumbsUp);
  return {
    ratio,
    isPinched,
    fingers,
    isIndexPoint,
    isTwoFinger,
    isOpenPalm,
    isFist: isAnyFist,
    isThumbsUp,
  };
}

export class GestureStateMachine {
  constructor() {
    this.smoothCursor = null;
    this.isPinched = false;
    this.palmStartMs = 0;
    this.fistStartMs = 0;
    this.peaceStartMs = 0;
    this.thumbStartMs = 0;
    this.lastActionMs = 0;
    this.swipeTrail = [];
    this.lastFiredPose = null;
  }

  reset() {
    this.smoothCursor = null;
    this.isPinched = false;
    this.palmStartMs = 0;
    this.fistStartMs = 0;
    this.peaceStartMs = 0;
    this.thumbStartMs = 0;
    this.swipeTrail = [];
    this.lastFiredPose = null;
  }

  update(lm, nowMs) {
    const pose = classifyPose(lm, this.isPinched);
    const prevPinch = this.isPinched;
    this.isPinched = pose.isPinched;

    const rawCursor = this.isPinched ? computeCursorMidpoint(lm, true) : computeIndexCursor(lm, true);
    this.smoothCursor = emaSmooth(this.smoothCursor, rawCursor, EMA_ALPHA);

    const events = {
      cursor: this.smoothCursor,
      ratio: pose.ratio,
      isPinched: this.isPinched,
      pinchStart: !prevPinch && this.isPinched,
      pinchEnd: prevPinch && !this.isPinched,
      canDwell: pose.isIndexPoint && !this.isPinched,
      holdType: null,
      holdProgress: 0,
      trigger: null,
      poseName: pose.isIndexPoint ? "POINT" : "TRACKING",
    };

    const cooling = nowMs - this.lastActionMs < COOLDOWN_MS;

    if (this.isPinched) {
      events.poseName = "GRAB";
      this.palmStartMs = 0;
      this.fistStartMs = 0;
      this.peaceStartMs = 0;
      this.thumbStartMs = 0;
      this.swipeTrail = [];
      this.lastFiredPose = null;
      return events;
    }

    // Two-finger (Peace / V): either hold 650ms OR quick horizontal swipe -> Switch Panel
    if (pose.isTwoFinger) {
      events.poseName = "PEACE / PANEL";
      this.palmStartMs = 0;
      this.fistStartMs = 0;
      this.thumbStartMs = 0;
      const midX = 1 - (lm[8].x + lm[12].x) * 0.5;
      this.swipeTrail.push({ x: midX, t: nowMs });
      this.swipeTrail = this.swipeTrail.filter((p) => nowMs - p.t <= SWIPE_WINDOW_MS);
      if (!cooling && this.swipeTrail.length >= 3) {
        const dx = this.swipeTrail[this.swipeTrail.length - 1].x - this.swipeTrail[0].x;
        if (Math.abs(dx) >= SWIPE_MIN_DX) {
          events.trigger = dx > 0 ? "swipe_right" : "swipe_left";
          this.lastActionMs = nowMs;
          this.swipeTrail = [];
          this.peaceStartMs = 0;
          return events;
        }
      }
      if (!this.peaceStartMs) this.peaceStartMs = nowMs;
      const elapsed = nowMs - this.peaceStartMs;
      events.holdType = "peace";
      events.holdProgress = Math.min(1, elapsed / PEACE_HOLD_MS);
      if (elapsed >= PEACE_HOLD_MS && !cooling && this.lastFiredPose !== "peace") {
        events.trigger = "swipe_right";
        this.lastActionMs = nowMs;
        this.lastFiredPose = "peace";
      }
      return events;
    }
    this.swipeTrail = [];
    this.peaceStartMs = 0;

    // Thumbs Up held 600ms -> Play / Pause
    if (pose.isThumbsUp) {
      events.poseName = "THUMBS UP";
      this.palmStartMs = 0;
      this.fistStartMs = 0;
      if (!this.thumbStartMs) this.thumbStartMs = nowMs;
      const elapsed = nowMs - this.thumbStartMs;
      events.holdType = "thumbs_up";
      events.holdProgress = Math.min(1, elapsed / THUMBS_HOLD_MS);
      if (elapsed >= THUMBS_HOLD_MS && !cooling && this.lastFiredPose !== "thumbs_up") {
        events.trigger = "thumbs_up";
        this.lastActionMs = nowMs;
        this.lastFiredPose = "thumbs_up";
      }
      return events;
    }
    this.thumbStartMs = 0;

    // Open palm held 700 ms -> start listening
    if (pose.isOpenPalm) {
      events.poseName = "OPEN PALM";
      this.fistStartMs = 0;
      if (!this.palmStartMs) this.palmStartMs = nowMs;
      const elapsed = nowMs - this.palmStartMs;
      events.holdType = "palm";
      events.holdProgress = Math.min(1, elapsed / HOLD_MS);
      if (elapsed >= HOLD_MS && !cooling && this.lastFiredPose !== "palm") {
        events.trigger = "open_palm";
        this.lastActionMs = nowMs;
        this.lastFiredPose = "palm";
      }
      return events;
    }
    this.palmStartMs = 0;

    // Fist held 700 ms -> stop
    if (pose.isFist) {
      events.poseName = "FIST";
      if (!this.fistStartMs) this.fistStartMs = nowMs;
      const elapsed = nowMs - this.fistStartMs;
      events.holdType = "fist";
      events.holdProgress = Math.min(1, elapsed / HOLD_MS);
      if (elapsed >= HOLD_MS && !cooling && this.lastFiredPose !== "fist") {
        events.trigger = "fist";
        this.lastActionMs = nowMs;
        this.lastFiredPose = "fist";
      }
      return events;
    }

    this.fistStartMs = 0;
    this.lastFiredPose = null;
    return events;
  }
}
