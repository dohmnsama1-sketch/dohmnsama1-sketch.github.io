import test from 'node:test';
import assert from 'node:assert/strict';
import { ROUTES } from './buyer.mjs';
import { validateDiscovery } from './discovery-contract.mjs';

const BASE = 'https://tutevpsjeewjulryvvdo.supabase.co/functions/v1/';
const RECIPIENT = '0xcfFC976906D38aA752937C9785Ed4f3FD046a946';
const ASSET = '0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913';
const clone = value => JSON.parse(JSON.stringify(value));

function fixtures() {
  const services = [], items = [];
  for (const [alias, route] of Object.entries(ROUTES)) {
    const endpoint = BASE + route.slug;
    services.push({ id: alias, endpoint, path: route.slug, method: 'POST', price_atomic: route.max.toString(), payment_network: 'eip155:8453' });
    items.push({ resource: endpoint, x402Version: 2, accepts: [{ scheme: 'exact', network: 'eip155:8453', amount: route.max.toString(), asset: ASSET, payTo: RECIPIENT }] });
  }
  return {
    catalog: { schema_version: '1.0', type: 'agent_payment_catalog', payment: { protocol: 'x402', currency: 'USDC', network: 'eip155:8453', recipient: RECIPIENT }, services },
    manifest: { x402Version: 2, items },
  };
}

test('accepts four consistent discovery contracts', () => {
  const { catalog, manifest } = fixtures();
  assert.equal(validateDiscovery(catalog, manifest).length, 4);
});
test('rejects wrong catalog recipient', () => {
  const { catalog, manifest } = fixtures(); catalog.payment.recipient = '0x' + '0'.repeat(40);
  assert.throws(() => validateDiscovery(catalog, manifest), /payment rail mismatch/);
});
test('rejects missing catalog route', () => {
  const { catalog, manifest } = fixtures(); catalog.services.pop();
  assert.throws(() => validateDiscovery(catalog, manifest), /exactly the four/);
});
test('rejects duplicate manifest resource', () => {
  const { catalog, manifest } = fixtures(); manifest.items.push(clone(manifest.items[0]));
  assert.throws(() => validateDiscovery(catalog, manifest), /exactly once/);
});
test('rejects catalog price drift', () => {
  const { catalog, manifest } = fixtures(); catalog.services[0].price_atomic = '999';
  assert.throws(() => validateDiscovery(catalog, manifest), /price or network mismatch/);
});
test('rejects manifest price drift', () => {
  const { catalog, manifest } = fixtures(); manifest.items[0].accepts[0].amount = '999';
  assert.throws(() => validateDiscovery(catalog, manifest), /catalog and manifest amounts differ/);
});
test('rejects wrong catalog method', () => {
  const { catalog, manifest } = fixtures(); catalog.services[0].method = 'GET';
  assert.throws(() => validateDiscovery(catalog, manifest), /request contract mismatch/);
});
test('rejects manifest settlement-rail drift', () => {
  const { catalog, manifest } = fixtures(); manifest.items[0].accepts[0].network = 'eip155:1';
  assert.throws(() => validateDiscovery(catalog, manifest), /settlement rail mismatch/);
});
