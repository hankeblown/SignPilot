// The same eligibility field drives the filter, primary action and tray queue.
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
  let title = "暂无可领任务";
  if (!active.length) title = "暂无启用平台";
  else if (complete) title = "今日已完成";
  else if (count && unchecked === count) title = count + " 个平台待查询";
  else if (count) title = "今日待办 " + count + " 项";
  else if (login) title = login + " 个平台需登录";
  else if (review) title = review + " 个平台需核对";

  const note = [];
  if (complete && todayReal > 0) note.push("今日已核验到账 +" + todayReal);
  if (login && count) note.push(login + " 个需登录");
  if (review && (count || login)) note.push(review + " 个需核对");
  if (waiting) note.push(waiting + " 个暂不可领");
  if (unchecked && unchecked < count) note.push(unchecked + " 个待查询");
  return { groups, title, note: note.join(" · "), complete };
}

if (typeof module !== "undefined") module.exports = signPilotDashboard;
