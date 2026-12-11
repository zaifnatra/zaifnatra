#!/usr/bin/env python3
"""
update_hike.py
Fetches the past 7 days of commit activity, converts lines of code to km,
picks a matching trail, and rewrites the HIKE block in README.md.
"""

import os
import re
import sys
import json
from html import escape
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
GITHUB_TOKEN = os.environ.get("GH_TOKEN", "")
GITHUB_USERNAME = os.environ.get("GH_USERNAME", "")
README_PATH = os.path.join(os.path.dirname(__file__), "..", "README.md")
LINES_PER_KM = 50

# ---------------------------------------------------------------------------
# Trail library — Québec, Eastern Canada, Adirondacks
# Each entry: (min_km, max_km, name, region, description, elevation_m)
# ---------------------------------------------------------------------------
TRAILS = [
    # Short — local Québec
    (0,   5,   "Parc du Mont-Royal loop",               "Montréal, QC",          "a lap around the mountain — practically a coffee run",                                      233),
    (5,   10,  "Sentier du Belvédère, Mont Saint-Bruno", "Montérégie, QC",        "through maple forest above the St. Lawrence plain",                                         218),
    (10,  18,  "Sentier des Contreforts segment",        "Laurentians, QC",       "rolling hardwood hills north of the city",                                                  420),
    (18,  28,  "Mont Orford summit loop",                "Estrie, QC",            "a proper summit scramble in the Eastern Townships",                                         853),
    (28,  40,  "Sentier de la Rivière-du-Nord",          "Laurentians, QC",       "following the river north through cedar and birch",                                         350),
    (40,  55,  "Mont Tremblant backcountry loop",        "Laurentians, QC",       "through old-growth forest to Québec's highest Laurentian peak",                             968),
    (55,  75,  "Tour du Mont-Mégantic",                  "Estrie, QC",            "circling a dark-sky reserve and an astronomical observatory",                              1105),
    (75,  100, "Sentier des Caps de Charlevoix",         "Charlevoix, QC",        "cliff-edge trails above the St. Lawrence with views that go on forever",                    600),
    (100, 125, "Corridor Aérobique — full traverse",     "Laurentians, QC",       "Québec's classic multi-use trail threading the pines end to end",                          500),
    (125, 155, "Parc de la Gaspésie — Mont Albert loop", "Gaspésie, QC",          "an arctic plateau above the treeline, caribou country",                                   1151),
    (155, 200, "Sentier international des Appalaches (QC segment)", "Gaspésie, QC","the Québec leg of the International Appalachian Trail along dramatic ridgelines",         1268),
    # Adirondacks
    (0,   7,   "Cascade Mountain",                      "Adirondacks, NY",       "the most-climbed High Peak — a short push to an open rocky summit",                       1295),
    (7,   16,  "Giant Mountain loop",                   "Adirondacks, NY",       "above treeline with long views over Lake Champlain and into Québec",                      1412),
    (16,  27,  "Marcy Dam to Avalanche Lake",            "Adirondacks, NY",       "through a glacial gorge to one of the Adirondacks' most dramatic spots",                   880),
    (27,  42,  "Mount Marcy via Van Hoevenberg",         "Adirondacks, NY",       "the highest point in New York — above the clouds on a clear day",                         1629),
    (42,  62,  "Algonquin and Wright Peak loop",         "Adirondacks, NY",       "two High Peaks in one push — alpine meadows and exposed ridgeline",                       1559),
    (62,  95,  "Great Range Traverse",                   "Adirondacks, NY",       "the crown jewel of Adirondack hiking — seven peaks in a single day",                      1559),
    (95,  135, "Northville–Placid Trail (south half)",   "Adirondacks, NY",       "through the remote Adirondack interior — wilderness ponds and boreal silence",             800),
    (135, 185, "Northville–Placid Trail (full)",         "Adirondacks, NY",       "170 km of true backcountry from the southern foothills to Lake Placid",                    900),
    # Longer regional routes
    (185, 270, "Long Trail — Vermont (full)",            "Vermont, USA",          "the oldest long-distance trail in the US, end to end through the Green Mountains",        1340),
    (270, 390, "Sentier national du Québec (central)",   "QC",                    "the spine of Québec's backcountry, deep into the Canadian Shield",                         900),
    (390, 560, "International Appalachian Trail (full)", "QC / NB / NL",          "from the end of the Appalachians in Québec to the Strait of Belle Isle",                  1268),
    (560, 9999,"Trans Canada Trail (QC section)",        "QC",                    "the longest trail network on Earth — a good chunk of it through Québec forest",            800),
]

# ---------------------------------------------------------------------------
# GitHub API helpers
# ---------------------------------------------------------------------------

def gh_get(url: str) -> dict | list:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "hike-readme-bot/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code} for {url}: {e.read().decode()}", file=sys.stderr)
        return []


def get_repos() -> list[str]:
    data = gh_get(
        f"https://api.github.com/users/{GITHUB_USERNAME}/repos"
        "?type=owner&sort=pushed&per_page=100"
    )
    return [r["full_name"] for r in data if isinstance(r, dict)]


def lines_this_week(repos: list[str]) -> tuple[int, int, int]:
    since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    until = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    total_add, total_del, commit_count = 0, 0, 0

    for repo in repos:
        commits = gh_get(
            f"https://api.github.com/repos/{repo}/commits"
            f"?author={GITHUB_USERNAME}&since={since}&until={until}&per_page=100"
        )
        if not isinstance(commits, list):
            continue
        for c in commits:
            sha = c.get("sha", "")
            if not sha:
                continue
            detail = gh_get(f"https://api.github.com/repos/{repo}/commits/{sha}")
            if not isinstance(detail, dict):
                continue
            stats = detail.get("stats", {})
            total_add += stats.get("additions", 0)
            total_del += stats.get("deletions", 0)
            commit_count += 1

    total_lines = total_add + total_del
    print(f"Scanned {commit_count} commits across {len(repos)} repos — {total_lines} lines total")
    return total_lines, total_add, total_del


def daily_breakdown(repos: list[str]) -> list[tuple[str, int]]:
    """Returns (full_day_name, lines) only for days where lines > 0."""
    results = []
    for i in range(6, -1, -1):
        day = datetime.now(timezone.utc) - timedelta(days=i)
        since = day.replace(hour=0, minute=0, second=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        until = day.replace(hour=23, minute=59, second=59).strftime("%Y-%m-%dT%H:%M:%SZ")
        day_lines = 0
        for repo in repos:
            commits = gh_get(
                f"https://api.github.com/repos/{repo}/commits"
                f"?author={GITHUB_USERNAME}&since={since}&until={until}&per_page=100"
            )
            if not isinstance(commits, list):
                continue
            for c in commits:
                sha = c.get("sha", "")
                if not sha:
                    continue
                detail = gh_get(f"https://api.github.com/repos/{repo}/commits/{sha}")
                if not isinstance(detail, dict):
                    continue
                stats = detail.get("stats", {})
                day_lines += stats.get("additions", 0) + stats.get("deletions", 0)
        if day_lines > 0:
            results.append((day.strftime("%A"), day_lines))

    return results


# ---------------------------------------------------------------------------
# Trail matching
# ---------------------------------------------------------------------------

def pick_trail(km: float) -> dict:
    for min_km, max_km, name, region, desc, elev in TRAILS:
        if min_km <= km < max_km:
            return {"name": name, "region": region, "desc": desc, "elev": elev}
    _, _, name, region, desc, elev = TRAILS[-1]
    return {"name": name, "region": region, "desc": desc, "elev": elev}


# ---------------------------------------------------------------------------
# README rendering
# ---------------------------------------------------------------------------

def build_day_table(breakdown: list[tuple[str, int]]) -> str:
    if not breakdown:
        return ""
    rows = [
        f"| {day} | {lines:,} | {lines / LINES_PER_KM:.1f} |"
        for day, lines in breakdown
    ]
    return "| Day | Lines changed | Equivalent km |\n| :--- | ---: | ---: |\n" + "\n".join(rows)


def render_block(
    total_lines: int,
    km: float,
    trail: dict,
    breakdown: list[tuple[str, int]],
) -> str:
    updated = datetime.now(timezone.utc).strftime("%b %d, %Y")
    summary = (
        f"**{km:,.1f} km** of trails traded for **{total_lines:,} lines** this week.\n\n"
        f"{escape(trail['name'])} · {escape(trail['region'])}"
        if total_lines else "A quiet week at the keyboard. A little room to wander."
    )
    day_table = build_day_table(breakdown)
    table_section = f"\n{day_table}\n" if day_table else ""
    return f"""<!-- HIKE:START -->
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/trail-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="assets/trail-light.svg">
  <img src="assets/trail-light.svg" width="800" alt="The trail not taken. A weekly field note from the keyboard.">
</picture>

{summary}

<details>
<summary>This week, in numbers</summary>
{table_section}
A playful conversion: {LINES_PER_KM} lines changed = 1 km. These are additions + deletions, not distance hiked.

<sub>Updated {updated} · Refreshes Sundays · [How it works](scripts/update_hike.py)</sub>
</details>
<!-- HIKE:END -->"""


# ---------------------------------------------------------------------------
# README updater
# ---------------------------------------------------------------------------

def update_readme(block: str) -> None:
    with open(README_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    pattern = r"<!-- HIKE:START -->.*?<!-- HIKE:END -->"
    if re.search(pattern, content, re.DOTALL):
        new_content = re.sub(pattern, block, content, flags=re.DOTALL)
    else:
        new_content = content.rstrip() + "\n\n" + block + "\n"

    with open(README_PATH, "w", encoding="utf-8") as f:
        f.write(new_content)

    print("README.md updated successfully.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    if not GITHUB_TOKEN or not GITHUB_USERNAME:
        sys.exit("Set GH_TOKEN and GH_USERNAME before fetching GitHub activity.")

    print(f"Fetching repos for @{GITHUB_USERNAME}...")
    repos = get_repos()
    print(f"Found {len(repos)} repos.")

    print("Counting lines from the past 7 days...")
    total_lines, additions, deletions = lines_this_week(repos)

    print("Building daily breakdown...")
    breakdown = daily_breakdown(repos)

    km = total_lines / LINES_PER_KM
    trail = pick_trail(km)

    print(f"Total: {total_lines:,} lines = {km:.1f} km -> {trail['name']}")

    block = render_block(total_lines, km, trail, breakdown)
    update_readme(block)


if __name__ == "__main__":
    main()