-- Conversations posts sent to one of the author's groups (conversations.py, added 2026-12-04 at the owner's
-- request): only the author and the group's members with a site account see the post and its replies. A Conversations
-- post only, and never to one member and a group at once.
ALTER TABLE conversation_posts ADD COLUMN IF NOT EXISTS to_group_id INTEGER REFERENCES member_groups (id) ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS conversation_posts_to_group ON conversation_posts (to_group_id) WHERE to_group_id IS NOT NULL;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'conversation_posts_to_group_check') THEN
    ALTER TABLE conversation_posts ADD CONSTRAINT conversation_posts_to_group_check
      CHECK (to_group_id IS NULL OR (board = 'conversations' AND recipient_id IS NULL));
  END IF;
END $$;
