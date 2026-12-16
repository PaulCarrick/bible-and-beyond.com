-- API forms kept to site groups (2026-12-16, the owner's request): "Who may download it" chooses groups
-- (member_groups) instead of Planning Center memberships. An empty list is All. The memberships column of
-- migration 117 is no longer used and is dropped.
ALTER TABLE api_form_templates ADD COLUMN IF NOT EXISTS group_ids INTEGER[] NOT NULL DEFAULT '{}';
ALTER TABLE api_form_templates DROP COLUMN IF EXISTS memberships;
