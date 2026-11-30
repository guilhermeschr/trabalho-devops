import { Controller, Get, Headers, Res, UnauthorizedException } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { ApiBearerAuth, ApiOkResponse, ApiOperation, ApiProduces, ApiTags, ApiUnauthorizedResponse } from '@nestjs/swagger';
import { timingSafeEqual } from 'node:crypto';
import type { Response } from 'express';
import { MetricsService } from './metrics.service';

@ApiTags('Infraestrutura')
@Controller()
export class MetricsController {
  constructor(private readonly config: ConfigService, private readonly metrics: MetricsService) {}

  @Get('metrics')
  @ApiOperation({ summary: 'Coletar métricas Prometheus com token exclusivo' })
  @ApiBearerAuth('metrics')
  @ApiProduces('text/plain')
  @ApiOkResponse({ description: 'Métricas Prometheus', schema: { type: 'string' } })
  @ApiUnauthorizedResponse({ description: 'Token de métricas ausente ou inválido' })
  async scrape(@Headers('authorization') authorization: string | undefined, @Res() response: Response): Promise<void> {
    const token = this.config.get<string>('METRICS_TOKEN');
    const expected = Buffer.from(`Bearer ${token ?? ''}`);
    const received = Buffer.from(authorization ?? '');
    if (!token || expected.length !== received.length || !timingSafeEqual(expected, received)) {
      throw new UnauthorizedException('Token de métricas inválido');
    }
    response.type(this.metrics.registry.contentType).send(await this.metrics.registry.metrics());
  }
}
