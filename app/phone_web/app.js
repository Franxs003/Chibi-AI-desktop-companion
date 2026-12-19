// Phone page: talks to her on your PC. The key from pairing is kept only in this browser.
const $ = (id) => document.getElementById(id);
let key = localStorage.getItem("companionKey") || "";
let speak = localStorage.getItem("companionSpeak") !== "off";
let state = "idle";

function add(text, who, buttons) {
  const d = document.createElement("div");
  d.className = "m " + who;
  d.textContent = text;
  if (buttons && buttons.length) {
    const b = document.createElement("div");
    b.className = "btns";
    for (const x of buttons) {
      const a = document.createElement("a");
      a.textContent = x.label;
      a.href = x.url;                     // only opens when YOU tap it
      a.target = /^https?:/.test(x.url) ? "_blank" : "_self";
      a.rel = "noopener";
      b.appendChild(a);
    }
    d.appendChild(b);
  }
  $("log").appendChild(d);
  $("log").scrollTop = $("log").scrollHeight;
  if (who === "her" && speak && "speechSynthesis" in window) {
    const u = new SpeechSynthesisUtterance(text.replace(/[\u{1F300}-\u{1FAFF}\u2600-\u27BF]/gu, ""));
    u.lang = (typeof micLang === "function" && micLang()) || navigator.language || "en-US";
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
  }
}

function setState(s) {
  if (s === state) return;
  state = s;
  const img = $("sprite");
  img.src = "/sprite/" + s + ".png";
  img.className = s;
  $("status").textContent = s === "thinking" ? "thinking…" : s === "sleep" ? "sleeping 💤" : "on your PC";
}

async function api(path, body) {
  const r = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: Object.assign({ "Content-Type": "application/json" }, key ? { Authorization: "Bearer " + key } : {}),
    body: body ? JSON.stringify(body) : undefined,
  });
  if (r.status === 401) { showPair(); throw new Error("not paired"); }
  return r.json();
}

function showPair() {
  key = "";
  localStorage.removeItem("companionKey");
  $("pair").hidden = false;
  $("bar").hidden = true;
  $("status").textContent = "not connected";
}

async function pair() {
  $("pairErr").textContent = "";
  try {
    const r = await fetch("/api/pair", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: $("code").value, name: (navigator.userAgentData && navigator.userAgentData.platform) || "Phone" }) });
    const j = await r.json();
    if (!r.ok) { $("pairErr").textContent = j.error || "That didn't work"; return; }
    key = j.key;
    localStorage.setItem("companionKey", key);
    $("pair").hidden = true;
    $("bar").hidden = false;
    start();
  } catch (e) { $("pairErr").textContent = "Can't reach your PC. Same Wi-Fi?"; }
}

async function send(text) {
  text = (text || $("msg").value).trim();
  if (!text) return;
  $("msg").value = "";
  add(text, "me");
  setState("thinking");
  try { await api("/api/ask", { text }); }
  catch (e) { if (e.message !== "not paired") add("I can't reach your PC right now 😣", "her"); }
}

async function poll() {
  while (key) {
    try {
      const j = await api("/api/poll");
      for (const m of j.messages) add(m.text, "her", m.buttons);
      setState(j.state || "idle");
    } catch (e) {
      if (e.message === "not paired") return;
      $("status").textContent = "PC offline — retrying…";
      await new Promise((r) => setTimeout(r, 5000));
    }
  }
}

async function start() {
  try {
    const j = await api("/api/hello");
    $("name").textContent = j.name;
    document.title = j.name;
    setState(j.state);
    if (!$("log").children.length) add("Hi! I'm here on your phone too~ 💕", "her");
    poll();
  } catch (e) { if (e.message !== "not paired") $("status").textContent = "can't reach your PC"; }
}

// voice: the phone's own speech recognition (Chrome). Needs a secure link; otherwise use the keyboard's mic.
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
$("mic").onclick = () => {
  if (!SR || !window.isSecureContext) {
    add("Voice needs a secure link (Tailscale HTTPS). For now, tap the 🎤 on your keyboard to talk~", "her");
    $("msg").focus();
    return;
  }
  const r = new SR();
  r.lang = micLang() || navigator.language || "en-US";
  r.interimResults = false;
  $("mic").classList.add("on");
  r.onresult = (e) => send(e.results[0][0].transcript);
  r.onend = () => $("mic").classList.remove("on");
  r.onerror = () => $("mic").classList.remove("on");
  r.start();
};
// which language the phone's speech recognition listens for (Auto = the phone's own language)
const LANGS = [["Auto", ""], ["EN", "en-US"], ["ES", "es-ES"]];
let langIdx = Math.max(0, LANGS.findIndex((l) => l[1] === (localStorage.getItem("companionMicLang") || "")));
function micLang() { return LANGS[langIdx][1]; }
function showLang() { $("lang").textContent = LANGS[langIdx][0]; }
$("lang").onclick = () => {
  langIdx = (langIdx + 1) % LANGS.length;
  localStorage.setItem("companionMicLang", LANGS[langIdx][1]);
  showLang();
};
showLang();
$("voice").classList.toggle("off", !speak);
$("voice").onclick = () => {
  speak = !speak;
  localStorage.setItem("companionSpeak", speak ? "on" : "off");
  $("voice").classList.toggle("off", !speak);
  if (!speak && "speechSynthesis" in window) speechSynthesis.cancel();
};
$("send").onclick = () => send();
$("msg").addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });
$("pairBtn").onclick = pair;
$("code").addEventListener("keydown", (e) => { if (e.key === "Enter") pair(); });

if (key) start(); else showPair();
