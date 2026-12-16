# db/sql/

An early schema draft. It is never executed: new databases are created from `db/schema/` (by the Postgres
container) and then upgraded with `db/migrations/` (`python db/migrate.py`). It is kept because migration 003
cites `001_metadata.sql` as the origin of one table definition.
