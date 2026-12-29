"""Who leads a group or team on the site. In one place because both the account answer (accounts.py, whether the menu
offers My groups/teams) and the pages for leaders (led_schedule.py, groups_and_teams.py, group_cards.py) ask it.

A site account leads the groups whose leader on the site (member_groups.owner_uid, a Drupal user) is its Drupal
account, linked on Site users (users.drupal_uid), else the Drupal account with its email address when it is linked to
none (as saved_cards.account_for_admin finds it); and the teams where Planning Center marks it a team leader
(group_members.planning_center_leader)."""

# SQL that is true when the account of the row of `users` leads the group of the row `led_group` of member_groups.
LEADS_GROUP = """(
  (led_group.owner_uid > 0 AND users.drupal_uid = led_group.owner_uid)
  OR (users.drupal_uid IS NULL AND NOT users.shares_login AND users.email_lookup IS NOT NULL
      AND led_group.owner_email_lookup = users.email_lookup)
  OR EXISTS (SELECT 1 FROM group_members led_member
             WHERE led_member.group_id = led_group.id AND led_member.user_id = users.id
               AND led_member.planning_center_leader)
)"""


def led_group_ids(connection, user_id: int) -> list[int]:
  """The groups and teams the member leads, as described above. None for a closed account."""
  rows = connection.execute(
    f"""
    SELECT led_group.id FROM member_groups led_group JOIN users ON users.id = %s
    WHERE users.disabled_at IS NULL AND {LEADS_GROUP}
    ORDER BY led_group.id
    """,
    (user_id,),
  ).fetchall()
  return [row[0] for row in rows]
