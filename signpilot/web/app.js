/* SignPilot 前端（简化版）：普通大众只会复制粘贴就能用；程序员需要的源码折叠在高级入口 */
(function () {
  "use strict";
  const TOKEN = window.__SP_TOKEN__ || "";
  const $ = (id) => document.getElementById(id);

  // 对外显示的状态文案（底层状态码不变）
  const ST_LABEL = {
    CLAIMED: "刚领到", ALREADY: "今天已领", READY: "还没领",
    DONE: "已完成", FAILED: "没成功", UNAVAILABLE: "暂不可领",
    SKIPPED: "已跳过", RUNNING: "执行中",
  };

  let state = { recipes: [], config: {}, vault_status: {}, active: false, stats: {}, heatmap: [] };
  let cdTimer = null;
  let cdShouldExit = true;
  let cfgTarget = null;
  let localLogs = [];
  let lastPreviewText = "";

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
    setTimeout(() => el.remove(), 3800);
  }

  function showInline(elId, text, kind) {
    const el = $(elId);
    if (!el) return;
    el.className = "inline-msg " + kind;
    el.textContent = text;
  }


  function showInPageBanner(title, body) {
    const wrap = $("toastWrap");
    const el = document.createElement("div");
    el.className = "toast";
    el.style.cssText = "border-left:4px solid #16a34a;max-width:420px;padding:14px 16px;font-size:13px;box-shadow:0 12px 32px rgba(0,0,0,.18);";
    el.innerHTML = `<div style="font-weight:700;margin-bottom:6px;color:var(--text);">${esc(title)}</div><div style="color:var(--text-2);line-height:1.6;">${esc(body)}</div><button class="btn btn-sm" style="margin-top:8px;">知道了</button>`;
    el.querySelector("button").onclick = () => el.remove();
    wrap.appendChild(el);
    setTimeout(() => el.remove(), 12000);
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  // ---------------- 状态与列表 ----------------
  async function refresh() {
    try {
      const j = await api("/api/state");
      if (!j.ok) return;
      state = j;
      applyTheme(j.config.theme || "light");
      $("newbieTip").style.display = j.config.hide_tip ? "none" : "flex";
      renderStats();
      renderList();
      syncSettingsControls();
      $("runStateText").textContent = j.active ? "正在自动领取…" : "";
      $("btnClaimAll").disabled = j.active;
      $("btnQuery").disabled = j.active;
      if (!localLogs.length && j.logs) {
        localLogs = j.logs.slice();
        renderLogs();
      }
    } catch (e) {
      $("runStateText").textContent = "后台连接断开";
    }
  }

  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t === "dark" ? "dark" : "light");
  }

  function renderStats() {
    const s = state.stats || {};
    $("stToday").textContent = "+" + (s.today_amount || 0);
    $("stTodayCnt").textContent = "今天已有 " + (s.today_count || 0) + " 个平台搞定";
    $("stStreak").textContent = (s.streak_days || 0) + " 天";
    $("stActiveDays").textContent = s.active_days || 0;
    $("stTotal").textContent = (s.total_amount || 0).toLocaleString();
    const m = s.minutes_saved || 0;
    $("stSaved").textContent = m >= 60 ? (m / 60).toFixed(1) + " 小时" : m + " 分钟";

    const hm = $("heatmap");
    hm.innerHTML = "";
    for (const d of state.heatmap || []) {
      const cell = document.createElement("div");
      const lv = d.count >= 3 ? 3 : d.count >= 2 ? 2 : d.count >= 1 ? 1 : 0;
      cell.className = "hm-cell" + (lv ? " lv" + lv : "");
      cell.title = d.date + "：这天领好了 " + d.count + " 个平台";
      hm.appendChild(cell);
    }
  }

  function missingSecrets(r) {
    return (r.vault_schema || []).filter((s) => s.required !== false && !state.vault_status[s.key]);
  }

  function renderList() {
    const kw = ($("searchInput").value || "").trim().toLowerCase();
    const list = state.recipes.filter((r) =>
      !kw || r.name.toLowerCase().includes(kw) || r.recipe_id.toLowerCase().includes(kw) || (r.description || "").toLowerCase().includes(kw));
    $("taskCount").textContent = state.recipes.length;
    const enabledCnt = state.recipes.filter((r) => r.enabled).length;
    $("dockSummary").textContent = `一键领取会跑 ${enabledCnt} 个平台`;

    if (!list.length) {
      $("recipeList").innerHTML = '<div class="empty">这里还没有平台。点最上面的「添加新平台」，粘贴一条复制内容就能加。</div>';
      return;
    }
    $("recipeList").innerHTML = "";
    for (const r of list) {
      const miss = missingSecrets(r);
      const el = document.createElement("div");
      el.className = "card" + (miss.length ? " card-missing" : "");
      el.dataset.rid = r.recipe_id;
      const st = r.last_status || "";
      const stCls = st ? "st-" + st : "";
      const stTxt = st ? (ST_LABEL[st] || st) : (miss.length ? "待填密码" : "还没跑");
      const color = r.color || "#4f7cff";

      let tags = "";
      if (r.source === "builtin-local") tags += '<span class="tag key-ok">免设置</span>';
      else if (miss.length) tags += `<span class="tag key-miss">还差 ${miss.length} 个登录信息没填</span>`;
      else if ((r.vault_schema || []).length) tags += '<span class="tag key-ok">密码已存好</span>';
      if (r.category === "工具") tags += '<span class="tag">小工具</span>';

      const amt = r.last_amount != null && r.last_amount !== 0 && (st === "CLAIMED" || st === "ALREADY")
        ? `<span class="amt">+${esc(r.last_amount)}</span>` : "";

      let actionBtns = "";
      if (miss.length) {
        // 普通用户一眼知道该干嘛：先填密码，再领取
        actionBtns = `<button class="btn btn-sm btn-warn act-fill-key">去填登录信息</button>`;
      } else {
        actionBtns = `<button class="btn btn-sm act-status" ${state.active ? "disabled" : ""}>查状态</button>
          <button class="btn btn-sm btn-primary act-run" ${state.active ? "disabled" : ""}>${r.category === "工具" ? "执行" : "领取"}</button>
          <button class="btn btn-sm act-cfg">设置</button>`;
      }

      el.innerHTML = `
        <div class="avatar" style="background:${esc(color)}">${esc((r.icon || r.name || "?").slice(0, 1).toUpperCase())}</div>
        <div class="card-info">
          <div class="card-title-row"><span class="card-name">${esc(r.name)}</span>${tags}</div>
          <div class="card-msg" title="${esc(r.last_message || r.description)}">${esc(miss.length ? "点右边的橙色按钮，把登录信息（Cookie 或密钥）粘贴进去就能领了" : (r.last_message || r.description || "还没运行过，点「领取」试一下"))}</div>
          <div class="card-sub">${r.last_run_at ? "上次：" + esc(r.last_run_at.slice(5, 16)) + " · " : ""}${r.points_value ? "每次约 +" + esc(r.points_value) + " 积分" : (r.source === "builtin-local" ? "自动读取本机登录状态，无需填 Cookie" : "")}</div>
        </div>
        <span class="status-chip ${stCls}">${stTxt}</span>
        ${amt}
        <div class="card-actions">
          ${actionBtns}
          <label class="switch" title="开着才会加入「一键领取」"><input type="checkbox" class="act-toggle" ${r.enabled ? "checked" : ""}/><span class="slider"></span></label>
        </div>`;

      const runBtn = el.querySelector(".act-run");
      if (runBtn) runBtn.onclick = () => runIds([r.recipe_id], "claim");
      const stBtn = el.querySelector(".act-status");
      if (stBtn) stBtn.onclick = () => runIds([r.recipe_id], "status");
      const fillBtn = el.querySelector(".act-fill-key");
      if (fillBtn) fillBtn.onclick = () => openCfg(r.recipe_id, true);
      const cfgBtn = el.querySelector(".act-cfg");
      if (cfgBtn) cfgBtn.onclick = () => openCfg(r.recipe_id, false);

      el.querySelector(".act-toggle").onchange = async (ev) => {
        await api("/api/recipe/toggle", { id: r.recipe_id, enabled: ev.target.checked });
        r.enabled = ev.target.checked;
        renderList();
      };
      $("recipeList").appendChild(el);
    }
  }

  async function runIds(ids, mode, forceAutoExit) {
    if (state.active) return toast("正在跑，等这一轮结束再点", true);
    clearInterval(cdTimer);
    cdTimer = null;
    cdShouldExit = true;
    $("cdBanner").style.display = "none";
    clearCardsStatus(ids, mode);
    // 只有整批一键领取才允许自动退出；单独领取或查状态不退出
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
    const targets = ids || state.recipes.filter((r) => r.enabled && !missingSecrets(r).length).map((r) => r.recipe_id);
    for (const id of targets) {
      const c = document.querySelector(`.card[data-rid="${CSS.escape(id)}"]`);
      if (c) {
        c.classList.add("running");
        const chip = c.querySelector(".status-chip");
        if (chip) { chip.className = "status-chip st-READY"; chip.textContent = "正在跑…"; }
      }
    }
  }

  // ---------------- SSE 实时消息 ----------------
  function connectSSE() {
    const es = new EventSource("/api/stream?token=" + encodeURIComponent(TOKEN));
    es.onmessage = (e) => {
      let ev;
      try { ev = JSON.parse(e.data); } catch (_) { return; }
      if (ev.type === "log") {
        localLogs.push(ev);
        renderLogs();
        return;
      }
      if (ev.type === "batch_done") {
        localLogs.push({ type: "log", level: "info", text: `—— 这一轮结束：搞定 ${ev.summary.ok} 个，没成功 ${ev.summary.failed} 个 ——`, ts: ev.ts });
        renderLogs();
        refresh().then(() => document.querySelectorAll(".card.running").forEach((el) => el.classList.remove("running")));
        if (ev.mode === "claim" && ev.auto_exit && cdShouldExit) startCountdown();
        return;
      }
      if (ev.type === "result") {
        const rid = ev.recipe_id;
        const r = ev.result || {};
        const rec = state.recipes.find((x) => x.recipe_id === rid);
        if (rec) {
          rec.last_status = r.status; rec.last_message = r.message;
          rec.last_amount = r.amount; rec.last_verified = r.verified;
        }
        const c = document.querySelector(`.card[data-rid="${CSS.escape(rid)}"]`);
        if (c) {
          c.classList.remove("running");
          const chip = c.querySelector(".status-chip");
          if (chip) { chip.className = "status-chip st-" + r.status; chip.textContent = ST_LABEL[r.status] || r.status; }
          const msgEl = c.querySelector(".card-msg");
          if (msgEl && r.message) { msgEl.textContent = r.message; msgEl.title = r.message; }
          let amtEl = c.querySelector(".amt");
          if (r.amount && (r.status === "CLAIMED" || r.status === "ALREADY")) {
            if (!amtEl) {
              amtEl = document.createElement("span");
              amtEl.className = "amt";
              chip.after(amtEl);
            }
            amtEl.textContent = "+" + r.amount;
          }
        }
      }
    };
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
    let remain = Math.max(1, Math.ceil((state.config.exit_delay_ms || 3000) / 1000));
    $("cdBanner").style.display = "flex";
    $("cdText").textContent = `领完了！${remain} 秒后自动退出（点右边按钮可以不退）`;
    cdTimer = setInterval(async () => {
      remain -= 1;
      if (remain <= 0) {
        clearInterval(cdTimer);
        $("cdText").textContent = "正在退出…";
        try { await api("/api/shutdown", {}); } catch (_) {}
        window.close();
      } else {
        $("cdText").textContent = `领完了！${remain} 秒后自动退出（点右边按钮可以不退）`;
      }
    }, 1000);
  }

  function cancelCountdown(notify = true) {
    cdShouldExit = false;
    clearInterval(cdTimer);
    cdTimer = null;
    $("cdBanner").style.display = "none";
    if (notify) toast("好的，窗口留着不退出");
  }

  // ---------------- 平台设置（密码优先，YAML 源码折叠给程序员） ----------------
  async function openCfg(rid, focusKey) {
    const r = state.recipes.find((x) => x.recipe_id === rid);
    if (!r) return;
    cfgTarget = r;
    $("cfgTitle").textContent = r.name + " · 设置";
    $("cfgDeleteBtn").style.display = (r.source === "custom") ? "" : "none";

    let html = "";
    const vs = r.vault_schema || [];
    if (vs.length) {
      html += `<div style="font-weight:500;font-size:13px;margin-bottom:6px;">填入登录信息（Cookie / 密钥）</div>
        <div class="desc" style="margin-bottom:8px;">只存在这台电脑，用 Windows 系统级加密保护，不会上传。</div>
        <details class="fold" style="margin:0 0 12px 0;background:var(--accent-soft);border-color:transparent;"><summary style="color:var(--accent);">不会找 Cookie？点这里看 15 秒图解</summary>
          <div class="fold-body help-list" style="background:var(--surface);">
            <p>1. 在 Edge / Chrome 里<b>先登录好那个网站</b>，按 <kbd>F12</kbd>，点最上面的「网络 / Network」。</p>
            <p>2. 刷新一下网页（按 <kbd>F5</kbd>），点下面列表里随便一条记录。</p>
            <p>3. 右边找到「标头 / Headers」→「请求标头 / Request Headers」→ 找到 <code>Cookie:</code> 开头的那一行，把它<b>冒号后面那一整串</b>复制粘贴到下面。</p>
          </div>
        </details>`;
      for (const s of vs) {
        const ok = state.vault_status[s.key];
        html += `<div class="field"><label>${esc(s.label || s.key)} ${ok ? '<span class="tag key-ok">已填好</span>' : '<span class="tag key-miss">还没填</span>'}</label>
          <input type="password" data-vkey="${esc(s.key)}" placeholder="${ok ? "已经存好了，想换就粘贴新的进来" : "把复制的 Cookie 粘贴到这里"}" autocomplete="off"/></div>`;
      }
    }
    const cs = r.config_schema || [];
    if (cs.length) {
      html += '<div style="font-weight:500;font-size:13px;margin:12px 0 8px;">其他选项（一般保持默认就行）</div>';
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
          html += `<details class="fold"><summary>程序员专用：查看 / 修改 YAML 源码</summary><div class="fold-body">
            <textarea class="mono" id="cfgYamlEditor" rows="10" style="width:100%;border:1px solid var(--border);border-radius:7px;padding:10px;background:var(--surface-2);color:var(--text);">${esc(y.yaml)}</textarea>
            <div class="desc" style="margin:6px 0 0;">保存时会自动检查有没有把 Cookie 写死在代码里。</div></div></details>`;
        }
      } catch (_) {}
    }
    if (!html) html = '<div class="desc">这个平台是内置免设置的，直接点「领取」就行，不用填任何东西。</div>';
    $("cfgBody").innerHTML = html;
    $("cfgModal").classList.add("open");
    if (focusKey) {
      setTimeout(() => {
        const inp = $("cfgBody").querySelector("[data-vkey]");
        if (inp) inp.focus();
      }, 120);
    }
  }

  $("cfgSaveBtn").onclick = async () => {
    if (!cfgTarget) return;
    try {
      let changedSecret = false;
      for (const inp of $("cfgBody").querySelectorAll("[data-vkey]")) {
        if (inp.value.trim()) {
          const res = await api("/api/vault", { key: inp.dataset.vkey, value: inp.value.trim() });
          if (!res.ok) throw new Error(res.message || "保存密码失败");
          changedSecret = true;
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
        if (!res.ok) return toast(res.message || "代码格式有误，没保存", true);
      }
      $("cfgModal").classList.remove("open");
      await refresh();
      toast(changedSecret ? "保存好了，现在可以点「领取」了" : "已保存");
      if (changedSecret && cfgTarget.source !== "builtin-local") {
        // 填完密钥直接问一句要不要现在领？不弹窗打断，直接高亮新出现的领取按钮
        const c = document.querySelector(`.card[data-rid="${CSS.escape(cfgTarget.recipe_id)}"]`);
        if (c) { c.classList.add("highlight"); c.scrollIntoView({ behavior: "smooth", block: "center" }); }
      }
    } catch (e) {
      toast("保存没成功：" + e.message, true);
    }
  };
  $("cfgDeleteBtn").onclick = async () => {
    if (!cfgTarget) return;
    const res = await api("/api/recipe/delete", { id: cfgTarget.recipe_id });
    if (res.ok) { toast("已删除"); $("cfgModal").classList.remove("open"); refresh(); }
    else toast("内置模板不能删除，可以把右侧开关关掉", true);
  };

  // ---------------- 添加新平台：粘贴即添加（一步完成） ----------------
  function importParams(curl) {
    return {
      curl,
      name: $("impName").value.trim(),
      recipe_id: $("impId").value.trim(),
      category: $("impCategory").value,
      points_value: $("impPoints").value.trim(),
      idempotency_hint: $("impHint").value || "已签到",
    };
  }

  function friendlyImportError(msg) {
    if (!msg) return "没添加成功，请换一条完整的 cURL 再试。";
    if (msg.indexOf("URL") >= 0 || msg.indexOf("curl") >= 0) {
      return "没认出这是网络请求命令。请在浏览器「网络 / Network」里右键那条请求，选「复制 → 以 cURL 格式复制」，不要只复制网址。";
    }
    return msg;
  }

  async function doAddCurl(curlText) {
    if (!curlText || !curlText.trim()) {
      showInline("importMsg", "框里还是空的。按 Ctrl+V 粘贴后，点「添加框里的内容」。", "err");
      return false;
    }
    showInline("importMsg", "正在识别并加密保存你的登录信息…", "ok");
    const r = await api("/api/import/curl", Object.assign(importParams(curlText), { save: true }));
    if (!r.ok) {
      showInline("importMsg", friendlyImportError(r.message), "err");
      return false;
    }
    const secretsNote = (r.secret_keys && r.secret_keys.length)
      ? `登录 Cookie/密码已加密存进保险箱（${r.secret_keys.length} 项），不用再手动填了。`
      : "这条请求不需要额外 Cookie，已直接添加。";
    showInline("importMsg", `✅ 添加成功（编号 ${r.recipe_id}）！${secretsNote}`, "ok");
    toast("已添加新平台");
    await refresh();
    setTimeout(() => {
      switchTab("tasks");
      const c = document.querySelector(`.card[data-rid="${CSS.escape(r.recipe_id)}"]`);
      if (c) { c.classList.add("highlight"); c.scrollIntoView({ behavior: "smooth", block: "center" }); }
    }, 900);
    return true;
  }

  // 主按钮：直接读系统剪贴板并一步添加
  $("btnQuickAdd").onclick = async () => {
    let clip = "";
    try { clip = await navigator.clipboard.readText(); } catch (_) {}
    if (clip && clip.trim()) {
      $("curlInput").value = clip;
      await doAddCurl(clip);
    } else if ($("curlInput").value.trim()) {
      // 剪贴板读不到（权限被拒或为空）但框里有，就用框里的，少让用户多点一次
      await doAddCurl($("curlInput").value);
    } else {
      showInline("importMsg", "浏览器没允许软件直接读剪贴板（或剪贴板是空的）。请点一下上面的大框，按键盘 Ctrl+V 粘贴，然后点「添加框里的内容」。", "err");
    }
  };
  $("btnAddFromBox").onclick = () => doAddCurl($("curlInput").value);

  // 程序员预览（不动后端保存逻辑，只显示代码）
  $("btnPreviewCode").onclick = async () => {
    const txt = $("curlInput").value.trim();
    if (!txt) {
      showInline("importMsg", "先粘贴一条内容再预览。", "err");
      return;
    }
    const r = await api("/api/import/curl", Object.assign(importParams(txt), { save: false }));
    if (!r.ok) { showInline("importMsg", friendlyImportError(r.message), "err"); return; }
    lastPreviewText = r.yaml;
    $("codePreviewCard").style.display = "";
    document.querySelector(".studio-layout").classList.add("two-col");
    $("yamlPreview").textContent = r.yaml;
    $("secretPills").innerHTML = (r.secret_keys || []).map((k) => `<span class="pill">已抽走密码：${esc(k)}</span>`).join("");
    $("previewSummary").textContent = `下面这段代码里没有任何明文密码（已抽走 ${(r.secret_keys || []).length} 项），可以直接发给别人或放进 my_recipes 文件夹。`;
    const leaks = r.leaks || [];
    $("leakWarn").textContent = leaks.length ? ("⚠ " + leaks.join("; ")) : "✓ 检查通过：不含明文密码";
    $("leakWarn").style.color = leaks.length ? "var(--red)" : "var(--green)";
    showInline("importMsg", "预览不会保存，确认没问题就点「添加框里的内容」一键保存。", "ok");
  };

  $("btnCopyYaml").onclick = async () => {
    try { await navigator.clipboard.writeText(lastPreviewText || $("yamlPreview").textContent); } catch (_) {}
    toast("代码已复制");
  };

  $("btnSampleCurl").onclick = () => {
    $("curlInput").value = "curl 'https://api.example.com/v1/user/sign' -H 'Cookie: session_id=demo123456789abcdef' -H 'Content-Type: application/json' --data-raw '{\"source\":\"web\"}'";
    $("impName").value = "示例论坛";
    toast("已填了一条假示例，你可以点「添加框里的内容」试试效果（它的网址是假的，运行会失败属正常）");
  };

  $("btnAiBuild").onclick = async () => {
    const input = ($("curlInput").value || "") + "\n" + ($("aiPrompt").value || "");
    const cfg = state.config || {};
    try {
      const r = await api("/api/ai/build", { input, base_url: cfg.ai_base_url, model: cfg.ai_model });
      if (!r.ok) return toast(r.message || "AI 生成失败", true);
      lastPreviewText = r.yaml;
      $("codePreviewCard").style.display = "";
      document.querySelector(".studio-layout").classList.add("two-col");
      $("yamlPreview").textContent = r.yaml;
      toast("AI 草稿已生成（可复制后手工整理成 YAML 放入 custom_recipes）");
    } catch (e) { toast(e.message, true); }
  };

  // ---------------- 通知和定时 ----------------
  function syncSettingsControls() {
    const c = state.config || {};
    if (document.activeElement !== $("notifyMode")) $("notifyMode").value = c.notify_mode || "always";
    if (document.activeElement !== $("notifyType")) $("notifyType").value = c.notify_type || "custom";
    if (document.activeElement !== $("desktopToast")) $("desktopToast").checked = c.desktop_toast !== false;
    if (document.activeElement !== $("webhookEnabled")) $("webhookEnabled").checked = c.webhook_enabled !== false;
    if (document.activeElement !== $("schedEnabled")) $("schedEnabled").checked = !!c.schedule_enabled;
    if (document.activeElement !== $("schedTime")) $("schedTime").value = c.schedule_time || "09:05";
    if (document.activeElement !== $("schedTimes")) $("schedTimes").value = c.schedule_times || "";
    if (document.activeElement !== $("schedCatchup")) $("schedCatchup").checked = c.schedule_catchup !== false;
    if (document.activeElement !== $("autostartChk")) $("autostartChk").checked = !!state.autostart;
    if (document.activeElement !== $("aiBaseUrl")) $("aiBaseUrl").value = c.ai_base_url || "";
    if (document.activeElement !== $("aiModel")) $("aiModel").value = c.ai_model || "";
    if ($("autoExitChk") && document.activeElement !== $("autoExitChk")) $("autoExitChk").checked = c.auto_exit !== false;
    $("nextRunText").textContent = (state.schedule_next && state.schedule_next.text !== "定时未开启")
      ? ("下次执行：" + state.schedule_next.next_text) : "定时未开启（开启后在这里看下次几点跑）";
  }

  async function saveNotifyCore() {
    const w = $("notifyWebhook").value.trim();
    if (w) {
      const vr = await api("/api/vault", { key: "notify.webhook", value: w });
      if (!vr.ok) throw new Error(vr.message || "地址保存失败");
    }
    const nt = $("notifyType").value;
    const desktopOn = $("desktopToast").checked || nt === "desktop";
    await api("/api/config", {
      notify_type: nt, notify_mode: $("notifyMode").value,
      desktop_toast: desktopOn, webhook_enabled: $("webhookEnabled").checked && nt !== "desktop",
    });
    $("notifyWebhook").value = "";
  }

  $("btnSaveNotify").onclick = async () => {
    try { await saveNotifyCore(); showInline("notifyMsg", "✅ 通知设置已保存，下一次定时跑就会按这个规则来。", "ok"); }
    catch (e) { showInline("notifyMsg", e.message, "err"); }
  };
  $("btnSaveTestNotify").onclick = async () => {
    try {
      const savedMode = $("notifyMode").value;
      await saveNotifyCore();
      showInline("notifyMsg", "正在发测试消息（测试不受通知策略限制，一定会发）…", "ok");
      const r = await api("/api/notify/test", {});
      if (r.ok) {
        showInline("notifyMsg", "✅ 桌面提醒窗口已直接弹出（请看屏幕右下角）" + ($("webhookEnabled").checked ? "；手机推送也已尝试发送。" : "。") + "如果没看见，可能是被全屏游戏遮挡，下面也同步显示了这条消息内容：", "ok");
        showInPageBanner("SignPilot 通知测试成功", "这是一条测试提醒：你的桌面右下角置顶提醒窗口已触发。以后每天定时领完积分，就会按你选的规则这样弹出来提醒你。");
      } else {
        showInline("notifyMsg", "没发出去：" + (r.message || "请检查推送地址"), "err");
      }
    } catch (e) { showInline("notifyMsg", e.message, "err"); }
  };

  $("btnSaveSchedAll").onclick = async () => {
    try {
      await api("/api/config", {
        schedule_enabled: $("schedEnabled").checked,
        schedule_times: $("schedTimes").value.trim(),
        schedule_time: ($("schedTimes").value.split(",")[0] || $("schedTime").value || "09:05").trim(),
        schedule_catchup: $("schedCatchup").checked,
      });
      await api("/api/autostart", { enabled: $("autostartChk").checked });
      await refresh();
      showInline("schedMsg", $("schedEnabled").checked
        ? "✅ 定时已保存。就算你关掉这个窗口，软件也会在右下角托盘继续准时跑；彻底退出请点右上角「退出」。"
        : "✅ 设置已保存（当前定时处于关闭状态，开机自启开关也已同步）。", "ok");
    } catch (e) { showInline("schedMsg", "保存失败：" + e.message, "err"); }
  };

  $("btnRunScheduleNow").onclick = async () => {
    // 后台静默跑全部已启用平台（不受窗口自动退出影响，按通知策略推送）
    showInline("schedMsg", "正在后台按定时规则跑一遍全部启用平台，跑完看右上角通知和「领积分」页结果…", "ok");
    runIds(null, "claim", false);
  };

  $("btnSaveAiCfg").onclick = async () => {
    await api("/api/config", { ai_base_url: $("aiBaseUrl").value.trim(), ai_model: $("aiModel").value.trim() });
    toast("AI 接口地址和模型已保存");
  };

  // 一键准备云端材料包
  $("btnCloudPrepare").onclick = async () => {
    try {
      const r = await api("/api/cloud/prepare", {});
      if (!r.ok) return showInline("cloudZipMsg", r.message || "生成失败", "err");
      $("cloudResult").style.display = "";
      showInline("cloudZipMsg", `✅ 已生成材料包放到桌面：${r.zip_path}（里面打包好了 ${r.recipe_count} 个平台的代码和操作步骤）`, "ok");
      const box = $("cloudSecretList");
      box.innerHTML = "";
      for (const s of r.secrets) {
        const row = document.createElement("div");
        row.className = "secret-row";
        const isNotify = s.key === "notify.webhook";
        const tip = isNotify ? "（可选，不配就不推送到手机）" : (s.configured ? "本机已填过，把同一个 Cookie 填到 GitHub" : "本机还没填，请去网站复制 Cookie 填上");
        row.innerHTML = `<button class="s-name" title="点一下复制这个名字">${esc(s.github_name)}</button>
          <span class="s-desc">${esc(s.recipe_name)} · ${esc(s.label)}</span><span class="s-st">${esc(tip)}</span>`;
        row.querySelector(".s-name").onclick = async () => {
          try { await navigator.clipboard.writeText(s.github_name); toast("已复制代号 " + s.github_name); } catch (_) { toast(s.github_name); }
        };
        box.appendChild(row);
      }
    } catch (e) { showInline("cloudZipMsg", e.message, "err"); }
  };

  $("btnCopyRepoUrl").onclick = async () => {
    try { await navigator.clipboard.writeText($("repoUrlInput").value.trim()); toast("仓库地址已复制"); } catch (_) {}
  };

  // ---------------- 通用 ----------------
  function switchTab(name) {
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === "panel-" + name));
  }
  document.querySelectorAll(".tab").forEach((t) => { t.onclick = () => switchTab(t.dataset.tab); });
  document.querySelectorAll("[data-close]").forEach((b) => { b.onclick = () => $(b.dataset.close).classList.remove("open"); });
  document.querySelectorAll(".overlay").forEach((o) => {
    o.addEventListener("click", (e) => { if (e.target === o) o.classList.remove("open"); });
  });

  $("tipClose").onclick = async () => {
    $("newbieTip").style.display = "none";
    await api("/api/config", { hide_tip: true });
  };
  $("searchInput").oninput = renderList;
  $("checkAll").onchange = async (ev) => {
    const map = Object.assign({}, state.config.recipe_enabled || {});
    state.recipes.forEach((r) => { map[r.recipe_id] = ev.target.checked; });
    await api("/api/config", { recipe_enabled: map });
    refresh();
  };
  $("btnClaimAll").onclick = () => runIds(null, "claim");
  $("btnQuery").onclick = () => runIds(null, "status");
  $("cdCancel").onclick = () => cancelCountdown(true);
  $("autoExitChk").onchange = () => api("/api/config", { auto_exit: $("autoExitChk").checked });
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
    if (!r.rows.length) { $("histBody").innerHTML = '<div class="empty">还没有跑过领取。点「查状态」不算领取，所以这里也不会记。</div>'; }
    else {
      $("histBody").innerHTML = '<table style="width:100%;border-collapse:collapse;font-size:12px;">' +
        "<thead><tr style='text-align:left;color:var(--muted);border-bottom:1px solid var(--border);'><th style='padding:7px;'>时间</th><th>平台</th><th>结果</th><th>积分</th><th>说明</th></tr></thead><tbody>" +
        r.rows.map((x) => `<tr style="border-bottom:1px solid var(--border);"><td style="padding:7px;white-space:nowrap;">${esc(x.ts)}</td><td>${esc(x.name)}</td><td><span class="status-chip st-${esc(x.status)}" style="min-width:auto;padding:2px 7px;">${esc(ST_LABEL[x.status] || x.status)}</span></td><td>${x.amount ? "+" + x.amount : "-"}</td><td style="max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(x.message)}</td></tr>`).join("") +
        "</tbody></table>";
    }
    $("histModal").classList.add("open");
  };
  $("btnExportBundle").onclick = async () => {
    const r = await api("/api/export", {});
    toast(r.ok ? `已导出到 ${r.path}` : "导出失败", !r.ok);
  };

  // ---------------- 本机 AI 工具扫描 ----------------
  let lastAgentScan = null;

  function supportLabel(s) {
    return s === "native" ? '<span class="tag key-ok">内置直接支持领</span>'
         : s === "url" ? '<span class="tag local">可用网址试试自动检测</span>'
         : '<span class="tag">无每日签到活动</span>';
  }

  function renderAgentRows(scanData, checkResults) {
    const box = $("agentScanBody");
    box.style.display = "";
    if (!scanData.installed.length) {
      box.innerHTML = '<div class="desc" style="margin-bottom:8px;">没扫描到常见的第三方 AI 工具（如果你只装了内置支持的软件，看下方提示）。</div>';
    } else {
      box.innerHTML = scanData.installed.map((a, i) => {
        let stHtml = "";
        let btnHtml = "";
        if (a.support === "native" && a.recipe_id) {
          const r = checkResults && checkResults[a.recipe_id];
          if (r) {
            const cls = r.status === "ALREADY" ? "st-ALREADY" : r.status === "READY" ? "st-READY" : r.status === "CLAIMED" ? "st-CLAIMED" : "st-FAILED";
            const label = r.status === "ALREADY" ? "今天已领过" : r.status === "READY" ? "今天可以领！" : (r.message || "暂不可领");
            stHtml = `<span class="status-chip ${cls}" style="min-width:86px;" title="${esc(r.message)}">${esc(label.slice(0, 18))}</span>`;
          } else {
            stHtml = '<span class="status-chip">正在查询…</span>';
          }
          btnHtml = `<button class="btn btn-sm" data-agent-recipe="${esc(a.recipe_id)}">去领积分</button>`;
        } else if (a.support === "url") {
          stHtml = '<span class="s-st" style="font-size:11.5px;color:var(--text-2);">未内置，试试网址检测</span>';
          btnHtml = `<button class="btn btn-sm btn-primary" data-agent-url="${esc(a.points_url)}">自动检测</button>`;
        } else {
          stHtml = '<span class="s-st" style="font-size:11.5px;color:var(--muted);">不参与签到</span>';
        }
        return `<div class="agent-row">
          <div class="agent-badge" style="background:${esc(a.color || "#2563eb")}">${esc(a.name.slice(0, 1))}</div>
          <div class="agent-main"><b>${esc(a.name)}</b> ${supportLabel(a.support)}<div class="sub">${esc(a.evidence)} · ${esc(a.note || "")}</div></div>
          ${stHtml} ${btnHtml}
        </div>`;
      }).join("");
    }
    // 本机内置但未安装检测到的项只在列表为空时给一句提示
    if (!scanData.installed.length && scanData.missing_builtin.length) {
      box.innerHTML += `<div class="desc" style="margin-bottom:0;">内置支持的 ${scanData.missing_builtin.map(x => esc(x.name)).join("、")} 当前未安装客户端；装上登录后直接就能领。</div>`;
    }
    box.querySelectorAll("[data-agent-recipe]").forEach((b) => {
      b.onclick = () => {
        const rid = b.getAttribute("data-agent-recipe");
        const c = document.querySelector(`.card[data-rid="${CSS.escape(rid)}"]`);
        if (c) c.scrollIntoView({ behavior: "smooth", block: "center" });
      };
    });
    box.querySelectorAll("[data-agent-url]").forEach((b) => {
      b.onclick = () => {
        $("urlDetectInput").value = b.getAttribute("data-agent-url");
        switchTab("studio");
        runUrlDetect();
      };
    });
  }

  $("btnScanAgents").onclick = async () => {
    $("btnScanAgents").disabled = true;
    $("btnScanAgents").textContent = "正在扫描本机…";
    try {
      const r = await api("/api/agents/scan", {});
      lastAgentScan = r;
      renderAgentRows(r, null);
      $("btnScanAgents").textContent = "重新扫描";
      const nativeIds = r.installed.filter((a) => a.support === "native" && a.recipe_id).map((a) => a.recipe_id);
      if (nativeIds.length) {
        // 并发只读查询能否领取（只查不领）
        const chk = await api("/api/agents/check", { ids: nativeIds });
        renderAgentRows(r, chk.results || {});
      }
    } catch (e) {
      toast("扫描失败：" + e.message, true);
      $("btnScanAgents").textContent = "扫描本机 AI 工具";
    } finally {
      $("btnScanAgents").disabled = false;
    }
  };

  // ---------------- 粘贴网址自动检测 ----------------
  let lastUrlReport = null;
  let selectedCandIdx = 0;

  async function runUrlDetect() {
    const url = $("urlDetectInput").value.trim();
    if (!url) {
      showInline("urlDetectMsg", "先把网站地址粘贴到上面的框里。", "err");
      return;
    }
    $("btnUrlDetect").disabled = true;
    $("btnUrlDetect").textContent = "正在自动检测…";
    $("urlDetectResult").style.display = "none";
    showInline("urlDetectMsg", "正在从浏览器读取该网站登录 Cookie 并分析签到接口（约 10～25 秒，请稍等）…", "ok");
    try {
      const r = await api("/api/url/detect", { url, try_claim: $("urlTryClaim").checked });
      if (!r.ok) {
        showInline("urlDetectMsg", r.message || "检测失败", "err");
        return;
      }
      lastUrlReport = r;
      selectedCandIdx = 0;
      showInline("urlDetectMsg", r.message, r.options && r.options.length ? "ok" : "err");
      if (r.options && r.options.length) renderUrlOptions();
    } catch (e) {
      showInline("urlDetectMsg", "检测超时或出错：" + e.message + "。也可以试试下面的「粘贴一条网络请求」精准方式。", "err");
    } finally {
      $("btnUrlDetect").disabled = false;
      $("btnUrlDetect").textContent = "不弹窗直接试";
    }
  }

  // 主推：弹登录小窗口自动抓取 Cookie 并检测接口（含 HttpOnly Cookie）
  let loginPollTimer = null;
  let currentLoginTask = null;

  async function startLoginAutoDetect() {
    const url = $("urlDetectInput").value.trim();
    if (!url) {
      showInline("urlDetectMsg", "先把网站地址粘贴到上面的框里（例如 https://...）。", "err");
      return;
    }
    $("btnLoginAuto").disabled = true;
    $("btnLoginAuto").textContent = "小窗口运行中…";
    $("urlDetectResult").style.display = "none";
    try {
      const r = await api("/api/url/auto_login", { url, try_claim: $("urlTryClaim").checked });
      if (!r.ok) {
        showInline("urlDetectMsg", r.message || "启动失败", "err");
        return;
      }
      currentLoginTask = r.task_id;
      showInline("urlDetectMsg", "登录小窗口已打开！请在里面登录后稍等，软件会自动检测…", "ok");
      // 显示取消按钮
      const cancelBtn = document.createElement("button");
      cancelBtn.className = "btn btn-sm";
      cancelBtn.id = "btnCancelLoginTask";
      cancelBtn.textContent = "关闭登录小窗口";
      $("urlDetectMsg").after(cancelBtn);
      cancelBtn.onclick = async () => {
        if (currentLoginTask) await api("/api/url/cancel", { task_id: currentLoginTask });
        clearInterval(loginPollTimer);
        cancelBtn.remove();
        $("btnLoginAuto").disabled = false;
        $("btnLoginAuto").textContent = "弹登录小窗口，自动检测";
      };

      clearInterval(loginPollTimer);
      loginPollTimer = setInterval(async () => {
        try {
          const st = await api("/api/url/auto_status?task_id=" + encodeURIComponent(currentLoginTask));
          const t = st.task || {};
          if (t.status === "running") {
            $("urlDetectMsg").textContent = t.message || "正在检测中…";
            return;
          }
          clearInterval(loginPollTimer);
          const cb = $("btnCancelLoginTask");
          if (cb) cb.remove();
          $("btnLoginAuto").disabled = false;
          $("btnLoginAuto").textContent = "弹登录小窗口，自动检测";
          if (t.status === "done" && t.result) {
            lastUrlReport = t.result;
            selectedCandIdx = 0;
            showInline("urlDetectMsg", "✅ " + (t.message || "检测成功！点下面按钮添加即可"), "ok");
            renderUrlOptions();
          } else {
            showInline("urlDetectMsg", t.message || "没有检测到结果", "err");
          }
        } catch (e) { /* 网络瞬时抖动忽略，下一轮重试 */ }
      }, 1500);
    } catch (e) {
      showInline("urlDetectMsg", "启动登录小窗口失败：" + e.message, "err");
    } finally {
      if (!loginPollTimer) {
        $("btnLoginAuto").disabled = false;
        $("btnLoginAuto").textContent = "弹登录小窗口，自动检测";
      }
    }
  }

  $("btnLoginAuto").onclick = startLoginAutoDetect;

  function renderUrlOptions() {
    const r = lastUrlReport;
    const box = $("urlDetectResult");
    box.style.display = "";
    let html = `<div style="font-weight:500;font-size:13px;">识别到网站：<b>${esc(r.site_name)}</b>（找到 ${r.options.length} 个疑似签到接口，选一个添加即可）</div>
      <div class="cand-list">`;
    r.options.forEach((o, i) => {
      html += `<label class="cand-item ${i === selectedCandIdx ? "sel" : ""}" data-cand-idx="${i}">
        <div><input type="radio" name="candRadio" value="${i}" ${i === selectedCandIdx ? "checked" : ""} /> <b>${esc(o.method)}</b> <code>${esc(o.path)}</code></div>
        <div class="desc" style="margin:4px 0 0;">${esc(o.note)}</div>
        ${o.sample ? `<pre>${esc(o.sample)}</pre>` : ""}
      </label>`;
    });
    html += `</div>
      <div style="margin-top:12px;display:flex;gap:8px;align-items:center;">
        <input id="urlCustomName" class="search" style="width:220px;" placeholder="平台显示名：${esc(r.site_name)}" />
        <button class="btn btn-primary btn-big" id="btnSaveUrlRecipe">添加这个平台${$("urlTryClaim").checked ? "并去领一次" : ""}</button>
      </div>
      <div class="inline-msg" id="urlSaveMsg"></div>`;
    box.innerHTML = html;
    box.querySelectorAll("[data-cand-idx]").forEach((el) => {
      el.onclick = () => {
        selectedCandIdx = parseInt(el.getAttribute("data-cand-idx"), 10);
        renderUrlOptions();
      };
    });
    $("btnSaveUrlRecipe").onclick = saveUrlSelection;
  }

  async function saveUrlSelection() {
    const r = lastUrlReport;
    if (!r || !r.options.length) return;
    const opt = r.options[selectedCandIdx];
    const btn = $("btnSaveUrlRecipe");
    btn.disabled = true;
    btn.textContent = "正在保存…";
    try {
      const res = await api("/api/url/save", {
        session_token: r.session_token, spec_id: opt.spec_id,
        yaml: opt.yaml, name: $("urlCustomName").value.trim(),
      });
      if (!res.ok) {
        showInline("urlSaveMsg", friendlyImportError(res.message), "err");
        btn.disabled = false; btn.textContent = "添加这个平台";
        return;
      }
      toast("已添加「" + (r.site_name) + "」");
      await refresh();
      switchTab("tasks");
      setTimeout(() => {
        const c = document.querySelector(`.card[data-rid="${CSS.escape(res.recipe_id)}"]`);
        if (c) { c.classList.add("highlight"); c.scrollIntoView({ behavior: "smooth", block: "center" }); }
        if ($("urlTryClaim").checked) runIds([res.recipe_id], "claim", false);
      }, 200);
    } catch (e) {
      showInline("urlSaveMsg", e.message, "err");
      btn.disabled = false; btn.textContent = "添加这个平台";
    }
  }

  $("btnUrlDetect").onclick = runUrlDetect;

  $("verTag").textContent = "v" + (window.__SP_VERSION__ || "1.0.0");
  refresh();
  connectSSE();
  setInterval(refresh, 15000);
})();
