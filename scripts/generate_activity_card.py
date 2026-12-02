#!/usr/bin/env python3
"""
Generate light and dark GitHub activity dashboard SVGs for @Lterckski.

Fetches live contribution calendar, activity breakdown, and top repositories
from the GitHub GraphQL API (or reads from a local JSON file via --input).
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import pathlib
import sys
import urllib.request
from typing import Any

GRAPHQL_ENDPOINT = "https://api.github.com/graphql"

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    name
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
            weekday
          }
        }
      }
      commitContributionsByRepository(maxRepositories: 20) {
        repository {
          nameWithOwner
          isPrivate
          primaryLanguage {
            name
            color
          }
        }
        contributions {
          totalCount
        }
      }
      pullRequestContributionsByRepository(maxRepositories: 20) {
        repository {
          nameWithOwner
          isPrivate
          primaryLanguage {
            name
            color
          }
        }
        contributions {
          totalCount
        }
      }
    }
  }
}
"""

THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "card_bg": "#161b22",
        "card_border": "#30363d",
        "divider": "#21262d",
        "text_primary": "#f0f6fc",
        "text_secondary": "#c9d1d9",
        "text_muted": "#8b949e",
        "pill_bg": "#1c2430",
        "pill_border": "#2d3b4d",
        "pill_text": "#a9d8f0",
        "track_bg": "#21262d",
        "empty_cell": "#21262d",
        "empty_stroke": "#2b323b",
        "levels": {
            "NONE": "#21262d",
            "FIRST_QUARTILE": "#1b3550",
            "SECOND_QUARTILE": "#2c5d87",
            "THIRD_QUARTILE": "#5a9bc8",
            "FOURTH_QUARTILE": "#a9d8f0",
        },
        "bars": {
            "commits": "#a9d8f0",
            "prs": "#bdb0e2",
            "reviews": "#79c0ff",
            "issues": "#8b949e",
        },
        "icon_color": "#8b949e",
    },
    "light": {
        "card_bg": "#ffffff",
        "card_border": "#d0d7de",
        "divider": "#eaeef2",
        "text_primary": "#1f2328",
        "text_secondary": "#3c475c",
        "text_muted": "#656d76",
        "pill_bg": "#f0f6fa",
        "pill_border": "#cde0ee",
        "pill_text": "#1a6b9e",
        "track_bg": "#eaeef2",
        "empty_cell": "#eff2f5",
        "empty_stroke": "#e1e5ea",
        "levels": {
            "NONE": "#eff2f5",
            "FIRST_QUARTILE": "#d2e6f3",
            "SECOND_QUARTILE": "#87bfe0",
            "THIRD_QUARTILE": "#3b8ec2",
            "FOURTH_QUARTILE": "#1a6b9e",
        },
        "bars": {
            "commits": "#1a6b9e",
            "prs": "#684ea6",
            "reviews": "#2f81f7",
            "issues": "#656d76",
        },
        "icon_color": "#656d76",
    },
}

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fetch_github_data(username: str, token: str) -> dict[str, Any]:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_ENDPOINT,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "Lterckski-Activity-Card-Generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GitHub GraphQL errors: {data['errors']}")
    return data


def aggregate_top_repos(collection: dict[str, Any], limit: int = 5) -> tuple[list[dict[str, Any]], int]:
    """Aggregate public repo contributions (commits + PRs) and return top N + remaining count."""
    repo_map: dict[str, dict[str, Any]] = {}
    for key in ("commitContributionsByRepository", "pullRequestContributionsByRepository"):
        for entry in collection.get(key, []):
            repo = entry["repository"]
            if repo.get("isPrivate"):
                continue
            name = repo["nameWithOwner"]
            count = entry["contributions"]["totalCount"]
            lang = repo.get("primaryLanguage") or {}
            if name not in repo_map:
                repo_map[name] = {
                    "name": name,
                    "count": 0,
                    "lang": lang.get("name"),
                    "lang_color": lang.get("color"),
                }
            repo_map[name]["count"] += count

    ranked = sorted(repo_map.values(), key=lambda r: (-r["count"], r["name"].lower()))
    top = ranked[:limit]
    remaining = max(0, len(ranked) - limit)
    return top, remaining


def icon_commit(x: float, y: float, color: str) -> str:
    return (
        f'<g transform="translate({x},{y})" fill="none" stroke="{color}" stroke-width="1.4" stroke-linecap="round">'
        f'<circle cx="7" cy="7" r="2.6"/>'
        f'<line x1="1.2" y1="7" x2="4.4" y2="7"/>'
        f'<line x1="9.6" y1="7" x2="12.8" y2="7"/>'
        f"</g>"
    )


def icon_pr(x: float, y: float, color: str) -> str:
    return (
        f'<g transform="translate({x},{y})" fill="none" stroke="{color}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round">'
        f'<circle cx="3.8" cy="3.5" r="1.6"/>'
        f'<circle cx="3.8" cy="10.8" r="1.6"/>'
        f'<circle cx="10.4" cy="10.8" r="1.6"/>'
        f'<line x1="3.8" y1="5.1" x2="3.8" y2="9.2"/>'
        f'<path d="M10.4 9.2 V5.6 C10.4 4.2 9.4 3.5 8.0 3.5 H6.8"/>'
        f"</g>"
    )


def icon_review(x: float, y: float, color: str) -> str:
    return (
        f'<g transform="translate({x},{y})" fill="none" stroke="{color}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round">'
        f'<rect x="1.8" y="2.2" width="10.4" height="8.2" rx="1.8"/>'
        f'<path d="M4.6 10.4 L3.6 12.6 L6.6 10.4"/>'
        f'<path d="M5.1 6.3 L6.5 7.7 L9.1 5.1"/>'
        f"</g>"
    )


def icon_issue(x: float, y: float, color: str) -> str:
    return (
        f'<g transform="translate({x},{y})" fill="none" stroke="{color}" stroke-width="1.35">'
        f'<circle cx="7" cy="7" r="5.2"/>'
        f'<circle cx="7" cy="7" r="1.3" fill="{color}" stroke="none"/>'
        f"</g>"
    )


def icon_repo(x: float, y: float, color: str) -> str:
    return (
        f'<g transform="translate({x},{y})" fill="none" stroke="{color}" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round">'
        f'<path d="M3 2.2 H10.6 C11.1 2.2 11.5 2.6 11.5 3.1 V11.5 C11.5 11.8 11.2 12 10.9 12 H4.1 C3.5 12 3 11.5 3 10.9 V2.2 Z"/>'
        f'<path d="M3 9.7 H11.5"/>'
        f'<line x1="5.3" y1="2.2" x2="5.3" y2="9.7"/>'
        f"</g>"
    )


def render_svg(data: dict[str, Any], theme_name: str, site_label: str = "lutherdira.me") -> str:
    t = THEMES[theme_name]
    user = data["data"]["user"]
    login = user["login"]
    col = user["contributionsCollection"]
    cal = col["contributionCalendar"]
    total_contributions = cal["totalContributions"]
    weeks = cal["weeks"]

    # Show the most recent 28 weeks (~6.5 months) for crisp, balanced proportions
    visible_weeks = weeks[-28:] if len(weeks) >= 28 else weeks

    # Determine year label from latest date
    last_date_str = visible_weeks[-1]["contributionDays"][-1]["date"]
    year_label = last_date_str.split("-")[0]

    commits = col["totalCommitContributions"]
    prs = col["totalPullRequestContributions"]
    reviews = col["totalPullRequestReviewContributions"]
    issues = col["totalIssueContributions"]
    private_count = col["restrictedContributionsCount"]

    top_repos, remaining_repos = aggregate_top_repos(col, limit=5)

    # Layout constants
    width = 600
    pad_x = 28

    # Heatmap geometry
    cell_size = 14
    cell_gap = 4
    step = cell_size + cell_gap  # 18px
    grid_x = pad_x + 40  # space for Mon/Wed/Fri labels
    grid_y = 98

    parts: list[str] = []

    # Header
    parts.append(
        f'<text x="{pad_x}" y="36" class="handle">@{html.escape(login)}</text>'
    )
    # Right-aligned subtle domain badge
    pill_w = 104
    pill_x = width - pad_x - pill_w
    parts.append(
        f'<rect x="{pill_x}" y="20" width="{pill_w}" height="22" rx="11" '
        f'fill="{t["pill_bg"]}" stroke="{t["pill_border"]}" stroke-width="1"/>'
        f'<text x="{pill_x + pill_w / 2}" y="34.5" text-anchor="middle" class="pill">{html.escape(site_label)}</text>'
    )

    # Total contributions subheader (single text element for exact kerning)
    parts.append(
        f'<text x="{pad_x}" y="64"><tspan class="total-num">{total_contributions:,}</tspan>'
        f'<tspan class="total-sub"> contributions in {year_label}</tspan></text>'
    )

    # Month labels above heatmap (skip a 1-week partial leading month so spacing stays even)
    last_month = None
    last_label_x = -999
    for w_idx, week in enumerate(visible_weeks):
        days = week["contributionDays"]
        if not days:
            continue
        first_day = dt.date.fromisoformat(days[0]["date"])
        if first_day.month != last_month:
            # If week 0 is just the last few days of a month, skip its label so the next full month gets shown
            if w_idx == 0 and len(visible_weeks) > 1:
                next_day = dt.date.fromisoformat(visible_weeks[1]["contributionDays"][0]["date"])
                if next_day.month != first_day.month:
                    last_month = first_day.month
                    continue
            label_x = grid_x + w_idx * step
            if label_x - last_label_x >= 36:
                month_text = MONTH_NAMES[first_day.month - 1]
                parts.append(f'<text x="{label_x}" y="{grid_y - 10}" class="axis">{month_text}</text>')
                last_label_x = label_x
            last_month = first_day.month

    # Weekday labels (Mon=1, Wed=3, Fri=5)
    for wd, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        y = grid_y + wd * step + 10.5
        parts.append(f'<text x="{pad_x}" y="{y}" class="axis">{label}</text>')

    # Heatmap cells
    for w_idx, week in enumerate(visible_weeks):
        x = grid_x + w_idx * step
        for day in week["contributionDays"]:
            wd = day["weekday"]
            y = grid_y + wd * step
            lvl = day["contributionLevel"]
            fill = t["levels"].get(lvl, t["empty_cell"])
            if lvl == "NONE":
                parts.append(
                    f'<rect x="{x}" y="{y}" width="{cell_size}" height="{cell_size}" rx="3" '
                    f'fill="{fill}" stroke="{t["empty_stroke"]}" stroke-width="0.75"/>'
                )
            else:
                parts.append(
                    f'<rect x="{x}" y="{y}" width="{cell_size}" height="{cell_size}" rx="3" fill="{fill}"/>'
                )

    # Legend (Less [][][][][] More)
    legend_y = grid_y + 7 * step + 10
    legend_right = grid_x + len(visible_weeks) * step - cell_gap
    level_order = ["NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"]
    sq = 11
    sq_gap = 3.5
    more_x = legend_right
    parts.append(f'<text x="{more_x}" y="{legend_y + 9.5}" text-anchor="end" class="axis">More</text>')
    squares_end = more_x - 34
    squares_start = squares_end - (len(level_order) * (sq + sq_gap) - sq_gap)
    parts.append(f'<text x="{squares_start - 7}" y="{legend_y + 9.5}" text-anchor="end" class="axis">Less</text>')
    for idx, lvl in enumerate(level_order):
        sx = squares_start + idx * (sq + sq_gap)
        fill = t["levels"][lvl]
        stroke_attr = f' stroke="{t["empty_stroke"]}" stroke-width="0.75"' if lvl == "NONE" else ""
        parts.append(f'<rect x="{sx:.1f}" y="{legend_y}" width="{sq}" height="{sq}" rx="2.5" fill="{fill}"{stroke_attr}/>')

    # Divider 1
    y_cursor = legend_y + 24
    parts.append(f'<line x1="{pad_x}" y1="{y_cursor}" x2="{width - pad_x}" y2="{y_cursor}" stroke="{t["divider"]}" stroke-width="1"/>')

    # Activity Overview
    y_cursor += 24
    parts.append(f'<text x="{pad_x}" y="{y_cursor}" class="section-title">Activity overview</text>')
    y_cursor += 16

    activity_rows = [
        ("Commits", commits, t["bars"]["commits"], icon_commit),
        ("Pull requests", prs, t["bars"]["prs"], icon_pr),
        ("Code reviews", reviews, t["bars"]["reviews"], icon_review),
        ("Issues", issues, t["bars"]["issues"], icon_issue),
    ]
    max_val = max((r[1] for r in activity_rows), default=1) or 1
    bar_x = pad_x + 126
    bar_w = width - pad_x - bar_x - 48
    bar_h = 7

    for label, count, color, icon_fn in activity_rows:
        parts.append(icon_fn(pad_x, y_cursor - 1, t["icon_color"]))
        parts.append(f'<text x="{pad_x + 22}" y="{y_cursor + 10}" class="row-label">{label}</text>')
        parts.append(f'<rect x="{bar_x}" y="{y_cursor + 2.5}" width="{bar_w}" height="{bar_h}" rx="3.5" fill="{t["track_bg"]}"/>')
        if count > 0:
            fill_w = max(8.0, (count / max_val) * bar_w)
            parts.append(f'<rect x="{bar_x}" y="{y_cursor + 2.5}" width="{fill_w:.1f}" height="{bar_h}" rx="3.5" fill="{color}"/>')
        count_class = "row-count" if count > 0 else "row-count-zero"
        parts.append(f'<text x="{width - pad_x}" y="{y_cursor + 10}" text-anchor="end" class="{count_class}">{count:,}</text>')
        y_cursor += 24

    if private_count > 0:
        parts.append(
            f'<text x="{pad_x}" y="{y_cursor + 6}" class="muted-note">+{private_count:,} contributions in private repositories</text>'
        )
        y_cursor += 20

    # Divider 2
    y_cursor += 8
    parts.append(f'<line x1="{pad_x}" y1="{y_cursor}" x2="{width - pad_x}" y2="{y_cursor}" stroke="{t["divider"]}" stroke-width="1"/>')

    # Top Repositories
    y_cursor += 24
    parts.append(f'<text x="{pad_x}" y="{y_cursor}" class="section-title">Top repositories</text>')
    y_cursor += 16

    for repo in top_repos:
        full_name = repo["name"]
        owner, name = full_name.split("/", 1)
        count = repo["count"]
        parts.append(icon_repo(pad_x, y_cursor - 1, t["icon_color"]))
        parts.append(
            f'<text x="{pad_x + 22}" y="{y_cursor + 10}" class="repo-owner">'
            f'{html.escape(owner)}/<tspan class="repo-name">{html.escape(name)}</tspan></text>'
        )
        parts.append(
            f'<text x="{width - pad_x}" y="{y_cursor + 10}" text-anchor="end" class="row-count">{count:,}</text>'
        )
        y_cursor += 24

    if remaining_repos > 0:
        parts.append(
            f'<text x="{pad_x}" y="{y_cursor + 6}" class="muted-note">+{remaining_repos} more public repositories</text>'
        )
        y_cursor += 16

    height = int(y_cursor + 16)

    css = f"""
    .handle {{
      font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
      font-size: 13.5px;
      font-weight: 600;
      fill: {t["text_primary"]};
    }}
    .pill {{
      font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
      font-size: 10.5px;
      font-weight: 500;
      fill: {t["pill_text"]};
    }}
    .total-num {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 17px;
      font-weight: 700;
      fill: {t["text_primary"]};
    }}
    .total-sub {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 14px;
      font-weight: 400;
      fill: {t["text_muted"]};
    }}
    .axis {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 11px;
      fill: {t["text_muted"]};
    }}
    .section-title {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 13px;
      font-weight: 600;
      fill: {t["text_primary"]};
    }}
    .row-label {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 12.5px;
      fill: {t["text_secondary"]};
    }}
    .row-count {{
      font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
      font-size: 12.5px;
      font-weight: 500;
      fill: {t["text_secondary"]};
    }}
    .row-count-zero {{
      font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
      font-size: 12.5px;
      fill: {t["text_muted"]};
    }}
    .repo-owner {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 12.5px;
      fill: {t["text_muted"]};
    }}
    .repo-name {{
      font-weight: 600;
      fill: {t["text_primary"]};
    }}
    .muted-note {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 11.5px;
      fill: {t["text_muted"]};
    }}
    """

    body = "\n  ".join(parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="GitHub activity overview for @{html.escape(login)}">\n'
        f"  <style>{css}</style>\n"
        f'  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" '
        f'fill="{t["card_bg"]}" stroke="{t["card_border"]}" stroke-width="1"/>\n'
        f"  {body}\n"
        f"</svg>\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate GitHub activity SVGs.")
    parser.add_argument("--username", default=os.environ.get("GITHUB_USERNAME", "Lterckski"))
    parser.add_argument("--input", type=pathlib.Path, help="Optional local GraphQL JSON file")
    parser.add_argument("--output-dir", type=pathlib.Path, default=pathlib.Path("assets"))
    args = parser.parse_args()

    if args.input:
        data = json.loads(args.input.read_text(encoding="utf-8"))
    else:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not token:
            print("Error: GITHUB_TOKEN environment variable is required.", file=sys.stderr)
            return 1
        data = fetch_github_data(args.username, token)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    for theme in ("light", "dark"):
        svg = render_svg(data, theme)
        out_path = args.output_dir / f"activity-{theme}.svg"
        out_path.write_text(svg, encoding="utf-8")
        print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
