import { Injectable } from '@nestjs/common';
import { InjectDataSource } from '@nestjs/typeorm';
import { DataSource, FindOptionsWhere, ILike } from 'typeorm';
import { Product } from '../../../../domain/product';
import {
  ProductReadFilters,
  ProductReadRepository,
} from '../../../../application/ports/product.repositories';
import { ProductReadOrmEntity } from '../entities/product-read.orm-entity';

export const PRODUCTS_READ_CONNECTION = 'productsRead';

function toDomain(entity: ProductReadOrmEntity): Product {
  return {
    id: entity.id,
    name: entity.name,
    description: entity.description,
    price: Number(entity.price),
    active: entity.active,
    createdAt: entity.createdAt,
    updatedAt: entity.updatedAt,
  };
}

@Injectable()
export class TypeOrmProductReadRepository implements ProductReadRepository {
  constructor(
    @InjectDataSource(PRODUCTS_READ_CONNECTION)
    private readonly dataSource: DataSource,
  ) {}

  async findAll(filters: ProductReadFilters = {}): Promise<Product[]> {
    const repository = this.dataSource.getRepository(ProductReadOrmEntity);
    let entities: ProductReadOrmEntity[];

    if (!filters.id && !filters.name) {
      entities = await repository.find();
    } else {
      const where: FindOptionsWhere<ProductReadOrmEntity> = {};
      if (filters.id) {
        where.id = filters.id;
      }
      if (filters.name) {
        where.name = ILike(`%${filters.name}%`);
      }
      entities = await repository.find({ where });
    }

    return entities.map(toDomain);
  }

  async findById(id: string): Promise<Product | null> {
    const entity = await this.dataSource.getRepository(ProductReadOrmEntity).findOne({
      where: { id },
    });
    return entity ? toDomain(entity) : null;
  }

  async upsertProjection(product: Product, version = 1): Promise<void> {
    // Atomic version guard: concurrent consumers cannot overwrite a newer projection.
    await this.dataSource.query(
      `INSERT INTO products_projection
        (id, name, description, price, active, created_at, updated_at, version)
       VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
       ON CONFLICT (id) DO UPDATE SET
         name=EXCLUDED.name, description=EXCLUDED.description, price=EXCLUDED.price,
         active=EXCLUDED.active, updated_at=EXCLUDED.updated_at, version=EXCLUDED.version
       WHERE products_projection.version < EXCLUDED.version`,
      [product.id, product.name, product.description, product.price, product.active,
       product.createdAt, product.updatedAt, version],
    );
  }
}
