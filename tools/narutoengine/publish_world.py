#!/usr/bin/env python3
"""Verify local assets and publish a content-addressed, metadata-only manifest."""
import argparse
import hashlib
import json
from pathlib import Path
from world_tool import read_world, write_json

def resolve_asset(root, relative):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("asset root must be a directory")
    # Reject redirected paths, including symlinks/junctions resolving outside root.
    candidate = (root / relative).resolve(strict=True)
    candidate.relative_to(root)
    if not candidate.is_file():
        raise ValueError("asset is not a regular file")
    return candidate

def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def canonical_hash(obj):
    payload = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()

def publish(world_path, asset_root, output, allow_draft=False):
    world = read_world(world_path)
    missing = [p["id"] for p in world["points"] if p["position"] is None]
    draft = bool(missing or not world["assets"] or not world["zones"] or
                 any(p["evidence"].startswith("operator draft:") for p in world["points"]))
    if draft and not allow_draft:
        raise ValueError("unverified landmarks, zones or assets: publication blocked")
    verified = []
    for asset in world["assets"]:
        p = resolve_asset(asset_root, asset["path"])
        actual = digest(p)
        if actual != asset["sha256"]:
            raise ValueError("asset digest mismatch: " + asset["id"])
        verified.append({"id":asset["id"],"path":asset["path"],"sha256":actual,
                         "bytes":p.stat().st_size})
    package = {"schema":1,"draft":draft,"world":world,"verified_assets":verified}
    package["content_sha256"] = canonical_hash(package)
    write_json(output,package)
    return package

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world",type=Path)
    parser.add_argument("asset_root",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--allow-draft",action="store_true")
    args = parser.parse_args()
    package = publish(args.world,args.asset_root,args.output,args.allow_draft)
    print(package["content_sha256"],"draft" if package["draft"] else "metadata validated")

if __name__ == "__main__":
    main()
