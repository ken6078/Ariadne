const fs = require('fs');
const path = require('path');
const { createRequire } = require('module');

function resolveServerRequire() {
  const packageRoots = [
    '/app/server/package.json',
    '/app/package.json',
  ];
  for (const candidate of packageRoots) {
    if (!fs.existsSync(candidate)) {
      continue;
    }
    try {
      return createRequire(candidate);
    } catch (_err) {
      // Try next layout.
    }
  }
  throw new Error('Unable to create a package-root require for 4gaboards');
}

const serverRequire = resolveServerRequire();
const initKnex = serverRequire('knex');

function resolveKnexfilePath() {
  const candidates = [
    '/app/server/db/knexfile.js',
    '/app/server/db/knexfile',
    '/app/db/knexfile',
    '/app/server/db/knexfile',
  ];
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return candidate;
    }
  }
  throw new Error('Unable to locate 4gaboards knexfile in /app or /app/server');
}

const knexfile = serverRequire(resolveKnexfilePath());

async function main() {
  const knex = initKnex(knexfile);
  try {
    const migrationsTable = knexfile.migrations && knexfile.migrations.tableName
      ? knexfile.migrations.tableName
      : 'migration';
    const alreadyInitialized = await knex.schema.hasTable(migrationsTable);
    await knex.migrate.latest();
    if (!alreadyInitialized) {
      await knex.seed.run();
    }
    console.log('[AgentOccam] 4gaboards database initialization complete');
  } finally {
    await knex.destroy();
  }
}

main().catch((error) => {
  console.error('[AgentOccam] 4gaboards database initialization failed');
  console.error(error && error.stack ? error.stack : error);
  process.exit(1);
});
