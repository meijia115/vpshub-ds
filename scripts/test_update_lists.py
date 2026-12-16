#!/usr/bin/env python3
"""Offline unit tests for update_lists.py (run directly or via unittest)."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_lists as lists  # noqa: E402


class TrackerTests(unittest.TestCase):
    def test_normalize_and_reject(self):
        good = [
            "udp://tracker.opentrackr.org:1337/announce",
            "https://example.com/announce?passkey=abc",
            "wss://example.com:443/ws",
        ]
        for uri in good:
            self.assertEqual(lists.normalize_tracker("  " + uri + "  "), uri)
        bad = [
            "ftp://example.com/announce",
            "udp:///announce",
            "udp://example.com:99999/announce",
            "udp://example.com/announce,http://evil.example/announce",
            "udp://example.com/announce\nbt-tracker=http://evil.example",
            "udp://user:pass@example.com:1337/announce",
            "udp://example.com:notaport/announce",
            "",
        ]
        for uri in bad:
            with self.assertRaises(ValueError, msg=uri):
                lists.normalize_tracker(uri)

    def test_merge_dedupes_sorts_and_rejects_bad_lines(self):
        a = "udp://b.example:1337/announce\n\nudp://a.example:1337/announce\n"
        b = "https://a.example/announce\nudp://a.example:1337/announce\n"
        merged = lists.merge_trackers([a, b])
        self.assertEqual(
            merged,
            [
                "https://a.example/announce",
                "udp://a.example:1337/announce",
                "udp://b.example:1337/announce",
            ],
        )
        with self.assertRaises(ValueError):
            lists.merge_trackers(["udp://a.example:1337/announce\nnot a tracker"])


class CDNTests(unittest.TestCase):
    def test_normalize_and_reject_unsafe(self):
        self.assertEqual(
            lists.normalize_cdn(" CloudFlare ", "104.16.1.0/13"),
            ("cloudflare", "104.16.0.0/13"),
        )
        self.assertEqual(
            lists.normalize_cdn("fastly", "2606:4700::/32"),
            ("fastly", "2606:4700::/32"),
        )
        bad = [
            ("cloudflare", "10.0.0.0/8"),
            ("cloudflare", "100.64.0.0/10"),
            ("fastly", "127.0.0.0/8"),
            ("fastly", "192.168.1.0/24"),
            ("cloudflare", "169.254.0.0/16"),
            ("cloudflare", "224.0.0.0/4"),
            ("cloudflare", "2001:db8::/32"),
            ("cloudflare", "fc00::/7"),
            ("cloudflare", "0.0.0.0/0"),
            ("cloudflare", "8.0.0.0/6"),
            ("cloudflare", "192.88.99.0/24"),
            ("cloudflare", "fec0::/10"),
            ("akamai", "104.16.0.0/13"),
            ("cloudflare", "not-a-cidr"),
        ]
        for provider, cidr in bad:
            with self.assertRaises(ValueError, msg=(provider, cidr)):
                lists.normalize_cdn(provider, cidr)

    def test_merge_requires_both_and_is_deterministic(self):
        entries = [
            ("fastly", "151.101.0.0/16"),
            ("cloudflare", "2606:4700::/32"),
            ("cloudflare", "104.16.1.0/13"),
            ("cloudflare", "104.16.0.0/13"),
            ("fastly", "151.101.0.0/16"),
        ]
        merged = lists.merge_cdn(entries)
        self.assertEqual(
            merged,
            [
                ("cloudflare", "104.16.0.0/13"),
                ("cloudflare", "2606:4700::/32"),
                ("fastly", "151.101.0.0/16"),
            ],
        )
        with self.assertRaises(ValueError):
            lists.merge_cdn([("cloudflare", "104.16.0.0/13")])


class RenderTests(unittest.TestCase):
    def test_render_contains_machine_block(self):
        trackers = ["udp://a.example:1337/announce", "https://b.example/announce"]
        text = lists.render_trackers(trackers, "2026-12-17 00:00 UTC")
        self.assertIn("```vpshub-trackers\n", text)
        self.assertIn("udp://a.example:1337/announce\nhttps://b.example/announce\n```", text)
        self.assertIn("> 条目数：2", text)

        cdn = [
            ("cloudflare", "104.16.0.0/13"),
            ("fastly", "151.101.0.0/16"),
        ]
        doc = lists.render_cdn(cdn, "2026-12-17 00:00 UTC")
        self.assertIn("```vpshub-cdn-cidrs\n", doc)
        self.assertIn("cloudflare 104.16.0.0/13\nfastly 151.101.0.0/16\n```", doc)
        self.assertIn("Cloudflare 1 条，Fastly 1 条", doc)
        self.assertIn("Akamai", doc)

    def test_write_if_changed_ignores_timestamp_only_change(self):
        work_dir = Path(__file__).resolve().parent.parent / ".work" / f"test-lists-{os.getpid()}"
        work_dir.mkdir(parents=True, exist_ok=True)
        path = work_dir / lists.TRACKER_FILE
        try:
            first = lists.render_trackers(["udp://a.example:1337/announce"], "2026-12-17 00:00 UTC")
            second = lists.render_trackers(["udp://a.example:1337/announce"], "2026-12-18 00:00 UTC")
            self.assertTrue(lists.write_if_changed(path, first))
            self.assertFalse(lists.write_if_changed(path, second))
            self.assertEqual(path.read_text(encoding="utf-8"), first)
            changed = lists.render_trackers(["udp://b.example:1337/announce"], "2026-12-18 00:00 UTC")
            self.assertTrue(lists.write_if_changed(path, changed))
            self.assertIn("udp://b.example:1337/announce", path.read_text(encoding="utf-8"))
            self.assertNotIn("\ufeff", path.read_text(encoding="utf-8"))
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
