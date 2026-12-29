(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = {
    data: null, busy: false, checking: false, page: "today", days: 7,
    expanded: new Map(), more: new Set(), themeBusy: false,
    recordPage: 1, recordPages: 1, recordRequest: 0, searchTimer: null,
    sampleDays: 7, sampleRequest: 0, sampleStamp: 0,
    generation: 0, filter: "all", visible: [], offline: false, rowsHtml: null,
    logBoundary: null, modalOk: null, claimGuard: null,
    phase: "", started: 0, ticker: null, approvalTimer: null,
  };

  const ST = {
    CLAIMED: "已领取", ALREADY: "已领取", READY: "可领取", DONE: "已完成",
    FAILED: "失败", SKIPPED: "已跳过", UNVERIFIED: "结果未知", DUPLICATE: "已记录", UNAVAILABLE: "暂不可领",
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

  function feedback(message, warning = false) {
    state.sampleStamp = 0;
    if (state.page !== "today") { toast(message, warning); return; }
    $("lastActionText").textContent = message;
    $("lastAction").classList.toggle("warning", warning);
    $("lastAction").hidden = false;
  }

  function checkFeedback(rows, services) {
    const result = signPilotDashboard.checkSummary(rows);
    if (rows.length === 1) {
      const item = rows[0];
      const hint = item.service_id === "workbuddy" ? signPilotDashboard.workBuddyFeedback(item, services) :
        signPilotDashboard.nextStep(item) || (item.error_code === "AUTH_EXPIRED" ? "请在客户端重新登录" :
          ERROR_TEXT[item.error_code] || item.message || result.text);
      feedback(item.name && String(hint).startsWith(item.name) ? hint :
        (item.name || "查询结果") + " · " + hint, !result.ok);
    } else {
      feedback("查询结果 · " + result.text, !result.ok);
    }
  }

  function icon(name, cls = "") {
    return '<svg aria-hidden="true" class="ico ' + cls + '"><use href="#i-' + name + '"/></svg>';
  }

  const fmt = (n) => Number(n).toLocaleString("zh-CN", { maximumFractionDigits: 8 });
  const signed = (n) => (n > 0 ? "+" : "") + fmt(n);
  function amountLabel(n, pending = 0) {
    const label = signPilotDashboard.rewardAmount(n, pending);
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
      return st;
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
    if ($("settingsModal").open && d.updater) renderUpdate(d.updater);
    const pending = d.pending_approval;
    $("approvalNote").hidden = !pending;
    if (pending) {
      $("pendingText").textContent = pending.scopes.length + " 个平台等待人工授权 · 约 " + pending.expires_in + " 秒后失效";
      const until = Date.now() + pending.expires_in * 1000;
      $("resumeApproval").onclick = () => confirmBatch(pending.scopes, pending.approval_id, true, until);
    }
    $("btnDemo").hidden = $("btnScanAgents").hidden = $("btnAdd").hidden = d.demo;
    $("btnPlatformLogin").hidden = !d.services.some((s) => signPilotDashboard.canLogin(s, d.login_clients));
    if (state.page === "today") {
      renderServices(d.services || []);
      renderTrend(d.daily || [], d.stats);
    } else if (state.page === "records") {
      renderStats(d.stats);
      $("stability").hidden = !!d.demo;
      if ($("stability").open && !d.demo && Date.now() - state.sampleStamp >= 30000) loadStability();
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

  const FILTERS = { all: "全部", ready: "可领取", login: "需登录", done: "已完成", off: "未启用" };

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
    const targets = claim.length + unchecked.length;
    const elapsed = Math.floor((performance.now() - state.started) / 1000);
    const progress = state.phase + (elapsed >= 2 ? " " + elapsed + " 秒" : "…");
    $("todayNote").hidden = !!state.phase;
    $("actionProgress").hidden = !state.phase;
    $("actionProgress").textContent = state.phase ? progress : "";
    $("btnClaimAll").disabled = blocked || !targets || !!state.claimGuard;
    $("btnClaimAll").setAttribute("aria-busy", String(!!state.phase && !state.checking));
    $("btnClaimAll").title = targets ? "只处理当前列表，先查询再领取，已领取的平台会跳过" +
      (unchecked.includes("workbuddy") || claim.includes("workbuddy") ? "。不会自动打开 WorkBuddy" : "") :
      "当前列表没有可一键领取的平台";
    document.querySelectorAll('[data-act="claim"], [data-agent-claim]').forEach((button) => {
      button.disabled = blocked || !!state.claimGuard;
    });
    $("btnCheck").title = check.length ? "只查询当前列表中的 " + check.length + " 个平台，不领取积分" : "当前列表没有可查询的平台";
    $("btnCheck").disabled = blocked || !check.length;
    $("btnCheck").classList.toggle("checking", state.checking);
    $("btnNext").disabled = blocked;
    $("filters").inert = running;
    $("serviceList").inert = blocked;
    $("resumeApproval").disabled = blocked;
    for (const id of ["btnAdd", "btnPlatformLogin", "btnScanAgents", "btnDemo"]) $(id).disabled = blocked;
    for (const id of ["scheduleLink", "reminderLink", "btnSettings", "valueSettings", "btnTheme"]) {
      if (id !== "btnTheme" || !state.themeBusy) $(id).disabled = unavailable;
    }
  }

  function serviceHint(s) {
    const d = s.daily;
    if (!s.enabled) return s.unavailable_reason || "启用后即可查询和领取";
    if (d.completed) {
      if (d.received) return "今日到账 +" + d.received;
      if (s.desktop_only && s.last_status === "CLAIMED" && s.last_verified &&
          s.last_run_at?.startsWith(d.date) && s.last_amount_estimated > 0) {
        return "活动标注 " + fmt(s.last_amount_estimated) + " 积分，未计入到账合计";
      }
      return d.status === "ALREADY" ? "平台确认今天已领，不重复计入到账" : "已领取，积分数量待核对";
    }
    if (s.trust === "builtin" && d.error_code === "VERIFY_FAILED") return "请在客户端核对结果，今天不会再次提交";
    const clientHint = signPilotDashboard.nextStep(d);
    if (clientHint) return clientHint;
    if (s.trust === "builtin" && d.error_code === "SCHEMA_CHANGED") return "平台暂未返回明确状态，请在客户端核对";
    if (d.status === "MISSING") return "请先填入平台密钥";
    if (d.check_error === "AUTH_EXPIRED" || d.error_code === "AUTH_EXPIRED") {
      return s.runtime === "python" ? "请先在客户端登录" : "请更新登录信息";
    }
    if (d.check_error || d.status === "FAILED") return ERROR_TEXT[d.check_error || d.error_code] || "请查看最近记录或稍后再查询";
    if (d.status === "UNVERIFIED") return d.can_check ? "还不能确认是否到账，请刷新状态" : "请在平台查看到账情况";
    if (d.status === "UNAVAILABLE") return d.next_refresh ? "当前暂无奖励，可在刷新后再查" : "当前没有可领取的活动";
    if (d.status === "READY") return "平台确认今天可以领取";
    if (s.desktop_only) return "不打开客户端，不切换窗口";
    return d.can_check ? "一键领取会先查询今天的状态" : "这个平台不支持提前查询";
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
    const status = signPilotDashboard.statusLabel(s);
    const canLogin = signPilotDashboard.canLogin(s, state.data.login_clients);
    const workbuddy = s.id === "workbuddy" && s.desktop_only && d.can_check;
    const tools = [];
    const advanced = [];
    let primary = "";
    if (key && (missing || stage === "login")) primary = button("vault", missing ? "填入密钥" : "更新密钥");
    else if (canLogin && stage === "login") primary = button("login", "去登录", "btn-primary");
    else if (stage === "ready" && d.can_batch) primary = button("claim", "领取", "claim-one");
    else if (workbuddy && canLogin && d.error_code === "WB_CLOSED" && !d.completed) primary = button("login", "打开客户端");
    else if (workbuddy && !d.completed && !["WB_BUSY", "WB_UNCERTAIN"].includes(d.error_code)) {
      primary = button("status", stage === "unchecked" ? "查询" : "重新查询");
    }
    else if (stage === "retry" && d.can_batch && !d.check_error) primary = button("claim", "重新领取");
    else if (d.can_check && stage !== "done" && (stage !== "waiting" || s.desktop_only)) {
      primary = button("status", stage === "unchecked" ? "查询" : "重新查询");
    }
    else if (stage === "off" && !s.unavailable_reason) primary = button("enable", "启用", "claim-one");

    if (canLogin && !primary.includes('data-act="login"')) {
      tools.push(button("login", workbuddy && d.error_code === "WB_CLOSED" ? "打开客户端" : "去登录"));
    }
    if (s.enabled && d.can_check && !primary.includes('data-act="status"')) {
      tools.push(button("status", "刷新状态"));
    }
    const canShow = workbuddy && s.enabled && !["WB_CLOSED", "WB_BLOCKED", "WB_BUSY"].includes(d.error_code);
    if (canShow) {
      tools.push(button("show-status", "查看加油站"));
    }
    if (key && !primary.includes('data-act="vault"')) tools.push(button("vault", "更新密钥"));
    if (s.enabled && !missing && !d.can_batch && !builtin) advanced.push(button("rerun", "再次执行"));
    if (!builtin) {
      if (s.runtime === "http") advanced.push(button("heal", "检测修复"));
      advanced.push(button("yaml", "查看 YAML"), button("delete", "删除平台", "btn-danger-ghost"));
    }
    if (!s.unavailable_reason) tools.push('<label class="toggle">参与领取<input class="switch" type="checkbox" aria-label="启用 ' +
      name + '" data-act="toggle" data-id="' + id + '" ' + (s.enabled ? "checked" : "") + '></label>');

    const checked = d.last_checked_at;
    const checkText = checked ? esc(checked.slice(checked.startsWith(d.date) ? 11 : 5, 16)) +
      (d.checked_at ? " 已查询" : " · 请刷新") : (d.can_check ? "未查询" : "不支持");
    const lastStatus = signPilotDashboard.recordStatus({ status: s.last_status, verified: s.last_verified,
      error_code: s.last_error_code });
    const last = s.last_run_at ? s.last_run_at.slice(5, 16) + " · " + (ST[lastStatus] || lastStatus) : "暂无记录";
    const fields = [["上次领取", esc(last)], ["剩余额度", esc(quotaValue(d.quota))], ["状态查询", checkText]];
    if (d.next_refresh) fields.push(["参考刷新", esc(refreshTime(d)) + " (UTC" + esc(d.utc_offset) + ")"]);
    const meta = [s.id, TRUST_LABEL[s.trust], RISK_LABEL[s.risk], (s.hosts || []).join(", "),
      health?.success_rate != null ? "成功率 " + health.success_rate + "%" : "", s.expires_at, s.redeem_note].filter(Boolean);
    const notes = [];
    if (d.completed && d.received) notes.push(s.last_run_at?.startsWith(d.date) && s.last_verified ?
      s.last_run_at.slice(11, 16) + " 已记录" : "已计入今日到账");
    else if (d.completed && d.status === "ALREADY") notes.push(d.checked_at ? d.checked_at.slice(11, 16) + " 平台确认" : "无需重复领取");
    else if (!s.enabled || d.completed || warning || stage === "station" || (s.desktop_only && stage === "unchecked")) notes.push(serviceHint(s));
    else if (d.quota) notes.push("剩余 " + quotaValue(d.quota));
    else if (d.error_code && signPilotDashboard.nextStep(d)) notes.push(serviceHint(s));
    else if (d.next_refresh) notes.push(refreshTime(d));
    else if (stage === "waiting") notes.push(serviceHint(s));
    else if (d.checked_at) notes.push(d.checked_at.slice(11, 16) + " 已查询");
    else if (s.id === "trae_cn" && builtin) notes.push("每日签到积分");
    else notes.push(d.can_check ? "查询今天的奖励" : "不支持提前查询");
    if (stage === "ready" && d.can_batch && (s.risk !== "low" || !s.consent)) notes.push("领取需验证码");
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
      '<div class="detail-note">' + esc(serviceHint(s)) +
      (canShow ? "。点「查看加油站」会切到 WorkBuddy 窗口，只查询不领取。" : "") + '</div>' +
      (tools.length ? '<div class="detail-tools">' + tools.join("") + '</div>' : "") +
      '<details class="more-tools" data-more="' + id + '"' + (state.more.has(s.id) ? ' open' : '') + '><summary>高级操作' +
      icon("down") + '</summary><p class="svc-meta">' + esc(meta.join(" · ")) + '</p>' +
      (advanced.length ? '<div class="detail-tools">' + advanced.join("") + '</div>' : "") + '</details></div></article>';
  }

  function renderOverview(board, next) {
    const { active, off, done } = board.groups;
    const { claim, unchecked, retry } = queue();
    const { settings, desktop, windows_toasts_disabled } = state.data;
    const total = active.length;
    document.querySelector(".dashboard").classList.toggle("few", total <= 2);
    const progress = "已完成 " + done.length + " / " + total;
    let title = board.title;
    let note = [progress, board.note].filter(Boolean).join(" · ");
    let action = "", label = "";
    if (state.filter !== "all") {
      const count = state.visible.length;
      title = count ? count + " 个平台" + FILTERS[state.filter] : "暂无" + FILTERS[state.filter] + "的平台";
      note = !count ? "切回「全部」查看其他平台" : ({
        ready: "一键领取只处理当前列表",
        login: "先登录对应客户端，再刷新状态",
        done: "已完成的平台不会重复领取",
        off: "启用后才会参与领取",
      })[state.filter];
    } else if (!total) {
      note = off.length ? "点击平台旁的「启用」即可参与领取" : "添加你常用的签到网站";
    } else if (board.complete) {
      note = board.note || total + " 个平台今天都已完成";
      action = "records"; label = "查看记录";
    } else if (unchecked.length && unchecked.every(id => active.some(s => s.id === id && s.desktop_only &&
        ["WB_CLOSED", "WB_STATION", "WB_HIDDEN", "WB_BACKGROUND"].includes(s.daily.error_code)))) {
      note = [progress, board.note || "刷新状态不会打开客户端"].join(" · ");
    } else if (unchecked.length) {
      note = progress + " · 先查后领，自动跳过已领平台";
    } else if (retry.length && !claim.length) {
      note = "请查看失败原因，再单独重试";
    } else if (claim.some((id) => active.some((s) => s.id === id && s.daily.status === "UNKNOWN"))) {
      note = "部分平台不支持提前查询，领取后请查看结果";
    } else if (!claim.length && board.groups.login.length) {
      note = "在对应平台登录后，点「刷新状态」";
    }
    if ($("todayTitle").textContent !== title) $("todayTitle").textContent = title;
    $("dailyProgress").hidden = !total || state.filter !== "all" || !(note.startsWith(progress) || board.complete);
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
    $("platformCount").textContent = board.groups.all.length;
    $("platformCount").title = "已启用 " + total + " 个，共 " + board.groups.all.length + " 个平台";
  }

  function setFilter(key) {
    if (!state.data || !Object.hasOwn(FILTERS, key)) return;
    state.filter = key;
    renderServices(state.data.services);
  }

  function renderServices(svcs) {
    const board = signPilotDashboard(svcs, state.data.stats.today_real);
    const grouped = board.groups;
    if (["login", "off"].includes(state.filter) && !grouped[state.filter].length) state.filter = "all";
    $("filters").querySelectorAll("button").forEach((btn) => {
      const key = btn.dataset.filter;
      btn.hidden = ["login", "off"].includes(key) && !grouped[key].length;
      btn.title = FILTERS[key] + " " + grouped[key].length + " 个平台";
      btn.setAttribute("aria-pressed", String(key === state.filter));
    });
    state.visible = grouped[state.filter];
    renderOverview(board, state.data.schedule_next || {});
    const box = $("serviceList");
    const health = new Map((state.data.stats.by_service || []).map((b) => [b.service_id, b]));
    const descriptions = { all: "请先添加平台。",
      ready: "还没有确认可领取的平台，回到「全部」查询状态。", login: "目前没有需要登录的平台",
      done: "今天还没有已完成的平台", off: "没有未启用的平台" };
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
    else if (act === "login") openClientLogin(id);
    else if (act === "enable") toggleService(id, true);
    else if (act === "rerun") {
      const s = state.visible.find((item) => item.id === id);
      openFormModal("再次执行 " + s.name, "此平台不在当前待办中。继续可能重复提交领取请求，请核对后操作。", "", "仍要执行", async () => {
        closeModal();
        await claim([id], { pendingOnly: false });
      });
    } else if (act === "status") checkStatus([id]);
    else if (act === "show-status") checkStatus([id], true);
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
      if (enabled) state.filter = "all";
      state.rowsHtml = null;
      await refresh();
      toast(enabled ? "已启用平台" : "已暂停领取，可随时重新启用");
    } catch (err) {
      if (field) field.checked = !enabled;
      toast(err.message, true);
    } finally { setBusy(false); }
  }

  function renderTrend(daily, stats) {
    const period = daily.slice(-state.days);
    const pending = period.reduce((sum, row) => sum + (row.pending_amount || 0), 0);
    paint($("todayReal"), amountLabel(stats.today_real || 0, period.at(-1)?.pending_amount));
    $("periodLabel").textContent = "近 " + state.days + " 天合计";
    paint($("periodReal"), amountLabel(period.reduce((sum, row) => sum + row.real, 0), pending));
    $("trendHint").textContent = pending ? pending + " 笔已领，数量待核对" :
      period.some((item) => item.real) ? "仅统计已核验到账" : "暂无已核验到账";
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
      const label = d.date + " 到账 " + signPilotDashboard.rewardAmount(d.real, d.pending_amount);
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
      const label = c.date + " · " + c.count + " 个平台 · 到账 " + signPilotDashboard.rewardAmount(c.real, c.pending_amount);
      return '<button class="heat-cell lv' + level + '" data-date="' + esc(c.date) + '" tabindex="' +
        (i === cells.length - 1 ? 0 : -1) + '" aria-label="' + esc(label) + '，查看记录"><span class="chart-tip">' +
        esc(label) + '</span></button>';
    }).join("");
    paint($("heatmap"), block);
    $("heatMeta").textContent = "近 14 周领取 " + cells.filter((c) => c.count > 0).length + " 天";
  }

  async function loadStability() {
    if (state.data?.demo) return;
    const request = ++state.sampleRequest;
    state.sampleStamp = Date.now();
    const days = state.sampleDays;
    const pct = signPilotDashboard.percent, latency = signPilotDashboard.latency;
    const numbers = (title, m) => {
      if (!m.attempts) {
        return '<div class="sample-line"><strong>' + title + '</strong><span>暂无' + title + '记录' +
          (m.skipped ? " · 跳过 " + m.skipped + " 次" : "") + '</span></div>';
      }
      const counts = "共 " + m.attempts + " 次 · 成功 " + m.success + " · 失败 " + m.failure +
        (m.uncertain ? " · 未确认 " + m.uncertain : "") + (m.skipped ? " · 跳过 " + m.skipped : "");
      const rate = "成功 " + pct(m.success_rate) + " · 失败 " + pct(m.failure_rate);
      const time = m.timed ? "平均 " + latency(m.mean_ms) + " · P95 " + latency(m.p95_ms) : "暂无耗时";
      return '<div class="sample-line"><strong>' + title + '</strong><span>' + esc(rate) +
        '<small>' + esc(counts) + '</small></span><span>' + esc(time) + '</span></div>';
    };
    try {
      const report = await api("/api/stability", {days});
      if (request !== state.sampleRequest) return;
      if (!report.ok) throw new Error();
      $("sampleDays").textContent = "有记录 " + report.covered_days + "/" + days + " 天 · 连续 " +
        report.consecutive_days + " 天 · 三个平台都有记录 " + report.all_platform_days + " 天";
      const platforms = new Map(report.platforms.map(p => [p.id, p.name]));
      paint($("sampleCalendar"), report.calendar.map((day) => {
        const count = day.platforms.length;
        const hint = esc(day.date + " · " + (count ? day.platforms.map(id => platforms.get(id)).join("、") : "没有记录"));
        return '<span class="sample-day' + (count ? " filled" : "") + '" role="img" aria-label="' + hint +
          '" title="' + hint + '">' + esc(day.date.slice(-2)) + '</span>';
      }).join(""));
      paint($("sampleMetrics"), report.platforms.map((p) =>
        '<section class="sample-platform"><h3>' + esc(p.name) + '<small>有记录 ' + p.covered_days +
        ' 天' + (p.claims.success ? ' · 已核对积分数 ' + p.with_amount + '/' + p.claims.success + ' 笔' : '') + '</small></h3>' +
        numbers("查询", p.checks) + numbers("领取", p.claims) + '</section>'
      ).join(""));
    } catch (_) {
      if (request !== state.sampleRequest) return;
      $("sampleDays").textContent = "统计读取失败，请重新展开查看";
      paint($("sampleCalendar"), "");
      paint($("sampleMetrics"), "");
    }
  }

  function renderStats(rep) {
    paint($("totalReal"), amountLabel(rep.total_real || 0, rep.total_pending_amount));
    paint($("monthReal"), amountLabel(rep.period_real || 0, rep.period_pending_amount));
    $("streak").textContent = (rep.streak_days || 0) + " 天";
    $("rate").textContent = rep.success_rate != null ? rep.success_rate + "%" : "—";
    const parts = [];
    if (rep.total_pending_amount) parts.push("有 " + rep.total_pending_amount + " 笔已领，积分数量待核对，未计入合计。");
    if (rep.total_estimated) parts.push("累计估算 " + fmt(rep.total_estimated) + "，与实际到账分开统计。");
    if (rep.period_real) {
      parts.push("按设置的换算比例，近 30 天到账约合 ¥" + fmt(rep.period_value_yuan) + "。");
      if (rep.payback_rate != null) parts.push("相当于月订阅成本的 " + rep.payback_rate + "%。");
    }
    if (!parts.length) parts.push("有已核验的积分数量后，这里会显示到账合计。");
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
      const builtin = ["workbuddy", "trae_cn", "qoder_cn"].includes(row.service_id);
      const amount = status === "CLAIMED" && (row.amount_real || builtin) ? amountLabel(row.amount_real || 0, builtin ? 1 : 0) : "";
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
      '<div class="record-detail"><p>' + esc(signPilotDashboard.nextStep(row) || row.message || friendlyMsg({ ...row, status })) +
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
      ["平台登录", "在 Windows 桌面版点击「平台登录」选择客户端。在官方窗口完成登录后，回到这里刷新状态。未启用的平台需要单独点击「启用」。"],
      ["一键领取", "先查询，再领取已确认可领的积分。不会打开 WorkBuddy 或切换窗口。未显示每日卡片时跳过该平台。已领取或领取结果不明的平台不会重复提交。"],
      ["刷新状态", "只查询当前列表，不领取积分。要显示 WorkBuddy 窗口，可在平台详情里点「查看加油站」。平台提供的余额最多显示 5 分钟。"],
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
    clearInterval(state.approvalTimer);
    state.approvalTimer = null;
    const code = $("modalBody").querySelector("[data-approval-code]");
    if (code) code.value = "";
    dismiss("modal");
    $("modalBody").replaceChildren();
    state.modalOk = null;
  }

  function openConfirm(scopes, onOk) {
    const html = scopes.map((s) => {
      const builtin = s.trust === "builtin" && s.runtime === "python";
      const action = (s.side_effects || []).map((item) => {
        if (item !== "claim") return item;
        if (builtin && s.service === "workbuddy") return "在 Buddy 加油站领取每日积分";
        return builtin ? "使用已登录的客户端账号领取积分" : "领取积分";
      }).join("、") || "只读查询";
      const fields = [["操作", action], ["访问域名", (s.hosts || []).join(", ")],
        ["使用密钥", (s.secrets || []).join(", ")], ["请求方式", (s.methods || []).join(", ")]];
      for (const u of s.urls || []) fields.push(["请求地址", u.method + " " + u.url]);
      return '<div class="scope"><div class="scope-title">' + esc(s.name) + ' <span class="tag">' +
        esc(RISK_LABEL[s.risk] || "需要确认") + '</span></div><div class="scope-meta">' +
        fields.filter(([, value]) => value).map(([key, value]) =>
          '<div><span>' + key + '</span> ' + esc(value) + '</div>').join("") + '</div></div>';
    }).join("") + (
      '<div class="field"><div class="approval-label"><label for="approvalCode">桌面验证码</label>' +
      (state.data?.desktop ? '<button class="link-btn" type="button" id="newApproval" title="获取新验证码，旧码会立即失效">重新获取验证码</button>' : "") +
      '</div><input class="input" id="approvalCode" type="text" inputmode="numeric" maxlength="6" autocomplete="off" data-approval-code placeholder="输入 6 位数字"/></div>'
    );
    openFormModal("确认领取", "", html, "确认领取", onOk);
  }

  function showPlatformLogin() {
    const items = state.data.services.filter((s) => signPilotDashboard.canLogin(s, state.data.login_clients));
    const html = items.map((s) => '<div class="client-entry">' + serviceMark(s) +
      '<div class="svc-main"><div class="svc-name">' + esc(s.name) + '</div><div class="svc-msg">' +
      esc(signPilotDashboard.statusLabel(s)) + '</div></div>' +
      '<button class="btn btn-sm login-link" data-login-client="' + esc(s.id) + '" aria-label="去登录 ' +
      esc(s.name) + '">去登录</button></div>').join("");
    openFormModal("平台登录", "选择一个官方客户端完成登录。已登录的账号无需重复登录。",
      html, "关闭", closeModal);
    $("modalCancel").hidden = true;
    $("modalBody").querySelectorAll("[data-login-client]").forEach((button) => {
      button.onclick = () => openClientLogin(button.dataset.loginClient);
    });
  }

  async function openClientLogin(id) {
    if (state.busy || state.offline || state.data?.active) return;
    const item = state.data.services.find((s) => s.id === id);
    if (!signPilotDashboard.canLogin(item, state.data.login_clients)) return;
    const checkable = item.enabled && item.daily.can_check;
    const hint = checkable ? "请在官方客户端完成登录。返回后只查询这个平台，不会领取积分。" :
      "登录不会自动开启领取。回到平台列表后，点击「启用」即可参与领取。";
    openFormModal("登录 " + item.name, item.unavailable_reason || hint,
      '<p id="clientLaunchStatus" class="inline-msg" role="status">正在打开客户端…</p>',
      checkable ? "我已登录，刷新状态" : "返回平台列表", async () => {
        closeModal();
        setFilter("all");
        if (checkable) await checkStatus([id]);
      });
    const note = $("clientLaunchStatus");
    $("modalOk").disabled = true;
    setBusy(true);
    try {
      const result = await api("/api/client/open", {id});
      if (!note.isConnected) return;
      showMsg(note.id, result.message, result.ok ? "ok" : "err");
    } catch (err) {
      if (note.isConnected) showMsg(note.id, err.message, "err");
    } finally {
      setBusy(false);
      if (note.isConnected) $("modalOk").disabled = false;
    }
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
  function setBusy(busy, phase = "") {
    clearInterval(state.ticker);
    state.phase = busy ? phase : "";
    if (state.phase) {
      state.started = performance.now();
      state.ticker = setInterval(updateActions, 1000);
    }
    state.busy = busy;
    if (busy) state.generation++;
    updateActions();
  }

  function summarize(res) {
    const items = (res && res.results) || [];
    if (items.length === 1 && items[0].service_id === "workbuddy") {
      return { ok: OK_STATUS.includes(items[0].status), text: items[0].message };
    }
    return signPilotDashboard.claimSummary(items);
  }

  function handleResult(res) {
    if (!res) return;
    if (res.ok === false && res.message) { toast(res.message, true); return; }
    const s = summarize(res);
    const results = res.results || [];
    const advice = results.length === 1 ? signPilotDashboard.nextStep(results[0]) : "";
    const amount = results.reduce((sum, row) => sum + (row.verified && row.status === "CLAIMED" ? row.amount_real || 0 : 0), 0);
    feedback([s.text, amount ? "已核验 +" + fmt(amount) : "", advice].filter(Boolean).join(" · "), !s.ok);
    const note = res.notification || {};
    if (note && note.error) toast("通知发送失败：" + note.error, true);
  }

  function confirmBatch(scopes, approvalId, pendingOnly = true, until = Date.now() + 60000, shown = true) {
    let waiting = false;
    openConfirm(scopes, async () => {
      if (waiting || !shown || Date.now() >= until) { tick(); return; }
      if (state.busy || state.offline || state.data?.active) { toast("请等待当前操作完成后再确认", true); return; }
      const inp = $("modalBody").querySelector("[data-approval-code]");
      const code = inp.value.trim();
      if (!/^\d{6}$/.test(code)) { toast("请输入桌面窗口显示的 6 位验证码", true); return; }
      closeModal();
      await claim(scopes.map((s) => s.service), { approvalCode: code, approvalId, pendingOnly });
    });
    const field = $("modalBody").querySelector("[data-approval-code]");
    const retry = $("newApproval");
    clearInterval(state.approvalTimer);
    function tick() {
      const remaining = Math.ceil((until - Date.now()) / 1000);
      const pending = state.data?.pending_approval;
      const closed = pending?.approval_id === approvalId && pending?.window_closed;
      const view = signPilotDashboard.approvalView(shown, waiting, remaining, closed);
      $("modalDesc").textContent = view.hint;
      if (!view.canSubmit) field.value = "";
      field.disabled = $("modalOk").disabled = !view.canSubmit;
      if (retry) retry.disabled = !view.canRetry;
      if (!waiting && remaining <= 0) clearInterval(state.approvalTimer);
    }
    if (retry) retry.onclick = async () => {
      if (waiting || Date.now() >= until) return;
      waiting = true;
      shown = false;
      tick();
      try {
        // Redisplay only replaces the current challenge. Never repeat a batch claim.
        const result = await api("/api/approval/redisplay", { approval_id: approvalId });
        if (!field.isConnected) return;
        if (!result.ok || !result.approval_id) throw new Error(result.message || "未能重新获取验证码");
        approvalId = result.approval_id;
        until = Date.now() + result.expires_in * 1000;
        shown = result.prompt_shown === true;
        if (shown) toast("新验证码已弹出，旧码已失效");
      } catch (e) {
        if (field.isConnected) toast(e.message, true);
      } finally {
        waiting = false;
        if (field.isConnected) {
          tick();
          if (shown) field.focus();
        }
        refresh();
      }
    };
    state.approvalTimer = setInterval(tick, 1000);
    tick();
    if (shown) field.focus();
    else retry?.focus();
    field.onkeydown = (event) => { if (event.key === "Enter") $("modalOk").click(); };
  }

  // One passive status batch. Only the explicit station button can request
  // a foreground check, never a claim, a refresh or the return from login.
  async function prepareBatch(plan) {
    setBusy(true, "正在查询可领积分");
    const res = await api("/api/status", { ids: plan.unchecked });
    if (!res.ok) throw new Error(res.message || "查询失败，请刷新状态");
    const results = res.results || [];
    const fresh = await refresh();
    if (!fresh || fresh.active) throw new Error("状态已变化，请刷新后重试");
    const ids = signPilotDashboard.afterChecks(plan, fresh.services, results);
    if (!ids.length) {
      checkFeedback(results, fresh.services);
    }
    return ids;
  }

  async function claim(ids, { approvalCode, approvalId, pendingOnly = true, plan } = {}) {
    if (state.busy || state.offline || state.data?.active || (state.claimGuard && !approvalCode)) return;
    let pending = null, refreshed = false;
    try {
      if (plan?.unchecked.length) {
        ids = await prepareBatch(plan);
        if (!ids.length) { refreshed = true; return; }
      }
      if (!ids || !ids.length) { toast("当前列表没有可领取的积分"); return; }
      setBusy(true, signPilotDashboard.claimPhase(state.data?.services || [], ids, !!approvalCode));
      const payload = { ids, pending_only: pendingOnly };
      if (approvalCode) {
        payload.approval_code = approvalCode;
        payload.approval_id = approvalId;
      }
      const res = await api("/api/claim", payload);
      if (res.needs_confirmation && res.needs_confirmation.length) {
        if (res.results && res.results.length) handleResult(res);
        if (!res.prompt_shown && !(state.data?.desktop && res.approval_id)) {
          toast(res.approval_hint || "当前进程无法弹窗，请使用本机 Windows 桌面端进行授权。", true);
          return;
        }
        pending = res;
        return;
      }
      handleResult(res);
    } catch (e) {
      toast(e.message, true);
    } finally {
      if (pending) {
        // The next claim can start immediately. Its generation invalidates any late refresh.
        setBusy(false);
        guardNewClaims();
        confirmBatch(pending.needs_confirmation, pending.approval_id, pendingOnly,
          Date.now() + (pending.expires_in || 60) * 1000, !!pending.prompt_shown);
        refresh();
      } else {
        if (!refreshed) await refresh();
        guardNewClaims();
        setBusy(false);
      }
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

  async function checkStatus(ids, showClient = false) {
    if (state.busy || !ids || !ids.length) return;
    state.checking = true;
    let checked;
    setBusy(true, showClient ? "正在查看 WorkBuddy 加油站" :
      (ids.length === 1 && ids[0] === "workbuddy" ? "正在静默查询 WorkBuddy" : "查询中"));
    try {
      const res = await api("/api/status", showClient ? { ids, show_client: true } : { ids });
      if (!res.ok) { toast(res.message || "查询失败", true); return; }
      checked = res.results || [];
    } catch (e) {
      toast(e.message, true);
    } finally {
      const fresh = await refresh();
      if (checked) checkFeedback(checked, fresh?.services);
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
      state.filter = "all";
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
      const canLogin = signPilotDashboard.canLogin(service, state.data?.login_clients);
      if (a.support === "disabled" || (a.support === "native" && !service?.enabled)) {
        right = service && !service.unavailable_reason && a.support === "native" ?
          '<button class="btn btn-sm" data-agent-enable="' + esc(a.recipe_id) + '">启用</button>' :
          '<span class="muted">暂不支持</span>';
      } else if (a.support === "native" && a.recipe_id) {
        const r = checks && checks[a.recipe_id];
        let chip = '<span class="chip">待查询</span>';
        if (r) {
          const cls = r.status === "FAILED" ? "err" : (OK_STATUS.includes(r.status) ? "ok" : "");
          const txt = r.status === "FAILED" ? (r.error_code === "TIMEOUT" ? "查询超时"
            : r.error_code === "AUTH_EXPIRED" ? "请重新登录" : ERROR_TEXT[r.error_code] || "查询失败")
            : (signPilotDashboard.clientLabel(r.error_code) || ST[r.status] || r.status);
          chip = '<span class="chip ' + cls + '" title="' + esc(r.message || "") + '">' + esc(txt) + "</span>";
        }
        right = chip + (r && r.status === "READY" ? '<button class="btn btn-sm btn-primary" data-agent-claim="' + esc(a.recipe_id) + '">领取</button>' : "");
      } else if (a.support === "url") {
        right = '<span class="muted">未内置</span><button class="btn btn-sm" data-agent-url="' + esc(a.points_url || "") + '">自动检测</button>';
      } else {
        right = '<span class="muted">无每日签到</span>';
      }
      if (canLogin && !right.includes("data-agent-claim")) {
        right += '<button class="btn btn-sm login-link" data-agent-login="' + esc(a.recipe_id) + '">去登录</button>';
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
    box.querySelectorAll("[data-agent-login], [data-agent-enable]").forEach((btn) => {
      btn.onclick = () => {
        closeAgentModal();
        if (btn.dataset.agentLogin) openClientLogin(btn.dataset.agentLogin);
        else toggleService(btn.dataset.agentEnable, true);
      };
    });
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
    $("autoUpdateOptions").hidden = !d.updater;
    $("setAutoUpdate").checked = cfg.auto_update === true;
    $("btnPrepareUpdate").hidden = $("btnApplyUpdate").hidden = true;
    state.manualUpdate = null;
    renderUpdate(d.updater);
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
      auto_update: $("setAutoUpdate").checked,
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

  function renderUpdate(current) {
    const view = signPilotDashboard.updateView(current, state.data?.settings?.auto_update);
    const info = $("updateInfo");
    const signature = {personal: "本机自签", publisher: "发布者签名", invalid: "签名不可用", checking: "检查签名中"};
    $("currentVersion").textContent = "SignPilot v" + state.data.version +
      (Object.hasOwn(signature, current?.signature) ? " · " + signature[current.signature] : "");
    $("lastInstall").hidden = !view.previous;
    $("lastInstall").textContent = view.previous;
    $("autoUpdateOptions").hidden = !view.available;
    if (view.busy || view.restart) state.manualUpdate = null;
    const manual = state.manualUpdate;
    const message = manual?.text || view.message || (current?.signature === "invalid" ?
      "此版本仅支持手动更新，请从发布页获取签名版。" : "");
    info.hidden = !message;
    info.textContent = message;
    $("btnCheckUpdates").disabled = !!manual?.busy || view.busy || view.restart;
    $("btnPrepareUpdate").hidden = !(manual?.available && view.available && !view.busy && !view.restart);
    $("btnApplyUpdate").hidden = !view.restart;
    $("btnApplyUpdate").disabled = !!(state.data?.active || state.data?.pending_approval || state.busy);
    $("releaseLink").hidden = manual ? !manual.link : current?.phase !== "error" && current?.signature !== "invalid";
  }

  async function runUpdateAction(action) {
    const restart = action === "restart";
    if (restart && (JSON.stringify(formValues()) !== JSON.stringify(state.initialSettings) ||
        $("setWebhook").value || $("setAiKey").value || $("setSchedTimes").value !== state.savedSlots)) {
      toast("请先保存或取消本次设置，再安装更新", true);
      return;
    }
    const button = restart ? $("btnApplyUpdate") : $("btnPrepareUpdate");
    if (button.disabled || button.hidden) return;
    button.disabled = true;
    try {
      const r = await api("/api/updates/" + action, {});
      if (!r.ok) throw new Error(r.message || "更新未完成");
      state.manualUpdate = null;
      state.data.updater = r;
      renderUpdate(r);
      if (!restart) refresh();
    } catch (e) {
      toast(e.message || "更新未完成", true);
    } finally {
      button.disabled = false;
    }
  }

  async function checkUpdates() {
    const button = $("btnCheckUpdates");
    if (button.disabled) return;
    state.manualUpdate = {busy:true, text:"正在检查 GitHub 发布页…"};
    renderUpdate(state.data?.updater);
    try {
      const r = await api("/api/updates/check", {});
      state.manualUpdate = {text: !r.ok ? r.message : r.available ? "发现新版本 v" + r.latest :
        r.latest === r.current ? "已是最新版本。" : "没有更高版本可用。",
        available: r.ok && r.available, link: !r.ok || r.available};
    } catch (_) {
      state.manualUpdate = {text:"检查失败，请稍后重试。", link:true};
    } finally {
      renderUpdate(state.data?.updater);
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
  $("dismissResult").onclick = () => { $("lastAction").hidden = true; };
  $("stability").ontoggle = () => { if ($("stability").open) loadStability(); };
  $("sampleRange").onclick = (event) => {
    const btn = event.target.closest("[data-window]");
    if (!btn) return;
    state.sampleDays = Number(btn.dataset.window);
    $("sampleRange").querySelectorAll("button").forEach((item) => item.setAttribute("aria-pressed", String(btn === item)));
    loadStability();
  };
  $("btnTheme").onclick = switchTheme;
  $("reconnect").onclick = refresh;
  $("btnClaimAll").onclick = () => {
    const plan = queue();
    claim(plan.claim, {plan});
  };
  $("scheduleLink").onclick = () => openSettings("schedule");
  $("reminderLink").onclick = () => openSettings("notify");
  $("goToReminders").onclick = () => settingsTab("notify");
  $("valueSettings").onclick = () => { openSettings("advanced"); $("valuation").open = true; };
  $("btnCheck").onclick = () => checkStatus(queue().check);
  $("btnNext").onclick = () => {
    const action = $("btnNext").dataset.action;
    if (action === "records") filterRecords();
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
  $("btnPlatformLogin").onclick = showPlatformLogin;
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
  $("btnPrepareUpdate").onclick = () => runUpdateAction("prepare");
  $("btnApplyUpdate").onclick = () => runUpdateAction("restart");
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
    finally { if (state.modalOk === fn) $("modalOk").disabled = !!$("approvalCode")?.disabled; }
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
    if (document.hidden || state.busy || state.refreshing) return;
    // Keep the native prompt's status current. renderAll never rebuilds the
    // confirmation form, so a partial code and the input focus survive a poll.
    const field = $("approvalCode");
    // Keep the settings form intact while the local updater changes phase.
    // This requests only local state and never starts another update check.
    if (!document.querySelector("dialog[open]") || signPilotDashboard.pollDialog({
      settingsOpen: $("settingsModal").open, updater: state.data?.updater, saving: $("btnSaveSettings").disabled,
      desktop: state.data?.desktop, pendingCode: field && !field.disabled,
    })) refresh();
  }, 3000);
})();
