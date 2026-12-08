-- Opaque, caller-scoped receipts for the global-playbook task bootstrap.
-- Markdown and the user's prompt stay in the request; only digests and
-- workflow candidate IDs are retained between stateless Worker calls.
CREATE TABLE IF NOT EXISTS workflow_task_contexts (
    task_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    record TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS workflow_task_contexts_owner_updated
    ON workflow_task_contexts(owner, updated_at);
