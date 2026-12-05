"""Checks the Planning Center token (Site settings): names the organization and counts what the token can see in
People, Groups and Services, printing what happened. Run:
ml-service/.venv/bin/python ml-service/scripts/check_planning_center.py. Makes a few read-only requests; never
prints the secret, and prints no member's name, address or phone (only counts, group names and service names)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import planning_center  # noqa: E402


def main() -> int:
  if not planning_center.is_configured():
    print("No Planning Center Application ID and Secret are set. Enter them on the Drupal Site settings screen (Planning Center).")
    return 1
  try:
    organization = planning_center.organization()
  except planning_center.PlanningCenterProblem as problem:
    print(f"The token did not work: {problem}")
    return 1
  print(f"The token works: {organization.get('name') or 'the organization'} (id {organization.get('id')}).")
  checks = [
    ("People", lambda: f"{len(planning_center.people(most=200))} people (counted up to 200)"),
    ("Groups", lambda: ", ".join(group["name"] for group in planning_center.groups()[:20]) or "no groups"),
  ]
  for name, check in checks:
    try:
      print(f"{name}: {check()}")
    except planning_center.PlanningCenterProblem as problem:
      print(f"{name}: {problem}")
  try:
    types = planning_center.service_types()
    print(f"Services: {len(types)} service types")
    for service_type in types[:10]:
      plans = planning_center.upcoming_plans(service_type["id"], 3)
      print(f"  {service_type['name']}: next {', '.join(plan['dates'] for plan in plans) or 'none planned'}")
      if plans:
        scheduled = planning_center.plan_team_members(service_type["id"], plans[0]["id"])
        counts = {status: sum(1 for each in scheduled if each["status"] == status) for status in planning_center.STATUSES.values()}
        print(f"    {plans[0]['dates']}: {len(scheduled)} scheduled ({', '.join(f'{count} {status}' for status, count in counts.items())})")
  except planning_center.PlanningCenterProblem as problem:
    print(f"Services: {problem}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
