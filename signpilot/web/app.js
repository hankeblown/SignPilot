/* SignPilot 前端逻辑：原生桌面工具交互 + SSE 实时进度 + cURL 导入工坊 */
(function () {
  "use strict";
  const TOKEN = window.__SP_TOKEN__ || "";
  const $ = (id) => document.getElementById(id);

  const ST_LABEL = {
    CLAIMED: "已领取", ALREADY: "今日已领", READY: "待领取",
    DONE: "已完成", FAILED: "失败", UNAVAILABLE: "不可领",
    SKIPPED: "已跳过", RUNNING: "运行中",
  };

  let state = { recipes: [], config: {}, vault_status: {}, active: false, stats: {}, heatmap: [] };
  let lastPreview = null;
  let cdTimer = null;
  let cdShouldExit = false;
  let cfgTarget = null;
  let localLogs = [];

  async function api(path, body) {
    const opts = { method: body === undefined ? "GET" : "POST",
      headers: { "X-SignPilot-Token": TOKEN } };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(path, opts);
    const j = await r.json();
    if (!r.ok && j.ok !== false) throw new Error(j.message || ("HTTP " + r.status));
    return j;
  }

  function toast(msg, isErr) {
    const el = document.createElement("div");
    el.className = "toast";
    el.style.borderLeft = "3px solid " + (isErr ? "#dc2626" : "#16a34a");
    el.textContent = msg;
    $("toastWrap").appendChild(el);
    setTimeout(() => el.remove(), 3600);
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  // ---------------- 状态刷新与渲染 ----------------
  async function refresh() {
    try {
      const j = await api("/api/state");
      if (!j.ok) return;
      const wasActive = state.active;
      state = j;
      if (wasActive && !j.active) {
        // 批次刚结束，由 SSE batch_done 统一处理退出倒计时
      }
      applyTheme(j.config.theme || "light");
      renderStats();
      renderList();
      syncSettingsControls();
      $("runStateText").textContent = j.active ? "正在执行任务…" : "";
      $("btnClaimAll").disabled = j.active;
      $("btnQuery").disabled = j.active;
      // 合并服务端保留日志与前端增量（首次同步）
      if (!localLogs.length && j.logs) {
        localLogs = j.logs.slice();
        renderLogs();
      }
    } catch (e) {
      $("runStateText").textContent = "连接服务中断";
    }
  }

  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t === "dark" ? "dark" : "light");
  }

  function renderStats() {
    const s = state.stats || {};
    $("stToday").textContent = "+" + (s.today_amount || 0);
    $("stTodayCnt").textContent = "今日已达成 " + (s.today_count || 0) + " 个平台";
    $("stStreak").textContent = (s.streak_days || 0) + " 天";
    $("stActiveDays").textContent = s.active_days || 0;
    $("stTotal").textContent = (s.total_amount || 0).toLocaleString();
    $("stRate").textContent = s.success_rate != null ? s.success_rate : 100;
    const m = s.minutes_saved || 0;
    $("stSaved").textContent = m >= 60 ? (m / 60).toFixed(1) + "h" : m + "m";

    const hm = $("heatmap");
    hm.innerHTML = "";
    for (const d of state.heatmap || []) {
      const cell = document.createElement("div");
      const lv = d.count >= 3 ? 3 : d.count >= 2 ? 2 : d.count >= 1 ? 1 : 0;
      cell.className = "hm-cell" + (lv ? " lv" + lv : "");
      cell.title = d.date + "：达成 " + d.count + " 个平台";
      hm.appendChild(cell);
    }
  }

  function srcTag(r) {
    if (r.source === "builtin-local") return '<span class="tag local">本机免配置</span>';
    if (r.kind === "yaml") return '<span class="tag">YAML 配方</span>';
    return '<span class="tag">插件</span>';
  }

  function keyTag(r) {
    const vs = r.vault_schema || [];
    if (!vs.length) return "";
    const missing = vs.filter((s) => s.required !== false && !state.vault_status[s.key]);
    return missing.length
      ? `<span class="tag key-miss">缺密钥 ${missing.length} 项</span>`
      : '<span class="tag key-ok">密钥已备</span>';
  }

  function renderList() {
    const kw = ($("searchInput").value || "").trim().toLowerCase();
    const list = state.recipes.filter((r) =>
      !kw || r.name.toLowerCase().includes(kw) || r.recipe_id.toLowerCase().includes(kw) || (r.description || "").toLowerCase().includes(kw));
    $("taskCount").textContent = state.recipes.length;
    const enabledCnt = state.recipes.filter((r) => r.enabled).length;
    $("dockSummary").textContent = `启用 ${enabledCnt} / ${state.recipes.length} 个平台`;

    if (!list.length) {
      $("recipeList").innerHTML = '<div class="empty">没有匹配的平台。切到上方「cURL 导入工坊」粘贴一条 cURL 即可添加新平台。</div>';
      return;
    }
    $("recipeList").innerHTML = "";
    for (const r of list) {
      const el = document.createElement("div");
      el.className = "card";
      el.dataset.rid = r.recipe_id;
      const st = r.last_status || "";
      const stCls = st ? "st-" + st : "";
      const stTxt = st ? (ST_LABEL[st] || st) : "未运行";
      const color = r.color || "#4f7cff";
      const amt = r.last_amount != null && r.last_amount !== 0 && (st === "CLAIMED" || st === "ALREADY")
        ? `<span class="amt">+${esc(r.last_amount)}</span>` : "";
      el.innerHTML = `
        <div class="avatar" style="background:${esc(color)}">${esc((r.icon || r.name || "?").slice(0, 1).toUpperCase())}</div>
        <div class="card-info">
          <div class="card-title-row">
            <span class="card-name">${esc(r.name)}</span>
            ${srcTag(r)} ${keyTag(r)}
            ${r.category === "工具" ? '<span class="tag">扩展工具</span>' : ""}
          </div>
          <div class="card-msg" title="${esc(r.last_message || r.description)}">${esc(r.last_message || r.description || "点击右侧「运行」立即执行")}</div>
          <div class="card-sub">${r.last_run_at ? "上次：" + esc(r.last_run_at.slice(11)) + " · " : ""}${r.points_value ? "预计 +" + esc(r.points_value) + " 积分 · " : ""}ID: ${esc(r.recipe_id)}</div>
        </div>
        <span class="status-chip ${stCls}">${stTxt}</span>
        ${amt}
        <div class="card-actions">
          <button class="btn btn-sm act-status" ${state.active ? "disabled" : ""}>查询</button>
          <button class="btn btn-sm btn-primary act-run" ${state.active ? "disabled" : ""}>运行</button>
          <button class="btn btn-sm act-cfg">设置</button>
          <label class="switch" title="启用/禁用（参与一键领取）"><input type="checkbox" class="act-toggle" ${r.enabled ? "checked" : ""}/><span class="slider"></span></label>
        </div>`;
      el.querySelector(".act-status").onclick = () => runIds([r.recipe_id], "status");
      el.querySelector(".act-run").onclick = () => runIds([r.recipe_id], "claim");
      el.querySelector(".act-cfg").onclick = () => openCfg(r.recipe_id);
      el.querySelector(".act-toggle").onchange = async (ev) => {
        await api("/api/recipe/toggle", { id: r.recipe_id, enabled: ev.target.checked });
        r.enabled = ev.target.checked;
        renderList();
      };
      $("recipeList").appendChild(el);
    }
  }

  async function runIds(ids, mode, forceAutoExit) {
    if (state.active) return toast("已有任务运行中", true);
    clearInterval(cdTimer);
    cdTimer = null;
    cdShouldExit = true;
    $("cdBanner").style.display = "none";
    clearCardsStatus(ids, mode);
    // 只有整批「一键领取」才启用自动退出；单平台运行或状态查询绝不关闭窗口
    const autoExit = mode === "claim" && ids == null &&
      (forceAutoExit !== undefined ? forceAutoExit : !!$("autoExitChk").checked);
    const r = await api("/api/run", { ids, mode, auto_exit: autoExit });
    if (!r.ok) return toast(r.message || "启动失败", true);
    state.active = true;
    $("btnClaimAll").disabled = true;
    $("btnQuery").disabled = true;
    switchTab("tasks");
  }

  function clearCardsStatus(ids, mode) {
    const targets = ids || state.recipes.filter((r) => r.enabled).map((r) => r.recipe_id);
    for (const id of targets) {
      const c = document.querySelector(`.card[data-rid="${CSS.escape(id)}"]`);
      if (c) {
        c.classList.add("running");
        const chip = c.querySelector(".status-chip");
        if (chip) { chip.className = "status-chip st-READY"; chip.textContent = "执行中…"; }
      }
    }
  }

  // ---------------- SSE ----------------
  function connectSSE() {
    const es = new EventSource("/api/stream?token=" + encodeURIComponent(TOKEN));
    es.onmessage = (e) => {
      let ev;
      try { ev = JSON.parse(e.data); } catch (_) { return; }
      if (ev.type === "log" || ev.type === "batch_start" || ev.type === "batch_done") {
        if (ev.type === "log") localLogs.push(ev);
      }
      if (ev.type === "batch_done") {
        localLogs.push({ type: "log", level: "info", text: `—— 批次完成：成功 ${ev.summary.ok} / ${ev.summary.total}，失败 ${ev.summary.failed} ——`, ts: ev.ts });
        renderLogs();
        refresh().then(() => {
          document.querySelectorAll(".card.running").forEach((el) => el.classList.remove("running"));
        });
        if (ev.mode === "claim" && ev.auto_exit && cdShouldExit) {
          startCountdown();
        }
        return;
      }
      if (ev.type === "result") {
        const rid = ev.recipe_id;
        const c = document.querySelector(`.card[data-rid="${CSS.escape(rid)}"]`);
        if (c) {
          c.classList.remove("running");
          const chip = c.querySelector(".status-chip");
          const r = ev.result || {};
          if (chip) { chip.className = "status-chip st-" + r.status; chip.textContent = ST_LABEL[r.status] || r.status; }
          const msgEl = c.querySelector(".card-msg");
          if (msgEl && r.message) { msgEl.textContent = r.message; msgEl.title = r.message; }
          const amtEl = c.querySelector(".amt");
          if (!amtEl && r.amount && (r.status === "CLAIMED" || r.status === "ALREADY")) {
            const a = document.createElement("span");
            a.className = "amt"; a.textContent = "+" + r.amount;
            chip.after(a);
          } else if (amtEl && r.amount && (r.status === "CLAIMED" || r.status === "ALREADY")) {
            amtEl.textContent = "+" + r.amount;
          }
        }
        const rec = state.recipes.find((x) => x.recipe_id === rid);
        if (rec && ev.result) {
          rec.last_status = ev.result.status; rec.last_message = ev.result.message;
          rec.last_amount = ev.result.amount; rec.last_verified = ev.result.verified;
        }
      }
      if (ev.type === "log") renderLogs();
    };
    es.onerror = () => { /* 浏览器会自动重连 */ };
  }

  function renderLogs() {
    const box = $("logBox");
    if (!box) return;
    box.innerHTML = localLogs.slice(-250).map((l) => {
      const cls = l.level === "ok" ? "ok" : l.level === "error" ? "error" : l.level === "warn" ? "warn" : "";
      return `<div class="log-line ${cls}">[${esc(l.ts || "")}] ${esc(l.text || "")}</div>`;
    }).join("");
    box.scrollTop = box.scrollHeight;
  }

  function startCountdown() {
    clearInterval(cdTimer);
    const delay = (state.config.exit_delay_ms || 3000) / 1000;
    let remain = Math.ceil(delay);
    $("cdBanner").style.display = "flex";
    $("cdText").textContent = `领取完成！窗口将在 ${remain} 秒后自动退出（可点击右侧取消）`;
    cdTimer = setInterval(async () => {
      remain -= 1;
      if (remain <= 0) {
        clearInterval(cdTimer);
        $("cdText").textContent = "正在退出…";
        try { await api("/api/shutdown", {}); } catch (_) {}
        window.close();
      } else {
        $("cdText").textContent = `领取完成！窗口将在 ${remain} 秒后自动退出（可点击右侧取消）`;
      }
    }, 1000);
  }

  function cancelCountdown(notify = true) {
    cdShouldExit = false;
    clearInterval(cdTimer);
    cdTimer = null;
    $("cdBanner").style.display = "none";
    if (notify) toast("已取消自动退出，窗口保持打开");
  }

  // ---------------- 配置弹窗 ----------------
  async function openCfg(rid) {
    const r = state.recipes.find((x) => x.recipe_id === rid);
    if (!r) return;
    cfgTarget = r;
    $("cfgTitle").textContent = r.name + " · 参数与密钥";
    $("cfgDeleteBtn").style.display = (r.source === "custom") ? "" : "none";

    let html = "";
    const vs = r.vault_schema || [];
    if (vs.length) {
      html += '<div style="font-weight:600;font-size:12.5px;margin-bottom:8px;">敏感凭证（存入 Windows DPAPI 加密保险箱，不回显明文）</div>';
      for (const s of vs) {
        const ok = state.vault_status[s.key];
        html += `<div class="field"><label>${esc(s.label || s.key)} ${ok ? '<span class="tag key-ok">已配置</span>' : '<span class="tag key-miss">未配置</span>'}</label>
          <input type="password" data-vkey="${esc(s.key)}" placeholder="${ok ? "已保存，留空表示不修改" : "请输入 " + (s.label || s.key)}" autocomplete="off"/></div>`;
      }
    }
    const cs = r.config_schema || [];
    if (cs.length) {
      html += '<div style="font-weight:600;font-size:12.5px;margin:12px 0 8px;">非敏感运行参数</div>';
      const per = (state.config.recipe_config || {})[r.recipe_id] || {};
      for (const s of cs) {
        const val = per[s.key] !== undefined ? per[s.key] : (s.default || "");
        html += `<div class="field"><label>${esc(s.label || s.key)}</label><input type="${s.type === "number" ? "number" : "text"}" data-ckey="${esc(s.key)}" value="${esc(val)}"/></div>`;
      }
    }
    if (r.kind === "yaml") {
      try {
        const y = await api("/api/recipe/yaml?id=" + encodeURIComponent(rid));
        if (y.ok) {
          html += `<div style="font-weight:600;font-size:12.5px;margin:12px 0 6px;">YAML 源码（保存时自动扫描明文密钥泄露）</div>
            <textarea class="mono" id="cfgYamlEditor" rows="9" style="width:100%;border:1px solid var(--border);border-radius:7px;padding:10px;background:var(--surface-2);color:var(--text);">${esc(y.yaml)}</textarea>`;
        }
      } catch (_) {}
    }
    if (!html) html = '<div class="desc">该平台使用内置适配器，开箱即用，无需额外配置参数。</div>';
    html += `<div class="desc" style="margin-top:10px;">${esc(r.doc || "")}</div>`;
    $("cfgBody").innerHTML = html;
    $("cfgModal").classList.add("open");
  }

  $("cfgSaveBtn").onclick = async () => {
    if (!cfgTarget) return;
    try {
      const vinputs = $("cfgBody").querySelectorAll("[data-vkey]");
      for (const inp of vinputs) {
        if (inp.value.trim()) {
          const res = await api("/api/vault", { key: inp.dataset.vkey, value: inp.value.trim() });
          if (!res.ok) throw new Error(res.message || "密钥保存失败");
        }
      }
      const cinputs = $("cfgBody").querySelectorAll("[data-ckey]");
      if (cinputs.length) {
        const rc = Object.assign({}, state.config.recipe_config || {});
        const mine = Object.assign({}, rc[cfgTarget.recipe_id] || {});
        cinputs.forEach((inp) => { mine[inp.dataset.ckey] = inp.value; });
        rc[cfgTarget.recipe_id] = mine;
        await api("/api/config", { recipe_config: rc });
      }
      const editor = $("cfgYamlEditor");
      if (editor) {
        const res = await api("/api/recipe/save", { yaml: editor.value });
        if (!res.ok) return toast(res.message || "YAML 保存失败", true);
      }
      toast("配置已保存");
      $("cfgModal").classList.remove("open");
      await refresh();
    } catch (e) {
      toast("保存失败：" + e.message, true);
    }
  };
  $("cfgDeleteBtn").onclick = async () => {
    if (!cfgTarget) return;
    const res = await api("/api/recipe/delete", { id: cfgTarget.recipe_id });
    if (res.ok) { toast("已删除自定义配方"); $("cfgModal").classList.remove("open"); refresh(); }
    else toast("删除失败（仅自定义配方支持删除）", true);
  };

  // ---------------- cURL 工坊 ----------------
  async function previewCurl() {
    const curl = $("curlInput").value.trim();
    if (!curl) return toast("请先粘贴一条 cURL 命令", true);
    const r = await api("/api/import/curl", {
      curl, name: $("impName").value, recipe_id: $("impId").value,
      category: $("impCategory").value, points_value: $("impPoints").value,
      idempotency_hint: $("impHint").value || "已签到", save: false,
    });
    if (!r.ok) return toast(r.message || "解析失败", true);
    lastPreview = { curl, name: $("impName").value, recipe_id: $("impId").value,
      category: $("impCategory").value, points_value: $("impPoints").value,
      idempotency_hint: $("impHint").value || "已签到" };
    $("yamlPreview").textContent = r.yaml;
    $("secretPills").innerHTML = (r.secret_keys || []).map((k) => `<span class="pill">已抽离 ${esc(k)}</span>`).join("");
    $("previewSummary").textContent = `生成成功：${r.secret_keys.length} 项敏感凭证将被加密存入本机保险箱，YAML 中只保留 {{vault...}} 引用。`;
    const leaks = r.leaks || [];
    $("leakWarn").textContent = leaks.length ? "检测到泄露风险：" + leaks.join("; ") : "✓ 安全扫描通过，无密钥泄露";
    $("leakWarn").style.color = leaks.length ? "var(--red)" : "var(--green)";
    $("btnSaveImport").disabled = leaks.length > 0;
    $("btnCopyYaml").disabled = false;
  }

  $("btnPreviewImport").onclick = () => previewCurl().catch((e) => toast(e.message, true));
  $("btnSampleCurl").onclick = () => {
    $("curlInput").value = "curl 'https://api.example.com/v1/user/sign' \\\n  -H 'Cookie: session_id=demo123456789abcdef' \\\n  -H 'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.demo.token' \\\n  -H 'Content-Type: application/json' \\\n  --data-raw '{\"source\":\"web\"}'";
    $("impName").value = "示例社区签到";
  };
  $("btnCopyYaml").onclick = async () => {
    await navigator.clipboard.writeText($("yamlPreview").textContent).catch(() => {});
    toast("YAML 已复制，可直接分享或放进 my_recipes/");
  };
  $("btnSaveImport").onclick = async () => {
    if (!lastPreview) return;
    const body = Object.assign({}, lastPreview, { save: true });
    const r = await api("/api/import/curl", body);
    if (!r.ok) return toast(r.message || "保存失败", true);
    toast(`已添加平台「${r.recipe_id}」，密钥已存入加密保险箱`);
    await refresh();
    switchTab("tasks");
    setTimeout(() => {
      const c = document.querySelector(`.card[data-rid="${CSS.escape(r.recipe_id)}"]`);
      if (c) { c.classList.add("highlight"); c.scrollIntoView({ behavior: "smooth", block: "center" }); }
    }, 120);
  };
  $("btnAiBuild").onclick = async () => {
    const input = ($("curlInput").value || "") + "\n" + ($("aiPrompt").value || "");
    const cfg = state.config || {};
    try {
      const r = await api("/api/ai/build", { input, base_url: cfg.ai_base_url, model: cfg.ai_model });
      if (!r.ok) return toast(r.message || "生成失败", true);
      $("yamlPreview").textContent = r.yaml;
      lastPreview = null;
      $("btnSaveImport").disabled = true;
      toast("AI 已生成草稿（右侧可复制，确认后用 cURL 解析入库）");
    } catch (e) { toast(e.message, true); }
  };

  // ---------------- 推送与云端 ----------------
  function syncSettingsControls() {
    const c = state.config || {};
    if (document.activeElement !== $("notifyType")) $("notifyType").value = c.notify_type || "custom";
    if (document.activeElement !== $("notifyOnRun")) $("notifyOnRun").checked = !!c.notify_on_run;
    if (document.activeElement !== $("schedEnabled")) $("schedEnabled").checked = !!c.schedule_enabled;
    if (document.activeElement !== $("schedTime")) $("schedTime").value = c.schedule_time || "09:05";
    if (document.activeElement !== $("aiBaseUrl")) $("aiBaseUrl").value = c.ai_base_url || "";
    if (document.activeElement !== $("aiModel")) $("aiModel").value = c.ai_model || "";
    if ($("autoExitChk") && document.activeElement !== $("autoExitChk")) $("autoExitChk").checked = c.auto_exit !== false;
  }

  $("btnSaveNotify").onclick = async () => {
    const w = $("notifyWebhook").value.trim();
    const vaultKey = $("notifyType").value === "bark" ? "notify.bark" : "notify.webhook";
    if (w) {
      const vr = await api("/api/vault", { key: vaultKey, value: w });
      if (!vr.ok) return toast(vr.message, true);
    }
    await api("/api/config", { notify_type: $("notifyType").value, notify_on_run: $("notifyOnRun").checked });
    $("notifyWebhook").value = "";
    toast("推送配置已保存");
  };
  $("btnTestNotify").onclick = async () => {
    await $("btnSaveNotify").onclick();
    const r = await api("/api/notify/test", {});
    if (r.ok) toast("测试推送已发出，请查看手机/桌面通知");
    else toast("推送未成功：" + (r.message || JSON.stringify(r.detail || {})), true);
  };
  $("btnSaveSched").onclick = async () => {
    await api("/api/config", { schedule_enabled: $("schedEnabled").checked, schedule_time: $("schedTime").value || "09:05" });
    toast("定时设置已保存");
  };
  $("btnConvSecret").onclick = () => {
    const k = $("secretKeyInput").value.trim() || "demo.cookie";
    const u = k.replace(/[^A-Za-z0-9]/g, "_").toUpperCase();
    $("secretConvOut").textContent = "GitHub Secret 名称填： " + u + "   （或 SIGNPILOT_SECRET_" + u + "）";
  };
  $("btnSaveAiCfg").onclick = async () => {
    await api("/api/config", { ai_base_url: $("aiBaseUrl").value.trim(), ai_model: $("aiModel").value.trim() });
    toast("AI 配置已保存（API Key 请点平台设置中的密钥项或直接用 Vault key: ai.key）");
  };

  // ---------------- 通用交互 ----------------
  function switchTab(name) {
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === "panel-" + name));
  }
  document.querySelectorAll(".tab").forEach((t) => { t.onclick = () => switchTab(t.dataset.tab); });
  document.querySelectorAll("[data-close]").forEach((b) => { b.onclick = () => $(b.dataset.close).classList.remove("open"); });
  document.querySelectorAll(".overlay").forEach((o) => {
    o.addEventListener("click", (e) => { if (e.target === o) o.classList.remove("open"); });
  });

  $("searchInput").oninput = renderList;
  $("checkAll").onchange = async (ev) => {
    const on = ev.target.checked;
    const map = Object.assign({}, state.config.recipe_enabled || {});
    state.recipes.forEach((r) => { map[r.recipe_id] = on; });
    await api("/api/config", { recipe_enabled: map });
    refresh();
  };
  $("btnClaimAll").onclick = () => runIds(null, "claim");
  $("btnQuery").onclick = () => runIds(null, "status");
  $("cdCancel").onclick = () => cancelCountdown(true);
  $("btnTheme").onclick = async () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
    await api("/api/config", { theme: next });
  };
  $("btnExit").onclick = async () => {
    await api("/api/shutdown", {}).catch(() => {});
    window.close();
  };
  $("btnClearLogs").onclick = () => { localLogs = []; renderLogs(); };
  $("btnHistory").onclick = async () => {
    const r = await api("/api/history?limit=120");
    if (!r.ok) return;
    if (!r.rows.length) { $("histBody").innerHTML = '<div class="empty">暂无历史记录（纯查询模式不会写入历史账本）</div>'; }
    else {
      $("histBody").innerHTML = '<table style="width:100%;border-collapse:collapse;font-size:12px;">' +
        "<thead><tr style='text-align:left;color:var(--muted);border-bottom:1px solid var(--border);'><th style='padding:7px;'>时间</th><th>平台</th><th>状态</th><th>积分</th><th>说明</th></tr></thead><tbody>" +
        r.rows.map((x) => `<tr style="border-bottom:1px solid var(--border);"><td style="padding:7px;white-space:nowrap;">${esc(x.ts)}</td><td>${esc(x.name)}</td><td><span class="status-chip st-${esc(x.status)}" style="min-width:auto;padding:2px 7px;">${esc(ST_LABEL[x.status] || x.status)}</span></td><td>${x.amount ? "+" + x.amount : "-"}</td><td style="max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(x.message)}</td></tr>`).join("") +
        "</tbody></table>";
    }
    $("histModal").classList.add("open");
  };
  $("btnExportBundle").onclick = async () => {
    const r = await api("/api/export", {});
    toast(r.ok ? `已导出 ${r.count} 个非敏感配方到 ${r.path}` : "导出失败", !r.ok);
  };

  // 注入“领完退出”开关到 dock
  const autoLabel = document.createElement("label");
  autoLabel.className = "check-wrap";
  autoLabel.style.marginRight = "4px";
  autoLabel.innerHTML = '<input type="checkbox" id="autoExitChk" checked /> 领完退出';
  $("btnQuery").before(autoLabel);
  $("autoExitChk").onchange = () => api("/api/config", { auto_exit: $("autoExitChk").checked });

  $("verTag").textContent = "v" + (window.__SP_VERSION__ || "1.0.0");
  refresh();
  connectSSE();
  setInterval(refresh, 15000);
})();
