const state = {
  session: "default",
  courses: [],
  activeKey: null,
  detail: null,
  job: null,
  logCursor: 0,
  pollTimer: null,
  loginTimer: null,
};

const $ = (sel) => document.querySelector(sel);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};

async function api(path, options) {
  const res = await fetch(path, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `${res.status} ${res.statusText}`);
  return data;
}

function fmtSec(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h) return `${h}h${String(m).padStart(2, "0")}m`;
  if (m) return `${m}m${String(s).padStart(2, "0")}s`;
  return `${s}s`;
}

/* ---------- 状态栏 ---------- */
async function loadStatus() {
  try {
    const info = await api(`/api/status?session=${state.session}`);
    state.configured = Boolean(info.cookie_ready);
    $("#health-dot").className = "dot " + (info.cookie_ready ? "ok" : "bad");
    $("#version").textContent = "v" + info.version;
    const bits = [];
    if (info.uid) bits.push(`uid ${info.uid}`);
    if (info.fid) bits.push(`fid ${info.fid}`);
    bits.push(info.llm.configured ? `模型 ${info.llm.model}` : "未配置模型（只能靠题库）");
    if (info.bank) bits.push(`题库 ${info.bank.bank || 0} 题`);
    if (!info.cookie_ready) bits.push("还没配登录态，点右上角「设置」");
    $("#meta").textContent = bits.join(" · ");
  } catch (err) {
    $("#health-dot").className = "dot bad";
    $("#meta").textContent = String(err.message || err);
  }
}

/* ---------- 课程列表 ---------- */
async function loadCourses(force) {
  $("#courses-hint").textContent = "读取中…";
  if (force) await api("/api/refresh", { method: "POST" });
  try {
    state.courses = await api(`/api/courses?session=${state.session}`);
    renderCourses();
    $("#courses-hint").textContent = `${state.courses.length} 门`;
  } catch (err) {
    $("#courses-hint").textContent = "读取失败";
    $("#course-list").replaceChildren(el("li", "dim", String(err.message || err)));
  }
}

function renderCourses() {
  const list = $("#course-list");
  list.replaceChildren();
  state.courses.forEach((course) => {
    const li = el("li");
    if (course.key === state.activeKey) li.classList.add("active");
    li.append(el("span", "idx", String(course.index)), el("span", "nm", course.name));
    li.addEventListener("click", () => selectCourse(course.key));
    list.append(li);
  });
}

async function selectCourse(key, force) {
  state.activeKey = key;
  renderCourses();
  $("#detail-empty").classList.add("hidden");
  $("#detail-body").classList.remove("hidden");
  $("#course-title").textContent = "读取中…";
  try {
    const detail = await api(`/api/course/${encodeURIComponent(key)}?session=${state.session}${force ? "&force=1" : ""}`);
    state.detail = detail;
    renderDetail(detail);
  } catch (err) {
    $("#course-title").textContent = "读取失败";
    $("#course-key").textContent = String(err.message || err);
  }
}

function bar(label, done, total, extra) {
  const wrap = el("div", "bar-item");
  const head = el("div", "label");
  head.append(el("span", null, label), el("span", null, `${done} / ${total}${extra || ""}`));
  const track = el("div", "bar");
  const fill = el("i");
  fill.style.width = total ? `${Math.min(100, (done / total) * 100)}%` : "0%";
  track.append(fill);
  wrap.append(head, track);
  return wrap;
}

function renderDetail(detail) {
  $("#course-title").textContent = detail.course.name;
  const s = detail.summary;
  const pending = Math.max(0, s.video_total - s.video_done);
  const docPending = Math.max(0, (s.doc_total || 0) - (s.doc_done || 0));
  $("#course-key").textContent =
    `${detail.course.course_id} / ${detail.course.class_id} · 剩余 ${fmtSec(s.video_seconds)} · ` +
    `${pending} 个视频 + ${docPending} 个文档待刷`;
  $("#bars").replaceChildren(
    bar("视频任务点", s.video_done, s.video_total),
    bar("文档 / PPT", s.doc_done || 0, s.doc_total || 0),
    bar("章节测验", s.work_done, s.work_total),
  );
  renderVideos(detail.videos.concat(detail.docs || []));
  renderQuizzes(detail.works);
}

function renderVideos(videos) {
  const body = $("#video-table tbody");
  body.replaceChildren();
  if (!videos.length) {
    const tr = el("tr");
    const td = el("td", "dim", "这门课没有视频 / 文档任务点");
    td.colSpan = 6;
    tr.append(td);
    body.append(tr);
    return;
  }
  videos.forEach((v) => {
    const isDoc = v.kind === "doc" || v.kind === "read";
    const tr = el("tr");
    const status = el("span", "tag " + (v.finished ? "ok" : "todo"), v.finished ? "已完成" : "待刷");
    const pct = v.duration ? Math.min(100, (v.play_time / v.duration) * 100) : 0;
    const barCell = el("td");
    const mini = el("div", "mini-bar");
    const fill = el("i");
    fill.style.width = `${pct}%`;
    mini.append(fill);
    barCell.append(mini);
    tr.append(
      el("td", null, ""),
      el("td", null, v.name || v.object_id),
      el("td", "dim", isDoc ? "文档/PPT" : "视频"),
      el("td", "num", v.duration ? fmtSec(v.duration) : "—"),
      el("td", "num", v.duration ? fmtSec(v.play_time) : "—"),
      barCell,
    );
    tr.firstChild.append(status);
    body.append(tr);
  });
}

function renderQuizzes(works) {
  const body = $("#quiz-table tbody");
  body.replaceChildren();
  if (!works.length) {
    const tr = el("tr");
    const td = el("td", "dim", "这门课没有章节测验");
    td.colSpan = 3;
    tr.append(td);
    body.append(tr);
    return;
  }
  works.forEach((w) => {
    const tr = el("tr");
    const status = el("span", "tag " + (w.finished ? "ok" : "todo"), w.finished ? "已交卷" : "待做");
    const cell = el("td");
    cell.append(status);
    tr.append(cell, el("td", null, w.name || "—"), el("td", "num", w.work_id || "—"));
    body.append(tr);
  });
}

/* ---------- 作业 ---------- */
function setBusy(busy) {
  $("#btn-run-video").disabled = busy;
  $("#btn-run-quiz").disabled = busy;
}

async function runJob(mode) {
  if (!state.activeKey) return;
  const body = {
    mode,
    session: state.session,
    course: state.activeKey,
    parallel: Number($("#in-parallel").value || 8),
    interval: Number($("#in-interval").value || 30),
    jump: Number($("#in-jump").value || 60),
    dry_run: $("#in-dry").checked,
    verify: $("#in-verify").checked,
  };
  try {
    const data = await api("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    state.job = data.job;
    state.logCursor = 0;
    $("#log").textContent = "";
    setBusy(true);
    startPolling();
  } catch (err) {
    appendLog(`[启动失败] ${err.message || err}`);
  }
}

function appendLog(line) {
  const box = $("#log");
  box.append(document.createTextNode(line + "\n"));
  box.scrollTop = box.scrollHeight;
}

function startPolling() {
  stopPolling();
  state.pollTimer = setInterval(pollJob, 800);
  pollJob();
}

function stopPolling() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = null;
}

async function pollJob() {
  if (!state.job) return;
  try {
    const snap = await api(`/api/job/${state.job.id}/events?after=${state.logCursor}`);
    (snap.lines || []).forEach(appendLog);
    state.logCursor = snap.next;
    const pill = $("#job-status");
    pill.textContent = {
      running: "运行中", done: "已完成", failed: "失败", cancelled: "已取消",
    }[snap.status] || snap.status;
    pill.className = "pill " + snap.status;
    if (snap.status !== "running") {
      stopPolling();
      setBusy(false);
      if (snap.summary) appendLog("— " + snap.summary);
      if (snap.error) appendLog("[错误] " + snap.error);
      if (state.activeKey) selectCourse(state.activeKey, true);
      loadStatus();
    }
  } catch (err) {
    stopPolling();
    setBusy(false);
    appendLog(`[轮询失败] ${err.message || err}`);
  }
}

/* ---------- 登录 ---------- */
async function doLogin(mode) {
  const account = $("#in-account").value.trim();
  const password = $("#in-password").value;
  if (mode === "password" && (!account || !password)) {
    $("#login-msg").textContent = "手机号和密码都要填；想扫码就点「用浏览器登录」。";
    return;
  }
  $("#btn-login").disabled = true;
  $("#btn-login-browser").disabled = true;
  $("#login-msg").textContent = mode === "browser" ? "正在打开浏览器窗口…" : "登录中…";
  try {
    const res = await api("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session: $("#in-session").value.trim() || "default", mode, account, password }),
    });
    $("#login-msg").textContent = res.message || (res.ok ? "登录成功" : "登录失败");
    if (res.ok) {
      $("#in-password").value = "";
      if (mode === "password") {
        await loadStatus();
        await loadSettings(true);
        await loadCourses(true);
      } else {
        watchLogin();
      }
    }
  } catch (err) {
    $("#login-msg").textContent = `登录失败：${err.message || err}`;
  } finally {
    $("#btn-login").disabled = false;
    $("#btn-login-browser").disabled = false;
  }
}

/* 浏览器登录是在后台线程等用户操作，这里轮询状态 */
function watchLogin() {
  clearTimeout(state.loginTimer);
  const tick = async () => {
    try {
      const cfg = await api(`/api/setup?session=${encodeURIComponent(state.session)}`);
      const st = cfg.login || {};
      $("#login-msg").textContent = st.message || "等待登录…";
      if (!st.running) {
        if (cfg.cookie_ready) {
          await loadStatus();
          await loadSettings(true);
          await loadCourses(true);
          $("#login-msg").textContent = `已登录 uid ${cfg.uid}`;
        }
        return;
      }
    } catch (err) {
      /* 忽略轮询错误，下一轮再试 */
    }
    state.loginTimer = setTimeout(tick, 1500);
  };
  tick();
}

/* ---------- 设置 ---------- */
async function loadSettings(prefill) {
  try {
    const cfg = await api(`/api/setup?session=${encodeURIComponent(state.session)}`);
    $("#in-session").value = cfg.session || "default";
    $("#in-base").value = cfg.llm_base || "";
    $("#in-model").value = cfg.llm_model || "";
    if (prefill) {
      $("#in-api-key").value = "";
    }
    $("#setup-hint").textContent = cfg.cookie_ready
      ? `已登录 uid ${cfg.uid} · 数据在 ${cfg.home}`
      : `还没配登录态 · 数据会存到 ${cfg.home}`;
  } catch (err) {
    $("#setup-hint").textContent = String(err.message || err);
  }
}

async function saveSettings() {
  const body = {
    session: $("#in-session").value.trim() || "default",
    cookie: $("#in-cookie").value.trim(),
    api_key: $("#in-api-key").value.trim(),
    base: $("#in-base").value.trim(),
    model: $("#in-model").value.trim(),
  };
  $("#setup-msg").textContent = "保存中…";
  try {
    await api("/api/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    state.session = body.session;
    $("#in-cookie").value = "";
    $("#in-api-key").value = "";
    $("#setup-msg").textContent = "已保存。正在重新扫描课程…";
    await loadSettings(true);
    await loadStatus();
    await loadCourses(true);
    $("#setup-msg").textContent = "已保存，可以开始用了。";
  } catch (err) {
    $("#setup-msg").textContent = `保存失败：${err.message || err}`;
  }
}

/* ---------- 刷新后重新接上正在跑的作业 ---------- */
async function loadActiveJob() {
  try {
    const jobs = await api("/api/jobs");
    const running = jobs.find((j) => j.status === "running");
    if (!running) return;
    state.job = running;
    state.logCursor = 0;
    $("#log").textContent = "";
    setBusy(true);
    startPolling();
  } catch (err) {
    /* 没有作业就算了 */
  }
}

/* ---------- 事件绑定 ---------- */document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
    const name = tab.dataset.tab;
    $("#pane-video").classList.toggle("hidden", name !== "video");
    $("#pane-quiz").classList.toggle("hidden", name !== "quiz");
  });
});

$("#btn-refresh").addEventListener("click", async () => {
  await loadCourses(true);
  if (state.activeKey) await selectCourse(state.activeKey, true);
  loadStatus();
});

$("#btn-run-video").addEventListener("click", () => runJob("video"));
$("#btn-run-quiz").addEventListener("click", () => runJob("quiz"));

$("#btn-settings").addEventListener("click", async () => {
  const box = $("#setup");
  const hiding = !box.classList.contains("hidden");
  box.classList.toggle("hidden", hiding);
  if (!hiding) await loadSettings(true);
});
$("#btn-setup-close").addEventListener("click", () => $("#setup").classList.add("hidden"));
$("#btn-setup-save").addEventListener("click", saveSettings);
$("#btn-login").addEventListener("click", () => doLogin("password"));
$("#btn-login-browser").addEventListener("click", () => doLogin("browser"));

$("#btn-cancel").addEventListener("click", async () => {
  if (!state.job) return;
  try {
    await api(`/api/job/${state.job.id}/cancel`, { method: "POST" });
  } catch (err) {
    appendLog(`[取消失败] ${err.message || err}`);
  }
});

(async function init() {
  await loadStatus();
  if (!state.configured) {
    $("#setup").classList.remove("hidden");
    await loadSettings(true);
  }
  await loadCourses(false);
  await loadActiveJob();
})();
