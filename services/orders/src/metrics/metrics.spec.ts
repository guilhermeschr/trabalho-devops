import { ConfigService } from '@nestjs/config';
import { Test } from '@nestjs/testing';
import { Controller, Get } from '@nestjs/common';
import { SwaggerModule } from '@nestjs/swagger';
import request from 'supertest';
import { MetricsModule } from './metrics.module';
import { MetricsService } from './metrics.service';
import { buildSwaggerConfig } from '../common/swagger/swagger.setup';

@Controller('probe')
class ProbeController { @Get(':id') get(): object { return { ok: true }; } }

describe('métricas operacionais', () => {
  async function application(token: string | undefined = 'metrics-test') {
    const module = await Test.createTestingModule({
      imports: [MetricsModule],
      controllers: [ProbeController],
    }).overrideProvider(ConfigService).useValue(new ConfigService({ METRICS_TOKEN: token })).compile();
    const app = module.createNestApplication();
    await app.init();
    return app;
  }

  it('exige token próprio, documenta segurança e não usa IDs como labels', async () => {
    const app = await application();
    try {
      const api = app.getHttpServer();
      await request(api).get('/metrics').expect(401);
      await request(api).get('/metrics').set('Authorization', 'Bearer invalid').expect(401);
      await request(api).get('/metrics').set('Authorization', 'Bearer metrics-tesu').expect(401);
      await request(api).get('/probe/private-product-id').expect(200);
      const response = await request(api).get('/metrics').set('Authorization', 'Bearer metrics-test').expect(200);
      expect(response.headers['content-type']).toContain('text/plain');
      expect(response.text).toContain('http_requests_total');
      expect(response.text).toContain('http_request_duration_seconds_bucket');
      expect(response.text).toContain('route="unmatched"');
      expect(response.text).not.toContain('private-product-id');
      expect(response.text).not.toContain('metrics-test');
      expect(response.text).toContain('service="orders-service"');
      const document = SwaggerModule.createDocument(app, buildSwaggerConfig(new ConfigService({})));
      expect(document.paths['/metrics']?.get?.security).toEqual([{ metrics: [] }]);
      expect(document.paths['/metrics']?.get?.responses).toHaveProperty('401');
      const metrics = app.get(MetricsService);
      // Exercise allowed and unknown methods/routes without relying on Express internals.
      for (const [method, path] of [['GET', '/health'], ['CUSTOM', '/unknown']]) {
        let finish: () => void = () => {};
        metrics.record({ method, path, route: { path } } as never, { statusCode: 200, on: (_: string, fn: () => void) => { finish = fn; } } as never, () => {});
        finish();
      }
      expect(await metrics.registry.metrics()).toContain('method="OTHER"');
    } finally { await app.close(); }
  });

  it('desabilita a coleta quando o token não está configurado', async () => {
    const app = await application('');
    try { await request(app.getHttpServer()).get('/metrics').set('Authorization', 'Bearer ').expect(401); }
    finally { await app.close(); }
  });
});
