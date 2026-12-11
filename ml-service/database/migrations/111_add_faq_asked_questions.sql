-- Questions others have asked (added 2026-12-11 at the owner's request): every question an allowed member asked
-- with "Ask your own question" on the FAQ page, with Gemini's answer, listed on the FAQ page for everyone under
-- "Questions others have asked". One row per question, matched by question_key (the words in lower case with the
-- spaces squeezed and the closing punctuation dropped), so the same question asked again is answered from here.
-- Who asked is never kept. Administrators change, hide and delete them on the Drupal page "FAQ asked questions";
-- an answer they edited (answer_edited_at) is never replaced by a new one from Gemini. Before this, open questions
-- were not kept at all, so the list starts empty. Safe to run more than once.
CREATE TABLE IF NOT EXISTS faq_asked_questions (
  id SERIAL PRIMARY KEY,
  question TEXT NOT NULL,
  question_key TEXT NOT NULL UNIQUE,
  answer TEXT NOT NULL,
  -- SHA-256 of the instructions the answer was written with (as faq_answers.prompt_hash).
  prompt_hash TEXT NOT NULL DEFAULT '',
  is_shown BOOLEAN NOT NULL DEFAULT true,
  times_asked INTEGER NOT NULL DEFAULT 1,
  first_asked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_asked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  answered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  answer_edited_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS faq_asked_questions_shown ON faq_asked_questions (last_asked_at DESC) WHERE is_shown;
