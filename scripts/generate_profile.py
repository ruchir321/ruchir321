#!/usr/bin/env python3
"""Generate Spatial Civic Atlas dual-theme SVGs and live Markdown feed for ruchir321."""
from __future__ import annotations

import argparse
import email.utils
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_USERNAME = "ruchir321"
USER_AGENT = "ruchir321-profile-sync/1.0 (+https://github.com/ruchir321/ruchir321)"
TORONTO_LAB_URL = (
    "https://raw.githubusercontent.com/ruchir321/"
    "tothedata-open-data-lab/main/docs/data/toronto-lab.json"
)
RSS_FEED_URL = "https://tothedata.org/rss.xml"
GRAPHQL_URL = "https://api.github.com/graphql"

# Authored flagship forks included alongside owned public repositories for language & shipping telemetry.
FLAGSHIP_FORKS: frozenset[str] = frozenset(
    {
        "ckan-mcp-server",
        "freight-flow",
        "Betting-Against-Beta",
    }
)

# Public repositories tracked in the "Latest Writing & Shipping" feed (never private repos, never profile repo itself).
SHIPPING_REPOS: frozenset[str] = frozenset(
    {
        "tothedata-open-data-lab",
        "ckan-mcp-server",
        "ruchir321.github.io",
        "freight-flow",
        "Betting-Against-Beta",
        "world-bicycle-day",
        "HR-Analytics-Canada-Retail",
        "BAMS-508",
        "image-colorization-lab",
    }
)

# Generated or notebook-output formats excluded from the core engineering language bar.
EXCLUDED_LANGUAGES: frozenset[str] = frozenset(
    {
        "Jupyter Notebook",
        "HTML",
        "CSS",
        "SCSS",
    }
)

FEED_START_MARKER = "<!-- live-feed:start -->"
FEED_END_MARKER = "<!-- live-feed:end -->"

GRAPHQL_QUERY = """
query Profile($login: String!, $after: String) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
    repositories(first: 100, after: $after, ownerAffiliations: [OWNER], privacy: PUBLIC) {
      totalCount
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        name
        url
        isFork
        isArchived
        pushedAt
        defaultBranchRef {
          target {
            ... on Commit {
              committedDate
              message
              messageHeadline
              oid
            }
          }
        }
        languages(first: 100) {
          pageInfo {
            hasNextPage
          }
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class Theme:
    name: str
    canvas: str
    surface: str
    elevated: str
    ink: str
    secondary: str
    muted: str
    rule: str
    rule_strong: str
    accent_text: str
    accent_fill: str
    accent_soft: str
    teal: str
    teal_soft: str
    amber: str
    slate: str
    slate_muted: str
    kpd: tuple[str, str, str, str, str, str]

    @property
    def language_palette(self) -> tuple[str, ...]:
        return (self.accent_fill, self.teal, self.amber, self.slate, self.slate_muted)


# Exact Spatial Civic Atlas color tokens synced with tothedata.org (src/styles/tokens.css).
THEMES: dict[str, Theme] = {
    "light": Theme(
        name="light",
        canvas="#F4F3EE",
        surface="#ECEAE2",
        elevated="#FFFFFF",
        ink="#111111",
        secondary="#3B3A36",
        muted="#595751",
        rule="#DAD7CE",
        rule_strong="#B8B4A8",
        accent_text="#A93412",
        accent_fill="#C8431B",
        accent_soft="#F7E6DF",
        teal="#0F766E",
        teal_soft="#DFEEEC",
        amber="#9A5507",
        slate="#334155",
        slate_muted="#64748B",
        kpd=("#E7E5DC", "#CCE0DC", "#9BC8C1", "#63ABA2", "#2C8C83", "#0F6860"),
    ),
    "dark": Theme(
        name="dark",
        canvas="#0D0E10",
        surface="#101115",
        elevated="#15161A",
        ink="#F4F3EE",
        secondary="#C9C8C0",
        muted="#9A9890",
        rule="#262830",
        rule_strong="#3E4250",
        accent_text="#F58A67",
        accent_fill="#F07148",
        accent_soft="#2B1A15",
        teal="#2DD4BF",
        teal_soft="#122926",
        amber="#F59E0B",
        slate="#94A3B8",
        slate_muted="#64748B",
        kpd=("#1A1C22", "#1A2F2E", "#194945", "#176A63", "#199488", "#2DD4BF"),
    ),
}


def _http_get_bytes(url: str, *, headers: dict[str, str] | None = None, timeout: int = 25) -> bytes:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    request = Request(url, headers=req_headers)
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def _http_post_json(
    url: str, payload: dict[str, Any], *, headers: dict[str, str] | None = None, timeout: int = 25
) -> dict[str, Any]:
    req_headers = {"User-Agent": USER_AGENT, "Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    request = Request(url, data=json.dumps(payload).encode("utf-8"), headers=req_headers)
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def clean_prose(text: str, *, max_len: int = 98) -> str:
    """Normalize text for safe Markdown tables and SVG labels without em dashes or pipes."""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    cleaned = cleaned.replace("\u2014", ", ").replace("|", "-")
    cleaned = re.sub(r"\s+,", ",", cleaned)
    if len(cleaned) > max_len:
        cut = cleaned[: max_len - 3]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        cleaned = cut.rstrip(" ,;:-(") + "..."
    return cleaned


def clean_commit_headline(headline: str) -> str:
    """Turn raw git commit headlines into readable shipping summaries."""
    text = clean_prose(headline, max_len=78)
    merge_match = re.match(r"^Merge pull request #(\d+) from [^/]+/(.+)$", text)
    if merge_match:
        pr_num, branch = merge_match.groups()
        branch_label = branch.replace("feat/", "").replace("fix/", "").replace("-", " ").replace("_", " ")
        return clean_prose(f"Merged PR #{pr_num}: {branch_label}", max_len=78)
    return text


def format_rows_short(rows: int) -> str:
    if rows >= 1_000_000:
        return f"{(rows // 100_000) / 10:.1f}M+"
    if rows >= 1_000:
        return f"{rows / 1_000:.1f}K"
    return f"{rows:,}"


def format_month_label(iso_date: str) -> str:
    try:
        parsed = date.fromisoformat(iso_date)
        return parsed.strftime("%b %Y").upper()
    except ValueError:
        return iso_date[:7].upper()


def summarize_github_graphql(user: dict[str, Any]) -> dict[str, Any]:
    """Summarize GitHub GraphQL user payload into strictly public telemetry."""
    calendar = user["contributionsCollection"]["contributionCalendar"]
    weeks = calendar["weeks"]
    weekly_totals: list[int] = []
    dates: list[date] = []
    active_dates: set[date] = set()

    for week in weeks:
        days = week["contributionDays"]
        weekly_totals.append(sum(int(day["contributionCount"]) for day in days))
        for day in days:
            day_date = date.fromisoformat(day["date"])
            dates.append(day_date)
            if int(day["contributionCount"]) > 0:
                active_dates.add(day_date)

    if not dates:
        raise ValueError("Contribution calendar returned zero dates")

    synced_date = max(dates)
    window_start = min(dates)
    streak = 0
    if active_dates:
        latest_active = max(active_dates)
        while latest_active - timedelta(days=streak) in active_dates:
            streak += 1

    repos_block = user["repositories"]
    nodes = repos_block["nodes"]

    language_bytes: Counter[str] = Counter()
    fallback_bytes: Counter[str] = Counter()
    shipping_commits: list[dict[str, str]] = []

    for repo in nodes:
        if repo.get("isArchived"):
            continue
        name = repo["name"]
        is_fork = bool(repo.get("isFork"))
        if is_fork and name not in FLAGSHIP_FORKS:
            continue

        edges = repo.get("languages", {}).get("edges", [])
        for edge in edges:
            size = int(edge["size"])
            lang = edge["node"]["name"]
            if size <= 0:
                continue
            fallback_bytes[lang] += size
            if lang not in EXCLUDED_LANGUAGES:
                language_bytes[lang] += size

        if name in SHIPPING_REPOS:
            target = (repo.get("defaultBranchRef") or {}).get("target") or {}
            raw_message = (target.get("message") or target.get("messageHeadline") or "").splitlines()
            headline = raw_message[0].strip() if raw_message else ""
            committed = (target.get("committedDate") or repo.get("pushedAt") or "")[:10]
            oid = (target.get("oid") or "")[:7]
            repo_url = repo.get("url") or f"https://github.com/{DEFAULT_USERNAME}/{name}"
            if headline and committed:
                shipping_commits.append(
                    {
                        "date": committed,
                        "repo": name,
                        "title": clean_commit_headline(headline),
                        "url": f"{repo_url}/commit/{oid}" if oid else repo_url,
                    }
                )

    active_bytes = language_bytes if language_bytes else fallback_bytes
    total_bytes = sum(active_bytes.values())
    languages: list[dict[str, Any]] = []
    if total_bytes > 0:
        top = active_bytes.most_common(5)
        other = total_bytes - sum(size for _, size in top)
        if other * 200 > total_bytes:
            top = active_bytes.most_common(4)
            other = total_bytes - sum(size for _, size in top)
            top.append(("Other", other))
        for lang_name, byte_count in top:
            share = round(100.0 * byte_count / total_bytes, 1)
            if share > 0:
                languages.append({"name": lang_name, "share": share})

    shipping_commits.sort(key=lambda item: (item["date"], item["repo"]), reverse=True)

    return {
        "synced_date": synced_date.isoformat(),
        "window_start": window_start.isoformat(),
        "total_contributions": int(calendar["totalContributions"]),
        "active_days": len(active_dates),
        "active_streak": streak,
        "peak_week": max(weekly_totals) if weekly_totals else 0,
        "public_repos": int(repos_block["totalCount"]),
        "weekly_totals": weekly_totals,
        "languages": languages,
        "recent_commits": shipping_commits[:6],
    }


def fetch_github_telemetry(username: str = DEFAULT_USERNAME) -> dict[str, Any]:
    token = os.environ.get("GH_STATS_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("Missing GH_STATS_TOKEN or GITHUB_TOKEN")

    variables: dict[str, Any] = {"login": username, "after": None}
    all_nodes: list[dict[str, Any]] = []
    user_payload: dict[str, Any] | None = None

    while True:
        result = _http_post_json(
            GRAPHQL_URL,
            {"query": GRAPHQL_QUERY, "variables": variables},
            headers={"Authorization": f"Bearer {token}"},
        )
        if result.get("errors"):
            raise RuntimeError(f"GitHub GraphQL error: {result['errors'][0].get('message', 'unknown')}")
        user = (result.get("data") or {}).get("user")
        if not user:
            raise RuntimeError(f"GitHub GraphQL returned no user for {username}")
        user_payload = user
        repos = user["repositories"]
        all_nodes.extend(repos["nodes"])
        page_info = repos["pageInfo"]
        if not page_info["hasNextPage"]:
            repos["nodes"] = all_nodes
            break
        variables["after"] = page_info["endCursor"]

    assert user_payload is not None
    return summarize_github_graphql(user_payload)


def parse_toronto_atlas(payload: dict[str, Any]) -> dict[str, Any]:
    meta = payload.get("meta") or {}
    kpis = payload.get("kpis") or {}
    sources = meta.get("sources") or {}
    str_registry = sources.get("strRegistry") or {}

    study_keys = [
        key
        for key, value in payload.items()
        if key not in {"meta", "kpis", "cold_storage_ttl"}
        and isinstance(value, dict)
        and ("title" in value or "summary" in value)
    ]

    ckan_packages = int(meta.get("liveCatalogPackages") or kpis.get("liveCatalogPackages") or 0)
    audited_rows = int(meta.get("auditedCatalogRows") or kpis.get("auditedRows") or 0)
    audited_datasets = int(meta.get("auditedDatasetCount") or kpis.get("auditedDatasets") or 0)
    active_strs = int(str_registry.get("totalActiveRows") or kpis.get("strActiveTotal") or 0)
    refreshed_at = str(meta.get("refreshedAt") or "")
    refreshed_date = refreshed_at[:10] if len(refreshed_at) >= 10 else ""

    if ckan_packages <= 0 or audited_rows <= 0:
        raise ValueError("Toronto Civic Atlas payload missing core counts")

    return {
        "ckan_packages": ckan_packages,
        "audited_rows": audited_rows,
        "audited_datasets": audited_datasets,
        "active_strs": active_strs,
        "published_studies": len(study_keys),
        "refreshed_date": refreshed_date,
    }


def fetch_toronto_atlas(url: str = TORONTO_LAB_URL) -> dict[str, Any]:
    raw = _http_get_bytes(url)
    payload = json.loads(raw.decode("utf-8"))
    return parse_toronto_atlas(payload)


def parse_rss_feed(xml_bytes: bytes, *, limit: int = 6) -> list[dict[str, str]]:
    root = ElementTree.fromstring(xml_bytes)
    entries: list[dict[str, str]] = []
    for item in root.findall("./channel/item"):
        title = clean_prose(item.findtext("title") or "", max_len=98)
        link = (item.findtext("link") or "").strip()
        pub_raw = (item.findtext("pubDate") or "").strip()
        categories = [c.text.strip() for c in item.findall("category") if c.text and c.text.strip()]
        kind = categories[0] if categories else "Update"
        iso_date = ""
        if pub_raw:
            try:
                dt = email.utils.parsedate_to_datetime(pub_raw)
                iso_date = dt.date().isoformat()
            except (TypeError, ValueError):
                iso_date = pub_raw[:10]
        if title and link and iso_date:
            entries.append(
                {
                    "date": iso_date,
                    "kind": kind,
                    "title": title,
                    "url": link,
                }
            )
    entries.sort(key=lambda item: (item["date"], item["title"]), reverse=True)
    return entries[:limit]


def fetch_rss_feed(url: str = RSS_FEED_URL) -> list[dict[str, str]]:
    raw = _http_get_bytes(url)
    return parse_rss_feed(raw)


def assert_github_svg_safe(svg: str) -> None:
    """Validate XML well-formedness and strict GitHub SVG sanitizer compliance."""
    ElementTree.fromstring(svg)
    lower = svg.lower()
    forbidden = ("<script", "<foreignobject", "@import", "url(http", "onload=", "onclick=")
    for token in forbidden:
        if token in lower:
            raise ValueError(f"Forbidden SVG construct detected: {token}")
    required = ("<title", "<desc", "prefers-reduced-motion: reduce")
    for token in required:
        if token not in lower:
            raise ValueError(f"Required accessibility/motion directive missing: {token}")


def render_header_svg(cache: dict[str, Any], theme: Theme) -> str:
    civic = cache["civic_atlas"]
    packages = int(civic["ckan_packages"])
    rows_short = format_rows_short(int(civic["audited_rows"]))
    t = theme

    # Minimalist Toronto skyline / ward-density horizon bars (right editorial motif, x=598..874, baseline y=132).
    skyline_bars = [
        (602, 18, 8, t.rule_strong),
        (615, 28, 8, t.rule_strong),
        (628, 22, 8, t.kpd[2]),
        (641, 38, 8, t.kpd[3]),
        (654, 30, 8, t.kpd[2]),
        (667, 50, 9, t.kpd[4]),
        (681, 36, 8, t.kpd[3]),
        (694, 44, 8, t.kpd[4]),
        (707, 26, 8, t.kpd[2]),
        (720, 56, 9, t.teal),
        # CN Tower editorial spire at x=740
        (753, 46, 8, t.kpd[4]),
        (766, 34, 8, t.kpd[3]),
        (779, 60, 9, t.accent_fill),
        (793, 42, 8, t.kpd[3]),
        (806, 28, 8, t.kpd[2]),
        (819, 36, 8, t.kpd[3]),
        (832, 24, 8, t.rule_strong),
        (845, 32, 8, t.kpd[2]),
        (858, 18, 8, t.rule_strong),
    ]
    bars_svg = []
    for bx, bh, bw, color in skyline_bars:
        by = 132 - bh
        bars_svg.append(f'    <rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="1.5" fill="{color}" opacity="0.88"/>')

    # Subtle CN Tower geometric needle at x=738..744
    spire_svg = f"""    <path d="M741 52 V132 M736 74 H746 M738 71 H744 M737 77 H745" stroke="{t.ink}" stroke-width="1.4" stroke-linecap="round" opacity="0.72"/>
    <circle cx="741" cy="52" r="2.1" fill="{t.accent_fill}"/>"""

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 205" width="900" height="205" role="img" aria-labelledby="hdr-title hdr-desc">
  <title id="hdr-title">Ruchir Attri: Data Science, BI, Risk Analytics and Applied AI</title>
  <desc id="hdr-desc">Spatial Civic Atlas editorial masthead for Ruchir Attri in Toronto, ON. TOtheData founder and Toronto Open Data Awards 2025 Honorable Mention. Former CIBC Data Scientist and Accenture Machine Learning Engineer. {packages:,} CKAN packages and {rows_short} audited rows.</desc>
  <style>
    svg {{ fill: {t.ink}; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; }}
    .serif {{ font-family: Georgia, 'Times New Roman', serif; }}
    .rail {{ font-size: 9.5px; letter-spacing: 1.15px; fill: {t.muted}; }}
    .display {{ font-size: 38px; font-weight: 700; letter-spacing: -0.6px; fill: {t.ink}; }}
    .subtitle {{ font-size: 14px; font-weight: 500; fill: {t.secondary}; }}
    .award {{ font-size: 10.5px; font-weight: 600; letter-spacing: 0.45px; fill: {t.accent_text}; }}
    .caption {{ font-size: 8.8px; letter-spacing: 0.85px; fill: {t.muted}; }}
    .proof-org {{ font-size: 9.5px; font-weight: 700; letter-spacing: 0.9px; }}
    .proof-val {{ font-size: 10.5px; fill: {t.secondary}; }}
    .scan-line {{ stroke-dasharray: 44 232; animation: horizon-scan 9s linear infinite; }}
    .pulse-ring {{ animation: civic-pulse 3s ease-out infinite; transform-origin: 741px 52px; }}
    @keyframes horizon-scan {{ from {{ stroke-dashoffset: 276; }} to {{ stroke-dashoffset: 0; }} }}
    @keyframes civic-pulse {{ 0% {{ opacity: 0.75; transform: scale(1); }} 75%, 100% {{ opacity: 0; transform: scale(3.2); }} }}
    @media (prefers-reduced-motion: reduce) {{
      .scan-line, .pulse-ring {{ animation: none; }}
      .pulse-ring {{ opacity: 0; }}
    }}
  </style>
  <defs>
    <clipPath id="hdr-clip">
      <rect x="0.5" y="0.5" width="899" height="204" rx="10"/>
    </clipPath>
  </defs>
  <g clip-path="url(#hdr-clip)">
    <rect x="0" y="0" width="900" height="205" fill="{t.canvas}"/>
    <rect x="0" y="164" width="900" height="41" fill="{t.surface}"/>
  </g>
  <rect x="0.5" y="0.5" width="899" height="204" rx="10" fill="none" stroke="{t.rule}"/>
  <line x1="1" y1="34.5" x2="899" y2="34.5" stroke="{t.rule}"/>
  <line x1="1" y1="164.5" x2="899" y2="164.5" stroke="{t.rule}"/>

  <!-- Top editorial metadata rail -->
  <text class="mono rail" x="24" y="21"><tspan fill="{t.accent_text}" font-weight="700">PLATE 01</tspan>  &#xB7;  TOTHEDATA.ORG  &#xB7;  SPATIAL CIVIC ATLAS</text>
  <text class="mono rail" x="876" y="21" text-anchor="end">43.6532&#xB0; N, 79.3832&#xB0; W  &#xB7;  TORONTO, ON</text>

  <!-- Left terracotta focal sliver and masthead typography -->
  <rect x="24" y="54" width="3.5" height="88" rx="1.75" fill="{t.accent_fill}"/>
  <text class="serif display" x="42" y="90">Ruchir Attri</text>
  <text class="subtitle" x="42" y="116">Data Science, BI, Risk Analytics &amp; Applied AI  &#xB7;  Toronto, ON</text>
  <text class="mono award" x="42" y="139">TOtheData  &#xB7;  Toronto Open Data Awards 2025 Honorable Mention</text>

  <!-- Right civic skyline & telemetry hairline schematic -->
  <g>
    <line x1="598" y1="68" x2="874" y2="68" stroke="{t.rule}" stroke-dasharray="2 4"/>
    <line x1="598" y1="100" x2="874" y2="100" stroke="{t.rule}" stroke-dasharray="2 4"/>
{chr(10).join(bars_svg)}
{spire_svg}
    <circle class="pulse-ring" cx="741" cy="52" r="2.2" fill="none" stroke="{t.accent_fill}" stroke-width="1.2"/>
    <line x1="598" y1="132.5" x2="874" y2="132.5" stroke="{t.rule_strong}" stroke-width="1"/>
    <line class="scan-line" x1="598" y1="132.5" x2="874" y2="132.5" stroke="{t.accent_fill}" stroke-width="1.75" stroke-linecap="round"/>
    <text class="mono caption" x="874" y="149" text-anchor="end">25 WARDS  &#xB7;  EX-CIBC &amp; ACCENTURE  &#xB7;  UBC MBAN</text>
  </g>

  <!-- Bottom verified proof ledger strip -->
  <text x="24" y="188"><tspan class="mono proof-org" fill="{t.accent_text}">CIBC</tspan><tspan class="proof-val">  &#xB7;  14M client records, SAS/SQL &amp; Tableau BI</tspan></text>
  <line x1="322" y1="175" x2="322" y2="195" stroke="{t.rule_strong}"/>
  <text x="336" y="188"><tspan class="mono proof-org" fill="{t.accent_text}">ACCENTURE</tspan><tspan class="proof-val">  &#xB7;  +60% detection recall, 10+ sources</tspan></text>
  <line x1="628" y1="175" x2="628" y2="195" stroke="{t.rule_strong}"/>
  <text x="642" y="188"><tspan class="mono proof-org" fill="{t.teal}">ATLAS</tspan><tspan class="proof-val">  &#xB7;  {packages:,} CKAN pkgs, {escape(rows_short)} rows</tspan></text>
</svg>
"""
    assert_github_svg_safe(svg)
    return svg


def render_telemetry_svg(cache: dict[str, Any], theme: Theme) -> str:
    gh = cache["github"]
    civic = cache["civic_atlas"]
    t = theme

    synced_date = str(gh["synced_date"])
    total_contributions = int(gh["total_contributions"])
    active_days = int(gh["active_days"])
    active_streak = int(gh["active_streak"])
    peak_week = int(gh["peak_week"])
    public_repos = int(gh["public_repos"])
    weekly_totals: list[int] = [int(v) for v in gh["weekly_totals"]]
    languages: list[dict[str, Any]] = list(gh["languages"])

    first_month = format_month_label(str(gh.get("window_start") or synced_date))
    last_month = format_month_label(synced_date)

    # Panel 1: 52-week vertical contribution bars (x=34..320 = 286px, y=136..208 = 72px)
    n_weeks = max(1, len(weekly_totals))
    plot_x = 34.0
    plot_w = 286.0
    plot_bottom = 208.0
    plot_height = 70.0
    slot = plot_w / n_weeks
    bar_w = max(2.2, slot - 1.5)
    peak_val = max(peak_week, 1)

    cadence_bars: list[str] = []
    peak_x = plot_x
    for idx, val in enumerate(weekly_totals):
        bx = plot_x + idx * slot
        ratio = val / peak_val
        if val <= 0:
            bh = 2.5
            fill = t.kpd[0]
        else:
            # Square-root scale keeps both active weeks and peak sprint readable.
            scaled = (ratio ** 0.55)
            bh = max(4.5, scaled * plot_height)
            if val == peak_week:
                fill = t.accent_fill
                peak_x = bx + bar_w / 2.0
            elif ratio >= 0.45:
                fill = t.kpd[5]
            elif ratio >= 0.2:
                fill = t.kpd[4]
            elif ratio >= 0.06:
                fill = t.kpd[3]
            else:
                fill = t.kpd[2]
        by = plot_bottom - bh
        cadence_bars.append(
            f'    <rect x="{bx:.2f}" y="{by:.2f}" width="{bar_w:.2f}" height="{bh:.2f}" rx="1.2" fill="{fill}"/>'
        )

    # Panel 2: Civic Atlas ledger rows
    rows_short = format_rows_short(int(civic["audited_rows"]))
    ckan_packages = int(civic["ckan_packages"])
    active_strs = int(civic["active_strs"])
    published_studies = int(civic["published_studies"])
    audited_datasets = int(civic["audited_datasets"])
    lab_refreshed = str(civic.get("refreshed_date") or synced_date)

    # Panel 3: Core code mix bar + 5-row legend (x=650..866 = 216px)
    bar_total_w = 216.0
    seg_x = 650.0
    lang_bars: list[str] = []
    lang_rows: list[str] = []
    palette = t.language_palette
    sum_shares = sum(float(item["share"]) for item in languages) or 100.0

    for idx, item in enumerate(languages[:5]):
        name = str(item["name"])
        share = float(item["share"])
        color = palette[idx % len(palette)]
        seg_w = bar_total_w * (share / sum_shares)
        lang_bars.append(
            f'      <rect x="{seg_x:.2f}" y="95" width="{seg_w:.2f}" height="10" fill="{color}"/>'
        )
        seg_x += seg_w
        ry = 129 + idx * 20
        lang_rows.append(
            f'    <rect x="650" y="{ry - 7.5:.1f}" width="8" height="8" rx="2" fill="{color}"/>\n'
            f'    <text class="lang-name" x="664" y="{ry}">{escape(name)}</text>\n'
            f'    <text class="mono lang-val" x="866" y="{ry}" text-anchor="end">{share:.1f}%</text>'
        )

    lang_desc = ", ".join(f"{escape(str(item['name']))} {float(item['share']):.1f}%" for item in languages[:5])

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 256" width="900" height="256" role="img" aria-labelledby="tel-title tel-desc">
  <title id="tel-title">Live GitHub and Toronto Civic Atlas Telemetry through {escape(synced_date)} UTC</title>
  <desc id="tel-desc">{total_contributions:,} GitHub contributions across {active_days} active days and {active_streak}-day streak, peak {peak_week:,} per week across {public_repos} public repositories. Toronto Civic Atlas: {ckan_packages:,} CKAN packages, {int(civic['audited_rows']):,} audited rows, {active_strs:,} active short-term rentals, {published_studies} published studies refreshed {escape(lab_refreshed)}. Core code mix: {lang_desc}.</desc>
  <style>
    svg {{ fill: {t.ink}; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; }}
    .serif {{ font-family: Georgia, 'Times New Roman', serif; }}
    .rail {{ font-size: 9.5px; letter-spacing: 1.15px; fill: {t.muted}; }}
    .panel {{ fill: {t.elevated}; stroke: {t.rule}; }}
    .p-head {{ font-size: 9.5px; font-weight: 700; letter-spacing: 0.9px; }}
    .p-meta {{ font-size: 8.5px; letter-spacing: 0.65px; fill: {t.muted}; }}
    .kpi {{ font-size: 27px; font-weight: 700; fill: {t.ink}; letter-spacing: -0.4px; }}
    .kpi-unit {{ font-size: 11px; fill: {t.muted}; font-weight: 500; }}
    .sub {{ font-size: 9.2px; fill: {t.secondary}; }}
    .ledger-label {{ font-size: 10.5px; fill: {t.secondary}; }}
    .ledger-val {{ font-size: 11px; font-weight: 700; fill: {t.ink}; }}
    .lang-name {{ font-size: 11px; fill: {t.secondary}; }}
    .lang-val {{ font-size: 10.5px; font-weight: 700; fill: {t.ink}; }}
    .pulse {{ animation: status-ping 2.8s ease-out infinite; transform-origin: 731px 17px; }}
    .sheen {{ animation: bar-sweep 7s ease-in-out infinite; }}
    @keyframes status-ping {{ 0% {{ opacity: 0.75; transform: scale(1); }} 75%, 100% {{ opacity: 0; transform: scale(2.8); }} }}
    @keyframes bar-sweep {{ 0%, 35% {{ transform: translateX(0); }} 85%, 100% {{ transform: translateX(276px); }} }}
    @media (prefers-reduced-motion: reduce) {{
      .pulse, .sheen {{ animation: none; }}
      .pulse {{ opacity: 0; }}
      .sheen {{ display: none; }}
    }}
  </style>
  <defs>
    <clipPath id="lang-bar-clip">
      <rect x="650" y="95" width="216" height="10" rx="5"/>
    </clipPath>
    <linearGradient id="sheen-grad">
      <stop offset="0%" stop-color="{t.elevated}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{t.ink if t.name == 'dark' else t.elevated}" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="{t.elevated}" stop-opacity="0"/>
    </linearGradient>
  </defs>

  <!-- Outer archival canvas frame -->
  <rect x="0.5" y="0.5" width="899" height="255" rx="10" fill="{t.canvas}" stroke="{t.rule}"/>
  <line x1="1" y1="34.5" x2="899" y2="34.5" stroke="{t.rule}"/>

  <!-- Top rail -->
  <text class="mono rail" x="20" y="21"><tspan fill="{t.accent_text}" font-weight="700">PLATE 02</tspan>  &#xB7;  LIVE ENGINEERING &amp; CIVIC LEDGER</text>
  <rect x="718" y="7" width="162" height="20" rx="10" fill="{t.teal_soft}"/>
  <circle class="pulse" cx="731" cy="17" r="3.4" fill="{t.teal}"/>
  <circle cx="731" cy="17" r="3" fill="{t.teal}"/>
  <text class="mono" x="741" y="20.5" font-size="9.2" font-weight="700" fill="{t.teal}" letter-spacing="0.45">SYNCED {escape(synced_date)} UTC</text>

  <!-- Panel 1: 52-Week Shipping Cadence -->
  <rect class="panel" x="20" y="46" width="314" height="194" rx="8"/>
  <text class="mono p-head" x="34" y="66" fill="{t.accent_text}">01  &#xB7;  52-WEEK CADENCE</text>
  <text class="mono p-meta" x="320" y="66" text-anchor="end">PEAK {peak_week:,}/WK</text>
  <text x="34" y="99"><tspan class="serif kpi">{total_contributions:,}</tspan><tspan class="kpi-unit" dx="7">contributions</tspan></text>
  <text class="mono sub" x="34" y="117">{active_days} active days  &#xB7;  {active_streak}d streak  &#xB7;  {public_repos} public</text>
  <line x1="34" y1="138" x2="320" y2="138" stroke="{t.rule}" stroke-dasharray="2 3"/>
  <line x1="34" y1="173" x2="320" y2="173" stroke="{t.rule}" stroke-dasharray="2 3"/>
  <g>
{chr(10).join(cadence_bars)}
  </g>
  <line x1="34" y1="208.5" x2="320" y2="208.5" stroke="{t.rule_strong}"/>
  <circle cx="{peak_x:.2f}" cy="134" r="2.2" fill="{t.accent_fill}"/>
  <text class="mono p-meta" x="34" y="229">{escape(first_month)}</text>
  <text class="mono p-meta" x="177" y="229" text-anchor="middle">ROLLING 52W</text>
  <text class="mono p-meta" x="320" y="229" text-anchor="end">{escape(last_month)}</text>

  <!-- Panel 2: Toronto Civic Atlas Open-Data Ledger -->
  <rect class="panel" x="348" y="46" width="274" height="194" rx="8"/>
  <text class="mono p-head" x="362" y="66" fill="{t.teal}">02  &#xB7;  TORONTO CIVIC ATLAS</text>
  <text class="mono p-meta" x="608" y="66" text-anchor="end">LIVE CKAN</text>
  <text x="362" y="99"><tspan class="serif kpi">{escape(rows_short)}</tspan><tspan class="kpi-unit" dx="7">audited rows</tspan></text>
  <line x1="362" y1="114" x2="608" y2="114" stroke="{t.rule}"/>

  <text class="ledger-label" x="362" y="133">CKAN Packages</text>
  <text class="mono ledger-val" x="608" y="133" text-anchor="end">{ckan_packages:,}</text>
  <line x1="362" y1="142" x2="608" y2="142" stroke="{t.rule}" stroke-dasharray="1 3"/>

  <text class="ledger-label" x="362" y="157">Active STRs (Live)</text>
  <text class="mono ledger-val" x="608" y="157" text-anchor="end">{active_strs:,}</text>
  <line x1="362" y1="166" x2="608" y2="166" stroke="{t.rule}" stroke-dasharray="1 3"/>

  <text class="ledger-label" x="362" y="181">Published Civic Studies</text>
  <text class="mono ledger-val" x="608" y="181" text-anchor="end">{published_studies}</text>
  <line x1="362" y1="190" x2="608" y2="190" stroke="{t.rule}" stroke-dasharray="1 3"/>

  <text class="ledger-label" x="362" y="205">Audited Datasets</text>
  <text class="mono ledger-val" x="608" y="205" text-anchor="end">{audited_datasets}</text>

  <text class="mono p-meta" x="362" y="229">REFRESHED {escape(lab_refreshed)}  &#xB7;  TOTHEDATA.ORG/ATLAS</text>

  <!-- Panel 3: Core Code Mix -->
  <rect class="panel" x="636" y="46" width="244" height="194" rx="8"/>
  <text class="mono p-head" x="650" y="66" fill="{t.accent_text}">03  &#xB7;  CORE CODE MIX</text>
  <text class="mono p-meta" x="650" y="83">PUBLIC + FLAGSHIP  &#xB7;  EXCL. IPYNB/HTML</text>
  <g clip-path="url(#lang-bar-clip)">
    <rect x="650" y="95" width="216" height="10" fill="{t.surface}"/>
{chr(10).join(lang_bars)}
    <rect class="sheen" x="600" y="95" width="46" height="10" fill="url(#sheen-grad)"/>
  </g>
  <g>
{chr(10).join(lang_rows)}
  </g>
  <text class="mono p-meta" x="650" y="229">INCL. CKAN-MCP, FREIGHT-FLOW, BAB</text>
</svg>
"""
    assert_github_svg_safe(svg)
    return svg


def render_live_feed_markdown(cache: dict[str, Any]) -> str:
    """Build compact Markdown table combining tothedata.org RSS items and flagship repo updates."""
    rss_items: list[dict[str, str]] = list(cache.get("rss_items") or [])[:3]
    commits: list[dict[str, str]] = list(cache.get("github", {}).get("recent_commits") or [])[:3]

    rows: list[tuple[str, str, str]] = []
    for item in rss_items:
        kind = clean_prose(item.get("kind") or "Writing", max_len=16)
        title = clean_prose(item["title"], max_len=98)
        rows.append((item["date"], kind, f"[{title}]({item['url']})"))

    for commit in commits:
        repo = clean_prose(commit["repo"], max_len=36)
        title = clean_prose(commit["title"], max_len=78)
        rows.append((commit["date"], "Code", f"[`{repo}`]({commit['url']}): {title}"))

    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)

    lines = [
        "| Date | Track | Entry |",
        "| :--- | :--- | :--- |",
    ]
    for item_date, track, entry in rows[:6]:
        lines.append(f"| `{item_date}` | {track} | {entry} |")
    return "\n".join(lines)


def update_readme_feed(readme_path: Path, feed_markdown: str) -> bool:
    """Inject live feed Markdown between marker comments; returns True if content changed."""
    original = readme_path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"({re.escape(FEED_START_MARKER)})(.*?)({re.escape(FEED_END_MARKER)})",
        flags=re.DOTALL,
    )
    if not pattern.search(original):
        raise ValueError(f"Missing {FEED_START_MARKER} ... {FEED_END_MARKER} markers in {readme_path}")
    updated = pattern.sub(rf"\1\n{feed_markdown}\n\3", original, count=1)
    if updated != original:
        readme_path.write_text(updated, encoding="utf-8")
        return True
    return False


def load_cache(cache_path: Path) -> dict[str, Any]:
    if not cache_path.exists():
        return {}
    return json.loads(cache_path.read_text(encoding="utf-8"))


def save_cache(cache_path: Path, cache: dict[str, Any]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(cache, indent=2, sort_keys=True) + "\n"
    if not cache_path.exists() or cache_path.read_text(encoding="utf-8") != serialized:
        cache_path.write_text(serialized, encoding="utf-8")


def refresh_cache(
    existing: dict[str, Any],
    *,
    username: str,
    strict: bool = False,
) -> tuple[dict[str, Any], list[str]]:
    """Fetch live sources independently with soft fallback to cached data."""
    merged: dict[str, Any] = {
        "github": dict(existing.get("github") or {}),
        "civic_atlas": dict(existing.get("civic_atlas") or {}),
        "rss_items": list(existing.get("rss_items") or []),
    }
    warnings: list[str] = []

    sources = (
        ("github", lambda: fetch_github_telemetry(username)),
        ("civic_atlas", fetch_toronto_atlas),
        ("rss_items", fetch_rss_feed),
    )
    for key, fetcher in sources:
        try:
            merged[key] = fetcher()
        except (OSError, HTTPError, URLError, RuntimeError, ValueError, KeyError, ElementTree.ParseError) as exc:
            if strict or not merged[key]:
                raise RuntimeError(f"Failed fetching {key} with no valid fallback cache: {exc}") from exc
            warnings.append(f"soft-fallback({key}): {exc}")

    return merged, warnings


def generate_all(
    *,
    fetch: bool,
    strict: bool,
    username: str,
    cache_path: Path,
    assets_dir: Path,
    readme_path: Path | None,
    write_cache: bool,
) -> dict[str, Any]:
    cache = load_cache(cache_path)
    warnings: list[str] = []
    if fetch:
        cache, warnings = refresh_cache(cache, username=username, strict=strict)
        if write_cache:
            save_cache(cache_path, cache)
    elif not cache or not cache.get("github") or not cache.get("civic_atlas"):
        raise RuntimeError(f"Offline mode requires a populated cache at {cache_path}")

    assets_dir.mkdir(parents=True, exist_ok=True)
    for theme_name, theme in THEMES.items():
        header_svg = render_header_svg(cache, theme)
        telemetry_svg = render_telemetry_svg(cache, theme)
        (assets_dir / f"header-{theme_name}.svg").write_text(header_svg, encoding="utf-8")
        (assets_dir / f"telemetry-{theme_name}.svg").write_text(telemetry_svg, encoding="utf-8")

    readme_changed = False
    if readme_path is not None:
        feed_md = render_live_feed_markdown(cache)
        readme_changed = update_readme_feed(readme_path, feed_md)

    return {"warnings": warnings, "readme_changed": readme_changed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Fetch live GitHub, CKAN Atlas, and RSS data.")
    parser.add_argument("--strict", action="store_true", help="Fail instead of falling back to cache on fetch errors.")
    parser.add_argument("--username", default=os.environ.get("GITHUB_USERNAME", DEFAULT_USERNAME))
    parser.add_argument("--cache", type=Path, default=ROOT / "data" / "telemetry_cache.json")
    parser.add_argument("--assets-dir", type=Path, default=ROOT / "assets")
    parser.add_argument("--readme", type=Path, default=ROOT / "README.md")
    parser.add_argument("--skip-readme", action="store_true", help="Do not update README.md feed markers.")
    parser.add_argument("--no-write-cache", action="store_true", help="Do not persist fetched data to cache JSON.")
    args = parser.parse_args(argv)

    try:
        result = generate_all(
            fetch=args.fetch,
            strict=args.strict,
            username=args.username,
            cache_path=args.cache,
            assets_dir=args.assets_dir,
            readme_path=None if args.skip_readme else args.readme,
            write_cache=not args.no_write_cache,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    for warning in result["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
