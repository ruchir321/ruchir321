#!/usr/bin/env python3
"""Generate Living Isometric Toronto Civic Atlas and Kinetic Telemetry SVGs plus live Markdown feed."""
from __future__ import annotations

import argparse
import email.utils
import json
import math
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
    accent_deep: str
    accent_soft: str
    teal: str
    teal_soft: str
    amber: str
    slate: str
    slate_muted: str
    kpd: tuple[str, str, str, str, str, str]
    focal_ramp: tuple[str, str, str]
    focal_sun: tuple[str, str, str]
    focal_shadow: tuple[str, str, str]
    outer_ramp: tuple[str, str, str, str]
    outer_sun: tuple[str, str, str, str]
    outer_shadow: tuple[str, str, str, str]
    rim_stroke: str
    lake_stroke: str
    line1_stroke: str
    line2_stroke: str
    freight_stroke: str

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
        accent_deep="#85270B",
        accent_soft="#F7E6DF",
        teal="#0F766E",
        teal_soft="#DFEEEC",
        amber="#9A5507",
        slate="#334155",
        slate_muted="#64748B",
        kpd=("#E7E5DC", "#CCE0DC", "#9BC8C1", "#63ABA2", "#2C8C83", "#0F6860"),
        focal_ramp=("#D98D73", "#C8431B", "#A93412"),
        focal_sun=("#C4745A", "#AE3613", "#8E2A0D"),
        focal_shadow=("#9B523B", "#85270B", "#681D07"),
        outer_ramp=("#DFECE9", "#BFDCD6", "#8EC3BA", "#4F9D93"),
        outer_sun=("#C7DBD7", "#A4CAC3", "#74ADA4", "#3B867D"),
        outer_shadow=("#A9C2BD", "#85B1A9", "#589289", "#286D65"),
        rim_stroke="#FFFFFF",
        lake_stroke="#9BC8C1",
        line1_stroke="#A93412",
        line2_stroke="#0F766E",
        freight_stroke="#9A5507",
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
        accent_deep="#C85A36",
        accent_soft="#2B1A15",
        teal="#2DD4BF",
        teal_soft="#122926",
        amber="#F59E0B",
        slate="#94A3B8",
        slate_muted="#64748B",
        kpd=("#1A1C22", "#1A2F2E", "#194945", "#176A63", "#199488", "#2DD4BF"),
        focal_ramp=("#A84B2E", "#D6603B", "#F07148"),
        focal_sun=("#893921", "#B24A2A", "#CE5934"),
        focal_shadow=("#5E2414", "#7C3019", "#953B1E"),
        outer_ramp=("#192B2B", "#1A3D3B", "#1A5752", "#1C7A71"),
        outer_sun=("#132222", "#14302E", "#144541", "#16625B"),
        outer_shadow=("#0D1718", "#0E2221", "#0F312E", "#104742"),
        rim_stroke="#F4F3EE",
        lake_stroke="#1E4A47",
        line1_stroke="#F58A67",
        line2_stroke="#2DD4BF",
        freight_stroke="#F59E0B",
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
    """Floor lower-bound M+ labels to tenths so '+' never overstates row counts."""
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


def load_static_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def build_font_face_css(fonts: dict[str, str] | None) -> str:
    """Return @font-face declarations using embedded base64 WOFF2 data URIs (GitHub-safe)."""
    if not fonts:
        return ""
    rules: list[str] = []
    if fonts.get("newsreader_600"):
        rules.append(
            "@font-face { font-family: 'AtlasSerif'; font-style: normal; font-weight: 600; "
            f"src: url('data:font/woff2;base64,{fonts['newsreader_600']}') format('woff2'); }}"
        )
    if fonts.get("jetbrains_mono_var"):
        rules.append(
            "@font-face { font-family: 'AtlasMono'; font-style: normal; font-weight: 400 700; "
            f"src: url('data:font/woff2;base64,{fonts['jetbrains_mono_var']}') format('woff2'); }}"
        )
    if fonts.get("plus_jakarta_500"):
        rules.append(
            "@font-face { font-family: 'AtlasSans'; font-style: normal; font-weight: 500; "
            f"src: url('data:font/woff2;base64,{fonts['plus_jakarta_500']}') format('woff2'); }}"
        )
    return "\n    ".join(rules)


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
    refreshed_2025_2026 = int(kpis.get("refreshed20252026Count") or 386)
    str_downtown_pct = float(kpis.get("strDowntownCitySharePct") or 50.35)
    zombie_pre2020_pct = float(kpis.get("zombiePre2020SharePct") or 46.96)
    zombie_pre2020_count = int(kpis.get("zombiePre2020Count") or 86781)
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
        "refreshed_2025_2026": refreshed_2025_2026,
        "str_downtown_pct": round(str_downtown_pct, 2),
        "zombie_pre2020_pct": round(zombie_pre2020_pct, 2),
        "zombie_pre2020_count": zombie_pre2020_count,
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


# ---------------------------------------------------------------------------
# 3D Isometric Projection Engine for Real Toronto 25-Ward Relief (Plate 01)
# ---------------------------------------------------------------------------

ISO_THETA = math.radians(-16.0)
ISO_COS = math.cos(ISO_THETA)
ISO_SIN = math.sin(ISO_THETA)
ISO_CX = 602.0
ISO_CY = 212.0
ISO_SCALE_X = 224.0
ISO_SCALE_Y = 128.0
ISO_SCALE_Z = 44.0


def project_iso(x: float, y: float, z: float = 0.0) -> tuple[float, float, float]:
    """Project normalized UTM 17N (x, y, z) to isometric SVG (sx, sy) plus depth key ry."""
    rx = x * ISO_COS - y * ISO_SIN
    ry = x * ISO_SIN + y * ISO_COS
    sx = ISO_CX + rx * ISO_SCALE_X
    sy = ISO_CY - ry * ISO_SCALE_Y - z * ISO_SCALE_Z
    return sx, sy, ry


def _signed_area_rotated(ring: list[list[float]]) -> float:
    pts = [(p[0] * ISO_COS - p[1] * ISO_SIN, p[0] * ISO_SIN + p[1] * ISO_COS) for p in ring]
    area = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        area += x0 * y1 - x1 * y0
    return 0.5 * area


def _smooth_svg_path(points: list[tuple[float, float]]) -> str:
    """Build a crisp smooth quadratic/polyline SVG path from projected 2D points."""
    if not points:
        return ""
    if len(points) == 2:
        return f"M{points[0][0]:.1f} {points[0][1]:.1f} L{points[1][0]:.1f} {points[1][1]:.1f}"
    parts = [f"M{points[0][0]:.1f} {points[0][1]:.1f}"]
    for i in range(1, len(points) - 1):
        mx = (points[i][0] + points[i + 1][0]) / 2.0
        my = (points[i][1] + points[i + 1][1]) / 2.0
        parts.append(f"Q{points[i][0]:.1f} {points[i][1]:.1f} {mx:.1f} {my:.1f}")
    parts.append(f"L{points[-1][0]:.1f} {points[-1][1]:.1f}")
    return " ".join(parts)


def _ward_height_and_colors(ward: dict[str, Any], theme: Theme) -> tuple[float, str, str, str]:
    intensity = float(ward["intensity"])
    wnum = int(ward["ward_num"])
    if ward.get("focal"):
        # Hero focal downtown wards sculpted cleanly above surrounding civic fabric
        focal_heights = {10: 1.00, 13: 0.84, 11: 0.78, 14: 0.66, 9: 0.58}
        z = focal_heights.get(wnum, 0.62)
        tier = 2 if wnum == 10 else (1 if wnum in {13, 11} else 0)
        return z, theme.focal_ramp[tier], theme.focal_sun[tier], theme.focal_shadow[tier]

    # Graduated outer civic teal relief scaled directly by verified intensity
    z = 0.14 + 0.30 * min(1.0, max(0.0, intensity / 0.55))
    if intensity >= 0.42:
        tier = 3
    elif intensity >= 0.30:
        tier = 2
    elif intensity >= 0.20:
        tier = 1
    else:
        tier = 0
    return z, theme.outer_ramp[tier], theme.outer_sun[tier], theme.outer_shadow[tier]


def render_header_svg(
    cache: dict[str, Any],
    theme: Theme,
    *,
    atlas_geo: dict[str, Any],
    fonts: dict[str, str] | None = None,
) -> str:
    """Render Plate 01: Living Isometric Toronto Civic Atlas (900x400)."""
    gh = cache["github"]
    civic = cache["civic_atlas"]
    t = theme

    packages = int(civic["ckan_packages"])
    rows_short = format_rows_short(int(civic["audited_rows"]))
    studies = int(civic["published_studies"])
    total_commits = int(gh["total_contributions"])
    active_days = int(gh["active_days"])

    # 1. Lake Ontario bathymetry shoreline contours (3 offset architectural waves south of waterfront)
    shoreline_raw: list[list[float]] = atlas_geo["lake_shoreline"]
    bathy_paths: list[str] = []
    for idx, (dy, opacity) in enumerate(((-0.075, 0.55), (-0.155, 0.38), (-0.235, 0.24))):
        pts = [project_iso(p[0], p[1] + dy, 0.0)[:2] for p in shoreline_raw]
        d_str = _smooth_svg_path(pts)
        dash = ' stroke-dasharray="4 5"' if idx > 0 else ""
        bathy_paths.append(
            f'    <path d="{d_str}" fill="none" stroke="{t.lake_stroke}" stroke-width="{1.15 - idx * 0.2:.2f}" '
            f'opacity="{opacity}"{dash}/>'
        )

    # Lake Ontario / St. Lawrence marine freight arc (east-west along southern bathymetry)
    freight_pts = [project_iso(p[0], p[1] - 0.17, 0.02)[:2] for p in shoreline_raw[3:-1]]
    freight_path_d = _smooth_svg_path(freight_pts)

    # 2. Painter-sorted 25 real Toronto ward 3D isometric prisms (back-to-front by rotated centroid ry)
    wards = list(atlas_geo["wards"])
    wards_sorted = sorted(
        wards,
        key=lambda w: w["centroid"][0] * ISO_SIN + w["centroid"][1] * ISO_COS,
        reverse=True,
    )

    ward_groups: list[str] = []
    w10_top_z = 1.0
    for idx, ward in enumerate(wards_sorted):
        z, top_col, sun_col, shadow_col = _ward_height_and_colors(ward, t)
        if int(ward["ward_num"]) == 10:
            w10_top_z = z
        delay = idx * 0.026
        focal_cls = " prism-focal" if ward.get("focal") else ""
        wall_elems: list[str] = []
        top_elems: list[str] = []

        for ring in ward["rings"]:
            # Ensure counter-clockwise winding in rotated (rx, ry) space so front-facing normals have ny < 0.
            ordered = list(ring)
            if _signed_area_rotated(ordered) < 0:
                ordered.reverse()

            n = len(ordered)
            bottom_pts = [project_iso(p[0], p[1], 0.0) for p in ordered]
            top_pts = [project_iso(p[0], p[1], z) for p in ordered]

            for i in range(n):
                j = (i + 1) % n
                p0 = ordered[i]
                p1 = ordered[j]
                rx0 = p0[0] * ISO_COS - p0[1] * ISO_SIN
                ry0 = p0[0] * ISO_SIN + p0[1] * ISO_COS
                rx1 = p1[0] * ISO_COS - p1[1] * ISO_SIN
                ry1 = p1[0] * ISO_SIN + p1[1] * ISO_COS
                dx, dy = rx1 - rx0, ry1 - ry0
                seg_len = math.hypot(dx, dy)
                if seg_len < 1e-6:
                    continue
                # Outward normal for CCW ring: (dy, -dx) / len
                nx, ny = dy / seg_len, -dx / seg_len
                if ny < 0.08:
                    # Directional chiaroscuro: top-left warm key light (-0.68, -0.73)
                    wall_fill = sun_col if nx < -0.12 else shadow_col
                    b0, b1 = bottom_pts[i], bottom_pts[j]
                    t1, t0 = top_pts[j], top_pts[i]
                    quad = (
                        f"{b0[0]:.1f},{b0[1]:.1f} {b1[0]:.1f},{b1[1]:.1f} "
                        f"{t1[0]:.1f},{t1[1]:.1f} {t0[0]:.1f},{t0[1]:.1f}"
                    )
                    wall_elems.append(f'      <polygon points="{quad}" fill="{wall_fill}" stroke="{wall_fill}" stroke-width="0.35"/>')

            top_poly = " ".join(f"{pt[0]:.1f},{pt[1]:.1f}" for pt in top_pts)
            rim_op = "0.28" if t.name == "dark" else "0.52"
            top_elems.append(
                f'      <polygon points="{top_poly}" fill="{top_col}" stroke="{t.rim_stroke}" '
                f'stroke-opacity="{rim_op}" stroke-width="0.65" stroke-linejoin="round"/>'
            )

        ward_groups.append(
            f'    <g class="ward-prism{focal_cls}" style="animation-delay: {delay:.2f}s">\n'
            + "\n".join(wall_elems)
            + "\n"
            + "\n".join(top_elems)
            + "\n    </g>"
        )

    # 3. Projected TTC Line 1 U-loop & Line 2 Bloor-Danforth hovering cleanly above city relief
    def _transit_z(x: float, y: float) -> float:
        # Elevate slightly higher over downtown core so routes glide clearly over focal prisms
        dist_core = math.hypot(x + 0.02, y + 0.36)
        return 1.06 if dist_core < 0.28 else (0.68 if dist_core < 0.45 else 0.44)

    line1_pts = [project_iso(p[0], p[1], _transit_z(p[0], p[1]))[:2] for p in atlas_geo["ttc_line1"]]
    line2_pts = [project_iso(p[0], p[1], _transit_z(p[0], p[1]))[:2] for p in atlas_geo["ttc_line2"]]
    line1_d = _smooth_svg_path(line1_pts)
    line2_d = _smooth_svg_path(line2_pts)

    # 4. Architectural CN Tower spire at exact real coordinates (-0.0281, -0.4832) inside W10
    cn_x, cn_y = atlas_geo["cn_tower"]
    cn_base_x, cn_base_y, _ = project_iso(cn_x, cn_y, w10_top_z)
    tower_h = 74.0
    cn_tip_y = cn_base_y - tower_h
    main_pod_y = cn_base_y - tower_h * 0.62
    sky_pod_y = cn_base_y - tower_h * 0.81

    # 5. Razor-sharp schematic leader wire from W10 waterfront edge across open Lake Ontario to left callout rail
    waterfront_y = cn_base_y + 62.0
    leader_d = f"M{cn_base_x:.1f} {waterfront_y:.1f} L524 315 L306 315"

    font_css = build_font_face_css(fonts)

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 400" width="900" height="400" role="img" aria-labelledby="hdr-title hdr-desc">
  <title id="hdr-title">Ruchir Attri: Living Isometric Toronto Civic Atlas</title>
  <desc id="hdr-desc">Interactive-feel 3D isometric relief of Toronto's 25 wards projected from City of Toronto NAD83 UTM 17N polygons with real TTC Line 1, Line 2, Lake Ontario freight corridors, and CN Tower beacon. Ruchir Attri: Data Science, BI, Risk Analytics and Applied AI in Toronto, ON. TOtheData founder, Toronto Open Data Awards 2025 Honorable Mention. {packages:,} CKAN packages, {rows_short} audited civic rows, {total_commits:,} 52-week contributions.</desc>
  <style>
    {font_css}
    svg {{ fill: {t.ink}; font-family: 'AtlasSans', -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    .serif {{ font-family: 'AtlasSerif', Georgia, 'Times New Roman', serif; }}
    .mono {{ font-family: 'AtlasMono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; }}
    .rail {{ font-size: 9.2px; letter-spacing: 1.1px; fill: {t.muted}; }}
    .display {{ font-size: 40px; font-weight: 600; letter-spacing: -0.6px; fill: {t.ink}; }}
    .subtitle {{ font-size: 13.5px; font-weight: 500; fill: {t.secondary}; }}
    .award {{ font-size: 9.8px; font-weight: 600; letter-spacing: 0.4px; fill: {t.accent_text}; }}
    .callout-card {{ fill: {t.elevated}; stroke: {t.rule}; }}
    .callout-num {{ font-size: 18px; font-weight: 600; fill: {t.ink}; }}
    .callout-lbl {{ font-size: 8.5px; font-weight: 600; letter-spacing: 0.85px; fill: {t.muted}; }}
    .callout-tag {{ font-size: 8.2px; font-weight: 700; letter-spacing: 0.6px; }}
    .map-legend {{ font-size: 8.2px; letter-spacing: 0.75px; fill: {t.muted}; }}
    .proof-org {{ font-size: 9.2px; font-weight: 700; letter-spacing: 0.45px; }}
    .proof-val {{ font-size: 10.2px; fill: {t.secondary}; }}

    .ward-prism {{
      opacity: 0.42;
      transform: translateY(9px);
      animation: prism-rise 0.72s cubic-bezier(0.22, 1, 0.36, 1) forwards;
    }}
    .prism-focal {{
      animation:
        prism-rise 0.78s cubic-bezier(0.22, 1, 0.36, 1) forwards,
        focal-breathe 5.8s ease-in-out 1.5s infinite;
    }}
    .track-flow {{
      stroke-dasharray: 5 7;
      animation: dash-flow 2.8s linear infinite;
    }}
    .leader-flow {{
      stroke-dasharray: 4 6;
      animation: dash-flow 3.6s linear infinite;
    }}
    .beacon-ring-1 {{
      transform-origin: {cn_base_x:.1f}px {cn_tip_y:.1f}px;
      animation: radar-ring 3.2s cubic-bezier(0.16, 1, 0.3, 1) infinite;
    }}
    .beacon-ring-2 {{
      transform-origin: {cn_base_x:.1f}px {cn_tip_y:.1f}px;
      animation: radar-ring 3.2s cubic-bezier(0.16, 1, 0.3, 1) 1.6s infinite;
    }}
    .live-ping {{
      transform-origin: 294px 231px;
      animation: status-ping 2.8s ease-out infinite;
    }}

    @keyframes prism-rise {{
      from {{ opacity: 0.42; transform: translateY(9px); }}
      to {{ opacity: 1; transform: translateY(0); }}
    }}
    @keyframes focal-breathe {{
      0%, 100% {{ filter: brightness(1); }}
      50% {{ filter: brightness({1.08 if t.name == 'dark' else 1.04}); }}
    }}
    @keyframes dash-flow {{
      from {{ stroke-dashoffset: 24; }}
      to {{ stroke-dashoffset: 0; }}
    }}
    @keyframes radar-ring {{
      0% {{ opacity: 0.78; transform: scale(1); }}
      80%, 100% {{ opacity: 0; transform: scale(4.8); }}
    }}
    @keyframes status-ping {{
      0% {{ opacity: 0.75; transform: scale(1); }}
      75%, 100% {{ opacity: 0; transform: scale(2.8); }}
    }}

    @media (prefers-reduced-motion: reduce) {{
      .ward-prism, .prism-focal {{ opacity: 1; transform: none; animation: none; filter: none; }}
      .track-flow, .leader-flow {{ animation: none; }}
      .beacon-ring-1, .beacon-ring-2, .live-ping {{ animation: none; opacity: 0; }}
      .smil-motion {{ display: none; }}
    }}
  </style>
  <defs>
    <clipPath id="hdr-clip">
      <rect x="0.5" y="0.5" width="899" height="399" rx="10"/>
    </clipPath>
    <clipPath id="map-clip">
      <rect x="330" y="36" width="568" height="322"/>
    </clipPath>
    <radialGradient id="pkt-terracotta">
      <stop offset="0%" stop-color="{t.accent_fill}" stop-opacity="0.95"/>
      <stop offset="55%" stop-color="{t.accent_fill}" stop-opacity="0.35"/>
      <stop offset="100%" stop-color="{t.accent_fill}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="pkt-teal">
      <stop offset="0%" stop-color="{t.teal}" stop-opacity="0.95"/>
      <stop offset="55%" stop-color="{t.teal}" stop-opacity="0.35"/>
      <stop offset="100%" stop-color="{t.teal}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="pkt-amber">
      <stop offset="0%" stop-color="{t.amber}" stop-opacity="0.95"/>
      <stop offset="55%" stop-color="{t.amber}" stop-opacity="0.35"/>
      <stop offset="100%" stop-color="{t.amber}" stop-opacity="0"/>
    </radialGradient>
    <path id="ttc-line1-track" d="{line1_d}"/>
    <path id="ttc-line2-track" d="{line2_d}"/>
    <path id="lake-freight-track" d="{freight_path_d}"/>
    <path id="cn-leader-track" d="{leader_d}"/>
  </defs>

  <!-- Outer archival canvas and bottom proof strip -->
  <g clip-path="url(#hdr-clip)">
    <rect x="0" y="0" width="900" height="400" fill="{t.canvas}"/>
    <rect x="0" y="360" width="900" height="40" fill="{t.surface}"/>
  </g>
  <rect x="0.5" y="0.5" width="899" height="399" rx="10" fill="none" stroke="{t.rule}"/>
  <line x1="1" y1="34.5" x2="899" y2="34.5" stroke="{t.rule}"/>
  <line x1="1" y1="360.5" x2="899" y2="360.5" stroke="{t.rule}"/>

  <!-- Top metadata rail -->
  <text class="mono rail" x="24" y="21"><tspan fill="{t.accent_text}" font-weight="700">PLATE 01</tspan>  &#xB7;  LIVING TORONTO CIVIC ATLAS  &#xB7;  TOTHEDATA.ORG</text>
  <text class="mono rail" x="876" y="21" text-anchor="end">43.6532&#xB0; N, 79.3832&#xB0; W  &#xB7;  25 WARDS</text>

  <!-- Subtle architectural coordinate grid behind the 3D relief stage -->
  <g clip-path="url(#map-clip)">
    <g stroke="{t.rule}" stroke-width="0.65" opacity="0.65">
      <line x1="350" y1="84" x2="880" y2="84" stroke-dasharray="2 5"/>
      <line x1="350" y1="156" x2="880" y2="156" stroke-dasharray="2 5"/>
      <line x1="350" y1="228" x2="880" y2="228" stroke-dasharray="2 5"/>
      <line x1="350" y1="300" x2="880" y2="300" stroke-dasharray="2 5"/>
      <line x1="450" y1="42" x2="450" y2="352" stroke-dasharray="2 5"/>
      <line x1="600" y1="42" x2="600" y2="352" stroke-dasharray="2 5"/>
      <line x1="750" y1="42" x2="750" y2="352" stroke-dasharray="2 5"/>
    </g>

    <!-- Lake Ontario bathymetry contour arcs -->
{chr(10).join(bathy_paths)}

    <!-- Real 25-ward 3D isometric relief (painter-sorted back-to-front) -->
{chr(10).join(ward_groups)}

    <!-- Real transit & marine freight corridors gliding over relief -->
    <path d="{freight_path_d}" fill="none" stroke="{t.freight_stroke}" stroke-width="1.35" stroke-dasharray="3 5" opacity="0.72"/>
    <path d="{line2_d}" fill="none" stroke="{t.line2_stroke}" stroke-width="1.6" stroke-linecap="round" opacity="0.82"/>
    <path class="track-flow" d="{line2_d}" fill="none" stroke="{t.elevated}" stroke-width="0.8" opacity="0.55"/>
    <path d="{line1_d}" fill="none" stroke="{t.line1_stroke}" stroke-width="1.8" stroke-linecap="round" opacity="0.9"/>
    <path class="track-flow" d="{line1_d}" fill="none" stroke="{t.elevated}" stroke-width="0.85" opacity="0.55"/>

    <!-- Continuous SMIL telemetry packets (hidden cleanly under prefers-reduced-motion) -->
    <g class="smil-motion">
      <g>
        <animateMotion dur="7.5s" repeatCount="indefinite" rotate="auto"><mpath href="#ttc-line1-track"/></animateMotion>
        <circle r="7.5" fill="url(#pkt-terracotta)"/>
        <circle r="2.4" fill="{t.elevated}" stroke="{t.accent_fill}" stroke-width="1.3"/>
      </g>
      <g>
        <animateMotion dur="7.5s" begin="-3.75s" repeatCount="indefinite" rotate="auto"><mpath href="#ttc-line1-track"/></animateMotion>
        <circle r="6" fill="url(#pkt-terracotta)"/>
        <circle r="2" fill="{t.accent_fill}"/>
      </g>
      <g>
        <animateMotion dur="9.2s" repeatCount="indefinite" rotate="auto"><mpath href="#ttc-line2-track"/></animateMotion>
        <circle r="7.5" fill="url(#pkt-teal)"/>
        <circle r="2.4" fill="{t.elevated}" stroke="{t.teal}" stroke-width="1.3"/>
      </g>
      <g>
        <animateMotion dur="9.2s" begin="-4.6s" repeatCount="indefinite" rotate="auto"><mpath href="#ttc-line2-track"/></animateMotion>
        <circle r="5.5" fill="url(#pkt-teal)"/>
        <circle r="1.9" fill="{t.teal}"/>
      </g>
      <g>
        <animateMotion dur="11.4s" repeatCount="indefinite" rotate="auto"><mpath href="#lake-freight-track"/></animateMotion>
        <circle r="6.5" fill="url(#pkt-amber)"/>
        <rect x="-3" y="-1.6" width="6" height="3.2" rx="1" fill="{t.amber}"/>
      </g>
    </g>

    <!-- Architectural CN Tower spire at true projected coordinates inside W10 -->
    <g>
      <circle cx="{cn_base_x:.1f}" cy="{cn_base_y:.1f}" r="3.2" fill="{t.ink}" opacity="0.22"/>
      <polygon points="{cn_base_x - 2.3:.1f},{cn_base_y:.1f} {cn_base_x + 2.3:.1f},{cn_base_y:.1f} {cn_base_x + 0.9:.1f},{main_pod_y:.1f} {cn_base_x - 0.9:.1f},{main_pod_y:.1f}" fill="{t.ink}" opacity="0.88"/>
      <line x1="{cn_base_x:.1f}" y1="{main_pod_y:.1f}" x2="{cn_base_x:.1f}" y2="{cn_tip_y:.1f}" stroke="{t.ink}" stroke-width="1.25" stroke-linecap="round"/>
      <ellipse cx="{cn_base_x:.1f}" cy="{main_pod_y:.1f}" rx="5.6" ry="2.2" fill="{t.elevated}" stroke="{t.ink}" stroke-width="1.15"/>
      <ellipse cx="{cn_base_x:.1f}" cy="{sky_pod_y:.1f}" rx="2.7" ry="1.2" fill="{t.ink}"/>
      <circle class="beacon-ring-1" cx="{cn_base_x:.1f}" cy="{cn_tip_y:.1f}" r="2.6" fill="none" stroke="{t.accent_fill}" stroke-width="1.2"/>
      <circle class="beacon-ring-2" cx="{cn_base_x:.1f}" cy="{cn_tip_y:.1f}" r="2.6" fill="none" stroke="{t.accent_fill}" stroke-width="1.0"/>
      <circle cx="{cn_base_x:.1f}" cy="{cn_tip_y:.1f}" r="2.2" fill="{t.accent_fill}"/>
      <path d="M{cn_base_x + 4:.1f} {cn_tip_y - 3:.1f} L{cn_base_x + 22:.1f} {cn_tip_y - 24:.1f} L{cn_base_x + 34:.1f} {cn_tip_y - 24:.1f}" fill="none" stroke="{t.rule_strong}" stroke-width="0.9"/>
      <rect x="{cn_base_x + 34:.1f}" y="{cn_tip_y - 33:.1f}" width="106" height="18" rx="3" fill="{t.canvas}" fill-opacity="0.94" stroke="{t.rule}"/>
      <text class="mono map-legend" x="{cn_base_x + 87:.1f}" y="{cn_tip_y - 21:.1f}" text-anchor="middle" fill="{t.accent_text}" font-weight="700">CN TOWER &#xB7; W10</text>
    </g>

    <!-- Subtle bottom-right corridor legend inside map viewport -->
    <g transform="translate(566 338)">
      <circle cx="0" cy="-3" r="2.6" fill="{t.accent_fill}"/>
      <text class="mono map-legend" x="7" y="0">TTC LINE 1</text>
      <circle cx="88" cy="-3" r="2.6" fill="{t.teal}"/>
      <text class="mono map-legend" x="95" y="0">TTC LINE 2</text>
      <circle cx="176" cy="-3" r="2.6" fill="{t.amber}"/>
      <text class="mono map-legend" x="183" y="0">LAKE ONTARIO FREIGHT</text>
    </g>
  </g>

  <!-- Schematic leader line connecting W10 waterfront anchor to left callout rail -->
  <path d="{leader_d}" fill="none" stroke="{t.rule_strong}" stroke-width="1" opacity="0.85"/>
  <path class="leader-flow" d="{leader_d}" fill="none" stroke="{t.accent_fill}" stroke-width="1" opacity="0.65"/>
  <circle cx="{cn_base_x:.1f}" cy="{waterfront_y:.1f}" r="2.2" fill="{t.accent_fill}"/>
  <circle cx="306" cy="315" r="2.5" fill="{t.accent_fill}"/>
  <g class="smil-motion">
    <g>
      <animateMotion dur="6.4s" repeatCount="indefinite"><mpath href="#cn-leader-track"/></animateMotion>
      <circle r="2.3" fill="{t.accent_fill}"/>
    </g>
  </g>

  <!-- Left editorial masthead -->
  <rect x="24" y="54" width="3.5" height="136" rx="1.75" fill="{t.accent_fill}"/>
  <text class="serif display" x="40" y="90">Ruchir Attri</text>
  <text class="subtitle" x="40" y="116">Data Science, BI, Risk Analytics</text>
  <text class="subtitle" x="40" y="135">&amp; Applied AI  &#xB7;  Toronto, ON</text>
  <text class="mono award" x="40" y="160">TOtheData  &#xB7;  Founder</text>
  <text class="mono award" x="40" y="175">Toronto Open Data Awards 2025</text>
  <text class="mono rail" x="40" y="189" letter-spacing="0.45">HONORABLE MENTION FOR INNOVATION</text>

  <!-- Left anchored live civic & GitHub callout cards (crisp 4px drafting corners) -->
  <g>
    <rect class="callout-card" x="24" y="214" width="282" height="34" rx="4"/>
    <text class="serif callout-num" x="36" y="237">{packages:,}</text>
    <text class="mono callout-lbl" x="118" y="234">CKAN PACKAGES</text>
    <circle class="live-ping" cx="294" cy="231" r="3" fill="{t.teal}"/>
    <circle cx="294" cy="231" r="2.5" fill="{t.teal}"/>
    <text class="mono callout-tag" x="285" y="234" text-anchor="end" fill="{t.teal}">LIVE</text>

    <rect class="callout-card" x="24" y="256" width="282" height="34" rx="4"/>
    <text class="serif callout-num" x="36" y="279">{escape(rows_short)}</text>
    <text class="mono callout-lbl" x="118" y="276">AUDITED ROWS</text>
    <text class="mono callout-tag" x="294" y="276" text-anchor="end" fill="{t.accent_text}">{studies} STUDIES</text>

    <rect class="callout-card" x="24" y="298" width="282" height="34" rx="4"/>
    <text class="serif callout-num" x="36" y="321">{total_commits:,}</text>
    <text class="mono callout-lbl" x="118" y="318">52W CONTRIBS</text>
    <text class="mono callout-tag" x="294" y="318" text-anchor="end" fill="{t.secondary}">{active_days}D ACTIVE</text>
  </g>

  <!-- Bottom verified proof ledger strip -->
  <text x="24" y="384"><tspan class="mono proof-org" fill="{t.accent_text}">CIBC</tspan><tspan class="proof-val">  &#xB7;  14M client records, SAS/SQL &amp; Tableau BI</tspan></text>
  <line x1="322" y1="371" x2="322" y2="390" stroke="{t.rule_strong}"/>
  <text x="336" y="384"><tspan class="mono proof-org" fill="{t.accent_text}">ACCENTURE</tspan><tspan class="proof-val">  &#xB7;  +60% detection recall, ~$3K/mo AWS</tspan></text>
  <line x1="636" y1="371" x2="636" y2="390" stroke="{t.rule_strong}"/>
  <text x="650" y="384"><tspan class="mono proof-org" fill="{t.teal}">UBC MBAN</tspan><tspan class="proof-val">  &#xB7;  3.8 / 4.0, Toronto Open Data</tspan></text>
</svg>
"""
    assert_github_svg_safe(svg)
    return svg


# ---------------------------------------------------------------------------
# Plate 02: The Public Audit Receipt (competition #6 verbatim + live civic data)
# ---------------------------------------------------------------------------

RECEIPT_THEMES = {
    "dark": {
        "bg": "#0D0E10",
        "surface": "#101115",
        "desk": "#121318",
        "card": "#15161A",
        "card_hover": "#1C1E25",
        "paper": "#181A21",
        "paper_edge": "#2B2F3B",
        "paper_shadow": "#050608",
        "paper_tint": "#1E2029",
        "printer_body": "#1C1E26",
        "printer_top": "#282B36",
        "printer_chute": "#07080A",
        "ink": "#F4F3EE",
        "ink_sec": "#C9C8C0",
        "ink_muted": "#9A9890",
        "rule": "#262830",
        "rule_strong": "#3E4250",
        "grid": "#1B1D24",
        "accent": "#F07148",
        "accent_text": "#F58A67",
        "accent_soft": "#2B1A15",
        "teal": "#2DD4BF",
        "teal_soft": "#122926",
        "amber": "#F59E0B",
        "amber_soft": "#2B2110",
        "slate": "#94A3B8",
        "slate_soft": "#1E2430",
        "barcode": "#F4F3EE",
        "stamp_bg_opacity": "0.14",
        "thermal_glow": "#F07148",
    },
    "light": {
        "bg": "#F4F3EE",
        "surface": "#ECEAE2",
        "desk": "#E8E5DC",
        "card": "#FFFFFF",
        "card_hover": "#FAF9F5",
        "paper": "#FFFFFF",
        "paper_edge": "#CFCBC0",
        "paper_shadow": "#B5B0A3",
        "paper_tint": "#F8F7F2",
        "printer_body": "#242320",
        "printer_top": "#35332F",
        "printer_chute": "#0F0E0D",
        "ink": "#111111",
        "ink_sec": "#3B3A36",
        "ink_muted": "#595751",
        "rule": "#DAD7CE",
        "rule_strong": "#B8B4A8",
        "grid": "#DDD9CE",
        "accent": "#C8431B",
        "accent_text": "#A93412",
        "accent_soft": "#F7E6DF",
        "teal": "#0F766E",
        "teal_soft": "#DFEEEC",
        "amber": "#9A5507",
        "amber_soft": "#F5EAD8",
        "slate": "#334155",
        "slate_soft": "#E2E8F0",
        "barcode": "#111111",
        "stamp_bg_opacity": "0.09",
        "thermal_glow": "#C8431B",
    },
}


def _serrated_polygon(x: float, y: float, w: float, h: float, tooth_w: float = 8.0, tooth_h: float = 4.5) -> str:
    """Return SVG polygon points for a thermal receipt slip with serrated top & bottom tear edges."""
    pts: list[str] = []
    n = int(round(w / tooth_w))
    step = w / n
    # Top serrated edge left -> right
    pts.append(f"{x:.1f},{y + tooth_h:.1f}")
    for i in range(n):
        x_mid = x + (i + 0.5) * step
        x_end = x + (i + 1) * step
        pts.append(f"{x_mid:.1f},{y:.1f}")
        pts.append(f"{x_end:.1f},{y + tooth_h:.1f}")
    # Bottom serrated edge right -> left
    pts.append(f"{x + w:.1f},{y + h - tooth_h:.1f}")
    for i in range(n - 1, -1, -1):
        x_mid = x + (i + 0.5) * step
        x_start = x + i * step
        pts.append(f"{x_mid:.1f},{y + h:.1f}")
        pts.append(f"{x_start:.1f},{y + h - tooth_h:.1f}")
    return " ".join(pts)


def _receipt_barcode(x0: float, y0: float, width: float, height: float, fill: str) -> str:
    """Generate deterministic Code-128-style vector barcode bars for TOTHEDATA.ORG / RUCHIR321."""
    # Authentic Code-128 bar-width sequence (bar, space, bar, space...)
    pattern = [
        2, 1, 2, 2, 2, 2, 1, 2, 1, 1, 3, 2, 2, 1, 1, 3, 2, 2, 1, 2, 2, 1, 3, 1,
        2, 2, 1, 1, 2, 3, 1, 1, 3, 2, 1, 2, 2, 1, 2, 1, 3, 2, 1, 2, 1, 3, 2, 1,
        3, 1, 1, 2, 2, 2, 1, 2, 2, 2, 1, 3, 2, 1, 1, 2, 3, 1, 2, 2, 2, 1, 1, 2,
        1, 3, 2, 1, 2, 2, 2, 1, 2, 2, 1, 1, 2, 3, 1, 2, 1, 2, 3, 1, 1, 2, 2, 2,
        2, 1, 3, 1, 1, 2, 2, 1, 2, 3, 1, 1, 2, 3, 3, 1, 1, 1, 2,
    ]
    total_units = sum(pattern)
    unit = width / total_units
    rects: list[str] = []
    cx = x0
    for idx, units in enumerate(pattern):
        w = units * unit
        if idx % 2 == 0:
            rects.append(f'<rect x="{cx:.2f}" y="{y0:.1f}" width="{max(w, 0.9):.2f}" height="{height:.1f}" fill="{fill}"/>')
        cx += w
    return "\n        ".join(rects)


def _receipt_slip_a(t: dict[str, str], y_off: float, include_stamps: bool = True, uid: str = "a") -> str:
    """Render Batch A thermal receipt slip (CIBC & Accenture) starting at local y=y_off (height 248)."""
    x0 = 404.0
    w = 436.0
    h = 248.0
    poly = _serrated_polygon(x0, y_off, w, h)
    shadow_poly = _serrated_polygon(x0 + 3.0, y_off + 4.0, w, h)

    stamps = ""
    if include_stamps:
        stamps = f"""
      <!-- Physical terracotta rubber stamp 1: AUDITED CIBC 14M -->
      <g transform="translate(664 {y_off + 85:.1f}) rotate(-8)">
        <g class="stamp-a1">
          <rect x="-70" y="-16.5" width="140" height="33" rx="3" fill="{t['accent']}" fill-opacity="{t['stamp_bg_opacity']}" stroke="{t['accent_text']}" stroke-width="2.0"/>
          <rect x="-66" y="-12.5" width="132" height="25" rx="1.5" fill="none" stroke="{t['accent_text']}" stroke-width="0.85" stroke-dasharray="3 1.5"/>
          <text class="mono" x="0" y="-1" text-anchor="middle" font-size="9.2" font-weight="700" letter-spacing="1.0" fill="{t['accent_text']}">AUDITED &#xB7; CIBC 14M</text>
          <text class="mono" x="0" y="9.5" text-anchor="middle" font-size="6.9" font-weight="600" letter-spacing="0.85" fill="{t['accent_text']}">SHAP &#xB7; 250+ VARS &#xB7; BI</text>
        </g>
      </g>

      <!-- Physical civic teal rubber stamp 2: VERIFIED +60% RECALL -->
      <g transform="translate(658 {y_off + 168:.1f}) rotate(6)">
        <g class="stamp-a2">
          <rect x="-73" y="-16" width="146" height="32" rx="16" fill="{t['teal']}" fill-opacity="{t['stamp_bg_opacity']}" stroke="{t['teal']}" stroke-width="1.95"/>
          <rect x="-69" y="-12" width="138" height="24" rx="12" fill="none" stroke="{t['teal']}" stroke-width="0.85" stroke-dasharray="2.5 1.5"/>
          <text class="mono" x="0" y="-1" text-anchor="middle" font-size="8.8" font-weight="700" letter-spacing="0.8" fill="{t['teal']}">VERIFIED &#xB7; +60% RECALL</text>
          <text class="mono" x="0" y="9" text-anchor="middle" font-size="6.8" font-weight="600" letter-spacing="0.75" fill="{t['teal']}">ACCENTURE &#xB7; ~$3K/MO AWS</text>
        </g>
      </g>"""

    return f"""
      <!-- Receipt Slip A ({uid}) -->
      <polygon points="{shadow_poly}" fill="{t['paper_shadow']}" opacity="0.34"/>
      <polygon points="{poly}" fill="{t['paper']}" stroke="{t['paper_edge']}" stroke-width="0.9"/>
      <rect x="{x0 + 1:.1f}" y="{y_off + 5:.1f}" width="10" height="{h - 10:.1f}" fill="url(#paper-shade-l)"/>
      <rect x="{x0 + w - 11:.1f}" y="{y_off + 5:.1f}" width="10" height="{h - 10:.1f}" fill="url(#paper-shade-r)"/>

      <!-- Header -->
      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 23:.1f}" font-size="9.2" font-weight="700" letter-spacing="1.0" fill="{t['ink']}">PUBLIC AUDIT RECEIPT</text>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 23:.1f}" text-anchor="end" font-size="8.2" font-weight="600" letter-spacing="0.7" fill="{t['accent_text']}">BATCH 01 / 02  &#xB7;  #R-321</text>
      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 35:.1f}" font-size="7.6" letter-spacing="0.6" fill="{t['ink_muted']}">ENTERPRISE RISK, BI &amp; PRODUCTION ML  &#xB7;  TORONTO, ON</text>
      <line x1="{x0 + 18:.1f}" y1="{y_off + 42:.1f}" x2="{x0 + w - 18:.1f}" y2="{y_off + 42:.1f}" stroke="{t['rule_strong']}" stroke-width="1" stroke-dasharray="3 2"/>

      <!-- CIBC Block -->
      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 57:.1f}" font-size="8.8" font-weight="700" letter-spacing="0.7" fill="{t['accent_text']}">01. CIBC  //  DATA SCIENTIST</text>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 57:.1f}" text-anchor="end" font-size="7.6" fill="{t['ink_muted']}">TORONTO, ON</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 73:.1f}" font-size="9.2" fill="{t['ink_sec']}">Client Records Modeled</text>
      <line x1="{x0 + 165:.1f}" y1="{y_off + 71:.1f}" x2="{x0 + 318:.1f}" y2="{y_off + 71:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 73:.1f}" text-anchor="end" font-size="9.6" font-weight="700" fill="{t['ink']}">14,000,000</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 89:.1f}" font-size="9.2" fill="{t['ink_sec']}">SAS / SQL Feature Store</text>
      <line x1="{x0 + 170:.1f}" y1="{y_off + 87:.1f}" x2="{x0 + 298:.1f}" y2="{y_off + 87:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 89:.1f}" text-anchor="end" font-size="9.4" font-weight="700" fill="{t['ink']}">250+ VARS</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 105:.1f}" font-size="9.2" fill="{t['ink_sec']}">Credit Models &amp; BI Feed</text>
      <line x1="{x0 + 172:.1f}" y1="{y_off + 103:.1f}" x2="{x0 + 278:.1f}" y2="{y_off + 103:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 105:.1f}" text-anchor="end" font-size="9.2" font-weight="600" fill="{t['ink']}">SHAP + TABLEAU</text>

      <line x1="{x0 + 18:.1f}" y1="{y_off + 116:.1f}" x2="{x0 + w - 18:.1f}" y2="{y_off + 116:.1f}" stroke="{t['rule']}" stroke-width="0.9"/>

      <!-- Accenture Block -->
      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 132:.1f}" font-size="8.8" font-weight="700" letter-spacing="0.7" fill="{t['teal']}">02. ACCENTURE  //  ML ENGINEER</text>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 132:.1f}" text-anchor="end" font-size="7.6" fill="{t['ink_muted']}">10+ SOURCES</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 148:.1f}" font-size="9.2" fill="{t['ink_sec']}">Sensitive-Data Detection</text>
      <line x1="{x0 + 176:.1f}" y1="{y_off + 146:.1f}" x2="{x0 + 306:.1f}" y2="{y_off + 146:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 148:.1f}" text-anchor="end" font-size="9.6" font-weight="700" fill="{t['teal']}">+60% RECALL</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 164:.1f}" font-size="9.2" fill="{t['ink_sec']}">AWS Cloud Cost Reduction</text>
      <line x1="{x0 + 176:.1f}" y1="{y_off + 162:.1f}" x2="{x0 + 318:.1f}" y2="{y_off + 162:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 164:.1f}" text-anchor="end" font-size="9.4" font-weight="700" fill="{t['ink']}">~$3K / MO</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 180:.1f}" font-size="9.2" fill="{t['ink_sec']}">8-Person Team Delivery</text>
      <line x1="{x0 + 164:.1f}" y1="{y_off + 178:.1f}" x2="{x0 + 306:.1f}" y2="{y_off + 178:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 180:.1f}" text-anchor="end" font-size="9.4" font-weight="700" fill="{t['ink']}">+50% VELOCITY</text>

      <!-- Batch A Subtotal -->
      <line x1="{x0 + 18:.1f}" y1="{y_off + 195:.1f}" x2="{x0 + w - 18:.1f}" y2="{y_off + 195:.1f}" stroke="{t['rule_strong']}" stroke-width="1.2"/>
      <rect x="{x0 + 18:.1f}" y="{y_off + 202:.1f}" width="{w - 36:.1f}" height="24" rx="3" fill="{t['paper_tint']}"/>
      <text class="mono" x="{x0 + 28:.1f}" y="{y_off + 218:.1f}" font-size="8.6" font-weight="700" letter-spacing="0.6" fill="{t['ink']}">SUBTOTAL (ENTERPRISE)</text>
      <text class="mono" x="{x0 + w - 28:.1f}" y="{y_off + 218:.1f}" text-anchor="end" font-size="8.8" font-weight="700" fill="{t['teal']}">100% AUDITED</text>
      <text class="mono" x="{x0 + w / 2:.1f}" y="{y_off + 237:.1f}" text-anchor="middle" font-size="7.3" letter-spacing="0.8" fill="{t['ink_muted']}">NEXT FEED: CIVIC AWARD, QUANT &amp; BARCODE</text>
      {stamps}
"""


def _receipt_slip_b(t: dict[str, str], y_off: float, ckan_packages: int, rows_short: str) -> str:
    """Render Batch B thermal receipt slip (Toronto Open Data 2025, TOtheData, Quant, Barcode)."""
    x0 = 404.0
    w = 436.0
    h = 248.0
    poly = _serrated_polygon(x0, y_off, w, h)
    shadow_poly = _serrated_polygon(x0 + 3.0, y_off + 4.0, w, h)
    barcode = _receipt_barcode(x0 + 58.0, y_off + 207.0, w - 116.0, 20.0, t["barcode"])

    return f"""
      <!-- Receipt Slip B -->
      <polygon points="{shadow_poly}" fill="{t['paper_shadow']}" opacity="0.34"/>
      <polygon points="{poly}" fill="{t['paper']}" stroke="{t['paper_edge']}" stroke-width="0.9"/>
      <rect x="{x0 + 1:.1f}" y="{y_off + 5:.1f}" width="10" height="{h - 10:.1f}" fill="url(#paper-shade-l)"/>
      <rect x="{x0 + w - 11:.1f}" y="{y_off + 5:.1f}" width="10" height="{h - 10:.1f}" fill="url(#paper-shade-r)"/>

      <!-- Header -->
      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 23:.1f}" font-size="9.2" font-weight="700" letter-spacing="1.0" fill="{t['ink']}">PUBLIC AUDIT RECEIPT</text>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 23:.1f}" text-anchor="end" font-size="8.2" font-weight="600" letter-spacing="0.7" fill="{t['amber']}">BATCH 02 / 02  &#xB7;  #R-321</text>
      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 35:.1f}" font-size="7.6" letter-spacing="0.6" fill="{t['ink_muted']}">CIVIC AWARD, OPEN DATA &amp; QUANT RESEARCH</text>
      <line x1="{x0 + 18:.1f}" y1="{y_off + 42:.1f}" x2="{x0 + w - 18:.1f}" y2="{y_off + 42:.1f}" stroke="{t['rule_strong']}" stroke-width="1" stroke-dasharray="3 2"/>

      <!-- Civic Award Block -->
      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 56:.1f}" font-size="8.6" font-weight="700" letter-spacing="0.6" fill="{t['amber']}">03. TORONTO OPEN DATA AWARDS 2025</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 71:.1f}" font-size="9.0" fill="{t['ink_sec']}">Honorable Mention</text>
      <line x1="{x0 + 138:.1f}" y1="{y_off + 69:.1f}" x2="{x0 + 278:.1f}" y2="{y_off + 69:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 71:.1f}" text-anchor="end" font-size="9.0" font-weight="700" fill="{t['ink']}">ckan-mcp-server</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 86:.1f}" font-size="9.0" fill="{t['ink_sec']}">TOtheData Civic Lab</text>
      <line x1="{x0 + 148:.1f}" y1="{y_off + 84:.1f}" x2="{x0 + 258:.1f}" y2="{y_off + 84:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 86:.1f}" text-anchor="end" font-size="9.0" font-weight="700" fill="{t['ink']}">{ckan_packages:,} PKGS / 25 WARDS</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 101:.1f}" font-size="9.0" fill="{t['ink_sec']}">Audited Civic Rows</text>
      <line x1="{x0 + 142:.1f}" y1="{y_off + 99:.1f}" x2="{x0 + 318:.1f}" y2="{y_off + 99:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 101:.1f}" text-anchor="end" font-size="9.4" font-weight="700" fill="{t['accent_text']}">{escape(rows_short)} ROWS</text>

      <line x1="{x0 + 18:.1f}" y1="{y_off + 111:.1f}" x2="{x0 + w - 18:.1f}" y2="{y_off + 111:.1f}" stroke="{t['rule']}" stroke-width="0.9"/>

      <!-- Academic & Quant Block -->
      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 125:.1f}" font-size="8.6" font-weight="700" letter-spacing="0.6" fill="{t['slate']}">04. UBC SAUDER MBAN  //  QUANT &amp; RESEARCH</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 140:.1f}" font-size="9.0" fill="{t['ink_sec']}">UBC Sauder MBAN · Freight</text>
      <line x1="{x0 + 186:.1f}" y1="{y_off + 138:.1f}" x2="{x0 + 278:.1f}" y2="{y_off + 138:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 140:.1f}" text-anchor="end" font-size="9.0" font-weight="700" fill="{t['ink']}">3.8/4.0 · 4.73% MAPE</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 155:.1f}" font-size="9.0" fill="{t['ink_sec']}">Betting Against Beta (96y)</text>
      <line x1="{x0 + 190:.1f}" y1="{y_off + 153:.1f}" x2="{x0 + 298:.1f}" y2="{y_off + 153:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 155:.1f}" text-anchor="end" font-size="9.0" font-weight="700" fill="{t['teal']}">+8.51%/YR ALPHA</text>

      <text class="mono" x="{x0 + 18:.1f}" y="{y_off + 170:.1f}" font-size="9.0" fill="{t['ink_sec']}">IRJET Peer-Reviewed GAN</text>
      <line x1="{x0 + 176:.1f}" y1="{y_off + 168:.1f}" x2="{x0 + 322:.1f}" y2="{y_off + 168:.1f}" stroke="{t['rule_strong']}" stroke-width="0.8" stroke-dasharray="1.5 3"/>
      <text class="mono" x="{x0 + w - 18:.1f}" y="{y_off + 170:.1f}" text-anchor="end" font-size="9.0" font-weight="700" fill="{t['ink']}">26.87 dB PSNR</text>

      <!-- Punchline Total + Code-128 Barcode -->
      <line x1="{x0 + 18:.1f}" y1="{y_off + 180:.1f}" x2="{x0 + w - 18:.1f}" y2="{y_off + 180:.1f}" stroke="{t['rule_strong']}" stroke-width="1.2"/>
      <rect x="{x0 + 18:.1f}" y="{y_off + 184:.1f}" width="{w - 36:.1f}" height="18" rx="2.5" fill="{t['accent_soft']}"/>
      <text class="mono" x="{x0 + 28:.1f}" y="{y_off + 196.5:.1f}" font-size="8.7" font-weight="700" letter-spacing="0.8" fill="{t['accent_text']}">UNVERIFIED CLAIMS</text>
      <text class="mono" x="{x0 + w - 28:.1f}" y="{y_off + 196.5:.1f}" text-anchor="end" font-size="9.5" font-weight="700" fill="{t['accent_text']}">0.00</text>

      <!-- Code-128 Vector Barcode -->
      <g opacity="0.92">
        {barcode}
      </g>
      <text class="mono" x="{x0 + w / 2:.1f}" y="{y_off + 237:.1f}" text-anchor="middle" font-size="7.4" letter-spacing="2.2" fill="{t['ink_muted']}">TOTHEDATA.ORG  &#xB7;  RUCHIR321</text>

      <!-- Physical circular terracotta civic award stamp -->
      <g transform="translate(668 {y_off + 78:.1f}) rotate(-9)">
        <g class="stamp-b1">
          <circle cx="0" cy="0" r="29" fill="{t['accent']}" fill-opacity="{t['stamp_bg_opacity']}" stroke="{t['accent_text']}" stroke-width="1.95"/>
          <circle cx="0" cy="0" r="25" fill="none" stroke="{t['accent_text']}" stroke-width="0.85" stroke-dasharray="2.8 1.4"/>
          <line x1="-21" y1="-7" x2="21" y2="-7" stroke="{t['accent_text']}" stroke-width="0.8"/>
          <line x1="-21" y1="7.5" x2="21" y2="7.5" stroke="{t['accent_text']}" stroke-width="0.8"/>
          <text class="mono" x="0" y="-11.5" text-anchor="middle" font-size="5.8" font-weight="700" letter-spacing="0.55" fill="{t['accent_text']}">TORONTO</text>
          <text class="mono" x="0" y="2.8" text-anchor="middle" font-size="7.8" font-weight="700" letter-spacing="0.4" fill="{t['accent_text']}">OPEN DATA</text>
          <text class="mono" x="0" y="16.2" text-anchor="middle" font-size="6.4" font-weight="700" letter-spacing="0.55" fill="{t['accent_text']}">2025 AWARD</text>
        </g>
      </g>
"""


def _receipt_perforation(t: dict[str, str], y_off: float) -> str:
    """Render the perforated tear divider between Batch A and Batch B (height 28)."""
    x0 = 404.0
    w = 436.0
    ym = y_off + 14.0
    return f"""
      <!-- Perforated tear divider -->
      <line x1="{x0 + 8:.1f}" y1="{ym:.1f}" x2="{x0 + w - 8:.1f}" y2="{ym:.1f}" stroke="{t['rule_strong']}" stroke-width="1" stroke-dasharray="4 4"/>
      <rect x="{x0 + 152:.1f}" y="{ym - 6:.1f}" width="132" height="12" rx="2" fill="{t['desk']}"/>
      <text class="mono" x="{x0 + w / 2:.1f}" y="{ym + 2.5:.1f}" text-anchor="middle" font-size="7.0" letter-spacing="1.0" fill="{t['ink_muted']}">PERFORATED TEAR LINE</text>
"""


def render_receipt_svg(
    cache: dict[str, Any],
    theme: Theme,
    *,
    fonts: dict[str, str] | None = None,
) -> str:
    """Render Plate 02: Competition #6 The Public Audit Receipt verbatim with live civic binding."""
    t = RECEIPT_THEMES[theme.name]
    civic = cache["civic_atlas"]
    gh = cache["github"]
    ckan_packages = int(civic["ckan_packages"])
    rows_short = format_rows_short(int(civic["audited_rows"]))
    active_strs = int(civic["active_strs"])
    published_studies = int(civic["published_studies"])
    synced_date = str(gh["synced_date"])
    font_css = build_font_face_css(fonts)
    # Static reduced-motion receipt (combined concise audit summary + barcode)
    static_poly = _serrated_polygon(404.0, 83.0, 436.0, 248.0)
    static_barcode = _receipt_barcode(462.0, 290.0, 320.0, 20.0, t["barcode"])

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 360" width="900" height="360" role="img" aria-labelledby="c06-title c06-desc">
  <title id="c06-title">Ruchir Attri: The Public Audit Receipt</title>
  <desc id="c06-desc">Permanent 4-seal verification docket and live thermal audit receipt printer presenting Ruchir Attri's audited accomplishments: CIBC Data Scientist (14M client records, 250+ SAS/SQL variables, SHAP credit models, live Tableau BI), Accenture Machine Learning Engineer (+60% detection recall across 10+ sources, ~$3K/mo AWS saved, +50% team velocity), Toronto Open Data Awards 2025 Honorable Mention for Innovation (ckan-mcp-server, TOtheData {ckan_packages:,} CKAN packages, {escape(rows_short)} audited civic rows, {active_strs:,} live STRs, {published_studies} studies, synced {escape(synced_date)}, 25 wards), UBC Sauder MBAN (3.8/4.0), Freight Flow (4.73% 6-mo MAPE), Betting Against Beta (+8.51%/yr 96-yr US alpha), and IRJET peer-reviewed GAN (26.87 dB). Unverified claims: 0.00.</desc>
  <style>
    {font_css}
    svg {{ fill: {t['ink']}; font-family: 'AtlasSans', -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    .serif {{ font-family: 'AtlasSerif', Georgia, 'Times New Roman', serif; }}
    .mono {{ font-family: 'AtlasMono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; }}

    /* Gravity-fed thermal receipt roll: 12s mathematically seamless loop
       t=0.5s (4.2%): Batch A mid-print emerging from brass slot
       t=4.5s (37.5%): Batch A locked + both physical rubber stamps seated
       t=9.5s (79.2%): Batch B locked + 2025 Civic Award stamp + barcode seated */
    .receipt-roll {{
      animation: thermal-feed 12s linear infinite;
    }}
    @keyframes thermal-feed {{
      0.0%   {{ transform: translateY(-150px); }}
      2.5%   {{ transform: translateY(-120px); }}
      4.5%   {{ transform: translateY(-92px); }}
      7.0%   {{ transform: translateY(-64px); }}
      9.5%   {{ transform: translateY(-38px); }}
      12.0%  {{ transform: translateY(-14px); }}
      15.0%  {{ transform: translateY(6px); }}
      48.0%  {{ transform: translateY(6px); }}
      50.5%  {{ transform: translateY(58px); }}
      53.0%  {{ transform: translateY(114px); }}
      55.5%  {{ transform: translateY(170px); }}
      58.0%  {{ transform: translateY(226px); }}
      61.0%  {{ transform: translateY(282px); }}
      93.5%  {{ transform: translateY(282px); }}
      96.5%  {{ transform: translateY(342px); }}
      100.0% {{ transform: translateY(402px); }}
    }}

    /* Physical rubber stamp impact impressions */
    .stamp-a1 {{
      opacity: 0;
      transform: scale(1.42);
      animation: stamp-a1-hit 12s cubic-bezier(0.22, 1, 0.36, 1) infinite;
    }}
    @keyframes stamp-a1-hit {{
      0%, 19%   {{ opacity: 0; transform: scale(1.42); }}
      21.5%     {{ opacity: 0.96; transform: scale(0.96); }}
      23%       {{ opacity: 0.92; transform: scale(1.0); }}
      58%       {{ opacity: 0.92; transform: scale(1.0); }}
      61%, 100% {{ opacity: 0; transform: scale(1.0); }}
    }}

    .stamp-a2 {{
      opacity: 0;
      transform: scale(1.42);
      animation: stamp-a2-hit 12s cubic-bezier(0.22, 1, 0.36, 1) infinite;
    }}
    @keyframes stamp-a2-hit {{
      0%, 26%   {{ opacity: 0; transform: scale(1.42); }}
      28.5%     {{ opacity: 0.96; transform: scale(0.96); }}
      30%       {{ opacity: 0.92; transform: scale(1.0); }}
      58%       {{ opacity: 0.92; transform: scale(1.0); }}
      61%, 100% {{ opacity: 0; transform: scale(1.0); }}
    }}

    .stamp-b1 {{
      opacity: 0;
      transform: scale(1.45);
      animation: stamp-b1-hit 12s cubic-bezier(0.22, 1, 0.36, 1) infinite;
    }}
    @keyframes stamp-b1-hit {{
      0%, 66%   {{ opacity: 0; transform: scale(1.45); }}
      68.5%     {{ opacity: 0.96; transform: scale(0.96); }}
      70%       {{ opacity: 0.93; transform: scale(1.0); }}
      97%       {{ opacity: 0.93; transform: scale(1.0); }}
      100%      {{ opacity: 0; transform: scale(1.0); }}
    }}

    /* Printer status LEDs and thermal printhead bar */
    .led-feed {{
      animation: led-feed-pulse 12s linear infinite;
    }}
    @keyframes led-feed-pulse {{
      0%, 15%   {{ opacity: 1; }}
      16%, 47%  {{ opacity: 0.22; }}
      48%, 61%  {{ opacity: 1; }}
      62%, 93%  {{ opacity: 0.22; }}
      94%, 100% {{ opacity: 1; }}
    }}
    .led-seal {{
      animation: led-seal-pulse 12s linear infinite;
    }}
    @keyframes led-seal-pulse {{
      0%, 18%   {{ opacity: 0.2; }}
      20%, 31%  {{ opacity: 1; }}
      32%, 65%  {{ opacity: 0.25; }}
      67%, 73%  {{ opacity: 1; }}
      74%, 100% {{ opacity: 0.2; }}
    }}
    .thermal-head {{
      animation: head-scan 12s linear infinite;
    }}
    @keyframes head-scan {{
      0%, 15%   {{ opacity: 0.72; }}
      16%, 47%  {{ opacity: 0.0; }}
      48%, 61%  {{ opacity: 0.72; }}
      62%, 93%  {{ opacity: 0.0; }}
      94%, 100% {{ opacity: 0.72; }}
    }}

    /* Left docket active batch sync highlight */
    .docket-batch-a {{
      animation: docket-a-glow 12s ease-in-out infinite;
    }}
    @keyframes docket-a-glow {{
      0%, 49%   {{ stroke: {t['accent']}; stroke-opacity: 0.85; }}
      52%, 95%  {{ stroke: {t['rule']}; stroke-opacity: 1; }}
      98%, 100% {{ stroke: {t['accent']}; stroke-opacity: 0.85; }}
    }}
    .docket-batch-b {{
      animation: docket-b-glow 12s ease-in-out infinite;
    }}
    @keyframes docket-b-glow {{
      0%, 49%   {{ stroke: {t['rule']}; stroke-opacity: 1; }}
      52%, 95%  {{ stroke: {t['teal']}; stroke-opacity: 0.85; }}
      98%, 100% {{ stroke: {t['rule']}; stroke-opacity: 1; }}
    }}

    .live-dot {{
      animation: soft-pulse 2.4s ease-in-out infinite;
    }}
    @keyframes soft-pulse {{
      0%, 100% {{ opacity: 1; }}
      50%      {{ opacity: 0.35; }}
    }}

    .static-fallback {{ display: none; }}

    @media (prefers-reduced-motion: reduce) {{
      .receipt-roll, .stamp-a1, .stamp-a2, .stamp-b1,
      .led-feed, .led-seal, .thermal-head,
      .docket-batch-a, .docket-batch-b, .live-dot {{
        animation: none !important;
      }}
      .animated-stage {{ display: none; }}
      .static-fallback {{ display: block; }}
    }}
  </style>

  <defs>
    <clipPath id="c06-outer">
      <rect x="0.5" y="0.5" width="899" height="359" rx="10"/>
    </clipPath>
    <clipPath id="paper-slot-clip">
      <rect x="392" y="77" width="460" height="264"/>
    </clipPath>
    <pattern id="desk-grid" width="20" height="20" patternUnits="userSpaceOnUse">
      <path d="M 20 0 L 0 0 0 20" fill="none" stroke="{t['grid']}" stroke-width="0.7"/>
    </pattern>
    <linearGradient id="paper-shade-l" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{t['paper_shadow']}" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="{t['paper_shadow']}" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="paper-shade-r" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{t['paper_shadow']}" stop-opacity="0"/>
      <stop offset="100%" stop-color="{t['paper_shadow']}" stop-opacity="0.18"/>
    </linearGradient>
    <linearGradient id="chute-shadow" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#000000" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="#000000" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="printer-bezel" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="{t['printer_top']}"/>
      <stop offset="100%" stop-color="{t['printer_body']}"/>
    </linearGradient>
  </defs>

  <g clip-path="url(#c06-outer)">
    <!-- Background canvas -->
    <rect width="900" height="360" fill="{t['bg']}"/>

    <!-- Top framing rail (harmonized with Plate 01) -->
    <rect x="0" y="0" width="900" height="32" fill="{t['surface']}"/>
    <line x1="0" y1="32" x2="900" y2="32" stroke="{t['rule']}" stroke-width="1"/>
    <circle cx="24" cy="16" r="3" fill="{t['accent']}"/>
    <text class="mono" x="35" y="19.5" font-size="8.6" font-weight="700" letter-spacing="1.05" fill="{t['ink_muted']}">PLATE 02  &#xB7;  THE PUBLIC AUDIT RECEIPT</text>
    <text class="mono" x="876" y="19.5" text-anchor="end" font-size="8.4" letter-spacing="0.85" fill="{t['ink_muted']}">RUCHIR ATTRI  &#xB7;  TOTHEDATA.ORG  &#xB7;  TORONTO, ON</text>

    <!-- ============================================================ -->
    <!-- LEFT COLUMN: PERMANENT 4-SEAL VERIFICATION DOCKET            -->
    <!-- ============================================================ -->
    <rect x="24" y="45" width="3.5" height="40" rx="1.75" fill="{t['accent']}"/>
    <text class="serif" x="36" y="64" font-size="21" font-weight="600" letter-spacing="-0.3" fill="{t['ink']}">Decisions Teams Can Audit.</text>
    <text class="mono" x="36" y="80" font-size="8.2" font-weight="600" letter-spacing="0.85" fill="{t['ink_muted']}">4-SEAL VERIFICATION DOCKET  &#xB7;  6-SEC SCAN</text>

    <!-- Seal 01: CIBC -->
    <g>
      <rect class="docket-batch-a" x="24" y="96" width="324" height="52" rx="4" fill="{t['card']}" stroke="{t['rule']}" stroke-width="1"/>
      <rect x="24.5" y="96.5" width="76" height="51" rx="3.5" fill="{t['accent_soft']}"/>
      <line x1="100.5" y1="96.5" x2="100.5" y2="147.5" stroke="{t['rule']}" stroke-width="1"/>
      <text class="serif" x="62.5" y="124" text-anchor="middle" font-size="20" font-weight="600" fill="{t['ink']}">14M</text>
      <text class="mono" x="62.5" y="138" text-anchor="middle" font-size="7.1" font-weight="700" letter-spacing="0.7" fill="{t['accent_text']}">RECORDS</text>
      <text class="mono" x="110" y="113" font-size="8.6" font-weight="700" letter-spacing="0.5" fill="{t['accent_text']}">CIBC  &#xB7;  DATA SCIENTIST</text>
      <text x="110" y="128" font-size="9.7" font-weight="500" fill="{t['ink_sec']}">250+ SAS/SQL vars (10+ CIW tables)</text>
      <text x="110" y="141" font-size="9.3" fill="{t['ink_muted']}">SHAP credit models &#xB7; Live Tableau BI</text>
      <circle cx="335" cy="109" r="6.5" fill="{t['accent_soft']}" stroke="{t['accent_text']}" stroke-width="0.9"/>
      <path d="M332 109.2 L334.2 111.4 L338.2 106.8" fill="none" stroke="{t['accent_text']}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>
    </g>

    <!-- Seal 02: Accenture -->
    <g>
      <rect class="docket-batch-a" x="24" y="155" width="324" height="52" rx="4" fill="{t['card']}" stroke="{t['rule']}" stroke-width="1"/>
      <rect x="24.5" y="155.5" width="76" height="51" rx="3.5" fill="{t['teal_soft']}"/>
      <line x1="100.5" y1="155.5" x2="100.5" y2="206.5" stroke="{t['rule']}" stroke-width="1"/>
      <text class="serif" x="62.5" y="183" text-anchor="middle" font-size="19.5" font-weight="600" fill="{t['ink']}">+60%</text>
      <text class="mono" x="62.5" y="197" text-anchor="middle" font-size="7.1" font-weight="700" letter-spacing="0.7" fill="{t['teal']}">RECALL</text>
      <text class="mono" x="110" y="172" font-size="8.6" font-weight="700" letter-spacing="0.5" fill="{t['teal']}">ACCENTURE  &#xB7;  ML ENGINEER</text>
      <text x="110" y="187" font-size="9.7" font-weight="500" fill="{t['ink_sec']}">Detection recall across 10+ sources</text>
      <text x="110" y="200" font-size="9.3" fill="{t['ink_muted']}">~$3K/mo AWS saved &#xB7; +50% velocity</text>
      <circle cx="335" cy="168" r="6.5" fill="{t['teal_soft']}" stroke="{t['teal']}" stroke-width="0.9"/>
      <path d="M332 168.2 L334.2 170.4 L338.2 165.8" fill="none" stroke="{t['teal']}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>
    </g>

    <!-- Seal 03: Toronto Open Data Awards 2025 -->
    <g>
      <rect class="docket-batch-b" x="24" y="214" width="324" height="52" rx="4" fill="{t['card']}" stroke="{t['rule']}" stroke-width="1"/>
      <rect x="24.5" y="214.5" width="76" height="51" rx="3.5" fill="{t['amber_soft']}"/>
      <line x1="100.5" y1="214.5" x2="100.5" y2="265.5" stroke="{t['rule']}" stroke-width="1"/>
      <text class="serif" x="62.5" y="242" text-anchor="middle" font-size="19.5" font-weight="600" fill="{t['ink']}">2025</text>
      <text class="mono" x="62.5" y="256" text-anchor="middle" font-size="7.1" font-weight="700" letter-spacing="0.7" fill="{t['amber']}">TO AWARD</text>
      <text class="mono" x="110" y="231" font-size="8.2" font-weight="700" letter-spacing="0.35" fill="{t['amber']}">TORONTO OPEN DATA AWARDS 2025</text>
      <text x="110" y="246" font-size="9.5" font-weight="500" fill="{t['ink_sec']}">Hon. Mention &#xB7; ckan-mcp-server</text>
      <text x="110" y="259" font-size="9.2" fill="{t['ink_muted']}">TOtheData &#xB7; {ckan_packages:,} pkgs &#xB7; {escape(rows_short)} rows</text>
      <circle cx="335" cy="227" r="6.5" fill="{t['amber_soft']}" stroke="{t['amber']}" stroke-width="0.9"/>
      <path d="M332 227.2 L334.2 229.4 L338.2 224.8" fill="none" stroke="{t['amber']}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>
    </g>

    <!-- Seal 04: UBC MBAN & Quant -->
    <g>
      <rect class="docket-batch-b" x="24" y="273" width="324" height="52" rx="4" fill="{t['card']}" stroke="{t['rule']}" stroke-width="1"/>
      <rect x="24.5" y="273.5" width="76" height="51" rx="3.5" fill="{t['slate_soft']}"/>
      <line x1="100.5" y1="273.5" x2="100.5" y2="324.5" stroke="{t['rule']}" stroke-width="1"/>
      <text class="serif" x="62.5" y="301" text-anchor="middle" font-size="20" font-weight="600" fill="{t['ink']}">3.8</text>
      <text class="mono" x="62.5" y="315" text-anchor="middle" font-size="7.1" font-weight="700" letter-spacing="0.7" fill="{t['slate']}">MBAN / 4.0</text>
      <text class="mono" x="110" y="290" font-size="8.4" font-weight="700" letter-spacing="0.45" fill="{t['slate']}">UBC SAUDER MBAN  &#xB7;  QUANT</text>
      <text x="110" y="305" font-size="9.5" font-weight="500" fill="{t['ink_sec']}">Freight Flow 4.73% 6-mo MAPE</text>
      <text x="110" y="318" font-size="9.2" fill="{t['ink_muted']}">BAB +8.51%/yr 96-yr &#xB7; IRJET 26.87 dB</text>
      <circle cx="335" cy="286" r="6.5" fill="{t['slate_soft']}" stroke="{t['slate']}" stroke-width="0.9"/>
      <path d="M332 286.2 L334.2 288.4 L338.2 283.8" fill="none" stroke="{t['slate']}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>
    </g>

    <!-- Left Docket Footer -->
    <circle class="live-dot" cx="29" cy="342" r="2.8" fill="{t['teal']}"/>
    <text class="mono" x="38" y="345" font-size="7.8" letter-spacing="0.7" fill="{t['ink_muted']}">4/4 SEALS VERIFIED  &#xB7;  25 WARDS  &#xB7;  ZERO UNVERIFIED CLAIMS</text>

    <!-- ============================================================ -->
    <!-- RIGHT STAGE: THERMAL AUDIT PRINTER & LIVE FEEDING RECEIPT    -->
    <!-- ============================================================ -->
    <!-- Recessed drafting mat -->
    <rect x="368" y="45" width="508" height="302" rx="6" fill="{t['desk']}" stroke="{t['rule']}" stroke-width="1"/>
    <rect x="369" y="46" width="506" height="300" rx="5.5" fill="url(#desk-grid)" opacity="0.75"/>

    <!-- Machined thermal printer head assembly -->
    <rect x="378" y="51" width="488" height="30" rx="4.5" fill="url(#printer-bezel)" stroke="{t['rule_strong']}" stroke-width="1"/>
    <line x1="382" y1="52.5" x2="862" y2="52.5" stroke="#FFFFFF" stroke-opacity="0.14" stroke-width="0.8"/>
    <text class="mono" x="392" y="65" font-size="7.8" font-weight="600" letter-spacing="1.0" fill="#C9C8C0">AUDIT-PRINT R-321  &#xB7;  THERMAL PAPER FEED</text>

    <!-- Printer LEDs -->
    <circle class="led-feed" cx="770" cy="62" r="2.6" fill="{t['amber']}"/>
    <text class="mono" x="777" y="64.8" font-size="7.1" letter-spacing="0.7" fill="#C9C8C0">FEED</text>
    <circle class="led-seal" cx="816" cy="62" r="2.6" fill="{t['accent']}"/>
    <text class="mono" x="823" y="64.8" font-size="7.1" letter-spacing="0.7" fill="#C9C8C0">SEAL</text>

    <!-- Recessed brass-lipped paper exit chute -->
    <rect x="396" y="70" width="452" height="8" rx="2" fill="{t['printer_chute']}"/>
    <line x1="398" y1="77.5" x2="846" y2="77.5" stroke="{t['accent']}" stroke-width="1.35" opacity="0.9"/>
    <!-- Thermal head glow bar when printing -->
    <rect class="thermal-head" x="404" y="75.5" width="436" height="2.4" fill="{t['thermal_glow']}"/>

    <!-- Animated Receipt Roll clipped cleanly below brass chute -->
    <g class="animated-stage" clip-path="url(#paper-slot-clip)">
      <g transform="translate(0 77)">
        <g class="receipt-roll">
          {_receipt_slip_a(t, 0.0, include_stamps=True, uid="main")}
          {_receipt_perforation(t, -28.0)}
          {_receipt_slip_b(t, -276.0, ckan_packages, rows_short)}
          {_receipt_perforation(t, -304.0)}
          {_receipt_slip_a(t, -552.0, include_stamps=False, uid="wrap")}
        </g>
      </g>
      <!-- Realistic chute overhang drop shadow on emerging paper -->
      <rect x="402" y="77" width="440" height="12" fill="url(#chute-shadow)"/>
    </g>

    <!-- Static reduced-motion receipt fallback -->
    <g class="static-fallback" clip-path="url(#paper-slot-clip)">
      <polygon points="{static_poly}" fill="{t['paper']}" stroke="{t['paper_edge']}" stroke-width="0.9"/>
      <text class="mono" x="422" y="106" font-size="9.2" font-weight="700" letter-spacing="1.0" fill="{t['ink']}">PUBLIC AUDIT RECEIPT  &#xB7;  COMPLETE</text>
      <line x1="422" y1="115" x2="822" y2="115" stroke="{t['rule_strong']}" stroke-width="1" stroke-dasharray="3 2"/>
      <text class="mono" x="422" y="133" font-size="9.0" fill="{t['ink_sec']}">CIBC Data Scientist</text>
      <text class="mono" x="822" y="133" text-anchor="end" font-size="9.2" font-weight="700" fill="{t['ink']}">14M · 250+ VARS · SHAP · BI</text>
      <text class="mono" x="422" y="151" font-size="9.0" fill="{t['ink_sec']}">Accenture ML Engineer</text>
      <text class="mono" x="822" y="151" text-anchor="end" font-size="9.2" font-weight="700" fill="{t['teal']}">+60% RECALL · ~$3K/MO · +50%</text>
      <text class="mono" x="422" y="169" font-size="9.0" fill="{t['ink_sec']}">Toronto Open Data 2025</text>
      <text class="mono" x="822" y="169" text-anchor="end" font-size="9.2" font-weight="700" fill="{t['amber']}">HON. MENTION · ckan-mcp-server</text>
      <text class="mono" x="422" y="187" font-size="9.0" fill="{t['ink_sec']}">TOtheData Civic Lab</text>
      <text class="mono" x="822" y="187" text-anchor="end" font-size="9.2" font-weight="700" fill="{t['ink']}">{ckan_packages:,} PKGS · {escape(rows_short)} · 25 WARDS</text>
      <text class="mono" x="422" y="205" font-size="9.0" fill="{t['ink_sec']}">UBC MBAN · Freight · BAB</text>
      <text class="mono" x="822" y="205" text-anchor="end" font-size="9.2" font-weight="700" fill="{t['ink']}">3.8 · 4.73% · +8.51%/YR</text>
      <text class="mono" x="422" y="223" font-size="9.0" fill="{t['ink_sec']}">IRJET Peer-Reviewed GAN</text>
      <text class="mono" x="822" y="223" text-anchor="end" font-size="9.2" font-weight="700" fill="{t['ink']}">26.87 dB PSNR</text>
      <rect x="422" y="256" width="400" height="22" rx="3" fill="{t['accent_soft']}"/>
      <text class="mono" x="432" y="270.5" font-size="8.8" font-weight="700" fill="{t['accent_text']}">UNVERIFIED CLAIMS</text>
      <text class="mono" x="812" y="270.5" text-anchor="end" font-size="9.5" font-weight="700" fill="{t['accent_text']}">0.00</text>
      <g opacity="0.92">{static_barcode}</g>
      <text class="mono" x="622" y="321" text-anchor="middle" font-size="7.4" letter-spacing="2.2" fill="{t['ink_muted']}">TOTHEDATA.ORG  &#xB7;  RUCHIR321</text>
    </g>

    <!-- Outer crisp border -->
    <rect x="0.5" y="0.5" width="899" height="359" rx="10" fill="none" stroke="{t['rule']}" stroke-width="1"/>
  </g>
</svg>
"""
    assert_github_svg_safe(svg)
    return svg


def render_telemetry_svg(
    cache: dict[str, Any],
    theme: Theme,
    *,
    fonts: dict[str, str] | None = None,
) -> str:
    """Render Plate 03: Kinetic 3-Lens Telemetry & Audited Model Proof Deck (900x290)."""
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

    # Civic Atlas live metrics
    ckan_packages = int(civic["ckan_packages"])
    audited_rows = int(civic["audited_rows"])
    rows_short = format_rows_short(audited_rows)
    active_strs = int(civic["active_strs"])
    published_studies = int(civic["published_studies"])
    audited_datasets = int(civic["audited_datasets"])
    refreshed_2025_2026 = int(civic.get("refreshed_2025_2026") or 386)
    str_downtown_pct = float(civic.get("str_downtown_pct") or 50.35)
    zombie_pre2020_pct = float(civic.get("zombie_pre2020_pct") or 46.96)
    zombie_pre2020_count = int(civic.get("zombie_pre2020_count") or 86781)
    lab_refreshed = str(civic.get("refreshed_date") or synced_date)
    refreshed_pct = min(100.0, 100.0 * refreshed_2025_2026 / max(1, ckan_packages))

    # Lens 01: 52-week bars + smooth trend sparkline (x=40..552 = 512px, y=156..238 = 82px)
    n_weeks = max(1, len(weekly_totals))
    plot_x = 40.0
    plot_w = 512.0
    plot_bottom = 238.0
    plot_h = 76.0
    slot = plot_w / n_weeks
    bar_w = max(4.2, slot - 2.4)
    peak_val = max(peak_week, 1)

    cadence_bars: list[str] = []
    trend_pts: list[tuple[float, float]] = []
    peak_px = plot_x
    peak_py = plot_bottom - plot_h
    for idx, val in enumerate(weekly_totals):
        bx = plot_x + idx * slot
        ratio = val / peak_val
        if val <= 0:
            bh = 2.5
            fill = t.kpd[0]
        else:
            scaled = ratio ** 0.52
            bh = max(5.0, scaled * plot_h)
            if val == peak_week:
                fill = t.accent_fill
                peak_px = bx + bar_w / 2.0
                peak_py = plot_bottom - bh
            elif ratio >= 0.45:
                fill = t.kpd[5]
            elif ratio >= 0.20:
                fill = t.kpd[4]
            elif ratio >= 0.06:
                fill = t.kpd[3]
            else:
                fill = t.kpd[2]
        by = plot_bottom - bh
        trend_pts.append((bx + bar_w / 2.0, by - 3.0))
        cadence_bars.append(
            f'      <rect x="{bx:.2f}" y="{by:.2f}" width="{bar_w:.2f}" height="{bh:.2f}" rx="1.5" fill="{fill}"/>'
        )
    spark_d = _smooth_svg_path(trend_pts)

    # Lens 01 Right: Core code mix (x=594..860 = 266px)
    bar_total_w = 266.0
    seg_x = 594.0
    lang_bars: list[str] = []
    lang_rows: list[str] = []
    reduced_lang_rows: list[str] = []
    palette = t.language_palette
    sum_shares = sum(float(item["share"]) for item in languages) or 100.0
    for idx, item in enumerate(languages[:5]):
        name = str(item["name"])
        share = float(item["share"])
        color = palette[idx % len(palette)]
        seg_w = bar_total_w * (share / sum_shares)
        lang_bars.append(
            f'        <rect x="{seg_x:.2f}" y="128" width="{seg_w:.2f}" height="10" fill="{color}"/>'
        )
        seg_x += seg_w
        ry = 160 + idx * 19
        mini_w = max(8.0, 96.0 * (share / 50.0))
        mini_w = min(96.0, mini_w)
        lang_rows.append(
            f'      <rect x="594" y="{ry - 7.5:.1f}" width="7.5" height="7.5" rx="1.5" fill="{color}"/>\n'
            f'      <text class="row-lbl" x="608" y="{ry}">{escape(name)}</text>\n'
            f'      <rect x="706" y="{ry - 5.5:.1f}" width="96" height="4" rx="2" fill="{t.surface}"/>\n'
            f'      <rect class="l1-bar-grow" x="706" y="{ry - 5.5:.1f}" width="{mini_w:.1f}" height="4" rx="2" fill="{color}" style="transform-origin: 706px {ry - 3.5:.1f}px"/>\n'
            f'      <text class="mono row-val" x="860" y="{ry}" text-anchor="end">{share:.1f}%</text>'
        )
        if idx < 4:
            ry_red = 178 + idx * 18
            reduced_lang_rows.append(
                f'      <rect x="40" y="{ry_red - 7:.1f}" width="7" height="7" rx="1.5" fill="{color}"/>\n'
                f'      <text class="row-lbl" x="53" y="{ry_red}">{escape(name)}</text>\n'
                f'      <text class="mono row-val" x="284" y="{ry_red}" text-anchor="end">{share:.1f}%</text>'
            )

    # Lens 02 Right: 4 animated civic gauges (x=426..860 = 434px)
    gauge_w = 434.0
    civic_gauges = [
        (
            "CKAN Catalog Refreshed 2025–2026",
            f"{refreshed_2025_2026} / {ckan_packages} ({refreshed_pct:.1f}%)",
            refreshed_pct / 100.0,
            t.teal,
        ),
        (
            "Downtown Top-3 Ward STR Concentration",
            f"{str_downtown_pct:.1f}% of {active_strs:,} STRs",
            min(1.0, str_downtown_pct / 100.0),
            t.accent_fill,
        ),
        (
            "Pre-2020 Active Building Permits",
            f"{zombie_pre2020_pct:.1f}% ({zombie_pre2020_count:,})",
            min(1.0, zombie_pre2020_pct / 100.0),
            t.amber,
        ),
        (
            "Audited Civic Corpus Coverage",
            f"{published_studies} studies · {audited_datasets} datasets",
            0.88,
            t.slate,
        ),
    ]
    gauge_elems: list[str] = []
    for idx, (label, val_str, pct, color) in enumerate(civic_gauges):
        gy = 114 + idx * 38
        fill_w = max(14.0, gauge_w * pct)
        gauge_elems.append(
            f'      <text class="row-lbl" x="426" y="{gy}">{escape(label)}</text>\n'
            f'      <text class="mono row-val" x="860" y="{gy}" text-anchor="end">{escape(val_str)}</text>\n'
            f'      <rect x="426" y="{gy + 8}" width="{gauge_w:.0f}" height="7" rx="3.5" fill="{t.surface}"/>\n'
            f'      <rect class="l2-bar-grow" x="426" y="{gy + 8}" width="{fill_w:.1f}" height="7" rx="3.5" fill="{color}" style="transform-origin: 426px {gy + 11.5:.1f}px"/>'
        )

    # Lens 03: 2x2 Audited Model & Production Proof cards (with editorial eyebrow at y=95)
    proof_cards = [
        (
            40,
            106,
            "CIBC · DATA SCIENTIST",
            "14M",
            "client records",
            "250+ variable SAS/SQL credit models & live Tableau BI",
            0.94,
            t.accent_fill,
        ),
        (
            460,
            106,
            "ACCENTURE · ML ENGINEER",
            "+60%",
            "detection recall",
            "10+ enterprise sources · ~$3K/mo AWS · +50% velocity",
            0.88,
            t.teal,
        ),
        (
            40,
            188,
            "FREIGHT FLOW · STATCAN WDS",
            "4.73%",
            "6-month MAPE",
            "9+ yrs (2017–2026) · +13.95% YoY 2026 YTD volume",
            0.82,
            t.amber,
        ),
        (
            460,
            188,
            "BETTING AGAINST BETA · RISK",
            "+8.51%/yr",
            "96-yr US alpha",
            "0.70 Sharpe (1930–2026) · +2.32% US / +19.98% CA live",
            0.91,
            t.accent_fill,
        ),
    ]
    proof_elems: list[str] = []
    for px, py, org, big_val, unit, desc, bar_pct, color in proof_cards:
        fill_w = 372.0 * bar_pct
        proof_elems.append(
            f'      <rect x="{px}" y="{py}" width="400" height="72" rx="4" fill="{t.canvas}" stroke="{t.rule}"/>\n'
            f'      <text class="mono card-org" x="{px + 14}" y="{py + 17}" fill="{color if color != t.accent_fill else t.accent_text}">{escape(org)}</text>\n'
            f'      <text x="{px + 14}" y="{py + 41}"><tspan class="serif card-kpi">{escape(big_val)}</tspan><tspan class="kpi-unit" dx="10">{escape(unit)}</tspan></text>\n'
            f'      <text class="card-desc" x="{px + 14}" y="{py + 56}">{escape(desc)}</text>\n'
            f'      <rect x="{px + 14}" y="{py + 63}" width="372" height="3.5" rx="1.75" fill="{t.surface}"/>\n'
            f'      <rect class="l3-bar-grow" x="{px + 14}" y="{py + 63}" width="{fill_w:.1f}" height="3.5" rx="1.75" fill="{color}" style="transform-origin: {px + 14}px {py + 64.75:.2f}px"/>'
        )

    lang_desc = ", ".join(f"{escape(str(item['name']))} {float(item['share']):.1f}%" for item in languages[:5])
    font_css = build_font_face_css(fonts)

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 290" width="900" height="290" role="img" aria-labelledby="tel-title tel-desc">
  <title id="tel-title">Kinetic Telemetry and Audited Model Proof Deck through {escape(synced_date)} UTC</title>
  <desc id="tel-desc">21-second 3-lens telemetry deck. Lens 1: {total_contributions:,} GitHub contributions across {active_days} active days, {active_streak}-day streak, peak {peak_week:,}/wk, core code mix {lang_desc}. Lens 2: Toronto Civic Atlas live CKAN ledger with {ckan_packages:,} packages, {audited_rows:,} audited rows ({rows_short}), {active_strs:,} active STRs, {published_studies} studies refreshed {escape(lab_refreshed)}. Lens 3: CIBC 14M client records SAS/SQL and Tableau BI, Accenture +60% detection recall, Freight Flow 4.73% 6-month MAPE, Betting Against Beta +8.51%/yr 96-year US alpha.</desc>
  <style>
    {font_css}
    svg {{ fill: {t.ink}; font-family: 'AtlasSans', -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    .serif {{ font-family: 'AtlasSerif', Georgia, 'Times New Roman', serif; }}
    .mono {{ font-family: 'AtlasMono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-variant-numeric: tabular-nums; }}
    .rail {{ font-size: 9.2px; letter-spacing: 1.05px; fill: {t.muted}; }}
    .rail-stat {{ font-size: 9px; letter-spacing: 0.65px; fill: {t.secondary}; }}
    .tab-lbl {{ font-size: 9px; font-weight: 700; letter-spacing: 0.85px; fill: {t.muted}; }}
    .stage {{ fill: {t.elevated}; stroke: {t.rule}; }}
    .p-head {{ font-size: 9.2px; font-weight: 700; letter-spacing: 0.85px; }}
    .p-meta {{ font-size: 8.3px; letter-spacing: 0.65px; fill: {t.muted}; }}
    .kpi {{ font-size: 30px; font-weight: 600; fill: {t.ink}; letter-spacing: -0.5px; }}
    .kpi-sm {{ font-size: 22px; font-weight: 600; fill: {t.ink}; letter-spacing: -0.3px; }}
    .kpi-unit {{ font-size: 11px; fill: {t.muted}; font-weight: 500; }}
    .row-lbl {{ font-size: 10.5px; fill: {t.secondary}; }}
    .row-val {{ font-size: 10.2px; font-weight: 700; fill: {t.ink}; }}
    .card-org {{ font-size: 8.8px; font-weight: 700; letter-spacing: 0.85px; }}
    .card-kpi {{ font-size: 22px; font-weight: 600; fill: {t.ink}; letter-spacing: -0.3px; }}
    .card-desc {{ font-size: 10px; fill: {t.secondary}; }}

    .pulse {{ animation: status-ping 2.8s ease-out infinite; transform-origin: 731px 19px; }}
    .sheen {{ animation: bar-sweep 7s ease-in-out infinite; }}

    /* Synchronized 21-second 3-lens deck (7s per lens, zero overlap) */
    .lens-1 {{ animation: show-l1 21s cubic-bezier(0.22, 1, 0.36, 1) infinite; }}
    .lens-2 {{ animation: show-l2 21s cubic-bezier(0.22, 1, 0.36, 1) infinite; }}
    .lens-3 {{ animation: show-l3 21s cubic-bezier(0.22, 1, 0.36, 1) infinite; }}

    .tab-1-txt {{ animation: tab-hi-1 21s linear infinite; }}
    .tab-2-txt {{ animation: tab-hi-2 21s linear infinite; }}
    .tab-3-txt {{ animation: tab-hi-3 21s linear infinite; }}

    .scrub-1 {{ transform-origin: 24px 66px; animation: scrub-l1 21s linear infinite; }}
    .scrub-2 {{ transform-origin: 312px 66px; animation: scrub-l2 21s linear infinite; }}
    .scrub-3 {{ transform-origin: 600px 66px; animation: scrub-l3 21s linear infinite; }}

    .l1-bars {{ transform-origin: 296px 238px; animation: rise-l1 21s cubic-bezier(0.22, 1, 0.36, 1) infinite; }}
    .l1-spark {{ stroke-dasharray: 640; animation: draw-spark 21s cubic-bezier(0.22, 1, 0.36, 1) infinite; }}
    .l1-bar-grow {{ animation: grow-l1 21s cubic-bezier(0.22, 1, 0.36, 1) infinite; }}
    .l2-bar-grow {{ animation: grow-l2 21s cubic-bezier(0.22, 1, 0.36, 1) infinite; }}
    .l3-bar-grow {{ animation: grow-l3 21s cubic-bezier(0.22, 1, 0.36, 1) infinite; }}

    .reduced-summary {{ display: none; }}

    @keyframes status-ping {{ 0% {{ opacity: 0.75; transform: scale(1); }} 75%, 100% {{ opacity: 0; transform: scale(2.8); }} }}
    @keyframes bar-sweep {{ 0%, 30% {{ transform: translateX(0); }} 85%, 100% {{ transform: translateX(320px); }} }}

    @keyframes show-l1 {{
      0%, 32.2% {{ opacity: 1; transform: translateY(0); }}
      33.8%, 98.4% {{ opacity: 0; transform: translateY(-3px); }}
      100% {{ opacity: 1; transform: translateY(0); }}
    }}
    @keyframes show-l2 {{
      0%, 32.4% {{ opacity: 0; transform: translateY(4px); }}
      34.2%, 65.6% {{ opacity: 1; transform: translateY(0); }}
      67.2%, 100% {{ opacity: 0; transform: translateY(-3px); }}
    }}
    @keyframes show-l3 {{
      0%, 65.8% {{ opacity: 0; transform: translateY(4px); }}
      67.6%, 98.4% {{ opacity: 1; transform: translateY(0); }}
      100% {{ opacity: 0; transform: translateY(-3px); }}
    }}

    @keyframes tab-hi-1 {{
      0%, 33.1% {{ fill: {t.accent_text}; }}
      33.2%, 100% {{ fill: {t.muted}; }}
    }}
    @keyframes tab-hi-2 {{
      0%, 33.1% {{ fill: {t.muted}; }}
      33.2%, 66.4% {{ fill: {t.teal}; }}
      66.5%, 100% {{ fill: {t.muted}; }}
    }}
    @keyframes tab-hi-3 {{
      0%, 66.4% {{ fill: {t.muted}; }}
      66.5%, 100% {{ fill: {t.accent_text}; }}
    }}

    @keyframes scrub-l1 {{
      0% {{ transform: scaleX(0); opacity: 1; }}
      33.0% {{ transform: scaleX(1); opacity: 1; }}
      33.2%, 100% {{ transform: scaleX(0); opacity: 0; }}
    }}
    @keyframes scrub-l2 {{
      0%, 33.2% {{ transform: scaleX(0); opacity: 0; }}
      33.3% {{ transform: scaleX(0); opacity: 1; }}
      66.3% {{ transform: scaleX(1); opacity: 1; }}
      66.5%, 100% {{ transform: scaleX(0); opacity: 0; }}
    }}
    @keyframes scrub-l3 {{
      0%, 66.5% {{ transform: scaleX(0); opacity: 0; }}
      66.6% {{ transform: scaleX(0); opacity: 1; }}
      99.6% {{ transform: scaleX(1); opacity: 1; }}
      100% {{ transform: scaleX(0); opacity: 0; }}
    }}

    @keyframes rise-l1 {{
      0% {{ transform: scaleY(0.08); }}
      6.5%, 33.0% {{ transform: scaleY(1); }}
      33.5%, 100% {{ transform: scaleY(0.08); }}
    }}
    @keyframes draw-spark {{
      0%, 1.5% {{ stroke-dashoffset: 640; }}
      10.5%, 33.0% {{ stroke-dashoffset: 0; }}
      33.5%, 100% {{ stroke-dashoffset: 640; }}
    }}
    @keyframes grow-l1 {{
      0%, 1.2% {{ transform: scaleX(0); }}
      7.5%, 33.0% {{ transform: scaleX(1); }}
      33.5%, 100% {{ transform: scaleX(0); }}
    }}
    @keyframes grow-l2 {{
      0%, 34.5% {{ transform: scaleX(0); }}
      41.0%, 66.3% {{ transform: scaleX(1); }}
      66.8%, 100% {{ transform: scaleX(0); }}
    }}
    @keyframes grow-l3 {{
      0%, 67.8% {{ transform: scaleX(0); }}
      74.0%, 99.6% {{ transform: scaleX(1); }}
      100% {{ transform: scaleX(0); }}
    }}

    @media (prefers-reduced-motion: reduce) {{
      .pulse, .sheen {{ animation: none; display: none; }}
      .lens-deck, .lens-tabs {{ display: none; }}
      .reduced-summary {{ display: block; }}
    }}
  </style>
  <defs>
    <clipPath id="lang-bar-clip">
      <rect x="594" y="128" width="266" height="10" rx="5"/>
    </clipPath>
    <linearGradient id="sheen-grad">
      <stop offset="0%" stop-color="{t.elevated}" stop-opacity="0"/>
      <stop offset="50%" stop-color="{t.ink if t.name == 'dark' else t.elevated}" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="{t.elevated}" stop-opacity="0"/>
    </linearGradient>
  </defs>

  <!-- Outer archival canvas frame -->
  <rect x="0.5" y="0.5" width="899" height="289" rx="10" fill="{t.canvas}" stroke="{t.rule}"/>
  <line x1="1" y1="38.5" x2="899" y2="38.5" stroke="{t.rule}"/>

  <!-- Persistent top telemetry rail -->
  <text class="mono rail" x="24" y="23"><tspan fill="{t.accent_text}" font-weight="700">PLATE 03</tspan>  &#xB7;  KINETIC TELEMETRY DECK</text>
  <text class="mono rail-stat" x="286" y="23">{total_contributions:,} CONTRIBUTIONS  &#xB7;  {active_days}D ACTIVE  &#xB7;  {active_streak}D STREAK</text>
  <rect x="718" y="9" width="162" height="20" rx="10" fill="{t.teal_soft}"/>
  <circle class="pulse" cx="731" cy="19" r="3.4" fill="{t.teal}"/>
  <circle cx="731" cy="19" r="3" fill="{t.teal}"/>
  <text class="mono" x="741" y="22.5" font-size="9.1" font-weight="700" fill="{t.teal}" letter-spacing="0.4">SYNCED {escape(synced_date)} UTC</text>

  <!-- Synchronized 3-lens tabs & progress scrubber (hidden in reduced-motion print summary) -->
  <g class="lens-tabs">
    <text class="mono tab-lbl tab-1-txt" x="24" y="57">01  &#xB7;  52-WEEK CADENCE &amp; CODE</text>
    <rect x="24" y="64" width="274" height="2.5" rx="1.25" fill="{t.rule}"/>
    <rect class="scrub-1" x="24" y="64" width="274" height="2.5" rx="1.25" fill="{t.accent_fill}"/>

    <text class="mono tab-lbl tab-2-txt" x="312" y="57">02  &#xB7;  TORONTO CIVIC ATLAS</text>
    <rect x="312" y="64" width="274" height="2.5" rx="1.25" fill="{t.rule}"/>
    <rect class="scrub-2" x="312" y="64" width="274" height="2.5" rx="1.25" fill="{t.teal}"/>

    <text class="mono tab-lbl tab-3-txt" x="600" y="57">03  &#xB7;  AUDITED MODEL PROOF</text>
    <rect x="600" y="64" width="276" height="2.5" rx="1.25" fill="{t.rule}"/>
    <rect class="scrub-3" x="600" y="64" width="276" height="2.5" rx="1.25" fill="{t.accent_fill}"/>
  </g>

  <!-- Elevated kinetic stage card -->
  <rect class="stage" x="20" y="76" width="860" height="198" rx="6"/>

  <!-- Animated 3-lens deck -->
  <g class="lens-deck">
    <!-- LENS 01: 52-Week Engineering Cadence & Core Code Mix (0s-7s) -->
    <g class="lens-1">
      <text class="mono p-head" x="40" y="98" fill="{t.accent_text}">SHIPPING CADENCE  &#xB7;  GITHUB GRAPHQL</text>
      <text class="mono p-meta" x="552" y="98" text-anchor="end">PEAK {peak_week:,}/WK  &#xB7;  {public_repos} PUBLIC REPOS</text>
      <text x="40" y="131"><tspan class="serif kpi">{total_contributions:,}</tspan><tspan class="kpi-unit" dx="11">contributions across {active_days} active coding days</tspan></text>
      <line x1="40" y1="162" x2="552" y2="162" stroke="{t.rule}" stroke-dasharray="2 4"/>
      <line x1="40" y1="200" x2="552" y2="200" stroke="{t.rule}" stroke-dasharray="2 4"/>
      <g class="l1-bars">
{chr(10).join(cadence_bars)}
      </g>
      <path class="l1-spark" d="{spark_d}" fill="none" stroke="{t.accent_fill}" stroke-width="1.6" stroke-linecap="round" opacity="0.85"/>
      <circle cx="{peak_px:.1f}" cy="{peak_py - 5:.1f}" r="2.6" fill="{t.accent_fill}"/>
      <line x1="40" y1="238.5" x2="552" y2="238.5" stroke="{t.rule_strong}"/>
      <text class="mono p-meta" x="40" y="256">{escape(first_month)}</text>
      <text class="mono p-meta" x="296" y="256" text-anchor="middle">ROLLING 52-WEEK WINDOW</text>
      <text class="mono p-meta" x="552" y="256" text-anchor="end">{escape(last_month)}</text>

      <line x1="574" y1="92" x2="574" y2="258" stroke="{t.rule}"/>

      <text class="mono p-head" x="594" y="98" fill="{t.accent_text}">CORE CODE MIX</text>
      <text class="mono p-meta" x="594" y="114">OWNED + FLAGSHIP  &#xB7;  EXCL. IPYNB/HTML</text>
      <g clip-path="url(#lang-bar-clip)">
        <rect x="594" y="128" width="266" height="10" fill="{t.surface}"/>
{chr(10).join(lang_bars)}
        <rect class="sheen" x="540" y="128" width="52" height="10" fill="url(#sheen-grad)"/>
      </g>
{chr(10).join(lang_rows)}
      <text class="mono p-meta" x="594" y="256">INCL. CKAN-MCP, FREIGHT-FLOW, BAB</text>
    </g>

    <!-- LENS 02: Toronto Civic Atlas Live CKAN Open-Data Ledger (7s-14s) -->
    <g class="lens-2">
      <text class="mono p-head" x="40" y="98" fill="{t.teal}">TORONTO CIVIC ATLAS  &#xB7;  LIVE CKAN LEDGER</text>
      <text x="40" y="135"><tspan class="serif kpi">{escape(rows_short)}</tspan><tspan class="kpi-unit" dx="14">audited civic rows</tspan></text>
      <text class="mono p-meta" x="40" y="153">TOTHEDATA-OPEN-DATA-LAB  &#xB7;  REFRESHED {escape(lab_refreshed)}</text>

      <rect x="40" y="170" width="166" height="68" rx="4" fill="{t.canvas}" stroke="{t.rule}"/>
      <text class="serif kpi-sm" x="54" y="201">{ckan_packages:,}</text>
      <text class="mono p-meta" x="54" y="218">CKAN PACKAGES</text>
      <text class="mono p-meta" x="54" y="230" fill="{t.teal}">LIVE PORTAL SYNC</text>

      <rect x="218" y="170" width="166" height="68" rx="4" fill="{t.canvas}" stroke="{t.rule}"/>
      <text class="serif kpi-sm" x="232" y="201">{active_strs:,}</text>
      <text class="mono p-meta" x="232" y="218">ACTIVE STRs</text>
      <text class="mono p-meta" x="232" y="230" fill="{t.accent_text}">CITY REGISTRY</text>

      <text class="mono p-meta" x="40" y="256">SOURCE: CITY OF TORONTO OPEN DATA (OGL-TORONTO)</text>

      <line x1="404" y1="92" x2="404" y2="258" stroke="{t.rule}"/>

{chr(10).join(gauge_elems)}
    </g>

    <!-- LENS 03: Audited Model & Production Proof (14s-21s) -->
    <g class="lens-3">
      <text class="mono p-head" x="40" y="96" fill="{t.accent_text}">AUDITED PRODUCTION &amp; MODEL PROOF  &#xB7;  VERIFIED OUTCOMES</text>
      <text class="mono p-meta" x="860" y="96" text-anchor="end">TOTHEDATA.ORG / RESUME</text>
{chr(10).join(proof_elems)}
    </g>
  </g>

  <!-- Static non-overlapping 3-column print summary shown ONLY when prefers-reduced-motion: reduce -->
  <g class="reduced-summary">
    <text class="mono p-head" x="40" y="61" fill="{t.muted}">REDUCED-MOTION PRINT EDITION  &#xB7;  ALL 3 TELEMETRY LENSES</text>

    <!-- Col 1: Cadence & Code -->
    <text class="mono p-head" x="40" y="98" fill="{t.accent_text}">01  &#xB7;  CADENCE &amp; CODE</text>
    <text x="40" y="129"><tspan class="serif kpi-sm">{total_contributions:,}</tspan><tspan class="kpi-unit" dx="9">contributions</tspan></text>
    <text class="mono p-meta" x="40" y="146">{active_days}D ACTIVE  &#xB7;  PEAK {peak_week:,}/WK</text>
    <line x1="40" y1="158" x2="284" y2="158" stroke="{t.rule}"/>
{chr(10).join(reduced_lang_rows)}
    <text class="mono p-meta" x="40" y="256">PUBLIC + FLAGSHIP (EXCL. IPYNB/HTML)</text>

    <line x1="304" y1="92" x2="304" y2="258" stroke="{t.rule}"/>

    <!-- Col 2: Toronto Civic Atlas -->
    <text class="mono p-head" x="324" y="98" fill="{t.teal}">02  &#xB7;  TORONTO CIVIC ATLAS</text>
    <text x="324" y="129"><tspan class="serif kpi-sm">{escape(rows_short)}</tspan><tspan class="kpi-unit" dx="11">audited rows</tspan></text>
    <text class="mono p-meta" x="324" y="146">REFRESHED {escape(lab_refreshed)} · LIVE CKAN</text>
    <line x1="324" y1="158" x2="574" y2="158" stroke="{t.rule}"/>
    <text class="row-lbl" x="324" y="178">CKAN Packages</text>
    <text class="mono row-val" x="574" y="178" text-anchor="end">{ckan_packages:,}</text>
    <text class="row-lbl" x="324" y="198">Active STRs (Live)</text>
    <text class="mono row-val" x="574" y="198" text-anchor="end">{active_strs:,}</text>
    <text class="row-lbl" x="324" y="218">Published Studies</text>
    <text class="mono row-val" x="574" y="218" text-anchor="end">{published_studies} ({audited_datasets} datasets)</text>
    <text class="row-lbl" x="324" y="238">Pre-2020 Permits</text>
    <text class="mono row-val" x="574" y="238" text-anchor="end">{zombie_pre2020_pct:.1f}% ({zombie_pre2020_count:,})</text>
    <text class="mono p-meta" x="324" y="256">TOTHEDATA.ORG/ATLAS</text>

    <line x1="594" y1="92" x2="594" y2="258" stroke="{t.rule}"/>

    <!-- Col 3: Audited Model Proof -->
    <text class="mono p-head" x="614" y="98" fill="{t.accent_text}">03  &#xB7;  AUDITED PROOF</text>
    <text class="row-lbl" x="614" y="124"><tspan class="mono row-val" fill="{t.accent_text}">CIBC</tspan><tspan dx="7">&#xB7; 14M records, SAS/SQL &amp; Tableau</tspan></text>
    <text class="row-lbl" x="614" y="149"><tspan class="mono row-val" fill="{t.teal}">ACCENTURE</tspan><tspan dx="7">&#xB7; +60% detection recall</tspan></text>
    <text class="mono p-meta" x="614" y="164">10+ SOURCES &#xB7; ~$3K/MO AWS &#xB7; +50% VELOCITY</text>
    <line x1="614" y1="176" x2="860" y2="176" stroke="{t.rule}"/>
    <text class="row-lbl" x="614" y="198"><tspan class="mono row-val" fill="{t.amber}">FREIGHT FLOW</tspan><tspan dx="7">&#xB7; 4.73% 6-mo MAPE</tspan></text>
    <text class="mono p-meta" x="614" y="213">9+ YRS STATCAN WDS &#xB7; +13.95% YOY YTD</text>
    <text class="row-lbl" x="614" y="236"><tspan class="mono row-val" fill="{t.accent_text}">BAB RISK</tspan><tspan dx="7">&#xB7; +8.51%/yr 96-yr alpha</tspan></text>
    <text class="mono p-meta" x="614" y="251">0.70 SHARPE &#xB7; +2.32% US / +19.98% CA</text>
  </g>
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
    geometry_path: Path = ROOT / "data" / "toronto_atlas_geometry.json",
    fonts_path: Path = ROOT / "data" / "embedded_fonts.json",
) -> dict[str, Any]:
    cache = load_cache(cache_path)
    warnings: list[str] = []
    if fetch:
        cache, warnings = refresh_cache(cache, username=username, strict=strict)
        if write_cache:
            save_cache(cache_path, cache)
    elif not cache or not cache.get("github") or not cache.get("civic_atlas"):
        raise RuntimeError(f"Offline mode requires a populated cache at {cache_path}")

    atlas_geo = load_static_json(geometry_path)
    fonts = load_static_json(fonts_path) if fonts_path.exists() else {}

    assets_dir.mkdir(parents=True, exist_ok=True)
    for theme_name, theme in THEMES.items():
        header_svg = render_header_svg(cache, theme, atlas_geo=atlas_geo, fonts=fonts)
        receipt_svg = render_receipt_svg(cache, theme, fonts=fonts)
        telemetry_svg = render_telemetry_svg(cache, theme, fonts=fonts)
        (assets_dir / f"header-{theme_name}.svg").write_text(header_svg, encoding="utf-8")
        (assets_dir / f"receipt-{theme_name}.svg").write_text(receipt_svg, encoding="utf-8")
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
    parser.add_argument("--geometry", type=Path, default=ROOT / "data" / "toronto_atlas_geometry.json")
    parser.add_argument("--fonts", type=Path, default=ROOT / "data" / "embedded_fonts.json")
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
            geometry_path=args.geometry,
            fonts_path=args.fonts,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    for warning in result["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
