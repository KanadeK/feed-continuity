"""Compare local podcast RSS snapshots before a hosting migration."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

__version__ = "0.1.0"
ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"


class FeedError(ValueError):
    """An unsupported, ambiguous, or over-budget feed structure."""


@dataclass(frozen=True)
class Limits:
    bytes: int = 16 * 1024 * 1024
    items: int = 50_000
    elements: int = 250_000
    depth: int = 64


@dataclass(frozen=True)
class Episode:
    index: int
    identity: str
    identity_source: str
    enclosure: str
    season: int | None
    number: int | None


@dataclass(frozen=True)
class Feed:
    episodes: tuple[Episode, ...]
    sha256: str


class _Tree(ET.TreeBuilder):
    def __init__(self, limits: Limits):
        super().__init__()
        self.limits = limits
        self.depth = 0
        self.elements = 0

    def doctype(self, name, pubid, system):
        raise FeedError("DTD and entity declarations are unsupported")

    def start(self, tag, attrs):
        self.depth += 1
        self.elements += 1
        if self.depth > self.limits.depth or self.elements > self.limits.elements:
            raise FeedError("XML depth or element budget exceeded")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _one(item: ET.Element, tag: str, index: int) -> ET.Element | None:
    values = item.findall(tag)
    if len(values) > 1:
        raise FeedError(f"item {index}: duplicate identity or numbering field")
    return values[0] if values else None


def _number(item: ET.Element, tag: str, index: int) -> int | None:
    element = _one(item, tag, index)
    if element is None:
        return None
    text = (element.text or "").strip()
    if len(element) or not re.fullmatch(r"[0-9]{1,9}", text):
        raise FeedError(f"item {index}: numbering must be a nonnegative integer")
    return int(text)


def read_feed(path: Path, limits: Limits | None = None) -> Feed:
    limits = limits or Limits()
    if min(vars(limits).values()) < 1:
        raise FeedError("all limits must be positive")
    if not path.is_file():
        raise FeedError("feed must be a regular file")
    with path.open("rb") as stream:
        raw = stream.read(limits.bytes + 1)
    if len(raw) > limits.bytes:
        raise FeedError("XML byte budget exceeded")
    try:
        root = ET.fromstring(raw, parser=ET.XMLParser(target=_Tree(limits)))
    except (ET.ParseError, LookupError) as exc:
        raise FeedError("malformed XML") from exc
    if root.tag != "rss" or root.get("version") != "2.0":
        raise FeedError("only unnamespaced RSS 2.0 is supported")
    channels = root.findall("channel")
    if len(channels) != 1:
        raise FeedError("RSS must have exactly one channel")
    items = channels[0].findall("item")
    if len(items) > limits.items:
        raise FeedError("episode count budget exceeded")
    episodes = []
    for index, item in enumerate(items, 1):
        enclosure = _one(item, "enclosure", index)
        if enclosure is None:
            raise FeedError(f"item {index}: one HTTP(S) enclosure is required")
        url = enclosure.get("url", "")
        try:
            parts = urlsplit(url)
            valid = (
                parts.scheme in {"http", "https"}
                and bool(parts.hostname)
                and parts.username is None
                and parts.password is None
                and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
            )
            _ = parts.port
        except ValueError:
            valid = False
        if not valid:
            raise FeedError(f"item {index}: invalid HTTP(S) enclosure URL")
        guid = _one(item, "guid", index)
        if guid is None:
            identity, source = url, "enclosure"
        else:
            identity, source = guid.text or "", "guid"
            if (
                len(guid)
                or not identity
                or identity != identity.strip()
                or any(ord(c) < 32 or ord(c) == 127 for c in identity)
            ):
                raise FeedError(
                    f"item {index}: GUID must be nonempty plain text without edge whitespace"
                )
        episodes.append(
            Episode(
                index,
                identity,
                source,
                url,
                _number(item, ITUNES + "season", index),
                _number(item, ITUNES + "episode", index),
            )
        )
    return Feed(tuple(episodes), hashlib.sha256(raw).hexdigest())


def compare(before: Feed, after: Feed, *, max_findings: int = 1_000) -> dict:
    """Require old identities and numbering to survive; new episodes are allowed."""
    if not before.episodes:
        raise FeedError("baseline must contain at least one episode")
    if max_findings < 1:
        raise FeedError("max_findings must be positive")
    findings: list[dict] = []
    errors = 0
    infos = 0
    retained = 0

    def emit(code: str, severity: str = "error", **details):
        nonlocal errors, infos
        errors += severity == "error"
        infos += severity == "info"
        if len(findings) < max_findings:
            findings.append({"code": code, "severity": severity, **details})

    maps: list[dict[str, list[Episode]]] = []
    media: list[dict[str, list[Episode]]] = []
    for side, feed in (("before", before), ("after", after)):
        identities: dict[str, list[Episode]] = defaultdict(list)
        enclosures: dict[str, list[Episode]] = defaultdict(list)
        for episode in feed.episodes:
            identities[episode.identity].append(episode)
            enclosures[episode.enclosure].append(episode)
        for values in identities.values():
            if len(values) > 1:
                emit("duplicate-identity", side=side, items=[e.index for e in values])
        for values in enclosures.values():
            if len(values) > 1:
                emit("duplicate-enclosure", side=side, items=[e.index for e in values])
        maps.append(identities)
        media.append(enclosures)
    old, new = maps
    for identity, episodes in old.items():
        if len(episodes) != 1:
            continue
        episode = episodes[0]
        matches = new.get(identity, [])
        if len(matches) > 1:
            continue  # Already an explicit ambiguity error; never pick one arbitrarily.
        if not matches:
            same_media = media[1].get(episode.enclosure, [])
            if len(same_media) == 1 and len(media[0][episode.enclosure]) == 1:
                emit("identity-changed", before_item=episode.index, after_item=same_media[0].index)
            else:
                emit("episode-missing", before_item=episode.index)
            continue
        replacement = matches[0]
        retained += 1
        positions = {"before_item": episode.index, "after_item": replacement.index}
        if episode.identity_source != replacement.identity_source:
            emit("identity-source-changed", "info", **positions)
        if episode.enclosure != replacement.enclosure:
            emit("enclosure-url-changed", "info", **positions)
        for field in ("season", "number"):
            original = getattr(episode, field)
            current = getattr(replacement, field)
            if original == current:
                continue
            if original is not None:
                emit("numbering-changed", field=field, **positions)
            else:
                emit("numbering-added", "info", field=field, **positions)
    return {
        "schema_version": 1,
        "tool_version": __version__,
        "before_sha256": before.sha256,
        "after_sha256": after.sha256,
        "before_episodes": len(before.episodes),
        "after_episodes": len(after.episodes),
        "retained_unambiguous_identities": retained,
        "new_identities": sum(len(e) for identity, e in new.items() if identity not in old),
        "fallback_identities": {
            "before": sum(e.identity_source == "enclosure" for e in before.episodes),
            "after": sum(e.identity_source == "enclosure" for e in after.episodes),
        },
        "errors": errors,
        "information": infos,
        "findings_truncated": errors + infos > len(findings),
        "findings": findings,
        "passed": errors == 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = compare(read_feed(args.before), read_feed(args.after))
    except (OSError, ValueError) as exc:
        # Never repeat XML payload, identifiers, media URLs or local paths in diagnostics.
        message = str(exc) if isinstance(exc, FeedError) else "cannot read feed file"
        print(json.dumps({"error": message}, ensure_ascii=True), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=True))
    else:
        print(
            f"retained={report['retained_unambiguous_identities']}; new={report['new_identities']}; errors={report['errors']}; information={report['information']}"
        )
        for finding in report["findings"]:
            print(json.dumps(finding, ensure_ascii=True))
    return int(not report["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
