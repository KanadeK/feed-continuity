# feed-continuity

Check that a podcast hosting migration retains old episode identities and
season/episode numbering. Compare two local RSS snapshots before switching
hosts. Python 3.11+, offline, no runtime dependencies or credentials.

Moving audio to a new hostname can be fine. Replacing an episode's GUID can
make subscribers see it as a new episode. This tool treats those changes
differently and fails on missing old episodes or ambiguous identities.

## Install and run

```sh
git clone https://github.com/KanadeK/feed-continuity.git
cd feed-continuity
python -m venv .venv
# Linux/macOS:
.venv/bin/python -m pip install .
.venv/bin/feed-continuity examples/before.xml examples/after.xml --json
# Windows PowerShell:
.venv/Scripts/python.exe -m pip install .
.venv/Scripts/feed-continuity.exe examples/before.xml examples/after.xml --json
```

The checked-in examples are **synthetic** and work without any network connection.
The successful comparison reports one retained identity, zero errors and an
informational `enclosure-url-changed`. To try a rejected migration:

```sh
python feed_continuity.py examples/before.xml examples/broken.xml --json
```

Expect `identity-changed`, error count 1, and exit status **1**. No installation
is needed when running the source module directly.

For your migration, save the complete old and new RSS feeds locally using your
provider's export/download facilities, then run:

```sh
feed-continuity old-feed.xml proposed-feed.xml --json
```

Use complete snapshots with comparable history. A new provider's intentionally
truncated feed fails the old-episode retention contract. Inspect and resolve
findings with the provider before changing the feed URL. New episodes and item
reordering are allowed.

## What the gate checks

| Finding | Result |
|---|---|
| Old episode identity absent | Error: `episode-missing` |
| Same exact enclosure URL, different identity | Error: `identity-changed` witness |
| Duplicate identity or enclosure in either feed | Error: ambiguity is never silently overwritten |
| Existing iTunes season/episode number removed or changed | Error: `numbering-changed` |
| Stable identity with a changed media URL | Information: allowed |
| Newly supplied numbering or identity-source change with the same value | Information: allowed |

An explicit GUID is an opaque, case-sensitive string. If no GUID exists, the
exact enclosure URL is the fallback identity. An empty GUID is malformed input,
not a fallback. Duplicate enclosures require review even when GUIDs differ.
Numbering compares integer values, so `01` and `1` are equivalent.

Exit **0** means this continuity contract passed; **1** means violations;
**2** means unreadable, malformed, unsupported or over-budget input. Default
JSON schema version is `1`; input SHA-256 fingerprints identify the exact snapshots.
Findings reference 1-based item positions, not titles, GUIDs, descriptions or media
URLs. Do not treat this as anonymization: counts and fingerprints still disclose
information about the inputs. No files are modified and no reports are written
unless you redirect standard output.

## Scope and limits

Version 0.1.0 supports unnamespaced RSS 2.0 with exactly one channel and one
absolute HTTP(S) enclosure per item. iTunes numbering uses the standard
`http://www.itunes.com/dtds/podcast-1.0.dtd` namespace. It is a migration gate,
not a full RSS, Apple Podcasts or audio validator. It does not inspect artwork,
descriptions, publication dates, audio bytes, media availability, redirects,
feed ownership, subscriber state, or network responses. A stable GUID does not
prove unchanged audio. When both identity and media URL change, the tool reports
a missing old identity; it does not guess equivalence from a title.

No DTD or declared entities are accepted, including UTF-16 XML variants.
Limits per input: 16 MiB raw XML, 50,000 items, 250,000 elements, depth 64.
At most 1,000 findings are displayed; total error counts still control failure.
The baseline must contain at least one episode. Use a trusted interpreter and
stable, authorized local files. Original feeds may contain private URLs; do not
commit them to a public repository.

Uninstall with `.venv/bin/python -m pip uninstall feed-continuity` (Windows:
`.venv/Scripts/python.exe -m pip uninstall feed-continuity`). Remove `.venv`
and your locally saved feed snapshots when no longer needed. No service is installed.

## Evidence and development

[Apple's hosting-migration guidance](https://podcasters.apple.com/support/3965-how-to-change-hosting-providers)
asks creators to compare old/new feeds and keep episode GUIDs stable.
[RSS 2.0](https://www.rssboard.org/rss-specification) defines the underlying format.
For broad feed generation and platform validation, consider
[podcast-feed-maker](https://github.com/atelier-socle/podcast-feed-maker), which
also offers diff/audit features. This project's focus is the narrow, standalone
offline migration gate and minimal-content diagnostics.

Run `python -m unittest discover -s tests -v`; see [TESTING.md](TESTING.md),
[CONTRIBUTING.md](CONTRIBUTING.md), and [third-party notes](THIRD_PARTY.md). MIT licensed.

## 中文说明

在更换播客托管商前，离线比较旧、新 RSS：检查旧节目集是否保留、GUID 是否稳定、
原有季／集编号是否变化。稳定 GUID 下的音频 URL 变更只作提示；缺失、身份漂移及重复
身份会失败。报告仅显示集序号和问题代码，不输出标题或媒体 URL。支持 RSS 2.0，
不验证音频、网络跳转或完整平台规则。退出码 0／1／2 分别表示通过／违规／输入错误。
