import { verifyPrice } from './plan-web.mjs';
import { ROUTES, quoteFromHeadersOrBody, readBoundedJson, validateQuote } from './buyer.mjs';

const BASE = 'https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/';
const TIMEOUT_MS = 10_000;

async function validateLiveQuote(alias, route) {
  const url = BASE + route.slug;
  if (alias === 'web') {
    const terms = await verifyPrice();
    return Object.freeze({
      alias,
      resource: url,
      atomic_amount: terms.atomic,
      price_usdc: terms.usd,
      network: terms.network,
    });
  }
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    const response = await fetch(url, {
      method: 'GET',
      redirect: 'manual',
      signal: controller.signal,
      headers: { accept: 'application/json' },
    });
    if (response.status !== 402) {
      throw new Error(alias + ': expected unsigned HTTP 402, got ' + response.status);
    }
    const body = await readBoundedJson(response, 40_000, alias + ' payment quote').catch(() => null);
    const quote = quoteFromHeadersOrBody(response.headers.get('payment-required'), body);
    const terms = validateQuote(quote, route);
    return Object.freeze({
      alias,
      resource: url,
      atomic_amount: terms.atomic,
      price_usdc: terms.usd,
      network: terms.network,
    });
  } finally {
    clearTimeout(timeout);
  }
}

const results = [];
for (const [alias, route] of Object.entries(ROUTES)) {
  results.push(await validateLiveQuote(alias, route));
}

console.log(JSON.stringify({
  status: 'live_unsigned_quotes_validated',
  checks: results.length,
  funds_spent: false,
  wallet_used: false,
  results,
}, null, 2));
