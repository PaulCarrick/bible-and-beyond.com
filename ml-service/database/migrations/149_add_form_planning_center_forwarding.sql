-- A form's submissions passed on to a Planning Center form (2026-12-21, the owner's request, for the Benevolence
-- Assistance Request; planning_center_form_forward.py). planning_center_form_id: the Planning Center form a PDF form's
-- answers go to, '' for none. Each submission keeps how that went: '' (never meant to go), waiting, sent (with Planning
-- Center's number for it) or not_sent, planning_center_note saying why (never an answer or a name).
ALTER TABLE api_form_templates ADD COLUMN IF NOT EXISTS planning_center_form_id TEXT NOT NULL DEFAULT '';
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS planning_center_state TEXT NOT NULL DEFAULT ''
  CHECK (planning_center_state IN ('', 'waiting', 'sent', 'not_sent'));
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS planning_center_note TEXT NOT NULL DEFAULT '';
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS planning_center_submission_id TEXT NOT NULL DEFAULT '';
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS planning_center_at TIMESTAMPTZ;
