#!/usr/bin/env python3
"""Check the proposed Rayman catalog patterns against saved official metadata.

This checks the exact-name and single-star cases used by the proposal. It does
not run RecompLauncher's selector or catalog publisher.
"""
import argparse
from fnmatch import fnmatchcase
import json
from pathlib import Path


REPO = "MysteriousAeon/rayman3-hd-recompiled"
TRANSLATION = "rayman3hd-turkish-1.0.1.zip"
LEGACY = "Rayman3HDRecompiled-1.4.0-portable.zip"
FUTURE = "Rayman3HDRecompiled-1.4.1-windows-x64-portable.zip"
FUTURE_PATTERN = "Rayman3HDRecompiled-*-windows-x64-portable.zip"


def matches(pattern, names):
    return [name for name in names if fnmatchcase(name.casefold(), pattern.casefold())]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("release", type=Path)
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_bytes())
    release = json.loads(args.release.read_bytes())
    [entry] = [item for item in catalog["apps"] if item.get("repo", "").casefold() == REPO.casefold()]
    assets = {asset["name"]: asset for asset in release["assets"]}
    assert entry["id"] == "rayman3-hd-recompiled" and entry["tag"] == release["tag_name"] == "v1.4.0"
    assert entry["systems"] == ["windows"] and catalog["boot_all"] is True
    assert entry["boot"]["kind"] == "not-a-game" and entry["boot"]["files"]["how"] == "none"
    assert entry["files"]["windows"]["name"] == TRANSLATION
    assert entry["files"]["windows"]["sha256"] == assets[TRANSLATION]["digest"].removeprefix("sha256:")
    assert assets[TRANSLATION]["content_type"] == assets[LEGACY]["content_type"]

    names = list(assets)
    unrelated = ["Rayman3HDRecompiled-1.4.1-linux-x64-portable.zip",
                 "Rayman3HDRecompiled-1.4.1-windows-arm64-portable.zip",
                 "Rayman3HDRecompiled-1.4.1-windows-x64-portable.zip.sha256"]
    for ordered in (names, names[::-1]):
        current = entry["assets"]["windows"]
        assert matches(current, ordered) == [TRANSLATION]
        assert matches(current, [*ordered, FUTURE]) == [TRANSLATION]
        assert matches(LEGACY, ordered) == [LEGACY]
        assert not matches(FUTURE_PATTERN, [*ordered, *unrelated])
        assert matches(FUTURE_PATTERN, [*ordered, *unrelated, FUTURE]) == [FUTURE]
    print("G6P162B_CATALOG PASS live misselection, legacy correction, future correction and negative controls")


if __name__ == "__main__":
    main()
