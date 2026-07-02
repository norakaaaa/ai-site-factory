// scripts/mongo-init.js
//
// Bootstrap script mounted into the official `mongo` image's
// docker-entrypoint-initdb.d/ (see docker-compose.yml). It runs once, automatically, the first
// time the `mongodata` volume is empty — authenticated as the root user
// (MONGO_INITDB_ROOT_USERNAME/PASSWORD) against MONGO_INITDB_DATABASE ("factory").
//
// It sets up (spec 05 — Data Model & Multi-Tenancy):
//   1. A read-only "reader" user (role: read on "factory") — the credential the `web` service
//      uses (see .env.example MONGO_READONLY_URL). The `pipeline` service keeps using the root
//      user for read+write. This is what makes "web has no write path" an enforced property,
//      not just a convention.
//   2. The `content` collection with a unique compound index on { domain: 1, slug: 1 } — every
//      frontend page request is a single point lookup on this index.
//   3. The `tenants` collection with a unique index on { domain: 1 } — how `web` resolves
//      Host -> tenant/template without touching Postgres per request.
//
// Guards are included so re-running this script by hand (e.g. against a database that already
// has data) doesn't blow up.

const dbName = "factory";
const targetDb = db.getSiblingDB(dbName);

// --- Read-only "reader" user for the web service --------------------------------------------
const existingUsernames = targetDb.getUsers().users.map((u) => u.user);

if (!existingUsernames.includes("reader")) {
  targetDb.createUser({
    user: "reader",
    pwd: "reader",
    roles: [{ role: "read", db: dbName }],
  });
  print(`[mongo-init] created read-only user "reader" on db "${dbName}"`);
} else {
  print('[mongo-init] user "reader" already exists, skipping');
}

// --- Collections + indexes -------------------------------------------------------------------
const existingCollections = targetDb.getCollectionNames();

if (!existingCollections.includes("content")) {
  targetDb.createCollection("content");
  print('[mongo-init] created "content" collection');
}
targetDb.content.createIndex(
  { domain: 1, slug: 1 },
  { unique: true, name: "domain_slug_unique" }
);

if (!existingCollections.includes("tenants")) {
  targetDb.createCollection("tenants");
  print('[mongo-init] created "tenants" collection');
}
targetDb.tenants.createIndex({ domain: 1 }, { unique: true, name: "domain_unique" });

print("[mongo-init] done: content{domain,slug} and tenants{domain} unique indexes ready");
