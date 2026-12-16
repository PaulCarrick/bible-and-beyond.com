-- Who may download an API form (api_forms.py, public_forms.py; 2026-12-16, the owner's request): the Planning Center
-- memberships (users.planning_center_membership, decrypted) chosen on the form's Edit page. Empty means everyone
-- (the default, "All"); otherwise only a visitor logged in on the site whose membership is one of them gets a copy.
-- The values are the church's own category names ("Member", "Attender"), not anyone's personal details, so they are
-- kept as plain text. Safe to run twice.
ALTER TABLE api_form_templates ADD COLUMN IF NOT EXISTS memberships TEXT[] NOT NULL DEFAULT '{}';
