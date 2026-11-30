// Integration check for replicated deployments: ordering, stock concurrency and authorization.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';

const gatewayFetch = process.env.GATEWAY_HOST
  ? (await import('./fetch-ingress.mjs')).fetchIngress
  : fetch;
const base = (process.env.GATEWAY_URL ?? 'http://localhost:8080').replace(/\/$/, '');
const headers = { 'Content-Type': 'application/json' };
async function api(method, path, body, token) {
  const response = await gatewayFetch(base + path, { method, headers: { ...headers, ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(15000) });
  const text = await response.text();
  let value; try { value = JSON.parse(text); } catch { value = text; }
  return { status: response.status, body: value };
}
async function poll(check, message) {
  for (let i = 0; i < 80; i++) { if (await check()) return; await new Promise(resolve => setTimeout(resolve, 250)); }
  throw new Error(message);
}
const email = `replicas-${randomUUID()}@example.com`, password = 'SenhaSegura123';
assert.equal((await api('POST', '/api/v1/auth/register', { name: 'Teste de réplicas', email, password })).status, 201);
const login = await api('POST', '/api/v1/auth/login', { email, password });
assert.equal(login.status, 200); const token = login.body.accessToken;
const created = await api('POST', '/api/v1/products', { name: 'Produto inicial', price: 9.99, active: true }, token);
assert.equal(created.status, 201); const id = created.body.id;
for (let i = 0; i < 12; i++) {
  const changed = await api('PUT', '/api/v1/products/' + id, { name: `Versão ${i}`, description: null, price: 9.99, active: true }, token);
  assert.equal(changed.status, 200, JSON.stringify(changed.body));
}
await poll(async () => { const result = await api('GET', '/api/v1/products?id=' + id, undefined, token); return result.status === 200 && result.body[0]?.name === 'Versão 11'; }, 'Projeção de produto não convergiu para a última versão');
assert.equal((await api('POST', '/api/v1/inventory', { productId: id, quantity: 40 }, token)).status, 200);
const orders = await Promise.all(Array.from({ length: 10 }, () => api('POST', '/api/v1/orders', { productId: id, quantity: 1 }, token)));
for (const result of orders) assert.equal(result.status, 201, JSON.stringify(result.body));
assert.equal(new Set(orders.map(result => result.body.id)).size, 10);
await poll(async () => { const result = await api('GET', '/api/v1/inventory/' + id, undefined, token); return result.status === 200 && result.body.availableQuantity === 30; }, 'Saldo projetado incorreto após 10 pedidos concorrentes');
// Recheck after workers have drained duplicate deliveries.
await new Promise(resolve => setTimeout(resolve, 2500));
assert.equal((await api('GET', '/api/v1/products?id=' + id, undefined, token)).body[0]?.name, 'Versão 11');
assert.equal((await api('GET', '/api/v1/inventory/' + id, undefined, token)).body.availableQuantity, 30);
assert.equal((await api('GET', '/metrics')).status, 404);
assert.equal((await api('POST', '/internal/v1/inventory/debit', { orderId: randomUUID(), productId: id, quantity: 1 }, token)).status, 404);
console.log('Réplicas: projeção atual preservada, dez pedidos concorrentes com saldo correto e rotas internas/métricas bloqueadas no gateway.');
