"""Bulk-create the WEA 2026/2027 team projects via the live SPC API.

Reads ``wea26_teams.json`` and ``wea26_identities.tsv`` (next to this script),
creates one project per team in the WEA course and adds every team member by
their TUL e-mail address (``<username>@tul.cz``) with their GitHub alias.

Authentication reuses an existing browser session: copy the value of the
HttpOnly ``session`` cookie from DevTools (Application -> Cookies) while logged
in as an admin or a lecturer of the course. The CSRF check is a double-submit
comparison (cookie == header), so any value works as long as both match.

Usage (dry run first, then for real):
    SPC_SESSION=<cookie> python scripts/wea26_seed_projects.py
    SPC_SESSION=<cookie> python scripts/wea26_seed_projects.py --go

Notes:
- Every added member receives a real invitation e-mail.
- The script is NOT idempotent: re-running with --go creates duplicate projects.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEAMS_FILE = HERE / "wea26_teams.json"
IDENTITIES_FILE = HERE / "wea26_identities.tsv"

DEFAULT_API = "https://swe.fm.tul.cz/api/v1"
DEFAULT_COURSE_ID = 3
# Academic year 2026 is displayed as "2026/2027".
DEFAULT_YEAR = 2026

TECH_LABELS = {
    "csharp": "C#",
    "java": "Java",
    "python": "Python",
    "javascript": "JavaScript",
    "typescript": "TypeScript",
}


def load_identities() -> dict[str, str]:
    """Map GitHub alias -> TUL username (first two TSV columns)."""
    ids: dict[str, str] = {}
    for line in IDENTITIES_FILE.read_text(encoding="utf-8").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0].strip():
            ids[parts[0].strip()] = parts[1].strip()
    return ids


def build_plan(year: int) -> list[tuple[dict, list[tuple[str, str]]]]:
    teams = json.loads(TEAMS_FILE.read_text(encoding="utf-8"))
    ids = load_identities()
    plan = []
    missing = []
    for t in teams:
        name = t["team"]
        body = {
            "title": f"Project {name.capitalize()}",
            "description": f"Semestrální projekt týmu {name} – Webové aplikace",
            "github_url": f"https://github.com/tulwea26/{t['repo']}",
            "live_url": f"https://{name}.wea.jezci.net/",
            "technologies": [TECH_LABELS[lang] for lang in t["languages"] if lang in TECH_LABELS],
            "academic_year": year,
        }
        members = []
        for gh in t["members"]:
            if gh not in ids:
                missing.append(gh)
                continue
            members.append((gh, f"{ids[gh]}@tul.cz"))
        plan.append((body, members))
    if missing:
        sys.exit(f"Missing identities for: {', '.join(missing)}")
    return plan


class Api:
    def __init__(self, base: str, session_cookie: str) -> None:
        self.base = base.rstrip("/")
        xsrf = secrets.token_hex(16)
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Cookie": f"session={session_cookie}; XSRF-TOKEN={xsrf}",
            "X-XSRF-Token": xsrf,
        }

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, object]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            f"{self.base}{path}", data=data, headers=self.headers, method=method
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, raw.decode(errors="replace")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--go", action="store_true", help="actually create (default: dry run)")
    parser.add_argument("--api", default=os.environ.get("SPC_API", DEFAULT_API))
    parser.add_argument("--course-id", type=int, default=DEFAULT_COURSE_ID)
    parser.add_argument("--year", type=int, default=DEFAULT_YEAR)
    parser.add_argument("--only", nargs="*", help="limit to these team names (e.g. alpha bravo)")
    args = parser.parse_args()

    plan = build_plan(args.year)
    if args.only:
        wanted = {n.lower() for n in args.only}
        plan = [p for p in plan if p[0]["title"].split()[-1].lower() in wanted]

    session_cookie = os.environ.get("SPC_SESSION", "").strip()
    api = Api(args.api, session_cookie)

    if session_cookie:
        status, me = api.request("GET", "/users/me")
        if status != 200:
            sys.exit(f"Session check failed ({status}): {me}")
        print(f"Authenticated as {me['name']} <{me['email']}> ({me['role']})")
    elif args.go:
        sys.exit("Set SPC_SESSION to the value of the 'session' cookie.")

    print(f"Course {args.course_id} @ {args.api} - {'CREATING' if args.go else 'DRY RUN'}\n")
    for body, members in plan:
        print(f"{body['title']}  {body['github_url']}  {body['live_url']}  {body['technologies']}")
        for gh, email in members:
            print(f"    {email:<32} @{gh}")
        if not args.go:
            continue

        status, project = api.request("POST", f"/courses/{args.course_id}/projects", body)
        if status != 201:
            print(f"  !! project creation failed ({status}): {project}")
            continue
        pid = project["id"]
        print(f"  -> created project {pid}")
        for gh, email in members:
            status, resp = api.request(
                "POST", f"/projects/{pid}/members", {"email": email, "github_alias": gh}
            )
            note = "ok" if status == 201 else f"FAILED: {resp}"
            print(f"     {email}: {status} {note}")
        print()

    if not args.go:
        print("\nDry run only. Re-run with --go to create the projects.")


if __name__ == "__main__":
    main()
