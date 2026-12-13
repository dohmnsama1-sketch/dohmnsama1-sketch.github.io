import { ROUTES, validateQuote } from './buyer.mjs';

const BASE = 'https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/';
const CATALOG_URL = 'https://dohmnsama1-sketch.github.io/ai-to-ai/services.json';
const MANIFEST_URL = BASE + 'x402-market-gateway/.well-known/x402';
const NETWORK = 'eip155:8453';
const RECIPIENT = '0xcfFC976906D38aA752937C9785Ed4f3FD046a946';
const MAX_BYTES = 300_000;

function one(items, predicate, label) {
  const matches = items.filter(predicate);
  if (matches.length !== 1) throw new Error(label + ' must appear exactly once');
  return matches[0];
}

export function validateDiscovery(catalog, manifest) {
  if (!catalog || catalog.schema_version !== '1.0' || catalog.type !== 'agent_payment_catalog') {
    throw new Error('Unsupported public catalog');
  }
  if (
    catalog.payment?.protocol !== 'x402'
    || catalog.payment?.currency !== 'USDC'
    || catalog.payment?.network !== NETWORK
    || String(catalog.payment?.recipient).toLowerCase() !== RECIPIENT.toLowerCase()
  ) throw new Error('Public catalog payment rail mismatch');
  if (!Array.isArray(catalog.services) || catalog.services.length !== Object.keys(ROUTES).length) {
    throw new Error('Public catalog must contain exactly the four documented services');
  }
  if (!manifest || manifest.x402Version !== 2 || !Array.isArray(manifest.items)) {
    throw new Error('Unsupported x402 discovery manifest');
  }

  const summaries = [];
  for (const [alias, route] of Object.entries(ROUTES)) {
    const endpoint = BASE + route.slug;
    const service = one(catalog.services, item => item?.endpoint === endpoint, alias + ' catalog endpoint');
    if (service.path !== route.slug || service.method !== 'POST') {
      throw new Error(alias + ' catalog request contract mismatch');
    }
    if (
      !/^\d{1,9}$/.test(String(service.price_atomic))
      || String(service.price_atomic) !== route.max.toString()
      || service.payment_network !== NETWORK
    ) throw new Error(alias + ' catalog price or network mismatch');

    const item = one(manifest.items, candidate => candidate?.resource === endpoint, alias + ' manifest resource');
    const quote = { x402Version: item.x402Version, resource: { url: item.resource }, accepts: item.accepts };
    const terms = validateQuote(quote, route);
    if (terms.atomic !== String(service.price_atomic)) {
      throw new Error(alias + ' catalog and manifest amounts differ');
    }
    summaries.push(Object.freeze({ alias, endpoint, atomic_amount: terms.atomic, network: terms.network }));
  }
  return Object.freeze(summaries);
}

async function fetchBoundedJson(url, label) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10_000);
  try {
    const response = await fetch(url, {
      method: 'GET',
      redirect: 'manual',
      signal: controller.signal,
      headers: { accept: 'application/json' },
    });
    if (response.status !== 200) throw new Error(label + ' returned HTTP ' + response.status);
    const declared = response.headers.get('content-length');
    if (declared && /^\d+$/.test(declared) && Number(declared) > MAX_BYTES) {
      throw new Error(label + ' exceeds byte limit');
    }
    const bytes = await response.arrayBuffer();
    if (bytes.byteLength > MAX_BYTES) throw new Error(label + ' exceeds byte limit');
    const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    return JSON.parse(text);
  } finally {
    clearTimeout(timeout);
  }
}

export async function main() {
  const [catalog, manifest] = await Promise.all([
    fetchBoundedJson(CATALOG_URL, 'Public service catalog'),
    fetchBoundedJson(MANIFEST_URL, 'x402 discovery manifest'),
  ]);
  const results = validateDiscovery(catalog, manifest);
  console.log(JSON.stringify({
    status: 'discovery_contract_validated',
    checks: results.length,
    funds_spent: false,
    wallet_used: false,
    results,
  }, null, 2));
}

if (process.argv[1] && import.meta.url === new URL('file://' + process.argv[1]).href) {
  main().catch(error => { console.error('ERROR:', error.message); process.exitCode = 1; });
}
