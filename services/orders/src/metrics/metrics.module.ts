import { Injectable, MiddlewareConsumer, Module, NestModule, NestMiddleware } from '@nestjs/common';
import { ConfigModule } from '@nestjs/config';
import type { Request, Response, NextFunction } from 'express';
import { MetricsController } from './metrics.controller';
import { MetricsService } from './metrics.service';

@Injectable()
class MetricsMiddleware implements NestMiddleware {
  constructor(private readonly metrics: MetricsService) {}
  use(req: Request, res: Response, next: NextFunction): void { this.metrics.record(req, res, next); }
}

@Module({ imports: [ConfigModule], controllers: [MetricsController], providers: [MetricsService] })
export class MetricsModule implements NestModule {
  configure(consumer: MiddlewareConsumer): void { consumer.apply(MetricsMiddleware).forRoutes('{*splat}'); }
}
