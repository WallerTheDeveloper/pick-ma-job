-- halfvec needs pgvector 0.7.0 or later; db/migrate.py checks the version.
CREATE EXTENSION IF NOT EXISTS vector;
