// Keep the server's eligibility decisions. The UI asks for a read-only check
// before a new claim if the platform provides one. A retry is always explicit.
function signPilotDashboard(services, todayReal) {
  const active = services.filter((s) => s.enabled);
  const groups = {
    active,
    todo: active.filter((s) => s.daily.can_batch),
    held: active.filter((s) => !s.daily.completed && !s.daily.can_batch),
    done: active.filter((s) => s.daily.completed),
    off: services.filter((s) => !s.enabled),
  };
  const count = groups.todo.length;
  const unchecked = groups.todo.filter((s) => s.daily.stage === "unchecked").length;
  const complete = active.length > 0 && active.length === groups.done.length;
  const login = groups.held.filter((s) => s.daily.stage === "login").length;
  const waiting = groups.held.filter((s) => s.daily.stage === "waiting").length;
  const review = groups.held.length - login - waiting;
  const ready = groups.todo.filter((s) => s.daily.stage === "ready").length;
  const retry = count - ready - unchecked;
  let title = "暂无可领任务";
  if (!active.length) title = "暂无启用平台";
  else if (complete) title = "今日已完成";
  else if (ready) title = ready + " 个平台可领取";
  else if (unchecked) title = unchecked + " 个平台待查询";
  else if (retry) title = retry + " 个平台待重试";
  else if (login) title = login + " 个平台需登录";
  else if (review) title = review + " 个平台需核对";

  const note = [];
  if (complete && todayReal > 0) note.push("今日已核验到账 +" + todayReal);
  if (unchecked && ready) note.push(unchecked + " 个待查询");
  if (retry && (ready || unchecked)) note.push(retry + " 个待重试");
  if (login && count) note.push(login + " 个需登录");
  if (review && (count || login)) note.push(review + " 个需核对");
  if (waiting) note.push(waiting + " 个暂不可领");
  return { groups, title, note: note.join(" · "), complete };
}

signPilotDashboard.actions = function (visible) {
  const active = visible.filter((s) => s.enabled);
  const check = active.filter((s) => s.daily.can_check).map((s) => s.id);
  const eligible = active.filter((s) => s.daily.can_batch && !s.daily.completed);
  const claim = eligible.filter((s) => s.daily.stage === "ready").map((s) => s.id);
  const retry = eligible.filter((s) => s.daily.stage === "retry").map((s) => s.id);
  const unchecked = eligible.filter((s) => s.daily.stage === "unchecked" && s.daily.can_check).map((s) => s.id);
  return { check, claim, retry, unchecked };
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
