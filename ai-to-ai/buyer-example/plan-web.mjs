/**
 * Plan DOHMAN x402 web evidence calls. No POST, wallet, model invocation or signing.
 * Only the operator defines the catalog and total budget. The model selects IDs.
 */
import { open } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { checkedChallenge, quoteFromHeadersOrBody, validateQuote, ROUTES } from './buyer.mjs';

const PRICE = 2000;
const LIMIT = 64 * 1024;
const ENDPOINT = 'https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/' + ROUTES.web.slug;
const validId = x => typeof x === 'string' && /^[A-Za-z0-9_-]{1,48}$/.test(x);
const fail = msg => { throw new Error(msg); };

// Reject ambiguous spellings rather than merging two potentially different pages.
// Syntax only: this is not a DNS, access, privacy, robots or SSRF decision.
function publicPath(raw) {
  if (typeof raw !== 'string' || raw.length > 1800 ||
      !/^https:\/\/[a-z0-9.-]+\/[a-zA-Z0-9_./~-]*$/.test(raw)) return false;
  let u;
  try { u = new URL(raw); } catch { return false; }
  const labels = u.hostname.split('.');
  return u.href === raw && u.hostname.length <= 253 && labels.length >= 2 &&
    labels.every(s => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(s)) &&
    /^[a-z]{2,63}$/.test(labels.at(-1)) &&
    !/^(local|localhost|internal|lan|home|arpa|invalid|test|example|onion)$/.test(labels.at(-1));
}

export const selectionSchema = {
  type: 'object', additionalProperties: false, required: ['ids'],
  properties: {ids: {type: 'array', minItems: 1, maxItems: 120,
    items: {type: 'string', pattern: '^[A-Za-z0-9_-]{1,48}$'}}}
};

export function planWeb(selection, catalog, cap) {
  if (!Number.isSafeInteger(cap) || cap < 0) fail('Use a nonnegative integer micro-USDC budget.');
  if (!Array.isArray(catalog) || !catalog.length || catalog.length > 120) fail('Expected 1-120 catalog rows.');
  const byId = new Map();
  for (const row of catalog) {
    if (!row || Object.keys(row).length !== 2 || !Object.hasOwn(row, 'id') ||
        !Object.hasOwn(row, 'url') || !validId(row.id) || !publicPath(row.url) || byId.has(row.id))
      fail('Invalid catalog: use unique IDs and plain canonical HTTPS paths.');
    byId.set(row.id, row.url);
  }
  if (!selection || !Object.hasOwn(selection, 'ids') || Object.keys(selection).length !== 1 ||
      !Array.isArray(selection.ids) || !selection.ids.length || selection.ids.length > 120)
    fail('Expected only ids, an array of 1-120 selections.');
  const offsets = new Map();
  const citationMap = [];
  for (const id of selection.ids) {
    if (!validId(id) || !byId.has(id)) fail('A selection is not in the approved catalog.');
    const url = byId.get(id);
    if (!offsets.has(url)) offsets.set(url, offsets.size);
    const index = offsets.get(url);
    citationMap.push({id, batch: Math.floor(index / 3), item: index % 3});
  }
  const urls = [...offsets.keys()];
  const calls = Math.ceil(urls.length / 3);
  const total = PRICE * calls;
  const within = total <= cap;
  const result = {
    status: within ? 'review_only' : 'over_budget', quote: 'offline_assumption',
    selections: citationMap.length, unique_urls: urls.length, calls,
    per_call_micro_usdc: PRICE, total_micro_usdc: total, cap_micro_usdc: cap,
    payment_authorized: false, batches: [], citation_map: []
  };
  if (!within) return result;
  result.citation_map = citationMap;
  for (let i = 0; i < urls.length; i += 3)
    result.batches.push({urls: urls.slice(i, i + 3), respect_robots: true});
  return result;
}

// No catalog or selected ID can reach this GET. Do not inject a paying fetch.
export async function verifyPrice(fetcher = globalThis.fetch) {
  const res = await fetcher(ENDPOINT, {
    method: 'GET', redirect: 'error', credentials: 'omit',
    headers: {accept: 'application/json'}, signal: AbortSignal.timeout(9000)
  });
  const checked = await checkedChallenge(res, ROUTES.web, String(PRICE));
  const header = checked.headers.get('payment-required');
  const body = await checked.json();
  const offers = header ? [body, quoteFromHeadersOrBody(header, null)] : [body];
  // A planning quote is useful only while batching still works as documented.
  for (const offer of offers) {
    const terms = validateQuote(offer, ROUTES.web);
    const shape = offer.extensions?.bazaar?.schema?.properties?.input?.properties;
    const fields = shape?.body?.properties;
    if (terms.atomic !== String(PRICE) || shape?.method?.const !== 'POST' ||
        fields?.urls?.type !== 'array' || fields.urls.minItems !== 1 || fields.urls.maxItems !== 3 ||
        fields?.respect_robots?.type !== 'boolean') fail('Web price or batch contract changed.');
  }
  return validateQuote(offers[0], ROUTES.web);
}

async function readJson(path) {
  const file = await open(path, 'r');
  try {
    const info = await file.stat();
    if (!info.isFile() || info.size < 1 || info.size > LIMIT) fail('Input size.');
    const bytes = Buffer.alloc(info.size + 1);
    let used = 0;
    while (used < bytes.length) {
      const {bytesRead} = await file.read(bytes, used, bytes.length - used, used);
      if (!bytesRead) break;
      used += bytesRead;
    }
    if (used !== info.size) fail('Input changed.');
    return JSON.parse(new TextDecoder('utf-8', {fatal: true}).decode(bytes.subarray(0, used)));
  } finally { await file.close(); }
}

export async function runPlanner(argv, fetcher = globalThis.fetch) {
  const [sources, picks, budget, flag] = argv;
  if (argv.length === 1 && sources === '--schema') return selectionSchema;
  if (![3,4].includes(argv.length) || (argv.length === 4 && flag !== '--quote') ||
      typeof budget !== 'string' || !/^(0|[1-9][0-9]{0,14})$/.test(budget))
    fail('Usage: node plan-web.mjs catalog.json picks.json CAP_MICRO_USDC [--quote] | --schema');
  let catalog, selection;
  try {
    catalog = await readJson(sources);
    selection = await readJson(picks);
  } catch { fail('Expected two readable, stable UTF-8 JSON files, each 1-65536 bytes.'); }
  const result = planWeb(selection, catalog, Number(budget));
  if (flag && result.status === 'review_only') {
    try { await verifyPrice(fetcher); }
    catch { fail('Live quote not verified. Stop and review the web route.'); }
    result.quote = 'unsigned_402_price_checked';
  }
  return result;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  runPlanner(process.argv.slice(2)).then(result => {
    console.log(JSON.stringify(result, null, 2));
    if (result.status === 'over_budget') process.exitCode = 2;
  }).catch(err => { console.error(err.message); process.exitCode = 1; });
}
