-- Workflow cards from Planning Center People (planning_center_workflows.py; 2026-12-18, the owner's request: "Can
-- we add a workflow import?"). The open cards assigned to a connected member, copied in at the end of each finished
-- sync and shown read only on their My schedule. One row per card and assignee; the whole set is replaced by each
-- import, so a card completed, removed or given to someone else in Planning Center goes. Holds the name of the
-- person a card is about, so its rows are left out of the public data. Safe to run twice.
CREATE TABLE IF NOT EXISTS planning_center_workflow_cards (
  id SERIAL PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  card_id TEXT NOT NULL,
  workflow_id TEXT NOT NULL,
  workflow_name TEXT NOT NULL DEFAULT '',
  step_name TEXT NOT NULL DEFAULT '',
  person_id TEXT NOT NULL DEFAULT '',
  person_name TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL DEFAULT '',
  overdue BOOLEAN NOT NULL DEFAULT false,
  snooze_until TIMESTAMPTZ,
  due_days_ago INTEGER,
  moved_to_step_at TIMESTAMPTZ,
  card_created_at TIMESTAMPTZ,
  imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (user_id, card_id)
);

CREATE INDEX IF NOT EXISTS planning_center_workflow_cards_by_member ON planning_center_workflow_cards (user_id);
