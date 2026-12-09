#!/usr/bin/env python3
"""Extract only PLAYER coordinates from existing roam-net diagnostic logs.

Do not publish full logs: roam-net also logs profile tokens. No raw lines,
tokens, guest pointers or absolute paths are exported by this tool.
"""
import argparse
import hashlib
import math
from pathlib import Path
import re
from world_tool import read_world, write_json, validate, vector

FLOAT = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
PLAYER = re.compile(r"\[roam-net-trace\] obj=[0-9a-fA-F]{8} root=[0-9a-fA-F]{8} "
                    r"mat=[0-9a-fA-F]{8} pos=(" + FLOAT + r"),(" + FLOAT +
                    r"),(" + FLOAT + r") .*? PLAYER\s*$")

def extract(log):
    samples = []
    with Path(log).open(encoding="utf-8",errors="replace") as f:
        for i,line in enumerate(f,1):
            m = PLAYER.search(line)
            if not m:
                continue
            pos = [float(x) for x in m.groups()]
            if vector(pos,3):
                samples.append({"line":i,"position":pos})
    return samples

def mark(world, log, landmark, line_number, output):
    world = read_world(world)
    point = next((p for p in world["points"] if p["id"] == landmark), None)
    if point is None or point["kind"] not in ("landmark","portal","npc"):
        raise ValueError("choose a known landmark, portal or NPC")
    record = next((s for s in extract(log) if s["line"] == line_number),None)
    if not record:
        raise ValueError("no valid PLAYER sample at this line")
    h=hashlib.sha256()
    with Path(log).open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    point["position"] = record["position"]
    # The trace verifies a player position, not the identity of a building.
    point["evidence"] = ("operator draft: player stood at the proposed landmark; "
                         f"local trace sha256={h.hexdigest()} line={line_number}; "
                         "verify landmark visually and confirm world key")
    validate(world)
    write_json(output,world)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    s=sub.add_parser("extract")
    s.add_argument("log",type=Path); s.add_argument("output",type=Path)
    m=sub.add_parser("mark")
    for name in ("world","log"): m.add_argument(name,type=Path)
    m.add_argument("landmark"); m.add_argument("line",type=int)
    m.add_argument("output",type=Path)
    a=parser.parse_args()
    if a.cmd=="extract":
        write_json(a.output,{"schema":1,"samples":extract(a.log)})
    else:
        if a.output.resolve()==a.world.resolve():
            raise ValueError("write a new draft rather than replacing source manifest")
        mark(a.world,a.log,a.landmark,a.line,a.output)

if __name__=="__main__":
    main()
