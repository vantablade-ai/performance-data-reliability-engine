PRAGMA journal_mode=WAL;
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS tenants(tenant TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS athletes(
 tenant TEXT NOT NULL REFERENCES tenants, athlete TEXT NOT NULL, name TEXT NOT NULL,
 PRIMARY KEY(tenant,athlete));
CREATE TABLE IF NOT EXISTS identities(
 tenant TEXT NOT NULL, provider TEXT NOT NULL, external_athlete TEXT NOT NULL,
 athlete TEXT NOT NULL, PRIMARY KEY(tenant,provider,external_athlete,athlete),
 FOREIGN KEY(tenant,athlete) REFERENCES athletes);
CREATE TABLE IF NOT EXISTS sessions(
 tenant TEXT NOT NULL, session TEXT NOT NULL, athlete TEXT NOT NULL, label TEXT NOT NULL,
 PRIMARY KEY(tenant,session), FOREIGN KEY(tenant,athlete) REFERENCES athletes);
CREATE TABLE IF NOT EXISTS session_bindings(
 tenant TEXT NOT NULL, provider TEXT NOT NULL, external_session TEXT NOT NULL,
 session TEXT NOT NULL, PRIMARY KEY(tenant,provider,external_session),
 FOREIGN KEY(tenant,session) REFERENCES sessions);
CREATE TABLE IF NOT EXISTS authorities(
 tenant TEXT NOT NULL, session TEXT NOT NULL, metric TEXT NOT NULL, provider TEXT NOT NULL,
 device TEXT NOT NULL, protocol TEXT NOT NULL, PRIMARY KEY(tenant,session,metric),
 FOREIGN KEY(tenant,session) REFERENCES sessions);
CREATE TABLE IF NOT EXISTS deliveries(
 tenant TEXT NOT NULL REFERENCES tenants, provider TEXT NOT NULL, delivery TEXT NOT NULL,
 payload TEXT NOT NULL, fingerprint TEXT NOT NULL, PRIMARY KEY(tenant,provider,delivery));
CREATE TABLE IF NOT EXISTS audit(
 id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, provider TEXT NOT NULL, delivery TEXT NOT NULL,
 payload TEXT NOT NULL, fingerprint TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN
 ('accepted','deleted','duplicate','stale','conflict','rejected','review')),
 reason TEXT NOT NULL, created_at TEXT NOT NULL, record TEXT, revision INTEGER,
 FOREIGN KEY(tenant,provider,delivery) REFERENCES deliveries);
CREATE TABLE IF NOT EXISTS revisions(
 tenant TEXT NOT NULL, provider TEXT NOT NULL, record TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>0), fingerprint TEXT NOT NULL, source TEXT NOT NULL,
 athlete TEXT NOT NULL, session TEXT NOT NULL, delivery TEXT NOT NULL,
 PRIMARY KEY(tenant,provider,record,revision),
 FOREIGN KEY(tenant,athlete) REFERENCES athletes,
 FOREIGN KEY(tenant,session) REFERENCES sessions,
 FOREIGN KEY(tenant,provider,delivery) REFERENCES deliveries);
CREATE TABLE IF NOT EXISTS current_records(
 tenant TEXT NOT NULL, provider TEXT NOT NULL, record TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(tenant,provider,record),
 FOREIGN KEY(tenant,provider,record,revision) REFERENCES revisions);
CREATE INDEX IF NOT EXISTS revisions_session ON revisions(tenant,session);
CREATE INDEX IF NOT EXISTS audit_tenant ON audit(tenant,id);
CREATE INDEX IF NOT EXISTS audit_delivery ON audit(tenant,provider,delivery,id);
CREATE TRIGGER IF NOT EXISTS deliveries_no_update BEFORE UPDATE ON deliveries
 BEGIN SELECT RAISE(ABORT,'immutable delivery'); END;
CREATE TRIGGER IF NOT EXISTS deliveries_no_delete BEFORE DELETE ON deliveries
 BEGIN SELECT RAISE(ABORT,'immutable delivery'); END;
CREATE TRIGGER IF NOT EXISTS revisions_no_update BEFORE UPDATE ON revisions
 BEGIN SELECT RAISE(ABORT,'immutable revision'); END;
CREATE TRIGGER IF NOT EXISTS revisions_no_delete BEFORE DELETE ON revisions
 BEGIN SELECT RAISE(ABORT,'immutable revision'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
 BEGIN SELECT RAISE(ABORT,'immutable audit'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
 BEGIN SELECT RAISE(ABORT,'immutable audit'); END;

COMMIT;
