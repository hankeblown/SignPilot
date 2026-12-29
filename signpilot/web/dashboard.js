// The server decides eligibility. A station tab or an unchecked platform
// is not a confirmed offer and never belongs under "可领取".
function signPilotDashboard(services, todayReal) {
  const active = services.filter((s) => s.enabled);
  const off = services.filter((s) => !s.enabled);
  const groups = {
    all: active.concat(off), active, off,
    todo: active.filter((s) => s.daily.can_batch && !s.daily.completed),
    held: active.filter((s) => !s.daily.completed && !s.daily.can_batch),
    ready: active.filter((s) => s.daily.can_batch && !s.daily.completed &&
      s.daily.stage === "ready" && s.daily.status !== "UNKNOWN"),
    login: active.filter((s) => s.daily.stage === "login" && s.daily.status !== "MISSING"),
    done: active.filter((s) => s.daily.completed),
  };
  const complete = active.length > 0 && active.length === groups.done.length;
  const ready = groups.ready.length;
  const login = groups.login.length;
  const pending = groups.todo.filter((s) => s.daily.stage === "unchecked").length;
  const retry = groups.todo.filter((s) => s.daily.stage === "retry").length;
  const direct = groups.todo.filter((s) => s.daily.stage === "ready" && s.daily.status === "UNKNOWN").length;
  const waiting = groups.held.filter((s) => s.daily.stage === "waiting" && !s.desktop_only).length;
  const other = groups.held.find((s) => !groups.login.includes(s) && (s.desktop_only || s.daily.stage !== "waiting"));
  let title = "暂无可领取的积分";
  if (!active.length) title = "暂无启用平台";
  else if (complete) title = "今日已完成";
  else if (ready) title = ready + " 个平台可领取";
  else if (pending) title = pending + " 个平台待查询";
  else if (direct) title = direct + " 个平台可尝试领取";
  else if (login) title = login + " 个平台需登录";
  else if (retry) title = retry + " 个平台操作失败";
  else if (other) title = (other.name || other.id || "平台") + " " + signPilotDashboard.statusLabel(other);

  const note = [];
  if (complete && todayReal > 0) note.push("今日已核验到账 +" + todayReal);
  if (pending && ready) note.push(pending + " 个待查询");
  if (login && (ready || pending || direct)) note.push(login + " 个需登录");
  if (waiting) note.push(waiting + " 个暂不可领");
  return { groups, title, note: note.join(" · "), complete };
}

signPilotDashboard.claimPhase = function (services, ids, confirmed) {
  const approval = !confirmed && services.some((s) => ids.includes(s.id) && (s.risk !== "low" || !s.consent));
  return approval ? "请求确认中" : "领取中";
};

signPilotDashboard.approvalView = function (shown, waiting, remaining, closed = false) {
  const disabled = { canSubmit: false, canRetry: false };
  if (waiting) return { ...disabled, hint: "正在打开新的验证码窗口…" };
  if (remaining <= 0) return { ...disabled, hint: "验证码已过期，请关闭窗口后重新发起领取。" };
  if (!shown) return { canSubmit: false, canRetry: true, hint: "未能显示桌面窗口，请点击「重新获取验证码」。" };
  if (closed) return { canSubmit: true, canRetry: true, hint: "验证码窗口已关闭。你仍可输入原码，或重新获取验证码。剩余 " + remaining + " 秒" };
  return { canSubmit: true, canRetry: true, hint: "核对平台后，输入桌面窗口里的验证码。请勿转发。剩余 " + remaining + " 秒" };
};

const CLIENT_STATES = {
  WB_CLOSED: ["未打开", "已跳过，不会自动打开 WorkBuddy"],
  WB_BACKGROUND: ["后台运行", "窗口已收起，不会自动唤醒"],
  WB_UNREADABLE: ["读取失败", "请从系统托盘打开 WorkBuddy 后再查"],
  WB_HIDDEN: ["侧栏不可见", "展开侧栏后，点「查看加油站」"],
  WB_TIMEOUT: ["查询超时", "展开 WorkBuddy 侧栏后，再点「查看加油站」"],
  WB_NO_OFFER: ["未找到活动", "未找到每日领取卡片，请在加油站查看"],
  WB_STATION: ["卡片未显示", "已跳过，可展开详情手动查看"],
  WB_BUSY: ["领取中", "请等 WorkBuddy 处理完再刷新"],
  WB_CHANGED: ["卡片已变化", "未识别到每日奖励，请在加油站查看"],
  WB_BLOCKED: ["无法识别窗口", "请只打开一个官方 WorkBuddy 主窗口"],
  WB_UNCERTAIN: ["结果未知", "请在加油站核对领取结果，今天不会自动重试"],
};

signPilotDashboard.clientHint = function (code) {
  return Object.hasOwn(CLIENT_STATES, code) ? CLIENT_STATES[code][1] : "";
};

signPilotDashboard.clientLabel = function (code) {
  return Object.hasOwn(CLIENT_STATES, code) ? CLIENT_STATES[code][0] : "";
};

signPilotDashboard.workBuddyFeedback = function (result, services) {
  const skipped = ["WB_CLOSED", "WB_BACKGROUND", "WB_UNREADABLE", "WB_HIDDEN",
    "WB_TIMEOUT", "WB_STATION", "WB_CHANGED", "WB_NO_OFFER"].includes(result.error_code);
  if (skipped && services?.some((s) => s.id === "workbuddy" && s.desktop_only && s.daily.completed)) {
    return "此前已确认今天领过，本次未读到新状态";
  }
  return result.message;
};

signPilotDashboard.canLogin = function (s, clients) {
  return s?.trust === "builtin" && s.runtime === "python" && !!clients?.includes(s.id);
};

signPilotDashboard.statusLabel = function (s) {
  const d = s.daily;
  if (!s.enabled) return s.unavailable_reason ? "暂不支持" : "未启用";
  if (d.completed) return ["CLAIMED", "ALREADY"].includes(d.status) ? "已领取" : "已完成";
  const client = s.desktop_only && signPilotDashboard.clientLabel(d.error_code);
  if (client) return client;
  if (d.status === "MISSING") return "缺少密钥";
  if (d.stage === "ready" && d.status === "UNKNOWN") return "可尝试";
  if (d.error_code === "RATE_LIMITED") return "请求频繁";
  if (d.error_code === "POLICY_DENIED") return "操作受限";
  if (d.error_code === "NETWORK") return "网络异常";
  if (d.stage === "retry") return d.check_error ? "查询失败" : "领取失败";
  return ({ready: "可领取", unchecked: "待查询", station: "待查询", login: "需登录",
    waiting: "暂不可领", attention: "结果未知"})[d.stage] || "状态未知";
};

signPilotDashboard.actions = function (visible) {
  const plan = { check: [], claim: [], retry: [], unchecked: [] };
  for (const s of visible) {
    const d = s.daily;
    if (!s.enabled) continue;
    if (d.can_check) plan.check.push(s.id);
    if (d.completed) continue;
    if (s.id === "workbuddy" && s.desktop_only && d.can_check &&
        (["unchecked", "station"].includes(d.stage) ||
         ["WB_CLOSED", "WB_BACKGROUND", "WB_UNREADABLE", "WB_HIDDEN",
          "WB_TIMEOUT", "WB_CHANGED", "WB_NO_OFFER"].includes(d.error_code))) {
      // The regular status batch cannot show WorkBuddy or change its tab.
      // Only an explicit READY result can put it in the following claim.
      plan.unchecked.push(s.id);
    } else if (d.can_batch) {
      if (d.stage === "ready") plan.claim.push(s.id);
      if (d.stage === "retry") plan.retry.push(s.id);
      if (d.stage === "unchecked" && d.can_check) plan.unchecked.push(s.id);
    }
  }
  return plan;
};

// Never widen a batch when a filter, a platform or the day's receipts change
// during a check. A missing result is not evidence that the platform is ready.
signPilotDashboard.afterChecks = function (plan, fresh, results) {
  const current = new Set(signPilotDashboard.actions(fresh).claim);
  const ready = new Set(results.filter((r) => r.status === "READY").map((r) => r.service_id));
  const found = plan.unchecked.filter((id) => ready.has(id));
  return plan.claim.concat(found).filter((id) => current.has(id));
};

// Step 0 is the periodic refresh. Only a new filter can supersede a pending read.
signPilotDashboard.recordPageTarget = function (page, pages, step, pending) {
  const target = page + step;
  return pending || target < 1 || target > pages ? null : target;
};

signPilotDashboard.recordStatus = function (row) {
  if (!row.verified && ["CLAIMED", "ALREADY", "DONE"].includes(row.status)) return "UNVERIFIED";
  return row.status;
};

signPilotDashboard.claimSummary = function (items) {
  const labels = { CLAIMED: "领取成功", ALREADY: "今天已领", DONE: "已完成",
    UNAVAILABLE: "暂不可领", SKIPPED: "已跳过", DUPLICATE: "已记录", UNVERIFIED: "结果未知", FAILED: "失败" };
  const counts = new Map();
  for (const item of items) {
    const status = signPilotDashboard.recordStatus(item);
    const key = Object.hasOwn(labels, status) ? status : "UNVERIFIED";
    counts.set(key, (counts.get(key) || 0) + 1);
  }
  const text = Object.keys(labels).filter((key) => counts.has(key))
    .map((key) => labels[key] + " " + counts.get(key) + " 个").join("，");
  return { ok: !counts.has("FAILED") && !counts.has("UNVERIFIED"), text: text || "当前没有可领取的积分" };
};

// Use a short label in the list, retaining the exact value in details.
signPilotDashboard.amountLabel = function (amount) {
  const value = Math.abs(amount);
  const sign = amount < 0 ? "−" : amount > 0 ? "+" : "";
  const units = [[1e12, "万亿"], [1e8, "亿"], [1e4, "万"]];
  const scale = units.find(([factor]) => value >= factor);
  if (!scale) return sign + value.toLocaleString("zh-CN");
  const [factor, unit] = scale;
  const scaled = value / factor;
  const short = Math.trunc(scaled * 10) / 10;
  const prefix = scaled === short ? sign : amount < 0 ? "≈−" : "≈";
  return prefix + short + unit;
};

// Reject invalid slots before saving. Support the scheduler's Chinese list separators.
signPilotDashboard.schedule = function (input) {
  const slots = input.split(/[,，、]/).map((s) => s.trim()).filter(Boolean);
  if (!slots.length || slots.some((s) => !/^([01]?\d|2[0-3]):[0-5]\d$/.test(s))) return null;
  return Array.from(new Set(slots.map((s) => s.padStart(5, "0")))).sort();
};

if (typeof module !== "undefined") module.exports = signPilotDashboard;
