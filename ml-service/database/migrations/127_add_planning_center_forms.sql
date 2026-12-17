-- Planning Center People forms filled in on the site (planning_center_forms.py; 2026-12-17, the owner's request,
-- starting with the Benevolence Request). The forms themselves stay in Planning Center: the site keeps only which of
-- them it offers, and to which groups, and a record of each one a member sent (never the answers, which go to
-- Planning Center and are read back from there). Safe to run twice.
CREATE TABLE IF NOT EXISTS planning_center_forms (
  form_id TEXT PRIMARY KEY,
  name TEXT NOT NULL DEFAULT '',
  is_offered BOOLEAN NOT NULL DEFAULT false,
  group_ids INTEGER[] NOT NULL DEFAULT '{}',
  updated_by TEXT NOT NULL DEFAULT '',
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS planning_center_form_sends (
  id SERIAL PRIMARY KEY,
  form_id TEXT NOT NULL,
  form_name TEXT NOT NULL DEFAULT '',
  user_id INTEGER REFERENCES users (id) ON DELETE SET NULL,
  submission_id TEXT NOT NULL,
  data_fingerprint TEXT NOT NULL,
  sent_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS planning_center_form_sends_user ON planning_center_form_sends (user_id, sent_at DESC);
