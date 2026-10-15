CREATE TABLE ingested_documents (
    doc_id       TEXT PRIMARY KEY,
    filename     TEXT NOT NULL,
    chunk_count  INTEGER NOT NULL,
    ingested_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE chunks (
    chunk_id     TEXT PRIMARY KEY,
    doc_id       TEXT NOT NULL REFERENCES ingested_documents(doc_id) ON DELETE CASCADE,
    parent_id    TEXT NOT NULL,
    text         TEXT NOT NULL,
    heading_path TEXT[] NOT NULL,
    page_no      INTEGER,
    embedding    vector(1024) NOT NULL,
    tsv          tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);

CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ON chunks USING gin (tsv);
CREATE INDEX ON chunks (parent_id);