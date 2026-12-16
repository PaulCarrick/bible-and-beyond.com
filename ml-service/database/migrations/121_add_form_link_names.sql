-- The name in an API form's public addresses (download and Submit button) and of its downloaded file, which can be
-- changed on the form's Edit page (added 2026-12-16 at the owner's request). It starts as the form's id. A name
-- given up is kept in api_form_old_link_names, so links already handed out and the Submit buttons of copies
-- already downloaded keep working. Safe to run twice.
ALTER TABLE api_form_templates ADD COLUMN IF NOT EXISTS link_name TEXT;
UPDATE api_form_templates SET link_name = id WHERE link_name IS NULL;
ALTER TABLE api_form_templates ALTER COLUMN link_name SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS api_form_templates_link_name ON api_form_templates (link_name);

CREATE TABLE IF NOT EXISTS api_form_old_link_names (
  link_name TEXT PRIMARY KEY,
  template_id TEXT NOT NULL REFERENCES api_form_templates (id) ON DELETE CASCADE ON UPDATE CASCADE,
  replaced_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS api_form_old_link_names_template ON api_form_old_link_names (template_id);
