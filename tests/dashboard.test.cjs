const { test } = require('node:test');
const assert = require('node:assert/strict');
const dashboard = require('../signpilot/web/dashboard.js');

test('missing amounts are distinguishable from zero points', () => {
  assert.equal(dashboard.rewardAmount(0, 1), '待核对');
  assert.equal(dashboard.rewardAmount(0, 0), '0');
  assert.equal(dashboard.rewardAmount(30, 1), '+30');
  assert.equal(dashboard.recordStatus({status:'FAILED',error_code:'VERIFY_FAILED'}),'UNVERIFIED');
  assert.equal(dashboard.claimSummary([{status:'FAILED',error_code:'VERIFY_FAILED'}]).text, '结果未知 1 个');
});

test('the settings dialog keeps receiving local update progress', () => {
  assert.equal(dashboard.pollDialog({settingsOpen:true,updater:{phase:'downloading'}}),true);
  assert.equal(dashboard.pollDialog({settingsOpen:true,updater:{phase:'ready'},saving:true}),false);
  assert.equal(dashboard.pollDialog({settingsOpen:true,updater:null}),false);
  assert.equal(dashboard.pollDialog({pendingCode:true,desktop:true}),true);
  assert.equal(dashboard.pollDialog({pendingCode:true,desktop:false}),false);
  assert.equal(dashboard.pollDialog({}),false);
});

test('a skipped client does not replace the overall headline', () => {
  const skipped = {id:'workbuddy',name:'WorkBuddy',enabled:true,desktop_only:true,
    daily:{stage:'waiting',error_code:'WB_CLOSED',status:'UNAVAILABLE',can_check:true}};
  const done = {id:'trae_cn',enabled:true,daily:{completed:true,stage:'done',status:'CLAIMED'}};
  const board = dashboard([skipped,done],0);
  assert.equal(board.title, '暂无可领取的积分');
  assert.match(board.note, /跳过/);
  assert.match(dashboard([skipped],0).title,/WorkBuddy/);
});

test('installer messages do not suggest a restart until signature verification has finished', () => {
  const prior = dashboard.updateView({phase:'idle',signature:'personal',previous:'rolled-back'});
  assert.match(prior.previous, /恢复原版本/);
  assert.equal(prior.available, true);
  assert.equal(dashboard.updateView({phase:'ready',signature:'invalid'}).restart,false);
  assert.equal(dashboard.updateView({phase:'idle',signature:'checking'}).available,false);
  assert.match(dashboard.updateView({phase:'downloading',progress:46}).message, /46%/);
  for (const phase of ['idle','error','checking','downloading','verifying','current']) {
    assert.equal(dashboard.updateView({phase}).restart, false);
  }
  assert.equal(dashboard.updateView({phase:'ready', latest:'2.7.1'}).restart, true);
  assert.match(dashboard.updateView({phase:'ready'}, true).message, /退出/);
  assert.match(dashboard.updateView({phase:'ready'}, false).message, /重启/);
  assert.equal(dashboard.updateView({phase:'error',message:'验证失败'}).message,'验证失败');
});

test('check feedback separates cached, eligible, skipped, failed and unconfirmed', () => {
  const info = dashboard.checkSummary([
    {status:'ALREADY',extra:{cached:true}}, {status:'READY'}, {status:'UNAVAILABLE',error_code:'WB_CLOSED'},
    {status:'FAILED',error_code:'AUTH_EXPIRED'}, {status:'UNVERIFIED',error_code:'WB_TIMEOUT'},
    {status:'UNAVAILABLE',error_code:'QD_SOLD_OUT'}
  ]);
  assert.equal(info.ok, false);
  for (const label of ['可领取 1', '已领 1', '跳过 1', '需登录 1', '未确认 1', '暂不可领 1']) assert.ok(info.text.includes(label), label);
  assert.match(dashboard.checkSummary([{status:'FAILED',error_code:'NETWORK'}]).text, /查询失败/);
  assert.doesNotMatch(info.text, /领取成功/);
});

test('a confirmed claim with no reported points is explicit and duplicate claims cannot be retried', () => {
  assert.match(dashboard.nextStep({status:'CLAIMED',verified:true,amount_real:0}), /数量|金额/);
  assert.match(dashboard.nextStep({error_code:'CLAIM_UNCERTAIN'}), /核对/);
  assert.match(dashboard.nextStep({error_code:'QD_SOLD_OUT'}), /名额/);
  assert.match(dashboard.nextStep({error_code:'QD_NO_OFFER'}), /活动/);
  assert.equal(dashboard.nextStep({error_code:'constructor'}), '');
  assert.equal(dashboard.nextStep({status:'CLAIMED',verified:false}), '');
});

test('no sample is not a zero rate and low duration estimates retain units', () => {
  assert.equal(dashboard.percent(null), '—');
  assert.equal(dashboard.percent(0), '0%');
  assert.equal(dashboard.latency(null), '—');
  assert.equal(dashboard.latency(430), '430 毫秒');
  assert.equal(dashboard.latency(1410), '1.41 秒');
});

test('approval controls wait for the native window and disable stale codes', () => {
  const view = dashboard.approvalView;
  assert.equal(view(true, false, 30).canSubmit, true);
  assert.equal(view(false, false, 30).canSubmit, false);
  assert.equal(view(false, false, 30).canRetry, true);
  assert.match(view(false, false, 30).hint, /重新获取/);
  assert.match(view(true, false, 30, true).hint, /已关闭/);
  assert.equal(view(true, false, 30, true).canSubmit, true);
  for (const shown of [true, false]) {
    for (const state of [view(shown, true, 12), view(shown, false, 0), view(shown, false, -1)]) {
      assert.equal(state.canSubmit, false);
      assert.equal(state.canRetry, false);
    }
  }
  assert.match(view(true, false, 0).hint, /过期/);
});

test('progress distinguishes a local prompt from confirmed delivery', () => {
  const rows = [{id: 'other', risk: 'high'}, {id: 'daily', risk: 'low', consent: true}];
  assert.equal(dashboard.claimPhase(rows, ['daily'], false), '领取中');
  assert.equal(dashboard.claimPhase(rows, ['daily', 'other'], false), '请求确认中');
  assert.equal(dashboard.claimPhase(rows, ['other'], true), '领取中');
  assert.equal(dashboard.claimPhase([{id: 'daily', risk: 'low'}], ['daily'], false), '请求确认中');
});

test('desktop card feedback separates a closed client from a missing offer or an unconfirmed claim', () => {
  assert.match(dashboard.clientHint('WB_CLOSED'), /不会自动打开 WorkBuddy/);
  assert.match(dashboard.clientHint('WB_BACKGROUND'), /不会自动唤醒/);
  assert.match(dashboard.clientHint('WB_NO_OFFER'), /未找到/);
  assert.match(dashboard.clientHint('WB_UNCERTAIN'), /核对/);
  assert.equal(dashboard.clientHint('user input'), '');
  assert.equal(dashboard.clientHint('constructor'), '');
});

function service(stage) {
  return {
    enabled: stage !== 'off',
    daily: { stage, completed: stage === 'done', can_batch: ['unchecked', 'ready', 'retry'].includes(stage) }
  };
}

test('waiting is neither an actionable todo nor a completion', () => {
  const board = dashboard([service('done'), service('waiting')], 0);
  assert.equal(board.groups.todo.length, 0);
  assert.equal(board.groups.held.length, 1);
  assert.equal(board.groups.done.length, 1);
  assert.equal(board.title, '暂无可领取的积分');
  assert.match(board.note, /暂不可领/);
});

test('initial state asks for a query without promising a reward', () => {
  const { title, groups } = dashboard([service('unchecked'), service('unchecked'), service('off')], 0);
  assert.equal(title, '2 个平台待查询');
  assert.equal(groups.off.length, 1);
  assert.equal(groups.active.length, 2);
});

test('login and review cannot inflate the actionable count', () => {
  const board = dashboard(['ready', 'login', 'attention', 'done', 'waiting'].map(service), 0);
  assert.equal(board.title, '1 个平台可领取');
  assert.equal(board.groups.held.length, 3);
  assert.equal(board.groups.todo.length, 1);
  assert.match(board.note, /登录/);
});

test('a read-only completion does not invent earnings', () => {
  const board = dashboard([service('done'), service('done')], 0);
  assert.equal(board.title, '今日已完成');
  assert.doesNotMatch(board.note, /\+|到账/);
});

test('credited amounts come from the ledger independently of account balances', () => {
  const s = service('done');
  s.daily.quota = { remaining: 999 };
  assert.equal(dashboard([s], 25).note, '今日已核验到账 +25');
});

test('all disabled never reports success', () => {
  assert.equal(dashboard([service('off')], 0).title, '暂无启用平台');
});

test('disabled is separate from signed out and does not obscure a login entry', () => {
  const off = row('workbuddy', 'off');
  const login = row('trae_cn', 'login');
  const groups = dashboard([off,login], 0).groups;
  assert.deepEqual(groups.all, [login,off]);
  assert.deepEqual(groups.login, [login]);
  assert.deepEqual(groups.off, [off]);
  assert.equal(dashboard.statusLabel(off), '未启用');
  assert.equal(dashboard.statusLabel({...off,unavailable_reason:'unsupported'}), '暂不支持');
  assert.deepEqual(dashboard.actions(groups.all).check, ['trae_cn']);
  assert.deepEqual(dashboard.actions(groups.all).claim, []);
  const native = {...login, trust:'builtin', runtime:'python'};
  assert.equal(dashboard.canLogin(native,['trae_cn']),true);
  assert.equal(dashboard.canLogin(native,[]),false);
  assert.equal(dashboard.canLogin({...native,trust:'community'},['trae_cn']),false);
  assert.equal(dashboard.canLogin({...native,runtime:'http'},['trae_cn']),false);
});

test('batch membership is taken directly from server eligibility', () => {
  const s = service('ready');
  s.daily.can_batch = false;
  assert.deepEqual(dashboard([s], 0).groups.todo, []);
});

test('checking a fresh list cannot turn into a batch claim', () => {
  const items = ['ready', 'unchecked', 'retry', 'login', 'done', 'off', 'attention', 'waiting'].map((stage) => {
    const s = service(stage);
    s.id = stage;
    s.daily.can_check = true;
    return s;
  });
  const plan = dashboard.actions(items);
  assert.deepEqual(plan.claim, ['ready']);
  assert.deepEqual(plan.unchecked, ['unchecked']);
  assert.deepEqual(plan.retry, ['retry']);
  assert.ok(!plan.check.includes('off'));
  const groups = dashboard(items, 0).groups;
  for (const key of ['off', 'held', 'done']) {
    assert.deepEqual(dashboard.actions(groups[key]).claim, []);
  }
});

test('a claim needs server eligibility even with a previously ready status', () => {
  const item = service('ready');
  item.daily.can_batch = false;
  assert.deepEqual(dashboard.actions([item]).claim, []);
  item.daily.can_batch = true;
  item.daily.completed = true;
  assert.deepEqual(dashboard.actions([item]).claim, []);
});

test('a retry is a separate action and the current filter bounds both lists', () => {
  const s = service('retry');
  s.id = 'retry';
  assert.deepEqual(dashboard.actions([s]), { claim: [], retry: ['retry'], check: [], unchecked: [] });
  assert.deepEqual(dashboard.actions([]), { claim: [], retry: [], check: [], unchecked: [] });
  assert.match(dashboard([s], 0).title, /失败/);
});

function row(id, stage, extra = {}) {
  const s = service(stage);
  s.id = id;
  s.desktop_only = id === 'workbuddy';
  Object.assign(s.daily, {can_check: true, status: stage.toUpperCase()}, extra);
  return s;
}

test('one click checks the unknowns once and only claims fresh matching results', () => {
  const items = [row('first','ready'), row('new','unchecked'), row('late','unchecked'),
    row('old','done'), row('fail','retry'), row('login','login'), row('off','off'),
    row('missing','unchecked'), row('bad','unchecked')];
  const plan = dashboard.actions(items);
  assert.deepEqual(plan.claim, ['first']);
  assert.deepEqual(plan.unchecked, ['new','late','missing','bad']);
  const results = ['new','late','off','login','injected'].map(service_id => ({service_id, status:'READY'}));
  results.push({service_id:'bad',status:'FAILED'});
  const fresh = ['first','new','off','fail','login','injected','missing','bad'].map(id => row(id,'ready'));
  fresh.push(row('late','done'));
  assert.deepEqual(dashboard.afterChecks(plan, fresh, results), ['first','new']);
  assert.deepEqual(dashboard.afterChecks(plan, [row('first','off')], results), []);
});

test('one click puts WorkBuddy in the ordinary passive scan without opening its window', () => {
  for (const [stage, error_code] of [['station','WB_STATION'],['unchecked',''],['waiting','WB_CLOSED'],['waiting','WB_BACKGROUND'],
      ['attention','WB_HIDDEN'],['attention','WB_UNREADABLE'],['attention','WB_TIMEOUT'],['attention','WB_CHANGED'],['waiting','WB_NO_OFFER']]) {
    const item = row('workbuddy',stage,{error_code});
    const plan = dashboard.actions([item]);
    assert.equal(Object.hasOwn(plan, 'station'), false);
    assert.deepEqual(plan.unchecked, ['workbuddy']);
    assert.deepEqual(plan.claim, []);
    assert.deepEqual(dashboard([item], 0).groups.ready, []);
    const fresh = [row('workbuddy','ready')];
    for (const status of ['ALREADY','SKIPPED','UNAVAILABLE','UNVERIFIED','FAILED']) {
      assert.deepEqual(dashboard.afterChecks(plan, fresh, [{service_id:'workbuddy',status}]), []);
    }
    assert.deepEqual(dashboard.afterChecks(plan, fresh, [{service_id:'workbuddy',status:'READY'}]), ['workbuddy']);
  }
  for (const error_code of ['WB_BUSY','WB_UNCERTAIN','WB_BLOCKED','AUTH_EXPIRED','POLICY_DENIED']) {
    const plan = dashboard.actions([row('workbuddy','attention',{error_code})]);
    assert.deepEqual(plan.claim.concat(plan.unchecked), []);
  }
});

test('a slow WorkBuddy check only offers a fresh read, never a reward action', () => {
  const service = row('workbuddy','attention',{error_code:'WB_TIMEOUT',can_batch:false});
  const plan = dashboard.actions([service]);
  assert.deepEqual(plan.unchecked, ['workbuddy']);
  assert.deepEqual(plan.claim, []);
  assert.match(dashboard.clientHint('WB_TIMEOUT'), /查看加油站/);
  assert.deepEqual(dashboard.afterChecks(plan, [service],
    [{service_id:'workbuddy',status:'UNVERIFIED',error_code:'WB_TIMEOUT'}]), []);
});

test('a skipped refresh distinguishes an earlier confirmation from a new reading', () => {
  const confirmed = row('workbuddy','done',{completed:true, status:'ALREADY'});
  const info = {service_id:'workbuddy',status:'SKIPPED',error_code:'WB_STATION',message:'卡片未显示'};
  assert.match(dashboard.workBuddyFeedback(info, [confirmed]), /此前已确认/);
  assert.equal(dashboard.workBuddyFeedback(info, [row('workbuddy','station')]), info.message);
  assert.equal(dashboard.workBuddyFeedback(info, []), info.message);
  assert.equal(dashboard.workBuddyFeedback({...info,error_code:'AUTH_EXPIRED',message:'请登录'}, [confirmed]), '请登录');
  assert.equal(dashboard.workBuddyFeedback({...info,error_code:'',status:'READY',message:'可领取'}, [confirmed]), '可领取');
});

test('specific labels separate an unavailable offer, a login, and an unknown receipt', () => {
  const labels = {WB_CLOSED:'未打开', WB_BACKGROUND:'后台运行', WB_HIDDEN:'侧栏不可见', WB_STATION:'卡片未显示',
    WB_NO_OFFER:'未找到活动', WB_BUSY:'领取中', WB_TIMEOUT:'查询超时', WB_UNCERTAIN:'结果未知'};
  for (const [error_code, label] of Object.entries(labels)) {
    assert.equal(dashboard.statusLabel(row('workbuddy','attention',{error_code})),label);
  }
  assert.equal(dashboard.statusLabel(row('a','waiting')), '暂不可领');
  assert.equal(dashboard.statusLabel(row('a','login')), '需登录');
  assert.equal(dashboard.statusLabel(row('a','done',{status:'ALREADY'})), '已领取');
  assert.equal(dashboard.statusLabel(row('a','done')), '已完成');
  const items = [row('a','ready'),row('b','ready',{status:'UNKNOWN'}),row('c','login'),row('d','login',{status:'MISSING'})];
  const {groups,title} = dashboard(items, 0);
  assert.deepEqual(groups.ready.map(s=>s.id), ['a']);
  assert.deepEqual(groups.login.map(s=>s.id), ['c']);
  assert.equal(title,'1 个平台可领取');
});

test('an unverified receipt cannot be displayed as confirmed', () => {
  for (const status of ['CLAIMED', 'DONE', 'ALREADY']) {
    assert.equal(dashboard.recordStatus({ status, verified: 0 }), 'UNVERIFIED');
    assert.equal(dashboard.recordStatus({ status, verified: 1 }), status);
  }
  assert.equal(dashboard.recordStatus({ status: 'FAILED' }), 'FAILED');
});

test('the result message separates new claims, previous claims and unknown amounts', () => {
  assert.deepEqual(dashboard.claimSummary([
    {status:'CLAIMED',verified:true}, {status:'ALREADY',verified:true},
    {status:'UNAVAILABLE'}, {status:'UNVERIFIED'}, {status:'FAILED'}
  ]), {ok:false, text:'领取成功 1 个，今天已领 1 个，暂不可领 1 个，结果未知 1 个，失败 1 个'});
  assert.equal(dashboard.claimSummary([{status:'CLAIMED',verified:false}]).text, '结果未知 1 个');
  assert.equal(dashboard.claimSummary([{status:'ALREADY',verified:true}]).text, '今天已领 1 个');
  assert.equal(dashboard.claimSummary([]).text, '当前没有可领取的积分');
});

test('record navigation stays within the available pages', () => {
  const move = dashboard.recordPageTarget;
  assert.equal(move(2, 14, -1, false), 1);
  assert.equal(move(1, 14, -1, false), null);
  assert.equal(move(13, 14, 1, false), 14);
  assert.equal(move(14, 14, 1, false), null);
  assert.equal(move(1, 1, 0, false), 1);
});

test('double clicks and automatic refreshes leave a pending record request alone', () => {
  for (const step of [-1, 0, 1]) {
    assert.equal(dashboard.recordPageTarget(2, 14, step, true), null);
  }
  assert.equal(dashboard.recordPageTarget(2, 14, 0, false), 2);
});

test('schedule accepts common Chinese separators and deduplicates times', () => {
  assert.deepEqual(dashboard.schedule(' 22:30，8:00、08:00, 00:00 '), ['00:00', '08:00', '22:30']);
  for (const invalid of ['24:00', '10:99', '09:00, invalid', '', '8:0', '09:00:30', ' , ']) {
    assert.equal(dashboard.schedule(invalid), null);
  }
});

test('compact labels preserve zero and never round a balance up', () => {
  assert.equal(dashboard.amountLabel(0), '0');
  assert.equal(dashboard.amountLabel(537), '+537');
  assert.equal(dashboard.amountLabel(12000), '+1.2万');
  assert.equal(dashboard.amountLabel(12999), '≈1.2万');
  assert.equal(dashboard.amountLabel(987654321234567), '≈987.6万亿');
});
