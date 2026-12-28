(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = {
    data: null, ledger: [], busy: false, mode: "simple",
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

  function statusLabel(st, simple) {
    if (!simple) return ST[st] || st;
    if (st === "DUPLICATE") return "今天已领";
    if (st === "UNVERIFIED") return "待确认";
    if (st === "SKIPPED") return "已跳过";
    return ST[st] || st;
  }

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
    $("modeSimple").classList.toggle("active", state.mode === "simple");
    $("modeAdvanced").classList.toggle("active", state.mode === "advanced");
    $("modeSimple").setAttribute("aria-selected", state.mode === "simple");
    $("modeAdvanced").setAttribute("aria-selected", state.mode === "advanced");
    $("svcDesc").textContent = state.mode === "advanced"
      ? "每个能力都声明了访问域名、密钥与副作用；首次运行需要授权确认。"
      : "免设置的内置平台可以直接领取；其他平台填入登录信息后即可领取。";
    if (persist) { try { localStorage.setItem("sp-mode", state.mode); } catch (_) {} }
    if (state.data) renderAll();
  }

  // ---------------- 数据刷新 ----------------
  async function refresh() {
    try {
      const [st, lg] = await Promise.all([api("/api/state"), api("/api/ledger?limit=80")]);
      if (st && st.ok) {
        state.data = st;
        state.ledger = (lg && lg.rows) || [];
        renderAll();
      }
    } catch (_) { /* 轮询失败忽略，下一轮重试 */ }
  }

  function renderAll() {
    const d = state.data;
    if (!d) return;
    const rep = d.stats || {};
    $("verBadge").textContent = "v" + (d.version || "2.5.1");
    if ($("aboutVer")) $("aboutVer").textContent = "SignPilot v" + (d.version || "2.5.1");
    $("todayReal").textContent = "+" + (rep.today_real || 0);
    $("totalReal").textContent = "+" + (rep.total_real || 0);
    $("streak").textContent = (rep.streak_days || 0) + " 天";
    $("rate").textContent = rep.success_rate != null ? rep.success_rate + "%" : "—";
    $("estimated").textContent = rep.total_estimated || 0;
    $("todaySub").textContent = "只统计已核验的到账" + (rep.period_value_yuan ? " · 近 30 天捕获 ≈ ¥" + rep.period_value_yuan : "");

    renderOnboard();
    renderServices(d.services || []);
    renderRecent();
    renderLedger();
    renderHeatmap(d.heatmap || []);
    renderBars(d.daily || [], rep);
    renderConsents(d.consents || []);
    renderAudits(d.audits || []);
    renderLogs(d.logs || []);
    renderDev(d);
  }

  // ---------------- 平台 ----------------
  function renderServices(svcs) {
    const box = $("serviceList");
    const healthMap = {};
    const bySvc = (state.data && state.data.stats && state.data.stats.by_service) || [];
    bySvc.forEach((b) => { healthMap[b.service_id] = b; });
    $("svcCount").textContent = svcs.length ? svcs.length + " 个" : "";
    if (!svcs.length) {
      box.innerHTML = '<div class="empty">还没有平台。点击「添加平台」开始，或运行 signpilot demo 体验。</div>';
      return;
    }
    box.innerHTML = svcs.map((s) => {
      const isBuiltin = s.runtime === "python";
      const missing = s.missing_secrets || [];
      const st = s.last_status || "";
      const simple = state.mode !== "advanced";
      const chipCls = st === "FAILED" ? "err" : (OK_STATUS.includes(st) ? "ok" : "");
      const chipText = st ? statusLabel(st, simple) : (missing.length ? "待填登录信息" : "未运行");
      let amt = "";
      if (st === "CLAIMED" && s.last_amount_real) amt = '<span class="amt">+' + esc(s.last_amount_real) + "</span>";
      else if (st === "CLAIMED" && s.last_amount_estimated) amt = '<span class="amt">≈' + esc(s.last_amount_estimated) + "</span>";
      const tags = [
        isBuiltin ? '<span class="tag brand simple-only">免设置</span>' : "",
        s.risk === "high" ? '<span class="tag warn">高风险</span>' : "",
        (!s.enabled && s.disabled_reason) ? '<span class="tag warn">' + esc(s.disabled_reason) + "</span>" : "",
        missing.length ? '<span class="tag warn">缺少登录信息</span>' : "",
        (s.days_left != null && s.days_left <= 14) ? '<span class="tag warn">' + (s.days_left <= 0 ? "已到期" : s.days_left + " 天后到期") + "</span>" : "",
        '<span class="tag advanced-only">' + esc(TRUST_LABEL[s.trust] || s.trust) + "</span>",
        '<span class="tag advanced-only">' + esc(RISK_LABEL[s.risk] || s.risk) + "</span>",
      ].join("");
      const msg = (!s.enabled && s.disabled_reason)
        ? s.disabled_reason
        : (missing.length
          ? "填入登录信息后即可领取"
          : (simple ? friendlyMsg({ status: st, message: s.last_message, error_code: s.last_error_code }) : (s.last_message || s.description || "还没运行过")));
      const h = healthMap[s.id];
      const metaParts = [
        esc(s.id), esc(isBuiltin ? "内置适配器" : s.runtime),
        esc((s.hosts || []).join(", ") || "本机登录态"),
      ];
      if (h && h.success_rate != null) metaParts.push("成功率 " + esc(h.success_rate) + "%");
      if (s.expires_at) metaParts.push("到期 " + esc(s.expires_at));
      if (s.redeem_note) metaParts.push(esc(s.redeem_note));
      const meta = '<div class="svc-meta advanced-only">' + metaParts.join(" · ") + "</div>";
      const actions = missing.length
        ? '<button class="btn btn-sm btn-primary" data-act="vault" data-id="' + esc(s.id) + '">填入密钥</button>'
        : [
            '<button class="btn btn-sm advanced-only" data-act="status" data-id="' + esc(s.id) + '">查状态</button>',
            s.runtime === "http" ? '<button class="btn btn-sm advanced-only" data-act="heal" data-id="' + esc(s.id) + '">自愈</button>' : "",
            !isBuiltin ? '<button class="btn btn-sm advanced-only" data-act="yaml" data-id="' + esc(s.id) + '">YAML</button>' : "",
            !isBuiltin ? '<button class="btn btn-sm advanced-only btn-danger-ghost" data-act="delete" data-id="' + esc(s.id) + '">删除</button>' : "",
            '<button class="btn btn-sm btn-primary" data-act="claim" data-id="' + esc(s.id) + '">领取</button>',
          ].filter(Boolean).join("");
      return '<div class="service' + (s.enabled ? "" : " disabled") + '">' +
        '<div class="svc-avatar">' + esc((s.name || s.id || "?").slice(0, 1).toUpperCase()) + "</div>" +
        '<div class="svc-main">' +
          '<div class="svc-title-row"><span class="svc-name">' + esc(s.name) + "</span>" + tags + "</div>" +
          '<div class="svc-msg" title="' + esc(msg) + '">' + esc(msg) + "</div>" + meta +
        "</div>" +
        '<div class="svc-side">' +
          '<span class="chip ' + chipCls + '">' + esc(chipText) + "</span>" + amt +
          '<div class="svc-actions">' + actions +
            '<label class="switch" title="是否参与一键领取"><input type="checkbox" data-act="toggle" data-id="' + esc(s.id) + '" ' + (s.enabled ? "checked" : "") + '/><span class="slider"></span></label>' +
          "</div>" +
        "</div>" +
      "</div>";
    }).join("");
    box.querySelectorAll("[data-act]").forEach((el) => {
      const act = el.getAttribute("data-act");
      const id = el.getAttribute("data-id");
      if (act === "toggle") {
        el.onchange = async () => {
          try { await api("/api/service/toggle", { id, enabled: el.checked }); await refresh(); }
          catch (e) { toast(e.message, true); }
        };
      } else if (act === "claim") el.onclick = () => claim([id]);
      else if (act === "status") el.onclick = () => checkStatus([id]);
      else if (act === "heal") el.onclick = () => heal(id);
      else if (act === "delete") el.onclick = () => deleteService(id);
      else if (act === "yaml") el.onclick = () => openYaml(id);
      else if (act === "vault") el.onclick = () => openVaultModal(id);
    });
  }

  // ---------------- 最近记录（简单模式） ----------------
  function renderRecent() {
    const box = $("recentSimple");
    const rows = (state.ledger || []).filter((r) => r.status !== "DUPLICATE").slice(0, 5);
    if (!rows.length) {
      box.innerHTML = '<div class="empty">还没有记录。点击右上角「一键领取」开始。</div>';
      return;
    }
    box.innerHTML = rows.map((r) => {
      const cls = r.status === "FAILED" ? "err" : (OK_STATUS.includes(r.status) ? "ok" : "");
      let amt = "";
      if (r.status === "CLAIMED" && r.amount_real) amt = "+" + esc(r.amount_real);
      else if (r.status === "CLAIMED" && r.amount_estimated) amt = "≈" + esc(r.amount_estimated);
      const msg = state.mode === "advanced" ? (r.message || ST[r.status] || r.status) : friendlyMsg(r);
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

  // ---------------- 首次引导 / 演示 / 安全演示 ----------------
  function obGet(k) { try { return localStorage.getItem(k) === "1"; } catch (_) { return false; } }
  function obSet(k) { try { localStorage.setItem(k, "1"); } catch (_) {} }

  function renderOnboard() {
    const card = $("onboard");
    if (!card) return;
    let hidden = false;
    try { hidden = localStorage.getItem("sp-onboarded") === "1"; } catch (_) {}
    card.style.display = hidden ? "none" : "";
    [1, 2, 3].forEach((n) => {
      const el = card.querySelector('[data-step="' + n + '"]');
      if (el) el.classList.toggle("done", obGet("sp-ob" + n));
    });
  }

  function closeOnboard() {
    obSet("sp-onboarded");
    renderOnboard();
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
    const btn = $("btnClaimAll");
    if (btn) {
      btn.disabled = busy;
      btn.textContent = busy ? "执行中…" : "一键领取";
    }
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

  async function claim(ids, approvalCode) {
    if (state.busy) return;
    setBusy(true);
    try {
      const payload = { ids: ids || null };
      if (approvalCode) payload.approval_code = approvalCode;
      const res = await api("/api/claim", payload);
      if (res.needs_confirmation && res.needs_confirmation.length) {
        if (res.results && res.results.length) handleResult(res);
        openConfirm(res.needs_confirmation, async () => {
          const inp = $("modalBody").querySelector("[data-approval-code]");
          const code = inp ? String(inp.value || "").trim() : "";
          if (!/^\d{6}$/.test(code)) { toast("请输入桌面弹窗显示的 6 位确认码", true); return; }
          closeModal();
          await claim(ids, code);
        });
        return;
      }
      handleResult(res);
    } catch (e) {
      toast(e.message, true);
    } finally {
      setBusy(false);
      await refresh();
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
    if (state.busy) return;
    setBusy(true);
    try {
      const res = await api("/api/status", { ids: ids || null });
      handleResult(res);
    } catch (e) {
      toast(e.message, true);
    } finally {
      setBusy(false);
      await refresh();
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
  }

  async function runAgentScan() {
    showMsg("agentMsg", "正在扫描本机已安装的 AI 工具…", "ok");
    $("agentList").innerHTML = "";
    try {
      const r = await api("/api/agents/scan", {});
      if (!r.ok) return showMsg("agentMsg", r.message || "扫描失败", "err");
      agentScanData = r;
      const installed = r.installed || [];
      renderAgentList(installed, null);
      showMsg("agentMsg", installed.length ? ("共识别到 " + installed.length + " 个本机 AI 工具/扩展") : "没有扫描到常见的第三方 AI 工具", installed.length ? "ok" : "");
      const nativeIds = installed.filter((a) => a.support === "native" && a.recipe_id).map((a) => a.recipe_id);
      if (nativeIds.length) {
        showMsg("agentMsg", "正在只读查询内置平台今日状态…", "ok");
        const chk = await api("/api/agents/check", { ids: nativeIds });
        renderAgentList(installed, chk.results || {});
        showMsg("agentMsg", "共识别到 " + installed.length + " 个本机 AI 工具；内置平台状态已更新（只读查询，不领取）", "ok");
      }
      const missing = r.missing_builtin || [];
      if (!installed.length && missing.length) {
        $("agentList").innerHTML = '<div class="empty">内置支持的 ' + esc(missing.map((x) => x.name).join("、")) + " 当前未检测到客户端；安装并登录后重新扫描即可。</div>";
      }
    } catch (e) {
      showMsg("agentMsg", "扫描失败：" + e.message, "err");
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
      if (a.support === "native" && a.recipe_id) {
        const r = checks && checks[a.recipe_id];
        let chip = '<span class="chip">查询中</span>';
        if (r) {
          const cls = r.status === "FAILED" ? "err" : (OK_STATUS.includes(r.status) ? "ok" : "");
          const txt = r.status === "ALREADY" ? "今天已领" : (r.status === "READY" ? "今天可领" : (r.status === "FAILED" ? (r.error_code === "TIMEOUT" ? "查询超时" : "未登录/不可用") : (ST[r.status] || r.status)));
          chip = '<span class="chip ' + cls + '" title="' + esc(r.message || "") + '">' + esc(txt) + "</span>";
        }
        right = chip + '<button class="btn btn-sm btn-primary" data-agent-claim="' + esc(a.recipe_id) + '">领取</button>';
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
    $("setNotifyMode").value = cfg.notify_mode || "on_fail";
    $("setNotifyType").value = cfg.notify_type || "custom";
    $("setWebhook").value = "";
    $("setAutostart").checked = !!d.autostart;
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

  async function saveSettings() {
    try {
      const theme = $("setTheme").value;
      await api("/api/config", {
        schedule_enabled: $("setSchedEnabled").checked,
        schedule_times: ($("setSchedTimes").value || "").trim(),
        schedule_time: (($("setSchedTimes").value || "").split(",")[0] || "09:05").trim(),
        schedule_catchup: $("setCatchup").checked,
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
      await api("/api/autostart", { enabled: $("setAutostart").checked });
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
  $("btnClaimAll").onclick = () => claim(null);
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
  $("btnOnboardClose").onclick = closeOnboard;
  $("ob1").onclick = () => { obSet("sp-ob1"); renderOnboard(); openAgentModal(); };
  $("ob2").onclick = () => { obSet("sp-ob2"); renderOnboard(); openAddModal(); };
  $("ob3").onclick = () => { obSet("sp-ob3"); renderOnboard(); claim(null); };
  $("btnScanAgents").onclick = openAgentModal;
  $("agentModalClose").onclick = closeAgentModal;
  $("agentModalOk").onclick = closeAgentModal;
  $("agentRescan").onclick = runAgentScan;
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
  try {
    savedTheme = localStorage.getItem("sp-theme") || "light";
    savedMode = localStorage.getItem("sp-mode") || "simple";
  } catch (_) {}
  try {
    const q = new URLSearchParams(location.search);
    const qt = q.get("theme");
    if (qt === "dark" || qt === "light") savedTheme = qt;
    const qm = q.get("mode");
    if (qm === "advanced" || qm === "simple") savedMode = qm;
    if (q.get("onboard") === "0") {
      try { localStorage.setItem("sp-onboarded", "1"); } catch (_) {}
    }
    const modal = q.get("modal");
    if (modal === "add") openAddModal();
    else if (modal === "settings") openSettings();
    else if (modal === "agents") openAgentModal();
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
