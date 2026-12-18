-- A member's picture from Planning Center (2026-12-18, the owner's request: "on a user import, add the icon if there
-- isn't one set already"; planning_center_photos.py).
--
-- users.planning_center_picture_checked_at: when the account's People photo was last looked at. It is looked at once
-- for each connected account (imported, made or connected by the sync, or connected before this was added), and made
-- the account's head shot only when it had none. Once set it is never looked at again, so a member who removes or
-- changes their picture keeps their choice. NULL: not looked at yet (or Planning Center could not be asked; tried
-- again at the next sync). Safe to run twice.
ALTER TABLE users ADD COLUMN IF NOT EXISTS planning_center_picture_checked_at TIMESTAMPTZ;
