#!/usr/bin/env python3
"""Render both GitHub profile plates from a local snapshot or authenticated GraphQL."""
import argparse
import json
import os
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
QUERY = """
query Profile($login: String!, $after: String) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
    repositories(first: 50, after: $after, ownerAffiliations: [OWNER]) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        isPrivate isFork
        languages(first: 100) {
          pageInfo { hasNextPage }
          edges { size node { name } }
        }
      }
    }
  }
}
"""


def fetch():
    token = os.environ.get("GH_STATS_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ValueError("--fetch requires GH_STATS_TOKEN or GITHUB_TOKEN")
    variables = {"login": os.environ.get("GITHUB_USERNAME", "ruchir321"), "after": None}
    nodes = []
    while True:
        request = Request(
            "https://api.github.com/graphql",
            data=json.dumps({"query": QUERY, "variables": variables}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
        if result.get("errors"):
            raise ValueError("GitHub GraphQL error: " + result["errors"][0]["message"])
        user = result["data"]["user"]
        if not user:
            raise ValueError("GitHub user unavailable")
        repos = user["repositories"]
        nodes.extend(repos["nodes"])
        page = repos["pageInfo"]
        if not page["hasNextPage"]:
            repos["nodes"] = nodes
            return user
        variables["after"] = page["endCursor"]


@dataclass
class Stats:
    synced: date
    total_contributions: int
    weekly_totals: list
    active_days: int
    active_streak: int
    total_repos: int
    public_repos: int
    top_languages: list

    @property
    def peak_week(self):
        return max(self.weekly_totals)


def summarize(user):
    calendar = user["contributionsCollection"]["contributionCalendar"]
    weekly = []
    dates = []
    active = set()
    for week in calendar["weeks"]:
        days = week["contributionDays"]
        weekly.append(sum(day["contributionCount"] for day in days))
        for day in days:
            when = date.fromisoformat(day["date"])
            dates.append(when)
            if day["contributionCount"] > 0:
                active.add(when)
    streak = 0
    if active:
        latest = max(active)
        while latest - timedelta(days=streak) in active:
            streak += 1

    repos = user["repositories"]
    nodes = repos["nodes"]
    if len(nodes) != repos["totalCount"]:
        raise ValueError("Incomplete repository list")
    sizes = Counter()
    for repo in nodes:
        if repo["isFork"]:
            continue
        languages = repo["languages"]
        if languages.get("pageInfo", {}).get("hasNextPage"):
            raise ValueError("Incomplete language list for a repository with over 100 languages")
        for edge in languages["edges"]:
            if edge["size"] > 0:
                sizes[edge["node"]["name"]] += edge["size"]
    total = sum(sizes.values())
    top = sizes.most_common(5)
    other = total - sum(size for _, size in top)
    if other * 200 > total:
        top.append(("Other", other))
    return Stats(
        max(dates), calendar["totalContributions"], weekly, len(active), streak,
        repos["totalCount"], sum(not repo["isPrivate"] for repo in nodes),
        [(name, 100 * size / total) for name, size in top],
    )


@dataclass(frozen=True)
class Theme:
    paper: str
    elevated: str
    surface: str
    ink: str
    secondary: str
    muted: str
    rule: str
    accent: str
    wash: str
    positive: str
    status: str
    soft: str
    palette: tuple


THEMES = {
    "light": Theme(
        "#F5F5F2", "#FDFDFB", "#ECECE7", "#0E1015", "#3B4049", "#555B66",
        "#D6D8DC", "#1E40AF", "#E8EEFC", "#059669", "#057A55", "#E6F5EF",
        ("#1E40AF", "#057A55", "#D98A2B", "#7C3AED", "#555B66", "#94A3B8"),
    ),
    "dark": Theme(
        "#0D1017", "#1C2230", "#151923", "#F3F4F6", "#C5CAD4", "#8E96A5",
        "#262D3D", "#6B9BFF", "#162344", "#10B981", "#34D399", "#102922",
        ("#6B9BFF", "#34D399", "#E5A43E", "#C4B5FD", "#8E96A5", "#475569"),
    ),
}


def cadence(stats, t):
    values = stats.weekly_totals
    peak = stats.peak_week
    step = 500 / max(1, len(values) - 1)
    ys = [199 - 58 * value / max(peak, 1) for value in values]
    # Limit Catmull-Rom tangents at extrema so flat weeks stay on the baseline.
    slopes = [0.0] * len(ys)
    for i in range(1, len(ys) - 1):
        left, right = ys[i] - ys[i - 1], ys[i + 1] - ys[i]
        if left * right > 0:
            slopes[i] = (1 if left > 0 else -1) * min(
                abs(left + right) / 2, 2 * abs(left), 2 * abs(right)
            )
    path = f"M34 {ys[0]:.3f}"
    for i in range(1, len(ys)):
        x = 34 + step * i
        path += (f" C{x - 2*step/3:.3f} {ys[i-1] + slopes[i-1]/3:.3f}"
                 f" {x - step/3:.3f} {ys[i] - slopes[i]/3:.3f} {x:.3f} {ys[i]:.3f}")
    px = 34 + step * values.index(peak)
    grid = "".join(f"M34 {y}H534" for y in (141, 160, 180, 199))
    ticks = "".join(f"M{34 + i * 125} 138V199" for i in range(5))
    return f"""
  <rect class="well" x="20" y="104" width="528" height="110" rx="7"/>
  <text class="label" x="34" y="124">WEEKLY CONTRIBUTIONS</text>
  <rect x="406" y="111" width="128" height="18" rx="5" fill="{t.wash}"/>
  <text x="470" y="123.5" text-anchor="middle" fill="{t.accent}" font-weight="bold">PEAK: {peak:,} / WK</text>
  <path d="{grid}{ticks}" fill="none" stroke="{t.rule}" stroke-dasharray="2 3"/>
  <path d="{path} L534 199 H34 Z" fill="url(#area)"/>
  <path d="{path}" fill="none" stroke="{t.accent}" stroke-width="2" stroke-linecap="round"/>
  <circle cx="{px:.3f}" cy="{min(ys)}" r="3.5" fill="{t.accent}" stroke="{t.elevated}" stroke-width="1.5"/>
  <g clip-path="url(#plot)">
  <g class="moving">
    <animateMotion dur="14s" repeatCount="indefinite" calcMode="paced" path="{path}"/>
    <circle r="10" fill="url(#glow)"/>
    <circle r="3" fill="{t.elevated}" stroke="{t.accent}" stroke-width="1.8"/>
  </g>
  </g>"""


def mix(languages, t):
    bars, labels = [], []
    x = 576
    for i, (name, share) in enumerate(languages):
        color = t.palette[i]
        width = 250 * share / 100
        bars.append(f'<rect x="{x:.3f}" y="133" width="{width:.3f}" height="9" fill="{color}"/>')
        x += width
        start, end = (576, 710) if i < 3 else (724, 826)
        y = 161 + 18 * (i % 3)
        limit = end - start - 44
        fit = f' textLength="{limit}" lengthAdjust="spacingAndGlyphs"' if len(name)*6 > limit else ""
        labels.append(f"""
  <rect x="{start}" y="{y-7}" width="7" height="7" rx="2" fill="{color}"/>
  <text class="name" x="{start+12}" y="{y}"{fit}>{escape(name)}</text>
  <text x="{end}" y="{y}" text-anchor="end">{share:.1f}%</text>""")
    if bars:
        bars.append('<rect class="moving sheen" x="526" y="133" width="48" height="9" fill="url(#shine)"/>')
    else:
        labels.append('<text x="576" y="164">No language data</text>')
    return f"""
  <rect class="well" x="562" y="104" width="278" height="110" rx="7"/>
  <text class="label" x="576" y="124">LANGUAGE MIX <tspan fill="{t.muted}" font-weight="normal">(OWNED, NON-FORK)</tspan></text>
  <g clip-path="url(#bar)">
    <rect x="576" y="133" width="250" height="9" fill="{t.surface}"/>
    {''.join(bars)}
  </g>{''.join(labels)}"""


def render(s, t):
    cards = []
    for i, (value, unit, label) in enumerate([
        (s.total_contributions, "", "CONTRIBUTIONS 52W"),
        (s.active_streak, "DAYS", "ACTIVE STREAK"),
        (s.total_repos, "", f"REPOSITORIES · {s.public_repos} PUBLIC"),
        (s.active_days, "DAYS", "ACTIVE CODING DAYS"),
    ]):
        cards.append(f"""
  <g transform="translate({20 + 208*i} 44)">
    <rect class="well" width="196" height="50" rx="7"/>
    <text x="13" y="25" class="value">{value:,}<tspan dx="5" class="label">{unit}</tspan></text>
    <text x="14" y="41" class="label">{label}</text>
  </g>""")
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 228" width="860" height="228" role="img" aria-labelledby="title desc">
  <title id="title">GitHub telemetry through {s.synced} UTC</title>
  <desc id="desc">{s.total_contributions:,} contributions across {s.active_days} active days. Latest streak of {s.active_streak} days. {s.total_repos} repositories, {s.public_repos} public. Peak week of {s.peak_week:,} contributions. Language mix by bytes in owned non-fork repositories. {', '.join(f'{escape(n)} {p:.1f}%' for n,p in s.top_languages)}</desc>
  <style>
    svg {{ fill: {t.ink}; font: 10px ui-monospace, Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; }}
    .head {{ fill: {t.muted}; letter-spacing: 1.4px; white-space: pre; }}
    .well {{ fill: {t.elevated}; stroke: {t.rule}; }}
    .value {{ font: bold 25px Georgia, 'Times New Roman', serif; }}
    .label {{ font: bold 9.5px ui-monospace, Menlo, Consolas, monospace; letter-spacing: .85px; fill: {t.secondary}; }}
    .name {{ font: 10.5px 'Segoe UI', Helvetica, Arial, sans-serif; fill: {t.secondary}; }}
    .pulse {{ animation: ping 2.6s ease-out infinite; }}
    .sheen {{ animation: sweep 6s ease-in-out infinite; }}
    @keyframes ping {{ 0% {{ r: 3px; opacity: .7 }} 80%,100% {{ r: 9px; opacity: 0 }} }}
    @keyframes sweep {{ 0%,30% {{ transform: translateX(0) }} 85%,100% {{ transform: translateX(302px) }} }}
    @media (prefers-reduced-motion: reduce) {{ .moving {{ display: none; animation: none; }} }}
  </style>
  <defs>
    <linearGradient id="area" x2="0" y2="1">
      <stop stop-color="{t.accent}" stop-opacity=".42"/>
      <stop offset="1" stop-color="{t.accent}" stop-opacity=".04"/>
    </linearGradient>
    <radialGradient id="glow">
      <stop stop-color="{t.accent}" stop-opacity=".8"/>
      <stop offset="1" stop-color="{t.accent}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="shine">
      <stop stop-color="{t.elevated}" stop-opacity="0"/>
      <stop offset=".5" stop-color="{t.ink if t == THEMES['dark'] else t.elevated}" stop-opacity=".32"/>
      <stop offset="1" stop-color="{t.elevated}" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="plot"><rect x="22" y="130" width="524" height="82"/></clipPath>
    <clipPath id="bar"><rect x="576" y="133" width="250" height="9" rx="4.5"/></clipPath>
  </defs>
  <rect x=".5" y=".5" width="859" height="227" rx="10" fill="{t.paper}" stroke="{t.rule}"/>
  <path d="M1 33.5H859" stroke="{t.rule}"/>
  <text class="head" x="20" y="21"><tspan fill="{t.accent}" font-weight="bold">PLATE 02</tspan>  //  LIVE GITHUB TELEMETRY  //  52-WEEK CADENCE</text>
  <rect x="670" y="7" width="170" height="20" rx="10" fill="{t.soft}"/>
  <circle class="moving pulse" cx="683" cy="17" r="4" fill="{t.positive}"/>
  <circle cx="683" cy="17" r="3.25" fill="{t.positive}"/>
  <text x="695" y="20.5" fill="{t.status}" letter-spacing=".5">SYNCED {s.synced} UTC</text>
  {''.join(cards)}
  {cadence(s, t)}
  {mix(s.top_languages, t)}
</svg>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="query GitHub instead of reading data/github_stats.json")
    args = parser.parse_args()
    try:
        if args.fetch:
            user = fetch()
        else:
            with (ROOT / "data/github_stats.json").open(encoding="utf-8") as snapshot:
                user = json.load(snapshot)["data"]["user"]
        stats = summarize(user)
        for theme, colors in THEMES.items():
            svg = render(stats, colors)
            ElementTree.fromstring(svg)
            (ROOT / f"assets/telemetry-{theme}.svg").write_text(svg, encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError, ElementTree.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
