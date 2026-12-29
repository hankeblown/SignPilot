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
  const skipped = groups.held.filter((s) => s.desktop_only &&
    ["WB_CLOSED", "WB_STATION", "WB_HIDDEN", "WB_BACKGROUND"].includes(s.daily.error_code));
  const other = groups.held.find((s) => !groups.login.includes(s) && (s.desktop_only || s.daily.stage !== "waiting") &&
    (active.length === 1 || !skipped.includes(s)));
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
  if (skipped.length && active.length > 1) note.push("已跳过 WorkBuddy");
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

const NEXT_STEPS = {
  QD_SOLD_OUT: "今天的名额已发完，下次活动开放后再查",
  QD_TASK: "请先在 Qoder CN 完成新人任务",
  QD_INACTIVE: "活动尚未开始或已结束，请在客户端查看活动时间",
  QD_INELIGIBLE: "平台暂不允许领取，请在客户端核对参加条件",
  QD_LATER: "平台服务暂不可用，请稍后刷新",
  QD_LIMIT: "本轮已达领取上限，请等下一轮活动",
  QD_NO_OFFER: "平台当前没有可领取的积分活动",
  QD_AMBIGUOUS: "无法确定要领取的活动，请在 Qoder CN 查看",
  CLAIM_UNCERTAIN: "请求可能已送达，请在客户端核对，今天不会重复提交",
  VERIFY_FAILED: "未能确认本次结果，请先在平台核对",
  SKIP_UNCERTAIN: "上次结果未确认，请在客户端核对",
  SKIP_CONFIRMED: "今天已领，已跳过",
};

signPilotDashboard.nextStep = function (item) {
  if (item.status === "CLAIMED" && item.verified && !item.amount_real) {
    return "已领取，积分数量待核对";
  }
  if (Object.hasOwn(NEXT_STEPS, item.error_code)) return NEXT_STEPS[item.error_code];
  return signPilotDashboard.clientHint(item.error_code);
};

signPilotDashboard.checkSummary = function (rows) {
  const counts = new Map();
  for (const r of rows) {
    let label = "未确认";
    if (r.status === "READY") label = "可领取";
    else if (r.status === "ALREADY" && r.verified !== false) label = "已领";
    else if (r.error_code === "AUTH_EXPIRED") label = "需登录";
    else if (["WB_CLOSED", "WB_BACKGROUND", "WB_STATION", "WB_HIDDEN"].includes(r.error_code) ||
             r.status === "SKIPPED") label = "跳过";
    else if (r.status === "FAILED") label = "查询失败";
    else if (r.status === "UNAVAILABLE") label = "暂不可领";
    counts.set(label, (counts.get(label) || 0) + 1);
  }
  const order = ["可领取", "已领", "需登录", "暂不可领", "跳过", "未确认", "查询失败"];
  return {ok: !counts.has("未确认") && !counts.has("查询失败"),
    text: order.filter((k) => counts.has(k)).map((k) => k + " " + counts.get(k)).join(" · ") || "没有可查询的平台"};
};

signPilotDashboard.percent = (n) => Number.isFinite(n) ? n + "%" : "—";
signPilotDashboard.pollDialog = ({settingsOpen, updater, saving, desktop, pendingCode}) =>
  !!((settingsOpen && updater && !saving) || (desktop && pendingCode));

signPilotDashboard.updateView = function (status, auto = false) {
  const phase = status?.phase;
  const version = status?.latest ? "v" + status.latest + " " : "";
  const messages = {
    checking: "正在检查新版本…",
    current: "没有更高版本可用",
    downloading: "正在下载 " + version + (status?.progress || 0) + "%",
    verifying: "正在核对文件、发布者和版本…",
    ready: version + "已通过签名验证。" + (auto ? "空闲退出时自动安装，也可立即重启。" : "点击「安装并重启」完成更新。"),
    installing: "正在退出并更新，请稍候…",
    error: status?.message || "更新未完成，当前版本已保留。",
  };
  const previous = {
    "rolled-back": "上次更新启动失败，已恢复原版本。可重新检查更新。",
    rejected: "上次安装未通过检查，已保留原版本。请重新下载。",
    installed: "上次更新已完成。",
    recovery: "上次更新保留了备份，请先核对当前版本。",
  };
  const available = !!status && !["invalid","checking"].includes(status.signature);
  return {message: Object.hasOwn(messages, phase) ? messages[phase] : "", available,
    previous: Object.hasOwn(previous, status?.previous) ? previous[status.previous] : "",
    busy: ["checking","downloading","verifying","installing"].includes(phase),
    restart: available && phase === "ready"};
};
signPilotDashboard.latency = (ms) => !Number.isFinite(ms) || ms <= 0 ? "—" :
  ms < 1000 ? ms + " 毫秒" : Number((ms / 1000).toFixed(2)) + " 秒";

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
  if (row.status === "FAILED" && row.error_code === "VERIFY_FAILED") return "UNVERIFIED";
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

signPilotDashboard.rewardAmount = (amount, pending) =>
  !amount && pending > 0 ? "待核对" : signPilotDashboard.amountLabel(amount || 0);

// Reject invalid slots before saving. Support the scheduler's Chinese list separators.
signPilotDashboard.schedule = function (input) {
  const slots = input.split(/[,，、]/).map((s) => s.trim()).filter(Boolean);
  if (!slots.length || slots.some((s) => !/^([01]?\d|2[0-3]):[0-5]\d$/.test(s))) return null;
  return Array.from(new Set(slots.map((s) => s.padStart(5, "0")))).sort();
};

if (typeof module !== "undefined") module.exports = signPilotDashboard;
