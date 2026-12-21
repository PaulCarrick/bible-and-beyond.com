-- When a member message or notice is shown (member_messages.py, added 2026-12-21 at the owner's request).
-- effective_at: not shown anywhere before it (NULL: at once). expires_at: no longer shown in the banner from then on,
-- read or not (NULL: never expires); it is the start of the day after the "Expires on" date.
ALTER TABLE member_messages ADD COLUMN IF NOT EXISTS effective_at TIMESTAMPTZ;
ALTER TABLE member_messages ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;
