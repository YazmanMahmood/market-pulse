-- Runs once, on first boot of an empty data volume.
-- Extensions must exist before Alembic creates tables that reference them.

-- pgvector: the articles.embedding column is created nullable in phase 1 and
-- stays unused until the LLM/embedding step is added. No index yet; an
-- HNSW index is only worth building once there are vectors to put in it.
CREATE EXTENSION IF NOT EXISTS vector;

-- citext: case-insensitive email uniqueness without lower() indexes.
CREATE EXTENSION IF NOT EXISTS citext;

-- pg_trgm: trigram similarity for the phase-3 near-duplicate title check
-- (exact content hashing misses syndicated wire copy that runs across Dawn,
-- Business Recorder and The News with different headlines).
CREATE EXTENSION IF NOT EXISTS pg_trgm;
