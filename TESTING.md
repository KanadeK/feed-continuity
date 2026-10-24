# Release verification

For v0.1.0, Windows with Python 3.13.16 ran 30 unittest cases successfully with
no skips. Ruff 0.17.2 lint and formatting checks passed. The wheel and source
distribution built using build 1.6.1 and setuptools 84.2.1.

Tests cover retained identity with new hosting URLs, missing episodes, new
episodes, GUID drift with unchanged media as a witness, changes to both identity
and media without speculative matching, duplicate GUID/enclosure ambiguity,
fallback identity, season/episode changes, Unicode and XML escaping, numbering,
input fingerprints and content-limited reports. Invalid structure, unknown XML
encoding, UTF-8 and UTF-16 DTD/entity declarations, external DTDs, malformed URLs,
and byte/element/depth/item budgets are tested. CLI tests use real files and
assert exit 0 for a permitted migration, 1 for a continuity violation and 2 for
invalid input. The displayed findings cap cannot suppress the failure status.

The built wheel was installed into a fresh disposable virtual environment with
`--no-index --no-deps`, from outside the source checkout. The installed command
ran the documented success and broken examples and a malformed input. Input bytes
were checked unchanged. Uninstall removed the installed launcher, and the
disposable environment was cleaned.

CI runs on Linux, macOS and Windows with Python 3.11 and 3.13; consult the public
Actions run for its actual result. Test data is original synthetic RSS, not private
or claimed production data. No real hosting-provider migration, network redirect,
audio comparison, subscriber-state test or large-feed benchmark has been performed.
