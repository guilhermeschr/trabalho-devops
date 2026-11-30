// Connect to the kubectl port-forward while addressing the Ingress virtual host.
import { request } from 'node:http';

export function fetchIngress(url, options) {
  return new Promise((resolve, reject) => {
    const req = request(url, {
      method: options.method,
      headers: { ...options.headers, Host: process.env.GATEWAY_HOST },
      signal: options.signal,
    }, (res) => {
      const chunks = [];
      res.on('data', chunk => chunks.push(chunk));
      res.on('error', reject);
      res.on('end', () => resolve({
        status: res.statusCode,
        headers: new Headers(res.headers),
        text: async () => Buffer.concat(chunks).toString('utf8'),
      }));
    });
    req.on('error', reject);
    req.end(options.body);
  });
}
