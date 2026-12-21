-- Forms I am Working On (2026-12-21, the owner's request): the people a form is sent to change it on the site or in its
-- PDF until it is done. done_at and done_by: finished, for everyone it is sent to. office_updated_at: when one of them
-- last changed it; sent_data: the answers as its sender last sent them (encrypted, like data), which is all the sender
-- sees from then on. is_sender on a copy's hidden id: the sender's own copy, not one made for the office.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_name = 'api_form_submissions' AND column_name = 'office_updated_at') THEN
    ALTER TABLE api_form_submissions ADD COLUMN office_updated_at TIMESTAMPTZ;
    -- Who made a change was not kept before, so an earlier one is taken for the office's: its sender is not shown the
    -- answers (my_forms.py), as what they sent themselves is gone.
    UPDATE api_form_submissions SET office_updated_at = updated_at WHERE updated_at IS NOT NULL;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_name = 'api_form_download_keys' AND column_name = 'is_sender') THEN
    ALTER TABLE api_form_download_keys ADD COLUMN is_sender BOOLEAN NOT NULL DEFAULT TRUE;
    -- A copy made from a submission was marked used as it was made.
    UPDATE api_form_download_keys SET is_sender = FALSE WHERE used_at = created_at;
  END IF;
END $$;
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS sent_data TEXT;
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS done_at TIMESTAMPTZ;
ALTER TABLE api_form_submissions ADD COLUMN IF NOT EXISTS done_by TEXT;
