"""Read and change the site settings. Used by the Drupal "Site settings" page.

Every command prints one JSON object. On success it has "ok": true. On failure it has
"ok": false and an "error" written for the administrator, and the exit status is not 0.

    manage_settings.py get
    manage_settings.py set --context-verses-before=5 --context-verses-after=10 --related-verses-limit=10
    manage_settings.py set --site-title="Bible and Beyond" --copyright-text="Copyright 2026 ..."
    manage_settings.py set --welcome-html="<p>...</p>" --login-required=yes   (or --welcome-text= for plain text)
    manage_settings.py set --check-posts=yes          (Gemini checks Conversations and Prayer Wall posts)
    manage_settings.py set --church-finder=no         (no Find a church page)

On "set", any setting you leave out is not changed.
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from site_settings import (  # noqa: E402
    CONTEXT_LIMIT,
    LIMITS,
    TEXT_LIMITS,
    SettingsProblem,
    get_settings,
    save_settings,
)


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("get")
    change = commands.add_parser("set")
    change.add_argument("--context-verses-before", type=int)
    change.add_argument("--context-verses-after", type=int)
    change.add_argument("--related-verses-limit", type=int)
    change.add_argument("--site-title", type=str)
    change.add_argument("--copyright-text", type=str)
    change.add_argument("--welcome-html", type=str)
    change.add_argument("--welcome-text", type=str)
    change.add_argument("--login-required", choices=["yes", "no"])
    change.add_argument("--check-posts", choices=["yes", "no"])
    change.add_argument("--church-finder", choices=["yes", "no"])
    # The disclaimers at the foot of the commentaries', Other books' and media pages (HTML from the editor; "" for none).
    for page in ("commentaries", "books", "music"):
        change.add_argument(f"--{page}-disclaimer-html", type=str)
    # The note at the foot of the External sites page (HTML from the editor; "" for none).
    change.add_argument("--external-sites-note-html", type=str)
    # The paragraph at the top of the External sites page (HTML from the editor; "" for none).
    change.add_argument("--external-sites-intro-html", type=str)
    return parser.parse_args()


def describe(settings):
    limits = {key: {"min": smallest, "max": largest} for key, (smallest, largest) in LIMITS.items()}
    text_limits = {key: {"min": smallest, "max": largest} for key, (smallest, largest) in TEXT_LIMITS.items()}
    return {
        "ok": True,
        "settings": settings,
        "limits": limits,
        "text_limits": text_limits,
        "context_limit": CONTEXT_LIMIT,
    }


def run(arguments):
    if arguments.command == "get":
        return describe(get_settings())
    chosen = {
        "context_verses_before": arguments.context_verses_before,
        "context_verses_after": arguments.context_verses_after,
        "related_verses_limit": arguments.related_verses_limit,
        "site_title": arguments.site_title,
        "copyright_text": arguments.copyright_text,
        "welcome_text": (
            {"html": arguments.welcome_html} if arguments.welcome_html is not None
            else None if arguments.welcome_text is None else {"text": arguments.welcome_text}
        ),
        "login_required": None if arguments.login_required is None else arguments.login_required == "yes",
        "check_posts": None if arguments.check_posts is None else arguments.check_posts == "yes",
        "church_finder": None if arguments.church_finder is None else arguments.church_finder == "yes",
        "commentaries_disclaimer": None if arguments.commentaries_disclaimer_html is None else {"html": arguments.commentaries_disclaimer_html},
        "books_disclaimer": None if arguments.books_disclaimer_html is None else {"html": arguments.books_disclaimer_html},
        "music_disclaimer": None if arguments.music_disclaimer_html is None else {"html": arguments.music_disclaimer_html},
        "external_sites_note": None if arguments.external_sites_note_html is None else {"html": arguments.external_sites_note_html},
        "external_sites_intro": None if arguments.external_sites_intro_html is None else {"html": arguments.external_sites_intro_html},
    }
    changes = {key: value for key, value in chosen.items() if value is not None}
    if not changes:
        raise SettingsProblem("Give at least one setting to change.")
    return describe(save_settings(changes))


def main():
    arguments = parse_arguments()
    try:
        result = run(arguments)
    except SettingsProblem as problem:
        print(json.dumps({"ok": False, "error": str(problem)}))
        sys.exit(1)
    except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
        traceback.print_exc(file=sys.stderr)
        print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
        sys.exit(2)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
