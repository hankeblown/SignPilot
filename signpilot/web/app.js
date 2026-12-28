(function () {
  "use strict";

  const TOKEN = window.__SP_TOKEN__ || "";
  const $ = (id) => document.getElementById(id);
  const state = { data: null, ledger: [], busy: false, logsClearedCount: 0, modalOk: null };

  const STATUS_LABEL = {
    CLAIMED: "刚领到", ALREADY: "今日已领", READY: "待领取", DONE: "已完成",
    FAILED: "失败", SKIPPED: "已跳过", UNVERIFIED: "未核验", DUPLICATE: "已去重",
    UNAVAILABLE: "不可领",
  };
  const TRUST_LABEL = { builtin: "内置", verified: "已验证", community: "社区", local: "本地" };
  const RISK_LABEL = { low: "低风险", medium: "中风险", high: "高风险" };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  async function api(path, body) {
    const opts = { method: body === undefined ? "GET" : "POST", headers: { "X-SignPilot-Token": TOKEN } };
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
    setTimeout(() => el.remove(), 4200);
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme === "dark" ? "dark" : "light");
    try { localStorage.setItem("sp-theme", theme); } catch (_) {}
  }

  // ---------------- 数据刷新 ----------------
  async function refresh() {
    try {
      const [st, lg] = await Promise.all([api("/api/state"), api("/api/ledger?limit=60")]);
      if (st && st.ok) {
        state.data = st;
        state.ledger = (lg && lg.rows) || [];
        $("connDot").classList.remove("offline");
        renderAll();
      }
    } catch (e) {
      $("connDot").classList.add("offline");
    }
  }

  function renderAll() {
    const d = state.data;
    if (!d) return;
    const rep = d.stats || {};
    const chain = rep.chain || { ok: false, count: 0 };
    $("verBadge").textContent = "v" + (d.version || "2.0");
    $("heroReal").textContent = "+" + (rep.today_real || 0);
    $("heroEst").textContent = rep.today_estimated || 0;
    $("heroChainText").textContent = "账本哈希链：" + (chain.ok ? "校验通过" : "校验异常") + " · " + (chain.count || 0) + " 条回执";
    const chip = $("heroChainChip");
    chip.textContent = chain.ok ? "哈希链通过" : "哈希链异常";
    chip.classList.toggle("bad", !chain.ok);

    $("stTotal").textContent = "+" + (rep.total_real || 0);
    $("stTotalSub").textContent = "估算 " + (rep.total_estimated || 0) + " · 仅统计已核验";
    $("stStreak").textContent = (rep.streak_days || 0) + " 天";
    $("stRate").textContent = (rep.success_rate != null ? rep.success_rate : "—") + "%";
    $("stRateSub").textContent = "成功 " + (rep.success_count || 0) + " / 失败 " + (rep.failure_count || 0);
    $("stActive").textContent = rep.active_days || 0;
    const mins = rep.minutes_saved || 0;
    $("stSaved").textContent = mins >= 60 ? (mins / 60).toFixed(1) + " 小时" : mins + " 分钟";
    const svcs = d.services || [];
    const enabled = svcs.filter((s) => s.enabled).length;
    $("stServices").textContent = svcs.length;
    $("stServicesSub").textContent = enabled + " 个已启用";
    $("svcCount").textContent = svcs.length + " 个能力";

    renderServices(d);
    renderLedger();
    renderHeatmap(d.heatmap || []);
    renderBars(d.daily || []);
    renderConsents(d.consents || []);
    renderAudits(d.audits || []);
    renderLogs(d.logs || []);
    const errCount = Object.keys(d.registry_errors || {}).length;
    if (errCount) toast("有 " + errCount + " 个能力文件损坏，请查看 doctor 输出", true);
  }

  // ---------------- 能力服务 ----------------
  function renderServices(d) {
    const box = $("serviceList");
    const svcs = d.services || [];
    if (!svcs.length) {
      box.innerHTML = '<div class="empty">还没有能力。运行 <code>signpilot demo</code> 或 <code>signpilot import-curl</code> 添加第一个能力。</div>';
      return;
    }
    box.innerHTML = svcs.map((s) => {
      const st = s.last_status || "";
      const missing = s.missing_secrets || [];
      let chip = "";
      if (st) chip = '<span class="chip ' + esc(st) + '">' + esc(STATUS_LABEL[st] || st) + "</span>";
      else if (missing.length) chip = '<span class="chip READY">缺少密钥</span>';
      else chip = '<span class="chip">还没运行</span>';
      const real = s.last_status === "CLAIMED" && s.last_amount_real ? '<span class="amt-real">+' + esc(s.last_amount_real) + "</span>" : "";
      const est = s.last_status === "CLAIMED" && s.last_amount_estimated && !s.last_amount_real ? '<span class="amt-est">估算 ' + esc(s.last_amount_estimated) + "</span>" : "";
      const isBuiltinLocal = s.runtime === "python";
      const tags = [
        isBuiltinLocal ? '<span class="tag trust-builtin">免设置</span>' : '<span class="tag trust-' + esc(s.trust) + '">' + esc(TRUST_LABEL[s.trust] || s.trust) + "</span>",
        s.risk !== "low" ? '<span class="tag risk-' + esc(s.risk) + '">' + esc(RISK_LABEL[s.risk] || s.risk) + "</span>" : "",
        (!isBuiltinLocal && !s.consent && !missing.length) ? '<span class="tag warn">首次需授权</span>' : "",
        missing.length ? '<span class="tag warn">缺少 ' + missing.length + " 个密钥</span>" : "",
        s.last_verified && st === "CLAIMED" ? '<span class="tag trust-builtin">已核验</span>' : "",
      ].join("");
      const msg = missing.length
        ? "缺少登录信息：" + missing.join(", ") + " —— 点右边「填入密钥」粘贴后即可领取"
        : (s.last_message || s.description || "还没运行过，点「领取」试一下");
      const actions = missing.length
        ? '<button class="btn btn-sm btn-primary" data-act="vault" data-id="' + esc(s.id) + '">填入密钥</button>'
        : [
            '<button class="btn btn-sm" data-act="status" data-id="' + esc(s.id) + '">查状态</button>',
            '<button class="btn btn-sm btn-primary" data-act="claim" data-id="' + esc(s.id) + '">领取</button>',
            s.runtime === "http" ? '<button class="btn btn-sm" data-act="heal" data-id="' + esc(s.id) + '">自愈</button>' : "",
          ].join("");
      return '<div class="service' + (s.enabled ? "" : " disabled") + '">' +
        '<div class="svc-avatar">' + esc((s.name || s.id || "?").slice(0, 1).toUpperCase()) + "</div>" +
        '<div class="svc-main">' +
          '<div class="svc-title-row"><span class="svc-name">' + esc(s.name) + "</span>" + tags + "</div>" +
          '<div class="svc-desc" title="' + esc(s.description) + '">' + esc(s.id) + " · " + esc(isBuiltinLocal ? "内置适配器" : s.runtime) + " · " + esc((s.hosts || []).join(", ") || "本机登录态") + "</div>" +
          '<div class="svc-msg" title="' + esc(msg) + '">' + esc(msg) + "</div>" +
        "</div>" +
        '<div class="svc-side">' +
          '<div class="svc-status-row">' + chip + real + est + "</div>" +
          '<div class="svc-actions">' + actions +
            '<label class="switch" title="是否参与一键领取"><input type="checkbox" data-act="toggle" data-id="' + esc(s.id) + '" ' + (s.enabled ? "checked" : "") + '/><span class="slider"></span></label>' +
          "</div>" +
          '<div class="muted">' + esc(s.last_run_at ? "上次 " + s.last_run_at.slice(5, 16) : "尚未运行") + "</div>" +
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
      else if (act === "vault") el.onclick = () => openVaultModal(id);
    });
  }

  // ---------------- 账本 ----------------
  function renderLedger() {
    const body = $("ledgerBody");
    const rows = state.ledger || [];
    $("ledgerCount").textContent = rows.length + " 条最近回执";
    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="6"><div class="empty">账本还是空的。领取一次后，这里会出现带哈希链的回执。</div></td></tr>';
      return;
    }
    body.innerHTML = rows.map((r) => {
      const real = r.amount_real ? '<span class="real">+' + esc(r.amount_real) + "</span>" : "—";
      const est = r.amount_estimated ? '<span class="est">' + esc(r.amount_estimated) + "</span>" : "—";
      return "<tr>" +
        '<td class="time">' + esc(String(r.ts || "").slice(5, 16)) + "</td>" +
        "<td>" + esc(r.service_name || r.service_id) + "</td>" +
        '<td><span class="chip ' + esc(r.status) + '">' + esc(STATUS_LABEL[r.status] || r.status) + "</span></td>" +
        '<td class="num">' + real + "</td>" +
        '<td class="num">' + est + "</td>" +
        '<td class="msg" title="' + esc(r.message) + '">' + esc(r.message) + "</td>" +
      "</tr>";
    }).join("");
  }

  // ---------------- 热力图 ----------------
  function renderHeatmap(cells) {
    const box = $("heatmap");
    box.innerHTML = cells.map((c) => {
      const lv = c.count >= 3 ? 3 : c.count >= 2 ? 2 : c.count >= 1 ? 1 : 0;
      return '<div class="heat-cell' + (lv ? " lv" + lv : "") + '" title="' + esc(c.date) + "：捕获 " + esc(c.count) + " 个服务" + (c.real ? "，真实 +" + esc(c.real) : "") + '"></div>';
    }).join("");
    const active = cells.filter((c) => c.count > 0).length;
    $("heatMeta").textContent = "活跃 " + active + " / " + cells.length + " 天";
  }

  // ---------------- 柱状图 ----------------
  function renderBars(daily) {
    const box = $("dailyBars");
    const max = Math.max(1, ...daily.map((d) => d.real || 0));
    box.innerHTML = daily.map((d, i) => {
      const h = d.real ? Math.max(5, Math.round((d.real / max) * 100)) : 0;
      const showLabel = i % 2 === 0 || i === daily.length - 1;
      const label = showLabel ? d.date.slice(5) : "";
      return '<div class="bar-col" title="' + esc(d.date) + "：真实 +" + esc(d.real || 0) + "，估算 " + esc(d.estimated || 0) + '">' +
        '<div class="bar-track"><div class="bar-fill" style="height:' + h + '%"></div></div>' +
        '<div class="bar-label">' + esc(label) + "</div>" +
      "</div>";
    }).join("");
  }

  // ---------------- 授权与审计 ----------------
  function renderConsents(list) {
    const box = $("consentList");
    $("consentCount").textContent = list.length + " 条授权";
    if (!list.length) {
      box.innerHTML = '<div class="empty">还没有授权记录。首次领取时会请求确认。</div>';
      return;
    }
    box.innerHTML = list.map((c) => {
      const sc = c.scopes || {};
      return '<div class="consent-row">' +
        "<div><b>" + esc(sc.name || c.capability_id) + "</b><small>" + esc((sc.hosts || []).join(", ")) + " · 授予于 " + esc(String(c.granted_at || "").slice(5, 16)) + "</small></div>" +
        '<button class="btn btn-sm btn-ghost btn-danger-ghost" data-revoke="' + esc(c.capability_id) + '">撤销</button>' +
      "</div>";
    }).join("");
    box.querySelectorAll("[data-revoke]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api("/api/consent/revoke", { id: btn.getAttribute("data-revoke") });
          toast("已撤销授权，下次领取会重新询问");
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
      const resCls = a.result === "denied" || a.result === "error" ? "denied" : "ok";
      return '<div class="audit-row">' +
        '<span class="a-time">' + esc(String(a.ts || "").slice(5, 16)) + "</span>" +
        '<span class="a-act">' + esc(a.action) + (a.target ? " · " + esc(a.target) : "") + "</span>" +
        '<span class="a-res ' + resCls + '">' + esc(a.result || "") + "</span>" +
      "</div>";
    }).join("");
  }

  // ---------------- 日志 ----------------
  function renderLogs(logs) {
    const box = $("logBox");
    if (state.logsClearedCount > logs.length) state.logsClearedCount = 0;
    const visible = logs.slice(state.logsClearedCount);
    if (!visible.length) {
      box.innerHTML = '<div class="muted">暂无运行日志</div>';
      return;
    }
    box.innerHTML = visible.map((l) => {
      const cls = l.level === "ok" ? "ok" : l.level === "error" ? "error" : l.level === "warn" ? "warn" : "";
      return '<div class="log-line ' + cls + '"><span class="l-ts">[' + esc(l.ts || "") + "]</span>" + esc(l.text || "") + "</div>";
    }).join("");
    box.scrollTop = box.scrollHeight;
  }

  // ---------------- 交互：领取 / 查询 / 自愈 ----------------
  function setBusy(busy) {
    state.busy = busy;
    const btn = $("btnClaimAll");
    if (btn) {
      btn.disabled = busy;
      btn.textContent = busy ? "执行中…" : "立即领取";
    }
  }

  function summarize(res) {
    const items = (res && res.results) || [];
    const ok = items.filter((i) => ["CLAIMED", "ALREADY", "READY", "DONE"].includes(i.status)).length;
    const fail = items.filter((i) => i.status === "FAILED").length;
    if (fail) return { ok: false, text: "完成 " + ok + " 个，失败 " + fail + " 个；可在账本与日志查看原因" };
    if (ok) return { ok: true, text: "完成 " + ok + " 个任务" };
    return { ok: true, text: res.message || "没有需要执行的任务" };
  }

  function handleResult(res) {
    if (!res) return;
    if (res.ok === false && res.message) { toast(res.message, true); return; }
    const s = summarize(res);
    toast(s.text, !s.ok);
  }

  function openFormModal(title, desc, bodyHtml, okText, onOk) {
    $("modalTitle").textContent = title;
    $("modalDesc").textContent = desc || "";
    $("modalBody").innerHTML = bodyHtml;
    $("modalOk").textContent = okText || "确认";
    state.modalOk = onOk;
    $("modal").classList.add("open");
    $("modal").setAttribute("aria-hidden", "false");
  }

  function openVaultModal(id) {
    const s = (state.data && state.data.services || []).find((x) => x.id === id);
    if (!s) return;
    const keys = (s.missing_secrets && s.missing_secrets.length) ? s.missing_secrets : (s.secrets || []);
    if (!keys.length) { toast("该能力不需要手动填写密钥"); return; }
    const html = keys.map((k) => (
      '<div class="field"><label>' + esc(k) + '</label>' +
      '<input class="input" type="password" data-vkey="' + esc(k) + '" placeholder="粘贴 Cookie / Token（只保存在本机保险箱）" autocomplete="off"/></div>'
    )).join("");
    openFormModal(
      s.name + " · 填入登录信息",
      "密钥只会写入本机加密保险箱，不会出现在日志、接口返回或 AI 上下文里。",
      html,
      "保存密钥",
      async () => {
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
      }
    );
  }

  function openConfirm(scopes, onOk) {
    $("modalTitle").textContent = "授权确认";
    $("modalDesc").textContent = "代理将按以下范围执行动作。确认后会记住授权（高风险能力每次都会询问），可随时在授权中心撤销。";
    $("modalBody").innerHTML = scopes.map((s) => (
      '<div class="scope">' +
        '<div class="scope-title">' + esc(s.name) + ' <span class="tag trust-' + esc(s.trust) + '">' + esc(TRUST_LABEL[s.trust] || s.trust) + '</span><span class="tag risk-' + esc(s.risk) + '">' + esc(RISK_LABEL[s.risk] || s.risk) + "</span></div>" +
        '<div class="scope-meta">' +
          "<div>访问域名：<code>" + esc((s.hosts || []).join(", ")) + "</code></div>" +
          "<div>使用密钥：<code>" + esc((s.secrets || []).join(", ") || "无") + "</code></div>" +
          "<div>副作用：<code>" + esc((s.side_effects || []).join(", ") || "只读") + "</code></div>" +
          "<div>请求：<code>" + esc((s.urls || []).map((u) => u.method + " " + u.url).join(" ; ")) + "</code></div>" +
        "</div>" +
      "</div>"
    )).join("");
    $("modalOk").textContent = "授权并继续";
    state.modalOk = onOk;
    $("modal").classList.add("open");
    $("modal").setAttribute("aria-hidden", "false");
  }

  function openHealModal(id, res, onApply) {
    $("modalTitle").textContent = "自愈候选修复";
    $("modalDesc").textContent = "已探测到可用新接口并通过 dry-run（" + ((res.dry_run && res.dry_run.message) || "ok") + "）。确认后才会写入能力配置。";
    const diffs = (res.diff || []).filter((d) => ["request.url", "status_request.url", "verify.request.url", "version"].some((k) => d.field === k || d.field.endsWith(k)));
    const shown = diffs.length ? diffs : (res.diff || []).slice(0, 6);
    $("modalBody").innerHTML = shown.map((d) => (
      '<div class="diff-row"><code>' + esc(d.field) + "</code>" +
      '<span class="diff-old">' + esc(String(d.old)) + "</span><span>→</span>" +
      '<span class="diff-new">' + esc(String(d.new)) + "</span></div>"
    )).join("") || '<div class="muted">无差异</div>';
    $("modalOk").textContent = "应用修复";
    state.modalOk = onApply;
    $("modal").classList.add("open");
    $("modal").setAttribute("aria-hidden", "false");
  }

  function closeModal() {
    $("modal").classList.remove("open");
    $("modal").setAttribute("aria-hidden", "true");
    state.modalOk = null;
  }

  async function claim(ids, confirm) {
    if (state.busy) return;
    setBusy(true);
    try {
      const res = await api("/api/claim", { ids: ids || null, confirm: !!confirm });
      if (res.needs_confirmation && res.needs_confirmation.length) {
        if (res.results && res.results.length) handleResult(res);
        openConfirm(res.needs_confirmation, async () => {
          closeModal();
          await claim(ids, true);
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
      openHealModal(id, res, async () => {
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
    showMsg("urlMsg", "正在读取该网站登录 Cookie 并分析签到接口（约 5～20 秒）…", "ok");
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
    $("btnLoginCapture").textContent = "弹登录小窗口检测";
    $("btnLoginCancel").style.display = "none";
  }

  function startLoginCapture() {
    const url = ($("urlInput").value || "").trim();
    if (!url) return showMsg("urlMsg", "先把网站地址粘贴到上面的框里。", "err");
    $("btnLoginCapture").disabled = true;
    $("btnLoginCapture").textContent = "小窗口运行中…";
    $("btnLoginCancel").style.display = "";
    showMsg("urlMsg", "登录小窗口已打开！请在里面登录后稍等，软件会自动检测…", "ok");
    api("/api/url/auto_login", { url, name: ($("urlName").value || "").trim() }).then((r) => {
      if (!r.ok) {
        showMsg("urlMsg", r.message || "启动失败", "err");
        resetLoginBtn();
        return;
      }
      loginTaskId = r.task_id;
      if (loginPollTimer) clearInterval(loginPollTimer);
      loginPollTimer = setInterval(async () => {
        try {
          const st = await api("/api/url/auto_status?task_id=" + encodeURIComponent(loginTaskId));
          const t = st.task || {};
          if (t.status === "running") {
            showMsg("urlMsg", t.message || "正在检测中…", "ok");
            return;
          }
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
        (o.sample ? '<pre>' + esc(o.sample) + '</pre>' : "") +
      '</label>'
    )).join("") +
    '<div class="form-row"><input class="input" id="urlSaveName" placeholder="平台显示名：' + esc(r.site_name) + '" /><button class="btn btn-primary" id="btnSaveUrl">添加这个平台</button></div>';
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
      showMsg("curlMsg", "已导入：" + r.recipe_id + "（密钥已入保险箱）。" + ((r.warnings || []).join("；") || ""), "ok");
      toast("已导入平台：" + r.recipe_id);
      await refresh();
    } catch (e) { showMsg("curlMsg", e.message, "err"); }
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
    $("setSchedNext").textContent = (d.schedule_next && d.schedule_next.next_text)
      ? "下次执行：" + d.schedule_next.next_text : "定时当前未开启";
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
      await api("/api/config", {
        schedule_enabled: $("setSchedEnabled").checked,
        schedule_times: ($("setSchedTimes").value || "").trim(),
        schedule_time: (($("setSchedTimes").value || "").split(",")[0] || "09:05").trim(),
        schedule_catchup: $("setCatchup").checked,
        notify_mode: $("setNotifyMode").value,
        notify_type: $("setNotifyType").value,
        allow_local_code: $("setAllowCode").checked,
      });
      const hook = ($("setWebhook").value || "").trim();
      if (hook) await api("/api/vault/set", { key: "notify.webhook", value: hook });
      await api("/api/autostart", { enabled: $("setAutostart").checked });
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
      showMsg("setExportMsg", "已生成：" + r.zip_path + "（" + r.recipe_count + " 个能力）。需要填写的 GitHub Secret：" + (names || "无"), "ok");
    } catch (e) { showMsg("setExportMsg", e.message, "err"); }
  }

  async function exportBundle() {
    try {
      const r = await api("/api/export", {});
      showMsg("setExportMsg", r.ok ? "已导出：" + r.path + "（" + r.count + " 个能力）" : (r.message || "导出失败"), r.ok ? "ok" : "err");
    } catch (e) { showMsg("setExportMsg", e.message, "err"); }
  }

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
  $("btnSettings").onclick = openSettings;
  $("settingsModalClose").onclick = closeSettings;
  $("settingsModalCancel").onclick = closeSettings;
  $("settingsModal").addEventListener("click", (e) => { if (e.target === $("settingsModal")) closeSettings(); });
  $("btnSaveSettings").onclick = saveSettings;
  $("btnCloudPrepare").onclick = cloudPrepare;
  $("btnExport").onclick = exportBundle;

  // ---------------- 事件绑定 ----------------
  $("btnClaimAll").onclick = () => claim(null);
  $("btnClearLogs").onclick = () => {
    const logs = (state.data && state.data.logs) || [];
    state.logsClearedCount = logs.length;
    renderLogs(logs);
  };
  $("btnTheme").onclick = () => {
    const cur = document.documentElement.getAttribute("data-theme");
    applyTheme(cur === "dark" ? "light" : "dark");
  };
  $("modalClose").onclick = closeModal;
  $("modalCancel").onclick = closeModal;
  $("modalOk").onclick = async () => {
    const fn = state.modalOk;
    if (typeof fn === "function") await fn();
  };
  $("modal").addEventListener("click", (e) => { if (e.target === $("modal")) closeModal(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeModal(); closeAddModal(); closeSettings(); }
  });

  // 初始化
  let savedTheme = "light";
  try { savedTheme = localStorage.getItem("sp-theme") || "light"; } catch (_) {}
  try {
    const urlTheme = new URLSearchParams(location.search).get("theme");
    if (urlTheme === "dark" || urlTheme === "light") savedTheme = urlTheme;
  } catch (_) {}
  applyTheme(savedTheme);
  try {
    const modalParam = new URLSearchParams(location.search).get("modal");
    if (modalParam === "add") openAddModal();
    else if (modalParam === "settings") openSettings();
  } catch (_) {}
  refresh();
  setInterval(() => { if (!document.hidden && !state.busy && !$("modal").classList.contains("open")) refresh(); }, 2500);
})();
