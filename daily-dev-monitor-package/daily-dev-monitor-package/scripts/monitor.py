#!/usr/bin/env python3
"""Create a read-only daily GitHub activity report for all accessible repositories."""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

API = "https://api.github.com"
TOKEN = os.environ.get("MONITOR_GITHUB_TOKEN", "").strip()
OWNER = os.environ.get("GITHUB_OWNER", "").strip()
MONITOR_REPOSITORY = os.environ.get("MONITOR_REPOSITORY", "").strip().lower()
IST = timezone(timedelta(hours=5, minutes=30))
REPORT_DAY = date.fromisoformat(os.environ.get("REPORT_DATE", datetime.now(IST).date().isoformat()))
WINDOW_START = datetime.combine(REPORT_DAY, time.min, tzinfo=IST)
WINDOW_END = WINDOW_START + timedelta(days=1)
REPORTS = Path("reports")
REPORTS.mkdir(exist_ok=True)
PROJECT_KEYWORDS = {
    "LUNA": ("luna",),
    "Flownest": ("flownest", "flow-nest"),
    "Toka": ("toka",),
    "AortaML": ("aortaml", "aorta-ml", "heart-disease"),
    "Celesti": ("celesti",),
}


class GitHubAPIError(RuntimeError):
    pass


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def api_get(url_or_path: str) -> Any:
    if not TOKEN:
        raise GitHubAPIError("MONITOR_GITHUB_TOKEN is not configured.")
    url = url_or_path if url_or_path.startswith("https://") else API + url_or_path
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {TOKEN}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "daily-dev-monitor",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        raise GitHubAPIError(f"GitHub API {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise GitHubAPIError(f"GitHub network error: {exc}") from exc


def paginated(path: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page = 1
    while True:
        joiner = "&" if "?" in path else "?"
        batch = api_get(f"{path}{joiner}per_page=100&page={page}")
        if not isinstance(batch, list) or not batch:
            break
        items.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return items


def get_repositories() -> list[dict[str, Any]]:
    # Includes repositories owned by, collaborated on, or available through org membership.
    repos = paginated(
        "/user/repos?visibility=all&affiliation=owner,collaborator,organization_member&sort=full_name&direction=asc"
    )
    unique: dict[str, dict[str, Any]] = {}
    for repo in repos:
        full_name = str(repo.get("full_name", ""))
        if full_name and full_name.lower() != MONITOR_REPOSITORY:
            unique[full_name.lower()] = repo
    return sorted(unique.values(), key=lambda item: item.get("full_name", "").lower())


def within_window(value: str | None) -> bool:
    parsed = parse_datetime(value)
    return bool(parsed and WINDOW_START.astimezone(timezone.utc) <= parsed.astimezone(timezone.utc) < WINDOW_END.astimezone(timezone.utc))


def repo_activity(full_name: str) -> dict[str, int]:
    since = urllib.parse.quote(WINDOW_START.astimezone(timezone.utc).isoformat())
    until = urllib.parse.quote(WINDOW_END.astimezone(timezone.utc).isoformat())
    commits = paginated(f"/repos/{full_name}/commits?since={since}&until={until}")
    pulls = paginated(f"/repos/{full_name}/pulls?state=all&sort=updated&direction=desc")
    issues = paginated(f"/repos/{full_name}/issues?state=all&since={since}")
    releases = paginated(f"/repos/{full_name}/releases")
    return {
        "commits": len(commits),
        "pull_requests": sum(1 for item in pulls if within_window(item.get("updated_at"))),
        "issues": sum(1 for item in issues if "pull_request" not in item and within_window(item.get("updated_at"))),
        "releases": sum(1 for item in releases if within_window(item.get("published_at") or item.get("created_at"))),
    }


def project_tags(repo: dict[str, Any]) -> list[str]:
    haystack = f"{repo.get('name', '')} {repo.get('description', '')}".lower()
    return [name for name, terms in PROJECT_KEYWORDS.items() if any(term in haystack for term in terms)]


def load_previous_totals() -> dict[str, int] | None:
    previous_reports = sorted(path for path in REPORTS.glob("????-??-??.md") if path.stem < REPORT_DAY.isoformat())
    if not previous_reports:
        return None
    for line in previous_reports[-1].read_text(encoding="utf-8").splitlines():
        if line.startswith("<!-- TOTALS ") and line.endswith(" -->"):
            try:
                return json.loads(line[len("<!-- TOTALS "):-4])
            except json.JSONDecodeError:
                return None
    return None


def fmt_push(value: str | None) -> str:
    parsed = parse_datetime(value)
    return parsed.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST") if parsed else "No push recorded"


def main() -> int:
    if not OWNER:
        print("GITHUB_OWNER is missing.", file=sys.stderr)
        return 2
    if not TOKEN:
        print("MONITOR_GITHUB_TOKEN is missing. Add it as a repository Actions secret.", file=sys.stderr)
        return 2

    try:
        repos = get_repositories()
    except GitHubAPIError as exc:
        print(f"Could not list repositories: {exc}", file=sys.stderr)
        return 1

    totals = {"repositories": len(repos), "commits": 0, "pull_requests": 0, "issues": 0, "releases": 0}
    rows: list[dict[str, Any]] = []
    errors: list[str] = []

    for repo in repos:
        full_name = repo["full_name"]
        try:
            activity = repo_activity(full_name)
            for key, count in activity.items():
                totals[key] += count
            pushed = parse_datetime(repo.get("pushed_at"))
            inactive_days = (WINDOW_END.astimezone(timezone.utc) - pushed.astimezone(timezone.utc)).days if pushed else None
            rows.append({
                "name": full_name,
                "url": repo.get("html_url", f"https://github.com/{full_name}"),
                "private": bool(repo.get("private")),
                "pushed_at": repo.get("pushed_at"),
                "inactive_days": inactive_days,
                "activity": activity,
                "tags": project_tags(repo),
            })
        except GitHubAPIError as exc:
            errors.append(f"{full_name}: {exc}")

    active = [row for row in rows if any(row["activity"].values())]
    inactivity = {
        threshold: [row for row in rows if row["inactive_days"] is not None and row["inactive_days"] >= threshold]
        for threshold in (7, 14, 30)
    }
    previous = load_previous_totals()
    delta = {key: totals[key] - previous.get(key, 0) for key in totals} if previous else None

    lines = [
        f"# Daily GitHub Project Report — {REPORT_DAY.isoformat()}",
        "",
        f"> Generated {datetime.now(IST).strftime('%d %b %Y, %I:%M %p IST')} for **{OWNER}**.",
        "> Monitoring is read-only. No monitored project repository is changed.",
        "",
        "## Daily summary",
        "",
        f"- Accessible repositories monitored: **{len(repos)}**",
        f"- Commits: **{totals['commits']}**",
        f"- Pull requests updated: **{totals['pull_requests']}**",
        f"- Issues updated: **{totals['issues']}**",
        f"- Releases published: **{totals['releases']}**",
        f"- Repositories with activity: **{len(active)}**",
        "",
    ]
    if delta is None:
        lines += ["Historical comparison: this is the baseline report. The next report will compare against it.", ""]
    else:
        lines += ["## Change vs previous report", ""]
        for key, label in (("repositories", "Repositories"), ("commits", "Commits"), ("pull_requests", "Pull requests"), ("issues", "Issues"), ("releases", "Releases")):
            lines.append(f"- {label}: **{delta[key]:+d}**")
        lines.append("")

    lines += ["## Project watchlist", ""]
    tagged = [row for row in rows if row["tags"]]
    if tagged:
        for row in tagged:
            lines.append(f"- **{', '.join(row['tags'])}** — [{row['name']}]({row['url']})")
    else:
        lines.append("No accessible repository matched LUNA, Flownest, Toka, AortaML, or Celesti by repository name or description.")
    lines += ["", "## Repository-by-repository activity", "", "| Repository | Commits | PRs updated | Issues updated | Releases | Last push | Inactive days |", "|---|---:|---:|---:|---:|---|---:|"]
    for row in rows:
        a = row["activity"]
        lines.append(f"| [{row['name']}]({row['url']}) | {a['commits']} | {a['pull_requests']} | {a['issues']} | {a['releases']} | {fmt_push(row['pushed_at'])} | {row['inactive_days'] if row['inactive_days'] is not None else '—'} |")
    if not rows:
        lines.append("| No repositories returned by GitHub | — | — | — | — | — | — |")

    lines += ["", "## Inactivity alerts", ""]
    for threshold in (7, 14, 30):
        lines.append(f"- No push for **{threshold}+ days**: **{len(inactivity[threshold])}** repositories")
    for threshold, label in ((30, "30+ days"), (14, "14–29 days"), (7, "7–13 days")):
        subset = inactivity[threshold]
        if threshold == 14:
            subset = [r for r in subset if r not in inactivity[30]]
        elif threshold == 7:
            subset = [r for r in subset if r not in inactivity[14]]
        if subset:
            lines += ["", f"### {label}"]
            lines.extend(f"- [{row['name']}]({row['url']}) — last push: {fmt_push(row['pushed_at'])}" for row in subset)

    if errors:
        lines += ["", "## Repositories with API errors", ""]
        lines.extend(f"- {error}" for error in errors)
    lines += [
        "", "---", "<!-- TOTALS " + json.dumps(totals, sort_keys=True) + " -->", "",
        "### Methodology", 
        "- The activity window is the report date in India Standard Time, from 00:00 inclusive to the next midnight exclusive.",
        "- Inactivity uses the repository's latest push timestamp, not issue or pull-request updates.",
        "- PR and issue figures count items updated during the report window; they are not limited to newly opened items.",
        "- The watchlist is matched against repository names and descriptions. Unmatched names may need explicit aliases.",
        "- Only repositories visible to the fine-grained token are included. Access or API errors are shown separately.",
        "- Historical comparison uses the immediately preceding dated report. The first report is the baseline.",
        "",
    ]
    output = REPORTS / f"{REPORT_DAY.isoformat()}.md"
    output.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {output}")
    print(json.dumps({"totals": totals, "repository_errors": len(errors)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
