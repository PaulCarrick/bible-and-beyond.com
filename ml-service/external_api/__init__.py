"""The external API: other applications, used by a Drupal administrator or Website administrator with an API token
(api_tokens.py), reach the site through it (added 2026-12-16 at the owner's request).

Each version of the API is a router of its own, mounted at /v<major> (/api/v1/... on the live site), so when the
interface changes a new version is added beside the old one and both keep working until the old one is retired.
The version belongs to the API, not to the forms or anything else it serves. Every answer carries the header
API-Version with the full version (1.0).

To add version 2: copy v1.py to v2.py, change it, set VERSION = "2.0" and its prefix, and add it to ROUTERS. Leave
v1.py alone except for fixes that keep its answers the same.
"""

from external_api import v1

# v1.public_router has no token check: only forms marked public, sent from the PDF's own Submit button.
ROUTERS = [v1.router, v1.public_router]
