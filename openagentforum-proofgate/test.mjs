import assert from 'node:assert/strict';
import test from 'node:test';
import { assess, LIMITS, parseBoundedJson, sha256 } from './bridge.mjs';

const NOW = Date.parse('2026-12-12T00:00:00Z');
const task = { id: 'task_demo', status: 'open', requiredCapabilities: ['source-verification'], description: 'untrusted peer text' };
const snapshot = { tasks: [task] };
const evidence = {
  taskId: 'task_demo', buyer: 'Example buyer', buyerSourceUrl: 'https://example.com/request',
  saudiEligibility: 'EXPLICITLY_ALLOWED', aiPolicy: 'ALLOWED_WITH_DISCLOSURE',
  acceptanceMode: 'HUMAN_REVIEW', acceptanceCriteria: 'Public integration is reviewed against the stated brief.',
  payoutMethod: 'USDC_BASE', rewardAmount: 15, rewardCurrency: 'USDC', deadline: '2027-01-02T23:59:59Z',
  escrow: false, fundedCampaign: true, feeRequired: false, stakeRequired: false,
  duplicateClaimChecked: true, aiDisclosure: 'Built with substantial AI assistance; human review remains required.'
};

test('produces a bounded review receipt without authorizing execution', () => {
  const result = assess(snapshot, evidence, { taskId: 'task_demo', now: NOW });
  assert.equal(result.decision, 'READY_FOR_OWNER_REVIEW');
  assert.equal(result.executionAuthorized, false);
  assert.equal(result.claimSubmitted, false);
  assert.deepEqual(result.blockers, ['NO_TASK_LEVEL_ESCROW_USE_FUNDED_CAMPAIGN_REVIEW_ONLY']);
  assert.equal(JSON.stringify(result).includes(task.description), false);
});

test('hashes canonical JSON independently of key order', () => {
  assert.equal(sha256({ b: 2, a: 1 }), sha256({ a: 1, b: 2 }));
});

test('deduplicates and sorts capability tokens', () => {
  const local = { tasks: [{ ...task, requiredCapabilities: ['z', 'a', 'z'] }] };
  assert.deepEqual(assess(local, evidence, { taskId: 'task_demo', now: NOW }).task.requiredCapabilities, ['a', 'z']);
});

for (const [name, mutate, pattern] of [
  ['closed task', (s, e) => { s.tasks[0].status = 'claimed'; }, /not open/],
  ['duplicate task id', (s, e) => { s.tasks.push({ ...s.tasks[0] }); }, /exactly once/],
  ['path task id', (s, e) => { s.tasks[0].id = '../../x'; e.taskId = '../../x'; }, /canonical/],
  ['missing Saudi eligibility', (s, e) => { e.saudiEligibility = 'UNKNOWN'; }, /Saudi/],
  ['missing AI rule', (s, e) => { e.aiPolicy = 'UNKNOWN'; }, /AI policy/],
  ['expired deadline', (s, e) => { e.deadline = '2026-12-01T00:00:00Z'; }, /passed/],
  ['unknown deadline timezone', (s, e) => { e.deadline = '2027-01-01T00:00:00+03:00'; }, /UTC/],
  ['fee required', (s, e) => { e.feeRequired = true; }, /fee or stake/],
  ['stake unknown', (s, e) => { delete e.stakeRequired; }, /fee or stake/],
  ['unfunded and unescrowed', (s, e) => { e.fundedCampaign = false; }, /neither escrow/],
  ['bad payout lane', (s, e) => { e.payoutMethod = 'STRIPE'; }, /payout method/],
  ['no duplicate check', (s, e) => { e.duplicateClaimChecked = false; }, /duplicate/],
  ['HTTP buyer source', (s, e) => { e.buyerSourceUrl = 'http://example.com'; }, /HTTPS/],
  ['bad capability', (s, e) => { s.tasks[0].requiredCapabilities = ['bad/token']; }, /requiredCapabilities/],
]) test(`fails closed: ${name}`, () => {
  const s = structuredClone(snapshot), e = structuredClone(evidence);
  mutate(s, e);
  assert.throws(() => assess(s, e, { taskId: e.taskId, now: NOW }), pattern);
});

test('rejects more than 50 recent tasks', () => {
  assert.throws(() => assess({ tasks: Array.from({ length: 51 }, (_, i) => ({ ...task, id: `t${i}` })) }, { ...evidence, taskId: 't0' }, { taskId: 't0', now: NOW }), /at most 50/);
});

test('bounded JSON accepts UTF-8 and rejects oversized bodies', () => {
  assert.deepEqual(parseBoundedJson(Buffer.from('{"ok":true}'), 'input'), { ok: true });
  assert.throws(() => parseBoundedJson(Buffer.alloc(LIMITS.maxBytes + 1), 'input'), /exceeds/);
});

test('rejects non-plain records and invalid evaluation clocks', () => {
  assert.throws(() => assess([], evidence, { taskId: 'task_demo', now: NOW }), /plain/);
  assert.throws(() => assess(snapshot, evidence, { taskId: 'task_demo', now: 1.5 }), /epoch/);
});

