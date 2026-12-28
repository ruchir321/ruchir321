"""Unit tests for scripts/generate_profile.py."""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from xml.etree import ElementTree

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import generate_profile as gp  # noqa: E402


SAMPLE_GRAPHQL_USER = {
    "contributionsCollection": {
        "contributionCalendar": {
            "totalContributions": 5257,
            "weeks": [
                {
                    "contributionDays": [
                        {"date": "2025-12-28", "contributionCount": 2},
                        {"date": "2025-12-29", "contributionCount": 0},
                    ]
                },
                {
                    "contributionDays": [
                        {"date": "2026-12-25", "contributionCount": 14},
                        {"date": "2026-12-26", "contributionCount": 31},
                        {"date": "2026-12-27", "contributionCount": 9},
                    ]
                },
            ],
        }
    },
    "repositories": {
        "totalCount": 23,
        "nodes": [
            {
                "name": "tothedata-open-data-lab",
                "url": "https://github.com/ruchir321/tothedata-open-data-lab",
                "isFork": False,
                "isArchived": False,
                "pushedAt": "2026-12-27T21:44:26Z",
                "defaultBranchRef": {
                    "target": {
                        "committedDate": "2026-12-27T21:44:26Z",
                        "message": "chore(data): refresh Toronto CKAN lab data (557 packages, 8454 active STRs)\n\nBody",
                        "messageHeadline": "chore(data): refresh Toronto CKAN lab data (557 packages, 8454 active…",
                        "oid": "abcdef1234567",
                    }
                },
                "languages": {
                    "edges": [
                        {"size": 120000, "node": {"name": "Python"}},
                        {"size": 40000, "node": {"name": "HTML"}},
                    ]
                },
            },
            {
                "name": "ckan-mcp-server",
                "url": "https://github.com/ruchir321/ckan-mcp-server",
                "isFork": True,
                "isArchived": False,
                "pushedAt": "2026-12-27T18:00:00Z",
                "defaultBranchRef": {
                    "target": {
                        "committedDate": "2026-12-27T18:00:00Z",
                        "message": "Merge pull request #7 from ruchir321/feat/pr6-local-hybrid",
                        "messageHeadline": "Merge pull request #7 from ruchir321/feat/pr6-local-hybrid",
                        "oid": "1234567abcdef",
                    }
                },
                "languages": {
                    "edges": [
                        {"size": 95000, "node": {"name": "Python"}},
                    ]
                },
            },
            {
                "name": "random-unlisted-fork",
                "url": "https://github.com/ruchir321/random-unlisted-fork",
                "isFork": True,
                "isArchived": False,
                "pushedAt": "2026-01-01T00:00:00Z",
                "defaultBranchRef": None,
                "languages": {
                    "edges": [
                        {"size": 9999999, "node": {"name": "Rust"}},
                    ]
                },
            },
            {
                "name": "ruchir321.github.io",
                "url": "https://github.com/ruchir321/ruchir321.github.io",
                "isFork": False,
                "isArchived": False,
                "pushedAt": "2026-12-26T20:00:00Z",
                "defaultBranchRef": {
                    "target": {
                        "committedDate": "2026-12-26T20:00:00Z",
                        "message": "feat: Spatial Civic Atlas polish",
                        "messageHeadline": "feat: Spatial Civic Atlas polish",
                        "oid": "9876543abcdef",
                    }
                },
                "languages": {
                    "edges": [
                        {"size": 100000, "node": {"name": "Astro"}},
                        {"size": 60000, "node": {"name": "TypeScript"}},
                        {"size": 500000, "node": {"name": "Jupyter Notebook"}},
                    ]
                },
            },
        ],
    },
}

SAMPLE_TORONTO_LAB = {
    "meta": {
        "refreshedAt": "2026-12-27T21:44:26Z",
        "liveCatalogPackages": 557,
        "auditedCatalogRows": 11747206,
        "auditedDatasetCount": 20,
        "sources": {"strRegistry": {"totalActiveRows": 8454}},
    },
    "kpis": {
        "liveCatalogPackages": 557,
        "refreshed20252026Count": 386,
        "auditedRows": 11747206,
        "strActiveTotal": 8454,
        "strDowntownCitySharePct": 50.35,
        "zombiePre2020SharePct": 46.96,
        "zombiePre2020Count": 86781,
    },
    "catalog": {"summary": {"liveCkanDatasets": 557}},
    "ep01_311": {"title": "311 Ward Map"},
    "issue01_ttc": {"title": "TTC Heartbeat"},
    "ep03_str": {"title": "Vertical Condo Hotels"},
    "ep04_permits": {"title": "Zombie Permits"},
    "cold_storage_ttl": {"ttl_days": 30},
}

SAMPLE_RSS_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item>
    <title>Deleting 46% of an AI-Written Codebase</title>
    <link>https://tothedata.org/writing/deleting-46-percent-ai-codebase/</link>
    <pubDate>Thu, 24 Dec 2026 00:00:00 GMT</pubDate>
    <category>Writing</category>
  </item>
  <item>
    <title>Toronto Transit Delay Audit | Issue 01 &#x2014; Notes</title>
    <link>https://tothedata.org/projects/civic-heartbeat-ttc/</link>
    <pubDate>Sat, 12 Dec 2026 00:00:00 GMT</pubDate>
    <category>Project</category>
  </item>
</channel></rss>
"""


class TestGenerateProfile(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.atlas_geo = gp.load_static_json(REPO_ROOT / "data" / "toronto_atlas_geometry.json")
        cls.fonts = gp.load_static_json(REPO_ROOT / "data" / "embedded_fonts.json")

    def test_summarize_github_includes_flagship_forks_and_excludes_noise(self) -> None:
        summary = gp.summarize_github_graphql(SAMPLE_GRAPHQL_USER)
        self.assertEqual(summary["total_contributions"], 5257)
        self.assertEqual(summary["active_days"], 4)
        self.assertEqual(summary["active_streak"], 3)
        self.assertEqual(summary["peak_week"], 54)
        self.assertEqual(summary["public_repos"], 23)

        langs = {entry["name"]: entry["share"] for entry in summary["languages"]}
        self.assertIn("Python", langs)
        self.assertIn("Astro", langs)
        self.assertIn("TypeScript", langs)
        self.assertNotIn("Rust", langs)
        self.assertNotIn("Jupyter Notebook", langs)
        self.assertNotIn("HTML", langs)
        self.assertGreater(langs["Python"], 50.0)

        commit_repos = [c["repo"] for c in summary["recent_commits"]]
        self.assertEqual(commit_repos[0], "tothedata-open-data-lab")
        self.assertIn("ckan-mcp-server", commit_repos)
        ckan_commit = next(c for c in summary["recent_commits"] if c["repo"] == "ckan-mcp-server")
        self.assertTrue(ckan_commit["title"].startswith("Merged PR #7:"))

    def test_format_rows_short_floors_lower_bound(self) -> None:
        self.assertEqual(gp.format_rows_short(11_747_206), "11.7M+")
        self.assertEqual(gp.format_rows_short(11_750_001), "11.7M+")
        self.assertEqual(gp.format_rows_short(11_799_999), "11.7M+")
        self.assertEqual(gp.format_rows_short(11_800_000), "11.8M+")

    def test_parse_toronto_atlas(self) -> None:
        parsed = gp.parse_toronto_atlas(SAMPLE_TORONTO_LAB)
        self.assertEqual(parsed["ckan_packages"], 557)
        self.assertEqual(parsed["audited_rows"], 11747206)
        self.assertEqual(parsed["audited_datasets"], 20)
        self.assertEqual(parsed["active_strs"], 8454)
        self.assertEqual(parsed["published_studies"], 5)
        self.assertEqual(parsed["refreshed_2025_2026"], 386)
        self.assertEqual(parsed["refreshed_date"], "2026-12-27")

    def test_parse_rss_feed_sanitizes_pipes_and_em_dashes(self) -> None:
        items = gp.parse_rss_feed(SAMPLE_RSS_XML)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["date"], "2026-12-24")
        self.assertEqual(items[0]["kind"], "Writing")
        self.assertNotIn("|", items[1]["title"])
        self.assertNotIn("\u2014", items[1]["title"])

    def test_svgs_comply_with_sanitizer_fonts_geometry_and_size_budget(self) -> None:
        cache = {
            "github": gp.summarize_github_graphql(SAMPLE_GRAPHQL_USER),
            "civic_atlas": gp.parse_toronto_atlas(SAMPLE_TORONTO_LAB),
            "rss_items": gp.parse_rss_feed(SAMPLE_RSS_XML),
        }
        self.assertEqual(len(self.atlas_geo["wards"]), 25)

        for theme_name, theme in gp.THEMES.items():
            hdr = gp.render_header_svg(cache, theme, atlas_geo=self.atlas_geo, fonts=self.fonts)
            tel = gp.render_telemetry_svg(cache, theme, fonts=self.fonts)
            gp.assert_github_svg_safe(hdr)
            gp.assert_github_svg_safe(tel)

            # Size budget (< 220 KB per SVG including embedded base64 WOFF2 fonts)
            self.assertLess(len(hdr.encode("utf-8")), 220_000)
            self.assertLess(len(tel.encode("utf-8")), 220_000)

            # Embedded WOFF2 brand fonts + real isometric geometry + SMIL packets + reduced-motion guard
            self.assertIn("data:font/woff2;base64,", hdr)
            self.assertIn("data:font/woff2;base64,", tel)
            self.assertEqual(hdr.count('class="ward-prism'), 25)
            self.assertIn("<animateMotion", hdr)
            self.assertIn(".smil-motion { display: none; }", hdr)
            self.assertIn("CN TOWER", hdr)

            # Kinetic 3-lens deck + static reduced-motion summary
            self.assertIn('class="lens-1"', tel)
            self.assertIn('class="lens-2"', tel)
            self.assertIn('class="lens-3"', tel)
            self.assertIn('class="reduced-summary"', tel)

            # Locked tokens and factual accuracy
            self.assertIn(theme.canvas, hdr)
            self.assertIn(theme.accent_text, hdr)
            self.assertIn(theme.canvas, tel)
            self.assertIn("557", tel)
            self.assertIn("8,454", tel)
            self.assertIn("11.7M+", tel)
            self.assertIn("5,257", tel)
            self.assertIn("Python", tel)
            self.assertIn("+60% detection recall", hdr)
            self.assertIn("detection recall", tel)
            self.assertNotIn("+60% accuracy", hdr.lower())
            self.assertNotIn("+60% accuracy", tel.lower())
            self.assertNotIn("commits", hdr.lower())
            self.assertNotIn("commits", tel.lower())
            self.assertIn("52W CONTRIBS", hdr)
            self.assertIn("CONTRIBUTIONS", tel)
            self.assertNotIn("\u2014", hdr)
            self.assertNotIn("\u2014", tel)
            self.assertNotIn("ruchir321.github.io", hdr)
            self.assertNotIn("ruchir321.github.io", tel)
            # Plate 02: The Public Audit Receipt strict engineering & mentor checks
            rec = gp.render_receipt_svg(cache, theme, fonts=self.fonts)
            gp.assert_github_svg_safe(rec)
            self.assertLess(len(rec.encode("utf-8")), 95_000)
            root_rec = ElementTree.fromstring(rec)
            dom_nodes = sum(1 for _ in root_rec.iter())
            self.assertLess(dom_nodes, 260)

            # Enforce >= 8.5px minimum font size floor across every text/tspan element
            font_sizes = [float(m) for m in re.findall(r'font-size="([0-9.]+)"', rec)]
            self.assertTrue(font_sizes)
            self.assertGreaterEqual(min(font_sizes), 8.5)

            self.assertIn("data:font/woff2;base64,", rec)
            self.assertIn("PLATE 02", rec)
            self.assertIn("DATA SCIENCE", rec)
            self.assertIn("UNVERIFIED CLAIMS", rec)
            self.assertIn("557", rec)
            self.assertIn("11.7M+", rec)
            self.assertIn("8,454", rec)
            self.assertIn("static-fallback", rec)
            self.assertNotIn("commits", rec.lower())
            self.assertNotIn("+60% accuracy", rec.lower())
            self.assertNotIn("\u2014", rec)
            self.assertNotIn("@tothedata", rec.lower())
            self.assertIn("PLATE 03", tel)

            self.assertEqual(theme_name, theme.name)

    def test_soft_fallback_and_readme_injection(self) -> None:
        cache = {
            "github": gp.summarize_github_graphql(SAMPLE_GRAPHQL_USER),
            "civic_atlas": gp.parse_toronto_atlas(SAMPLE_TORONTO_LAB),
            "rss_items": gp.parse_rss_feed(SAMPLE_RSS_XML),
        }
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache_path = root / "telemetry_cache.json"
            assets_dir = root / "assets"
            readme_path = root / "README.md"
            cache_path.write_text(json.dumps(cache), encoding="utf-8")
            readme_path.write_text(
                f"Header\n\n{gp.FEED_START_MARKER}\nstale\n{gp.FEED_END_MARKER}\n\nFooter\n",
                encoding="utf-8",
            )

            with (
                mock.patch.object(gp, "fetch_github_telemetry", side_effect=OSError("offline")),
                mock.patch.object(gp, "fetch_toronto_atlas", side_effect=OSError("offline")),
                mock.patch.object(gp, "fetch_rss_feed", side_effect=OSError("offline")),
            ):
                result = gp.generate_all(
                    fetch=True,
                    strict=False,
                    username="ruchir321",
                    cache_path=cache_path,
                    assets_dir=assets_dir,
                    readme_path=readme_path,
                    write_cache=True,
                )

            self.assertEqual(len(result["warnings"]), 3)
            self.assertTrue(result["readme_changed"])
            for filename in (
                "header-light.svg",
                "header-dark.svg",
                "receipt-light.svg",
                "receipt-dark.svg",
                "telemetry-light.svg",
                "telemetry-dark.svg",
            ):
                self.assertTrue((assets_dir / filename).exists())

            readme_text = readme_path.read_text(encoding="utf-8")
            self.assertIn("Deleting 46% of an AI-Written Codebase", readme_text)
            self.assertIn("(557 packages, 8454 active STRs)", readme_text)
            self.assertNotIn("stale", readme_text)

            # Second offline run must be byte-for-byte deterministic and report no README diff.
            result_2 = gp.generate_all(
                fetch=False,
                strict=False,
                username="ruchir321",
                cache_path=cache_path,
                assets_dir=assets_dir,
                readme_path=readme_path,
                write_cache=False,
            )
            self.assertFalse(result_2["readme_changed"])


if __name__ == "__main__":
    unittest.main()
