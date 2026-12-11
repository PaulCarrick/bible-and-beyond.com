-- Share my FAQ questions (My account and Site users; 2026-12-11, the owner's request): whether the questions this
-- account asks with "Ask your own question" go on "Questions others have asked" (faq_asked.py). On to start, for
-- every account, old and new. Questions asked while it is off are answered but never kept. Safe to run twice.
ALTER TABLE users ADD COLUMN IF NOT EXISTS share_faq_questions BOOLEAN NOT NULL DEFAULT true;
