# Daily Dev Monitor

A GitHub Actions monitor for all repositories visible to your GitHub account. It creates one Markdown report per day, compares activity with the previous report, and flags repositories with no recent pushes.

## Features

- Scans repositories you own, collaborate on, or can access through an organization, according to the token's repository access.
- Counts commits, pull requests updated, issues updated, and published releases in the report day's India Standard Time window.
- Tracks last push and flags 7-, 14-, and 30-day inactivity thresholds.
- Highlights repositories matching the LUNA, Flownest, Toka, AortaML, and Celesti watchlist.
- Creates `reports/YYYY-MM-DD.md` even when there is no activity.
- Compares daily totals with the immediately previous report.
- Runs daily at 02:00 IST and can be triggered manually from Actions.
- Read-only against monitored repositories; only this monitor repository receives report commits.

## One-time setup

1. Open **Settings → Secrets and variables → Actions** in this repository.
2. Create a repository secret named `MONITOR_GITHUB_TOKEN`.
3. Use a fine-grained personal access token. Grant it access to every repository you want monitored (select **All repositories** if that is appropriate for your account). Give it read-only access to **Metadata**, **Contents**, **Issues**, and **Pull requests**. Do not grant write permissions to monitored project repositories.
4. Open **Settings → Actions → General → Workflow permissions** and select **Read and write permissions**. This enables the workflow's built-in `GITHUB_TOKEN` to commit reports to this repository only.
5. Go to **Actions → Daily Project Monitor → Run workflow** to generate the first report.

Never paste the token into source code or chat. Store it only as the Actions secret. Replace it there if it expires or loses repository access.

## Schedule

The cron expression is `30 20 * * *` UTC, which corresponds to 02:00 the following day in India Standard Time. GitHub may delay scheduled workflows during high-load periods.

## Reports

Reports are saved in `reports/YYYY-MM-DD.md`. The first report establishes a baseline. Each following report compares daily counts against the previous dated report. A manual rerun on the same date updates that date's report rather than creating duplicate files.

## Notes

- GitHub Actions report commits are authored by `github-actions[bot]`; they are automation records, not personal coding contributions.
- The monitor excludes its own repository from monitored project metrics.
- Inactivity is calculated from `pushed_at`, not from issue or pull-request activity.
- PR and issue counts are based on updates during the reporting window, not just new openings.
- Repositories that the token cannot read are not silently considered inactive; API errors are recorded in the report.
