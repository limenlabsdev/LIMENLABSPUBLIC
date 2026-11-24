"""Rhino-N readiness of a definition's plug-in libraries, from published Yak builds.

Pure functions over :class:`~ghxdeps.yak.YakClient` results. Statuses describe
what a package *publishes*; they never claim that it works in Rhino N.

Resolution order (first hit wins, never guessed):

1. ``guid:<library Id>`` search  -> ``match = "id"`` (several packages -> ``ambiguous``)
2. exact package name: library name, then assembly simple name -> ``match = "name"``
3. otherwise ``not_found`` (meaning: not found on this Yak server)

Bundled libraries make no request. A library with the null Id skips step 1 (the
search would match an unrelated package) but still gets step 2 by name.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib import resources

from .manifest import Library
from .yak import YakClient, YakLookupError

NULL_ID = "00000000-0000-0000-0000-000000000000"
NOTE = ("Published builds, not tested compatibility. A package may load in Rhino {n} without an "
        "rh{n} build, and an rh{n} build may still fail.")
_RH = re.compile(r"^rh(\d+)_(\d+)$")


@lru_cache(maxsize=1)
def _bundled_raw() -> tuple:
    text = resources.files("ghxdeps").joinpath("bundled.json").read_text(encoding="utf-8")
    return tuple(json.loads(text)["libraries"])


def load_bundled() -> list[dict]:
    return [dict(e) for e in _bundled_raw()]


def assembly_name(lib: Library) -> str:
    return lib.assembly_full_name.split(",", 1)[0].strip()


def is_bundled(lib: Library) -> bool:
    keys = {lib.name.lower(), assembly_name(lib).lower()} - {""}
    lid = lib.id.lower()
    for e in _bundled_raw():
        if keys & {n.lower() for n in e["names"]} or lid in {i.lower() for i in e.get("ids", [])}:
            return True
    return False


def _version_key(v: str):
    parts = re.split(r"[.\-+]", v)
    return tuple((0, int(p), "") if p.isdigit() else (-1, 0, p) for p in parts)


def _major(tag: str) -> int | None:
    m = _RH.match(tag)
    return int(m.group(1)) if m else None


def _build_for(v: dict, target: int) -> dict | None:
    dists = [d for d in v["distributions"] if _major(d["rhino_version"]) == target]
    if not dists:
        return None
    return {"version": v["version"], "rhino_versions": sorted({d["rhino_version"] for d in dists}),
            "platforms": sorted({d["platform"] for d in dists}), "prerelease": bool(v.get("prerelease"))}


def classify(versions: list[dict], target: int = 9, prerelease: bool = False):
    """(status, target_build | None, latest_stable | None) for one package's versions."""
    ordered = sorted(versions, key=lambda v: _version_key(v["version"]), reverse=True)
    stable = [v for v in ordered if not v.get("prerelease")]
    latest_stable = stable[0]["version"] if stable else None
    for v in (ordered if prerelease else stable):
        build = _build_for(v, target)
        if build:
            return f"rh{target}_build", build, latest_stable
    if not prerelease and any(_build_for(v, target) for v in ordered if v.get("prerelease")):
        return f"rh{target}_prerelease_only", None, latest_stable
    newest = (stable or ordered)[0]
    tags = {d["rhino_version"] for d in newest["distributions"]}
    if tags and all(t == "any" for t in tags):
        return "any_only", None, latest_stable
    return "older_only", None, latest_stable


def result_record(lib: Library, **kw) -> dict:
    r = {"id": lib.id, "name": lib.name, "assembly": assembly_name(lib), "status": None, "match": None,
         "packages": [], "target_build": None, "latest_stable": None, "package_url": None, "error": None}
    r.update(kw)
    return r


def resolve(lib: Library, client: YakClient, target: int = 9, prerelease: bool = False,
            platform: str | None = None) -> dict:
    """Readiness record for one library. Never raises for lookup problems."""
    if is_bundled(lib):
        return result_record(lib, status="bundled")
    try:
        match, packages, versions = None, [], None
        if lib.id and lib.id.lower() != NULL_ID:
            try:
                packages = client.search_guid(lib.id)
            except ValueError:
                packages = []  # not a GUID: skip the Id step
            if len(packages) > 1:
                return result_record(lib, status="ambiguous", match="id", packages=packages)
            if packages:
                match = "id"
                versions = client.versions(packages[0])
                if versions is None:
                    raise YakLookupError(f"package '{packages[0]}' is listed by /search but has no versions")
        if match is None:
            for candidate in dict.fromkeys(n for n in (lib.name, assembly_name(lib)) if n):
                versions = client.versions(candidate)
                if versions:
                    match = "name"
                    packages = [versions[0].get("name") or candidate]
                    break
        if match is None:
            return result_record(lib, status="not_found")
        status, build, latest = classify(versions, target, prerelease)
    except YakLookupError as exc:
        return result_record(lib, status="lookup_failed", error=str(exc))
    if build is not None and platform:
        build["platform_covered"] = platform in build["platforms"] or "any" in build["platforms"]
    return result_record(lib, status=status, match=match, packages=packages, target_build=build,
                   latest_stable=latest, package_url=client.package_url(packages[0]))
