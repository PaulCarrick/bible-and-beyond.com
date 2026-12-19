-- "Send notice" for each of a task's two notifications (added 2026-12-19 at the owner's request): ticked, the
-- notice is sent and needs its words and its days before; unticked, it is not sent, and its words and days stay
-- (greyed out on the form) so a notice can be stopped for a while and turned on again.
--
-- When the columns are first added, a notice is on only where it was already sent (it had days before); a task
-- whose notice had words but no days keeps them, turned off. Run again, it changes nothing.
--
-- Safe to run more than once. Apply with:
--   psql -d bibleandbeyond -v ON_ERROR_STOP=1 -f database/migrations/139_add_task_notice_switches.sql

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = current_schema() AND table_name = 'admin_tasks' AND column_name = 'first_notice_on'
  ) THEN
    ALTER TABLE admin_tasks
      ADD COLUMN first_notice_on BOOLEAN NOT NULL DEFAULT true,
      ADD COLUMN second_notice_on BOOLEAN NOT NULL DEFAULT true;
    UPDATE admin_tasks SET
      first_notice_on = (first_notice_days IS NOT NULL),
      second_notice_on = (second_notice_days IS NOT NULL);
  END IF;
END
$$;
