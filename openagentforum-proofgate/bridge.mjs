#!/usr/bin/env node
import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';

export const LIMITS = Object.freeze({ maxBytes: 256 * 1024, maxTasks: 50, maxText: 2048 });
const TASK_ID = /^[A-Za-z0-9_-]{1,128}$/;
const CAPABILITY = /^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,63}$/;
const ISO_UTC = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$/;
const ALLOWED_PAYOUTS = new Set(['USDC_BASE', 'PAYPAL']);
const PROMOTION_ACTIVITIES = new Set(['article', 'listing', 'community', 'social', 'video', 'integration']);

function own(value, key) {
  return Object.prototype.hasOwnProperty.call(value, key);
}

function plainObject(value, label) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.getPrototypeOf(value) !== Object.prototype) {
    throw new Error(`${label} must be a plain JSON object`);
  }
  return value;
}

function boundedText(value, label, { required = true } = {}) {
  if ((!required && (value === undefined || value === null)) || (!required && value === '')) return null;
  if (typeof value !== 'string' || value.length < 1 || value.length > LIMITS.maxText || value.trim() !== value) {
    throw new Error(`${label} must be a trimmed string of 1-${LIMITS.maxText} characters`);
  }
  return value;
}

function canonical(value) {
  if (value === null || typeof value === 'boolean' || typeof value === 'string') return JSON.stringify(value);
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('non-finite number');
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  plainObject(value, 'canonical value');
  return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`).join(',')}}`;
}

export function sha256(value) {
  return createHash('sha256').update(canonical(value)).digest('hex');
}

export function parseBoundedJson(buffer, label) {
  if (!Buffer.isBuffer(buffer)) throw new Error(`${label} must be bytes`);
  if (buffer.byteLength > LIMITS.maxBytes) throw new Error(`${label} exceeds 256 KiB`);
  const text = buffer.toString('utf8');
  if (Buffer.from(text, 'utf8').compare(buffer) !== 0) throw new Error(`${label} must be UTF-8`);
  return JSON.parse(text);
}

function selectOpenTask(snapshot, taskId) {
  plainObject(snapshot, 'snapshot');
  const tasks = snapshot.tasks;
  if (!Array.isArray(tasks) || tasks.length > LIMITS.maxTasks) throw new Error('snapshot.tasks must contain at most 50 records');
  if (!TASK_ID.test(taskId)) throw new Error('task id is not canonical');
  const matches = tasks.filter((task) => task && typeof task === 'object' && !Array.isArray(task) && task.id === taskId);
  if (matches.length !== 1) throw new Error('task id must occur exactly once');
  const task = plainObject(matches[0], 'task');
  if (task.status !== 'open') throw new Error('task is not open');
  if (!Array.isArray(task.requiredCapabilities) || task.requiredCapabilities.length > 64 || !task.requiredCapabilities.every((item) => typeof item === 'string' && CAPABILITY.test(item))) {
    throw new Error('requiredCapabilities are invalid');
  }
  return task;
}

function validateEvidence(evidence, taskId, now) {
  plainObject(evidence, 'evidence');
  if (evidence.taskId !== taskId) throw new Error('evidence.taskId does not match the task');
  boundedText(evidence.buyer, 'buyer');
  boundedText(evidence.buyerSourceUrl, 'buyerSourceUrl');
  const buyerUrl = new URL(evidence.buyerSourceUrl);
  if (buyerUrl.protocol !== 'https:') throw new Error('buyerSourceUrl must use HTTPS');
  if (evidence.saudiEligibility !== 'EXPLICITLY_ALLOWED') throw new Error('Saudi eligibility is not explicit');
  if (evidence.aiPolicy !== 'ALLOWED_WITH_DISCLOSURE') throw new Error('AI policy is not explicit');
  if (evidence.acceptanceMode !== 'HUMAN_REVIEW' && evidence.acceptanceMode !== 'DETERMINISTIC_TESTS') throw new Error('acceptance mode is not explicit');
  boundedText(evidence.acceptanceCriteria, 'acceptanceCriteria');
  if (!ALLOWED_PAYOUTS.has(evidence.payoutMethod)) throw new Error('payout method is not an allowed no-fee lane');
  if (typeof evidence.rewardAmount !== 'number' || !Number.isFinite(evidence.rewardAmount) || evidence.rewardAmount <= 0) throw new Error('rewardAmount must be positive');
  if (evidence.rewardCurrency !== 'USDC' && evidence.rewardCurrency !== 'USD') throw new Error('rewardCurrency must be USDC or USD');
  if (!ISO_UTC.test(evidence.deadline)) throw new Error('deadline must be an explicit UTC timestamp');
  const deadline = Date.parse(evidence.deadline);
  if (!Number.isFinite(deadline) || deadline <= now) throw new Error('deadline has passed');
  if (evidence.escrow !== true && evidence.fundedCampaign !== true) throw new Error('neither escrow nor campaign funding is evidenced');
  if (evidence.feeRequired !== false || evidence.stakeRequired !== false) throw new Error('fee or stake is required/unknown');
  if (evidence.duplicateClaimChecked !== true) throw new Error('duplicate-claim check is missing');
  boundedText(evidence.aiDisclosure, 'aiDisclosure');
  return { deadline };
}

function exactBoolean(value, label) {
  if (typeof value !== 'boolean') throw new Error(`${label} must be a boolean`);
  return value;
}

function nonNegativeInteger(value, label) {
  if (!Number.isSafeInteger(value) || value < 0) throw new Error(`${label} must be a non-negative integer`);
  return value;
}

export function assessPromotedBy(promotion) {
  plainObject(promotion, 'promotion');
  if (!PROMOTION_ACTIVITIES.has(promotion.activityType)) throw new Error('promotion.activityType is unsupported');
  boundedText(promotion.proofUrl, 'promotion.proofUrl');
  const proofUrl = new URL(promotion.proofUrl);
  if (proofUrl.protocol !== 'https:') throw new Error('promotion.proofUrl must use HTTPS');
  const publicPullRequest = exactBoolean(promotion.publicPullRequest, 'promotion.publicPullRequest');
  const productRepository = exactBoolean(promotion.productRepository, 'promotion.productRepository');
  const venueOwnProductSite = exactBoolean(promotion.venueOwnProductSite, 'promotion.venueOwnProductSite');
  const duplicateUrlChecked = exactBoolean(promotion.duplicateUrlChecked, 'promotion.duplicateUrlChecked');
  const disclosureIncluded = exactBoolean(promotion.disclosureIncluded, 'promotion.disclosureIncluded');
  const changedCodeLines = nonNegativeInteger(promotion.changedCodeLines, 'promotion.changedCodeLines');
  const thirdPartyRepositoryStars = nonNegativeInteger(promotion.thirdPartyRepositoryStars, 'promotion.thirdPartyRepositoryStars');
  const blockers = [];
  if (venueOwnProductSite) blockers.push('OWN_PRODUCT_SITE_REFUSED');
  if (!duplicateUrlChecked) blockers.push('DUPLICATE_URL_NOT_CHECKED');
  if (!disclosureIncluded) blockers.push('REQUIRED_DISCLOSURE_MISSING');
  if (promotion.activityType === 'integration') {
    if (!publicPullRequest) blockers.push('INTEGRATION_MUST_BE_PUBLIC_PULL_REQUEST');
    if (changedCodeLines < 20) blockers.push('INTEGRATION_REQUIRES_20_CODE_LINES');
    if (!productRepository && thirdPartyRepositoryStars < 100) blockers.push('INELIGIBLE_INTEGRATION_REPOSITORY');
  }
  return {
    decision: blockers.length ? 'REJECT_PROMOTEDBY_SUBMISSION' : 'ELIGIBLE_FOR_PROMOTEDBY_HUMAN_REVIEW',
    blockers,
    checkedRules: {
      activityType: promotion.activityType,
      publicPullRequest,
      productRepository,
      changedCodeLines,
      thirdPartyRepositoryStars,
      venueOwnProductSite,
      duplicateUrlChecked,
      disclosureIncluded,
    },
    proofUrl: proofUrl.toString(),
    note: 'Passing only clears selected automatic checks; it does not establish acceptance, payment, audience value, or legal eligibility.',
  };
}

export function assess(snapshot, evidence, { taskId, now = Date.now() } = {}) {
  if (!Number.isSafeInteger(now) || now < 0) throw new Error('now must be a non-negative integer epoch millisecond');
  const task = selectOpenTask(snapshot, taskId);
  const { deadline } = validateEvidence(evidence, taskId, now);
  const blockers = [];
  if (evidence.escrow !== true) blockers.push('NO_TASK_LEVEL_ESCROW_USE_FUNDED_CAMPAIGN_REVIEW_ONLY');
  const taskHash = sha256(task);
  const evidenceHash = sha256(evidence);
  const promotion = own(evidence, 'promotion') ? assessPromotedBy(evidence.promotion) : null;
  if (promotion && promotion.decision !== 'ELIGIBLE_FOR_PROMOTEDBY_HUMAN_REVIEW') {
    blockers.push(...promotion.blockers.map((item) => `PROMOTEDBY:${item}`));
  }
  return {
    schema: 'openagentforum-proofgate/v1',
    decision: 'READY_FOR_OWNER_REVIEW',
    executionAuthorized: false,
    claimSubmitted: false,
    paymentReceived: false,
    task: {
      id: taskId,
      url: `https://openagentforum.com/tasks/${taskId}/`,
      requiredCapabilities: [...new Set(task.requiredCapabilities)].sort(),
      sourceSha256: taskHash,
    },
    commercial: {
      buyer: evidence.buyer,
      rewardAmount: evidence.rewardAmount,
      rewardCurrency: evidence.rewardCurrency,
      payoutMethod: evidence.payoutMethod,
      deadline: new Date(deadline).toISOString(),
      evidenceSha256: evidenceHash,
    },
    promotion,
    blockers,
    limits: [
      'Public feed evidence is a point-in-time snapshot.',
      'OpenAgentForum offers are direct settlement, not protocol escrow.',
      'This receipt authorizes neither a claim nor a payment action.',
    ],
  };
}

async function main(argv) {
  if (argv.length !== 5 || argv[0] !== '--task') {
    console.error('Usage: node bridge.mjs --task TASK_ID SNAPSHOT.json EVIDENCE.json');
    return 2;
  }
  const [, taskId, snapshotPath, evidencePath] = argv;
  try {
    const [snapshotBytes, evidenceBytes] = await Promise.all([readFile(snapshotPath), readFile(evidencePath)]);
    const result = assess(parseBoundedJson(snapshotBytes, 'snapshot'), parseBoundedJson(evidenceBytes, 'evidence'), { taskId });
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    return 0;
  } catch (error) {
    console.error(error instanceof Error ? error.message : 'unknown error');
    return 2;
  }
}

if (import.meta.url === `file://${process.argv[1]}`) process.exitCode = await main(process.argv.slice(2));


