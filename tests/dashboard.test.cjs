const { test } = require('node:test');
const assert = require('node:assert/strict');
const dashboard = require('../signpilot/web/dashboard.js');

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
  assert.equal(board.title, '暂无可领任务');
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
  assert.match(dashboard([s], 0).title, /待重试/);
});

test('an unverified receipt cannot be displayed as confirmed', () => {
  for (const status of ['CLAIMED', 'DONE', 'ALREADY']) {
    assert.equal(dashboard.recordStatus({ status, verified: 0 }), 'UNVERIFIED');
    assert.equal(dashboard.recordStatus({ status, verified: 1 }), status);
  }
  assert.equal(dashboard.recordStatus({ status: 'FAILED' }), 'FAILED');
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
