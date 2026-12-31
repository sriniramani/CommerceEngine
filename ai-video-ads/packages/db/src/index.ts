// One small query interface over two databases: PostgreSQL when DATABASE_URL is set,
// and otherwise PGlite, which is PostgreSQL running inside this process.
import { mkdirSync, readdirSync, readFileSync } from "node:fs";

export type Row = Record<string, any>;
export interface Db {
  query(sql: string, params?: unknown[]): Promise<Row[]>;
  close(): Promise<void>;
}

const MIGRATIONS = new URL("../migrations/", import.meta.url);

/** `where` is a folder for PGlite. Leave it out for a database that lives in memory. */
export async function openDb(where?: string): Promise<Db> {
  let db: Db;
  let script: (sql: string) => Promise<unknown>;
  if (process.env.DATABASE_URL && where !== undefined) {
    const { default: pg } = await import("pg");
    const pool = new pg.Pool({ connectionString: process.env.DATABASE_URL });
    db = { query: async (sql, params = []) => (await pool.query(sql, params)).rows, close: () => pool.end() };
    script = (sql) => pool.query(sql);
  } else {
    const { PGlite } = await import("@electric-sql/pglite");
    if (where) mkdirSync(where, { recursive: true });
    const lite = new PGlite(where);
    db = { query: async (sql, params = []) => (await lite.query<Row>(sql, params)).rows, close: () => lite.close() };
    script = (sql) => lite.exec(sql);
  }
  await db.query("CREATE TABLE IF NOT EXISTS migrations (name TEXT PRIMARY KEY)");
  const done = new Set((await db.query("SELECT name FROM migrations")).map((r) => r.name));
  for (const name of readdirSync(MIGRATIONS).filter((f) => f.endsWith(".sql")).sort()) {
    if (done.has(name)) continue;
    // One script is one transaction, so a migration that fails leaves nothing behind.
    await script(`BEGIN;\n${readFileSync(new URL(name, MIGRATIONS), "utf8")}\nINSERT INTO migrations VALUES ('${name}');\nCOMMIT;`);
  }
  return db;
}
