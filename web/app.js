"use strict";
/* 三角洲行動 批量序號兌換工具 — 網頁端。憑證只在 Python 端，這裡永遠拿不到 token。 */
const $ = id => document.getElementById(id);
const api = () => window.pywebview && window.pywebview.api;
const app = $("app");
const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const state = {running: false, verifying: false, verified: false, clip: false, minInterval: 0.5, defaultInterval: 2.0};
let closing = false;

/* ---------- 錯誤回報（出錯時 Python 才會建立 crash_log） ---------- */
function reportError(text) {
  try { const a = api(); if (a) a.report_error(String(text).slice(0, 4000)); } catch (_) { /* 回報失敗也不能再出錯 */ }
}
window.addEventListener("error", e => reportError(`${e.message}\n${e.filename}:${e.lineno}:${e.colno}\n${e.error && e.error.stack || ""}`));
window.addEventListener("unhandledrejection", e => reportError(`未處理的 Promise 錯誤：${e.reason && (e.reason.stack || e.reason)}`));

/* ---------- 小工具 ---------- */
let toastTimer = 0;
function toast(text) {
  const e = $("toast");
  e.textContent = text;
  e.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => e.classList.remove("show"), 2400);
}
function setStatus(text) { $("status").textContent = text; }

/* ---------- 彈窗 ---------- */
let modalDone = null;
function closeModal(value) {
  if (!modalDone) return;
  const done = modalDone;
  modalDone = null;
  $("ov").classList.remove("show");
  done(value);
}
function dialog({title, text, buttons}) {
  if (modalDone) closeModal(false);
  $("dtitle").textContent = title;
  $("dtext").textContent = text;
  const box = $("dbtns");
  box.textContent = "";
  const list = buttons || [{label: "確定", kind: "primary", value: true}];
  let focus = null;
  for (const b of list) {
    const el = document.createElement("button");
    el.type = "button";
    el.className = "btn" + (b.kind ? " " + b.kind : "");
    el.textContent = b.label;
    el.onclick = () => closeModal(b.value);
    box.append(el);
    if (!focus || b.kind === "primary") focus = el;
  }
  const cancel = list.find(b => b.cancel);
  return new Promise(resolve => {
    modalDone = resolve;
    modalDone.cancelValue = cancel ? cancel.value : list[list.length - 1].value;
    $("ov").classList.add("show");
    if (focus) focus.focus();
  });
}
$("ov").addEventListener("mousedown", e => { if (e.target === $("ov") && modalDone) closeModal(modalDone.cancelValue); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && modalDone) closeModal(modalDone.cancelValue); });

/* ---------- 視窗控制 ---------- */
function settle() {
  const c = $("content");
  c.classList.remove("settle");
  void c.offsetWidth;
  c.classList.add("settle");
}
$("wmin").onclick = () => api() && api().win_minimize();
$("wmax").onclick = () => api() && api().win_toggle_maximize();
function doClose() {
  closing = true;
  app.style.removeProperty("--wt");
  app.classList.add("closing");
  api().win_close();
}
async function requestClose() {
  if (!api() || closing) return;
  const r = await api().request_close();
  if (r && r.running) {
    const ok = await dialog({
      title: "兌換進行中", text: "兌換進行中，確定要停止並結束嗎？",
      buttons: [{label: "繼續兌換", value: false, cancel: true}, {label: "停止並結束", kind: "danger", value: true}]});
    if (!ok) return;
    closing = true;                       // 擋掉重複點擊；實際關閉等 Python 通知 do_close
    $("stop").disabled = true;
    setStatus("正在停止…");
    await api().stop_and_close();
    return;
  }
  doClose();
}
$("wclose").onclick = requestClose;
// 標題列拖曳視窗由 Python 處理；最大化時不拖曳。雙擊改用兩次「按下」的間隔自己判斷（原生移動迴圈會吃掉放開事件）
const DBL_MS = 160;
let lastDown = {t: 0, x: 0, y: 0};
$("drag").onmousedown = e => {
  if (e.button !== 0 || !api()) return;
  e.preventDefault();
  const now = performance.now();
  if (now - lastDown.t <= DBL_MS && Math.abs(e.screenX - lastDown.x) <= 4 && Math.abs(e.screenY - lastDown.y) <= 4) {
    lastDown.t = 0;
    api().win_toggle_maximize();
    return;
  }
  lastDown = {t: now, x: e.screenX, y: e.screenY};
  if (app.dataset.max !== "1") api().win_start_drag();
};
document.querySelectorAll(".rs").forEach(h => h.onmousedown = e => { e.preventDefault(); api() && api().win_start_resize(h.dataset.e); });

/* ---------- 序號 ---------- */
function parseCodes(text) {
  const seen = new Set(), codes = [];
  for (const line of String(text).split(/\r?\n/)) {
    const code = line.trim();
    if (code && !seen.has(code)) { seen.add(code); codes.push(code); }
  }
  return codes;
}
function updateCount() {
  const text = `共 ${parseCodes($("codes").value).length} 組（已去除空白與重複）`;
  if ($("count").textContent !== text) $("count").textContent = text;
}
$("codes").addEventListener("input", updateCount);
$("clear").onclick = () => { if (state.running) return; $("codes").value = ""; updateCount(); };
$("import").onclick = async () => {
  if (state.running || !api()) return;
  const r = await api().import_codes();
  if (!r || r.cancelled || r.error === "busy") return;
  if (!r.ok) { dialog({title: "讀取失敗", text: `無法讀取檔案：${r.detail || ""}`}); return; }
  const box = $("codes"), current = box.value.trim();
  box.value = (current ? current + "\n" : "") + r.text.trim();
  updateCount();
};
$("paste").onclick = async () => {
  if (state.running || !api()) return;
  const text = await api().clip_text();
  if (!text) { toast("剪貼簿目前沒有可貼上的文字。"); pollClip(); return; }
  const box = $("codes"), existing = box.value;
  box.value = existing + (!existing || existing.endsWith("\n") ? "" : "\n") + text;
  box.scrollTop = box.scrollHeight;
  updateCount();
};
let clipBusy = false;
async function pollClip() {
  if (clipBusy || !api() || document.hidden) return;
  clipBusy = true;
  try {
    const has = !!(await api().clip_has_text());
    if (has !== state.clip) { state.clip = has; refreshButtons(); }
  } catch (_) { /* 視窗關閉中 */ }
  clipBusy = false;
}
setInterval(pollClip, 500);
window.addEventListener("focus", pollClip);

/* ---------- 按鈕狀態 ---------- */
function refreshButtons() {
  const run = state.running;
  $("clear").disabled = run;
  $("import").disabled = run;
  $("paste").disabled = run || !state.clip;
  $("load").disabled = run || state.verifying;
  $("start").disabled = run || state.verifying;
  if (!closing) $("stop").disabled = !run;
  syncSpin();
  $("pbar").classList.toggle("run", run);
  document.querySelector(".pstat").classList.toggle("run", run);
}

/* ---------- 兌換間隔：上下調整（每次 0.5 秒） ---------- */
const INTERVAL_STEP = 0.5;
const fmtInterval = v => v.toFixed(2).replace(/0$/, "");   // 2 → "2.0"、2.25 → "2.25"
function syncSpin() {
  const v = parseFloat($("interval").value);
  $("intup").disabled = state.running;
  $("intdn").disabled = state.running || (Number.isFinite(v) && v <= state.minInterval);
}
function stepInterval(dir) {
  if (state.running) return;
  const box = $("interval");
  let v = parseFloat(box.value);
  if (!Number.isFinite(v)) v = state.defaultInterval;   // 不是有效數字時，以預設值為基準
  v = Math.max(state.minInterval, Math.round((v + dir * INTERVAL_STEP) * 100) / 100);
  box.value = fmtInterval(v);
  syncSpin();
}
$("intup").onclick = () => stepInterval(1);
$("intdn").onclick = () => stepInterval(-1);
$("interval").addEventListener("input", syncSpin);
// 焦點在視窗內、且不在序號欄時，↑↓ 都能調整秒數（序號欄的↑↓照舊移動游標）；彈窗開著或啟動中不調整
document.addEventListener("keydown", e => {
  if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
  if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (modalDone || closing || app.classList.contains("booting")) return;
  if (e.target && e.target.id === "codes") return;
  e.preventDefault();   // 避免畫面被↑↓捲動
  stepInterval(e.key === "ArrowUp" ? 1 : -1);
});

/* ---------- 憑證 ---------- */
function setCred(s, text, sub, name) {
  $("cred").dataset.s = s;
  $("credtxt").textContent = text;
  const nameEl = $("credname");   // 「使用者」夾在狀態與 OpenID 之間；憑證沒有 user_name 時整行隱藏
  nameEl.hidden = !name;
  nameEl.textContent = name ? `使用者：${name}` : "";
  const el = $("credsub");
  el.hidden = !sub;
  el.textContent = sub || "";
}
function applyCredResult(r) {   // 按鈕選檔與拖放共用
  if (!r || r.cancelled || r.error === "busy") return;
  if (!r.ok && r.error === "read") { dialog({title: "讀取失敗", text: `無法讀取檔案：${r.detail || ""}`}); return; }
  state.verified = false;
  if (!r.ok) {
    setCred("fail", "找不到 openid / token");
    dialog({title: "格式錯誤", text: "檔案中找不到 openid 與 token。\n請確認是在已登入狀態下匯出，且包含 redeem.df.garena.sg 的 user_info Cookie。"});
    return;
  }
  state.verifying = true;
  setCred("checking", "已載入憑證　驗證中…");
  refreshButtons();
}
$("load").onclick = async () => {
  if (!api() || state.running || state.verifying) return;
  applyCredResult(await api().load_credentials());
};
function onVerify(e) {
  state.verifying = false;
  state.verified = !!e.ok;
  if (e.ok) {
    setCred("ok", "已載入憑證　驗證成功", `OpenID：${e.openid}`, e.user_name);
  } else {
    setCred("fail", "驗證失敗，請重新匯入");
    dialog({title: "驗證失敗", text: `憑證驗證未通過：${e.reason}`});
  }
  refreshButtons();
}

/* ---------- 兌換 ---------- */
const counts = {ok: 0, limit: 0, bad: 0, other: 0};
const CHIP = {ok: "cOk", limit: "cLimit", bad: "cBad", other: "cOther"};
function bump(key) {
  counts[key]++;
  const b = $(CHIP[key]);
  b.textContent = counts[key];
  const chip = b.parentElement;
  chip.classList.remove("tick");
  void chip.offsetWidth;
  chip.classList.add("tick");
}
function resetResults() {
  $("log").textContent = "";
  for (const k of Object.keys(counts)) { counts[k] = 0; $(CHIP[k]).textContent = "0"; }
  $("empty").classList.add("off");
  setProgress(0, 0);
}
function setProgress(i, total) {
  const pct = total ? Math.round(i / total * 100) : 0;
  $("pfill").style.width = pct + "%";
  $("pbar").setAttribute("aria-valuenow", pct);
  $("ptxt").textContent = total ? `${pct}%` : "";
}
function addRow(e) {
  const row = document.createElement("div");
  row.className = "row k-" + e.kind;
  const parts = [["tm", `[${e.time}]`], ["ix", `(${e.i}/${e.total})`], ["cd", e.code], ["ar", "→"], ["lb", e.label]];
  if (e.rcode !== "" && e.kind !== "ok") parts.push(["rc", `[${e.rcode}]`]);
  if (e.msg) parts.push(["ms", e.msg]);
  parts.forEach(([cls, text], idx) => {
    const s = document.createElement("span");
    s.className = cls;
    s.textContent = text;
    if (idx) row.append(" ");
    row.append(s);
  });
  const log = $("log");
  const stick = log.scrollHeight - log.scrollTop - log.clientHeight < 40;   // 使用者往上捲著看舊結果時，不要強制拉到底
  log.append(row);
  if (stick) log.scrollTop = log.scrollHeight;
  while (log.childElementCount > 5000) log.firstChild.remove();
  bump(e.kind === "ok" ? "ok" : e.kind === "warn" ? "limit" : e.kind === "bad" ? "bad" : "other");
  setProgress(e.i, e.total);
  setStatus(`進度 ${e.i}/${e.total}`);
}
function onStart(e) {
  resetResults();
  state.running = true;
  setStatus("執行中…");
  refreshButtons();
}
function onDone(e) {
  state.running = false;
  let summary = `完成：共處理 ${e.processed} 組，成功 ${e.ok} 組`;
  if (e.reason) summary += `（${e.reason}）`;
  setStatus(summary);
  refreshButtons();
}
$("start").onclick = async () => {
  if (!api() || state.running || state.verifying) return;
  const r = await api().start($("codes").value, $("interval").value);
  if (r.ok) {
    if (r.adjusted) { $("interval").value = r.interval; toast(`間隔不可低於 ${state.minInterval} 秒，已自動調整。`); }
    updateCount();
    return;
  }
  if (r.error === "no_creds") dialog({title: "缺少憑證", text: "請先匯入憑證 .txt 並通過驗證。"});
  else if (r.error === "no_codes") dialog({title: "沒有序號", text: "請貼上或匯入至少一組序號。"});
  else if (r.error === "bad_interval") { dialog({title: "間隔錯誤", text: "兌換間隔必須是數字。"}); $("interval").classList.remove("shake"); void $("interval").offsetWidth; $("interval").classList.add("shake"); }
};
$("stop").onclick = async () => {
  if (!api() || !state.running) return;
  $("stop").disabled = true;
  setStatus("正在停止…");
  await api().stop();
};
$("export").onclick = async () => {
  if (!api()) return;
  const r = await api().export_records();
  if (r.ok) toast("記錄已匯出（不含憑證）。");
  else if (r.error === "empty") toast("目前沒有可匯出的結果。");
  else if (r.error === "write") dialog({title: "匯出失敗", text: `無法寫入檔案：${r.detail || ""}`});
};

/* ---------- 拖放 .txt（Python 判斷是憑證還是序號，並直接讀檔；憑證不經過網頁） ---------- */
let FILE_DROP = false;   // 後端回報：這個 pywebview 版本能不能取得拖進來的檔案路徑
const dropOK = () => FILE_DROP && !state.running && !state.verifying && !modalDone;
const showDrop = on => { $("dropzone").classList.toggle("show", on); $("dropzone").setAttribute("aria-hidden", String(!on)); };
const hasFiles = dt => !!dt && Array.from(dt.types || []).includes("Files");
function onDropped(e) {
  if (e.busy) { toast("目前無法匯入：兌換進行中或憑證驗證中。"); return; }
  const notes = [];
  if (e.codes_files) {
    if (e.codes) {
      const box = $("codes"), before = parseCodes(box.value).length, current = box.value.trim();
      box.value = (current ? current + "\n" : "") + e.codes;
      updateCount();
      notes.push(`已匯入序號（新增 ${parseCodes(box.value).length - before} 組）`);
    } else notes.push("序號檔是空的");
  }
  if (e.cookie) applyCredResult(e.cookie);
  if (e.ignored) notes.push(`有多個憑證檔，只載入第一個，略過 ${e.ignored} 個`);
  if (e.bad && e.bad.length) notes.push("只支援 .txt 檔案");
  if (e.failed && e.failed.length) notes.push(`無法讀取：${e.failed.join("、")}`);
  if (notes.length) toast(notes.join("；"));
}
document.addEventListener("dragover", e => {   // 一定要擋下預設行為，否則 WebView 會跳去開啟那個檔案
  e.preventDefault();
  if (e.dataTransfer) e.dataTransfer.dropEffect = dropOK() ? "copy" : "none";
  showDrop(dropOK() && hasFiles(e.dataTransfer));
});
document.addEventListener("dragleave", e => { if (!e.relatedTarget) showDrop(false); });   // relatedTarget 為空：游標離開了整個視窗
document.addEventListener("drop", e => {
  e.preventDefault();
  showDrop(false);
  if (hasFiles(e.dataTransfer) && !FILE_DROP) toast("這個 pywebview 版本不支援拖放檔案，請改用按鈕匯入。");   // 檔案由後端（pywebview 的 drop 事件）處理
});

/* ---------- Python → 網頁 ---------- */
window.__py = e => {
  if (e.type === "row") addRow(e);
  else if (e.type === "start") onStart(e);
  else if (e.type === "done") onDone(e);
  else if (e.type === "verify") onVerify(e);
  else if (e.type === "dropped") onDropped(e);
  else if (e.type === "do_close") doClose();
  else if (e.type === "win") { app.dataset.max = e.maximized ? "1" : "0"; settle(); }
  else if (e.type === "winhide") { app.style.setProperty("--wt", (e.instant ? 0 : e.seconds) + "s"); app.classList.add("hiding"); void app.offsetWidth; }
  else if (e.type === "winshow") { app.style.setProperty("--wt", e.seconds + "s"); app.classList.remove("hiding"); }
};

/* ---------- 啟動流程（啟動畫面的進度是真的載入步驟，不是假的計時器） ---------- */
const sleep = ms => new Promise(r => setTimeout(r, ms));
const BOOT_MIN_MS = REDUCED ? 250 : 1900;   // 讓三角形描邊、填色、掃光完整播完
let bootTarget = 4, bootShown = 0;
const bootStart = performance.now();
function bootStage(pct) { bootTarget = Math.max(bootTarget, pct); }
const bootText = pct => pct <= 18.5 ? "正在載入元件" : pct <= 45.5 ? "正在連接程式" : pct <= 72.5 ? "正在準備介面" : "啟動完成";
function bootFrame() {
  const timeCap = Math.min(100, (performance.now() - bootStart) / BOOT_MIN_MS * 100);
  const goal = Math.min(bootTarget, timeCap);
  bootShown += (goal - bootShown) * 0.14 + (goal > bootShown ? 0.05 : 0);
  if (bootShown > goal) bootShown = goal;
  $("spbar").style.width = bootShown + "%";
  $("sppct").textContent = Math.floor(bootShown) + "%";
  $("sptext").textContent = bootText(bootShown);
  if (!bootFrame.stop) requestAnimationFrame(bootFrame);
}
requestAnimationFrame(bootFrame);

async function boot() {
  bootStage(18);
  await new Promise(resolve => {
    if (api()) resolve(); else window.addEventListener("pywebviewready", resolve, {once: true});
  });
  bootStage(45);
  const info = await api().get_info();
  state.minInterval = info.min_interval;
  document.title = info.name;
  $("ver").textContent = "v" + info.version;
  FILE_DROP = !!info.file_drop;
  state.defaultInterval = info.interval;
  $("interval").value = fmtInterval(Number(info.interval));
  $("intervalhint").textContent = `（最小 ${info.min_interval}）`;
  bootStage(72);
  await Promise.race([document.fonts.ready, sleep(1500)]);
  updateCount();
  refreshButtons();
  bootStage(100);
  while (bootShown < 99.4) await sleep(30);
  bootFrame.stop = true;
  $("spbar").style.width = "100%";
  $("sppct").textContent = "100%";
  await sleep(REDUCED ? 0 : 220);
  const splash = $("splash");
  splash.classList.add("out");
  app.classList.remove("booting");
  setTimeout(() => { splash.hidden = true; }, REDUCED ? 0 : 700);
  pollClip();
}
boot().catch(err => { reportError(`啟動流程錯誤：${err && (err.stack || err)}`); app.classList.remove("booting"); $("splash").hidden = true; });
