(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = {
    data: null, ledger: [], busy: false, mode: "simple",
    expanded: new Map(), checking: false,
    generation: 0, filter: "active", visible: [], offline: false, rowsHtml: null,
    logsClearedCount: 0, modalOk: null,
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
    SCHEMA_CHANGED: "平台接口有变化，可切到高级模式修复",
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

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme === "dark" ? "dark" : "light");
    try { localStorage.setItem("sp-theme", theme === "dark" ? "dark" : "light"); } catch (_) {}
  }

  function setMode(mode, persist) {
    state.mode = mode === "advanced" ? "advanced" : "simple";
    document.body.setAttribute("data-mode", state.mode);
    $("modeSimple").setAttribute("aria-pressed", state.mode === "simple");
    $("modeAdvanced").setAttribute("aria-pressed", state.mode === "advanced");
    if (persist) { try { localStorage.setItem("sp-mode", state.mode); } catch (_) {} }
    if (state.data) renderAll();
  }

  // ---------------- 数据刷新 ----------------
  async function refresh() {
    const generation = ++state.generation;
    try {
      const [st, lg] = await Promise.all([api("/api/state"), api("/api/ledger?limit=80")]);
      if (generation !== state.generation || !st.ok) return;
      const firstLoad = !state.data;
      // Random loopback ports have independent localStorage. Restore the
      // profile's preference on startup unless the URL explicitly overrides it.
      if (firstLoad && !themeOverride && st.settings && st.settings.theme) applyTheme(st.settings.theme);
      state.data = st;
      state.ledger = lg.rows || [];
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
      $("connectionNotice").textContent = "未能更新看板，当前显示的可能是旧数据。请从托盘重新打开控制台，或检查本地服务。" + err.message;
      updateActions();
    }
  }
  function renderAll() {
    const d = state.data;
    if (!d) return;
    const rep = d.stats || {};
    $("demoFoot").hidden = !d.demo;
    $("aboutVer").textContent = "SignPilot v" + d.version;
    $("todayReal").textContent = "+" + (rep.today_real || 0);
    $("totalReal").textContent = "+" + (rep.total_real || 0);
    $("streak").textContent = (rep.streak_days || 0) + " 天";
    $("rate").textContent = rep.success_rate != null ? rep.success_rate + "%" : "—";
    $("estimated").textContent = rep.total_estimated || 0;
    $("todaySub").textContent = "只统计已核验的到账" + (rep.period_value_yuan ? " · 近 30 天捕获 ≈ ¥" + rep.period_value_yuan : "");

    $("demoNotice").hidden = !d.demo;
    const pending = d.pending_approval;
    $("approvalNote").hidden = !pending;
    if (pending) {
      $("pendingText").textContent = pending.scopes.length + " 个平台等待人工授权 · 约 " + pending.expires_in + " 秒后失效";
      $("resumeApproval").onclick = () => confirmBatch(pending.scopes, pending.approval_id);
    }
    $("btnDemo").hidden = d.demo;
    $("btnScanAgents").hidden = d.demo;
    $("btnAdd").hidden = d.demo;

    renderServices(d.services || []);
    if (state.mode === "simple") {
      renderRecent();
      return;
    }
    renderLedger();
    renderHeatmap(d.heatmap || []);
    renderBars(d.daily || [], rep);
    renderConsents(d.consents || []);
    renderAudits(d.audits || []);
    renderLogs(d.logs || []);
    renderDev(d);
  }

  const FILTERS = { active: "已启用", todo: "待处理", held: "待跟进", done: "已完成", off: "已停用" };
  const DAILY_LABEL = { ...ST, UNKNOWN: "待查询", DISABLED: "已停用", MISSING: "待配置", UNVERIFIED: "未核验" };

  function canClaim(s) {
    return s.daily.can_batch;
  }

  function targets() {
    return state.visible.filter(canClaim).map((s) => s.id);
  }

  function updateActions() {
    const count = targets().length;
    const blocked = !state.data || state.offline || state.busy || state.data.active;
    const running = state.busy || (state.data && state.data.active);
    $("claimLabel").textContent = running && !state.checking ? "处理中…" : "领取待办";
    $("btnClaimAll").disabled = blocked || !count;
    $("btnClaimAll").hidden = !!state.data && !count;
    $("btnClaimAll").title = "领取当前列表中 " + count + " 个平台的待办";
    const queryFirst = !count || state.visible.filter(canClaim).every((s) => s.daily.stage === "unchecked");
    $("btnCheck").classList.toggle("btn-primary", queryFirst);
    $("btnClaimAll").classList.toggle("btn-primary", !queryFirst);
    $("btnCheck").classList.toggle("checking", !!state.checking);
    $("btnCheck").hidden = !!state.data && !state.visible.some((s) => s.daily.can_check);
    $("btnCheck").disabled = blocked || $("btnCheck").hidden;
    $("btnCheck").parentElement.hidden = $("btnCheck").hidden && $("btnClaimAll").hidden;
    $("btnCheck").title = "仅查询当前列表中支持状态查询的平台，不领取";
    $("serviceList").inert = !!blocked;
  }

  function serviceHint(s) {
    const d = s.daily;
    if (!s.enabled) return s.disabled_reason || "重新启用后可参与领取";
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
    return esc(q.remaining) + (q.limit != null ? " / " + esc(q.limit) : "") + " " + esc(q.unit);
  }

  function refreshTime(d) {
    if (!d.next_refresh) return "";
    return (d.next_refresh.slice(0, 10) === d.date ? "今天 " : "明天 ") + d.next_refresh.slice(11) + " 刷新";
  }

  function rowKey(id) { return state.mode + ":" + id; }

  function serviceRow(s, health) {
    const d = s.daily;
    const isBuiltin = s.runtime === "python";
    const advanced = state.mode === "advanced";
    const expanded = state.expanded.get(rowKey(s.id)) ?? advanced;
    const id = esc(s.id);
    const name = esc(s.name);
    const button = (act, label, cls = "") => '<button class="btn btn-sm ' + cls + '" data-act="' + act +
      '" data-id="' + id + '" aria-label="' + label + ' ' + name + '">' + label + '</button>';
    const hasError = d.check_error || ["FAILED", "MISSING", "UNVERIFIED"].includes(d.status);
    const tone = hasError ? "issue" : (d.completed || d.status === "READY" ? "success" : "");
    const status = hasError || d.status === "DISABLED" ? serviceHint(s)
      : d.stage === "waiting" && d.next_refresh ? "等待刷新" : (DAILY_LABEL[d.status] || d.status);
    const hints = [status];
    if (d.completed && d.received) hints.push("到账 +" + d.received);
    if (d.can_batch && s.risk !== "low") hints.push(s.risk === "high" ? "高风险，每次确认" : "每次需确认");
    if (s.days_left != null && s.days_left <= 14) hints.push(s.days_left <= 0 ? "已到期" : s.days_left + " 天后到期");
    const last = s.last_run_at ? s.last_run_at.slice(5, 16) + " · " + (ST[s.last_status] || s.last_status) : "暂无记录";
    const actions = [], tools = [];
    if (d.can_check) actions.push(button("status", hasError ? "重新查询" : "查询", "btn-ghost"));
    if (s.enabled && !isBuiltin && (s.secrets || []).length) {
      const missing = d.status === "MISSING";
      const keyButton = button("vault", missing ? "填入密钥" : "更新密钥");
      if (missing || d.error_code === "AUTH_EXPIRED" || d.check_error === "AUTH_EXPIRED") actions.push(keyButton);
      else tools.push(keyButton);
    }
    if (canClaim(s)) actions.push(button("claim", d.status === "FAILED" ? "重试" : "领取", "claim-one"));
    else if (advanced && s.enabled && d.status !== "MISSING") tools.push(button("rerun", "再次执行"));
    if (advanced && !isBuiltin) {
      if (s.runtime === "http") tools.push(button("heal", "自愈"));
      tools.push(button("yaml", "YAML"), button("delete", "删除", "btn-danger-ghost"));
    }
    if (!s.unavailable_reason) tools.push('<label class="toggle">参与领取<span class="switch"><input type="checkbox" aria-label="启用 ' +
      name + '" data-act="toggle" data-id="' + id + '" ' + (s.enabled ? "checked" : "") + '/><span class="slider"></span></span></label>');

    const checked = d.last_checked_at;
    const checkText = checked ? esc(checked.slice(checked.startsWith(d.date) ? 11 : 5, 16)) +
      (d.checked_at ? " 已查询" : " · 请刷新") : (d.can_check ? "未查询" : "不支持");
    const fields = [["上次领取", esc(last)], ["剩余额度", quotaValue(d.quota)], ["状态查询", checkText]];
    if (d.next_refresh) fields.push(["平台刷新", esc(refreshTime(d)) + " (UTC" + esc(d.utc_offset) + ")"]);
    const meta = [s.id, TRUST_LABEL[s.trust], RISK_LABEL[s.risk], (s.hosts || []).join(", "),
      health ? "成功率 " + health.success_rate + "%" : "", s.expires_at, s.redeem_note].filter(Boolean);
    const balance = d.quota ? '<div class="balance"><span>剩余</span> ' + quotaValue(d.quota) + '</div>' : "";
    const next = s.enabled && d.next_refresh ? '<div class="refresh-time" title="UTC' + esc(d.utc_offset) + '">' +
      esc(refreshTime(d)) + '</div>' : "";
    return '<article class="service' + (s.enabled ? "" : " disabled") + '">' +
      '<div class="service-line">' + serviceMark(s) +
      '<div class="svc-main"><div class="svc-name">' + name + '</div><div class="svc-msg ' + tone + '">' +
      '<span>' + esc(hints[0]) + '</span>' + (hints.length > 1 ? " · " + esc(hints.slice(1).join(" · ")) : "") + '</div></div>' +
      '<div class="quota-cell">' + balance + next + '</div><div class="svc-actions">' + actions.join("") +
      '<button class="icon-btn disclosure" aria-expanded="' + expanded + '" aria-label="' + name + ' 详情" aria-controls="details-' +
      id + '" data-act="details" data-id="' + id + '" title="查看详情与启用设置">' +
      '<svg class="chevron" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>' +
      '</div></div><div class="service-details" id="details-' + id + '"' + (expanded ? '' : ' hidden') + '>' +
      '<dl>' + fields.map(([label, value]) => '<div><dt>' + label + '</dt><dd>' + value + '</dd></div>').join("") + '</dl>' +
      '<div class="detail-note">' + esc(serviceHint(s)) + '</div>' +
      (advanced ? '<div class="svc-meta">' + esc(meta.join(" · ")) + '</div>' : "") +
      (tools.length ? '<div class="detail-tools">' + tools.join("") + '</div>' : "") + '</div></article>';
  }

  function renderOverview(board, next) {
    const grouped = board.groups;
    const total = grouped.active.length;
    const done = grouped.done.length;
    const ring = $("progressRing");
    const value = done + " / " + total;
    if (ring.getAttribute("aria-valuetext") !== value) {
      $("progressCount").innerHTML = '<b>' + done + '</b><span>/</span>' + total;
      ring.style.setProperty("--progress", total ? (100 * done / total) + "%" : "0%");
      ring.setAttribute("aria-valuemax", String(total || 1));
      ring.setAttribute("aria-valuenow", String(done));
      ring.setAttribute("aria-valuetext", value);
    }
    if ($("todayTitle").textContent !== board.title) $("todayTitle").textContent = board.title;
    const firstUse = !state.data.demo && !state.ledger.length && total &&
      grouped.active.every((s) => s.trust === "builtin" && s.daily.stage === "unchecked" && !s.daily.last_checked_at);
    const note = board.note || (firstUse ? "先登录客户端，再刷新状态" : "");
    $("todayNote").textContent = note;
    $("todayNote").hidden = !note;
    $("todayNote").classList.toggle("credited", board.complete);
    const date = new Date();
    $("localDate").textContent = date.toLocaleDateString("zh-CN", {month: "long", day: "numeric"}) +
      " " + date.toLocaleDateString("zh-CN", {weekday: "short"});
    $("scheduleText").textContent = next.enabled ? "下次 " + next.time : "设置定时";
  }
  function renderServices(svcs) {
    const board = signPilotDashboard(svcs, state.data.stats.today_real);
    const grouped = board.groups;
    renderOverview(board, state.data.schedule_next || {});
    if (state.filter === "held" && !grouped.held.length) state.filter = "active";
    $("filters").querySelectorAll("button").forEach((btn) => {
      const key = btn.dataset.filter;
      btn.hidden = key === "held" && !grouped.held.length;
      btn.title = FILTERS[key] + " " + grouped[key].length + " 个平台";
      btn.setAttribute("aria-pressed", String(key === state.filter));
    });
    state.visible = grouped[state.filter];
    const box = $("serviceList");
    const health = new Map((state.data.stats.by_service || []).map((b) => [b.service_id, b]));
    const empty = {active: grouped.off.length ? "没有已启用的平台。可在「已停用」中开启，或添加新平台。" : "请先添加平台。",
      todo: grouped.held.length ? "没有可直接处理的平台，可在「待跟进」查看原因。" : "没有待处理的平台",
      held: "没有待跟进的平台", done: "今天还没有确认完成的平台", off: "没有已停用的平台"};
    const html = state.visible.map((s) => serviceRow(s, health.get(s.id))).join("") ||
      '<div class="empty">' + empty[state.filter] + '</div>';
    // Preserve keyboard focus and avoid replacing rows every three seconds.
    if (state.rowsHtml !== html) {
      const previous = box.contains(document.activeElement) ? document.activeElement.dataset : null;
      state.rowsHtml = html;
      box.innerHTML = html;
      if (previous && previous.id) {
        const same = Array.from(box.querySelectorAll("[data-act]")).find((el) =>
          el.dataset.id === previous.id && el.dataset.act === previous.act);
        if (same) same.focus({ preventScroll: true });
      }
    }
    $("svcCount").textContent = "显示 " + state.visible.length + " / " + svcs.length + " 个平台";

    updateActions();
  }

  $("serviceList").addEventListener("click", (event) => {
    const el = event.target.closest("button[data-act]") ||
      event.target.closest(".service-line")?.querySelector(".disclosure");
    if (!el || state.busy) return;
    const { act, id } = el.dataset;
    if (act === "details") {
      const show = el.getAttribute("aria-expanded") !== "true";
      state.expanded.set(rowKey(id), show);
      el.setAttribute("aria-expanded", String(show));
      $(el.getAttribute("aria-controls")).hidden = !show;
    } else if (act === "claim") claim([id]);
    else if (act === "rerun") claim([id], null, null, false);
    else if (act === "status") checkStatus([id]);
    else if (act === "heal") heal(id);
    else if (act === "delete") deleteService(id);
    else if (act === "yaml") openYaml(id);
    else if (act === "vault") openVaultModal(id);
  });
  $("serviceList").addEventListener("change", async (event) => {
    const el = event.target;
    if (el.dataset.act !== "toggle") return;
    el.disabled = true;
    try {
      const res = await api("/api/service/toggle", { id: el.dataset.id, enabled: el.checked });
      if (!res.ok) throw new Error(res.message || "操作失败");
      if (el.checked) state.filter = "active";
      state.rowsHtml = null;
      await refresh();
    } catch (err) { el.checked = !el.checked; toast(err.message, true); }
    finally { el.disabled = false; }
  });
  // ---------------- 最近记录（简单模式） ----------------
  function renderRecent() {
    const box = $("recentSimple");
    const rows = (state.ledger || []).filter((r) => r.status !== "DUPLICATE").slice(0, 5);
    $("recentCount").textContent = rows.length ? String(rows.length) : "";
    if (!rows.length) {
      box.innerHTML = '<div class="empty">暂无领取记录。可先刷新平台状态，再领取奖励。</div>';
      return;
    }
    box.innerHTML = rows.map((r) => {
      const cls = r.status === "FAILED" ? "err" : (OK_STATUS.includes(r.status) ? "ok" : "");
      let amt = "";
      if (r.status === "CLAIMED" && r.amount_real) amt = "+" + esc(r.amount_real);
      else if (r.status === "CLAIMED" && r.amount_estimated) amt = "≈" + esc(r.amount_estimated);
      const msg = friendlyMsg(r);
      return '<div class="recent-row">' +
        '<span class="recent-dot ' + cls + '"></span>' +
        '<div style="min-width:0"><div class="recent-name">' + esc(r.service_name || r.service_id) + "</div>" +
        '<div class="recent-msg">' + esc(msg) + "</div></div>" +
        '<span class="amt">' + amt + "</span>" +
        '<span class="recent-time">' + esc(String(r.ts || "").slice(5, 16)) + "</span>" +
      "</div>";
    }).join("");
  }

  // ---------------- 账本表格（高级模式） ----------------
  function renderLedger() {
    const body = $("ledgerBody");
    const rows = state.ledger || [];
    $("ledgerCount").textContent = rows.length ? rows.length + " 条" : "";
    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="6"><div class="empty">账本为空</div></td></tr>';
      return;
    }
    body.innerHTML = rows.map((r) => {
      const chipCls = r.status === "FAILED" ? "err" : (OK_STATUS.includes(r.status) ? "ok" : "");
      const real = r.amount_real ? '<span class="real">+' + esc(r.amount_real) + "</span>" : "—";
      const est = r.amount_estimated ? esc(r.amount_estimated) : "—";
      return "<tr>" +
        '<td class="time">' + esc(String(r.ts || "").slice(5, 16)) + "</td>" +
        "<td>" + esc(r.service_name || r.service_id) + "</td>" +
        '<td><span class="chip ' + chipCls + '">' + esc(ST[r.status] || r.status) + "</span></td>" +
        '<td class="num">' + real + "</td>" +
        '<td class="num">' + est + "</td>" +
        '<td class="msg" title="' + esc(r.message) + '">' + esc(r.message) + "</td>" +
      "</tr>";
    }).join("");
  }

  // ---------------- 高级面板 ----------------
  function renderHeatmap(cells) {
    const box = $("heatmap");
    box.innerHTML = cells.map((c) => {
      const lv = c.count >= 3 ? 3 : c.count >= 2 ? 2 : c.count >= 1 ? 1 : 0;
      return '<div class="heat-cell' + (lv ? " lv" + lv : "") + '" title="' + esc(c.date) + "：捕获 " + esc(c.count) + " 个平台" + (c.real ? "，真实 +" + esc(c.real) : "") + '"></div>';
    }).join("");
    $("heatMeta").textContent = cells.filter((c) => c.count > 0).length + " / " + cells.length + " 天活跃";
  }

  function renderBars(daily, stats) {
    const box = $("dailyBars");
    const rep = stats || {};
    const parts = ["近 14 天真实到账"];
    if (rep.period_value_yuan) parts.push("≈ ¥" + rep.period_value_yuan);
    if (rep.payback_rate != null) parts.push("回本 " + rep.payback_rate + "%");
    if (rep.heal && (rep.heal.candidates || rep.heal.applied)) {
      const ar = rep.heal.apply_rate != null ? rep.heal.apply_rate + "%" : "—";
      parts.push("自愈应用 " + rep.heal.applied + "/" + rep.heal.candidates + "（应用率 " + ar + "）");
    }
    $("valueMeta").textContent = parts.join(" · ");
    const max = Math.max(1, ...daily.map((d) => d.real || 0));
    box.innerHTML = daily.map((d, i) => {
      const h = d.real ? Math.max(4, Math.round((d.real / max) * 100)) : 0;
      const label = (i % 2 === 0 || i === daily.length - 1) ? d.date.slice(5) : "";
      return '<div class="bar-col" title="' + esc(d.date) + "：真实 +" + esc(d.real || 0) + '">' +
        '<div class="bar-track"><div class="bar-fill" style="height:' + h + '%"></div></div>' +
        '<div class="bar-label">' + esc(label) + "</div>" +
      "</div>";
    }).join("");
  }

  function renderConsents(list) {
    const box = $("consentList");
    $("consentCount").textContent = list.length + " 条授权";
    if (!list.length) {
      box.innerHTML = '<div class="empty">还没有授权记录</div>';
      return;
    }
    box.innerHTML = list.map((c) => {
      const sc = c.scopes || {};
      return '<div class="consent-row">' +
        "<div><b>" + esc(sc.name || c.capability_id) + "</b><small>" + esc((sc.hosts || []).join(", ")) + " · " + esc(String(c.granted_at || "").slice(5, 16)) + "</small></div>" +
        '<button class="btn btn-sm btn-ghost btn-danger-ghost" data-revoke="' + esc(c.capability_id) + '">撤销</button>' +
      "</div>";
    }).join("");
    box.querySelectorAll("[data-revoke]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api("/api/consent/revoke", { id: btn.getAttribute("data-revoke") });
          toast("已撤销授权");
          await refresh();
        } catch (e) { toast(e.message, true); }
      };
    });
  }

  function renderAudits(rows) {
    const box = $("auditList");
    const list = rows.slice(0, 10);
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
    if (state.logsClearedCount > logs.length) state.logsClearedCount = 0;
    const visible = logs.slice(state.logsClearedCount);
    if (!visible.length) {
      box.innerHTML = '<div class="muted">暂无运行日志</div>';
      return;
    }
    box.innerHTML = visible.map((l) => {
      const cls = l.level === "ok" ? "ok" : (l.level === "error" ? "error" : "");
      return '<div class="log-line ' + cls + '">[' + esc(l.ts || "") + "] " + esc(l.text || "") + "</div>";
    }).join("");
    box.scrollTop = box.scrollHeight;
  }

  function renderDev(d) {
    const home = d.home || "~/.signpilot";
    const cfg = { mcpServers: { signpilot: { command: "signpilot", args: ["mcp"], env: { SIGNPILOT_HOME: home } } } };
    $("mcpSnippet").textContent = JSON.stringify(cfg, null, 2);
    $("cliSnippet").textContent = "signpilot demo --open\nsignpilot run --dry-run\nsignpilot run --yes\nsignpilot heal <id> --apply\nsignpilot export --cloud\nsignpilot ledger --verify";
    $("devMeta").textContent = "数据目录：" + home + " · 版本 v" + (d.version || "2.1") + " · MCP: signpilot mcp";
  }

  // ---------------- 使用指南与演示 ----------------
  function showGuide() {
    const steps = [
      ["查询", "「扫描本机」可识别已安装的客户端。登录后点击「刷新状态」查询当前列表。余额保留 5 分钟，已领状态保留至平台刷新或当天结束。"],
      ["待跟进", "暂不可领、登录失效和未核验的平台不参加批量领取。请按提示处理，再点「重新查询」。"],
      ["领取", "行内「领取」只处理一个平台。「领取待办」只处理当前列表中符合条件的平台。"],
      ["授权", "首次及每次中高风险领取都需要核对桌面弹窗并输入确认码。低风险授权可以在高级模式撤销。"],
      ["查看详情", "展开平台查看上次领取、剩余额度和启用开关。平台未返回余额时显示「未获取」。"],
      ["定时", "定时任务按电脑本地时间运行。桌面版可单独开启平台刷新提醒，只通知，不领取。"],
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
  function openFormModal(title, desc, bodyHtml, okText, onOk) {
    $("modalCancel").hidden = false;
    $("modalTitle").textContent = title;
    $("modalDesc").textContent = desc || "";
    $("modalBody").innerHTML = bodyHtml;
    $("modalOk").textContent = okText || "确认";
    $("modalOk").disabled = false;
    state.modalOk = onOk;
    $("modal").classList.add("open");
    $("modal").setAttribute("aria-hidden", "false");
  }

  function openDangerConfirm(title, desc, word, okText, onOk) {
    const html =
      '<div class="inline-msg err">' + esc(desc) + "</div>" +
      '<div class="field"><label>请输入确认词 <code>' + esc(word) + "</code> 以继续</label>" +
      '<input class="input" type="text" autocomplete="off" data-danger-input placeholder="' + esc(word) + '"/></div>' +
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
    $("modal").classList.remove("open");
    $("modal").setAttribute("aria-hidden", "true");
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
      '<div class="field"><label>6 位确认码（显示在桌面弹窗中，由人类输入）</label>' +
      '<input class="input" type="text" inputmode="numeric" maxlength="6" autocomplete="off" data-approval-code placeholder="请输入 6 位数字确认码"/></div>'
    );
    openFormModal("人工确认", "请查看桌面弹窗中的能力范围与 6 位确认码，由人类输入后继续；AI 不能自行确认。", html, "输入确认码并继续", onOk);
  }

  function openVaultModal(id) {
    const s = ((state.data && state.data.services) || []).find((x) => x.id === id);
    if (!s) return;
    const keys = (s.missing_secrets && s.missing_secrets.length) ? s.missing_secrets : (s.secrets || []);
    if (!keys.length) { toast("该平台不需要手动填写密钥"); return; }
    const html = keys.map((k) => (
      '<div class="field"><label>' + esc(k) + "</label>" +
      '<input class="input" type="password" data-vkey="' + esc(k) + '" placeholder="粘贴 Cookie / Token（只保存在本机保险箱）" autocomplete="off"/></div>'
    )).join("");
    openFormModal(s.name + " · 填入登录信息", "密钥只会写入本机加密保险箱，不会出现在日志、接口返回或 AI 上下文里。", html, "保存密钥", async () => {
      const inputs = $("modalBody").querySelectorAll("[data-vkey]");
      let saved = 0;
      for (const inp of inputs) {
        const val = (inp.value || "").trim();
        if (!val) continue;
        await api("/api/vault/set", { key: inp.getAttribute("data-vkey"), value: val });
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
    if (state.busy) return;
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
  let lastUrlReport = null;
  let selectedCandIdx = 0;
  let loginPollTimer = null;
  let loginTaskId = null;

  function showMsg(id, text, kind) {
    const el = $(id);
    if (!el) return;
    el.className = "inline-msg " + (kind || "");
    el.textContent = text || "";
  }

  function openAddModal() {
    lastUrlReport = null;
    selectedCandIdx = 0;
    $("urlOptions").innerHTML = "";
    showMsg("urlMsg", "", "");
    showMsg("curlMsg", "", "");
    showMsg("aiMsg", "", "");
    $("aiResult").innerHTML = "";
    $("addModal").classList.add("open");
    $("addModal").setAttribute("aria-hidden", "false");
  }

  function closeAddModal() {
    $("addModal").classList.remove("open");
    $("addModal").setAttribute("aria-hidden", "true");
    if (loginPollTimer) { clearInterval(loginPollTimer); loginPollTimer = null; }
  }

  async function runUrlDetect() {
    const url = ($("urlInput").value || "").trim();
    if (!url) return showMsg("urlMsg", "先把网站地址粘贴到上面的框里。", "err");
    $("btnUrlDetect").disabled = true;
    $("btnUrlDetect").textContent = "正在检测…";
    showMsg("urlMsg", "正在分析签到接口（约 5～20 秒）…", "ok");
    try {
      const r = await api("/api/url/detect", { url, name: ($("urlName").value || "").trim() });
      if (!r.ok) { showMsg("urlMsg", r.message || "检测失败", "err"); return; }
      lastUrlReport = r;
      selectedCandIdx = 0;
      showMsg("urlMsg", r.message, (r.options && r.options.length) ? "ok" : "err");
      if (r.options && r.options.length) renderUrlOptions();
    } catch (e) {
      showMsg("urlMsg", "检测失败：" + e.message, "err");
    } finally {
      $("btnUrlDetect").disabled = false;
      $("btnUrlDetect").textContent = "直接检测";
    }
  }

  function resetLoginBtn() {
    $("btnLoginCapture").disabled = false;
    $("btnLoginCapture").textContent = "弹登录小窗口";
    $("btnLoginCancel").style.display = "none";
  }

  function startLoginCapture() {
    const url = ($("urlInput").value || "").trim();
    if (!url) return showMsg("urlMsg", "先把网站地址粘贴到上面的框里。", "err");
    $("btnLoginCapture").disabled = true;
    $("btnLoginCapture").textContent = "小窗口运行中…";
    $("btnLoginCancel").style.display = "";
    showMsg("urlMsg", "登录小窗口已打开，请在里面登录后稍等，会自动检测。", "ok");
    api("/api/url/auto_login", { url, name: ($("urlName").value || "").trim() }).then((r) => {
      if (!r.ok) { showMsg("urlMsg", r.message || "启动失败", "err"); resetLoginBtn(); return; }
      loginTaskId = r.task_id;
      if (loginPollTimer) clearInterval(loginPollTimer);
      loginPollTimer = setInterval(async () => {
        try {
          const st = await api("/api/url/auto_status?task_id=" + encodeURIComponent(loginTaskId));
          const t = st.task || {};
          if (t.status === "running") { showMsg("urlMsg", t.message || "正在检测中…", "ok"); return; }
          clearInterval(loginPollTimer);
          loginPollTimer = null;
          resetLoginBtn();
          if (t.status === "done" && t.result) {
            lastUrlReport = t.result;
            selectedCandIdx = 0;
            showMsg("urlMsg", "检测完成：" + (t.message || ""), "ok");
            renderUrlOptions();
          } else {
            showMsg("urlMsg", t.message || "未检测到结果", "err");
          }
        } catch (_) { /* 下一轮重试 */ }
      }, 1500);
    }).catch((e) => {
      showMsg("urlMsg", "启动失败：" + e.message, "err");
      resetLoginBtn();
    });
  }

  function renderUrlOptions() {
    const r = lastUrlReport;
    const box = $("urlOptions");
    box.innerHTML = r.options.map((o, i) => (
      '<label class="cand-item' + (i === selectedCandIdx ? " sel" : "") + '" data-cand="' + i + '">' +
        '<div><input type="radio" name="cand" ' + (i === selectedCandIdx ? "checked" : "") + '/> <b>' + esc(o.method) + '</b> <code>' + esc(o.path) + '</code></div>' +
        '<div class="cand-note">' + esc(o.note || "") + '</div>' +
        (o.sample ? '<pre>' + esc(o.sample) + "</pre>" : "") +
      "</label>"
    )).join("") +
    '<div class="form-row"><input class="input" id="urlSaveName" placeholder="平台名称：' + esc(r.site_name) + '" /><button class="btn btn-primary" id="btnSaveUrl">添加这个平台</button></div>';
    box.querySelectorAll("[data-cand]").forEach((el) => {
      el.onclick = () => {
        selectedCandIdx = parseInt(el.getAttribute("data-cand"), 10);
        renderUrlOptions();
      };
    });
    $("btnSaveUrl").onclick = async () => {
      const opt = r.options[selectedCandIdx];
      if (!opt) return;
      try {
        const res = await api("/api/url/save", {
          session_token: r.session_token, spec_id: opt.spec_id, yaml: opt.yaml,
          name: ($("urlSaveName").value || "").trim(),
        });
        if (!res.ok) return showMsg("urlMsg", res.message || "保存失败", "err");
        toast("已添加平台：" + res.recipe_id);
        closeAddModal();
        await refresh();
      } catch (e) { showMsg("urlMsg", e.message, "err"); }
    };
  }

  async function importCurl() {
    const curl = ($("curlInput").value || "").trim();
    if (!curl) return showMsg("curlMsg", "请先粘贴一条 cURL 命令。", "err");
    showMsg("curlMsg", "正在解析并保存…", "ok");
    try {
      const r = await api("/api/import/curl", {
        curl, id: ($("curlId").value || "").trim(), name: ($("curlName").value || "").trim(),
      });
      if (!r.ok) return showMsg("curlMsg", r.message || "导入失败", "err");
      showMsg("curlMsg", "已导入：" + r.recipe_id + "（密钥已入保险箱）", "ok");
      toast("已导入平台：" + r.recipe_id);
      await refresh();
    } catch (e) { showMsg("curlMsg", e.message, "err"); }
  }

  // ---------------- 扫描本机 AI 工具 ----------------
  let agentScanData = null;

  function openAgentModal() {
    $("agentModal").classList.add("open");
    $("agentModal").setAttribute("aria-hidden", "false");
    runAgentScan();
  }

  function closeAgentModal() {
    $("agentModal").classList.remove("open");
    $("agentModal").setAttribute("aria-hidden", "true");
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
          (a.support === "native" ? '<span class="tag brand simple-only">内置支持</span>' : "") +
          (a.evidence ? '<span class="tag advanced-only">' + esc(a.evidence) + "</span>" : "") +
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
    $("btnAiBuild").disabled = true;
    $("btnAiBuild").textContent = "生成中…";
    showMsg("aiMsg", "正在生成配方…", "ok");
    $("aiResult").innerHTML = "";
    try {
      const r = await api("/api/ai/build", {
        input, id: ($("aiId").value || "").trim(), name: ($("aiName").value || "").trim(),
      });
      if (!r.ok) { showMsg("aiMsg", r.message || "生成失败", "err"); return; }
      const srcText = r.source === "local-rules" ? "未配置 AI 接口，已用本地 cURL 规则生成" : "AI 已生成候选配方";
      showMsg("aiMsg", srcText + (r.secrets_count ? "（自动提取 " + r.secrets_count + " 个密钥）" : ""), "ok");
      $("aiResult").innerHTML = '<pre class="code">' + esc(r.yaml) + "</pre>" +
        ((r.warnings || []).length ? '<div class="hint">' + esc(r.warnings.join("；")) + "</div>" : "") +
        '<div class="form-row"><button class="btn btn-primary" id="btnAiSave">保存并使用</button></div>';
      $("btnAiSave").onclick = async () => {
        try {
          const saved = await api("/api/ai/build", { apply: true, token: r.token });
          if (!saved.ok) return showMsg("aiMsg", saved.message || "保存失败", "err");
          toast("已保存能力：" + saved.recipe_id);
          closeAddModal();
          await refresh();
        } catch (e) { showMsg("aiMsg", e.message, "err"); }
      };
    } catch (e) {
      showMsg("aiMsg", e.message, "err");
    } finally {
      $("btnAiBuild").disabled = false;
      $("btnAiBuild").textContent = "AI 生成配方";
    }
  }

  async function importCloudLedger() {
    const path = ($("setCloudLedgerPath").value || "").trim();
    if (!path) return showMsg("setExportMsg", "请填写云端账本 JSON 文件路径。", "err");
    try {
      const r = await api("/api/ledger/import", { path });
      showMsg("setExportMsg", "已导入云端账本：新增 " + r.inserted + " 条，跳过重复 " + r.skipped + " 条", "ok");
      await refresh();
    } catch (e) {
      showMsg("setExportMsg", e.message, "err");
    }
  }

  // ---------------- 设置 ----------------
  function openSettings() {
    const d = state.data || {};
    const cfg = d.settings || {};
    $("setSchedEnabled").checked = !!cfg.schedule_enabled;
    $("setSchedTimes").value = cfg.schedule_times || cfg.schedule_time || "";
    $("setCatchup").checked = cfg.schedule_catchup !== false;
    $("reminderRow").hidden = !d.desktop;
    $("reminderHint").hidden = !d.desktop;
    $("setRefreshReminders").checked = cfg.refresh_reminders === true;
    $("currentVersion").textContent = "SignPilot v" + d.version;
    $("updateInfo").hidden = true;
    $("releaseLink").hidden = true;
    $("setNotifyMode").value = cfg.notify_mode || "on_fail";
    $("setNotifyType").value = cfg.notify_type || "custom";
    $("setWebhook").value = "";
    $("setAutostart").checked = !!d.autostart;
    $("setAutostart").disabled = !!d.demo;
    $("setAllowCode").checked = !!cfg.allow_local_code;
    $("setAutoExit").checked = !!cfg.auto_exit;
    $("setTheme").value = document.documentElement.getAttribute("data-theme") || "light";
    $("setAiBaseUrl").value = cfg.ai_base_url || "https://api.openai.com/v1";
    $("setAiModel").value = cfg.ai_model || "";
    $("setAiKey").value = "";
    $("setPointsPerYuan").value = cfg.points_per_yuan != null ? cfg.points_per_yuan : 100;
    $("setMonthlyCost").value = cfg.monthly_cost != null ? cfg.monthly_cost : 0;
    $("setCloudLedgerUrl").value = cfg.cloud_ledger_url || "";
    $("setCloudLedgerPath").value = "";
    $("setSchedNext").textContent = (d.schedule_next && d.schedule_next.next_text) ? "下次执行：" + d.schedule_next.next_text : "定时当前未开启";
    showMsg("setMsg", "", "");
    showMsg("setExportMsg", "", "");
    $("settingsModal").classList.add("open");
    $("settingsModal").setAttribute("aria-hidden", "false");
  }

  function closeSettings() {
    $("settingsModal").classList.remove("open");
    $("settingsModal").setAttribute("aria-hidden", "true");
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

  async function saveSettings() {
    try {
      const theme = $("setTheme").value;
      await api("/api/config", {
        schedule_enabled: $("setSchedEnabled").checked,
        schedule_times: ($("setSchedTimes").value || "").trim(),
        schedule_time: (($("setSchedTimes").value || "").split(",")[0] || "09:05").trim(),
        schedule_catchup: $("setCatchup").checked,
        ...(state.data.desktop ? {refresh_reminders: $("setRefreshReminders").checked} : {}),
        notify_mode: $("setNotifyMode").value,
        notify_type: $("setNotifyType").value,
        allow_local_code: $("setAllowCode").checked,
        auto_exit: $("setAutoExit").checked,
        ai_base_url: ($("setAiBaseUrl").value || "").trim() || "https://api.openai.com/v1",
        ai_model: ($("setAiModel").value || "").trim(),
        points_per_yuan: parseFloat($("setPointsPerYuan").value) || 100,
        monthly_cost: parseFloat($("setMonthlyCost").value) || 0,
        cloud_ledger_url: ($("setCloudLedgerUrl").value || "").trim(),
        theme: theme,
      });
      const hook = ($("setWebhook").value || "").trim();
      if (hook) await api("/api/vault/set", { key: "notify.webhook", value: hook });
      const aiKey = ($("setAiKey").value || "").trim();
      if (aiKey) await api("/api/vault/set", { key: "ai.key", value: aiKey });
      if (!state.data.demo && $("setAutostart").checked !== state.data.autostart) {
        await api("/api/autostart", { enabled: $("setAutostart").checked });
      }
      applyTheme(theme);
      toast("设置已保存");
      await refresh();
      openSettings();
      showMsg("setMsg", "设置已保存。", "ok");
    } catch (e) {
      showMsg("setMsg", "保存失败：" + e.message, "err");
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
  $("modeSimple").onclick = () => setMode("simple", true);
  $("modeAdvanced").onclick = () => setMode("advanced", true);
  $("btnClaimAll").onclick = () => claim(targets());
  $("scheduleLink").onclick = openSettings;
  $("btnCheck").onclick = () => checkStatus(state.visible.filter((s) => s.daily.can_check).map((s) => s.id));
  $("filters").onclick = (event) => {
    if (!event.target.dataset.filter || !state.data) return;
    state.filter = event.target.dataset.filter;
    renderServices(state.data.services || []);
  };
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
  $("toggleRecent").onclick = () => {
    const list = $("recentSimple");
    list.hidden = !list.hidden;
    $("toggleRecent").setAttribute("aria-expanded", String(!list.hidden));
  };
  $("btnScanAgents").onclick = openAgentModal;
  $("agentModalClose").onclick = closeAgentModal;
  $("agentModalOk").onclick = closeAgentModal;
  $("agentRescan").onclick = runAgentScan;
  $("agentQuery").onclick = queryInstalled;
  $("agentModal").addEventListener("click", (e) => { if (e.target === $("agentModal")) closeAgentModal(); });
  $("btnAdd").onclick = openAddModal;
  $("addModalClose").onclick = closeAddModal;
  $("addModal").addEventListener("click", (e) => { if (e.target === $("addModal")) closeAddModal(); });
  $("btnUrlDetect").onclick = runUrlDetect;
  $("btnLoginCapture").onclick = startLoginCapture;
  $("btnLoginCancel").onclick = async () => {
    if (loginTaskId) { try { await api("/api/url/cancel", { task_id: loginTaskId }); } catch (_) {} }
    if (loginPollTimer) { clearInterval(loginPollTimer); loginPollTimer = null; }
    resetLoginBtn();
    showMsg("urlMsg", "已取消登录小窗口。", "err");
  };
  $("btnImportCurl").onclick = importCurl;
  $("btnAiBuild").onclick = aiBuild;
  $("btnImportLedger").onclick = importCloudLedger;
  $("btnSettings").onclick = openSettings;
  $("settingsModalClose").onclick = closeSettings;
  $("settingsModalCancel").onclick = closeSettings;
  $("settingsModal").addEventListener("click", (e) => { if (e.target === $("settingsModal")) closeSettings(); });
  $("btnSaveSettings").onclick = saveSettings;
  $("btnCheckUpdates").onclick = checkUpdates;
  $("btnCloudPrepare").onclick = cloudPrepare;
  $("btnExport").onclick = exportBundle;
  $("modalClose").onclick = closeModal;
  $("modalCancel").onclick = closeModal;
  $("modalOk").onclick = async () => {
    const fn = state.modalOk;
    if (typeof fn === "function") await fn();
  };
  $("modal").addEventListener("click", (e) => { if (e.target === $("modal")) closeModal(); });
  $("btnClearLogs").onclick = () => {
    const logs = (state.data && state.data.logs) || [];
    state.logsClearedCount = logs.length;
    renderLogs(logs);
  };
  $("btnCopyMcp").onclick = () => copyText($("mcpSnippet").textContent, "MCP 配置");
  $("btnCopyCli").onclick = () => copyText($("cliSnippet").textContent, "常用命令");
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeModal(); closeAddModal(); closeSettings(); closeAgentModal(); }
  });

  // ---------------- 初始化 ----------------
  let savedTheme = "light";
  let savedMode = "simple";
  let themeOverride = false;
  let initialModal = "";
  try {
    savedTheme = localStorage.getItem("sp-theme") || "light";
    savedMode = localStorage.getItem("sp-mode") || "simple";
  } catch (_) {}
  try {
    const q = new URLSearchParams(location.search);
    const qt = q.get("theme");
    if (qt === "dark" || qt === "light") { savedTheme = qt; themeOverride = true; }
    const qm = q.get("mode");
    if (qm === "advanced" || qm === "simple") savedMode = qm;

    initialModal = q.get("modal");
  } catch (_) {}
  applyTheme(savedTheme);
  setMode(savedMode, false);
  refresh();
  setInterval(() => {
    const anyOpen = $("modal").classList.contains("open") || $("addModal").classList.contains("open") ||
      $("settingsModal").classList.contains("open") || $("agentModal").classList.contains("open");
    if (!document.hidden && !state.busy && !anyOpen) refresh();
  }, 3000);
})();
