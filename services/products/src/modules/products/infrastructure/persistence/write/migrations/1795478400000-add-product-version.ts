import { MigrationInterface, QueryRunner } from 'typeorm';

export class AddProductVersion1795478400000 implements MigrationInterface {
  async up(runner: QueryRunner): Promise<void> {
    await runner.query('ALTER TABLE products ADD COLUMN version integer NOT NULL DEFAULT 1');
  }
  async down(runner: QueryRunner): Promise<void> {
    await runner.query('ALTER TABLE products DROP COLUMN version');
  }
}
