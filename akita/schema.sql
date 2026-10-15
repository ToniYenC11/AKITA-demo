CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS index_metadata (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS ingested_documents (
    doc_id       TEXT PRIMARY KEY,
    source_path     TEXT NOT NULL,
    chunk_count  INTEGER NOT NULL,
    ingested_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS ingested_documents_source_path
    ON ingested_documents (source_path);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id     TEXT PRIMARY KEY,
    doc_id       TEXT NOT NULL REFERENCES ingested_documents(doc_id) ON DELETE CASCADE,
    parent_id    TEXT NOT NULL,
    text         TEXT NOT NULL,
    heading_path TEXT[] NOT NULL,
    page_no      INTEGER,
    embedding    vector(1024) NOT NULL,
    tsv          tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 128);
CREATE INDEX IF NOT EXISTS chunks_tsv_gin ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_parent_id ON chunks (parent_id);
CREATE INDEX IF NOT EXISTS chunks_doc_id ON chunks (doc_id);


