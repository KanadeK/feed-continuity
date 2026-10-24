import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from feed_continuity import FeedError, Limits, compare, read_feed


def xml(items):
    return (
        '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">'
        "<channel><title>Synthetic podcast</title>" + "".join(items) + "</channel></rss>"
    )


def item(guid="episode-one", url="https://old.example/one.mp3", season=None, number=None):
    result = "<item><title>Synthetic title</title>"
    if guid is not None:
        result += f'<guid isPermaLink="false">{escape(guid)}</guid>'
    result += f'<enclosure url={quoteattr(url)} length="1" type="audio/mpeg"/>'
    if season is not None:
        result += f"<itunes:season>{season}</itunes:season>"
    if number is not None:
        result += f"<itunes:episode>{number}</itunes:episode>"
    return result + "</item>"


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.counter = 0

    def feed(self, body, **kwargs):
        self.counter += 1
        path = self.root / f"{self.counter}.xml"
        path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
        return read_feed(path, **kwargs)

    def compare(self, before, after, **kwargs):
        return compare(self.feed(xml(before)), self.feed(xml(after)), **kwargs)

    def test_identical_passes(self):
        report = self.compare([item()], [item()])
        self.assertTrue(report["passed"])
        self.assertEqual(report["retained_unambiguous_identities"], 1)

    def test_host_migration_with_stable_guid_passes(self):
        report = self.compare([item()], [item(url="https://new.example/one.mp3")])
        self.assertTrue(report["passed"])
        self.assertEqual(report["findings"][0]["code"], "enclosure-url-changed")

    def test_new_episode_allowed(self):
        report = self.compare([item()], [item("two", "https://new.example/two.mp3"), item()])
        self.assertTrue(report["passed"])
        self.assertEqual(report["new_identities"], 1)

    def test_removed_episode_blocks(self):
        report = self.compare([item()], [])
        self.assertFalse(report["passed"])
        self.assertEqual(report["findings"][0]["code"], "episode-missing")

    def test_changed_guid_same_enclosure_witness(self):
        report = self.compare([item()], [item("new-guid")])
        self.assertEqual(report["findings"][0]["code"], "identity-changed")
        self.assertEqual(report["findings"][0]["after_item"], 1)

    def test_changed_guid_and_media_does_not_guess_match(self):
        report = self.compare([item()], [item("new-guid", "https://new.example/new.mp3")])
        self.assertEqual(report["findings"][0]["code"], "episode-missing")

    def test_guid_is_case_sensitive(self):
        report = self.compare([item("EPISODE")], [item("episode")])
        self.assertFalse(report["passed"])

    def test_duplicate_guid_not_overwritten(self):
        report = self.compare([item()], [item(), item(url="https://new.example/two.mp3")])
        self.assertFalse(report["passed"])
        self.assertEqual(report["retained_unambiguous_identities"], 0)
        self.assertIn("duplicate-identity", [f["code"] for f in report["findings"]])

    def test_duplicate_baseline_guid_also_blocks(self):
        report = self.compare([item(), item(url="https://old.example/other.mp3")], [item()])
        self.assertFalse(report["passed"])
        self.assertEqual(report["findings"][0]["side"], "before")

    def test_duplicate_enclosure_is_explicit(self):
        report = self.compare([item()], [item(), item("second")])
        self.assertIn("duplicate-enclosure", [f["code"] for f in report["findings"]])

    def test_missing_guid_uses_exact_enclosure(self):
        report = self.compare([item(None)], [item(None)])
        self.assertTrue(report["passed"])
        self.assertEqual(report["fallback_identities"]["before"], 1)
        changed = self.compare([item(None)], [item(None, "https://new.example/x.mp3")])
        self.assertFalse(changed["passed"])

    def test_explicit_guid_equal_to_fallback_identity(self):
        report = self.compare([item(None)], [item("https://old.example/one.mp3")])
        self.assertTrue(report["passed"])
        self.assertEqual(report["findings"][0]["code"], "identity-source-changed")

    def test_numbering_changes_or_removal_fail(self):
        for replacement in [item(season=2, number=1), item(season=1), item(number=2)]:
            with self.subTest(replacement=replacement):
                self.assertFalse(self.compare([item(season=1, number=1)], [replacement])["passed"])

    def test_new_numbering_is_information(self):
        report = self.compare([item()], [item(season=1, number=1)])
        self.assertTrue(report["passed"])
        self.assertEqual(report["information"], 2)

    def test_xml_entities_and_unicode_guids(self):
        report = self.compare([item("节目&α")], [item("节目&α")])
        self.assertTrue(report["passed"])

    def test_default_report_has_no_content(self):
        report = self.compare(
            [item("private-guid", "https://example.test/private?token=secret")], []
        )
        encoded = json.dumps(report)
        for private in ["private-guid", "secret", "example.test", "Synthetic title"]:
            self.assertNotIn(private, encoded)

    def test_dtd_entity_rejected_in_utf8_and_utf16(self):
        payload = '<!DOCTYPE rss [<!ENTITY x "secret">]>' + xml([item()])
        for encoding in ("utf-8", "utf-16"):
            with self.subTest(encoding=encoding), self.assertRaises(FeedError):
                self.feed(payload.encode(encoding))

    def test_external_dtd_rejected(self):
        with self.assertRaises(FeedError):
            self.feed('<!DOCTYPE rss SYSTEM "file:///must-not-read">' + xml([item()]))

    def test_unknown_xml_encoding_is_controlled_error(self):
        with self.assertRaises(FeedError):
            self.feed('<?xml version="1.0" encoding="UNKNOWN-CODEC"?>' + xml([item()]))

    def test_missing_or_multiple_enclosure_rejected(self):
        for altered in [
            "<item><guid>one</guid></item>",
            item().replace("</item>", '<enclosure url="https://example.test/two"/></item>'),
        ]:
            with self.subTest(altered=altered), self.assertRaises(FeedError):
                self.feed(xml([altered]))

    def test_depth_and_element_budgets(self):
        with self.assertRaises(FeedError):
            self.feed(xml([item()]), limits=Limits(depth=2))
        with self.assertRaises(FeedError):
            self.feed(xml([item()]), limits=Limits(elements=3))

    def test_byte_and_item_budgets(self):
        with self.assertRaises(FeedError):
            self.feed(xml([item()]), limits=Limits(bytes=10))
        with self.assertRaises(FeedError):
            self.feed(xml([item(), item("two")]), limits=Limits(items=1))

    def test_wrong_format_or_multiple_channels(self):
        for body in [
            "<feed/>",
            '<rss version="0.91"><channel/></rss>',
            '<rss version="2.0"><channel/><channel/></rss>',
            "<rss>",
        ]:
            with self.subTest(body=body), self.assertRaises(FeedError):
                self.feed(body)

    def test_duplicate_fields_and_nested_guid_rejected(self):
        for altered in [
            item().replace("</guid>", "</guid><guid>two</guid>"),
            item().replace("episode-one</guid>", "<b>x</b></guid>"),
            item().replace(
                "</item>", "<itunes:season>1</itunes:season><itunes:season>2</itunes:season></item>"
            ),
        ]:
            with self.subTest(altered=altered), self.assertRaises(FeedError):
                self.feed(xml([altered]))

    def test_bad_guid_or_numbers(self):
        for altered in [item(""), item(" edge "), item(number="NaN"), item(season="-1")]:
            with self.subTest(altered=altered), self.assertRaises(FeedError):
                self.feed(xml([altered]))

    def test_bad_enclosure_urls(self):
        for url in [
            "",
            "/relative.mp3",
            "file:///private",
            "https://user:pass@example.test/x",
            "https://example.test:bad/x",
            "https://example.test/a b",
        ]:
            with self.subTest(url=url), self.assertRaises(FeedError):
                self.feed(xml([item(url=url)]))

    def test_findings_cap_cannot_turn_failure_into_pass(self):
        report = self.compare(
            [item("one"), item("two", "https://old.example/two.mp3")], [], max_findings=1
        )
        self.assertEqual(report["errors"], 2)
        self.assertTrue(report["findings_truncated"])
        self.assertFalse(report["passed"])

    def test_empty_baseline_and_invalid_limits(self):
        with self.assertRaises(FeedError):
            self.compare([], [item()])
        with self.assertRaises(FeedError):
            self.compare([item()], [item()], max_findings=0)
        with self.assertRaises(FeedError):
            self.feed(xml([item()]), limits=Limits(depth=0))

    def test_fingerprint_identifies_exact_input_bytes(self):
        before = self.feed(xml([item()]))
        after = self.feed(xml([item()]) + "\n")
        self.assertNotEqual(before.sha256, after.sha256)
        self.assertTrue(compare(before, after)["passed"])

    def test_cli_real_files_pass_fail_invalid(self):
        script = Path(__file__).resolve().parents[1] / "feed_continuity.py"
        old, new = self.root / "old.xml", self.root / "new.xml"
        old.write_text(xml([item()]), encoding="utf-8")
        new.write_text(xml([item(url="https://new.example/one.mp3")]), encoding="utf-8")
        command = [sys.executable, "-I", "-S", str(script), str(old), str(new), "--json"]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["passed"])
        new.write_text(xml([]), encoding="utf-8")
        self.assertEqual(subprocess.run(command, capture_output=True, check=False).returncode, 1)
        new.write_text("<rss>PRIVATE", encoding="utf-8")
        invalid = subprocess.run(command, capture_output=True, text=True, check=False)
        self.assertEqual(invalid.returncode, 2)
        self.assertNotIn("PRIVATE", invalid.stderr)


if __name__ == "__main__":
    unittest.main()
