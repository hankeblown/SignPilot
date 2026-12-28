(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = {
    data: null, busy: false, checking: false, page: "today", days: 7,
    expanded: new Map(), more: new Set(), themeBusy: false,
    recordPage: 1, recordPages: 1, recordRequest: 0, searchTimer: null,
    generation: 0, filter: "active", visible: [], offline: false, rowsHtml: null,
    logBoundary: null, modalOk: null, claimGuard: null,
  };

  const ST = {
    CLAIMED: "已领取", ALREADY: "今天已领", READY: "可领取", DONE: "已完成",
    FAILED: "失败", SKIPPED: "已跳过", UNVERIFIED: "未核验", DUPLICATE: "已记录", UNAVAILABLE: "暂不可领",
  };
  const OK_STATUS = ["CLAIMED", "ALREADY", "DONE", "READY"];
  const TRUST_LABEL = { builtin: "内置", verified: "已验证", community: "社区", local: "本地" };
  const RISK_LABEL = { low: "低风险", medium: "中风险", high: "高风险" };
  const ERROR_TEXT = {
    AUTH_EXPIRED: "登录信息可能已过期，请重新填写",
    SCHEMA_CHANGED: "平台接口有变化，请在详情中检测修复",
    RATE_LIMITED: "平台限流，请稍后再试",
    NETWORK: "网络异常，请稍后再试",
    VERIFY_FAILED: "未确认到账，请稍后再查询",
    ASSERTION_FAILED: "返回结果异常，请稍后重试",
    POLICY_DENIED: "被安全策略拒绝",
  };


  function friendlyMsg(r) {
    if (!r) return "还没运行过";
    if (r.status === "DUPLICATE") return "今天已领取过";
    if (r.status === "ALREADY") return "今天已领取";
    if (r.status === "CLAIMED") return r.message || "领取成功";
    if (r.status === "READY") return "今天可以领取";
    if (r.status === "FAILED") return ERROR_TEXT[r.error_code] || "领取失败，可稍后重试";
    if (r.status === "SKIPPED") return "已跳过";
    return r.message || ST[r.status] || "";
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  async function api(path, body) {
    const opts = { method: body === undefined ? "GET" : "POST", credentials: "same-origin", headers: {} };
    if ((path === "/api/state" || path === "/api/ledger/search") && typeof AbortSignal.timeout === "function") {
      opts.signal = AbortSignal.timeout(12000);
    }
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(path, opts);
    let j = null;
    try { j = await r.json(); } catch (_) { j = null; }
    if (!r.ok) throw new Error((j && j.message) || ("HTTP " + r.status));
    return j || { ok: false, message: "空响应" };
  }

  function toast(msg, isErr) {
    const el = document.createElement("div");
    el.className = "toast" + (isErr ? " err" : "");
    el.textContent = msg;
    $("toastWrap").appendChild(el);
    setTimeout(() => el.remove(), 4000);
  }

  function icon(name, cls = "") {
    return '<svg aria-hidden="true" class="ico ' + cls + '"><use href="#i-' + name + '"/></svg>';
  }

  const fmt = (n) => Number(n).toLocaleString("zh-CN", { maximumFractionDigits: 8 });
  const signed = (n) => (n > 0 ? "+" : "") + fmt(n);
  function amountLabel(n) {
    const label = signPilotDashboard.amountLabel(n);
    if (Math.abs(n) < 10000) return esc(label);
    return '<span class="compact-amount" title="' + esc(signed(n)) + '" role="img" aria-label="' +
      esc(signed(n)) + '">' + esc(label) + '</span>';
  }
  const empty = (text) => '<div class="empty">' + icon("empty") + esc(text) + '</div>';
  function paint(el, html) {
    // Don't discard focus, text selection or scroll offsets on idle polls.
    if (el.rendered !== html) {
      el.innerHTML = html;
      el.rendered = html;
    }
  }

  function applyTheme(theme) {
    const dark = theme === "dark";
    const label = dark ? "切换到浅色主题" : "切换到深色主题";
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    $("btnTheme").title = label;
    $("btnTheme").setAttribute("aria-label", label);
    try { localStorage.setItem("sp-theme", dark ? "dark" : "light"); } catch (_) {}
  }

  async function switchTheme() {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    const prev = document.documentElement.dataset.theme;
    state.themeBusy = $("btnTheme").disabled = true;
    applyTheme(next);
    try {
      const response = await api("/api/config", { theme: next });
      if (!response.ok) throw new Error(response.message || "保存失败");
      if (state.data) state.data.settings.theme = next;
    } catch (e) {
      applyTheme(prev);
      toast("未能更改主题，" + e.message, true);
    } finally { state.themeBusy = $("btnTheme").disabled = false; }
  }

  function choosePanel(key, suffix, value) {
    document.querySelectorAll("[data-" + key + "]").forEach((btn) => {
      const selected = btn.dataset[key] === value;
      $(btn.dataset[key] + suffix).hidden = !selected;
      if (key === "page") {
        if (selected) btn.setAttribute("aria-current", "page");
        else btn.removeAttribute("aria-current");
      } else btn.setAttribute("aria-pressed", String(selected));
    });
  }

  function navigate(page, resetScroll = true) {
    state.page = page;
    choosePanel("page", "Page", page);
    if (resetScroll) window.scrollTo(0, 0);
    if (state.data) renderAll();
    if (page !== "records") {
      state.recordRequest++;
      $("ledgerBody").removeAttribute("aria-busy");
    }
  }

  async function refresh() {
    const generation = ++state.generation;
    state.refreshing = generation;
    try {
      const st = await api("/api/state");
      if (generation !== state.generation) return;
      if (!st.ok) throw new Error(st.message || "数据读取失败");
      const firstLoad = !state.data;
      if (firstLoad && !themeOverride && st.settings?.theme) applyTheme(st.settings.theme);
      state.data = st;
      state.offline = false;
      $("connectionNotice").hidden = true;
      renderAll();
      if (firstLoad) {
        if (initialModal === "add" && !st.demo) openAddModal();
        else if (initialModal === "settings") openSettings();
        else if (initialModal === "agents" && !st.demo) openAgentModal();
      }
    } catch (err) {
      if (generation !== state.generation) return;
      state.offline = true;
      $("connectionNotice").hidden = false;
      $("connectionText").textContent = state.data ? "连接中断，当前显示上次获取的数据。请检查本地服务。"
        : "无法连接本地服务。请从托盘重新打开控制台。";
      if (!state.data) $("todayNote").textContent = "等待连接本地服务…";
      updateActions();
    } finally {
      if (state.refreshing === generation) state.refreshing = 0;
    }
  }

  function renderAll() {
    const d = state.data;
    if (!d) return;
    $("demoFoot").hidden = $("demoNotice").hidden = !d.demo;
    $("aboutVer").textContent = "SignPilot v" + d.version;
    const pending = d.pending_approval;
    $("approvalNote").hidden = !pending;
    if (pending) {
      $("pendingText").textContent = pending.scopes.length + " 个平台等待人工授权 · 约 " + pending.expires_in + " 秒后失效";
      $("resumeApproval").onclick = () => confirmBatch(pending.scopes, pending.approval_id);
    }
    $("btnDemo").hidden = $("btnScanAgents").hidden = $("btnAdd").hidden = d.demo;
    if (state.page === "today") {
      renderServices(d.services || []);
      renderTrend(d.daily || [], d.stats);
    } else if (state.page === "records") {
      renderStats(d.stats);
      requestRecordPage(0);
      renderHeatmap(d.heatmap || []);
      renderBars($("dailyBars"), d.daily || []);
    } else {
      renderConsents(d.consents || []);
      renderAudits(d.audits || []);
      renderLogs(d.logs || []);
      renderDev(d);
    }
    updateActions();
  }

  const FILTERS = { active: "已启用", todo: "待处理", held: "需关注", done: "已完成", off: "已停用" };
  const STAGES = { ready: "可领取", unchecked: "待查询", retry: "待重试", login: "需登录",
    attention: "待核对", waiting: "待刷新", off: "已停用", done: "已完成" };

  function queue() {
    return signPilotDashboard.actions(state.visible);
  }

  // A query can replace the button under the pointer with a claim action.
  // Never let the second click of a double-click submit that new action.
  function guardNewClaims() {
    clearTimeout(state.claimGuard);
    state.claimGuard = setTimeout(() => {
      state.claimGuard = null;
      updateActions();
    }, 650);
    updateActions();
  }

  function updateActions() {
    const running = !!(state.busy || state.data?.active);
    const unavailable = !state.data || state.offline;
    const blocked = unavailable || running;
    const { claim, check, unchecked } = queue();
    const query = unchecked.length ? unchecked : check;
    $("claimLabel").textContent = running && !state.checking ? "处理中…" : "领取积分";
    $("btnClaimAll").setAttribute("aria-label", "领取积分，" + claim.length + " 个平台");
    $("btnClaimAll").hidden = !claim.length;
    $("btnClaimAll").disabled = blocked || !claim.length || !!state.claimGuard;
    document.querySelectorAll('[data-act="claim"], [data-agent-claim]').forEach((button) => {
      button.disabled = blocked || !!state.claimGuard;
    });
    $("btnClaimAll").title = "仅领取当前列表中标记为可领取的平台";
    $("checkLabel").textContent = state.checking ? "查询中…" :
      unchecked.length ? (claim.length ? "查询 " + unchecked.length + " 个平台" : "查询状态") : "刷新状态";
    $("btnCheck").title = "只查询" + (unchecked.length ? "待查询的" : "当前列表中支持查询的") + query.length + " 个平台，不领取";
    $("btnCheck").hidden = !!state.data && !query.length;
    $("btnCheck").disabled = blocked || !query.length;
    $("btnCheck").classList.toggle("checking", state.checking);
    $("btnCheck").classList.toggle("btn-primary", !claim.length && $("btnNext").hidden);
    $("btnNext").disabled = blocked;
    $("serviceList").inert = blocked;
    $("resumeApproval").disabled = blocked;
    for (const id of ["btnAdd", "btnScanAgents", "btnDemo"]) $(id).disabled = blocked;
    for (const id of ["scheduleLink", "reminderLink", "btnSettings", "valueSettings", "btnTheme"]) {
      if (id !== "btnTheme" || !state.themeBusy) $(id).disabled = unavailable;
    }
  }

  function serviceHint(s) {
    const d = s.daily;
    if (!s.enabled) return s.unavailable_reason || s.disabled_reason || "重新启用后可参与领取";
    if (d.status === "MISSING") return "请先填入平台密钥";
    if (d.check_error === "AUTH_EXPIRED" || d.error_code === "AUTH_EXPIRED") {
      return s.runtime === "python" ? "请在客户端重新登录后刷新" : "请更新登录信息后刷新";
    }
    if (d.check_error || d.status === "FAILED") return ERROR_TEXT[d.check_error || d.error_code] || "请查看最近记录或稍后再查询";
    if (d.status === "UNVERIFIED") return d.can_check ? "暂未核验，请先查询状态" : "请在平台核对到账情况";
    if (d.status === "UNAVAILABLE") return d.next_refresh ? "当前暂无奖励，请在参考刷新时间后重新查询" : "当前暂无奖励，请确认活动时间与资格";
    if (d.completed) return d.received ? "今日已核验到账 +" + d.received : "平台已确认完成，未记录新增金额";
    if (d.status === "READY") return "平台确认可以领取";
    return d.can_check ? "点击查询获取今天的状态" : "此配方未提供状态查询";
  }

  // Only these local, decorative glyphs are used. Platform names remain text.
  const MARKS = {
    qoder_cn: '<path d="M20 12a8 8 0 1 1-8-8h2a6 6 0 0 1 6 6zM13 13l7 7"/>',
    trae_cn: '<path d="m4 6 8-3 8 3v10l-8 5-8-5zm0 0 8 4 8-4m-8 4v11"/>',
    workbuddy: '<path d="M2 6l4 12 6-9 6 9 4-12"/>',
    demo_reader: '<path d="M12 6c-2-2-6-2-9-1v13c3-1 7-1 9 1 2-2 6-2 9-1V5c-3-1-7-1-9 1Zm0 0v13"/>',
    demo_station: '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0"/>',
  };
  function serviceMark(s) {
    const known = Object.prototype.hasOwnProperty.call(MARKS, s.id);
    const icon = known
      ? '<svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">' + MARKS[s.id] + '</svg>'
      : esc(Array.from(s.name || s.id)[0]);
    return '<span aria-hidden="true" class="svc-avatar' + (known ? ' mark-' + s.id : '') + '">' + icon + '</span>';
  }

  function quotaValue(q) {
    if (!q) return "未获取";
    return fmt(q.remaining) + (q.limit != null ? " / " + fmt(q.limit) : "") + " " + (q.unit || "额度");
  }

  function refreshTime(d) {
    if (!d.next_refresh) return "";
    return (d.next_refresh.slice(0, 10) === d.date ? "今天 " : "明天 ") + d.next_refresh.slice(11) + " 刷新";
  }

  function serviceRow(s, health) {
    const d = s.daily;
    const builtin = s.runtime === "python";
    const expanded = !!state.expanded.get(s.id);
    const id = esc(s.id);
    const name = esc(s.name || s.id);
    const button = (act, label, cls = "") => '<button class="btn btn-sm ' + cls + '" data-act="' + act +
      '" data-id="' + id + '" aria-label="' + label + ' ' + name + '">' + label + '</button>';
    const stage = d.stage;
    const missing = d.status === "MISSING";
    const key = !builtin && (s.secrets || []).length && s.enabled;
    const warning = d.check_error || ["login", "attention", "retry"].includes(stage);
    const status = missing ? "待配置" : stage === "waiting" && !d.next_refresh ? "暂不可领" :
      stage === "ready" && d.status === "UNKNOWN" ? "可尝试" : (STAGES[stage] || ST[d.status] || "待核对");
    const tools = [];
    const advanced = [];
    let primary = "";
    if (key && (missing || stage === "login")) primary = button("vault", missing ? "填入密钥" : "更新密钥");
    else if (stage === "ready" && d.can_batch) primary = button("claim", "领取", "claim-one");
    else if (stage === "retry" && d.can_batch) primary = button("claim", "重试");
    else if (d.can_check && stage !== "done" && stage !== "waiting") primary = button("status", warning ? "重新查询" : "查询");
    else if (stage === "off" && !s.unavailable_reason) primary = button("enable", "启用");

    if (s.enabled && d.can_check && !primary.includes('data-act="status"')) tools.push(button("status", "查询状态"));
    if (key && !primary.includes('data-act="vault"')) tools.push(button("vault", "更新密钥"));
    if (s.enabled && !missing && !d.can_batch) advanced.push(button("rerun", "再次执行"));
    if (!builtin) {
      if (s.runtime === "http") advanced.push(button("heal", "检测修复"));
      advanced.push(button("yaml", "查看 YAML"), button("delete", "删除平台", "btn-danger-ghost"));
    }
    if (!s.unavailable_reason) tools.push('<label class="toggle">参与领取<input class="switch" type="checkbox" aria-label="启用 ' +
      name + '" data-act="toggle" data-id="' + id + '" ' + (s.enabled ? "checked" : "") + '></label>');

    const checked = d.last_checked_at;
    const checkText = checked ? esc(checked.slice(checked.startsWith(d.date) ? 11 : 5, 16)) +
      (d.checked_at ? " 已查询" : " · 请刷新") : (d.can_check ? "未查询" : "不支持");
    const lastStatus = signPilotDashboard.recordStatus({ status: s.last_status, verified: s.last_verified });
    const last = s.last_run_at ? s.last_run_at.slice(5, 16) + " · " + (ST[lastStatus] || lastStatus) : "暂无记录";
    const fields = [["上次领取", esc(last)], ["剩余额度", esc(quotaValue(d.quota))], ["状态查询", checkText]];
    if (d.next_refresh) fields.push(["参考刷新", esc(refreshTime(d)) + " (UTC" + esc(d.utc_offset) + ")"]);
    const meta = [s.id, TRUST_LABEL[s.trust], RISK_LABEL[s.risk], (s.hosts || []).join(", "),
      health?.success_rate != null ? "成功率 " + health.success_rate + "%" : "", s.expires_at, s.redeem_note].filter(Boolean);
    const notes = [];
    if (warning || !s.enabled) notes.push(serviceHint(s));
    else if (d.quota) notes.push("剩余 " + quotaValue(d.quota));
    else if (d.next_refresh) notes.push(refreshTime(d));
    else if (d.completed) notes.push("平台已确认完成");
    else if (d.checked_at) notes.push(d.checked_at.slice(11, 16) + " 已查询");
    else if (stage === "waiting") notes.push("当前暂无奖励");
    else if (d.can_check) notes.push(builtin ? "请先在客户端登录" : "查询今天的领取状态");
    else notes.push("不支持提前查询");
    if (d.can_batch && s.risk !== "low") notes.push(s.risk === "high" ? "高风险，每次确认" : "每次需确认");
    if (s.days_left != null && s.days_left <= 14) notes.push(s.days_left <= 0 ? "已到期" : s.days_left + " 天后到期");
    const receipt = d.completed && d.received > 0 ? '<span class="receipt">' + amountLabel(d.received) + '</span>' : "";
    const badge = '<span class="chip ' + esc(stage) + '">' + (stage === "done" ? icon("check") : "") + esc(status) + '</span>';
    return '<article class="service' + (s.enabled ? "" : " disabled") + '">' +
      '<div class="service-line">' + serviceMark(s) +
      '<div class="svc-main"><div class="svc-name">' + name + '</div><div class="svc-msg">' +
      notes.map(esc).join(" · ") + '</div></div>' +
      badge + '<div class="svc-actions">' + (primary || receipt) + '</div>' +
      '<button class="icon-btn disclosure" aria-expanded="' + expanded + '" aria-label="' + name + ' 详情" aria-controls="details-' +
      id + '" data-act="details" data-id="' + id + '" title="查看详情与启用设置">' + icon("down", "chevron") +
      '</button></div><div class="service-details" id="details-' + id + '"' + (expanded ? '' : ' hidden') + '>' +
      '<dl>' + fields.map(([label, value]) => '<div><dt>' + label + '</dt><dd>' + value + '</dd></div>').join("") + '</dl>' +
      '<div class="detail-note">' + esc(serviceHint(s)) + '</div>' +
      (tools.length ? '<div class="detail-tools">' + tools.join("") + '</div>' : "") +
      '<details class="more-tools" data-more="' + id + '"' + (state.more.has(s.id) ? ' open' : '') + '><summary>高级操作' +
      icon("down") + '</summary><p class="svc-meta">' + esc(meta.join(" · ")) + '</p>' +
      (advanced.length ? '<div class="detail-tools">' + advanced.join("") + '</div>' : "") + '</details></div></article>';
  }

  function renderOverview(board, next) {
    const { active, off, done, todo, held } = board.groups;
    const { claim, unchecked, retry } = queue();
    const { settings, demo, desktop, windows_toasts_disabled } = state.data;
    const total = active.length;
    document.querySelector(".dashboard").classList.toggle("few", total <= 2);
    const progress = "已完成 " + done.length + " / " + total;
    let title = board.title;
    let note = [progress, board.note].filter(Boolean).join(" · ");
    let action = "", label = "";
    if (state.filter === "off" || state.filter === "done" || state.filter === "held" || (state.filter === "todo" && !todo.length)) {
      const count = state.visible.length;
      title = count ? count + " 个平台" + FILTERS[state.filter] : "暂无" + FILTERS[state.filter] + "平台";
      note = !count ? "切换到已启用列表查看今天的任务。" : ({
        held: "按各平台提示处理。这些平台不会参与批量领取。",
        done: "查询会更新状态，不会重复领取。",
        off: "停用的平台不参与领取和定时任务。",
      })[state.filter];
      action = "active"; label = "查看已启用";
    } else if (!total) {
      note = off.length ? "启用已有平台，或添加你常用的签到网站。" : "添加常用的签到网站，开始管理每日积分。";
      if (off.length) { action = "off"; label = "管理已停用"; }
      else if (!demo) { action = "add"; label = "添加平台"; }
    } else if (board.complete) {
      note = total + " 个平台都已完成" + (board.note ? " · " + board.note : "，今天不用再操作了。");
      action = "records"; label = "查看领取记录";
    } else if (!claim.length && unchecked.length) {
      const first = active.every((s) => s.trust === "builtin" && !s.daily.last_checked_at && !s.last_run_at);
      note = (first ? "请先在客户端登录。" : progress + " · ") + "查询只读取状态，不会领取积分。";
    } else if (!claim.length && retry.length) {
      note = "请先查看失败原因，再逐个重试。";
    } else if (!todo.length && held.length) {
      note = held.every((s) => s.daily.stage === "waiting") ? "请在平台刷新后再查询。" : "按下方提示处理，再重新查询状态。";
      action = "held"; label = "查看需关注";
    } else if (claim.length && active.some((s) => claim.includes(s.id) && s.daily.status === "UNKNOWN")) {
      title = claim.length + " 个平台可尝试领取";
      note = "部分平台不支持提前查询，请在领取后核对结果。";
    }
    if ($("todayTitle").textContent !== title) $("todayTitle").textContent = title;
    $("dailyProgress").hidden = !total || !["active", "todo"].includes(state.filter) ||
      !(note.startsWith(progress) || (board.complete && state.filter === "active"));
    $("dailyProgress").max = total || 1;
    $("dailyProgress").value = done.length;
    $("todayNote").textContent = note;
    $("btnNext").hidden = !action;
    $("btnNext").dataset.action = action;
    $("nextLabel").textContent = label;
    const date = new Date();
    $("localDate").textContent = date.toLocaleDateString("zh-CN", {month: "long", day: "numeric"}) +
      "  " + date.toLocaleDateString("zh-CN", {weekday: "long"});
    $("scheduleText").textContent = next.enabled ? next.time : "未开启";
    $("reminderLink").hidden = !desktop;
    $("reminderText").textContent = settings.refresh_reminders ?
      (windows_toasts_disabled ? "检查系统通知" : "已开启") : "未开启";
    $("reminderText").classList.toggle("warn", !!(windows_toasts_disabled && settings.refresh_reminders));
    $("platformCount").textContent = total;
    $("platformCount").title = "已启用平台数量";
  }

  function setFilter(key) {
    if (!state.data || !Object.hasOwn(FILTERS, key)) return;
    state.filter = key;
    renderServices(state.data.services);
  }

  function renderServices(svcs) {
    const board = signPilotDashboard(svcs, state.data.stats.today_real);
    const grouped = board.groups;
    if (state.filter === "held" && !grouped.held.length) state.filter = "active";
    $("filters").querySelectorAll("button").forEach((btn) => {
      const key = btn.dataset.filter;
      btn.hidden = key === "held" && !grouped.held.length;
      btn.title = FILTERS[key] + " " + grouped[key].length + " 个平台";
      btn.setAttribute("aria-pressed", String(key === state.filter));
    });
    state.visible = grouped[state.filter];
    renderOverview(board, state.data.schedule_next || {});
    const box = $("serviceList");
    const health = new Map((state.data.stats.by_service || []).map((b) => [b.service_id, b]));
    const descriptions = { active: grouped.off.length ? "请在「已停用」中开启平台，或添加新平台。" : "请先添加平台。",
      todo: grouped.held.length ? "没有待处理的平台。可在「需关注」中查看原因。" : "没有待处理的平台",
      held: "没有需要关注的平台", done: "今天还没有确认完成的平台", off: "没有已停用的平台" };
    const html = state.visible.map((s) => serviceRow(s, health.get(s.id))).join("") || empty(descriptions[state.filter]);
    if (state.rowsHtml !== html) {
      const previous = box.contains(document.activeElement) ? document.activeElement.dataset : null;
      state.rowsHtml = html;
      box.innerHTML = html;
      if (previous?.id) {
        const same = Array.from(box.querySelectorAll("[data-act]")).find((el) =>
          el.dataset.id === previous.id && el.dataset.act === previous.act);
        if (same) same.focus({ preventScroll: true });
      }
    }
    $("svcCount").textContent = "显示 " + state.visible.length + " / " + svcs.length + " 个平台";
    updateActions();
  }

  $("serviceList").addEventListener("toggle", (event) => {
    const id = event.target.dataset.more;
    if (id) {
      if (event.target.open) state.more.add(id);
      else state.more.delete(id);
    }
  }, true);

  $("serviceList").addEventListener("click", (event) => {
    const el = event.target.closest("button[data-act]") ||
      event.target.closest(".service-line")?.querySelector(".disclosure");
    if (!el || state.busy || state.offline || state.data?.active) return;
    const { act, id } = el.dataset;
    if (act === "details") {
      const show = el.getAttribute("aria-expanded") !== "true";
      state.expanded.set(id, show);
      el.setAttribute("aria-expanded", String(show));
      $(el.getAttribute("aria-controls")).hidden = !show;
    } else if (act === "claim") claim([id]);
    else if (act === "enable") toggleService(id, true);
    else if (act === "rerun") {
      const s = state.visible.find((item) => item.id === id);
      openFormModal("再次执行 " + s.name, "此平台不在当前待办中。继续可能重复提交领取请求，请核对后操作。", "", "仍要执行", async () => {
        closeModal();
        await claim([id], null, null, false);
      });
    } else if (act === "status") checkStatus([id]);
    else if (act === "heal") heal(id);
    else if (act === "delete") deleteService(id);
    else if (act === "yaml") openYaml(id);
    else if (act === "vault") openVaultModal(id);
  });

  $("serviceList").addEventListener("change", (event) => {
    const el = event.target;
    if (el.dataset.act === "toggle") toggleService(el.dataset.id, el.checked, el);
  });

  async function toggleService(id, enabled, field) {
    if (state.busy || state.offline) return;
    setBusy(true);
    try {
      const res = await api("/api/service/toggle", { id, enabled });
      if (!res.ok) throw new Error(res.message || "操作失败");
      if (enabled) state.filter = "active";
      state.rowsHtml = null;
      await refresh();
      toast(enabled ? "已启用平台" : "已停用，可在「已停用」中恢复");
    } catch (err) {
      if (field) field.checked = !enabled;
      toast(err.message, true);
    } finally { setBusy(false); }
  }

  function renderTrend(daily, stats) {
    const period = daily.slice(-state.days);
    paint($("todayReal"), amountLabel(stats.today_real || 0));
    $("periodLabel").textContent = "近 " + state.days + " 天合计";
    paint($("periodReal"), amountLabel(period.reduce((sum, row) => sum + row.real, 0)));
    $("trendHint").textContent = period.some((item) => item.real) ? "仅统计已核验到账" : "暂无已核验到账";
    renderBars($("trendBars"), period);
  }

  function renderBars(box, days) {
    const max = Math.max(1, ...days.map((d) => d.real || 0));
    const weekly = days.length <= 7;
    box.classList.toggle("weekly", weekly);
    const html = days.map((d, index) => {
      const height = d.real > 0 ? Math.max(3, 100 * d.real / max) : 0;
      const last = index === days.length - 1;
      const caption = last ? "今天" : weekly || index % 3 === 0 && index < days.length - 2
        ? '<span class="bar-month">' + esc(d.date.slice(5, 7)) + '/</span>' + esc(d.date.slice(8)) : "";
      const label = d.date + " 到账 " + signed(d.real || 0);
      return '<button class="bar-col" data-date="' + esc(d.date) + '" aria-label="' + esc(label) + '，查看记录">' +
        '<span class="bar-track"><span class="bar-fill' + (!height ? " zero" : "") + '" style="height:' + height + '%">' +
        '<span class="bar-number">' + (height && max < 10000 ? fmt(d.real) : "") + '</span></span></span>' +
        '<span class="bar-label">' + caption + '</span><span class="chart-tip">' + esc(label) + '</span></button>';
    }).join("");
    paint(box, html);
  }

  function renderHeatmap(cells) {
    const block = cells.map((c, i) => {
      const level = Math.min(3, Math.max(0, c.count));
      const label = c.date + " · " + c.count + " 个平台 · 到账 " + signed(c.real || 0);
      return '<button class="heat-cell lv' + level + '" data-date="' + esc(c.date) + '" tabindex="' +
        (i === cells.length - 1 ? 0 : -1) + '" aria-label="' + esc(label) + '，查看记录"><span class="chart-tip">' +
        esc(label) + '</span></button>';
    }).join("");
    paint($("heatmap"), block);
    $("heatMeta").textContent = "近 14 周领取 " + cells.filter((c) => c.count > 0).length + " 天";
  }

  function renderStats(rep) {
    paint($("totalReal"), amountLabel(rep.total_real || 0));
    paint($("monthReal"), amountLabel(rep.period_real || 0));
    $("streak").textContent = (rep.streak_days || 0) + " 天";
    $("rate").textContent = rep.success_rate != null ? rep.success_rate + "%" : "—";
    const parts = ["累计估算 " + fmt(rep.total_estimated || 0) + "，与实际到账分开统计。"];
    parts.push("按设置的换算比例，近 30 天到账约合 ¥" + fmt(rep.period_value_yuan || 0) + "。");
    if (rep.payback_rate != null) parts.push("相当于月订阅成本的 " + rep.payback_rate + "%。");
    $("valueMeta").textContent = parts.join("");
  }

  function requestRecordPage(step) {
    const pending = state.searchTimer !== null || $("ledgerBody").hasAttribute("aria-busy");
    const target = signPilotDashboard.recordPageTarget(state.recordPage, state.recordPages, step, pending);
    if (target === null) return;
    state.recordPage = target;
    loadRecords(step !== 0);
  }

  async function loadRecords(scroll = false) {
    const generation = ++state.recordRequest;
    const params = { query: $("recordSearch").value, result: $("recordResult").value,
      date: $("recordDate").value, page: state.recordPage };
    $("ledgerBody").setAttribute("aria-busy", "true");
    try {
      const result = await api("/api/ledger/search", params);
      if (generation !== state.recordRequest) return;
      if (!result.ok) throw new Error(result.message || "读取失败");
      state.recordPage = result.page;
      state.recordPages = result.pages;
      renderLedger(result);
      if (scroll) $("ledgerBody").closest("section").scrollIntoView({ block: "start" });
    } catch (e) {
      if (generation !== state.recordRequest) return;
      $("ledgerCount").textContent = "";
      $("recordPager").hidden = true;
      paint($("ledgerBody"), empty("暂时无法读取记录，请稍后重试。"));
    } finally {
      if (generation === state.recordRequest) $("ledgerBody").removeAttribute("aria-busy");
    }
  }

  function renderLedger({ rows: displayed, total, page, pages }) {
    $("ledgerCount").textContent = "共 " + total + " 条";
    $("recordPager").hidden = pages < 2;
    $("prevRecords").disabled = page <= 1;
    $("nextRecords").disabled = page >= pages;
    $("pageInfo").textContent = page + " / " + pages;
    const body = $("ledgerBody");
    if (!displayed.length) {
      const filtered = $("recordSearch").value || $("recordDate").value || $("recordResult").value;
      paint(body, empty(filtered ? "没有符合条件的记录" : "还没有领取记录"));
      return;
    }
    const html = displayed.map((row) => {
      const status = signPilotDashboard.recordStatus(row);
      const tone = ["FAILED", "UNVERIFIED"].includes(status) ? "err" : (OK_STATUS.includes(status) ? "ok" : "");
      const amount = status === "CLAIMED" && row.amount_real ? amountLabel(row.amount_real) : "";
      const stamp = String(row.ts || "");
      const meta = [
        row.runner === "local" ? "本机运行" : row.runner === "cloud" ? "云端导入" : row.runner === "cloud-unverified" ? "云端导入，未验签" : row.runner,
        row.error_code, row.duration_ms ? row.duration_ms + " ms" : "",
        amount && Math.abs(row.amount_real) >= 10000 ? "到账 " + signed(row.amount_real) : "",
        row.amount_estimated ? "估算 " + fmt(row.amount_estimated) : "",
      ].filter(Boolean).join(" · ");
      return '<details class="record"><summary>' +
        serviceMark({ id: row.service_id, name: row.service_name }) +
        '<span class="record-name">' + esc(row.service_name || row.service_id) + '<time>' + esc(stamp) + '</time></span>' +
        '<span class="chip ' + tone + '">' + esc(ST[status] || status) + '</span>' +
        '<span class="record-amount">' + (amount || "—") + '</span>' + icon("down") + '</summary>' +
        '<div class="record-detail"><p>' + esc(row.message || friendlyMsg({ ...row, status })) +
        '</p><small>' + esc(meta) + '</small></div></details>';
    }).join("");
    paint(body, html);
  }

  function filterRecords(date = "") {
    $("recordSearch").value = $("recordResult").value = "";
    $("recordDate").value = date;
    clearTimeout(state.searchTimer);
    state.searchTimer = null;
    state.recordPage = 1;
    if (state.page !== "records") navigate("records");
    else loadRecords();
  }

  for (const id of ["trendBars", "dailyBars", "heatmap"]) {
    const box = $(id);
    box.onclick = (event) => {
      const date = event.target.closest("[data-date]")?.dataset.date;
      if (!date) return;
      filterRecords(date);
      $("recordDate").focus({ preventScroll: true });
      $("ledgerBody").closest("section").scrollIntoView({ block: "start" });
    };
    box.onkeydown = (event) => {
      const step = id === "heatmap" ? 7 : 1;
      const offset = { ArrowUp: -1, ArrowDown: 1, ArrowRight: step, ArrowLeft: -step }[event.key];
      if (!offset) return;
      event.preventDefault();
      const next = box.children[Array.from(box.children).indexOf(event.target) + offset];
      if (next) {
        if (id === "heatmap") { event.target.tabIndex = -1; next.tabIndex = 0; }
        next.focus();
      }
    };
  }

  function renderConsents(list) {
    const box = $("consentList");
    $("consentCount").textContent = list.length + " 条授权";
    if (!list.length) {
      paint(box, empty("还没有授权记录"));
      return;
    }
    paint(box, list.map((c) => {
      const sc = c.scopes || {};
      return '<div class="consent-row">' +
        "<div><b>" + esc(sc.name || c.capability_id) + "</b><small>" + esc((sc.hosts || []).join(", ")) + " · " + esc(String(c.granted_at || "").slice(5, 16)) + "</small></div>" +
        '<button class="btn btn-sm btn-ghost btn-danger-ghost" data-revoke="' + esc(c.capability_id) + '">撤销</button>' +
      "</div>";
    }).join(""));
    box.querySelectorAll("[data-revoke]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await saveValue("/api/consent/revoke", { id: btn.getAttribute("data-revoke") });
          toast("已撤销授权");
          await refresh();
        } catch (e) { toast(e.message, true); }
      };
    });
  }

  function renderAudits(rows) {
    const box = $("auditList");
    const list = rows.slice(0, 30);
    if (!list.length) {
      box.innerHTML = '<div class="muted">暂无审计记录</div>';
      return;
    }
    box.innerHTML = list.map((a) => {
      const err = a.result === "denied" || a.result === "error";
      return '<div class="audit-row">' +
        '<span class="a-time">' + esc(String(a.ts || "").slice(5, 16)) + "</span>" +
        "<span>" + esc(a.action) + (a.target ? " · " + esc(a.target) : "") + "</span>" +
        '<span class="a-res' + (err ? " err" : "") + '">' + esc(a.result || "") + "</span>" +
      "</div>";
    }).join("");
  }

  function renderLogs(logs) {
    const box = $("logBox");
    const needle = $("logFilter").value.trim().toLowerCase();
    const last = state.logBoundary, start = last ? logs.map((l) => JSON.stringify(l)).lastIndexOf(last) + 1 : 0;
    const visible = logs.slice(start).filter((l) => (!$("errorsOnly").checked || l.level === "error") &&
      String(l.text || "").toLowerCase().includes(needle));
    const html = visible.map((l) => {
      const cls = l.level === "ok" ? "ok" : (l.level === "error" ? "error" : "");
      return '<div class="log-line ' + cls + '"><time>' + esc(l.ts || "") + "</time> " + esc(l.text || "") + "</div>";
    }).join("") || '<span>' + (needle || $("errorsOnly").checked ? "没有匹配的日志" : "暂无运行日志") + '</span>';
    const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 16;
    paint(box, html);
    if (atBottom) box.scrollTop = box.scrollHeight;
    const heal = state.data?.stats?.heal;
    $("healInfo").textContent = heal?.candidates ? "已应用修复 " + heal.applied + " / " + heal.candidates +
      (heal.apply_rate != null ? " · 应用率 " + heal.apply_rate + "%" : "") : "";
  }

  const commands = [
    ["打开隔离演示", "signpilot demo --open"],
    ["预演领取流程", "signpilot run --dry-run"],
    ["校验账本", "signpilot ledger --verify"],
    ["生成云端配置包", "signpilot export --cloud"],
    ["应用修复，替换 <id> 后使用", "signpilot heal <id> --apply"],
    ["实际执行领取", "signpilot run --yes"],
  ];

  function renderDev(d) {
    const home = d.home || "~/.signpilot";
    const cfg = { mcpServers: { signpilot: { command: "signpilot", args: ["mcp"], env: { SIGNPILOT_HOME: home } } } };
    const text = JSON.stringify(cfg, null, 2);
    if ($("mcpSnippet").textContent !== text) $("mcpSnippet").textContent = text;
    $("devMeta").textContent = "本地目录 " + home + " · v" + d.version;
    paint($("cliSnippet"), commands.map(([label, command], i) =>
      '<div class="command"><div><span>' + esc(label) + '</span><code>' + esc(command) + '</code></div>' +
      '<button class="icon-btn" data-copy="' + i + '" title="复制命令" aria-label="复制命令 ' + esc(label) + '">' +
      icon("copy") + '</button></div>').join(""));
  }

  function showGuide() {
    const steps = [
      ["确认平台", "可先扫描本机，再到对应客户端登录。扫描只识别本机软件，点击查询后才会联系平台。"],
      ["查询状态", "优先查询当前列表中待查询的平台。查询不领取积分。平台提供的余额最多显示 5 分钟。"],
      ["领取积分", "主按钮只领取当前列表中可领取或可尝试的平台。失败请逐个重试。点击平台行可查看详情、修改启用状态或管理配方。"],
      ["人工授权", "首次授权及中高风险操作需要核对桌面弹窗，并由你输入 6 位确认码。在「开发工具 → 授权与审计」可撤销授权。"],
      ["核对到账", "点击图表查看当天明细。进度按已完成的平台计算，到账只统计已核验的数值，不同平台的积分价值可能不同。"],
      ["安排时间", "定时领取按本机时间执行。桌面版可单独开启平台刷新提醒，提醒本身不会领取积分。"],
    ];
    const html = steps.map(([title, text]) =>
      '<div class="guide-item"><strong>' + title + '</strong><p>' + text + '</p></div>').join("");
    openFormModal("使用指南", "", html, "知道了", closeModal);
    $("modalCancel").hidden = true;
  }
  async function runDemo() {
    if (state.busy) return;
    setBusy(true);
    toast("正在运行模拟演示（数据写入隔离目录，不计入真实账本）…");
    try {
      const r = await api("/api/demo/run", {});
      if (!r.ok) { toast(r.message || "演示失败", true); return; }
      const html = (r.steps || []).map((step) => {
        let inner = "";
        if (step.results) {
          inner = step.results.map((it) => {
            const okCls = OK_STATUS.includes(it.status) ? "ok" : (it.status === "FAILED" ? "err" : "");
            const amt = it.amount_real ? " · 真实 +" + esc(it.amount_real) : (it.amount_estimated ? " · 估算 " + esc(it.amount_estimated) : "");
            return '<div class="hint"><span class="chip ' + okCls + '">' + esc(ST[it.status] || it.status) + "</span> " +
              esc(it.name || it.service_id) + "：" + esc(it.message || "") + amt + "</div>";
          }).join("");
        } else if (step.chain) {
          inner = '<div class="hint">今日真实到账 +' + esc(step.today_real || 0) + " · 累计 +" + esc(step.total_real || 0) +
            " · 哈希链：" + (step.chain.ok ? "通过" : "异常") + "（" + esc(step.chain.count || 0) + " 条回执）</div>";
        } else {
          inner = '<div class="hint">' + esc(step.message || "") + "</div>";
        }
        return '<div class="scope"><div class="scope-title">' + esc(step.title) + "</div>" + inner + "</div>";
      }).join("");
      openFormModal("试用演示完成（模拟数据，不计入真实账本）", r.summary || "", html, "知道了", async () => closeModal());
      await refresh();
    } catch (e) {
      toast(e.message, true);
    } finally {
      setBusy(false);
      await refresh();
    }
  }

  async function runSecurityDemo() {
    try {
      const r = await api("/api/security/demo", {});
      const checks = r.checks || [];
      const html = checks.map((c) => (
        '<div class="scope"><div class="scope-title"><span class="chip ' + (c.blocked ? "ok" : "err") + '">' +
        (c.blocked ? "已拦截" : "未拦截") + "</span>" + esc(c.name) + "</div>" +
        '<div class="hint">' + esc(c.reason || "") + "</div></div>"
      )).join("");
      openFormModal("安全演示：恶意配方拦截", r.ok ? "全部恶意场景均被策略引擎拦截（未发送任何真实请求）。" : "存在未拦截项，请检查策略配置。", html, "知道了", async () => closeModal());
    } catch (e) {
      showMsg("setMsg", e.message, "err");
    }
  }

  async function pullCloudLedger() {
    const url = ($("setCloudLedgerUrl").value || "").trim();
    showMsg("setExportMsg", "正在拉取云端账本…", "ok");
    try {
      const r = await api("/api/ledger/pull", { url });
      if (!r.ok) return showMsg("setExportMsg", r.message || "拉取失败", "err");
      showMsg("setExportMsg", "云端账本已合并：新增 " + r.inserted + " 条，跳过重复 " + r.skipped + " 条" +
        (r.verify_note ? "（" + r.verify_note + "）" : ""), "ok");
      await refresh();
    } catch (e) {
      showMsg("setExportMsg", e.message, "err");
    }
  }

  // ---------------- 弹窗基础 ----------------
  function openDialog(id) {
    const dialog = $(id);
    dialog.querySelector(".modal-body").scrollTop = 0;
    if (!dialog.open) dialog.showModal();
    dialog.appendChild($("toastWrap"));
  }

  function dismiss(id) {
    const dialog = $(id);
    if (!dialog.open) return;
    dialog.close();
    const parent = document.querySelector("dialog[open]") || document.body;
    parent.appendChild($("toastWrap"));
  }

  async function saveValue(path, value) {
    const response = await api(path, value);
    if (!response.ok) throw new Error(response.message || "保存失败");
    return response;
  }

  function openFormModal(title, desc, bodyHtml, okText, onOk) {
    $("modalCancel").hidden = false;
    $("modalTitle").textContent = title;
    $("modalDesc").textContent = desc || "";
    $("modalBody").innerHTML = bodyHtml;
    $("modalOk").textContent = okText || "确认";
    $("modalOk").disabled = false;
    state.modalOk = onOk;
    openDialog("modal");
  }

  function openDangerConfirm(title, desc, word, okText, onOk) {
    const html =
      '<div class="inline-msg err">' + esc(desc) + "</div>" +
      '<div class="field"><label for="dangerWord">请输入确认词 <code>' + esc(word) + "</code> 以继续</label>" +
      '<input class="input" id="dangerWord" type="text" autocomplete="off" data-danger-input placeholder="' + esc(word) + '"/></div>' +
      '<label style="display:flex;gap:8px;align-items:center;margin-top:10px">' +
      '<input type="checkbox" data-danger-ack/> 我已知晓此操作不可逆，无法撤销</label>';
    openFormModal(title, "不可逆操作需要二次确认", html, okText || "确认", onOk);
    const inp = $("modalBody").querySelector("[data-danger-input]");
    const ack = $("modalBody").querySelector("[data-danger-ack]");
    const sync = () => {
      $("modalOk").disabled = !(inp && ack && inp.value.trim() === word && ack.checked);
    };
    if (inp) inp.addEventListener("input", sync);
    if (ack) ack.addEventListener("change", sync);
    sync();
  }

  function closeModal() {
    const code = $("modalBody").querySelector("[data-approval-code]");
    if (code) code.value = "";
    dismiss("modal");
    $("modalBody").replaceChildren();
    state.modalOk = null;
  }

  function openConfirm(scopes, onOk) {
    const html = scopes.map((s) => (
      '<div class="scope">' +
        '<div class="scope-title">' + esc(s.name) + ' <span class="tag">' + esc(s.risk === "high" ? "高风险" : "需要确认") + "</span></div>" +
        '<div class="scope-meta">' +
          "<div>访问域名：<code>" + esc((s.hosts || []).join(", ")) + "</code></div>" +
          "<div>使用密钥：<code>" + esc((s.secrets || []).join(", ") || "无") + "</code></div>" +
          "<div>副作用：<code>" + esc((s.side_effects || []).join(", ") || "只读") + "</code></div>" +
          "<div>请求：<code>" + esc((s.urls || []).map((u) => u.method + " " + u.url).join(" ; ")) + "</code></div>" +
        "</div>" +
      "</div>"
    )).join("") + (
      '<div class="field"><label for="approvalCode">桌面弹窗中的 6 位确认码</label>' +
      '<input class="input" id="approvalCode" type="text" inputmode="numeric" maxlength="6" autocomplete="off" data-approval-code placeholder="请输入 6 位数字确认码"/></div>'
    );
    openFormModal("确认领取权限", "请核对桌面弹窗里的平台和权限，由你本人填写确认码。请勿把确认码交给他人或 AI。", html, "确认并继续", onOk);
  }

  function openVaultModal(id) {
    const s = ((state.data && state.data.services) || []).find((x) => x.id === id);
    if (!s) return;
    const keys = (s.missing_secrets && s.missing_secrets.length) ? s.missing_secrets : (s.secrets || []);
    if (!keys.length) { toast("该平台不需要手动填写密钥"); return; }
    const html = keys.map((k) => (
      '<div class="field"><label>' + esc(k) + "</label>" +
      '<input class="input" type="password" aria-label="' + esc(k) + '" data-vkey="' + esc(k) + '" placeholder="粘贴 Cookie / Token（只保存在本机保险箱）" autocomplete="off"/></div>'
    )).join("");
    openFormModal(s.name + " · 填入登录信息", "密钥只会写入本机加密保险箱，不会出现在日志、接口返回或 AI 上下文里。", html, "保存密钥", async () => {
      const inputs = $("modalBody").querySelectorAll("[data-vkey]");
      let saved = 0;
      for (const inp of inputs) {
        const val = (inp.value || "").trim();
        if (!val) continue;
        await saveValue("/api/vault/set", { key: inp.getAttribute("data-vkey"), value: val });
        saved += 1;
      }
      if (!saved) { toast("没有填写任何内容", true); return; }
      closeModal();
      toast("已加密保存 " + saved + " 个密钥");
      await refresh();
    });
  }

  async function openYaml(id) {
    try {
      const r = await api("/api/capability/yaml?id=" + encodeURIComponent(id));
      if (!r.ok) return toast(r.message || "读取失败", true);
      openFormModal(id + " · YAML", "只读预览；修改请直接编辑能力文件。", '<pre class="code">' + esc(r.yaml) + "</pre>", "关闭", async () => closeModal());
    } catch (e) { toast(e.message, true); }
  }

  // ---------------- 领取 / 查询 / 自愈 ----------------
  function setBusy(busy) {
    state.busy = busy;
    if (busy) state.generation++;
    updateActions();
  }

  function summarize(res) {
    const items = (res && res.results) || [];
    const ok = items.filter((i) => OK_STATUS.includes(i.status)).length;
    const fail = items.filter((i) => i.status === "FAILED").length;
    if (fail) return { ok: false, text: "完成 " + ok + " 个，失败 " + fail + " 个；可在记录中查看原因" };
    if (ok) return { ok: true, text: "完成 " + ok + " 个任务" };
    return { ok: true, text: res.message || "没有需要执行的任务" };
  }

  function handleResult(res) {
    if (!res) return;
    if (res.ok === false && res.message) { toast(res.message, true); return; }
    const s = summarize(res);
    toast(s.text, !s.ok);
    const note = res.notification || {};
    if (note && note.error) toast("通知发送失败：" + note.error, true);
  }

  function confirmBatch(scopes, approvalId, pendingOnly = true) {
    openConfirm(scopes, async () => {
      const inp = $("modalBody").querySelector("[data-approval-code]");
      const code = inp.value.trim();
      if (!/^\d{6}$/.test(code)) { toast("请输入桌面弹窗显示的 6 位确认码", true); return; }
      closeModal();
      await claim(scopes.map((s) => s.service), code, approvalId, pendingOnly);
    });
    const field = $("modalBody").querySelector("[data-approval-code]");
    field.focus();
    field.onkeydown = (event) => { if (event.key === "Enter") $("modalOk").click(); };
  }

  async function claim(ids, approvalCode, approvalId, pendingOnly = true) {
    if (state.busy || state.offline || state.data?.active || (state.claimGuard && !approvalCode)) return;
    if (!ids || !ids.length) { toast("没有可批量领取的平台"); return; }
    setBusy(true);
    try {
      const payload = { ids, pending_only: pendingOnly };
      if (approvalCode) {
        payload.approval_code = approvalCode;
        payload.approval_id = approvalId;
      }
      const res = await api("/api/claim", payload);
      if (res.needs_confirmation && res.needs_confirmation.length) {
        if (res.results && res.results.length) handleResult(res);
        if (!res.prompt_shown) {
          toast(res.approval_hint || "当前进程无法弹窗，请使用本机 Windows 桌面端进行授权。", true);
          return;
        }
        confirmBatch(res.needs_confirmation, res.approval_id, pendingOnly);
        return;
      }
      handleResult(res);
    } catch (e) {
      toast(e.message, true);
    } finally {
      await refresh();
      guardNewClaims();
      setBusy(false);
    }
  }

  function deleteService(id) {
    const s = ((state.data && state.data.services) || []).find((x) => x.id === id);
    const name = (s && s.name) || id;
    openDangerConfirm("删除平台", "删除「" + name + "」后其授权会被撤销，此操作不可逆，已保存的登录密钥不会自动删除。", id, "确认删除", async () => {
      closeModal();
      try {
        const r = await api("/api/service/delete", { id, confirm: id, acknowledge_irreversible: true });
        if (!r.ok) { toast(r.message || "删除失败", true); return; }
        toast("已删除平台");
        await refresh();
      } catch (e) { toast(e.message, true); }
    });
  }

  async function checkStatus(ids) {
    if (state.busy || !ids || !ids.length) return;
    state.checking = true;
    setBusy(true);
    try {
      const res = await api("/api/status", { ids });
      if (!res.ok) { toast(res.message || "查询失败", true); return; }
      const results = res.results || [];
      const failed = results.filter((r) => r.status === "FAILED").length;
      toast("已查询 " + results.length + " 个平台" + (failed ? "，其中 " + failed + " 个失败" : "，未执行领取"), !!failed);
    } catch (e) {
      toast(e.message, true);
    } finally {
      await refresh();
      guardNewClaims();
      state.checking = false;
      setBusy(false);
    }
  }

  async function heal(id) {
    if (state.busy) return;
    setBusy(true);
    try {
      const res = await api("/api/heal", { id, apply: false });
      if (!res.ok) { toast(res.message || "未找到可用的新接口", true); return; }
      const diffs = (res.diff || []).filter((d) => ["request.url", "status_request.url", "verify.request.url", "version"].some((k) => d.field === k || d.field.endsWith(k)));
      const shown = diffs.length ? diffs : (res.diff || []).slice(0, 6);
      const html = shown.map((d) => (
        '<div class="diff-row"><span>' + esc(d.field) + "</span>" +
        '<span class="diff-old">' + esc(String(d.old)) + "</span><span>→</span>" +
        '<span class="diff-new">' + esc(String(d.new)) + "</span></div>"
      )).join("") || '<div class="muted">无差异</div>';
      openFormModal("自愈候选修复", "已探测到可用新接口并通过 dry-run（" + ((res.dry_run && res.dry_run.message) || "ok") + "）。确认后才会写入能力配置。", html, "应用修复", async () => {
        closeModal();
        setBusy(true);
        try {
          const applied = await api("/api/heal", { id, apply: true });
          toast(applied.ok ? "候选修复已应用，请重新领取验证" : (applied.message || "应用失败"), !applied.ok);
        } catch (e) { toast(e.message, true); }
        finally { setBusy(false); await refresh(); }
      });
    } catch (e) {
      toast(e.message, true);
    } finally {
      setBusy(false);
      await refresh();
    }
  }

  // ---------------- 添加平台 ----------------
  let addSession = 0;
  let detection = null;
  const loginUnavailable = $("btnLoginCapture").disabled;

  function showMsg(id, text, kind) {
    const el = $(id);
    if (!el) return;
    el.className = "inline-msg " + (kind || "");
    el.textContent = text || "";
  }

  function openAddModal() {
    addSession++;
    choosePanel("method", "Method", "url");
    openDialog("addModal");
  }

  function closeAddModal() {
    if (!$("addModal").open) return;
    addSession++;
    stopDetection();
    dismiss("addModal");
    $("addModal").querySelectorAll("textarea,input").forEach((el) => { el.value = ""; });
    $("urlOptions").replaceChildren();
    $("aiResult").replaceChildren();
    for (const id of ["urlMsg", "curlMsg", "aiMsg"]) showMsg(id, "", "");
  }

  function detectionControls(task) {
    $("btnUrlDetect").disabled = $("urlInput").readOnly = $("urlName").readOnly = !!task;
    $("btnUrlDetect").textContent = task && !task.login ? "检测中…" : "直接检测";
    $("btnLoginCapture").disabled = !!task || loginUnavailable;
    $("btnLoginCapture").textContent = task?.login ? "登录中…" : "登录后检测";
    $("btnLoginCancel").hidden = !task?.login;
  }

  async function cancelLogin(id) {
    if (!id) return;
    try { await api("/api/url/cancel", { task_id: id }); }
    catch (_) { toast("无法确认登录窗口是否已关闭，请检查该窗口。", true); }
  }

  function stopDetection() {
    const task = detection;
    if (!task) return;
    detection = null;
    clearTimeout(task.timer);
    detectionControls(null);
    if (task.id) cancelLogin(task.id);
  }

  function finishDetection(task, report, message) {
    if (detection !== task) return;
    detection = null;
    detectionControls(null);
    const good = !!report?.options?.length;
    showMsg("urlMsg", message || (good ? "请选择要添加的接口。" : "未检测到可用的接口。"), good ? "ok" : "err");
    if (good) renderUrlOptions(report);
  }

  async function pollLogin(task) {
    if (task !== detection) return;
    try {
      const st = await api("/api/url/auto_status?task_id=" + encodeURIComponent(task.id));
      if (task !== detection) return;
      const t = st.task || {};
      if (t.status !== "running") {
        finishDetection(task, t.status === "done" && t.result, t.message || st.message);
        return;
      }
      task.errors = 0;
      showMsg("urlMsg", t.message || "等待登录…", "ok");
    } catch (_) {
      if (task !== detection) return;
      if (++task.errors >= 3) {
        stopDetection();
        showMsg("urlMsg", "登录窗口连接中断，请重新检测。", "err");
        return;
      }
    }
    task.timer = setTimeout(() => pollLogin(task), 1500);
  }

  async function runUrlDetect(login = false) {
    if (detection) return;
    const url = $("urlInput").value.trim();
    if (!url) return showMsg("urlMsg", "请先输入网站地址。", "err");
    const task = { login, errors: 0 };
    detection = task;
    $("urlOptions").replaceChildren();
    detectionControls(task);
    showMsg("urlMsg", login ? "正在打开登录窗口…" : "正在分析签到接口，约需 5 至 20 秒…", "ok");
    try {
      const result = await api(login ? "/api/url/auto_login" : "/api/url/detect", {
        url, name: $("urlName").value.trim(),
      });
      if (detection !== task) {
        if (login && result.task_id) await cancelLogin(result.task_id);
        return;
      }
      if (!login || !result.ok || !result.task_id) {
        finishDetection(task, result.ok && result, result.message);
        return;
      }
      task.id = result.task_id;
      showMsg("urlMsg", "请在新窗口登录，之后会自动检测。", "ok");
      task.timer = setTimeout(() => pollLogin(task), 1500);
    } catch (e) {
      finishDetection(task, null, "检测失败，" + e.message);
    }
  }

  async function savePlatform(button, path, body, messageId) {
    if (button.disabled) return;
    const session = addSession;
    button.disabled = true;
    try {
      const r = await saveValue(path, body);
      if (session === addSession) closeAddModal();
      state.filter = "active";
      toast("已添加平台 " + r.recipe_id);
      await refresh();
    } catch (e) {
      if (session === addSession) showMsg(messageId, e.message, "err");
      else toast(e.message, true);
    } finally { button.disabled = false; }
  }

  function renderUrlOptions(report) {
    const box = $("urlOptions");
    box.innerHTML = report.options.map((o, i) => (
      '<label class="cand-item">' +
        '<span><input type="radio" name="cand" value="' + i + '" ' + (!i ? "checked" : "") + '> <b>' + esc(o.method) + '</b> <code>' + esc(o.path) + '</code></span>' +
        '<span class="cand-note">' + esc(o.note || "") + '</span>' +
        (o.sample ? '<pre>' + esc(o.sample) + "</pre>" : "") +
      "</label>"
    )).join("") +
    '<div class="form-row"><input class="input" id="urlSaveName" aria-label="保存名称" placeholder="' +
    esc(report.site_name || "平台名称") + '"><button class="btn btn-primary" id="btnSaveUrl">添加这个平台</button></div>';
    $("urlSaveName").value = $("urlName").value.trim();
    $("btnSaveUrl").onclick = (event) => {
      const opt = report.options[box.querySelector("input:checked")?.value];
      if (opt) savePlatform(event.currentTarget, "/api/url/save", {
        session_token: report.session_token, spec_id: opt.spec_id, yaml: opt.yaml,
        name: $("urlSaveName").value.trim(),
      }, "urlMsg");
    };
  }

  function importCurl() {
    const curl = $("curlInput").value.trim();
    if (!curl) return showMsg("curlMsg", "请先粘贴一条 cURL 命令。", "err");
    showMsg("curlMsg", "正在解析并保存…", "ok");
    savePlatform($("btnImportCurl"), "/api/import/curl", {
      curl, id: $("curlId").value.trim(), name: $("curlName").value.trim(),
    }, "curlMsg");
  }

  // ---------------- 扫描本机 AI 工具 ----------------
  let agentScanData = null;

  function openAgentModal() {
    openDialog("agentModal");
    runAgentScan();
  }

  function closeAgentModal() {
    dismiss("agentModal");
    if (agentScanData?.queried) refresh();
    agentScanData = null;
  }

  async function runAgentScan() {
    const scan = { installed: [], nativeIds: [], queried: false };
    agentScanData = scan;
    $("agentQuery").hidden = true;
    $("agentQuery").disabled = false;
    $("agentRescan").disabled = false;
    showMsg("agentMsg", "正在扫描本机已安装的 AI 工具…", "ok");
    $("agentList").innerHTML = "";
    try {
      const r = await api("/api/agents/scan", {});
      if (scan !== agentScanData) return;
      if (!r.ok) return showMsg("agentMsg", r.message || "扫描失败", "err");
      scan.installed = r.installed || [];
      renderAgentList(scan.installed, null);
      const enabled = new Set((state.data?.services || []).filter((s) => s.daily.can_check).map((s) => s.id));
      const native = scan.installed.filter((a) => a.support === "native" && enabled.has(a.recipe_id));
      scan.nativeIds = [...new Set(native.map((a) => a.recipe_id))];
      const count = scan.nativeIds.length;
      $("agentQuery").hidden = !count;
      const info = count ? "有 " + count + " 个内置平台可查询。请先在客户端登录。"
        : scan.installed.length ? "已识别 " + scan.installed.length + " 个工具，暂未发现可直接查询的平台。"
        : "还没有检测到已安装的 AI 工具。也可以在首页手动添加平台。";
      showMsg("agentMsg", info, count ? "ok" : "");
      const missing = r.missing_builtin || [];
      if (!scan.installed.length && missing.length) {
        $("agentList").innerHTML = '<div class="empty">未检测到 ' + esc(missing.map((x) => x.name).join("、")) + " 客户端。安装并登录后重新扫描即可。</div>";
      }
    } catch (e) {
      if (scan === agentScanData) showMsg("agentMsg", "扫描失败：" + e.message, "err");
    }
  }

  async function queryInstalled() {
    const scan = agentScanData;
    if (!scan?.nativeIds.length || $("agentQuery").disabled) return;
    $("agentRescan").disabled = $("agentQuery").disabled = true;
    scan.queried = true;
    showMsg("agentMsg", "正在只读查询内置平台…", "ok");
    try {
      const response = await api("/api/agents/check", { ids: scan.nativeIds });
      if (scan !== agentScanData) return;
      if (!response.ok) throw new Error(response.message || "请稍后重新查询");
      const results = response.results || {};
      renderAgentList(scan.installed, results);
      guardNewClaims();
      const failed = scan.nativeIds.filter((id) => !results[id] || results[id].status === "FAILED").length;
      showMsg("agentMsg", failed ? failed + " 个平台未能查询，请按提示处理。" : "状态已更新，未执行领取。", failed ? "err" : "ok");
    } catch (e) {
      if (scan === agentScanData) showMsg("agentMsg", "查询失败：" + e.message, "err");
    } finally {
      if (scan === agentScanData) $("agentRescan").disabled = $("agentQuery").disabled = false;
    }
  }

  function renderAgentList(installed, checks) {
    const box = $("agentList");
    if (!installed.length) {
      box.innerHTML = '<div class="empty">没有发现本机 AI 工具</div>';
      return;
    }
    box.innerHTML = installed.map((a) => {
      let right = "";
      const service = state.data?.services.find((s) => s.id === a.recipe_id);
      if (a.support === "disabled" || (a.support === "native" && !service?.enabled)) {
        right = '<span class="muted">已停用</span>';
      } else if (a.support === "native" && a.recipe_id) {
        const r = checks && checks[a.recipe_id];
        let chip = '<span class="chip">待查询</span>';
        if (r) {
          const cls = r.status === "FAILED" ? "err" : (OK_STATUS.includes(r.status) ? "ok" : "");
          const txt = r.status === "FAILED" ? (r.error_code === "TIMEOUT" ? "查询超时"
            : r.error_code === "AUTH_EXPIRED" ? "请重新登录" : ERROR_TEXT[r.error_code] || "查询失败")
            : (ST[r.status] || r.status);
          chip = '<span class="chip ' + cls + '" title="' + esc(r.message || "") + '">' + esc(txt) + "</span>";
        }
        right = chip + (r && r.status === "READY" ? '<button class="btn btn-sm btn-primary" data-agent-claim="' + esc(a.recipe_id) + '">领取</button>' : "");
      } else if (a.support === "url") {
        right = '<span class="muted">未内置</span><button class="btn btn-sm" data-agent-url="' + esc(a.points_url || "") + '">自动检测</button>';
      } else {
        right = '<span class="muted">无每日签到</span>';
      }
      return '<div class="agent-row">' +
        '<div class="svc-avatar">' + esc((a.name || "?").slice(0, 1).toUpperCase()) + "</div>" +
        '<div class="agent-main"><div class="svc-title-row"><span class="svc-name">' + esc(a.name) + "</span>" +
          (a.support === "native" ? '<span class="tag brand">内置支持</span>' : "") +
        "</div>" +
        '<div class="svc-msg" title="' + esc(a.note || "") + '">' + esc(a.note || "") + "</div></div>" +
        '<div class="svc-side">' + right + "</div>" +
      "</div>";
    }).join("");
    box.querySelectorAll("[data-agent-claim]").forEach((btn) => {
      btn.onclick = () => {
        const rid = btn.getAttribute("data-agent-claim");
        closeAgentModal();
        claim([rid]);
      };
    });
    box.querySelectorAll("[data-agent-url]").forEach((btn) => {
      btn.onclick = () => {
        const url = btn.getAttribute("data-agent-url");
        closeAgentModal();
        openAddModal();
        $("urlInput").value = url;
        runUrlDetect();
      };
    });
  }

  async function aiBuild() {
    const input = ($("aiInput").value || "").trim();
    if (!input) return showMsg("aiMsg", "请粘贴 cURL 或描述你的需求。", "err");
    const session = addSession;
    $("btnAiBuild").disabled = true;
    $("btnAiBuild").textContent = "生成中…";
    showMsg("aiMsg", "正在生成配方…", "ok");
    $("aiResult").innerHTML = "";
    try {
      const r = await api("/api/ai/build", {
        input, id: ($("aiId").value || "").trim(), name: ($("aiName").value || "").trim(),
      });
      if (session !== addSession) return;
      if (!r.ok) { showMsg("aiMsg", r.message || "生成失败", "err"); return; }
      const srcText = r.source === "local-rules" ? "未配置 AI 接口，已用本地 cURL 规则生成" : "AI 已生成候选配方";
      showMsg("aiMsg", srcText + (r.secrets_count ? "（自动提取 " + r.secrets_count + " 个密钥）" : ""), "ok");
      $("aiResult").innerHTML = '<pre class="code">' + esc(r.yaml) + "</pre>" +
        ((r.warnings || []).length ? '<div class="hint">' + esc(r.warnings.join("；")) + "</div>" : "") +
        '<div class="form-row"><button class="btn btn-primary" id="btnAiSave">保存并使用</button></div>';
      $("btnAiSave").onclick = (event) => savePlatform(event.currentTarget, "/api/ai/build",
        { apply: true, token: r.token }, "aiMsg");
    } catch (e) {
      if (session === addSession) showMsg("aiMsg", e.message, "err");
    } finally {
      $("btnAiBuild").disabled = false;
      $("btnAiBuild").textContent = "生成配方";
    }
  }

  async function importCloudLedger() {
    const path = ($("setCloudLedgerPath").value || "").trim();
    if (!path) return showMsg("setExportMsg", "请填写云端账本 JSON 文件路径。", "err");
    try {
      const r = await saveValue("/api/ledger/import", { path });
      showMsg("setExportMsg", "已导入云端账本：新增 " + r.inserted + " 条，跳过重复 " + r.skipped + " 条", "ok");
      await refresh();
    } catch (e) {
      showMsg("setExportMsg", e.message, "err");
    }
  }

  // ---------------- 设置 ----------------
  function updateQuietHours() {
    $("reminderOptions").hidden = !$("setRefreshReminders").checked;
    $("quietHours").hidden = !$("setRefreshQuiet").checked;
    const start = $("quietStart").value, end = $("quietEnd").value;
    $("quietNextDay").hidden = !start || !end || end >= start;
    $("quietError").hidden = true;
  }

  function settingsTab(tab) {
    choosePanel("settings", "Settings", tab);
    $("settingsModal").querySelector(".modal-body").scrollTop = 0;
  }

  function showSchedule() {
    $("scheduleOptions").hidden = !$("setSchedEnabled").checked;
    $("setSchedNext").textContent = (state.data.schedule_next?.enabled && $("setSchedTimes").value === state.savedSlots) ?
      "下次执行 " + state.data.schedule_next.next_text : "保存后生效";
  }

  function openSettings(section = "general") {
    const d = state.data;
    if (!d || state.offline) return;
    const cfg = d.settings || {};
    state.savedConfig = { ...cfg };
    state.savedAutostart = !!d.autostart;
    state.savedSlots = String(cfg.schedule_times || cfg.schedule_time || "09:05");
    $("setSchedEnabled").checked = !!cfg.schedule_enabled;
    $("setSchedTimes").value = state.savedSlots;
    $("setCatchup").checked = cfg.schedule_catchup !== false;
    $("scheduleHelp").textContent = d.desktop ? "托盘运行时，按本机时间执行。需要确认的任务仍要由你授权。" :
      "按本机时间执行，需要保持定时服务运行。需要确认的任务仍要由你授权。";
    showSchedule();
    $("reminderRow").hidden = $("goToReminders").hidden = $("exitRow").hidden = !d.desktop;
    $("reminderWarning").hidden = !d.windows_toasts_disabled;
    $("setRefreshReminders").checked = cfg.refresh_reminders === true;
    const quiet = cfg.refresh_quiet_hours || "";
    $("setRefreshQuiet").checked = !!quiet;
    const hours = quiet ? String(quiet).split("-") : ["22:00", "08:00"];
    $("quietStart").value = hours[0] || "";
    $("quietEnd").value = hours[1] || "";
    updateQuietHours();
    $("currentVersion").textContent = "SignPilot v" + d.version;
    $("updateInfo").hidden = $("releaseLink").hidden = true;
    $("setNotifyMode").value = cfg.notify_mode || "on_fail";
    $("setNotifyType").value = cfg.notify_type || "custom";
    $("setWebhook").value = "";
    $("setAutostart").checked = !!d.autostart;
    $("setAutostart").disabled = !!d.demo;
    $("setAllowCode").checked = !!cfg.allow_local_code;
    $("setAutoExit").checked = !!cfg.auto_exit;
    $("setTheme").value = document.documentElement.dataset.theme;
    $("setAiBaseUrl").value = cfg.ai_base_url || "";
    $("setAiModel").value = cfg.ai_model || "";
    $("setAiKey").value = "";
    $("setPointsPerYuan").value = cfg.points_per_yuan ?? 100;
    $("setMonthlyCost").value = cfg.monthly_cost ?? 0;
    $("setCloudLedgerUrl").value = cfg.cloud_ledger_url || "";
    $("setCloudLedgerPath").value = "";
    showMsg("setMsg", "", "");
    showMsg("setExportMsg", "", "");
    $("settingsModal").querySelectorAll("details").forEach((el) => { el.open = false; });
    settingsTab(section);
    state.initialSettings = formValues();
    openDialog("settingsModal");
  }

  function formValues() {
    return {
      schedule_enabled: $("setSchedEnabled").checked,
      schedule_catchup: $("setCatchup").checked,
      notify_mode: $("setNotifyMode").value,
      notify_type: $("setNotifyType").value,
      allow_local_code: $("setAllowCode").checked,
      auto_exit: $("setAutoExit").checked,
      ai_base_url: $("setAiBaseUrl").value.trim(),
      ai_model: $("setAiModel").value.trim(),
      points_per_yuan: $("setPointsPerYuan").valueAsNumber,
      monthly_cost: $("setMonthlyCost").valueAsNumber,
      cloud_ledger_url: $("setCloudLedgerUrl").value.trim(),
      theme: $("setTheme").value,
    };
  }

  function closeSettings() {
    if ($("btnSaveSettings").disabled) return;
    dismiss("settingsModal");
    $("setAiKey").value = $("setWebhook").value = "";
  }

  async function saveSettings() {
    if ($("btnSaveSettings").disabled || !state.data) return;
    showMsg("setMsg", "", "");
    const patch = formValues();
    for (const [key, value] of Object.entries(patch)) {
      if (Object.is(value, state.initialSettings[key])) delete patch[key];
    }
    const times = $("setSchedTimes").value;
    if ($("setSchedEnabled").checked && (patch.schedule_enabled || times !== state.savedSlots)) {
      const slots = signPilotDashboard.schedule(times);
      if (!slots) {
        settingsTab("schedule");
        showMsg("setMsg", "请填写有效时间，例如 08:30, 20:00。", "err");
        $("setSchedTimes").focus();
        return;
      }
      patch.schedule_times = slots.join(", ");
      patch.schedule_time = slots[0];
    }
    if (state.data.desktop) {
      const reminders = $("setRefreshReminders").checked;
      if (reminders !== state.savedConfig.refresh_reminders) patch.refresh_reminders = reminders;
      if (reminders) {
        const start = $("quietStart").value, end = $("quietEnd").value;
        const quiet = $("setRefreshQuiet").checked;
        if (quiet && (!start || !end || start === end)) {
          settingsTab("notify");
          $("quietError").textContent = !start || !end ? "请填写开始和结束时间。" : "开始和结束时间不能相同。";
          $("quietError").hidden = false;
          $(!start ? "quietStart" : "quietEnd").focus();
          return;
        }
        const period = quiet ? start + "-" + end : "";
        if (period !== state.savedConfig.refresh_quiet_hours) patch.refresh_quiet_hours = period;
      }
    }
    for (const [key, id] of [["points_per_yuan", "setPointsPerYuan"], ["monthly_cost", "setMonthlyCost"]]) {
      if (key in patch && (!Number.isFinite(patch[key]) || !$(id).validity.valid)) {
        settingsTab("advanced");
        $("valuation").open = true;
        showMsg("setMsg", key === "points_per_yuan" ? "每元对应积分需大于零。" : "每月订阅成本不能为负。", "err");
        $(id).focus();
        return;
      }
    }
    $("btnSaveSettings").disabled = true;
    $("settingsModal").querySelector(".modal-body").inert = true;
    let partial = false;
    try {
      const hook = $("setWebhook").value.trim();
      const aiKey = $("setAiKey").value.trim();
      if (Object.keys(patch).length) {
        await saveValue("/api/config", patch);
        partial = true;
        if (patch.theme) applyTheme(patch.theme);
      }
      if (hook) { await saveValue("/api/vault/set", { key: "notify.webhook", value: hook }); partial = true; }
      if (aiKey) { await saveValue("/api/vault/set", { key: "ai.key", value: aiKey }); partial = true; }
      if (!state.data.demo && $("setAutostart").checked !== state.savedAutostart) {
        await saveValue("/api/autostart", { enabled: $("setAutostart").checked });
      }
      $("btnSaveSettings").disabled = false;
      closeSettings();
      toast("设置已保存");
      await refresh();
    } catch (e) {
      showMsg("setMsg", (partial ? "部分设置已保存，请核对。 " : "保存失败，") + e.message, "err");
    } finally {
      $("btnSaveSettings").disabled = false;
      $("settingsModal").querySelector(".modal-body").inert = false;
    }
  }

  async function checkUpdates() {
    const button = $("btnCheckUpdates");
    if (button.disabled) return;
    button.disabled = true;
    const info = $("updateInfo");
    info.hidden = false;
    info.textContent = "正在检查 GitHub 发布页…";
    $("releaseLink").hidden = true;
    try {
      const r = await api("/api/updates/check", {});
      info.textContent = !r.ok ? r.message : r.available
        ? "发现 v" + r.latest + "。请从系统托盘退出旧版后再替换文件。"
        : "已是最新版本。";
      $("releaseLink").hidden = r.ok && !r.available;
    } catch (_) {
      info.textContent = "检查失败，请稍后重试。";
      $("releaseLink").hidden = false;
    } finally {
      button.disabled = false;
    }
  }

  async function cloudPrepare() {
    showMsg("setExportMsg", "正在生成云端配置包…", "ok");
    try {
      const r = await api("/api/cloud/prepare", {});
      if (!r.ok) return showMsg("setExportMsg", r.message || "生成失败", "err");
      const names = (r.secrets || []).map((s) => s.github_name).join("、");
      showMsg("setExportMsg", "已生成：" + r.zip_path + "。需要填写的 GitHub Secret：" + (names || "无"), "ok");
    } catch (e) { showMsg("setExportMsg", e.message, "err"); }
  }

  async function exportBundle() {
    try {
      const r = await api("/api/export", {});
      showMsg("setExportMsg", r.ok ? "已导出：" + r.path : (r.message || "导出失败"), r.ok ? "ok" : "err");
    } catch (e) { showMsg("setExportMsg", e.message, "err"); }
  }

  async function copyText(text, label) {
    try { await navigator.clipboard.writeText(text); toast(label + "已复制"); }
    catch (_) { toast("复制失败，请手动选择复制", true); }
  }

  // ---------------- 事件绑定 ----------------
  for (const btn of document.querySelectorAll("[data-page]")) {
    btn.onclick = () => navigate(btn.dataset.page);
  }
  for (const btn of document.querySelectorAll("[data-tool]")) {
    btn.onclick = () => {
      choosePanel("tool", "Tool", btn.dataset.tool);
      if (btn.dataset.tool === "logs") $("logBox").scrollTop = $("logBox").scrollHeight;
    };
  }
  for (const btn of document.querySelectorAll("[data-settings]")) btn.onclick = () => settingsTab(btn.dataset.settings);
  for (const btn of document.querySelectorAll("[data-method]")) btn.onclick = () => {
    if (btn.dataset.method !== "url" && detection) {
      stopDetection();
      showMsg("urlMsg", "", "");
    }
    choosePanel("method", "Method", btn.dataset.method);
    $("addModal").querySelector(".modal-body").scrollTop = 0;
  };
  for (const btn of document.querySelectorAll("[data-days]")) btn.onclick = () => {
    state.days = Number(btn.dataset.days);
    $("range").querySelectorAll("button").forEach((item) => item.setAttribute("aria-pressed", String(btn === item)));
    if (state.data) renderTrend(state.data.daily || [], state.data.stats);
  };
  $("btnTheme").onclick = switchTheme;
  $("reconnect").onclick = refresh;
  $("btnClaimAll").onclick = () => claim(queue().claim);
  $("scheduleLink").onclick = () => openSettings("schedule");
  $("reminderLink").onclick = () => openSettings("notify");
  $("goToReminders").onclick = () => settingsTab("notify");
  $("valueSettings").onclick = () => { openSettings("advanced"); $("valuation").open = true; };
  $("btnCheck").onclick = () => {
    const { unchecked, check } = queue();
    checkStatus(unchecked.length ? unchecked : check);
  };
  $("btnNext").onclick = () => {
    const action = $("btnNext").dataset.action;
    if (action === "records") filterRecords();
    else if (action === "add") openAddModal();
    else setFilter(action);
  };
  $("filters").onclick = (event) => setFilter(event.target.closest("button")?.dataset.filter);
  $("allRecords").onclick = () => filterRecords();
  $("resetRecords").onclick = () => filterRecords();
  $("recordSearch").oninput = $("recordResult").onchange = $("recordDate").onchange = () => {
    state.recordRequest++;
    state.recordPage = 1;
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(() => {
      state.searchTimer = null;
      if (state.page === "records") loadRecords();
    }, 160);
  };
  $("prevRecords").onclick = () => requestRecordPage(-1);
  $("nextRecords").onclick = () => requestRecordPage(1);
  $("btnDemo").onclick = runDemo;
  $("btnSecurityDemo").onclick = runSecurityDemo;
  $("btnClearLoginProfile").onclick = () => {
    openDangerConfirm("清理登录态", "清理登录小窗口保存的登录态后无法恢复，需要重新登录。", "CLEAR", "确认清理", async () => {
      closeModal();
      try {
        const r = await api("/api/login-profile/clear", { confirm: "CLEAR", acknowledge_irreversible: true });
        showMsg("setMsg", r.ok ? (r.message || "已清理登录小窗口保存的登录态") : (r.message || "清理失败"), r.ok ? "ok" : "err");
      } catch (e) { showMsg("setMsg", e.message, "err"); }
    });
  };
  $("btnPullLedger").onclick = pullCloudLedger;
  $("btnGuide").onclick = showGuide;
  $("btnScanAgents").onclick = openAgentModal;
  $("agentModalClose").onclick = closeAgentModal;
  $("agentModalOk").onclick = closeAgentModal;
  $("agentRescan").onclick = runAgentScan;
  $("agentQuery").onclick = queryInstalled;
  $("btnAdd").onclick = openAddModal;
  $("addModalClose").onclick = closeAddModal;
  $("btnUrlDetect").onclick = () => runUrlDetect();
  $("btnLoginCapture").onclick = () => runUrlDetect(true);
  $("btnLoginCancel").onclick = () => {
    stopDetection();
    showMsg("urlMsg", "已取消本次检测。", "");
  };
  $("urlInput").oninput = () => {
    $("urlOptions").replaceChildren();
    showMsg("urlMsg", "", "");
  };
  $("urlName").oninput = () => {
    if ($("urlSaveName")) $("urlSaveName").value = $("urlName").value;
  };
  $("btnImportCurl").onclick = importCurl;
  $("btnAiBuild").onclick = aiBuild;
  $("btnImportLedger").onclick = importCloudLedger;
  $("btnSettings").onclick = () => openSettings();
  $("setSchedEnabled").onchange = $("setSchedTimes").oninput = showSchedule;
  $("setRefreshReminders").onchange = $("setRefreshQuiet").onchange = updateQuietHours;
  $("quietStart").oninput = $("quietEnd").oninput = updateQuietHours;
  $("settingsModalClose").onclick = closeSettings;
  $("settingsModalCancel").onclick = closeSettings;
  $("btnSaveSettings").onclick = saveSettings;
  $("btnCheckUpdates").onclick = checkUpdates;
  $("btnCloudPrepare").onclick = cloudPrepare;
  $("btnExport").onclick = exportBundle;
  $("modalClose").onclick = closeModal;
  $("modalCancel").onclick = closeModal;
  $("modalOk").onclick = async () => {
    const fn = state.modalOk;
    if (typeof fn !== "function") return;
    $("modalOk").disabled = true;
    try { await fn(); }
    catch (e) { toast(e.message, true); }
    finally { if (state.modalOk === fn) $("modalOk").disabled = false; }
  };
  const closeHandlers = { modal: closeModal, agentModal: closeAgentModal, addModal: closeAddModal, settingsModal: closeSettings };
  for (const [id, close] of Object.entries(closeHandlers)) {
    const dialog = $(id);
    dialog.oncancel = (e) => { e.preventDefault(); close(); };
    dialog.onclick = (e) => { if (e.target === dialog) close(); };
  }
  $("logFilter").oninput = $("errorsOnly").onchange = () => renderLogs(state.data?.logs || []);
  $("btnClearLogs").onclick = () => {
    const logs = state.data?.logs || [];
    state.logBoundary = logs.length ? JSON.stringify(logs[logs.length - 1]) : null;
    renderLogs(logs);
  };
  $("btnCopyMcp").onclick = () => copyText($("mcpSnippet").textContent, "MCP 配置");
  $("cliSnippet").onclick = (event) => {
    const btn = event.target.closest("button[data-copy]");
    if (btn) copyText(commands[btn.dataset.copy][1], "命令");
  };

  let savedTheme = "light";
  try { savedTheme = localStorage.getItem("sp-theme") || "light"; } catch (_) {}
  const params = new URLSearchParams(location.search);
  const themeOverride = ["light", "dark"].includes(params.get("theme"));
  const initialModal = params.get("modal");
  const initialPage = params.get("mode") === "advanced" ? "tools" : params.get("page");
  applyTheme(themeOverride ? params.get("theme") : savedTheme);
  if (["tools", "records"].includes(initialPage)) {
    state.page = initialPage;
    choosePanel("page", "Page", state.page);
  }
  updateActions();
  refresh();
  setInterval(() => {
    if (!document.hidden && !state.busy && !state.refreshing && !document.querySelector("dialog[open]")) refresh();
  }, 3000);
})();
