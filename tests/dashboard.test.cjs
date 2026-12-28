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
  assert.equal(board.title, '今日待办 1 项');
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
