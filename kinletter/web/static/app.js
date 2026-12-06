// kinletter 操作画面
const $ = (id) => document.getElementById(id);
const STATUS = {
  draft: "承認待ち", queued: "書き出し待ち", printing: "書いています",
  done: "完了", error: "エラー", cancelled: "取り消し",
};
let me = {};
let mode = "auto";
let filter = "active";
let jobs = [];

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const r = await fetch(path, opt);
  if (r.status === 401) { location.href = "/login"; throw new Error("ログインしてください"); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(j.error || `エラー（${r.status}）`); e.data = j; throw e; }
  return j;
}

function toast(text) {
  const t = $("toast");
  t.textContent = text; t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), 2600);
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// ───────── タブ ─────────
function showTab(name) {
  document.querySelectorAll(".tab").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name));
  ["compose", "jobs", "settings"].forEach((t) => ($(`tab-${t}`).hidden = t !== name));
  if (name === "settings") refreshStatus();
  if (name === "jobs") loadJobs();
}
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
$("robotPill").addEventListener("click", () => {
  showTab("compose");
  $("statusStrip").scrollIntoView({ behavior: "smooth", block: "start" });
});

// ───────── 手紙を作る ─────────
function letterData() {
  return {
    body: $("body").value,
    copies: $("copies").value, mode, layout: $("layout").value, h: $("h").value,
  };
}

function renderPreview(pv, paper, problemsEl, statsEl) {
  paper.querySelector(".pv-empty")?.remove();
  paper.querySelector("svg")?.remove();
  if (pv.svg) paper.insertAdjacentHTML("afterbegin", pv.svg);
  const probs = pv.problems || [];
  problemsEl.hidden = probs.length === 0;
  problemsEl.innerHTML = probs.map((p) => `<li>${esc(p)}</li>`).join("");
  if (statsEl) {
    const small = pv.h && pv.h_min && pv.h <= pv.h_min + 0.05;
    statsEl.textContent = pv.h ? `文字 ${pv.h}mm ・ ${pv.columns}列 ・ 線 ${pv.strokes}本`
      + (small ? `（文章が長いので、いちばん小さい大きさです。短くすると大きくなります）` : "") : "";
    statsEl.classList.toggle("warn", !!small);
  }
}

let pvSeq = 0;
async function preview() {
  const d = letterData();
  if (!d.body.trim() && !(mode === "manual" && d.layout.trim())) return null;
  const seq = ++pvSeq;
  $("pvBusy").hidden = false;
  try {
    const pv = await api("/api/preview", d);
    if (seq !== pvSeq) return null;           // 古い結果は捨てる
    renderPreview(pv, $("pvPaper"), $("pvProblems"), $("pvStats"));
    return pv;
  } catch (e) {
    $("composeMsg").className = "msg ng"; $("composeMsg").textContent = e.message;
    return null;
  } finally {
    if (seq === pvSeq) $("pvBusy").hidden = true;
  }
}

let pvTimer;
function schedulePreview() {
  clearTimeout(pvTimer);
  pvTimer = setTimeout(preview, 900);
}
["body", "layout", "h"].forEach((id) => $(id).addEventListener("input", () => {
  if (id === "body") $("bodyCount").textContent = `${$("body").value.replace(/\s/g, "").length}字`;
  $("composeMsg").textContent = "";
  schedulePreview();
}));

document.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", async () => {
  mode = b.dataset.mode;
  document.querySelectorAll(".seg button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  $("manualBox").hidden = mode !== "manual";
  if (mode === "manual" && !$("layout").value.trim()) await fillLayout();
  schedulePreview();
}));

async function fillLayout() {
  const d = { ...letterData(), mode: "auto" };
  if (!d.body.trim()) { toast("先に本文を入れてください"); return; }
  const pv = await api("/api/preview", d);
  $("layout").value = pv.layout_text || "";
  $("h").value = "";
}
$("fillLayout").addEventListener("click", async () => { await fillLayout(); schedulePreview(); });

$("submitBtn").addEventListener("click", async () => {
  const btn = $("submitBtn");
  btn.disabled = true;
  const msg = $("composeMsg");
  try {
    const { job } = await api("/api/jobs", letterData());
    msg.className = "msg ok";
    msg.textContent = job.status === "draft" ? `依頼しました（No.${job.id}）。承認されたら書きます。`
                                              : `依頼しました（No.${job.id}）。順番に書きます。`;
    ["body", "layout", "situation"].forEach((id) => ($(id).value = ""));
    $("copies").value = 1; $("bodyCount").textContent = "0字";
    refreshStatus();
  } catch (e) {
    msg.className = "msg ng";
    msg.textContent = e.message + (e.data?.problems ? "：" + e.data.problems.join(" / ") : "");
  } finally {
    btn.disabled = false;
  }
});

$("aiBtn").addEventListener("click", async () => {
  const btn = $("aiBtn");
  btn.disabled = true; btn.textContent = "作っています…";
  try {
    const { body } = await api("/api/ai/body", {
      situation: $("situation").value,
    });
    $("body").value = body;
    $("body").dispatchEvent(new Event("input"));
  } catch (e) { toast(e.message); }
  finally { btn.disabled = false; btn.textContent = "AI で作る"; }
});

// ───────── 一覧 ─────────
const FILTERS = {
  active: ["draft", "queued", "printing", "error"], done: ["done", "cancelled"],
};
document.querySelectorAll("#filters button").forEach((b) => b.addEventListener("click", () => {
  filter = b.dataset.f;
  document.querySelectorAll("#filters button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  renderJobs();
}));

async function loadJobs() {
  try { jobs = (await api("/api/jobs")).jobs; renderJobs(); } catch (e) { toast(e.message); }
}

function jobButtons(j) {
  const b = [`<button class="btn small" data-view="${j.id}">見る</button>`];
  if (j.status === "draft") b.push(`<button class="btn small primary" data-op="approve" data-id="${j.id}">承認</button>`);
  if (["error", "cancelled"].includes(j.status)) b.push(`<button class="btn small" data-op="retry" data-id="${j.id}">もう一度</button>`);
  if (["draft", "queued"].includes(j.status)) b.push(`<button class="btn small danger" data-op="cancel" data-id="${j.id}">取り消す</button>`);
  return b.join("");
}

function jobTitle(j) {
  const to = [j.company, j.recipient].filter(Boolean).join(" ");
  if (to) return to;
  const head = String(j.body || j.layout || "").replace(/\s+/g, " ").trim();
  return head || "（本文なし）";
}

function renderJobs() {
  const show = FILTERS[filter];
  const list = jobs.filter((j) => !show || show.includes(j.status));
  $("jobs").innerHTML = list.length ? list.map((j) => `
    <div class="card job">
      <div class="job-id">No.<b>${esc(j.id)}</b></div>
      <div class="job-main">
        <div class="job-to">${esc(jobTitle(j))}</div>
        ${(j.company || j.recipient) ? `<div class="job-body">${esc(j.body || "")}</div>` : ""}
        <div class="job-meta">${j.staff ? esc(j.staff) + " ・ " : ""}${esc(j.created_at)} ・ ${j.done_copies}/${j.copies}枚</div>
        ${j.note ? `<div class="job-note">${esc(j.note)}</div>` : ""}
      </div>
      <div class="job-side"><span class="chip ${j.status}">${STATUS[j.status] || j.status}</span>${jobButtons(j)}</div>
    </div>`).join("") : `<div class="empty">ここに出す依頼はありません</div>`;
}

$("jobs").addEventListener("click", async (ev) => {
  const view = ev.target.closest("[data-view]");
  const op = ev.target.closest("[data-op]");
  if (view) return openPreview(view.dataset.view);
  if (!op) return;
  try {
    await api(`/api/jobs/${op.dataset.id}/${op.dataset.op}`, {});
    toast({ approve: "承認しました", retry: "書き出し待ちに戻しました", cancel: "取り消しました" }[op.dataset.op]);
    loadJobs(); refreshStatus();
  } catch (e) { toast(e.message); }
});

async function openPreview(id) {
  const j = jobs.find((x) => String(x.id) === String(id));
  $("modalTitle").textContent = `No.${id}`;
  $("modalPaper").innerHTML = `<div class="pv-empty">計算中…</div>`;
  $("modalProblems").hidden = true;
  $("modal").hidden = false;
  try { renderPreview(await api(`/api/jobs/${id}/preview`), $("modalPaper"), $("modalProblems")); }
  catch (e) { $("modalPaper").innerHTML = `<div class="pv-empty">${esc(e.message)}</div>`; }
}
$("modalClose").addEventListener("click", () => ($("modal").hidden = true));
$("modal").addEventListener("click", (e) => { if (e.target === $("modal")) $("modal").hidden = true; });

// ───────── ロボット ─────────
function dotClass(r) {
  if (!r.online) return "dot stop";
  if (r.state === "書き込み中" || r.state === "紙の交換待ち") return "dot busy";
  if (String(r.state).includes("エラー")) return "dot stop";
  if (r.state === "一時停止中" || r.state === "再起動中") return "dot pause";
  return "dot on";
}

async function refreshStatus() {
  try {
    const { robot, counts, notify, server_version } = await api("/api/robot-status");
    renderNotify(notify);
    renderVersion(robot, server_version);
    const text = robot.online ? robot.state + (robot.job ? `（No.${robot.job}）` : "") : "ロボットPC オフライン";
    $("robotDot").className = dotClass(robot);
    $("robotText").textContent = text;
    $("countWaiting").textContent = (counts.draft || 0) + (counts.queued || 0) + (counts.printing || 0);
    renderRobot(robot);
  } catch (e) { /* 次の周回で */ }
}

// 状態ごとに「いま押すボタン」を1つだけ大きく出す
const MAIN = {
  "一時停止中":   { help: "紙とペンをセットし、本文の上の「位置合わせ」で紙の左下に合わせてから書き始めます。", main: ["resume", "書き始める"] },
  "待機中":       { help: "依頼が来たら自動で書きます。", sub: [["pause", "一時停止"]] },
  "書き込み中":   { help: "", main: ["pause", "一時停止"], sub: [["cancel", "いまの1通を中止"]] },
  "紙の交換待ち": { help: "1枚書き終わりました。新しい便箋に替えて押してください。", main: ["next", "紙を替えた"], sub: [["cancel", "いまの1通を中止"]] },
  "エラーで停止中": { help: "紙と機械を確かめてから押してください。止まった理由は「依頼の一覧」にあります。", main: ["resume", "確かめたので再開"] },
  "再起動中":     { help: "ロボットPCが最新版を取り込んでいます。1分ほどで戻ります。" },
};

function renderRobot(r) {
  robotNow = r;
  $("stDot").className = dotClass(r);
  $("stText").textContent = r.online ? r.state : "オフライン";
  const m = r.online ? (MAIN[r.state] || {}) : { help: "ロボットPCの電源を入れてください（自動で起動します）。" };
  const sub = [];
  if (r.online && r.job) sub.push(`No.${r.job}`);
  if (m.help) sub.push(m.help);
  $("stSub").textContent = sub.join("　");
  $("mainAction").innerHTML = m.main
    ? `<button class="btn primary wide big" data-act="${m.main[0]}">${m.main[1]}</button>` : "";
  $("subActions").innerHTML = (m.sub || [])
    .map(([act, label]) => `<button class="linkbtn${act === "cancel" ? " danger-link" : ""}" data-act="${act}">${label}</button>`).join("");
  renderCalib(r.calibration, r.calibration_at);
  setManualEnabled();
}

// ロボットPCの版と画面の版を見比べる（違えば、ロボットPCが古い版のまま＝画面で直したことが効かない）
function renderVersion(r, serverV) {
  const rv = r.version || "";
  const el = $("versionLine");
  const banner = $("oldBanner");
  if (!r.online) { el.textContent = serverV ? `画面の版 ${serverV}` : ""; el.className = "hint"; banner.hidden = true; $("alignOld").hidden = true; return; }
  const old = !rv || (serverV && rv !== serverV);      // 版を送ってこないのは、さらに古い版
  el.textContent = old ? `ロボットPCが古い版です（ロボットPC ${rv || "不明"} ／ 画面 ${serverV || "—"}）`
                       : `ロボットPCは最新版です（${rv}）`;
  el.className = old ? "hint warn-text" : "hint";
  banner.hidden = !old;
  $("alignOld").hidden = !old;
  $("alignOldVer").textContent = old ? `ロボットPC ${rv || "不明"} ／ 画面 ${serverV || "—"}（2回押すと再起動。1分ほどで消えます）` : "";
  banner.innerHTML = old ? `ロボットPCが古い版のまま動いています（画面で直したことが効きません）
    <small>「設定」タブ →「更新・再起動」を2回押してください。1分たっても消えなければ、ロボットPCで worker の黒い画面を閉じて
    WORKER.bat をダブルクリックしてください。</small>` : "";
}

function renderNotify(n) {
  if (!n) return;
  const st = $("notifyState");
  st.className = n.configured ? "notify-state" : "notify-state off";
  st.textContent = n.configured ? `オン：${n.target}` : (n.problem || "未設定（DEPLOY.md の「チャット通知」）");
  const parts = [];
  if (n.configured) parts.push(`知らせること：${n.kinds.join("・")}`);
  if (n.last_sent) parts.push(`最後に送った時刻 ${n.last_sent}`);
  if (n.last_error) parts.push(`前回の失敗：${n.last_error}`);
  $("notifyDetail").textContent = parts.join(" ／ ");
  $("notifyTest").disabled = !n.configured;
}

$("notifyTest").addEventListener("click", async () => {
  const b = $("notifyTest");
  b.disabled = true;
  try { await api("/api/notify/test", {}); toast("テストを送りました。Google Chat を確認してください"); }
  catch (e) { toast(e.message); }
  finally { b.disabled = false; refreshStatus(); }
});

// ── 右上の座標（左下はいつも 0, 0）：届いた枠を欄に入れる。打ちかけの欄は上書きしない
let lastCalib = null;
const r1 = (v) => Math.round(v * 100) / 100;
function fillFrameForm(c, force = false) {
  if (!c) return;
  lastCalib = c;
  $("trLabel").textContent = `X${r1(c.frame_x0 + c.frame_w)}・Y${r1(c.frame_y0 + c.frame_h)} へ`;
  const vals = { trX: r1(c.frame_x0 + c.frame_w), trY: r1(c.frame_y0 + c.frame_h), fDX: c.text_dx, fDY: c.text_dy,
                 cTF: c.travel_feed, cSK: c.skew_comp };
  Object.entries(vals).forEach(([id, v]) => {
    const inp = $(id);
    if (!force && inp.classList.contains("dirty")) return;
    inp.value = v ?? "";
    inp.classList.remove("dirty");
  });
}
["trX", "trY", "fDX", "fDY", "cTF", "cSK"].forEach((id) => $(id).addEventListener("input", () => $(id).classList.add("dirty")));

$("topRightForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const x = Number($("trX").value), y = Number($("trY").value);
  if (!(x > 0) || !(y > 0)) {
    $("manualMsg").className = "msg ng"; $("manualMsg").textContent = "右上の X と Y を数字で入れてください";
    return;
  }
  // 左下はいつも原点 (0, 0)。右上の座標がそのまま幅と高さになる
  await manual("set_frame", { frame_x0: 0, frame_y0: 0, frame_w: x, frame_h: y });
  if ($("manualMsg").classList.contains("ok")) {
    ["trX", "trY"].forEach((id) => $(id).classList.remove("dirty"));
    $("manualMsg").textContent = `右上を X${x} Y${y} にしました（左下は 0, 0）`;
    schedulePreview();
  }
});

$("tuneSave").addEventListener("click", async () => {
  await manual("set_frame", { travel_feed: $("cTF").value || 0, skew_comp: $("cSK").value || 0 });
  if ($("manualMsg").classList.contains("ok")) {
    ["cTF", "cSK"].forEach((id) => $(id).classList.remove("dirty"));
    schedulePreview();
  }
});

$("offsetSave").addEventListener("click", async () => {
  await manual("set_frame", { text_dx: $("fDX").value || 0, text_dy: $("fDY").value || 0 });
  if ($("manualMsg").classList.contains("ok")) {
    ["fDX", "fDY"].forEach((id) => $(id).classList.remove("dirty"));
    schedulePreview();
  }
});

function renderCalib(c, at) {
  fillFrameForm(c);
  $("calib").innerHTML = c ? `
    <dt>枠</dt><dd>左下 (${c.frame_x0}, ${c.frame_y0}) ・ 幅${c.frame_w} × 高さ${c.frame_h}mm</dd>
    <dt>罫線</dt><dd>${c.rule_pitch}mm</dd>
    <dt>ペン</dt><dd>接地Z${c.pen_down_z} / 上げZ${c.pen_up_z}</dd>
    <dt>受信</dt><dd>${esc(at || "")}</dd>` : `<dt>受信</dt><dd>まだ届いていません</dd>`;
}

// ───────── 位置合わせ（手動操作）─────────
let robotNow = { online: false, state: "" };
let manualBusy = false;
let step = 1;
const MANUAL_MSG = {
  position: "位置を読んでいます…", jog: "動かしています…", pen: "ペンを上げ下げしています…",
  pen_jog: "ペンを動かしています…", set_pen_down: "紙に着く高さを保存しています…",
  set_origin: "原点を合わせています…", set_top_right: "枠を登録しています…", set_frame: "枠の数字を保存しています…",
  goto: "動かしています…", frame: "枠をなぞっています（20秒ほど）…",
};

function manualAllowed() {
  return robotNow.online && robotNow.state !== "書き込み中";
}

function setManualEnabled() {
  const ok = manualAllowed() && !manualBusy;
  document.querySelectorAll("#manualCard button, #manualCard input").forEach((b) => (b.disabled = !ok));
  if (!robotNow.online) $("manualHint").textContent = "ロボットPCで START.bat worker を起動すると動かせます。";
  else if (robotNow.state === "書き込み中") $("manualHint").textContent = "書いている最中は動かせません。";
  else $("manualHint").textContent = "PC ではキーボードの矢印キーでも動かせます。";
}

// ペンがいま上か下か（ペンを下げたあと、動かすと自動で上がる）
function showPen(kind, args) {
  const el = $("penNow");
  if (kind === "pen") {
    const down = args.to === "down";
    el.textContent = down ? "下（紙に着いています）" : "上";
    el.className = down ? "down" : "";
  } else if (["jog", "goto", "frame", "set_pen_down"].includes(kind)) {
    el.textContent = "上"; el.className = "";
  } else if (kind === "pen_jog") {
    el.textContent = "高さを合わせ中"; el.className = "";
  }
}

function showPos(r) {
  if (r && typeof r.x === "number") {
    $("posX").textContent = r.x.toFixed(1); $("posY").textContent = r.y.toFixed(1);
    if (typeof r.z === "number") $("posZ").textContent = r.z.toFixed(1);
    if (r.raw) $("rawStatus").textContent = "ロボットの返事：" + r.raw;
    // 打ち込み欄が空なら、いまの位置を入れておく（そこから数字を少し変えて動かせる）
    if ($("gotoX").value === "" && $("gotoY").value === "") { $("gotoX").value = r.x.toFixed(1); $("gotoY").value = r.y.toFixed(1); }
  }
}

$("gotoForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const x = $("gotoX").value.trim(), y = $("gotoY").value.trim();
  if (x === "" || y === "" || isNaN(Number(x)) || isNaN(Number(y))) {
    $("manualMsg").className = "msg ng"; $("manualMsg").textContent = "X と Y を数字で入れてください";
    return;
  }
  manual("goto", { to: "xy", x: Number(x), y: Number(y) });
});

async function manual(kind, args = {}) {
  if (manualBusy || !manualAllowed()) return;
  manualBusy = true; setManualEnabled();
  const msg = $("manualMsg");
  msg.className = "msg"; msg.textContent = MANUAL_MSG[kind] || "送っています…";
  try {
    const { id } = await api("/api/manual", { kind, args });
    const limit = Date.now() + (kind === "frame" ? 90000 : 40000);
    while (Date.now() < limit) {
      await new Promise((r) => setTimeout(r, 400));
      const r = await api(`/api/manual/${id}`);
      if (r.status === "done" || r.status === "error" || r.status === "expired") {
        if (r.status === "expired") throw new Error("ロボットPCが受け取りませんでした。もう一度押してください");
        showPos(r.result);
        if (r.status === "done") showPen(kind, args);
        msg.className = r.status === "done" ? "msg ok" : "msg ng";
        msg.textContent = r.result.message || (r.status === "done" ? "できました" : "できませんでした");
        if (r.result.calibration) renderCalib(r.result.calibration, "いま");
        return;
      }
    }
    throw new Error("ロボットPCからの返事がありません");
  } catch (e) {
    msg.className = "msg ng"; msg.textContent = e.message;
  } finally {
    manualBusy = false; setManualEnabled();
  }
}

// 1回で動かす量：入力欄に打つか、0.5〜50mm のボタンで選ぶ（ボタンを押すと入力欄にも入る）
function markStep() {
  document.querySelectorAll("#stepSel [data-step]").forEach((x) => x.setAttribute("aria-pressed", Number(x.dataset.step) === step));
}
document.querySelectorAll("#stepSel [data-step]").forEach((b) => b.addEventListener("click", () => {
  step = Number(b.dataset.step);
  $("stepInput").value = b.dataset.step;
  markStep();
}));
$("stepInput").addEventListener("input", () => {
  const v = Number($("stepInput").value);
  if (v > 0 && v <= 100) { step = v; markStep(); }
});
document.querySelectorAll("[data-pz]").forEach((b) => b.addEventListener("click", () => manual("pen_jog", { dz: Number(b.dataset.pz) })));
document.querySelectorAll("[data-jog]").forEach((b) => b.addEventListener("click", () => {
  const [sx, sy] = b.dataset.jog.split(",").map(Number);
  manual("jog", { dx: sx * step, dy: sy * step });
}));
document.querySelectorAll("[data-m]").forEach((b) => b.addEventListener("click", () => {
  const args = b.dataset.to ? { to: b.dataset.to } : {};
  manual(b.dataset.m, args);
}));
document.addEventListener("keydown", (e) => {
  if ($("alignModal").hidden || ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
  const dir = { ArrowUp: [0, 1], ArrowDown: [0, -1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[e.key];
  if (!dir) return;
  e.preventDefault();
  manual("jog", { dx: dir[0] * step, dy: dir[1] * step });
});

const ACT_LABEL = { cancel: "いまの1通を中止", restart: "更新・再起動" };
const ACT_DONE = { next: "次の1枚へ進みます", pause: "一時停止しました", resume: "書き始めます",
                   cancel: "中止の合図を送りました", restart: "更新・再起動します（1分ほどで戻ります）" };
document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-act]");
  if (!b) return;
  const act = b.dataset.act;
  if (ACT_LABEL[act] && !b.classList.contains("armed")) {   // 中止と再起動は2回押し（誤操作よけ）
    b.classList.add("armed");
    b.textContent = "もう一度押すと" + (act === "cancel" ? "中止" : "更新・再起動");
    setTimeout(() => { b.classList.remove("armed"); b.textContent = ACT_LABEL[act]; }, 3500);
    return;
  }
  b.disabled = true;
  try {
    await api("/api/robot-action", { action: act });
    toast(ACT_DONE[act]);
    setTimeout(refreshStatus, 1500);
  } catch (e) {
    toast(e.message);
  } finally {
    b.disabled = false;
    if (ACT_LABEL[act]) { b.classList.remove("armed"); b.textContent = ACT_LABEL[act]; }
  }
});

// ───────── 位置合わせの窓 ─────────
function openAlign() {
  $("alignModal").hidden = false;
  if (manualAllowed()) manual("position");          // 開いたらいまの位置を読む
}
function closeAlign() { $("alignModal").hidden = true; }
$("alignOpen").addEventListener("click", openAlign);
$("alignClose").addEventListener("click", closeAlign);
$("alignModal").addEventListener("click", (e) => { if (e.target === $("alignModal")) closeAlign(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { closeAlign(); $("modal").hidden = true; }
});

// ───────── はじめ ─────────
(async () => {
  me = await api("/api/me");
  $("aiBox").hidden = !me.ai;
  if (me.require_approval) $("submitBtn").textContent = "承認待ちとして依頼する";
  refreshStatus();
  setInterval(() => {
    if (document.hidden) return;
    refreshStatus();
    if (!$("tab-jobs").hidden) loadJobs();
  }, 5000);
})();
