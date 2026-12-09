#!/usr/bin/env python3
"""Single-database world persistence and atomic regional handoff prototype.

This module is a trusted internal API, not an authentication or network service.
The production gateway must authenticate the caller and authorize each operation.
"""
from dataclasses import dataclass
import json
import math
import re
import sqlite3

ID = re.compile(r"[a-zA-Z0-9_-]{1,64}\Z")
MAX_REV = (1 << 63) - 2

class Conflict(RuntimeError):
    pass

def ident(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("invalid identifier")
    return value

def position(value):
    if not isinstance(value, (tuple, list)) or len(value) != 3 or any(
        type(x) not in (int,float) or not -1e7 <= x <= 1e7 or not math.isfinite(x)
        for x in value):
        raise ValueError("invalid position")
    return tuple(float(x) for x in value)

def revision(value):
    if type(value) is not int or not 0 <= value <= MAX_REV:
        raise ValueError("invalid revision")
    return value

@dataclass(frozen=True)
class Character:
    id: str
    region: str
    position: tuple
    revision: int

class WorldStore:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=5, isolation_level=None)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS world_character(
          id TEXT PRIMARY KEY, region TEXT NOT NULL, x REAL NOT NULL,
          y REAL NOT NULL, z REAL NOT NULL, revision INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS world_transfer(
          id TEXT PRIMARY KEY, character TEXT NOT NULL REFERENCES world_character(id),
          source TEXT NOT NULL, destination TEXT NOT NULL,
          old_revision INTEGER NOT NULL, result TEXT NOT NULL);
        """)

    def close(self):
        self.db.close()

    def get(self, character):
        row = self.db.execute("SELECT id,region,x,y,z,revision FROM world_character WHERE id=?",
                              (ident(character),)).fetchone()
        return Character(row[0], row[1], tuple(row[2:5]), row[5]) if row else None

    def register(self, character, region, spawn):
        character, region, spawn = ident(character), ident(region), position(spawn)
        try:
            self.db.execute("INSERT INTO world_character VALUES (?,?,?,?,?,0)",
                            (character, region, *spawn))
        except sqlite3.IntegrityError as e:
            raise Conflict("character exists") from e
        return Character(character,region,spawn,0)

    def save(self, character, region, expected_revision, pos):
        character, region = ident(character), ident(region)
        expected_revision, pos = revision(expected_revision), position(pos)
        if expected_revision == MAX_REV:
            raise Conflict("revision exhausted")
        cursor = self.db.execute("""UPDATE world_character
          SET x=?,y=?,z=?,revision=revision+1 WHERE id=? AND region=? AND revision=?""",
          (*pos,character,region,expected_revision))
        if cursor.rowcount != 1:
            raise Conflict("stale revision or region ownership")
        return Character(character,region,pos,expected_revision+1)

    def transfer(self, transfer_id, character, source, destination, expected_revision, spawn):
        transfer_id, character, source, destination = map(ident,(transfer_id,character,source,destination))
        expected_revision, spawn = revision(expected_revision), position(spawn)
        if source == destination or expected_revision == MAX_REV:
            raise ValueError("invalid transfer")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            old = self.db.execute("""SELECT character,source,destination,old_revision,result
                FROM world_transfer WHERE id=?""",(transfer_id,)).fetchone()
            if old:
                saved = json.loads(old[4])
                if old[:4] != (character,source,destination,expected_revision) or tuple(saved["position"]) != spawn:
                    raise Conflict("transfer identifier reused for a different request")
                result = Character(character,destination,spawn,saved["revision"])
            else:
                changed = self.db.execute("""UPDATE world_character
                   SET region=?,x=?,y=?,z=?,revision=revision+1
                   WHERE id=? AND region=? AND revision=?""",
                   (destination,*spawn,character,source,expected_revision))
                if changed.rowcount != 1:
                    raise Conflict("stale ownership or revision")
                result = Character(character,destination,spawn,expected_revision+1)
                self.db.execute("INSERT INTO world_transfer VALUES (?,?,?,?,?,?)",
                   (transfer_id,character,source,destination,expected_revision,
                    json.dumps({"position":spawn,"revision":result.revision},allow_nan=False)))
            self.db.execute("COMMIT")
            return result
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
