-- Notices that can be changed after they are sent (member_messages.py, added 2026-12-22 at the owner's request).
--
-- member_notices: one row for each message or notice sent, to one account ('user'), a group or team ('group') or every
-- open account ('all'). Each account's own copy stays in member_messages (its read_at says who has seen it) and points
-- here, so Edit and Delete reach every copy. Rows left out by make-public-data.sh.
CREATE TABLE IF NOT EXISTS member_notices (
  id SERIAL PRIMARY KEY,
  audience TEXT NOT NULL CHECK (audience IN ('user', 'group', 'all')),
  user_id INTEGER REFERENCES users (id) ON DELETE CASCADE,
  group_id INTEGER REFERENCES member_groups (id) ON DELETE CASCADE,
  -- Its line in the group's Sent table, whose subject and words follow a change.
  group_message_id INTEGER REFERENCES group_messages (id) ON DELETE SET NULL,
  html TEXT NOT NULL,
  text TEXT NOT NULL,
  sent_by TEXT NOT NULL DEFAULT '',
  level TEXT NOT NULL,
  effective_at TIMESTAMPTZ,
  expires_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ,
  CHECK ((audience = 'user') = (user_id IS NOT NULL)),
  CHECK ((audience = 'group') = (group_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS member_notices_by_user ON member_notices (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS member_notices_by_group ON member_notices (group_id, created_at DESC);

-- The messages sent before this are matched up once, when the column is added, and only where there is no doubt; any
-- other keeps notice_id NULL and stays as it is.
DO $$
DECLARE
  sent RECORD;
  copies INTEGER[];
  notice INTEGER;
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_schema = current_schema() AND table_name = 'member_messages' AND column_name = 'notice_id') THEN
    RETURN;
  END IF;
  ALTER TABLE member_messages ADD COLUMN notice_id INTEGER REFERENCES member_notices (id) ON DELETE SET NULL;
  CREATE INDEX member_messages_by_notice ON member_messages (notice_id);

  -- All users: one statement left every copy, so they share the same moment to the microsecond.
  FOR sent IN
    SELECT array_agg(id) AS ids, html, text, sent_by, level, effective_at, expires_at, created_at
    FROM member_messages
    GROUP BY html, text, sent_by, level, effective_at, expires_at, created_at
    HAVING count(*) > 1
  LOOP
    INSERT INTO member_notices (audience, html, text, sent_by, level, effective_at, expires_at, created_at)
    VALUES ('all', sent.html, sent.text, sent.sent_by, sent.level, sent.effective_at, sent.expires_at, sent.created_at)
    RETURNING id INTO notice;
    UPDATE member_messages SET notice_id = notice WHERE id = ANY (sent.ids);
  END LOOP;

  -- A group: the copies saved in the two minutes before its line in the Sent table, with its words and its sender and
  -- group name, when there are exactly as many of them as that line counted and they are all alike.
  FOR sent IN
    SELECT s.id, s.group_id, s.text, s.sent_at, s.emailed, s.sent_by || ' (' || g.name || ')' AS sender
    FROM group_messages s JOIN member_groups g ON g.id = s.group_id
    WHERE s.kind = 'notice' AND s.emailed > 0
    ORDER BY s.sent_at
  LOOP
    SELECT array_agg(m.id) INTO copies
    FROM member_messages m
    WHERE m.notice_id IS NULL AND m.text = sent.text AND m.sent_by = sent.sender
      AND m.created_at BETWEEN sent.sent_at - interval '2 minutes' AND sent.sent_at;
    IF coalesce(array_length(copies, 1), 0) = sent.emailed
      AND (SELECT count(DISTINCT m.user_id) FROM member_messages m WHERE m.id = ANY (copies)) = sent.emailed
      AND (SELECT count(DISTINCT (m.html, m.level, m.effective_at, m.expires_at)) FROM member_messages m WHERE m.id = ANY (copies)) = 1
    THEN
      INSERT INTO member_notices (audience, group_id, group_message_id, html, text, sent_by, level, effective_at, expires_at, created_at)
      SELECT 'group', sent.group_id, sent.id, m.html, m.text, m.sent_by, m.level, m.effective_at, m.expires_at, sent.sent_at
      FROM member_messages m WHERE m.id = copies[1]
      RETURNING id INTO notice;
      UPDATE member_messages SET notice_id = notice WHERE id = ANY (copies);
    END IF;
  END LOOP;

  -- One account: a message no other account has a copy of, and not one a group's Sent table has the words of.
  FOR sent IN
    SELECT m.* FROM member_messages m
    WHERE m.notice_id IS NULL
      AND NOT EXISTS (SELECT 1 FROM member_messages o WHERE o.id <> m.id AND o.text = m.text AND o.sent_by = m.sent_by)
      AND NOT EXISTS (SELECT 1 FROM group_messages s WHERE s.kind = 'notice' AND s.text = m.text)
  LOOP
    INSERT INTO member_notices (audience, user_id, html, text, sent_by, level, effective_at, expires_at, created_at)
    VALUES ('user', sent.user_id, sent.html, sent.text, sent.sent_by, sent.level, sent.effective_at, sent.expires_at, sent.created_at)
    RETURNING id INTO notice;
    UPDATE member_messages SET notice_id = notice WHERE id = sent.id;
  END LOOP;
END $$;
