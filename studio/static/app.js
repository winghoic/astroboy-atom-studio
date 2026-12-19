const state = {
  joints: [],
  pose: {},
  safety: { estop_active: false, upper_body_only: true, speed_scale: 0.5 },
  driver: {},
  ai: {},
  motions: [],
  tasks: [],
  surveillance: { armed: false, patrol_active: false, privacy_shutter: false, source: "mock" },
  survEvents: [],
  wake: { wake_word: "小飛俠", is_awake: false, require_wake_word: true },
  handsfree: { enabled: false, running: false, state: "off", sensitivity: "normal", last_heard: "" },
  eye_led: { on: true, r: 0, g: 65, b: 100, hex: "#00a6ff", mode: "solid", preset: "cyan" },
  health: {},
  diagnostics: { running: false, progress: 0, total: 9, overall: "idle", summary_yue: "", items: [] },
  wakeListenerActive: false,
  wakeRecog: null,
  draftTaskSteps: [
    { type: "display", expression: "happy" },
    { type: "speak", text: "哈囉！呢個係我新學嘅任務！" },
    { type: "motion", motion_id: "wave_hello" },
  ],
  draftKeyframes: [],
  recorder: null,
  audioChunks: [],
};

const EXPRESSIONS = {
  neutral:   { icon: "😊", label: "NEUTRAL",   mouth: "M-6,36 Q0,43 6,36 Z" },
  happy:     { icon: "😄", label: "HAPPY",     mouth: "M-9,35 Q0,46 9,35 Z" },
  excited:   { icon: "🤩", label: "EXCITED",   mouth: "M-11,34 Q0,48 11,34 Z" },
  thinking:  { icon: "🤔", label: "THINKING",  mouth: "M-5,38 Q0,36 5,38" },
  listening: { icon: "👂", label: "LISTENING", mouth: "M-6,37 Q0,42 6,37 Z" },
  wave:      { icon: "👋", label: "WAVE",      mouth: "M-9,35 Q0,46 9,35 Z" },
  sleepy:    { icon: "😴", label: "SLEEPY",    mouth: "M-4,38 Q0,40 4,38" },
};

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 2800);
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && !url.startsWith("/api/auth/")) {
    showAuthGate(false);
  }
  if (!res.ok) {
    throw new Error(typeof data.error === "string" ? data.error : JSON.stringify(data.error || res.statusText));
  }
  return data;
}

let _authSetupMode = false;
let _wsInstance = null;

function showAuthGate(isSetup) {
  _authSetupMode = isSetup;
  const ov = document.getElementById("authOverlay");
  document.getElementById("authTitle").textContent = isSetup
    ? "🔐 First-Time Setup — Create Admin Password"
    : "🔒 ATOM Studio Admin Login";
  document.getElementById("authSubtitle").textContent = isSetup
    ? "Create an admin password to protect Astro Boy's settings, tasks, and servo controls."
    : "Enter your administrator password to control Astro Boy or edit tasks.";
  document.getElementById("authSubmitBtn").textContent = isSetup ? "Set Password & Enter" : "Unlock ATOM Studio";
  document.getElementById("authConfirmWrap").classList.toggle("hidden", !isSetup);
  document.getElementById("authError").textContent = "";
  document.getElementById("authPasswordInput").value = "";
  document.getElementById("authConfirmInput").value = "";
  ov.classList.remove("hidden");
  setTimeout(() => document.getElementById("authPasswordInput").focus(), 50);
}

function hideAuthGate() {
  document.getElementById("authOverlay").classList.add("hidden");
}

let _audioCtx = null;
let _activeAudioSource = null;

function getAudioContext() {
  if (!_audioCtx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (AC) _audioCtx = new AC();
  }
  if (_audioCtx && _audioCtx.state === "suspended") {
    _audioCtx.resume().catch(() => {});
  }
  return _audioCtx;
}

function playRobotChirp(style = "boy_robot") {
  if (style === "natural" || style === "boy_natural") return;
  const ctx = getAudioContext();
  if (!ctx) return;
  const now = ctx.currentTime;
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = style === "heavy_robot" ? "sawtooth" : "triangle";
  osc.frequency.setValueAtTime(style === "heavy_robot" ? 420 : 780, now);
  osc.frequency.exponentialRampToValueAtTime(style === "heavy_robot" ? 880 : 1480, now + 0.065);
  osc.frequency.exponentialRampToValueAtTime(style === "heavy_robot" ? 560 : 1080, now + 0.12);
  gain.gain.setValueAtTime(0.001, now);
  gain.gain.linearRampToValueAtTime(0.075, now + 0.015);
  gain.gain.exponentialRampToValueAtTime(0.001, now + 0.13);
  osc.connect(gain);
  gain.connect(ctx.destination);
  osc.start(now);
  osc.stop(now + 0.14);
}

async function playRobotAudioUrl(url, style = "boy_robot") {
  const ctx = getAudioContext();
  if (!ctx) {
    const fallback = new Audio(url);
    fallback.play().catch(() => {});
    return;
  }
  if (_activeAudioSource) {
    try { _activeAudioSource.stop(); } catch (_) {}
    _activeAudioSource = null;
  }

  const resp = await fetch(url);
  const arrBuf = await resp.arrayBuffer();
  const audioBuf = await ctx.decodeAudioData(arrBuf);

  playRobotChirp(style);

  const src = ctx.createBufferSource();
  src.buffer = audioBuf;
  _activeAudioSource = src;

  if (style === "natural" || style === "boy_natural") {
    src.playbackRate.value = style === "boy_natural" ? 1.06 : 1.0;
    src.connect(ctx.destination);
    src.start(ctx.currentTime + 0.02);
    return;
  }

  const isHeavy = style === "heavy_robot";
  const isBoyMale = style === "boy_male_robot";
  // Youthful little-boy Astro Boy pitch lift
  src.playbackRate.value = isHeavy ? 0.96 : isBoyMale ? 1.18 : 1.11;

  // 1. Robot speaker EQ (bright little-boy robot presence)
  const hp = ctx.createBiquadFilter();
  hp.type = "highpass";
  hp.frequency.value = isHeavy ? 220 : 320;

  const mid = ctx.createBiquadFilter();
  mid.type = "peaking";
  mid.frequency.value = isHeavy ? 1400 : 2250;
  mid.Q.value = 1.5;
  mid.gain.value = isHeavy ? 6.5 : 4.5;

  const lp = ctx.createBiquadFilter();
  lp.type = "lowpass";
  lp.frequency.value = isHeavy ? 3600 : 4800;

  // 2. Crisp metallic comb resonator (short delay = bright cute Astro Boy robot sheen)
  const combDelay = ctx.createDelay(0.05);
  combDelay.delayTime.value = isHeavy ? 0.0145 : 0.0088;
  const combFeedback = ctx.createGain();
  combFeedback.gain.value = isHeavy ? 0.52 : 0.34;
  const combWet = ctx.createGain();
  combWet.gain.value = isHeavy ? 0.65 : 0.42;

  // 3. Gentle ring modulator (keeps Cantonese tones natural & clear)
  const ringCarrier = ctx.createOscillator();
  ringCarrier.type = "sine";
  ringCarrier.frequency.value = isHeavy ? 44 : 74;
  const ringDepth = ctx.createGain();
  ringDepth.gain.value = isHeavy ? 0.42 : 0.20;
  const ringBase = ctx.createGain();
  ringBase.gain.value = 1.0;

  const dryGain = ctx.createGain();
  dryGain.gain.value = isHeavy ? 0.55 : 0.76;

  const master = ctx.createGain();
  master.gain.value = 1.15;

  src.connect(hp);
  hp.connect(mid);
  mid.connect(lp);

  lp.connect(ringBase);
  ringCarrier.connect(ringDepth);
  ringDepth.connect(ringBase.gain);
  ringBase.connect(dryGain);
  dryGain.connect(master);

  lp.connect(combDelay);
  combDelay.connect(combFeedback);
  combFeedback.connect(combDelay);
  combDelay.connect(combWet);
  combWet.connect(master);

  master.connect(ctx.destination);

  const startAt = ctx.currentTime + 0.11;
  ringCarrier.start(startAt);
  src.start(startAt);
  src.onended = () => {
    try { ringCarrier.stop(); } catch (_) {}
    if (_activeAudioSource === src) _activeAudioSource = null;
  };
}

function speakCantonese(text, ttsMeta = null) {
  if (!document.getElementById("autoSpeakToggle").checked) return;
  const style = (document.getElementById("voiceStyleSelect")?.value) || (ttsMeta?.dsp) || "boy_robot";

  if (ttsMeta && ttsMeta.mode === "audio_url" && ttsMeta.url) {
    playRobotAudioUrl(ttsMeta.url, style).catch(() => {
      const audio = new Audio(ttsMeta.url);
      audio.play().catch(() => {});
    });
    return;
  }
  if (!("speechSynthesis" in window) || !text) return;
  playRobotChirp(style);
  window.speechSynthesis.cancel();
  const utter = new SpeechSynthesisUtterance(text);
  utter.lang = "zh-HK";
  utter.rate = style === "heavy_robot" ? 0.98 : 1.12;
  utter.pitch = style === "heavy_robot" ? 0.75 : 1.65;
  const voices = window.speechSynthesis.getVoices();
  const yue = voices.find((v) => v.lang.toLowerCase().includes("hk") || v.lang.toLowerCase().includes("yue"));
  if (yue) utter.voice = yue;
  window.speechSynthesis.speak(utter);
}

function renderAvatar() {
  const p = state.pose;
  const hy = p.head_yaw || 0;
  const hp = p.head_pitch || 0;
  const head = document.getElementById("headGroup");
  // Subtle translate + tilt for yaw/pitch feel
  head.setAttribute("transform", `translate(${180 + hy * 0.25}, ${108 - hp * 0.22}) rotate(${hy * 0.22})`);

  // Right arm (viewer left): rests angled slightly outward like reference, lifts on pitch/roll
  const rsp = p.r_shoulder_pitch || 0;
  const rsr = p.r_shoulder_roll || 10;
  const rep = p.r_elbow_pitch || 15;
  const rArmAngle = Math.min(165, Math.max(-25, 10 + rsr * 0.75 + rsp * 0.85));
  document.getElementById("rightUpperArm").setAttribute("transform", `translate(131, 182) rotate(${rArmAngle})`);
  document.getElementById("rightForearm").setAttribute("transform", `translate(0, 28) rotate(${-(rep - 15) * 0.85})`);

  // Left arm (viewer right)
  const lsp = p.l_shoulder_pitch || 0;
  const lsr = p.l_shoulder_roll || 10;
  const lep = p.l_elbow_pitch || 15;
  const lArmAngle = -Math.min(165, Math.max(-25, 10 + lsr * 0.75 + lsp * 0.85));
  document.getElementById("leftUpperArm").setAttribute("transform", `translate(229, 182) rotate(${lArmAngle})`);
  document.getElementById("leftForearm").setAttribute("transform", `translate(0, 28) rotate(${(lep - 15) * 0.85})`);

  // Leg lock label
  const legLabel = document.getElementById("legLockLabel");
  if (state.safety.upper_body_only) {
    legLabel.textContent = "LEGS LOCKED (SEATED SAFE MODE)";
    legLabel.setAttribute("fill", "#4ade80");
  } else {
    const postureTag = state.safety.posture === "standing" ? "STANDING · TORQUE HELD" : "SEATED · READY TO STAND";
    legLabel.textContent = `LEGS UNLOCKED (${postureTag})`;
    legLabel.setAttribute("fill", "#f59e0b");
  }

  // Telemetry readout for upper body
  const grid = document.getElementById("telemetryGrid");
  const upperJoints = state.joints.filter((j) => j.region === "upper");
  grid.innerHTML = upperJoints
    .map((j) => `<div class="telemetry-item"><span>${j.name}</span><strong>${Number(p[j.name] ?? 0).toFixed(0)}°</strong></div>`)
    .join("");

  // Sync slider values without interrupting user drag
  state.joints.forEach((j) => {
    const input = document.getElementById(`slider-${j.name}`);
    const val = document.getElementById(`val-${j.name}`);
    if (input && document.activeElement !== input) {
      input.value = Number(p[j.name] ?? j.seated_deg);
    }
    if (val) val.textContent = `${Number(p[j.name] ?? j.seated_deg).toFixed(0)}°${state.safety.upper_body_only && j.region === "lower" ? " 🔒" : ""}`;
  });

  // Sync Surveillance Pan/Tilt sliders with live head pose
  const camYaw = document.getElementById("camYawSlider");
  const camPitch = document.getElementById("camPitchSlider");
  const camYawVal = document.getElementById("camYawVal");
  const camPitchVal = document.getElementById("camPitchVal");
  if (camYaw && document.activeElement !== camYaw) camYaw.value = Math.round(hy);
  if (camPitch && document.activeElement !== camPitch) camPitch.value = Math.round(hp);
  if (camYawVal) camYawVal.textContent = `${Math.round(hy)}°`;
  if (camPitchVal) camPitchVal.textContent = `${Math.round(hp)}°`;
}

function renderExpression(expr, caption) {
  const info = EXPRESSIONS[expr] || EXPRESSIONS.neutral;
  document.getElementById("chestIcon").textContent = info.icon;
  document.getElementById("chestState").textContent = info.label;
  document.getElementById("mouthPath").setAttribute("d", info.mouth);
  if (caption) {
    document.getElementById("speechBubble").textContent = caption;
  }
}

function renderStatusBar() {
  const drv = document.getElementById("driverBadge");
  drv.textContent = (state.driver.driver || "mock").toUpperCase();
  drv.className = `pill ${state.driver.driver === "vaio" ? "pill-ok" : "pill-info"}`;

  const AI_META = {
    openrouter: { label: "OPENROUTER", defaultModel: "meta/muse-ember-1.1:free", keyName: "OPENROUTER_API_KEY", url: "openrouter.ai/keys", cfgField: "openrouter_configured", mdlField: "openrouter_model" },
    deepseek:   { label: "DEEPSEEK",   defaultModel: "deepseek-chat",           keyName: "DEEPSEEK_API_KEY",   url: "platform.deepseek.com", cfgField: "deepseek_configured", mdlField: "deepseek_model" },
    grok:       { label: "GROK",       defaultModel: "grok-4-latest",           keyName: "XAI_API_KEY",        url: "console.x.ai",       cfgField: "grok_configured",     mdlField: "grok_model" },
    gemini:     { label: "GEMINI",     defaultModel: "gemini-3.5-flash-lite",   keyName: "GEMINI_API_KEY",     url: "aistudio.google.com", cfgField: "gemini_configured",   mdlField: "gemini_model" },
  };
  const ai = document.getElementById("aiBadge");
  const prov = (state.ai.provider || "gemini").toLowerCase();
  const meta = AI_META[prov] || AI_META.gemini;
  const provSel = document.getElementById("aiProviderSelect");
  const keyInput = document.getElementById("geminiKeyInput");
  const modelInput = document.getElementById("geminiModelInput");
  const hintEl = document.getElementById("aiKeyStatusHint");
  if (provSel && document.activeElement !== provSel) {
    provSel.value = prov;
  }
  if (keyInput) {
    keyInput.placeholder = state.ai[meta.cfgField]
      ? `${meta.keyName} saved (leave blank to keep, or paste new key)`
      : `Paste ${meta.keyName} (from ${meta.url})`;
  }
  if (state.ai.model && modelInput && document.activeElement !== modelInput) {
    modelInput.value = state.ai.model;
  }
  if (hintEl) {
    hintEl.textContent = [
      state.ai.openrouter_configured ? "✅ OpenRouter" : "○ OpenRouter",
      state.ai.deepseek_configured ? "✅ DeepSeek" : "○ DeepSeek",
      state.ai.grok_configured ? "✅ Grok" : "○ Grok",
      state.ai.gemini_configured ? "✅ Gemini" : "○ Gemini",
    ].join("  ·  ");
  }
  if (state.ai.configured) {
    ai.textContent = `${meta.label}: ${state.ai.model}`;
    ai.className = "pill pill-ok";
  } else {
    ai.textContent = `${meta.label}: OFFLINE MODE`;
    ai.className = "pill pill-warn";
  }

  const wb = document.getElementById("wakeBadge");
  if (wb && state.wake) {
    const ww = state.wake.wake_word || "小飛俠";
    if (state.wake.is_awake) {
      wb.textContent = `AWAKE: 「${ww}」`;
      wb.className = "pill pill-ok";
    } else {
      wb.textContent = `WAKE: 「${ww}」`;
      wb.className = "pill pill-info";
    }
  }

  document.getElementById("upperLockToggle").checked = !!state.safety.upper_body_only;
  const pct = Math.round((state.safety.speed_scale || 0.5) * 100);
  document.getElementById("speedSlider").value = pct;
  document.getElementById("speedValue").textContent = `${pct}%`;

  const estop = document.getElementById("estopBtn");
  if (state.safety.estop_active) {
    estop.textContent = "RESET E-STOP";
    estop.classList.add("active");
  } else {
    estop.textContent = "E-STOP";
    estop.classList.remove("active");
  }
}

function renderSliders() {
  const upperEl = document.getElementById("upperSliders");
  const lowerEl = document.getElementById("lowerSliders");
  const groups = { head: "Head (2 DOF)", right_arm: "Right Arm (3 DOF)", left_arm: "Left Arm (3 DOF)" };

  let upperHtml = "";
  for (const [grp, title] of Object.entries(groups)) {
    upperHtml += `<div class="joint-group-title">${title}</div>`;
    state.joints
      .filter((j) => j.group === grp)
      .forEach((j) => {
        const cur = Number(state.pose[j.name] ?? j.seated_deg);
        upperHtml += `
          <div class="slider-row">
            <div class="slider-top">
              <span>${j.label_yue} <small class="muted">(${j.name})</small></span>
              <strong id="val-${j.name}">${cur.toFixed(0)}°</strong>
            </div>
            <input type="range" id="slider-${j.name}" data-joint="${j.name}"
                   min="${j.min_deg}" max="${j.max_deg}" step="1" value="${cur}" />
          </div>`;
      });
  }
  upperEl.innerHTML = upperHtml;

  let lowerHtml = "";
  const lowerLocked = !!state.safety.upper_body_only;
  state.joints
    .filter((j) => j.region === "lower")
    .forEach((j) => {
      const cur = Number(state.pose[j.name] ?? j.seated_deg);
      if (lowerLocked) {
        lowerHtml += `
          <div class="slider-row">
            <div class="slider-top">
              <span>${j.label_yue} <small class="muted">(${j.name})</small></span>
              <strong id="val-${j.name}">${cur.toFixed(0)}° 🔒</strong>
            </div>
          </div>`;
      } else {
        lowerHtml += `
          <div class="slider-row">
            <div class="slider-top">
              <span>${j.label_yue} <small class="muted">(${j.name})</small></span>
              <strong id="val-${j.name}">${cur.toFixed(0)}°</strong>
            </div>
            <input type="range" id="slider-${j.name}" data-joint="${j.name}"
                   min="${j.min_deg}" max="${j.max_deg}" step="1" value="${cur}" />
          </div>`;
      }
    });
  lowerEl.innerHTML = lowerHtml;

  const bindSliderInputs = (container) => {
    container.querySelectorAll("input[data-joint]").forEach((inp) => {
      inp.addEventListener("input", async (e) => {
        const joint = e.target.dataset.joint;
        const val = parseFloat(e.target.value);
        document.getElementById(`val-${joint}`).textContent = `${val.toFixed(0)}°`;
        try {
          const res = await api("/api/pose", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ joints: { [joint]: val } }),
          });
          state.pose = res.pose;
          renderAvatar();
        } catch (err) {
          toast(err.message);
        }
      });
    });
  };
  bindSliderInputs(upperEl);
  bindSliderInputs(lowerEl);
}

// ---- TASK STUDIO ----

function renderTaskList() {
  const el = document.getElementById("taskList");
  if (!state.tasks.length) {
    el.innerHTML = `<p class="muted">No saved tasks yet.</p>`;
    return;
  }
  el.innerHTML = state.tasks
    .map(
      (t) => `
    <div class="list-item">
      <div>
        <strong>${t.name_yue || t.name} <span class="muted">(${t.id})</span></strong>
        <small>${t.description || ""}</small>
        <small>觸發詞: ${(t.triggers_yue || []).join(" · ") || "—"} · ${t.steps.length} steps</small>
      </div>
      <div class="btn-row">
        <button class="btn-accent" data-run-task="${t.id}">▶ Run</button>
        <button class="btn-small" data-edit-task="${t.id}">Edit</button>
        <button class="btn-danger" data-del-task="${t.id}">×</button>
      </div>
    </div>`
    )
    .join("");

  el.querySelectorAll("[data-run-task]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        toast(`Running task: ${btn.dataset.runTask}`);
        await api(`/api/tasks/${btn.dataset.runTask}/run`, { method: "POST" });
      } catch (err) {
        toast(err.message);
      }
    })
  );
  el.querySelectorAll("[data-edit-task]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const t = state.tasks.find((x) => x.id === btn.dataset.editTask);
      if (!t) return;
      document.getElementById("taskFormTitle").textContent = `Edit Task: ${t.id}`;
      document.getElementById("taskId").value = t.id;
      document.getElementById("taskName").value = t.name;
      document.getElementById("taskNameYue").value = t.name_yue || "";
      document.getElementById("taskDesc").value = t.description || "";
      document.getElementById("taskTriggers").value = (t.triggers_yue || []).join(", ");
      state.draftTaskSteps = JSON.parse(JSON.stringify(t.steps));
      renderTaskSteps();
    })
  );
  el.querySelectorAll("[data-del-task]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      await api(`/api/tasks/${btn.dataset.delTask}`, { method: "DELETE" });
      await refreshState();
      toast(`Deleted task ${btn.dataset.delTask}`);
    })
  );
}

function renderTaskSteps() {
  const el = document.getElementById("taskStepsList");
  const motionOpts = state.motions
    .map((m) => `<option value="${m.id}">${m.name_yue || m.name} (${m.id})</option>`)
    .join("");

  el.innerHTML = state.draftTaskSteps
    .map((s, idx) => {
      let fieldHtml = "";
      if (s.type === "speak") {
        fieldHtml = `<input type="text" data-step-idx="${idx}" data-field="text" value="${(s.text || "").replace(/"/g, "&quot;")}" placeholder="輸入阿童木要講嘅廣東話..." />`;
      } else if (s.type === "motion") {
        fieldHtml = `<select data-step-idx="${idx}" data-field="motion_id">${motionOpts}</select>`;
      } else if (s.type === "eye_light") {
        const isOn = s.on !== false;
        const hx = s.hex || "#00e5ff";
        const md = s.mode || "solid";
        fieldHtml = `
          <label class="inline-check" style="font-size:12px;">
            <input type="checkbox" data-step-idx="${idx}" data-field="on" ${isOn ? "checked" : ""} /> ON
          </label>
          <input type="color" data-step-idx="${idx}" data-field="hex" value="${hx}" />
          <select data-step-idx="${idx}" data-field="mode" style="max-width:115px;">
            <option value="solid" ${md === "solid" ? "selected" : ""}>Solid 常亮</option>
            <option value="blink" ${md === "blink" ? "selected" : ""}>Blink 閃爍</option>
            <option value="rainbow" ${md === "rainbow" ? "selected" : ""}>Rainbow 彩虹</option>
          </select>`;
      } else if (s.type === "display") {
        const exprOpts = Object.keys(EXPRESSIONS)
          .map((e) => `<option value="${e}" ${s.expression === e ? "selected" : ""}>${EXPRESSIONS[e].icon} ${e}</option>`)
          .join("");
        fieldHtml = `<select data-step-idx="${idx}" data-field="expression">${exprOpts}</select>`;
      } else {
        fieldHtml = `<input type="number" data-step-idx="${idx}" data-field="duration_ms" min="100" max="15000" step="100" value="${s.duration_ms || 500}" /> <span class="muted">ms</span>`;
      }
      return `
        <div class="step-row">
          <span class="step-tag">${idx + 1}. ${s.type}</span>
          ${fieldHtml}
          <button class="btn-danger" data-rm-step="${idx}">×</button>
        </div>`;
    })
    .join("");

  // Set selected motion value
  state.draftTaskSteps.forEach((s, idx) => {
    if (s.type === "motion") {
      const sel = el.querySelector(`select[data-step-idx="${idx}"]`);
      if (sel && s.motion_id) sel.value = s.motion_id;
    }
  });

  el.querySelectorAll("[data-step-idx]").forEach((inp) => {
    inp.addEventListener("change", (e) => {
      const i = parseInt(e.target.dataset.stepIdx, 10);
      const f = e.target.dataset.field;
      if (f === "duration_ms") {
        state.draftTaskSteps[i][f] = parseInt(e.target.value, 10);
      } else if (f === "on") {
        state.draftTaskSteps[i][f] = !!e.target.checked;
      } else {
        state.draftTaskSteps[i][f] = e.target.value;
      }
    });
  });
  el.querySelectorAll("[data-rm-step]").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.draftTaskSteps.splice(parseInt(btn.dataset.rmStep, 10), 1);
      renderTaskSteps();
    })
  );
}

async function saveTaskFromForm(runAfter = false) {
  const id = document.getElementById("taskId").value.trim().toLowerCase();
  const name = document.getElementById("taskName").value.trim() || id;
  const name_yue = document.getElementById("taskNameYue").value.trim();
  const description = document.getElementById("taskDesc").value.trim();
  const triggers_yue = document
    .getElementById("taskTriggers")
    .value.split(/[,，]/)
    .map((x) => x.trim())
    .filter(Boolean);

  if (!id) {
    toast("Please enter a lowercase Task ID (e.g. morning_stretch)");
    return;
  }
  if (!state.draftTaskSteps.length) {
    toast("Add at least one step first.");
    return;
  }
  try {
    await api("/api/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, name, name_yue, description, triggers_yue, steps: state.draftTaskSteps }),
    });
    await refreshState();
    toast(`Saved task "${id}"`);
    if (runAfter) {
      await api(`/api/tasks/${id}/run`, { method: "POST" });
    }
  } catch (err) {
    toast(err.message);
  }
}

// ---- ACTION TEACHER ----

function renderMotionList() {
  const el = document.getElementById("motionList");
  el.innerHTML = state.motions
    .map(
      (m) => `
    <div class="list-item">
      <div>
        <strong>${m.name_yue || m.name} <span class="muted">(${m.id})</span></strong>
        <small>${m.keyframes.length} keyframes · ${m.description || ""}</small>
      </div>
      <div class="btn-row">
        <button class="btn-accent" data-play-motion="${m.id}">▶ Play</button>
        <button class="btn-small" data-edit-motion="${m.id}">Edit</button>
        <button class="btn-danger" data-del-motion="${m.id}">×</button>
      </div>
    </div>`
    )
    .join("");

  el.querySelectorAll("[data-play-motion]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      try {
        await api(`/api/motions/${btn.dataset.playMotion}/play`, { method: "POST" });
      } catch (err) {
        toast(err.message);
      }
    })
  );
  el.querySelectorAll("[data-edit-motion]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const m = state.motions.find((x) => x.id === btn.dataset.editMotion);
      if (!m) return;
      document.getElementById("motionId").value = m.id;
      document.getElementById("motionName").value = m.name;
      document.getElementById("motionNameYue").value = m.name_yue || "";
      document.getElementById("motionDesc").value = m.description || "";
      const me = m.eye_light || { on: true, hex: "#00e5ff", mode: "solid" };
      const mOn = document.getElementById("motionEyeOnCheck");
      const mCol = document.getElementById("motionEyeColor");
      const mMd = document.getElementById("motionEyeMode");
      if (mOn) mOn.checked = me.on !== false;
      if (mCol && me.hex) mCol.value = me.hex;
      if (mMd && me.mode) mMd.value = me.mode;
      state.draftKeyframes = JSON.parse(JSON.stringify(m.keyframes));
      renderKeyframes();
    })
  );
  el.querySelectorAll("[data-del-motion]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      await api(`/api/motions/${btn.dataset.delMotion}`, { method: "DELETE" });
      await refreshState();
      toast(`Deleted action ${btn.dataset.delMotion}`);
    })
  );
}

function renderKeyframes() {
  const el = document.getElementById("keyframeList");
  if (!state.draftKeyframes.length) {
    el.innerHTML = `<p class="muted">Move the upper-body sliders &amp; pick an Eye Light color on the left, then click <strong>+ Capture Keyframe</strong>.</p>`;
    return;
  }
  el.innerHTML = state.draftKeyframes
    .map((kf, i) => {
      const ke = kf.eye_light || { on: true, hex: "#00e5ff", mode: "solid" };
      const kOn = ke.on !== false;
      const kHex = ke.hex || "#00e5ff";
      const kMode = ke.mode || "solid";
      return `
    <div class="step-row">
      <span class="step-tag">KF ${i + 1}</span>
      <input type="number" data-kf-idx="${i}" data-kf-field="duration_ms" min="100" max="5000" step="50" value="${kf.duration_ms}" style="max-width:80px" />
      <span class="muted">ms</span>
      <span class="kf-eye-pill" title="Keyframe Eye Light &amp; Color">
        <input type="checkbox" data-kf-idx="${i}" data-kf-field="eye_on" ${kOn ? "checked" : ""} />
        <input type="color" data-kf-idx="${i}" data-kf-field="eye_hex" value="${kHex}" />
        <select data-kf-idx="${i}" data-kf-field="eye_mode" style="font-size:11px;padding:1px 3px;">
          <option value="solid" ${kMode === "solid" ? "selected" : ""}>Solid</option>
          <option value="blink" ${kMode === "blink" ? "selected" : ""}>Blink</option>
          <option value="rainbow" ${kMode === "rainbow" ? "selected" : ""}>Rainbow</option>
        </select>
      </span>
      <input type="text" data-kf-idx="${i}" data-kf-field="note" value="${(kf.note || "").replace(/"/g, "&quot;")}" placeholder="Note (e.g. Raise arm)" />
      <button class="btn-small" data-preview-kf="${i}">Preview</button>
      <button class="btn-danger" data-rm-kf="${i}">×</button>
    </div>`;
    })
    .join("");

  el.querySelectorAll("[data-kf-idx]").forEach((inp) =>
    inp.addEventListener("change", (e) => {
      const i = parseInt(e.target.dataset.kfIdx, 10);
      const f = e.target.dataset.kfField;
      const kf = state.draftKeyframes[i];
      if (f === "duration_ms") {
        kf.duration_ms = parseInt(e.target.value, 10);
      } else if (f === "eye_on" || f === "eye_hex" || f === "eye_mode") {
        if (!kf.eye_light) kf.eye_light = { on: true, hex: "#00e5ff", mode: "solid" };
        if (f === "eye_on") kf.eye_light.on = !!e.target.checked;
        if (f === "eye_hex") kf.eye_light.hex = e.target.value;
        if (f === "eye_mode") kf.eye_light.mode = e.target.value;
      } else {
        kf[f] = e.target.value;
      }
    })
  );
  el.querySelectorAll("[data-preview-kf]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const kf = state.draftKeyframes[parseInt(btn.dataset.previewKf, 10)];
      if (kf.eye_light) {
        await api("/api/eye-light", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(kf.eye_light),
        }).catch(() => {});
      }
      await api("/api/pose", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ joints: kf.joints }),
      });
    })
  );
  el.querySelectorAll("[data-rm-kf]").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.draftKeyframes.splice(parseInt(btn.dataset.rmKf, 10), 1);
      renderKeyframes();
    })
  );
}

async function saveMotionFromForm(playAfter = false) {
  const id = document.getElementById("motionId").value.trim().toLowerCase();
  const name = document.getElementById("motionName").value.trim() || id;
  const name_yue = document.getElementById("motionNameYue").value.trim();
  const description = document.getElementById("motionDesc").value.trim();
  const eye_light = {
    on: document.getElementById("motionEyeOnCheck")?.checked ?? true,
    hex: document.getElementById("motionEyeColor")?.value || "#00e5ff",
    mode: document.getElementById("motionEyeMode")?.value || "solid",
  };
  if (!id || !state.draftKeyframes.length) {
    toast("Enter an Action ID and capture at least 1 keyframe.");
    return;
  }
  try {
    await api("/api/motions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id,
        name,
        name_yue,
        description,
        upper_body_only: true,
        eye_light,
        keyframes: state.draftKeyframes,
      }),
    });
    await refreshState();
    toast(`Saved action "${id}"`);
    if (playAfter) {
      await api(`/api/motions/${id}/play`, { method: "POST" });
    }
  } catch (err) {
    toast(err.message);
  }
}

// ---- CANTONESE GEMINI AI ----

function appendChat(role, text, toolEvents = []) {
  const log = document.getElementById("chatLog");
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  div.textContent = text;
  if (toolEvents && toolEvents.length) {
    const meta = document.createElement("div");
    meta.className = "tools-meta";
    meta.textContent = "Tools: " + toolEvents.map((e) => e.tool).join(", ");
    div.appendChild(meta);
  }
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
}

async function sendCantoneseText(text, enforceWake = false) {
  const clean = text.trim();
  if (!clean) return;
  if (!enforceWake) {
    appendChat("user", clean);
    document.getElementById("chatInput").value = "";
  }
  document.getElementById("micStatus").textContent = enforceWake
    ? `Heard: "${clean}"`
    : "Gemini thinking...";
  try {
    const res = await api("/api/ai/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: clean, enforce_wake: enforceWake }),
    });
    if (res.wake) {
      state.wake = res.wake;
      renderStatusBar();
    }
    if (res.action === "ignored") {
      document.getElementById("micStatus").textContent =
        `待機中（聽到「${clean}」，未講「${state.wake.wake_word || "小飛俠"}」）`;
      return;
    }
    if (enforceWake) appendChat("user", `🎙️ ${clean}`);
    appendChat("bot", res.reply_yue, res.tool_events);
    speakCantonese(res.reply_yue, res.tts);
    await refreshState();
  } catch (err) {
    appendChat("bot", `出錯: ${err.message}`);
  } finally {
    if (!state.wakeListenerActive) {
      document.getElementById("micStatus").textContent = "Ready";
    }
  }
}

function renderHandsfreeStatus() {
  const hf = state.handsfree || {};
  const btn = document.getElementById("wakeListenBtn");
  const sel = document.getElementById("hfSensitivitySelect");
  const statusEl = document.getElementById("micStatus");
  if (sel && hf.sensitivity) sel.value = hf.sensitivity;
  if (btn) {
    if (hf.enabled) {
      btn.classList.add("recording");
      btn.textContent = "👂 ATOM Always-On:「小飛俠」ON";
    } else {
      btn.classList.remove("recording");
      btn.textContent = "👂 Always Listen:「小飛俠」";
    }
  }
  if (statusEl && hf.enabled) {
    const map = {
      listening: "👂 機身咪免提監聽中：隨時叫「小飛俠」喚醒我！",
      hearing: "🎙️ 聽到人聲，收音中...",
      transcribing: "🧠 識別廣東話語音中...",
      speaking: "🔊 小飛俠講緊嘢（暫停收音防回音）",
      paused_media: "🎵 播放媒體中（暫停收音）",
      off: "免提監聽已關閉",
    };
    let txt = map[hf.state] || "👂 免提監聽中";
    if (hf.last_heard) txt += ` · 上次聽到：「${hf.last_heard}」`;
    statusEl.textContent = txt;
  }
}

async function toggleAlwaysWakeListener() {
  // On standalone ATOM, toggle ATOM's own built-in always-on USB mic 「小飛俠」 listener (works 24/7 with no browser!)
  if (state.driver && state.driver.driver === "atom_standalone") {
    const want = !(state.handsfree && state.handsfree.enabled);
    const sens = document.getElementById("hfSensitivitySelect")?.value || "normal";
    try {
      state.handsfree = await api("/api/voice/handsfree", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: want, sensitivity: sens, persist: true }),
      });
      renderHandsfreeStatus();
      toast(want ? "ATOM 機身免提「小飛俠」監聽已開啟！" : "ATOM 機身免提監聽已暫停");
    } catch (err) {
      toast(err.message);
    }
    return;
  }

  const btn = document.getElementById("wakeListenBtn");
  if (state.wakeListenerActive) {
    state.wakeListenerActive = false;
    if (state.wakeRecog) {
      try { state.wakeRecog.stop(); } catch (_) {}
      state.wakeRecog = null;
    }
    btn.classList.remove("recording");
    btn.textContent = "👂 Always Listen:「小飛俠」";
    document.getElementById("micStatus").textContent = "Wake listener stopped";
    return;
  }

  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR || !window.isSecureContext) {
    toast("Browser mic is blocked on plain HTTP LAN IP — use 🤖 ATOM Mic (4s) to talk directly to ATOM!");
    return;
  }

  state.wakeListenerActive = true;
  btn.classList.add("recording");
  btn.textContent = "⏹ Listening for「小飛俠」...";
  document.getElementById("micStatus").textContent = "免提聆聽中：隨時講「小飛俠」喚醒我！";

  const startLoop = () => {
    if (!state.wakeListenerActive) return;
    const recog = new SR();
    recog.lang = "zh-HK";
    recog.continuous = true;
    recog.interimResults = false;
    state.wakeRecog = recog;

    recog.onresult = (ev) => {
      const latest = ev.results[ev.results.length - 1];
      if (!latest || !latest.isFinal) return;
      const transcript = latest[0].transcript.trim();
      if (!transcript) return;
      const reqWake = document.getElementById("requireWakeToggle")?.checked ?? true;
      sendCantoneseText(transcript, reqWake);
    };
    recog.onerror = (ev) => {
      if (ev.error === "not-allowed") {
        toast("Microphone permission denied.");
        toggleAlwaysWakeListener();
      }
    };
    recog.onend = () => {
      if (state.wakeListenerActive) {
        setTimeout(startLoop, 350);
      }
    };
    try { recog.start(); } catch (_) {}
  };
  startLoop();
}

async function listenOnRobotMic() {
  const btn = document.getElementById("robotMicBtn");
  if (!btn || btn.disabled) return;
  btn.disabled = true;
  btn.classList.add("recording");
  btn.textContent = "👂 ATOM Listening (4s)...";
  document.getElementById("micStatus").textContent = "ATOM 機身咪高峰收音中 (4秒)... 請講廣東話！";
  try {
    const res = await api("/api/ai/listen-robot-mic", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seconds: 4 }),
    });
    appendChat("user", res.transcript_yue ? `🤖🎙️ ${res.transcript_yue}` : "🤖🎙️ [ATOM 機身咪高峰廣東話語音]");
    appendChat("bot", res.reply_yue, res.tool_events);
    speakCantonese(res.reply_yue, res.tts);
    await refreshState();
  } catch (err) {
    appendChat("bot", `機身咪高峰收音出錯: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.classList.remove("recording");
    btn.textContent = "🤖 ATOM Mic (4s)";
    document.getElementById("micStatus").textContent = "Ready";
  }
}

async function toggleGeminiRecording() {
  const btn = document.getElementById("geminiMicBtn");
  if (state.recorder && state.recorder.state === "recording") {
    state.recorder.stop();
    btn.classList.remove("recording");
    btn.textContent = "🎙️ Record 廣東話 (Gemini)";
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    toast("Browser mic requires HTTPS — click 🤖 ATOM Mic (4s) to use ATOM's built-in microphone!");
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    state.audioChunks = [];
    const mime = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "audio/ogg";
    const rec = new MediaRecorder(stream, { mimeType: mime });
    state.recorder = rec;
    rec.ondataavailable = (ev) => {
      if (ev.data.size > 0) state.audioChunks.push(ev.data);
    };
    rec.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(state.audioChunks, { type: mime });
      appendChat("user", "🎙️ [廣東話語音訊息]");
      document.getElementById("micStatus").textContent = "Sending Cantonese audio to Gemini...";
      try {
        const res = await fetch("/api/ai/voice", {
          method: "POST",
          headers: { "Content-Type": mime },
          body: blob,
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Voice request failed");
        appendChat("bot", data.reply_yue, data.tool_events);
        speakCantonese(data.reply_yue, data.tts);
        await refreshState();
      } catch (err) {
        appendChat("bot", `語音處理出錯: ${err.message}`);
      } finally {
        document.getElementById("micStatus").textContent = "Ready";
      }
    };
    rec.start();
    btn.classList.add("recording");
    btn.textContent = "⏹ Stop & Send 廣東話";
    document.getElementById("micStatus").textContent = "Listening in Cantonese...";
  } catch (err) {
    toast("Microphone permission needed: " + err.message);
  }
}

function startBrowserCantoneseDictation() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    toast("Browser SpeechRecognition not supported here; use Record 廣東話 (Gemini).");
    return;
  }
  const recog = new SR();
  recog.lang = "zh-HK";
  recog.interimResults = false;
  document.getElementById("micStatus").textContent = "聆聽廣東話中 (zh-HK)...";
  recog.onresult = (ev) => {
    const transcript = ev.results[0][0].transcript;
    sendCantoneseText(transcript);
  };
  recog.onerror = (ev) => {
    document.getElementById("micStatus").textContent = `Mic error: ${ev.error}`;
  };
  recog.onend = () => {
    if (document.getElementById("micStatus").textContent.startsWith("聆聽")) {
      document.getElementById("micStatus").textContent = "Ready";
    }
  };
  recog.start();
}

// ---- WEBSOCKET & INIT ----

function connectWS() {
  if (_wsInstance && _wsInstance.readyState <= 1) return;
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/ws`);
  _wsInstance = ws;
  const wsEl = document.getElementById("wsStatus");
  ws.onopen = () => { wsEl.textContent = "● Live 50 Hz"; };
  ws.onclose = (ev) => {
    _wsInstance = null;
    if (ev.code === 1008) {
      wsEl.textContent = "🔒 Locked";
      return;
    }
    wsEl.textContent = "○ Reconnecting...";
    setTimeout(connectWS, 1500);
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.pose) {
      state.pose = msg.pose;
      renderAvatar();
    }
    if (msg.safety) {
      state.safety = msg.safety;
      renderStatusBar();
    }
    if (msg.expression || msg.speech_caption) {
      renderExpression(msg.expression || "neutral", msg.speech_caption);
    }
    if (msg.type === "speak" && msg.text) {
      speakCantonese(msg.text, msg.audio);
    }
    if (msg.surveillance) {
      state.surveillance = msg.surveillance;
      renderSurveillanceStatus();
    }
    if (msg.wake) {
      state.wake = msg.wake;
      renderStatusBar();
    }
    if (msg.handsfree) {
      state.handsfree = msg.handsfree;
      renderHandsfreeStatus();
    }
    if (msg.eye_led) {
      state.eye_led = msg.eye_led;
      renderEyeLight();
    }
    if (msg.health) {
      state.health = msg.health;
      renderHealthBar();
    }
    if (msg.type === "diagnostics" && msg.diagnostics) {
      state.diagnostics = msg.diagnostics;
      renderDiagnostics();
    }
    if (msg.type === "handsfree_turn") {
      if (msg.heard) appendChat("user", `👂🎙️ ${msg.heard}`);
      if (msg.reply_yue) appendChat("bot", msg.reply_yue, msg.tool_events || []);
    }
    if (msg.type === "surveillance_event") {
      refreshSurveillanceEvents();
    }
    if (msg.type === "media") {
      updateMediaNowPlaying(msg.media);
    }
  };
}

function updateMediaNowPlaying(np) {
  const el = document.getElementById("mediaNowPlaying");
  if (!el) return;
  if (np && np.title) {
    el.textContent = `▶ Playing (${(np.kind || "media").toUpperCase()}): ${np.title}`;
    el.style.color = "#4ade80";
  } else {
    el.textContent = "Idle — pick any original factory dance, song, or 1980s Astro Boy video below!";
    el.style.color = "";
  }
}

async function refreshFactoryMedia() {
  try {
    const data = await api("/api/media/catalog");
    updateMediaNowPlaying(data.now_playing);

    const dEl = document.getElementById("factoryDanceList");
    if (dEl) {
      dEl.innerHTML = (data.dances || [])
        .map(
          (d) => `
        <div class="list-item">
          <div>
            <strong>${d.title_yue}</strong>
            <small>${d.title} · ${d.duration_label}${d.has_video ? " · 📺 +Chest Video" : ""}</small>
          </div>
          <button class="btn-accent" data-play-dance="${d.id}">💃 Dance</button>
        </div>`
        )
        .join("") || `<p class="muted">No factory dances found.</p>`;
      dEl.querySelectorAll("[data-play-dance]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          try {
            const res = await api(`/api/media/dance/${btn.dataset.playDance}`, { method: "POST" });
            updateMediaNowPlaying(res.now_playing);
            toast(`Dancing: ${res.now_playing?.title || btn.dataset.playDance}`);
          } catch (e) { toast(e.message); }
        })
      );
    }

    const vEl = document.getElementById("factoryVideoList");
    if (vEl) {
      vEl.innerHTML = (data.videos || [])
        .map(
          (v) => `
        <div class="list-item">
          <div>
            <strong>${v.title_yue}</strong>
            <small>${v.title} · ${v.duration_label}</small>
          </div>
          <div class="btn-row">
            <button class="btn-primary" data-play-video="${v.id}">📺 Chest</button>
            <button class="btn-small" data-preview-video="${v.stream_url}">🌐 View</button>
          </div>
        </div>`
        )
        .join("") || `<p class="muted">No factory videos found.</p>`;
      vEl.querySelectorAll("[data-play-video]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          try {
            const res = await api(`/api/media/video/${btn.dataset.playVideo}`, { method: "POST" });
            updateMediaNowPlaying(res.now_playing);
            toast(`Playing on ATOM chest screen: ${res.now_playing?.title || btn.dataset.playVideo}`);
          } catch (e) { toast(e.message); }
        })
      );
      vEl.querySelectorAll("[data-preview-video]").forEach((btn) =>
        btn.addEventListener("click", () => {
          const wrap = document.getElementById("browserVideoWrap");
          const vid = document.getElementById("browserVideoPlayer");
          if (wrap && vid) {
            wrap.classList.remove("hidden");
            vid.src = btn.dataset.previewVideo;
            vid.play().catch(() => {});
          }
        })
      );
    }

    const sEl = document.getElementById("factorySongList");
    if (sEl) {
      sEl.innerHTML = (data.songs || [])
        .map(
          (s) => `
        <div class="list-item">
          <div>
            <strong>${s.title_yue}</strong>
            <small>${s.title}</small>
          </div>
          <button class="btn-secondary" data-play-song="${s.id}">🔊 Play</button>
        </div>`
        )
        .join("") || `<p class="muted">No factory songs found.</p>`;
      sEl.querySelectorAll("[data-play-song]").forEach((btn) =>
        btn.addEventListener("click", async () => {
          try {
            const res = await api(`/api/media/music/${btn.dataset.playSong}`, { method: "POST" });
            updateMediaNowPlaying(res.now_playing);
            toast(`Playing song: ${res.now_playing?.title || btn.dataset.playSong}`);
          } catch (e) { toast(e.message); }
        })
      );
    }
  } catch (_) {}
}

function renderSurveillanceStatus() {
  const s = state.surveillance || {};
  const armed = document.getElementById("survArmedToggle");
  const priv = document.getElementById("survPrivacyToggle");
  const src = document.getElementById("camSourceSelect");
  const rurl = document.getElementById("camRemoteUrl");
  const pbtn = document.getElementById("camPatrolBtn");
  if (armed) armed.checked = !!s.armed;
  if (priv) priv.checked = !!s.privacy_shutter;
  if (src && s.source) src.value = s.source;
  if (rurl && document.activeElement !== rurl) rurl.value = s.remote_snapshot_url || "";
  if (pbtn) pbtn.textContent = s.patrol_active ? "⏹ Stop Auto-Patrol" : "🔄 Start Auto-Patrol";

  const mBadge = document.getElementById("motionStatusBadge");
  if (mBadge) {
    mBadge.textContent = s.armed
      ? `🔴 ARMED (Motion ${s.last_motion_score ?? 0}%)`
      : "Standby (Arm Surveillance to enable auto motion alerts)";
    mBadge.style.color = s.armed ? "#f87171" : "";
  }
  const al = s.alerts || {};
  const ms = document.getElementById("motionSensSelect");
  const mc = document.getElementById("motionCooldownInput");
  const vm = document.getElementById("visionModelInput");
  const ad = document.getElementById("alertAiDescribeToggle");
  const asil = document.getElementById("alertSilentToggle");
  if (ms && al.motion_sensitivity) ms.value = al.motion_sensitivity;
  if (mc && al.motion_cooldown_sec && document.activeElement !== mc) mc.value = al.motion_cooldown_sec;
  if (vm && al.vision_model && document.activeElement !== vm) vm.value = al.vision_model;
  if (ad && typeof al.alert_ai_describe === "boolean") ad.checked = al.alert_ai_describe;
  if (asil && typeof al.alert_silent === "boolean") asil.checked = al.alert_silent;

  const tgB = document.getElementById("tgCfgBadge");
  const emB = document.getElementById("emailCfgBadge");
  if (tgB) tgB.textContent = al.telegram_configured ? "✓ Configured" : "(Not configured)";
  if (emB) emB.textContent = al.email_configured ? "✓ Configured" : "(Not configured)";

  const tgC = document.getElementById("tgChatIdInput");
  const eSmtp = document.getElementById("emailSmtpInput");
  const ePort = document.getElementById("emailPortInput");
  const eUsr = document.getElementById("emailUserInput");
  const eTo = document.getElementById("emailToInput");
  if (tgC && al.telegram_chat_id && document.activeElement !== tgC) tgC.value = al.telegram_chat_id;
  if (eSmtp && al.alert_email_smtp && document.activeElement !== eSmtp) eSmtp.value = al.alert_email_smtp;
  if (ePort && al.alert_email_port && document.activeElement !== ePort) ePort.value = al.alert_email_port;
  if (eUsr && al.alert_email_user && document.activeElement !== eUsr) eUsr.value = al.alert_email_user;
  if (eTo && al.alert_email_to && document.activeElement !== eTo) eTo.value = al.alert_email_to;

  const lastHint = document.getElementById("alertLastResultHint");
  const lr = al.last_alert_result || {};
  if (lastHint && lr.timestamp) {
    const tgSt = lr.telegram?.sent ? "Telegram ✓" : (lr.telegram?.error ? `Telegram ERR: ${lr.telegram.error}` : "Telegram off");
    const emSt = lr.email?.sent ? "Email ✓" : (lr.email?.error ? `Email ERR: ${lr.email.error}` : "Email off");
    lastHint.textContent = `Last alert (${lr.timestamp}): ${tgSt} · ${emSt}`;
  }
}

function renderDiagnostics() {
  const d = state.diagnostics || { running: false, progress: 0, total: 9, overall: "idle", summary_yue: "", items: [] };
  const bar = document.getElementById("diagProgBar");
  const sum = document.getElementById("diagSummaryText");
  const list = document.getElementById("diagItemsList");
  const runBtn = document.getElementById("runDiagAgainBtn");
  const pct = Math.min(100, Math.round(((d.progress || 0) * 100) / Math.max(1, d.total || 9)));
  if (bar) bar.style.width = `${pct}%`;
  if (sum) {
    sum.textContent = d.summary_yue || (d.running ? `正在檢查 (${d.progress}/${d.total})...` : "Click Run Self-Diagnosis to check all 9 ATOM subsystems.");
    sum.style.color = d.overall === "ok" ? "#4ade80" : (d.overall === "fail" ? "#f87171" : (d.overall === "warn" ? "#fbbf24" : ""));
  }
  if (runBtn) {
    runBtn.disabled = !!d.running;
    runBtn.textContent = d.running ? `🩺 Checking (${d.progress}/${d.total})...` : "🔄 Run Self-Diagnosis";
  }
  if (list) {
    const items = d.items || [];
    if (!items.length) {
      list.innerHTML = `<p class="muted" style="font-size:12px;">Battery · CPU/Fan · Eye RGB LEDs · Camera · USB Mic · Speaker · Wi-Fi · Sensors · Upper-Body Servos</p>`;
    } else {
      list.innerHTML = items
        .map((it) => {
          const badge = it.status === "ok" ? "✓ OK" : (it.status === "warn" ? "⚠ WARN" : "✕ FAIL");
          return `
            <div class="diag-row diag-${it.status}">
              <div>
                <strong>${it.label_yue || it.label}</strong>
                <small class="muted" style="display:block;">${it.detail || ""}</small>
              </div>
              <span class="diag-badge diag-b-${it.status}">${badge}</span>
            </div>`;
        })
        .join("");
    }
  }
}

async function triggerSelfDiagnosis() {
  const modal = document.getElementById("diagModal");
  if (modal) modal.classList.remove("hidden");
  try {
    state.diagnostics = await api("/api/diagnostics/run", { method: "POST" });
    renderDiagnostics();
    toast("🩺 開始 ATOM 全身自我檢查！");
  } catch (e) {
    toast(e.message);
  }
}

function renderHealthBar() {
  const h = state.health || {};
  const bEl = document.getElementById("hlBat");
  const cEl = document.getElementById("hlCpu");
  const sEl = document.getElementById("hlServo");
  const fBtn = document.getElementById("hlFanBtn");
  if (bEl) {
    const batTxt = h.battery_pct != null ? `${h.battery_pct}%${h.ac_connected ? " ⚡" : ""}` : (h.ac_connected ? "AC ⚡" : "--");
    bEl.textContent = `🔋 ${batTxt}`;
    bEl.classList.toggle("hot", h.battery_pct != null && h.battery_pct <= 20);
  }
  if (cEl) {
    cEl.textContent = `🌡️ CPU ${h.cpu_temp_c != null ? h.cpu_temp_c + "°C" : "--"}`;
    cEl.classList.toggle("hot", h.cpu_temp_c != null && h.cpu_temp_c >= 68);
  }
  if (sEl) {
    sEl.textContent = `⚙️ Servo ${h.servo_max_temp_c != null ? h.servo_max_temp_c + "°C" : "--"}`;
    sEl.classList.toggle("hot", h.servo_max_temp_c != null && h.servo_max_temp_c >= 58);
  }
  if (fBtn) {
    fBtn.textContent = h.fan_on ? "🌀 Fan: ON" : `🌀 Fan: ${String(h.fan_mode || "auto").toUpperCase()}`;
  }
}

async function refreshSurveillanceEvents() {
  try {
    const data = await api("/api/camera/events");
    state.survEvents = data.events || [];
    state.surveillance = data.status || state.surveillance;
    renderSurveillanceStatus();
    const list = document.getElementById("survEventsList");
    if (!list) return;
    if (!state.survEvents.length) {
      list.innerHTML = `<p class="muted">No snapshots yet. Click 📸 Snapshot or 👁️ Gemini Vision.</p>`;
      return;
    }
    list.innerHTML = state.survEvents
      .map(
        (ev) => `
      <div class="list-item">
        <div style="display:flex;gap:10px;align-items:center;">
          <img class="snap-thumb" src="${ev.url}" alt="snapshot" />
          <div>
            <strong>${ev.reason.toUpperCase()} · ${ev.timestamp.replace("T", " ")}</strong>
            <small>${ev.summary_yue || `Yaw ${ev.pose?.head_yaw ?? 0}°, Pitch ${ev.pose?.head_pitch ?? 0}°`}</small>
          </div>
        </div>
        <a href="${ev.url}" target="_blank" class="btn-small" style="text-decoration:none;">View</a>
      </div>`
      )
      .join("");
  } catch (_) {}
}

async function refreshState() {
  const data = await api("/api/state");
  state.joints = data.joints;
  state.pose = data.pose;
  state.safety = data.safety;
  state.driver = data.driver;
  state.ai = data.ai;
  if (data.tts && data.tts.preset) {
    const vs = document.getElementById("voiceStyleSelect");
    if (vs) vs.value = data.tts.preset;
  }
  state.motions = data.motions;
  state.tasks = data.tasks;
  if (data.surveillance) {
    state.surveillance = data.surveillance;
    renderSurveillanceStatus();
  }
  if (data.wake) {
    state.wake = data.wake;
    renderStatusBar();
  }
  if (data.handsfree) {
    state.handsfree = data.handsfree;
    renderHandsfreeStatus();
  }
  if (data.eye_led) {
    state.eye_led = data.eye_led;
    renderEyeLight();
  }
  if (data.health) {
    state.health = data.health;
    renderHealthBar();
  }
  if (data.diagnostics) {
    state.diagnostics = data.diagnostics;
    renderDiagnostics();
  }

  renderStatusBar();
  renderSliders();
  renderAvatar();
  renderExpression(data.expression || "neutral", data.speech_caption);
  renderTaskList();
  renderTaskSteps();
  renderMotionList();
  renderKeyframes();
}

function renderEyeLight() {
  const el = state.eye_led || { on: false, hex: "#000000", mode: "solid" };
  const isOn = !!el.on;
  const hex = el.hex || "#00a6ff";
  const onChk = document.getElementById("eyeLightOnToggle");
  const picker = document.getElementById("eyeLightColorPicker");
  const modeSel = document.getElementById("eyeLightModeSelect");
  if (onChk) onChk.checked = isOn;
  if (picker && hex.startsWith("#") && hex.length === 7 && isOn) picker.value = hex;
  if (modeSel && el.mode) modeSel.value = el.mode;

  // Live glowing Astro Boy SVG eyes
  const gL = document.getElementById("eyeGlowL");
  const gR = document.getElementById("eyeGlowR");
  const iL = document.getElementById("eyeIrisL");
  const iR = document.getElementById("eyeIrisR");
  if (gL && gR) {
    gL.setAttribute("stroke", hex);
    gR.setAttribute("stroke", hex);
    gL.setAttribute("stroke-width", isOn ? "4" : "0");
    gR.setAttribute("stroke-width", isOn ? "4" : "0");
  }
  if (iL && iR) {
    iL.setAttribute("stroke", isOn ? hex : "none");
    iR.setAttribute("stroke", isOn ? hex : "none");
    iL.setAttribute("stroke-width", isOn ? "2" : "0");
    iR.setAttribute("stroke-width", isOn ? "2" : "0");
  }
}

async function applyEyeLightFromBar(override = {}) {
  const on = override.on !== undefined ? override.on : (document.getElementById("eyeLightOnToggle")?.checked ?? true);
  const hex = override.hex || document.getElementById("eyeLightColorPicker")?.value || "#00a6ff";
  const mode = override.mode || document.getElementById("eyeLightModeSelect")?.value || "solid";
  const payload = override.preset ? { preset: override.preset, mode } : { on, hex, mode };
  try {
    state.eye_led = await api("/api/eye-light", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    renderEyeLight();
  } catch (err) {
    toast(err.message);
  }
}

function wireEvents() {
  // Tabs
  document.querySelectorAll(".tab").forEach((t) =>
    t.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
      document.querySelectorAll(".tab-content").forEach((x) => x.classList.remove("active"));
      t.classList.add("active");
      document.getElementById(`tab-${t.dataset.tab}`).classList.add("active");
      const camImg = document.getElementById("camStreamImg");
      if (t.dataset.tab === "surveillance") {
        if (camImg && !camImg.src) camImg.src = "/api/camera/stream";
        refreshSurveillanceEvents();
      } else if (camImg && camImg.src) {
        camImg.removeAttribute("src");
      }
      if (t.dataset.tab === "media") {
        refreshFactoryMedia();
      }
    })
  );

  // Safety controls
  document.getElementById("upperLockToggle").addEventListener("change", async (e) => {
    state.safety = await api("/api/safety", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ upper_body_only: e.target.checked }),
    });
    renderStatusBar();
    renderSliders();
    renderAvatar();
    toast(e.target.checked ? "Upper-Body Safe Lock ON" : "Full-Body Unlocked (Use Stand!)");
  });

  document.getElementById("speedSlider").addEventListener("change", async (e) => {
    const scale = parseInt(e.target.value, 10) / 100;
    state.safety = await api("/api/safety", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ speed_scale: scale }),
    });
    renderStatusBar();
  });

  document.getElementById("estopBtn").addEventListener("click", async () => {
    if (state.safety.estop_active) {
      state.safety = await api("/api/estop/clear", { method: "POST" });
      toast("E-Stop Reset — Servos ready");
    } else {
      state.safety = await api("/api/estop", { method: "POST" });
      toast("EMERGENCY STOP ACTIVATED");
    }
    renderStatusBar();
  });

  // Quick actions
  document.querySelector("[data-quick-seated]").addEventListener("click", () =>
    api("/api/pose/seated", { method: "POST" }).catch((e) => toast(e.message))
  );
  const standUpBtn = document.getElementById("standUpBtn");
  if (standUpBtn) {
    standUpBtn.addEventListener("click", async () => {
      try {
        toast("🧍 Standing up slowly (m_standup_0000.act)...");
        const res = await api("/api/pose/stand", { method: "POST" });
        if (res.safety) state.safety = res.safety;
        if (res.pose) state.pose = res.pose;
        renderStatusBar();
        renderAvatar();
        toast("🧍 ATOM is standing! Leg torque held.");
      } catch (e) {
        toast(e.message);
      }
    });
  }
  const sitDownBtn = document.getElementById("sitDownBtn");
  if (sitDownBtn) {
    sitDownBtn.addEventListener("click", async () => {
      try {
        toast("🪑 Sitting down slowly (m_sitdown_000.act)...");
        const res = await api("/api/pose/sit", { method: "POST" });
        if (res.safety) state.safety = res.safety;
        if (res.pose) state.pose = res.pose;
        renderStatusBar();
        renderAvatar();
        toast("🪑 ATOM is seated safely.");
      } catch (e) {
        toast(e.message);
      }
    });
  }
  document.querySelectorAll("[data-quick-motion]").forEach((btn) =>
    btn.addEventListener("click", () =>
      api(`/api/motions/${btn.dataset.quickMotion}/play`, { method: "POST" }).catch((e) => toast(e.message))
    )
  );
  // Eye Light & Color quick controls
  const eyeOn = document.getElementById("eyeLightOnToggle");
  const eyeCol = document.getElementById("eyeLightColorPicker");
  const eyeMd = document.getElementById("eyeLightModeSelect");
  if (eyeOn) eyeOn.addEventListener("change", () => applyEyeLightFromBar());
  if (eyeCol) eyeCol.addEventListener("change", () => applyEyeLightFromBar({ on: true }));
  if (eyeMd) eyeMd.addEventListener("change", () => applyEyeLightFromBar({ on: true }));
  document.querySelectorAll("[data-eye-preset]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const pr = btn.dataset.eyePreset;
      applyEyeLightFromBar({ preset: pr, on: pr !== "off" });
    })
  );
  document.getElementById("voiceStyleSelect").addEventListener("change", async (e) => {
    try {
      await api("/api/tts/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preset: e.target.value }),
      });
      toast(`Voice switched: ${e.target.options[e.target.selectedIndex].text}`);
    } catch (err) {
      toast(err.message);
    }
  });
  document.getElementById("testVoiceBtn").addEventListener("click", async () => {
    const preset = document.getElementById("voiceStyleSelect").value;
    const sample = "嗶嗶！我係小飛俠阿童木！而家把聲似唔似小男孩機械人呀？";
    try {
      const res = await api("/api/tts/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: sample, preset }),
      });
      renderExpression("happy", sample);
      speakCantonese(sample, res.tts);
    } catch (err) {
      toast(err.message);
    }
  });

  // Task builder buttons
  document.getElementById("newTaskBtn").addEventListener("click", () => {
    document.getElementById("taskFormTitle").textContent = "Teach New Task";
    document.getElementById("taskId").value = "";
    document.getElementById("taskName").value = "";
    document.getElementById("taskNameYue").value = "";
    document.getElementById("taskDesc").value = "";
    document.getElementById("taskTriggers").value = "";
    state.draftTaskSteps = [{ type: "speak", text: "" }];
    renderTaskSteps();
  });
  document.querySelectorAll("[data-add-step]").forEach((btn) =>
    btn.addEventListener("click", () => {
      const type = btn.dataset.addStep;
      const step =
        type === "speak"     ? { type, text: "" } :
        type === "motion"    ? { type, motion_id: state.motions[0]?.id || "wave_hello" } :
        type === "eye_light" ? { type, on: true, hex: state.eye_led?.hex || "#00e5ff", mode: state.eye_led?.mode || "solid" } :
        type === "display"   ? { type, expression: "happy" } :
                               { type: "wait", duration_ms: 500 };
      state.draftTaskSteps.push(step);
      renderTaskSteps();
    })
  );
  document.getElementById("saveTaskBtn").addEventListener("click", () => saveTaskFromForm(false));
  document.getElementById("saveAndRunTaskBtn").addEventListener("click", () => saveTaskFromForm(true));

  // Action teacher buttons
  document.getElementById("captureKeyframeBtn").addEventListener("click", () => {
    const upperJoints = {};
    state.joints
      .filter((j) => j.region === "upper")
      .forEach((j) => {
        upperJoints[j.name] = Number(state.pose[j.name] ?? j.seated_deg);
      });
    state.draftKeyframes.push({
      duration_ms: 500,
      easing: "ease_in_out",
      joints: upperJoints,
      eye_light: {
        on: state.eye_led?.on ?? true,
        hex: state.eye_led?.hex || "#00e5ff",
        mode: state.eye_led?.mode || "solid",
      },
      note: `Pose ${state.draftKeyframes.length + 1}`,
    });
    renderKeyframes();
    toast(`Captured Keyframe #${state.draftKeyframes.length}`);
  });
  document.getElementById("newMotionBtn").addEventListener("click", () => {
    document.getElementById("motionId").value = "";
    document.getElementById("motionName").value = "";
    document.getElementById("motionNameYue").value = "";
    document.getElementById("motionDesc").value = "";
    state.draftKeyframes = [];
    renderKeyframes();
  });
  document.getElementById("saveMotionBtn").addEventListener("click", () => saveMotionFromForm(false));
  document.getElementById("savePlayMotionBtn").addEventListener("click", () => saveMotionFromForm(true));

  // AI Provider selector & config (OpenRouter / DeepSeek / Grok / Gemini)
  const AI_DEFAULTS = {
    openrouter: { model: "meta/muse-ember-1.1:free", keyName: "OPENROUTER_API_KEY", url: "openrouter.ai/keys", cfg: "openrouter_configured", mdl: "openrouter_model", title: "OpenRouter (Muse Ember 1.1)" },
    deepseek:   { model: "deepseek-chat",           keyName: "DEEPSEEK_API_KEY",   url: "platform.deepseek.com", cfg: "deepseek_configured", mdl: "deepseek_model", title: "DeepSeek" },
    grok:       { model: "grok-4-latest",           keyName: "XAI_API_KEY",        url: "console.x.ai",       cfg: "grok_configured",     mdl: "grok_model",     title: "Grok" },
    gemini:     { model: "gemini-3.5-flash-lite",   keyName: "GEMINI_API_KEY",     url: "aistudio.google.com", cfg: "gemini_configured",   mdl: "gemini_model",   title: "Gemini" },
  };
  const provSel = document.getElementById("aiProviderSelect");
  if (provSel) {
    provSel.addEventListener("change", () => {
      const p = provSel.value;
      const d = AI_DEFAULTS[p] || AI_DEFAULTS.gemini;
      const keyInput = document.getElementById("geminiKeyInput");
      const modelInput = document.getElementById("geminiModelInput");
      modelInput.value = state.ai[d.mdl] || d.model;
      keyInput.placeholder = state.ai[d.cfg]
        ? `${d.keyName} saved (leave blank to keep, or paste new key)`
        : `Paste ${d.keyName} (from ${d.url})`;
      keyInput.value = "";
    });
  }

  document.getElementById("saveAiConfigBtn").addEventListener("click", async () => {
    const provider = document.getElementById("aiProviderSelect")?.value || "openrouter";
    const d = AI_DEFAULTS[provider] || AI_DEFAULTS.openrouter;
    const api_key = document.getElementById("geminiKeyInput").value.trim();
    const model = document.getElementById("geminiModelInput").value.trim() || d.model;
    const persist = document.getElementById("persistKeyCheck").checked;
    const payload = { provider, model, persist };
    if (api_key) payload.api_key = api_key;
    state.ai = await api("/api/ai/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    document.getElementById("geminiKeyInput").value = "";
    renderStatusBar();
    const ad = AI_DEFAULTS[state.ai.provider] || d;
    toast(state.ai.configured ? `${ad.title} connected (${state.ai.model})` : `${ad.title} selected — paste API key to activate`);
  });

  document.getElementById("aiResetBtn").addEventListener("click", async () => {
    await api("/api/ai/reset", { method: "POST" });
    document.getElementById("chatLog").innerHTML = "";
    toast("Chat history cleared");
  });

  document.getElementById("sendChatBtn").addEventListener("click", () =>
    sendCantoneseText(document.getElementById("chatInput").value)
  );
  document.getElementById("chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") sendCantoneseText(e.target.value);
  });
  document.querySelectorAll("[data-prompt]").forEach((btn) =>
    btn.addEventListener("click", () => sendCantoneseText(btn.dataset.prompt))
  );
  document.getElementById("wakeListenBtn").addEventListener("click", toggleAlwaysWakeListener);
  const rmic = document.getElementById("robotMicBtn");
  if (rmic) rmic.addEventListener("click", listenOnRobotMic);
  document.getElementById("geminiMicBtn").addEventListener("click", toggleGeminiRecording);
  document.getElementById("browserSttBtn").addEventListener("click", startBrowserCantoneseDictation);

  // Home Surveillance controls
  document.getElementById("survArmedToggle").addEventListener("change", async (e) => {
    state.surveillance = await api("/api/camera/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ armed: e.target.checked }),
    });
    renderSurveillanceStatus();
    toast(e.target.checked ? "Surveillance ARMED" : "Surveillance Disarmed");
  });
  document.getElementById("survPrivacyToggle").addEventListener("change", async (e) => {
    state.surveillance = await api("/api/camera/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ privacy_shutter: e.target.checked }),
    });
    renderSurveillanceStatus();
  });
  document.getElementById("saveCamSourceBtn").addEventListener("click", async () => {
    state.surveillance = await api("/api/camera/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source: document.getElementById("camSourceSelect").value,
        remote_snapshot_url: document.getElementById("camRemoteUrl").value.trim(),
      }),
    });
    renderSurveillanceStatus();
    toast(`Camera source: ${state.surveillance.source}`);
  });
  document.getElementById("camSnapBtn").addEventListener("click", async () => {
    await api("/api/camera/snapshot", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason: "manual" }) });
    await refreshSurveillanceEvents();
    toast("Snapshot saved!");
  });
  document.getElementById("camSimMotionBtn").addEventListener("click", async () => {
    await api("/api/camera/simulate-motion", { method: "POST" });
    await refreshSurveillanceEvents();
    toast("Motion alert captured!");
  });
  const hlFan = document.getElementById("hlFanBtn");
  if (hlFan) {
    hlFan.addEventListener("click", async () => {
      try {
        const want = !(state.health && state.health.fan_on);
        state.health = await api("/api/health/fan", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ on: want }),
        });
        renderHealthBar();
        toast(want ? "Cooling fan ON 🌀" : "Cooling fan OFF");
      } catch (e) { toast(e.message); }
    });
  }
  const sdBtn = document.getElementById("selfDiagBtn");
  if (sdBtn) sdBtn.addEventListener("click", triggerSelfDiagnosis);
  const rDiag = document.getElementById("runDiagAgainBtn");
  if (rDiag) rDiag.addEventListener("click", triggerSelfDiagnosis);
  const cDiag1 = document.getElementById("closeDiagModalBtn");
  const cDiag2 = document.getElementById("closeDiagModalBtn2");
  if (cDiag1) cDiag1.addEventListener("click", () => document.getElementById("diagModal")?.classList.add("hidden"));
  if (cDiag2) cDiag2.addEventListener("click", () => document.getElementById("diagModal")?.classList.add("hidden"));

  // Surveillance & Alerts controls
  document.getElementById("camAnalyzeBtn").addEventListener("click", async () => {
    toast("Asking AI Vision to inspect the room...");
    try {
      const res = await api("/api/camera/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      await refreshSurveillanceEvents();
      toast(res.summary_yue || "Scene analyzed!");
    } catch (e) { toast(e.message); }
  });
  const askVision = async () => {
    const inp = document.getElementById("visionQuestionInput");
    const q = inp ? inp.value.trim() : "";
    toast("👁️ 小飛俠睇緊前面...");
    try {
      const res = await api("/api/camera/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question_yue: q }),
      });
      await refreshSurveillanceEvents();
      appendChat("user", `👁️ ${q || "你見到啲乜？"}`);
      appendChat("bot", res.summary_yue || "睇完啦！");
      toast(res.summary_yue || "Done!");
    } catch (e) { toast(e.message); }
  };
  const vBtn = document.getElementById("visionAskBtn");
  if (vBtn) vBtn.addEventListener("click", askVision);
  const vInp = document.getElementById("visionQuestionInput");
  if (vInp) vInp.addEventListener("keydown", (e) => { if (e.key === "Enter") askVision(); });

  const saveAlertsBtn = document.getElementById("saveAlertsBtn");
  if (saveAlertsBtn) {
    saveAlertsBtn.addEventListener("click", async () => {
      const payload = {
        motion_sensitivity: document.getElementById("motionSensSelect")?.value || "normal",
        motion_cooldown_sec: parseInt(document.getElementById("motionCooldownInput")?.value || "30", 10),
        vision_model: document.getElementById("visionModelInput")?.value.trim() || "nvidia/nemotron-3.5-super-vl:free",
        alert_ai_describe: !!document.getElementById("alertAiDescribeToggle")?.checked,
        alert_silent: !!document.getElementById("alertSilentToggle")?.checked,
        telegram_chat_id: document.getElementById("tgChatIdInput")?.value.trim() || "",
        alert_email_smtp: document.getElementById("emailSmtpInput")?.value.trim() || "",
        alert_email_port: parseInt(document.getElementById("emailPortInput")?.value || "587", 10),
        alert_email_user: document.getElementById("emailUserInput")?.value.trim() || "",
        alert_email_to: document.getElementById("emailToInput")?.value.trim() || "",
        persist: true,
      };
      const tgTok = document.getElementById("tgBotTokenInput")?.value.trim();
      if (tgTok) payload.telegram_bot_token = tgTok;
      const emPw = document.getElementById("emailPassInput")?.value.trim();
      if (emPw) payload.alert_email_pass = emPw;
      try {
        const al = await api("/api/surveillance/alerts/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!state.surveillance) state.surveillance = {};
        state.surveillance.alerts = al;
        const tgTokEl = document.getElementById("tgBotTokenInput");
        const emPwEl = document.getElementById("emailPassInput");
        if (tgTokEl) tgTokEl.value = "";
        if (emPwEl) emPwEl.value = "";
        renderSurveillanceStatus();
        toast("Motion & Telegram/Email alert settings saved to .env!");
      } catch (e) { toast(e.message); }
    });
  }
  const testAlertsBtn = document.getElementById("testAlertsBtn");
  if (testAlertsBtn) {
    testAlertsBtn.addEventListener("click", async () => {
      toast("Sending test photo alert to Telegram / Email...");
      try {
        const res = await api("/api/surveillance/alerts/test", { method: "POST" });
        await refreshSurveillanceEvents();
        const r = res.result || {};
        const tgMsg = r.telegram?.sent ? "Telegram ✓" : (r.telegram?.error ? `TG Err: ${r.telegram.error}` : "TG not set");
        const emMsg = r.email?.sent ? "Email ✓" : (r.email?.error ? `Email Err: ${r.email.error}` : "Email not set");
        toast(`${tgMsg} · ${emMsg}`);
      } catch (e) { toast(e.message); }
    });
  }
  document.getElementById("camPatrolBtn").addEventListener("click", async () => {
    const endpoint = state.surveillance.patrol_active ? "/api/camera/patrol/stop" : "/api/camera/patrol/start";
    state.surveillance = await api(endpoint, { method: "POST" });
    renderSurveillanceStatus();
  });
  document.querySelectorAll("[data-head-pan]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const yaw = parseFloat(btn.dataset.headPan);
      const pitch = parseFloat(btn.dataset.headTilt);
      await api("/api/pose", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ joints: { head_yaw: yaw, head_pitch: pitch } }),
      }).catch((e) => toast(e.message));
    })
  );
  const sendCamHead = async (yaw, pitch) => {
    try {
      const res = await api("/api/pose", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ joints: { head_yaw: yaw, head_pitch: pitch } }),
      });
      state.pose = res.pose;
      renderAvatar();
    } catch (e) { toast(e.message); }
  };
  document.getElementById("camYawSlider").addEventListener("input", (e) => {
    const yaw = parseFloat(e.target.value);
    const pitch = parseFloat(document.getElementById("camPitchSlider").value);
    document.getElementById("camYawVal").textContent = `${Math.round(yaw)}°`;
    sendCamHead(yaw, pitch);
  });
  document.getElementById("camPitchSlider").addEventListener("input", (e) => {
    const yaw = parseFloat(document.getElementById("camYawSlider").value);
    const pitch = parseFloat(e.target.value);
    document.getElementById("camPitchVal").textContent = `${Math.round(pitch)}°`;
    sendCamHead(yaw, pitch);
  });
  document.getElementById("camStreamImg").addEventListener("click", (e) => {
    const rect = e.target.getBoundingClientRect();
    const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;  // -1 left .. +1 right
    const ny = 1 - ((e.clientY - rect.top) / rect.height) * 2; // +1 top .. -1 bottom
    const curYaw = Number(state.pose.head_yaw || 0);
    const curPitch = Number(state.pose.head_pitch || 0);
    const targetYaw = Math.max(-60, Math.min(60, Math.round(curYaw + nx * 28)));
    const targetPitch = Math.max(-30, Math.min(35, Math.round(curPitch + ny * 18)));
    sendCamHead(targetYaw, targetPitch);
  });
  document.getElementById("refreshEventsBtn").addEventListener("click", refreshSurveillanceEvents);

  const hfSens = document.getElementById("hfSensitivitySelect");
  if (hfSens) {
    hfSens.addEventListener("change", async (e) => {
      try {
        state.handsfree = await api("/api/voice/handsfree", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ sensitivity: e.target.value, persist: true }),
        });
        renderHandsfreeStatus();
        toast(`Hands-free mic sensitivity: ${e.target.value}`);
      } catch (err) { toast(err.message); }
    });
  }

  // Original Factory Media controls (Tab 5)
  const mStop = document.getElementById("mediaStopBtn");
  if (mStop) {
    mStop.addEventListener("click", async () => {
      try {
        await api("/api/media/stop", { method: "POST" });
        updateMediaNowPlaying(null);
        toast("Stopped dance / video / music");
      } catch (e) { toast(e.message); }
    });
  }
  const mRef = document.getElementById("mediaRefreshBtn");
  if (mRef) mRef.addEventListener("click", refreshFactoryMedia);
  const cVid = document.getElementById("closeVideoPreviewBtn");
  if (cVid) {
    cVid.addEventListener("click", () => {
      const wrap = document.getElementById("browserVideoWrap");
      const vid = document.getElementById("browserVideoPlayer");
      if (vid) { vid.pause(); vid.removeAttribute("src"); vid.load(); }
      if (wrap) wrap.classList.add("hidden");
    });
  }

  // Auth login / setup / logout / change password
  const submitAuth = async () => {
    const pw = document.getElementById("authPasswordInput").value;
    const errEl = document.getElementById("authError");
    errEl.textContent = "";
    if (_authSetupMode) {
      const confirmPw = document.getElementById("authConfirmInput").value;
      if (pw.length < 4) { errEl.textContent = "Password must be at least 4 characters."; return; }
      if (pw !== confirmPw) { errEl.textContent = "Passwords do not match."; return; }
      try {
        await api("/api/auth/setup", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ password: pw }),
        });
        hideAuthGate();
        await initAfterAuth();
        toast("Admin password saved!");
      } catch (e) { errEl.textContent = e.message; }
    } else {
      try {
        await api("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ password: pw }),
        });
        hideAuthGate();
        await initAfterAuth();
        toast("Unlocked ATOM Studio");
      } catch (e) { errEl.textContent = e.message; }
    }
  };
  document.getElementById("authSubmitBtn").addEventListener("click", submitAuth);
  document.getElementById("authPasswordInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") submitAuth();
  });
  document.getElementById("authConfirmInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") submitAuth();
  });

  document.getElementById("logoutBtn").addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    if (_wsInstance) { try { _wsInstance.close(); } catch (_) {} _wsInstance = null; }
    showAuthGate(false);
  });

  document.getElementById("changePwBtn").addEventListener("click", () => {
    document.getElementById("pwModalError").textContent = "";
    document.getElementById("curPwInput").value = "";
    document.getElementById("newPwInput").value = "";
    document.getElementById("newPwConfirmInput").value = "";
    document.getElementById("changePwModal").classList.remove("hidden");
  });
  document.getElementById("closePwModalBtn").addEventListener("click", () =>
    document.getElementById("changePwModal").classList.add("hidden")
  );
  document.getElementById("submitChangePwBtn").addEventListener("click", async () => {
    const cur = document.getElementById("curPwInput").value;
    const nw = document.getElementById("newPwInput").value;
    const cf = document.getElementById("newPwConfirmInput").value;
    const errEl = document.getElementById("pwModalError");
    errEl.textContent = "";
    if (nw.length < 4) { errEl.textContent = "New password must be at least 4 characters."; return; }
    if (nw !== cf) { errEl.textContent = "New passwords do not match."; return; }
    try {
      await api("/api/auth/change-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ current_password: cur, new_password: nw }),
      });
      document.getElementById("changePwModal").classList.add("hidden");
      toast("Studio admin password updated!");
    } catch (e) { errEl.textContent = e.message; }
  });

  wireSkillsTabEvents();
}

// ============================================================
// TAB 6: RESTORED KODANSHA ATOM SKILLS, FRIENDS & SETTINGS
// ============================================================

let _skillsData = null;

function setSkillOutput(text) {
  const box = document.getElementById("skOutputBox");
  if (box && text) box.textContent = text;
}

async function refreshSkillsOverview() {
  try {
    const data = await api("/api/skills/overview");
    _skillsData = data;
    renderSkillsOverview(data);
  } catch (e) {
    // ignore if auth pending
  }
}

function renderSkillsOverview(data) {
  if (!data) return;
  const s = data.settings || {};
  const info = data.info || {};
  const g = data.games || {};

  const rec = document.getElementById("skGameRecords");
  if (rec) rec.textContent = `接龍最高: ${g.word_chain_best || 0} · 問答最高: ${g.quiz_best || 0}`;

  const sumEl = document.getElementById("skInfoSummary");
  if (sumEl) {
    const remH = Math.floor((info.daily_remaining_min || 0) / 60);
    const remM = (info.daily_remaining_min || 0) % 60;
    const stg = info.free_storage_mb != null ? ` · 剩餘空間 ${info.free_storage_mb}MB` : "";
    sumEl.textContent = `${info.atom_name || "小飛俠"} (${info.home_city || "香港"} ${info.home_district || ""}) · 今日餘下 ${remH}h${remM}m${stg}`;
  }

  // Populate settings inputs
  const setVal = (id, v) => { const el = document.getElementById(id); if (el && v !== undefined && v !== null) el.value = v; };
  const setChk = (id, v) => { const el = document.getElementById(id); if (el) el.checked = !!v; };
  setVal("skAtomName", s.atom_name || "小飛俠");
  setVal("skHomeCity", s.home_city || "香港");
  setVal("skHomeDistrict", s.home_district || "九龍");
  setVal("skVolumeSlider", s.volume != null ? s.volume : 82);
  const volLbl = document.getElementById("skVolVal");
  if (volLbl) volLbl.textContent = `${s.volume != null ? s.volume : 82}%`;
  setVal("skSpeechSpeed", s.speech_speed || "normal");
  setVal("skTalkativeness", s.talkativeness || "normal");
  setVal("skActiveStart", s.active_start || "08:00");
  setVal("skActiveEnd", s.active_end || "22:30");
  setVal("skNapStart", s.nap_start || "13:30");
  setVal("skNapEnd", s.nap_end || "14:30");
  setVal("skAutoOffTime", s.auto_shutdown_time || "23:30");
  setVal("skHeadTouchMode", s.head_touch_mode || "pet");
  setChk("skSilentMode", s.silent_mode);
  setChk("skNapEnabled", s.nap_enabled);
  setChk("skAutoOffEnabled", s.auto_shutdown_enabled);
  setChk("skHideFriends", s.hide_friend_profiles);

  if (data.clock) {
    const cb = document.getElementById("skClockBadge");
    if (cb) cb.textContent = `(${data.clock.iso})`;
    const cd = document.getElementById("skClockDate");
    const ct = document.getElementById("skClockTime");
    if (cd && !cd.value) cd.value = data.clock.date || "";
    if (ct && !ct.value) ct.value = data.clock.time || "";
  }
  if (data.wifi) {
    const wb = document.getElementById("skWifiBadge");
    if (wb) wb.textContent = `(${data.wifi.ssid} · ${data.wifi.ip})`;
  }

  const intros = s.custom_intros || ["", "", ""];
  setVal("skIntro0", intros[0] || "");
  setVal("skIntro1", intros[1] || "");
  setVal("skIntro2", intros[2] || "");
  setVal("skIcalUrl", s.ical_url || "");
  const rssTxt = (s.rss_feeds || []).map((r) => `${r.name}|${r.url}`).join("\n");
  setVal("skRssFeedsText", rssTxt);

  // Mail badge & inputs
  const mb = document.getElementById("skMailBadge");
  if (mb) mb.textContent = info.mail_configured ? `✅ Connected (${info.mail_user})` : "(Not configured)";
  setVal("skMailProto", info.mail_protocol || "imap");
  setVal("skMailHost", info.mail_host || "");
  setVal("skMailPort", info.mail_port || 993);
  setVal("skMailUser", info.mail_user || "");

  // Friends list
  const fl = document.getElementById("skFriendsList");
  if (fl) {
    const friends = data.friends || [];
    if (!friends.length) {
      fl.innerHTML = `<div class="muted" style="padding:6px;">未有登記朋友（最多可記 12 位好朋友，支援親密度、生日歌同傳口訊！）</div>`;
    } else {
      fl.innerHTML = friends.map((f) => {
        const av = f.photo
          ? `<img class="friend-avatar" src="${escapeHtml(f.photo)}" alt="${escapeHtml(f.name)}" />`
          : `<div class="friend-avatar">😊</div>`;
        return `
          <div class="friend-card">
            ${av}
            <div style="flex:1;min-width:0;">
              <strong>${escapeHtml(f.name)}</strong> ${f.nickname && f.nickname !== f.name ? `<span class="muted">(${escapeHtml(f.nickname)})</span>` : ""}
              ${f.birthday ? `<span class="muted" style="font-size:12px;"> · 🎂 ${escapeHtml(f.birthday)}</span>` : ""}
              <div class="muted" style="font-size:12px;">${escapeHtml(f.likes || "暫未記錄喜好")}</div>
              <div style="display:flex;align-items:center;gap:6px;margin-top:2px;">
                <small class="muted">親密度 ${f.intimacy || 25}%</small>
                <div class="intimacy-bar"><div class="intimacy-fill" style="width:${f.intimacy || 25}%;"></div></div>
              </div>
            </div>
            <div class="btn-row">
              <button class="btn-small" data-bday-name="${escapeHtml(f.nickname || f.name)}" title="唱生日歌">🎂</button>
              <button class="btn-danger btn-small" data-del-friend="${escapeHtml(f.id)}" title="刪除">×</button>
            </div>
          </div>`;
      }).join("");
      fl.querySelectorAll("[data-bday-name]").forEach((b) =>
        b.addEventListener("click", () => runAtomSkill("birthday", { name: b.dataset.bdayName }))
      );
      fl.querySelectorAll("[data-del-friend]").forEach((b) =>
        b.addEventListener("click", async () => {
          await api(`/api/skills/friends/${encodeURIComponent(b.dataset.delFriend)}`, { method: "DELETE" });
          toast("Friend removed");
          refreshSkillsOverview();
        })
      );
    }
  }

  // Messages list
  const ml = document.getElementById("skMessagesList");
  if (ml) {
    const msgs = data.messages || [];
    if (!msgs.length) {
      ml.innerHTML = `<div class="muted" style="padding:6px;">暫時未有口訊留言。</div>`;
    } else {
      ml.innerHTML = msgs.map((m) => `
        <div class="list-item">
          <div>
            <strong>${m.read ? "✓" : "🆕"} 給 ${escapeHtml(m.to)}</strong> <small class="muted">(${escapeHtml(m.from)} · ${escapeHtml(m.created_at || "")})</small>
            <div style="font-size:13px;margin-top:2px;">${escapeHtml(m.text)}</div>
          </div>
          <button class="btn-danger btn-small" data-del-msg="${escapeHtml(m.id)}">×</button>
        </div>
      `).join("");
      ml.querySelectorAll("[data-del-msg]").forEach((b) =>
        b.addEventListener("click", async () => {
          await api(`/api/skills/messages/${encodeURIComponent(b.dataset.delMsg)}`, { method: "DELETE" });
          refreshSkillsOverview();
        })
      );
    }
  }

  // Periodic habits list
  const hl = document.getElementById("skHabitsList");
  if (hl) {
    const habits = s.periodic_tasks || [];
    if (!habits.length) {
      hl.innerHTML = `<div class="muted" style="padding:4px;">未有定時習慣。</div>`;
    } else {
      hl.innerHTML = habits.map((h, idx) => `
        <div class="list-item">
          <label class="inline-check" style="flex:1;">
            <input type="checkbox" data-toggle-habit="${idx}" ${h.enabled ? "checked" : ""} />
            <span><strong>${escapeHtml(h.time)}</strong> · [${escapeHtml(h.action)}] ${escapeHtml(h.text || h.label)}</span>
          </label>
          <div class="btn-row">
            <button class="btn-small" data-test-habit="${idx}" title="試播此定時提醒">▶</button>
            <button class="btn-danger btn-small" data-del-habit="${idx}">×</button>
          </div>
        </div>
      `).join("");
      hl.querySelectorAll("[data-test-habit]").forEach((b) =>
        b.addEventListener("click", () => runAtomSkill("habit_test", { idx: Number(b.dataset.testHabit) }))
      );
      hl.querySelectorAll("[data-toggle-habit]").forEach((chk) =>
        chk.addEventListener("change", async () => {
          const idx = Number(chk.dataset.toggleHabit);
          const list = [...(_skillsData.settings.periodic_tasks || [])];
          if (list[idx]) list[idx].enabled = chk.checked;
          const upd = await api("/api/skills/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ periodic_tasks: list }),
          });
          _skillsData = upd;
          toast(chk.checked ? "定時提醒已開啟" : "定時提醒已暫停");
        })
      );
      hl.querySelectorAll("[data-del-habit]").forEach((b) =>
        b.addEventListener("click", async () => {
          const idx = Number(b.dataset.delHabit);
          const list = [...(_skillsData.settings.periodic_tasks || [])];
          list.splice(idx, 1);
          const upd = await api("/api/skills/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ periodic_tasks: list }),
          });
          _skillsData = upd;
          renderSkillsOverview(upd);
        })
      );
    }
  }

  // Personal Schedule list
  const sl = document.getElementById("skScheduleList");
  if (sl) {
    const evs = data.schedule || [];
    if (!evs.length) {
      sl.innerHTML = `<div class="muted" style="padding:4px;">未有登記行程（亦支援設定 Google Calendar iCal 網址）。</div>`;
    } else {
      sl.innerHTML = evs.map((ev) => `
        <div class="list-item">
          <span><strong>${escapeHtml(ev.date)} ${escapeHtml(ev.time)}</strong> · ${escapeHtml(ev.title)}</span>
          <button class="btn-danger btn-small" data-del-sch="${escapeHtml(ev.id)}">×</button>
        </div>
      `).join("");
      sl.querySelectorAll("[data-del-sch]").forEach((b) =>
        b.addEventListener("click", async () => {
          await api(`/api/skills/schedule/${encodeURIComponent(b.dataset.delSch)}`, { method: "DELETE" });
          refreshSkillsOverview();
        })
      );
    }
  }
}

async function runAtomSkill(skill, extra = {}) {
  setSkillOutput("⏳ 小飛俠執行緊原裝特技，請稍等...");
  try {
    let res;
    if (skill === "schedule_read") {
      res = await api("/api/skills/schedule/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ day_offset: 0 }) });
    } else if (skill === "photo_send") {
      res = await api("/api/skills/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ skill: "photo", send_alerts: true }) });
    } else {
      res = await api("/api/skills/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ skill, ...extra }) });
    }
    const msg = res.reply_yue || res.summary_yue || "已完成！";
    setSkillOutput(msg);
    toast(msg.slice(0, 60));
    refreshSkillsOverview();
  } catch (e) {
    setSkillOutput("出錯：" + e.message);
    toast(e.message);
  }
}

function wireSkillsTabEvents() {
  // Subtabs inside Tab 6
  document.querySelectorAll(".subtab").forEach((btn) =>
    btn.addEventListener("click", () => {
      document.querySelectorAll(".subtab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".subtab-pane").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      const pane = document.getElementById(btn.dataset.subtab);
      if (pane) pane.classList.add("active");
      refreshSkillsOverview();
    })
  );

  // Refresh when clicking Tab 6 itself
  const tab6Btn = document.querySelector('.tab[data-tab="skills"]');
  if (tab6Btn) tab6Btn.addEventListener("click", refreshSkillsOverview);

  document.querySelectorAll("[data-skill]").forEach((btn) =>
    btn.addEventListener("click", () => runAtomSkill(btn.dataset.skill))
  );
  document.querySelectorAll("[data-story]").forEach((btn) =>
    btn.addEventListener("click", () => runAtomSkill("story", { story_id: btn.dataset.story }))
  );
  document.querySelectorAll("[data-poetry]").forEach((btn) =>
    btn.addEventListener("click", () => runAtomSkill("poetry", { style: btn.dataset.poetry }))
  );
  document.querySelectorAll("[data-quiz]").forEach((btn) =>
    btn.addEventListener("click", () => runAtomSkill("quiz", { category: btn.dataset.quiz }))
  );
  document.querySelectorAll("[data-flag]").forEach((btn) =>
    btn.addEventListener("click", () => runAtomSkill("flag_game", { level: btn.dataset.flag }))
  );

  const horoBtn = document.getElementById("skHoroscopeBtn");
  if (horoBtn) {
    horoBtn.addEventListener("click", () => {
      const z = document.getElementById("skZodiacSelect")?.value || "aries";
      runAtomSkill("horoscope", { zodiac: z });
    });
  }
  const stopAllBtn = document.getElementById("skStopAllBtn");
  if (stopAllBtn) {
    stopAllBtn.addEventListener("click", async () => {
      await api("/api/media/stop", { method: "POST" }).catch(() => {});
      await runAtomSkill("game_stop");
    });
  }
  const spotBtn = document.getElementById("skSpotSearchBtn");
  if (spotBtn) {
    spotBtn.addEventListener("click", () => {
      const kind = document.getElementById("skSpotKindSelect")?.value || "美食景點";
      const query = document.getElementById("skSpotQueryInput")?.value.trim() || "";
      runAtomSkill("spot_search", { kind, query });
    });
  }

  // Interactive Game answer buttons
  const sendGameAns = () => {
    const inp = document.getElementById("skGameAnsInput");
    const ans = inp ? inp.value.trim() : "";
    if (!ans) return;
    inp.value = "";
    runAtomSkill("game_answer", { answer: ans });
  };
  const ansBtn = document.getElementById("skGameAnsBtn");
  if (ansBtn) ansBtn.addEventListener("click", sendGameAns);
  const ansInp = document.getElementById("skGameAnsInput");
  if (ansInp) ansInp.addEventListener("keydown", (e) => { if (e.key === "Enter") sendGameAns(); });
  document.querySelectorAll("[data-quick-ans]").forEach((b) =>
    b.addEventListener("click", () => runAtomSkill("game_answer", { answer: b.dataset.quickAns }))
  );
  const gStop = document.getElementById("skGameStopBtn");
  if (gStop) gStop.addEventListener("click", () => runAtomSkill("game_stop"));

  // Friends & Messages
  const refBtn = document.getElementById("skRefreshBtn");
  if (refBtn) refBtn.addEventListener("click", refreshSkillsOverview);

  const saveFriendBtn = document.getElementById("skSaveFriendBtn");
  if (saveFriendBtn) {
    saveFriendBtn.addEventListener("click", async () => {
      const name = document.getElementById("skFriendName")?.value.trim();
      if (!name) { toast("請輸入朋友姓名"); return; }
      try {
        await api("/api/skills/friends", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name,
            nickname: document.getElementById("skFriendNick")?.value.trim() || name,
            birthday: document.getElementById("skFriendBday")?.value.trim() || "",
            gender: document.getElementById("skFriendGender")?.value || "",
            likes: document.getElementById("skFriendLikes")?.value.trim() || "",
            capture_photo: !!document.getElementById("skFriendSnapCheck")?.checked,
          }),
        });
        document.getElementById("skFriendName").value = "";
        document.getElementById("skFriendNick").value = "";
        document.getElementById("skFriendBday").value = "";
        document.getElementById("skFriendLikes").value = "";
        toast("已儲存好朋友資料！");
        refreshSkillsOverview();
      } catch (e) { toast(e.message); }
    });
  }

  const leaveMsgBtn = document.getElementById("skLeaveMsgBtn");
  if (leaveMsgBtn) {
    leaveMsgBtn.addEventListener("click", async () => {
      const to = document.getElementById("skMsgTo")?.value.trim() || "大家";
      const from = document.getElementById("skMsgFrom")?.value.trim() || "朋友";
      const text = document.getElementById("skMsgText")?.value.trim();
      if (!text) { toast("請輸入口訊內容"); return; }
      try {
        const res = await api("/api/skills/messages/leave", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ to, from, text }),
        });
        document.getElementById("skMsgText").value = "";
        toast(res.reply_yue || "已記低口訊！");
        refreshSkillsOverview();
      } catch (e) { toast(e.message); }
    });
  }
  const readMsgsBtn = document.getElementById("skReadMsgsBtn");
  if (readMsgsBtn) {
    readMsgsBtn.addEventListener("click", async () => {
      const res = await api("/api/skills/messages/read", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mark_read: true }) });
      setSkillOutput(res.reply_yue || "");
      toast((res.reply_yue || "").slice(0, 60));
      refreshSkillsOverview();
    });
  }

  // Settings & Rules
  const volSlider = document.getElementById("skVolumeSlider");
  if (volSlider) {
    volSlider.addEventListener("input", () => {
      const lbl = document.getElementById("skVolVal");
      if (lbl) lbl.textContent = `${volSlider.value}%`;
    });
  }
  const saveSetBtn = document.getElementById("skSaveSettingsBtn");
  if (saveSetBtn) {
    saveSetBtn.addEventListener("click", async () => {
      const rssLines = (document.getElementById("skRssFeedsText")?.value || "").split("\n").map((l) => l.trim()).filter(Boolean);
      const rss_feeds = rssLines.map((line) => {
        const parts = line.split("|");
        return parts.length >= 2
          ? { name: parts[0].trim(), url: parts.slice(1).join("|").trim() }
          : { name: "RSS", url: parts[0].trim() };
      }).filter((r) => r.url.startsWith("http"));
      const payload = {
        atom_name: document.getElementById("skAtomName")?.value.trim() || "小飛俠",
        home_city: document.getElementById("skHomeCity")?.value.trim() || "香港",
        home_district: document.getElementById("skHomeDistrict")?.value.trim() || "",
        volume: Number(document.getElementById("skVolumeSlider")?.value || 82),
        speech_speed: document.getElementById("skSpeechSpeed")?.value || "normal",
        talkativeness: document.getElementById("skTalkativeness")?.value || "normal",
        active_start: document.getElementById("skActiveStart")?.value || "08:00",
        active_end: document.getElementById("skActiveEnd")?.value || "22:30",
        nap_enabled: !!document.getElementById("skNapEnabled")?.checked,
        nap_start: document.getElementById("skNapStart")?.value || "13:30",
        nap_end: document.getElementById("skNapEnd")?.value || "14:30",
        auto_shutdown_enabled: !!document.getElementById("skAutoOffEnabled")?.checked,
        auto_shutdown_time: document.getElementById("skAutoOffTime")?.value || "23:30",
        head_touch_mode: document.getElementById("skHeadTouchMode")?.value || "pet",
        silent_mode: !!document.getElementById("skSilentMode")?.checked,
        hide_friend_profiles: !!document.getElementById("skHideFriends")?.checked,
        custom_intros: [
          document.getElementById("skIntro0")?.value.trim() || "",
          document.getElementById("skIntro1")?.value.trim() || "",
          document.getElementById("skIntro2")?.value.trim() || "",
        ],
        ical_url: document.getElementById("skIcalUrl")?.value.trim() || "",
      };
      if (rss_feeds.length) payload.rss_feeds = rss_feeds;
      try {
        const upd = await api("/api/skills/settings", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        _skillsData = upd;
        renderSkillsOverview(upd);
        toast("ATOM 原裝設定已儲存！");
      } catch (e) { toast(e.message); }
    });
  }

  // Periodic Habits & Schedule Events
  const addHabitBtn = document.getElementById("skAddHabitBtn");
  if (addHabitBtn) {
    addHabitBtn.addEventListener("click", async () => {
      const tm = document.getElementById("skHabitTime")?.value || "08:30";
      const act = document.getElementById("skHabitAction")?.value || "speak";
      const txt = document.getElementById("skHabitText")?.value.trim() || "定時提醒時間到啦！";
      const list = [...((_skillsData && _skillsData.settings && _skillsData.settings.periodic_tasks) || [])];
      list.push({ enabled: true, time: tm, days: "daily", label: txt.slice(0, 30), action: act, text: txt });
      const upd = await api("/api/skills/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ periodic_tasks: list }),
      });
      _skillsData = upd;
      document.getElementById("skHabitText").value = "";
      renderSkillsOverview(upd);
      toast("已新增定時習慣！");
    });
  }

  const addSchBtn = document.getElementById("skAddSchBtn");
  if (addSchBtn) {
    addSchBtn.addEventListener("click", async () => {
      const title = document.getElementById("skSchTitle")?.value.trim();
      if (!title) { toast("請輸入行程名稱"); return; }
      await api("/api/skills/schedule", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          date: document.getElementById("skSchDate")?.value || "",
          time: document.getElementById("skSchTime")?.value || "10:00",
          title,
          remind_min: 15,
        }),
      });
      document.getElementById("skSchTitle").value = "";
      toast("已新增個人行程！");
      refreshSkillsOverview();
    });
  }

  const saveMailBtn = document.getElementById("skSaveMailBtn");
  if (saveMailBtn) {
    saveMailBtn.addEventListener("click", async () => {
      const payload = {
        protocol: document.getElementById("skMailProto")?.value || "imap",
        host: document.getElementById("skMailHost")?.value.trim() || "",
        port: Number(document.getElementById("skMailPort")?.value || 993),
        user: document.getElementById("skMailUser")?.value.trim() || "",
      };
      const pw = document.getElementById("skMailPass")?.value.trim();
      if (pw) payload.password = pw;
      await api("/api/skills/mail/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      document.getElementById("skMailPass").value = "";
      toast("電郵收件設定已儲存！");
      refreshSkillsOverview();
    });
  }

  // Clock Sync / Manual Clock Set / Safe Reboot & Shutdown / Wi-Fi Manager
  const clkSync = document.getElementById("skClockSyncBtn");
  if (clkSync) clkSync.addEventListener("click", () => runAtomSkill("clock_sync"));
  const clkSet = document.getElementById("skClockSetBtn");
  if (clkSet) {
    clkSet.addEventListener("click", () => {
      const date = document.getElementById("skClockDate")?.value || "";
      const time = document.getElementById("skClockTime")?.value || "";
      if (!date || !time) { toast("請選擇日期同時間"); return; }
      runAtomSkill("clock_set", { date, time });
    });
  }
  const rebBtn = document.getElementById("skRebootBtn");
  if (rebBtn) {
    rebBtn.addEventListener("click", () => {
      if (confirm("確定要安全重新開機小飛俠嗎？")) runAtomSkill("power", { mode: "reboot" });
    });
  }
  const offBtn = document.getElementById("skShutdownBtn");
  if (offBtn) {
    offBtn.addEventListener("click", () => {
      if (confirm("確定要安全關機小飛俠嗎？")) runAtomSkill("power", { mode: "shutdown" });
    });
  }
  const wifiScan = document.getElementById("skWifiScanBtn");
  if (wifiScan) {
    wifiScan.addEventListener("click", async () => {
      toast("掃描附近 2.4G Wi-Fi 中...");
      try {
        const res = await api("/api/skills/wifi/scan");
        const dl = document.getElementById("skWifiList");
        const nets = res.networks || [];
        if (dl) dl.innerHTML = nets.map((n) => `<option value="${escapeHtml(n)}"></option>`).join("");
        toast(nets.length ? `搵到 ${nets.length} 個 Wi-Fi 網絡！請喺 SSID 欄揀選` : "未掃描到附近 Wi-Fi");
      } catch (e) { toast(e.message); }
    });
  }
  const wifiSave = document.getElementById("skWifiSaveBtn");
  if (wifiSave) {
    wifiSave.addEventListener("click", () => {
      const ssid = document.getElementById("skWifiSsid")?.value.trim();
      const psk = document.getElementById("skWifiPsk")?.value || "";
      if (!ssid) { toast("請輸入 Wi-Fi SSID 名稱"); return; }
      runAtomSkill("wifi_save", { ssid, psk });
      document.getElementById("skWifiPsk").value = "";
    });
  }
  const resetBtn = document.getElementById("skFactoryResetBtn");
  if (resetBtn) {
    resetBtn.addEventListener("click", async () => {
      const ok1 = confirm(
        "⚠️ 確定要回復出廠設定 (Reset to Factory Defaults) 嗎？\n\n" +
        "以下資料將會被永久清除並自動重啟：\n" +
        "• 所有 Wi-Fi 網絡設定\n" +
        "• 所有已儲存自訂動作及任務\n" +
        "• 所有已儲存 API Keys (Grok / OpenRouter / DeepSeek / Gemini / Telegram / Email)\n" +
        "• 管理員登入密碼及個人資料"
      );
      if (!ok1) return;
      const typed = prompt("最後確認：請輸入 RESET 繼續回復出廠設定（取消請按 Cancel）：");
      if (!typed || typed.trim().toUpperCase() !== "RESET") {
        toast("已取消回復出廠設定");
        return;
      }
      resetBtn.disabled = true;
      try {
        const res = await api("/api/system/factory-reset", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ confirm: "RESET", reboot: true }),
        });
        toast(res.reply_yue || "已回復出廠設定，小飛俠正在重新開機...");
        alert("回復出廠設定完成！小飛俠即將重新開機。\n\n重啟後請喺小飛俠心口觸控螢幕選擇「是 (Yes)」重新連接 Wi-Fi 並查看新 IP 地址。");
      } catch (e) {
        toast(e.message || "Factory reset failed");
        resetBtn.disabled = false;
      }
    });
  }
}

let _bootedOnce = false;
async function initAfterAuth() {
  await refreshState();
  refreshSkillsOverview();
  connectWS();
  if (!_bootedOnce) {
    _bootedOnce = true;
    if (state.driver && state.driver.driver === "atom_standalone") {
      const asToggle = document.getElementById("autoSpeakToggle");
      if (asToggle) asToggle.checked = false; // ATOM's own built-in speaker speaks directly!
    }
    appendChat(
      "bot",
      "哈囉！我係阿童木（ATOM）！你可以直接同我用廣東話傾計，或者撳「🤖 ATOM Mic (4s)」用我機身咪高峰同我講嘢！"
    );
  }
}

(async function boot() {
  wireEvents();
  const st = await api("/api/auth/status");
  if (!st.auth_enabled || st.authenticated) {
    hideAuthGate();
    await initAfterAuth();
  } else {
    showAuthGate(!st.password_configured);
  }
})();
