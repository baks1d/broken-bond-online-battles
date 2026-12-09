#!/usr/bin/env python3
"""Local-only Konoha map authoring, validation, and asset discovery."""
import argparse
import collections
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import tempfile

DEFAULT = Path(__file__).parent / "worlds" / "konoha.json"
IDENT = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
WORLD_KEY = re.compile(r"[0-9a-f]{8}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
READ = re.compile(r"^(\d+) thread=\d+ NtReadFile(?:Scatter)? handle=[0-9a-fA-F]+ file=(.*?) offset=(\d+) length=(\d+) event=[0-9a-fA-F]+ apc=[0-9a-fA-F]+ status=([0-9a-fA-F]+) io_status=([0-9a-fA-F]+) bytes=(\d+)$")

def require(ok, message):
    if not ok:
        raise ValueError(message)

def vector(v, n):
    return isinstance(v, list) and len(v) == n and all(
        type(x) in (float, int) and math.isfinite(x) and abs(x) <= 1e7 for x in v)

def safe_path(v):
    if not isinstance(v, str) or not v or len(v) > 1024 or "\\" in v or ":" in v:
        return False
    return not v.startswith("/") and all(x not in ("", ".", "..") for x in v.split("/"))

def validate(w):
    require(isinstance(w, dict) and w.get("schema") == 1, "unsupported schema")
    require(isinstance(w.get("id"), str) and IDENT.fullmatch(w["id"]), "bad world ID")
    for key in ("guest_request", "network_world"):
        require(isinstance(w.get(key), str) and WORLD_KEY.fullmatch(w[key]), "bad " + key)
    require(isinstance(w.get("coordinate_system"), str) and w["coordinate_system"], "missing coordinate system")
    require(type(w.get("sector_size")) in (int, float) and 1 <= w["sector_size"] <= 4096, "bad sector size")
    require(type(w.get("max_players_target")) is int and 1 <= w["max_players_target"] <= 256, "bad player target")
    ids = set()
    for group in ("points", "zones", "assets"):
        require(isinstance(w.get(group), list) and len(w[group]) <= 100000, "bad " + group)
        for obj in w[group]:
            require(isinstance(obj, dict), "bad entry")
            ident = obj.get("id")
            require(isinstance(ident, str) and IDENT.fullmatch(ident) and ident not in ids, "invalid or duplicate ID")
            ids.add(ident)
            if group == "points":
                require(obj.get("kind") in ("spawn", "landmark", "portal", "npc"), "bad point kind")
                require(obj.get("position") is None or vector(obj["position"], 3), "bad point position")
                require(isinstance(obj.get("evidence"), str) and obj["evidence"], "point needs evidence")
            elif group == "zones":
                b = obj.get("bounds_xy")
                require(vector(b, 4) and b[0] < b[2] and b[1] < b[3], "bad zone bounds")
                require(isinstance(obj.get("evidence"), str) and obj["evidence"], "zone needs evidence")
            else:
                require(safe_path(obj.get("path")), "unsafe asset path")
                require(isinstance(obj.get("sha256"), str) and SHA256.fullmatch(obj["sha256"]), "bad asset digest")
    require(any(p["kind"] == "spawn" and p["position"] is not None for p in w["points"]), "no positioned spawn")
    return w

def read_world(path):
    return validate(json.loads(Path(path).read_text(encoding="utf-8")))

def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".world-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, allow_nan=False)
            f.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def cell(pos, size):
    return (math.floor(pos[0] / size), math.floor(pos[1] / size))

def trace_index(path, start=0, end=None):
    """Report read requests, not decoded resources or guaranteed completed reads."""
    require(start >= 0 and (end is None or end >= start), "bad trace interval")
    result = {}
    with Path(path).open(encoding="utf-8", errors="replace") as f:
        for line in f:
            m = READ.fullmatch(line.rstrip("\r\n"))
            if not m:
                continue
            ms, name, offset, length, status, io_status, actual = m.groups()
            ms = int(ms)
            if ms < start or (end is not None and ms > end) or name == "?":
                continue
            entry = result.setdefault(name, {"file":name,"requests":0,"requested_bytes":0,
                "immediate_success_bytes":0,"pending_requests":0,"first_ms":ms,"last_ms":ms})
            entry["requests"] += 1
            entry["requested_bytes"] += int(length)
            entry["last_ms"] = ms
            if int(status,16) == 0 and int(io_status,16) == 0:
                entry["immediate_success_bytes"] += min(int(actual),int(length))
            if int(status,16) == 0x103:
                entry["pending_requests"] += 1
    return sorted(result.values(), key=lambda x: (-x["requested_bytes"], x["file"]))

def catalog(root, do_hash=False):
    """Index local candidate archive/texture/model files; never copy their contents."""
    root = Path(root).resolve(strict=True)
    require(root.is_dir(), "expected extracted game directory, not an ISO")
    suffixes = {".bf",".bin",".sra",".dds",".png",".tga",".jpg",".jpeg",".glb",".gltf",".obj",".gao",".xpr",".pak",".dat"}
    out = []
    for base, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not (Path(base)/d).is_symlink())
        for name in sorted(names):
            p = Path(base)/name
            if p.suffix.lower() not in suffixes or p.is_symlink() or not p.is_file():
                continue
            try:
                rel = p.resolve(strict=True).relative_to(root).as_posix()
                if not safe_path(rel):
                    continue
                row = {"path":rel,"bytes":p.stat().st_size,"extension":p.suffix.lower()}
                if do_hash:
                    h = hashlib.sha256()
                    with p.open("rb") as f:
                        for block in iter(lambda: f.read(1024*1024), b""):
                            h.update(block)
                    row["sha256"] = h.hexdigest()
                out.append(row)
            except (OSError, ValueError):
                continue
    return sorted(out, key=lambda x:x["path"])

def editor(path):
    import tkinter as tk
    from tkinter import messagebox, simpledialog
    w = read_world(path)
    root = tk.Tk()
    root.title("NarutoEngine | Konoha map authoring (XY plane)")
    root.geometry("1000x720")
    toolbar = tk.Frame(root)
    toolbar.pack(fill="x")
    canvas = tk.Canvas(root, bg="#192622", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    status = tk.StringVar(value="Select an unlocated landmark; click map to record a draft position.")
    tk.Label(root,textvariable=status,anchor="w").pack(fill="x")
    point = tk.StringVar(value=w["points"][0]["id"])
    tk.OptionMenu(toolbar,point,*[p["id"] for p in w["points"]]).pack(side="left")
    center = list(next(p["position"] for p in w["points"] if p["kind"]=="spawn")[:2])
    scale = [4.0]
    def xy(x,y):
        return canvas.winfo_width()/2+(x-center[0])*scale[0], canvas.winfo_height()/2-(y-center[1])*scale[0]
    def inverse(x,y):
        return center[0]+(x-canvas.winfo_width()/2)/scale[0], center[1]-(y-canvas.winfo_height()/2)/scale[0]
    def draw(_=None):
        canvas.delete("all")
        left, top = inverse(0,0)
        right, bottom = inverse(canvas.winfo_width(),canvas.winfo_height())
        s = w["sector_size"]
        for i in range(math.floor(left/s),math.ceil(right/s)+1):
            x,_=xy(i*s,0)
            canvas.create_line(x,0,x,canvas.winfo_height(),fill="#344a40")
        for i in range(math.floor(bottom/s),math.ceil(top/s)+1):
            _,y=xy(0,i*s)
            canvas.create_line(0,y,canvas.winfo_width(),y,fill="#344a40")
        for z in w["zones"]:
            a,b,c,d=z["bounds_xy"]
            x1,y1=xy(a,d); x2,y2=xy(c,b)
            canvas.create_rectangle(x1,y1,x2,y2,outline="#8db6cd",dash=(4,3))
            canvas.create_text(x1+4,y1+4,text=z["id"],anchor="nw",fill="white")
        for p in w["points"]:
            if p["position"] is None: continue
            x,y=xy(*p["position"][:2])
            color="#ffca65" if p["id"]==point.get() else "#83ca9b"
            canvas.create_oval(x-5,y-5,x+5,y+5,fill=color,outline="")
            canvas.create_text(x+9,y-8,text=p["id"],anchor="w",fill=color)
    def place(e):
        p=next(x for x in w["points"] if x["id"]==point.get())
        if p["kind"]=="spawn":
            status.set("Recorded spawn is read-only in this editor.")
            return
        z=simpledialog.askfloat("Elevation","Guest Z from a measured trace (do not guess):",parent=root)
        if z is None: return
        note=simpledialog.askstring("Evidence","Trace file/timestamp or draft observation:",parent=root)
        if not note: return
        x,y=inverse(e.x,e.y)
        old=p.copy()
        p["position"]=[round(x,3),round(y,3),z]
        p["evidence"]="operator draft: "+note
        try: validate(w)
        except ValueError as exc:
            p.update(old); messagebox.showerror("Invalid position",str(exc)); return
        status.set(f"Draft {p['id']} at {p['position']}; verify against the guest.")
        draw()
    def save():
        try:
            validate(w); write_json(path,w); status.set("Saved local manifest: "+str(path))
        except (ValueError,OSError) as exc: messagebox.showerror("Save failed",str(exc))
    def zoom(f):
        scale[0]=max(.5,min(32,scale[0]*f)); draw()
    def pan(dx,dy):
        center[0]+=dx*32/scale[0]; center[1]+=dy*32/scale[0]; draw()
    for title,command in [("Save",save),("+",lambda:zoom(1.3)),("-",lambda:zoom(1/1.3)),
        ("West",lambda:pan(-1,0)),("East",lambda:pan(1,0)),("North",lambda:pan(0,1)),("South",lambda:pan(0,-1))]:
        tk.Button(toolbar,text=title,command=command).pack(side="left")
    canvas.bind("<Configure>",draw)
    canvas.bind("<Button-1>",place)
    point.trace_add("write",lambda *_:draw())
    root.mainloop()

def self_test():
    w=read_world(DEFAULT)
    require(cell([-1,-65,0],64)==(-1,-2),"negative cell")
    require(cell(w["points"][0]["position"],64)==(2,-1),"spawn cell")
    require(not safe_path("../asset.dds") and not safe_path("C:/asset.dds"),"traversal")
    bad=json.loads(json.dumps(w)); bad["points"].append(bad["points"][0])
    try: validate(bad)
    except ValueError: pass
    else: raise AssertionError("duplicate ID accepted")
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)
        (p/"sample.dds").write_bytes(b"synthetic test")
        require(catalog(p,True)[0]["sha256"]==hashlib.sha256(b"synthetic test").hexdigest(),"hash")
        t=p/"trace.txt"
        t.write_text("10 thread=1 NtReadFile handle=00000001 file=game:\\a b.bf offset=4 length=8 event=0 apc=0 status=0 io_status=0 bytes=8\n"
                     "20 thread=1 NtReadFile handle=00000001 file=game:\\a b.bf offset=12 length=8 event=0 apc=0 status=103 io_status=103 bytes=0\n")
        row=trace_index(t)[0]
        require(row["requested_bytes"]==16 and row["immediate_success_bytes"]==8 and row["pending_requests"]==1,"trace aggregation")
        require(len(trace_index(t,11))==1 and trace_index(t,11)[0]["requests"]==1,"time filter")
        copy=p/"world.json"; write_json(copy,w); require(read_world(copy)==w,"round trip")
    print("World tools self-test passed (synthetic data only).")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    v=sub.add_parser("validate"); v.add_argument("world",type=Path,nargs="?",default=DEFAULT)
    e=sub.add_parser("edit"); e.add_argument("world",type=Path,nargs="?",default=DEFAULT)
    t=sub.add_parser("trace"); t.add_argument("trace",type=Path); t.add_argument("output",type=Path); t.add_argument("--start",type=int,default=0); t.add_argument("--end",type=int)
    c=sub.add_parser("catalog"); c.add_argument("root",type=Path); c.add_argument("output",type=Path); c.add_argument("--hash",action="store_true")
    sub.add_parser("self-test")
    a=parser.parse_args()
    if a.cmd=="validate":
        w=read_world(a.world)
        print(f"{w['id']}: valid; {sum(p['position'] is None for p in w['points'])} unlocated points")
    elif a.cmd=="edit": editor(a.world)
    elif a.cmd=="trace": write_json(a.output,trace_index(a.trace,a.start,a.end))
    elif a.cmd=="catalog": write_json(a.output,catalog(a.root,a.hash))
    else: self_test()

if __name__=="__main__":
    main()
