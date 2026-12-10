CREATE TABLE IF NOT EXISTS editor_github_setup (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  repository TEXT NOT NULL,
  graph_path TEXT NOT NULL,
  app_id TEXT NOT NULL,
  app_slug TEXT NOT NULL,
  private_key_cipher TEXT NOT NULL,
  private_key_iv TEXT NOT NULL,
  installation_id TEXT,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS editor_pending_registration (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  state TEXT NOT NULL,
  repository TEXT NOT NULL,
  graph_path TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
