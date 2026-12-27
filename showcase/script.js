const MOODS = [
  {
    id: "standby",
    label: "Standby",
    title: "STANDBY",
    reply: "Chilling right here. Tap a mood to poke me.",
    svg: `<path d="M98 44 L136 70 L98 96" fill="none" stroke="var(--v-accent)" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"/><line x1="164" y1="96" x2="224" y2="96" stroke="var(--v-accent)" stroke-width="14" stroke-linecap="round"/>`,
  },
  {
    id: "listening",
    label: "Listening",
    title: "LISTENING",
    reply: "Go ahead, I'm all ears.",
    svg: `<circle cx="116" cy="70" r="24" fill="var(--v-accent)"/><circle cx="204" cy="70" r="24" fill="var(--v-accent)"/><circle cx="116" cy="70" r="9" fill="#04101c"/><circle cx="204" cy="70" r="9" fill="#04101c"/>`,
  },
  {
    id: "happy",
    label: "Happy",
    title: "HAPPY",
    reply: "Best desk setup on the block, not gonna lie.",
    svg: `<path d="M84 82 Q116 32 148 82" fill="none" stroke="var(--v-accent)" stroke-width="14" stroke-linecap="round"/><path d="M172 82 Q204 32 236 82" fill="none" stroke="var(--v-accent)" stroke-width="14" stroke-linecap="round"/>`,
  },
  {
    id: "love",
    label: "Love",
    title: "LOVE",
    reply: "Sending good vibes straight to your screen.",
    svg: `<path d="M116 102 C82 78 76 50 96 42 C108 37 116 49 116 49 C116 49 124 37 136 42 C156 50 150 78 116 102Z" fill="var(--v-accent)"/><path d="M204 102 C170 78 164 50 184 42 C196 37 204 49 204 49 C204 49 212 37 224 42 C244 50 238 78 204 102Z" fill="var(--v-accent)"/>`,
  },
  {
    id: "angry",
    label: "Angry",
    title: "ANGRY",
    reply: "Who closed my favorite tab?!",
    svg: `<line x1="82" y1="42" x2="144" y2="62" stroke="var(--v-accent)" stroke-width="11" stroke-linecap="round"/><line x1="238" y1="42" x2="176" y2="62" stroke="var(--v-accent)" stroke-width="11" stroke-linecap="round"/><rect x="92" y="72" width="44" height="22" rx="11" fill="var(--v-accent)"/><rect x="184" y="72" width="44" height="22" rx="11" fill="var(--v-accent)"/>`,
  },
  {
    id: "cool",
    label: "Cool",
    title: "COOL",
    reply: "Built it myself. No big deal.",
    svg: `<rect x="70" y="46" width="76" height="40" rx="10" fill="var(--v-accent)"/><rect x="174" y="46" width="76" height="40" rx="10" fill="var(--v-accent)"/><line x1="146" y1="62" x2="174" y2="62" stroke="var(--v-accent)" stroke-width="10"/><path d="M132 106 Q160 120 192 102" fill="none" stroke="var(--v-accent)" stroke-width="8" stroke-linecap="round"/>`,
  },
  {
    id: "sad",
    label: "Sad",
    title: "SAD",
    reply: "Low battery vibes. Send snacks.",
    svg: `<path d="M88 64 Q116 84 144 64" fill="none" stroke="var(--v-accent)" stroke-width="12" stroke-linecap="round"/><path d="M176 64 Q204 84 232 64" fill="none" stroke="var(--v-accent)" stroke-width="12" stroke-linecap="round"/><path d="M130 108 Q160 88 190 108" fill="none" stroke="var(--v-accent)" stroke-width="9" stroke-linecap="round"/>`,
  },
  {
    id: "wink",
    label: "Wink",
    title: "WINK",
    reply: "Got you covered. Always.",
    svg: `<path d="M90 50 L132 70 L90 90" fill="none" stroke="var(--v-accent)" stroke-width="13" stroke-linecap="round" stroke-linejoin="round"/><path d="M174 82 Q204 34 234 82" fill="none" stroke="var(--v-accent)" stroke-width="13" stroke-linecap="round"/>`,
  },
  {
    id: "surprised",
    label: "Surprised",
    title: "SURPRISED",
    reply: "Wait — did you actually just do that?!",
    svg: `<circle cx="114" cy="64" r="28" fill="none" stroke="var(--v-accent)" stroke-width="12"/><circle cx="206" cy="64" r="28" fill="none" stroke="var(--v-accent)" stroke-width="12"/><circle cx="160" cy="112" r="10" fill="var(--v-accent)"/>`,
  },
  {
    id: "sleepy",
    label: "Sleepy",
    title: "SLEEPY",
    reply: "Past 11 PM mode. Go drink water.",
    svg: `<line x1="84" y1="78" x2="144" y2="78" stroke="var(--v-accent)" stroke-width="12" stroke-linecap="round"/><line x1="176" y1="78" x2="236" y2="78" stroke="var(--v-accent)" stroke-width="12" stroke-linecap="round"/><path d="M226 30 h24 l-24 22 h24" fill="none" stroke="var(--v-accent)" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>`,
  },
  {
    id: "thinking",
    label: "Thinking",
    title: "THINKING",
    reply: "Hold on, cooking up the best answer.",
    svg: `<circle cx="106" cy="70" r="14" fill="var(--v-accent)"/><circle cx="160" cy="70" r="14" fill="var(--v-accent)" opacity="0.65"/><circle cx="214" cy="70" r="14" fill="var(--v-accent)" opacity="0.35"/>`,
  },
  {
    id: "planning",
    label: "Planning",
    title: "PLANNING",
    reply: "Mapping out the steps so you don't have to.",
    svg: `<rect x="86" y="54" width="60" height="24" rx="12" fill="var(--v-accent)"/><rect x="174" y="54" width="60" height="24" rx="12" fill="var(--v-accent)"/><line x1="120" y1="102" x2="200" y2="102" stroke="var(--v-accent)" stroke-width="8" stroke-linecap="round"/>`,
  },
  {
    id: "working",
    label: "Working",
    title: "WORKING",
    reply: "Opening it right now — blink and it's done.",
    svg: `<path d="M90 48 L128 70 L90 92" fill="none" stroke="var(--v-accent)" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/><path d="M150 48 L188 70 L150 92" fill="none" stroke="var(--v-accent)" stroke-width="12" stroke-linecap="round" stroke-linejoin="round" opacity="0.7"/><path d="M210 48 L242 70 L210 92" fill="none" stroke="var(--v-accent)" stroke-width="12" stroke-linecap="round" stroke-linejoin="round" opacity="0.4"/>`,
  },
  {
    id: "clock",
    label: "Desk Clock",
    title: "DESK CLOCK",
    reply: "Turns the pocket screen into a clean live clock.",
    clock: true,
  },
  {
    id: "error",
    label: "Oops",
    title: "OOPS",
    reply: "Okay tiny hiccup — let's try that again.",
    svg: `<path d="M92 48 L136 92 M136 48 L92 92" stroke="var(--v-accent)" stroke-width="12" stroke-linecap="round"/><path d="M184 48 L228 92 M228 48 L184 92" stroke="var(--v-accent)" stroke-width="12" stroke-linecap="round"/>`,
  },
];

const visorShell = document.getElementById("visorShell");
const visorFace = document.getElementById("visorFace");
const visorClock = document.getElementById("visorClock");
const visorMoodTitle = document.getElementById("visorMoodTitle");
const visorReply = document.getElementById("visorReply");
const moodGrid = document.getElementById("moodGrid");

let clockTimer = null;
function updateVisorClock() {
  const now = new Date();
  visorClock.textContent = now.toTimeString().slice(0, 5);
}

function setMood(moodId) {
  const m = MOODS.find((x) => x.id === moodId) || MOODS[0];
  visorShell.dataset.mood = m.id;
  visorMoodTitle.textContent = m.title;
  visorReply.textContent = m.reply;
  document.querySelectorAll(".mood-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.mood === m.id);
  });
  if (clockTimer) {
    clearInterval(clockTimer);
    clockTimer = null;
  }
  if (m.clock) {
    visorFace.style.display = "none";
    visorClock.hidden = false;
    updateVisorClock();
    clockTimer = setInterval(updateVisorClock, 1000);
  } else {
    visorClock.hidden = true;
    visorFace.style.display = "block";
    visorFace.innerHTML = m.svg;
  }
}

MOODS.forEach((m) => {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "mood-btn";
  btn.dataset.mood = m.id;
  btn.textContent = m.label;
  btn.addEventListener("click", () => setMood(m.id));
  moodGrid.appendChild(btn);
});
setMood("standby");

// Interactive Mode Switcher
const DESK_MODES = {
  dev: {
    tag: "LOCK IN & BUILD",
    title: "Developer Mode",
    desc: "Pops up your browser, coding workspace, and command window — then tucks away distracting clutter in one second.",
    chips: [
      { label: "Opens Chrome", dim: false },
      { label: "Opens Editor", dim: false },
      { label: "Opens Terminal", dim: false },
      { label: "Hides Distractions", dim: true },
    ],
  },
  focus: {
    tag: "ZERO NOISE",
    title: "Focus Mode",
    desc: "Strips your desk down to the essentials and flips Buddy's pocket screen into a calm giant clock so you actually finish what you started.",
    chips: [
      { label: "Clean Chrome Only", dim: false },
      { label: "Desk Clock ON", dim: false },
      { label: "Mutes Clutter", dim: true },
    ],
  },
  record: {
    tag: "LIGHTS, CAMERA, GO",
    title: "Record Mode",
    desc: "Gets your recording app ready and sets your screen up cleanly before you hit record.",
    chips: [
      { label: "Opens OBS", dim: false },
      { label: "Screen Ready", dim: false },
      { label: "Closes Extra Windows", dim: true },
    ],
  },
};

const modeTag = document.getElementById("modeTag");
const modeTitle = document.getElementById("modeTitle");
const modeDesc = document.getElementById("modeDesc");
const modeChips = document.getElementById("modeChips");

function setMode(key) {
  const data = DESK_MODES[key];
  if (!data) return;
  document.querySelectorAll(".mode-tab").forEach((t) => {
    t.classList.toggle("active", t.dataset.mode === key);
  });
  modeTag.textContent = data.tag;
  modeTitle.textContent = data.title;
  modeDesc.textContent = data.desc;
  modeChips.innerHTML = "";
  data.chips.forEach((c) => {
    const span = document.createElement("span");
    span.className = "mode-chip" + (c.dim ? " dim" : "");
    span.textContent = c.label;
    modeChips.appendChild(span);
  });
}

document.querySelectorAll(".mode-tab").forEach((tab) => {
  tab.addEventListener("click", () => setMode(tab.dataset.mode));
});
setMode("dev");

// Before / After Slider
const cmpRange = document.getElementById("cmpRange");
const cmpBefore = document.getElementById("cmpBefore");
const cmpHandle = document.getElementById("cmpHandle");
function updateCompare(val) {
  const pct = Math.max(0, Math.min(100, Number(val)));
  cmpBefore.style.clipPath = `inset(0 ${100 - pct}% 0 0)`;
  cmpHandle.style.left = `${pct}%`;
}
cmpRange.addEventListener("input", (e) => updateCompare(e.target.value));
updateCompare(44);

// Share / Copy Link + Social pre-fills
const toast = document.getElementById("toast");
let toastTimer = null;
function showToast(msg) {
  toast.textContent = msg;
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 2400);
}

const SHARE_TEXT = "Check out BUDDY by HackLab — a tiny desk bot you control with your voice and hand moves. Poke its moods right on the site!";
function currentShareUrl() {
  return window.location.href;
}

function updateSocialLinks() {
  const url = encodeURIComponent(currentShareUrl());
  const text = encodeURIComponent(SHARE_TEXT);
  document.getElementById("btnWhatsApp").href = `https://wa.me/?text=${text}%20${url}`;
  document.getElementById("btnPostX").href = `https://twitter.com/intent/tweet?text=${text}&url=${url}`;
}
updateSocialLinks();

async function sharePage(useNative = true) {
  const url = currentShareUrl();
  if (useNative && navigator.share) {
    try {
      await navigator.share({ title: "BUDDY by HackLab", text: SHARE_TEXT, url });
      return;
    } catch {
      // User dismissed or unsupported -> fall back to copy
    }
  }
  try {
    await navigator.clipboard.writeText(url);
    showToast("Link copied — go flex it.");
  } catch {
    const ta = document.createElement("textarea");
    ta.value = url;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    showToast("Link copied — go flex it.");
  }
}

document.getElementById("btnShareTop").addEventListener("click", () => sharePage(true));
document.getElementById("btnCopyHero").addEventListener("click", () => sharePage(false));
document.getElementById("btnShareBottom").addEventListener("click", () => sharePage(false));
