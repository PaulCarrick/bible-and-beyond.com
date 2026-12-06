-- The Imitation of Christ and The Practice of the Presence of God are read a chapter at a time, not a day at a
-- time: the owner moved them from the devotionals to the Other books ("Other resources"), 2026-12-06. They go
-- last in that list. Books get no daily emails, so any subscription to them is removed. Safe to run twice: only
-- rows still among the devotionals are moved.
DELETE FROM devotional_subscriptions
WHERE devotional_id IN ('imitation-of-christ', 'practice-of-the-presence-of-god')
  AND EXISTS (
    SELECT 1 FROM devotionals
    WHERE devotionals.id = devotional_subscriptions.devotional_id AND devotionals.collection = 'devotionals'
  );

UPDATE devotionals
SET collection = 'books',
    position = (SELECT COALESCE(MAX(position), 0) FROM devotionals) + CASE id WHEN 'imitation-of-christ' THEN 1 ELSE 2 END
WHERE id IN ('imitation-of-christ', 'practice-of-the-presence-of-god') AND collection = 'devotionals';
