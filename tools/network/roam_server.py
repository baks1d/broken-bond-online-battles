"""Authoritative UDP relay for the network free-roam mode.

One server process hosts a free-roam session: game clients (the native
host's roam_net module) send HELLO once and then their player state at
20 Hz; the server assigns each token a stable player id, keeps the last
state per player, and broadcasts every other player's state back so each
client can place the others in its own world. No game state is simulated
here: collisions, quests and combat stay inside each guest instance;
only presence (world, position, facing, speed) is shared. That is the
free mode: everybody walks the same area together, nobody fights.

Wire format (one datagram per message, ASCII, space separated):

  client -> server   NRHELLO1 <token> <name>
  client -> server   NRSTATE1 <token> <seq> <world8> <x> <y> <z> <yaw> <speed> <flags>
  client -> server   NRSTATUS1                         (online check, joins nobody)
  server -> client   NRWELCOME1 <id>                   (id 0 = server full)
  server -> client   NRSTATUSOK1 name=<name> players=<n> max=<n> uptime=<s> tick=<n>
  server -> client   NRSNAP1 <tick> <count>          (followed by count lines)
                     NRP1 <id> <age_ms> <name> <world8> <x> <y> <z> <yaw> <speed> <flags> [<level> <zone>]
                     NRNPC1 <id> <name> <kind> <world8> <x> <y> <z> <yaw> <speed> <flags>

Online mode v2 (additive; v1 clients keep working, extra fields and lines
are ignored by them):

  NRHELLO2 <token> <name>            like HELLO, plus wallet+inventory reply
  NRSTATE2 <token> <seq> <world8> <x> <y> <z> <yaw> <speed> <flags> <level>
  NRPROFILE1 <token>                 -> NRWALLET1 <ryo> + NRINV1 <k=v,...>
  NRCHAT1 <token> <text...>          -> NRCHAT1 <fromid> <fromname> <text...>
  NRTRADE1 <token> <target_id> <item|none> <qty> <ryo>
                                     -> NRTRADE_OFFER1 <tid> <fromid> <fromname> <item> <qty> <ryo>
  NRTRADE2 <token> <tid> <accept|decline|cancel>
                                     -> NRTRADE_DONE1 / NRTRADE_END1 + wallet/inv
  NRBUY1 <token> <item> <qty>        NPC shop (merchant nearby), server-priced
  NRSELL1 <token> <item> <qty>       NPC shop buy-back
  NRTALK1 <token> <npc_id>           -> NRNPCTALK1 <npcid> <name> <line...>
  errors are answered NRERROR1 <code> (poor, far, bad_item, no_item, bad_trade...)

Battle lobby (Xbox Live style sessions; server tracks HP and the winner):

  NRDISCOVER1                            Hamachi-style LAN/VPN scan probe:
                                       -> NRDISCOVEROK1 ... (status fields)
                                          + NRBAT1 lines, no join needed
  NRBATTLE1 <token> <name>             create a battle session (you host)
  NRBATTLES1 <token>                   -> NRBATTLE_LIST1 + NRBAT1 lines
  NRBATTLEJOIN1 <token> <bid>          join a lobby
  NRBATTLELEAVE1 <token> <bid>         leave (host passes to the next member)
  NRREADY1 <token> <bid> <0|1>         set ready flag
  NRBATTLESTART1 <token> <bid>         host only: all ready + >=2 players -> fighting, HP reset
  NRHIT1 <token> <bid> <target_id> <dmg>
                                       fighting only; -> NRHIT1 ... <target_hp>,
                                       at 0 HP -> NRBATTLE_END1 <bid> <winner_id> <winner_name>

Profiles (ryo + inventory per token) persist to --state-file when given.
Trade and shop moves are validated and applied by the server atomically;
proximity uses last reported positions (same world, <= 30 units).

<token> is 16 hex digits chosen by the client process; the same token
rejoining keeps its id. <world8> is the guest world key (%08x). A player
that stops sending for --expire seconds is dropped and stops appearing
in snapshots. Snapshots exclude the recipient's own player.

Run:  python tools/network/roam_server.py [--bind 127.0.0.1] [--port 7777] [-v]
"""
import argparse
import json
import math
import re
import socket
import sys
import time

TOKEN = re.compile(r"[0-9a-fA-F]{1,16}\Z")
NAME = re.compile(r"[A-Za-z0-9_\-]{1,16}\Z")
WORLD = re.compile(r"[0-9a-fA-F]{8}\Z")


def sanitize_name(name):
    cleaned = "".join(c if c.isalnum() or c in "_-" else "_" for c in name)[:16]
    return cleaned or "Player"


# ---- Online mode v2: economy, catalog, zones, NPCs ------------------------
# Prices in ryo. The shop (NPC) buys back at sell, sells at buy.
CATALOG = {
    "kunai": {"buy": 50, "sell": 25},
    "shuriken": {"buy": 30, "sell": 15},
    "ration": {"buy": 40, "sell": 20},
    "antidote": {"buy": 80, "sell": 40},
    "scroll": {"buy": 200, "sell": 100},
}
STARTER_RYO = 1000
STARTER_INV = {"kunai": 3, "shuriken": 5, "ration": 2, "scroll": 1}
TRADE_RANGE = 30.0      # world units between players for a trade
SHOP_RANGE = 30.0       # world units to the merchant NPC
TRADE_TTL_S = 30.0
CHAT_INTERVAL_S = 1.0
_ONLINE_TAGS = {
    "NRPROFILE1", "NRCHAT1", "NRBUY1", "NRSELL1", "NRTRADE1", "NRTRADE2",
    "NRTALK1", "NRBATTLE1", "NRBATTLES1", "NRBATTLEJOIN1", "NRBATTLELEAVE1",
    "NRREADY1", "NRBATTLESTART1", "NRHIT1",
}

KONOHA_WORLD = "580027bc"
# name, center (x, y, z), radius -- only the area actually walked in the
# recorded live-probe traces (docs/online-server.md): spawn loop around
# (172.958, -15.328, -1.944) and the east street run to x~200 at z~-1.94.
# Hospital/Academy sectors were never reached with a trace: unmapped.
ZONES = [
    ("Spawn_Plaza", (172.958, -15.328, -1.944), 10.0),
    ("East_Street", (186.0, -14.2, -1.95), 16.0),
    ("Konoha_Streets", (173.0, -15.0, -1.9), 45.0),
]


def zone_of(world, pos):
    if world != KONOHA_WORLD:
        return f"world_{world}"
    for name, center, radius in ZONES:
        if math.dist(pos, center) <= radius:
            return name
    return "Konoha_Streets"


def _same_world(a, b):
    return a.world == b.world or a.world == "00000000" or b.world == "00000000"


NPC_LINES = {
    "merchant": "Buy low, sell fair. Kunai, rations, antidotes - all stocked!",
    "trainer": "Train hard. A scroll today is a jutsu tomorrow.",
    "wanderer": "The east street is busy today. Watch your step near the gate.",
}


class Npc:
    __slots__ = ("id", "name", "kind", "world", "pos", "patrol", "speed")

    def __init__(self, nid, name, kind, pos, patrol=None, speed=0.0):
        self.id = nid
        self.name = name
        self.kind = kind
        self.world = KONOHA_WORLD
        self.pos = pos
        self.patrol = patrol    # (a, b) endpoints or None (static)
        self.speed = speed

    def state(self, now, epoch):
        """(pos, yaw, speed) at clock `now`; epoch is the server start clock."""
        if not self.patrol:
            return self.pos, -1.5708, 0.0
        a, b = self.patrol
        leg = math.dist(a, b)
        if leg <= 0 or self.speed <= 0:
            return a, 0.0, 0.0
        period = 2.0 * leg / self.speed
        t = ((now - epoch) % period) if epoch is not None else 0.0
        along = t * self.speed
        if along <= leg:
            frac, src, dst = along / leg, a, b
        else:
            frac, src, dst = (along - leg) / leg, b, a
        pos = tuple(src[i] + (dst[i] - src[i]) * frac for i in range(3))
        yaw = math.atan2(dst[0] - src[0], dst[2] - src[2])
        return pos, yaw, self.speed


NPCS = [
    Npc(1, "Tenten", "merchant", (176.0, -18.0, -1.9)),    # spawn loop (walked)
    Npc(2, "Iruka", "trainer", (195.0, -13.5, -1.95)),    # east street end (walked)
    Npc(3, "Wanderer", "wanderer", (170.0, -16.0, -1.94),
        patrol=((170.0, -16.0, -1.94), (198.0, -13.0, -1.95)), speed=4.0),
]


class Player:
    __slots__ = ("id", "token", "name", "addr", "world", "pos", "yaw",
                 "speed", "flags", "seq", "last_seen", "level")

    def __init__(self, pid, token, name, addr, now):
        self.id = pid
        self.token = token
        self.name = name
        self.addr = addr
        self.world = "00000000"
        self.pos = (0.0, 0.0, 0.0)
        self.yaw = 0.0
        self.speed = 0.0
        self.flags = 0
        self.seq = -1
        self.last_seen = now
        self.level = 1


class RoamServer:
    """Transport-free core: feed datagrams, get datagrams to send back."""

    def __init__(self, expire_s=6.0, verbose=False, max_players=32,
                 name="NarutoRoam", state_file=None):
        self.players = {}          # token -> Player
        self.next_id = 1
        self.tick = 0
        self.expire_s = expire_s
        self.verbose = verbose
        self.max_players = max_players
        self.name = sanitize_name(name)
        self.outbox = []           # (bytes, addr) queued by handle/build
        self._started = None       # first clock value seen (monotonic in serve)
        self.profiles = {}         # token -> {"name", "ryo", "inv", "level"}
        self.trades = {}           # tid -> trade dict (pending only scans)
        self.next_trade = 1
        self.battles = {}          # bid -> battle dict (lobby/fighting/ended)
        self.next_battle = 1
        self.pending = {}          # token -> [bytes] flushed with snapshots
        self.chat_last = {}        # token -> last chat clock
        self.state_file = state_file
        self._load_state()

    def log(self, *parts):
        if self.verbose:
            print("[roam-server]", *parts, flush=True)

    # -- profiles / persistence -------------------------------------------
    def _load_state(self):
        if not self.state_file:
            return
        try:
            with open(self.state_file, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            return
        for token, prof in (raw.get("profiles") or {}).items():
            if not TOKEN.fullmatch(str(token)):
                continue
            inv = {k: int(v) for k, v in (prof.get("inv") or {}).items()
                   if k in CATALOG and int(v) > 0}
            self.profiles[token.lower()] = {
                "name": sanitize_name(str(prof.get("name") or "Player")),
                "ryo": max(0, int(prof.get("ryo", STARTER_RYO))),
                "inv": inv,
                "level": min(100, max(1, int(prof.get("level", 1)))),
            }

    def _save_state(self):
        if not self.state_file:
            return
        try:
            tmp = self.state_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"profiles": self.profiles}, fh)
            import os
            os.replace(tmp, self.state_file)
        except OSError:
            pass

    def profile(self, token, name=None):
        prof = self.profiles.get(token)
        if prof is None:
            prof = {"name": sanitize_name(name or "Player"), "ryo": STARTER_RYO,
                    "inv": dict(STARTER_INV), "level": 1}
            self.profiles[token] = prof
        elif name:
            prof["name"] = sanitize_name(name)
        return prof

    def _wallet_inv(self, token):
        prof = self.profiles[token]
        inv = ",".join(f"{k}={prof['inv'].get(k, 0)}" for k in CATALOG)
        return [f"NRWALLET1 {prof['ryo']}\n".encode("ascii"),
                f"NRINV1 {inv}\n".encode("ascii")]

    def _queue(self, token, text):
        self.pending.setdefault(token, []).append(text.encode("ascii"))

    def _error(self, addr, code):
        return [(f"NRERROR1 {code}\n".encode("ascii"), addr)]

    def _near(self, a, b_pos, world_a, world_b, max_dist):
        return world_a == world_b and math.dist(a.pos, b_pos) <= max_dist

    def _player_by_id(self, pid):
        for p in self.players.values():
            if p.id == pid:
                return p
        return None

    def _merchant_near(self, player, now):
        for npc in NPCS:
            if npc.kind != "merchant" or npc.world != player.world:
                continue
            pos, _, _ = npc.state(now, self._started)
            if math.dist(player.pos, pos) <= SHOP_RANGE:
                return npc
        return None

    def handle(self, data, addr, now):
        """Process one datagram; replies are returned as [(bytes, addr)]."""
        try:
            text = data.decode("ascii").strip()
        except (UnicodeDecodeError, ValueError):
            return []
        parts = text.split()
        if not parts:
            return []
        if self._started is None:
            self._started = now
        if parts[0] == "NRSTATUS1" and len(parts) == 1:
            self.expire(now)
            uptime = max(0, int(now - self._started))
            status = (f"NRSTATUSOK1 name={self.name} players={len(self.players)} "
                      f"max={self.max_players} uptime={uptime} tick={self.tick} "
                      f"npcs={len(NPCS)} battles={len(self.battles)}\n")
            return [(status.encode("ascii"), addr)]
        if parts[0] == "NRDISCOVER1" and len(parts) == 1:
            self.expire(now)
            uptime = max(0, int(now - self._started))
            lines = [f"NRDISCOVEROK1 name={self.name} players={len(self.players)} "
                     f"battles={len(self.battles)} uptime={uptime}"]
            for b in sorted(self.battles.values(), key=lambda x: x["id"]):
                host = self.players.get(b["host"])
                lines.append(
                    f"NRBAT1 {b['id']} {b['name']} {host.name if host else '?'} "
                    f"{len(b['members'])} {b['state']}")
            return [(("\n".join(lines) + "\n").encode("ascii"), addr)]
        if parts[0] in ("NRHELLO1", "NRHELLO2") and len(parts) == 3 \
                and TOKEN.fullmatch(parts[1]):
            token = parts[1].lower()
            name = sanitize_name(parts[2])
            player = self.players.get(token)
            if player is None and len(self.players) >= self.max_players:
                self.log(f"reject (full) name={name} from {addr}")
                return [(b"NRWELCOME1 0\n", addr)]
            if player is None:
                player = Player(self.next_id, token, name, addr, now)
                self.next_id += 1
                self.players[token] = player
                self.log(f"join id={player.id} name={name} from {addr}")
            else:
                player.name = name
                player.addr = addr
            player.last_seen = now
            replies = [(f"NRWELCOME1 {player.id}\n".encode("ascii"), addr)]
            if parts[0] == "NRHELLO2":
                self.profile(token, name)
                player.level = self.profiles[token]["level"]
                replies += [(p, addr) for p in self._wallet_inv(token)]
            return replies
        # NRSTATE1 <token> <seq> <world> <x> <y> <z> <yaw> <speed> <flags> [<level>]
        if parts[0] in ("NRSTATE1", "NRSTATE2") \
                and len(parts) == (11 if parts[0] == "NRSTATE2" else 10) \
                and TOKEN.fullmatch(parts[1]):
            try:
                seq = int(parts[2])
                if not WORLD.fullmatch(parts[3]):
                    return []
                pos = (float(parts[4]), float(parts[5]), float(parts[6]))
                yaw = float(parts[7])
                speed = float(parts[8])
                flags = int(parts[9], 0)
                level = int(parts[10]) if len(parts) == 11 else None
            except ValueError:
                return []
            if not all(math.isfinite(v) for v in (*pos, yaw, speed)):
                return []
            token = parts[1].lower()
            player = self.players.get(token)
            reply = []
            if player is None and len(self.players) >= self.max_players:
                return []
            if player is None:
                # State before HELLO (lost hello on UDP): join implicitly.
                player = Player(self.next_id, token, "Player", addr, now)
                self.next_id += 1
                self.players[token] = player
                self.log(f"join (implicit) id={player.id} from {addr}")
                reply = [(f"NRWELCOME1 {player.id}\n".encode("ascii"), addr)]
            if seq < player.seq:
                return reply  # Stale datagram; keep the fresher state.
            player.addr = addr
            player.last_seen = now
            player.seq = seq
            player.world = parts[3].lower()
            player.pos = pos
            player.yaw = yaw
            player.speed = speed
            player.flags = flags
            if level is not None:
                player.level = min(100, max(1, level))
                self.profile(token, player.name)["level"] = player.level
            return reply
        return self._handle_online(text, parts, addr, now)

    def _handle_online(self, text, parts, addr, now):
        """v2 commands: profile, chat, trade, NPC shop, NPC talk."""
        tag = parts[0]
        token_ok = len(parts) >= 2 and TOKEN.fullmatch(parts[1])
        if not token_ok:
            return []
        token = parts[1].lower()
        player = self.players.get(token)
        if tag == "NRPROFILE1" and len(parts) == 2:
            if player is None:
                return self._error(addr, "not_joined")
            self.profile(token, player.name)
            return [(p, addr) for p in self._wallet_inv(token)]
        if player is None:
            # The client went quiet >expire_s (menus/arena send no state)
            # and the server forgot it, but its session is still alive:
            # rejoin implicitly like NRSTATE1 does, then serve the command.
            # Unknown tags stay ignored (and join nobody).
            if tag not in _ONLINE_TAGS or len(self.players) >= self.max_players:
                return []
            prof = self.profiles.get(token)
            player = Player(self.next_id, token,
                            prof["name"] if prof else "Player", addr, now)
            self.next_id += 1
            self.players[token] = player
            self._queue(token, f"NRWELCOME1 {player.id}\n")
            self.log(f"rejoin (implicit, {tag}) id={player.id}")
        player.addr = addr
        player.last_seen = now
        if tag == "NRCHAT1":
            raw = text.split(None, 2)
            if len(raw) < 3:
                return []
            if now - self.chat_last.get(token, -1e9) < CHAT_INTERVAL_S:
                return self._error(addr, "slow_down")
            msg = "".join(c if 32 <= ord(c) < 127 else "_" for c in raw[2])
            msg = " ".join(msg.split())[:80]
            if not msg:
                return []
            self.chat_last[token] = now
            line = f"NRCHAT1 {player.id} {player.name} {msg}\n"
            for other in self.players.values():
                if other.id != player.id and _same_world(player, other):
                    self._queue(other.token, line)
            self.log(f"chat id={player.id} {player.name}: {msg}")
            return []
        if tag in ("NRBUY1", "NRSELL1") and len(parts) == 4:
            item = parts[2].lower()
            try:
                qty = int(parts[3])
            except ValueError:
                return self._error(addr, "bad_qty")
            if item not in CATALOG:
                return self._error(addr, "bad_item")
            if not (1 <= qty <= 99):
                return self._error(addr, "bad_qty")
            if self._merchant_near(player, now) is None:
                return self._error(addr, "far")
            prof = self.profile(token, player.name)
            if tag == "NRBUY1":
                cost = CATALOG[item]["buy"] * qty
                if prof["ryo"] < cost:
                    return self._error(addr, "poor")
                prof["ryo"] -= cost
                prof["inv"][item] = prof["inv"].get(item, 0) + qty
                self._save_state()
                self.log(f"buy id={player.id} {item}x{qty} ryo={prof['ryo']}")
                return [(p, addr) for p in self._wallet_inv(token)]
            if prof["inv"].get(item, 0) < qty:
                return self._error(addr, "no_item")
            prof["inv"][item] -= qty
            if prof["inv"][item] == 0:
                del prof["inv"][item]
            prof["ryo"] += CATALOG[item]["sell"] * qty
            self._save_state()
            self.log(f"sell id={player.id} {item}x{qty} ryo={prof['ryo']}")
            return [(p, addr) for p in self._wallet_inv(token)]
        if tag == "NRTRADE1" and len(parts) == 6:
            return self._trade_offer(player, parts, addr, now)
        if tag == "NRTRADE2" and len(parts) == 4:
            return self._trade_reply(player, parts, addr, now)
        if tag == "NRTALK1" and len(parts) == 3:
            try:
                npc_id = int(parts[2])
            except ValueError:
                return self._error(addr, "bad_npc")
            npc = next((n for n in NPCS if n.id == npc_id), None)
            if npc is None:
                return self._error(addr, "bad_npc")
            pos, _, _ = npc.state(now, self._started)
            if npc.world != player.world or math.dist(player.pos, pos) > SHOP_RANGE:
                return self._error(addr, "far")
            line = NPC_LINES.get(npc.kind, "Hello.")
            return [(f"NRNPCTALK1 {npc.id} {npc.name} {line}\n".encode("ascii"), addr)]
        if tag == "NRBATTLE1" and len(parts) == 3:
            bname = sanitize_name(parts[2])
            bid = self.next_battle
            self.next_battle += 1
            self.battles[bid] = {
                "id": bid, "name": bname, "host": token, "state": "lobby",
                "created": now,
                "members": {token: {"ready": False, "hp": 100}},
            }
            self.log(f"battle create bid={bid} name={bname} host={player.id}")
            return [(f"NRBATTLE_CREATED1 {bid} {bname}\n".encode("ascii"), addr)]
        if tag == "NRBATTLES1" and len(parts) == 2:
            lines = []
            for b in sorted(self.battles.values(), key=lambda x: x["id"]):
                host = self.players.get(b["host"])
                lines.append(
                    f"NRBAT1 {b['id']} {b['name']} {host.name if host else '?'} "
                    f"{len(b['members'])} {b['state']}")
            payload = f"NRBATTLE_LIST1 {len(lines)}\n" + "\n".join(lines) + "\n"
            return [(payload.encode("ascii"), addr)]
        if tag == "NRBATTLEJOIN1" and len(parts) == 3:
            return self._battle_join(player, parts, addr)
        if tag == "NRBATTLELEAVE1" and len(parts) == 3:
            return self._battle_leave(player, parts, addr)
        if tag == "NRREADY1" and len(parts) == 4:
            battle = self._battle_member(player, parts, addr)
            if battle is None:
                return self._error(addr, "bad_battle")
            if parts[3] not in ("0", "1"):
                return self._error(addr, "bad_ready")
            battle["members"][player.token]["ready"] = parts[3] == "1"
            self._battle_notify(battle, f"NRBATTLE_READY1 {battle['id']} {player.id} {parts[3]}\n")
            return []
        if tag == "NRBATTLESTART1" and len(parts) == 3:
            battle = self._battle_member(player, parts, addr)
            if battle is None:
                return self._error(addr, "bad_battle")
            if battle["host"] != player.token:
                return self._error(addr, "not_host")
            if battle["state"] != "lobby" or len(battle["members"]) < 2:
                return self._error(addr, "need_players")
            if not all(m["ready"] for m in battle["members"].values()):
                return self._error(addr, "not_ready")
            battle["state"] = "fighting"
            for m in battle["members"].values():
                m["hp"] = 100
            ids = ",".join(str(self.players[t].id) for t in battle["members"]
                           if t in self.players)
            self.log(f"battle start bid={battle['id']} players={ids}")
            self._battle_notify(battle, f"NRBATTLE_START1 {battle['id']} {ids}\n")
            return []
        if tag == "NRHIT1" and len(parts) == 5:
            return self._battle_hit(player, parts, addr, now)
        return []

    def _battle_of(self, bid):
        try:
            return self.battles.get(int(bid))
        except (TypeError, ValueError):
            return None

    def _battle_member(self, player, parts, addr):
        battle = self._battle_of(parts[2])
        if battle is None or player.token not in battle["members"]:
            return None
        return battle

    def _battle_notify(self, battle, text):
        for tok in battle["members"]:
            if tok in self.players:
                self._queue(tok, text)

    def _battle_join(self, player, parts, addr):
        battle = self._battle_of(parts[2])
        if battle is None or battle["state"] != "lobby":
            return self._error(addr, "bad_battle")
        if player.token not in battle["members"]:
            battle["members"][player.token] = {"ready": False, "hp": 100}
        self.log(f"battle join bid={battle['id']} id={player.id}")
        self._battle_notify(battle, f"NRBATTLE_JOINED1 {battle['id']} {player.id} {player.name}\n")
        return [(f"NRBATTLE_OK1 {battle['id']} {battle['name']}\n".encode("ascii"), addr)]

    def _battle_leave(self, player, parts, addr):
        battle = self._battle_member(player, parts, addr)
        if battle is None:
            return self._error(addr, "bad_battle")
        del battle["members"][player.token]
        self.log(f"battle leave bid={battle['id']} id={player.id}")
        if battle["members"]:
            if battle["host"] == player.token:
                battle["host"] = next(iter(battle["members"]))
            self._battle_notify(battle, f"NRBATTLE_LEFT1 {battle['id']} {player.id}\n")
        else:
            del self.battles[battle["id"]]
        return []

    def _battle_hit(self, player, parts, addr, now):
        battle = self._battle_member(player, parts, addr)
        if battle is None:
            return self._error(addr, "bad_battle")
        if battle["state"] != "fighting":
            return self._error(addr, "not_fighting")
        try:
            target_id, dmg = int(parts[3]), int(parts[4])
        except ValueError:
            return self._error(addr, "bad_hit")
        dmg = min(25, max(1, dmg))
        target = self._player_by_id(target_id)
        if target is None or target.token == player.token \
                or target.token not in battle["members"]:
            return self._error(addr, "bad_target")
        tm = battle["members"][target.token]
        if tm["hp"] <= 0:
            return self._error(addr, "already_down")
        tm["hp"] = max(0, tm["hp"] - dmg)
        self._battle_notify(
            battle, f"NRHIT1 {battle['id']} {player.id} {target.id} {dmg} {tm['hp']}\n")
        self.log(f"battle hit bid={battle['id']} {player.id}->{target.id} "
                 f"dmg={dmg} hp={tm['hp']}")
        if tm["hp"] == 0:
            battle["state"] = "ended"
            self._battle_notify(
                battle, f"NRBATTLE_END1 {battle['id']} {player.id} {player.name}\n")
            self.log(f"battle end bid={battle['id']} winner={player.id}")
        return []

    def _trade_offer(self, player, parts, addr, now):
        try:
            target_id, qty, ryo = int(parts[2]), int(parts[4]), int(parts[5])
        except ValueError:
            return self._error(addr, "bad_trade")
        item = parts[3].lower()
        target = self._player_by_id(target_id)
        if target is None or target.id == player.id:
            return self._error(addr, "bad_trade")
        if item != "none" and item not in CATALOG:
            return self._error(addr, "bad_item")
        if qty < 0 or ryo < 0 or qty > 99 or (item == "none" and qty != 0) \
                or (item != "none" and qty == 0):
            return self._error(addr, "bad_trade")
        if not _same_world(player, target) \
                or math.dist(player.pos, target.pos) > TRADE_RANGE:
            return self._error(addr, "far")
        prof = self.profile(player.token, player.name)
        if item != "none" and prof["inv"].get(item, 0) < qty:
            return self._error(addr, "no_item")
        if prof["ryo"] < ryo:
            return self._error(addr, "poor")
        tid = self.next_trade
        self.next_trade += 1
        self.trades[tid] = {"id": tid, "from": player.token, "to": target.token,
                            "item": item, "qty": qty, "ryo": ryo, "created": now}
        self._queue(target.token,
                    f"NRTRADE_OFFER1 {tid} {player.id} {player.name} {item} {qty} {ryo}\n")
        self._queue(player.token, f"NRTRADE_SENT1 {tid} {target.id}\n")
        self.log(f"trade offer tid={tid} from={player.id} to={target.id} "
                 f"{item}x{qty} ryo={ryo}")
        return []

    def _trade_end(self, trade, why):
        for tok in (trade["from"], trade["to"]):
            self._queue(tok, f"NRTRADE_END1 {trade['id']} {why}\n")
        del self.trades[trade["id"]]

    def _trade_reply(self, player, parts, addr, now):
        try:
            tid = int(parts[2])
        except ValueError:
            return self._error(addr, "bad_trade")
        action = parts[3].lower()
        trade = self.trades.get(tid)
        if trade is None:
            return self._error(addr, "bad_trade")
        if action == "cancel":
            if player.token != trade["from"]:
                return self._error(addr, "bad_trade")
            self.log(f"trade tid={tid} cancelled")
            self._trade_end(trade, "cancelled")
            return []
        if player.token != trade["to"] or action not in ("accept", "decline"):
            return self._error(addr, "bad_trade")
        if action == "decline":
            self.log(f"trade tid={tid} declined")
            self._trade_end(trade, "declined")
            return []
        src = self.players.get(trade["from"])
        dst = player
        if src is None or not _same_world(src, dst) \
                or math.dist(src.pos, dst.pos) > TRADE_RANGE:
            self._trade_end(trade, "far")
            return []
        sprof = self.profile(src.token, src.name)
        dprof = self.profile(dst.token, dst.name)
        item, qty, ryo = trade["item"], trade["qty"], trade["ryo"]
        if (item != "none" and sprof["inv"].get(item, 0) < qty) or dprof["ryo"] < ryo:
            self._trade_end(trade, "invalid")
            return []
        if item != "none":
            sprof["inv"][item] -= qty
            if sprof["inv"][item] == 0:
                del sprof["inv"][item]
            dprof["inv"][item] = dprof["inv"].get(item, 0) + qty
        dprof["ryo"] -= ryo
        sprof["ryo"] += ryo
        self._save_state()
        self.log(f"trade tid={tid} done {item}x{qty} ryo={ryo}")
        for tok in (trade["from"], trade["to"]):
            self._queue(tok, f"NRTRADE_DONE1 {tid} {item} {qty} {ryo}\n")
            for payload in self._wallet_inv(tok):
                self.pending.setdefault(tok, []).append(payload)
        del self.trades[tid]
        return []

    def expire(self, now):
        gone = [p for p in self.players.values() if now - p.last_seen > self.expire_s]
        for player in gone:
            self.log(f"expire id={player.id} name={player.name}")
            del self.players[player.token]
            self.pending.pop(player.token, None)
        stale = [t for t in self.trades.values() if now - t["created"] > TRADE_TTL_S]
        for trade in stale:
            self.log(f"trade tid={trade['id']} expired")
            self._trade_end(trade, "expired")
        for battle in list(self.battles.values()):
            for player in gone:
                if player.token in battle["members"]:
                    del battle["members"][player.token]
                    if battle["members"]:
                        if battle["host"] == player.token:
                            battle["host"] = next(iter(battle["members"]))
                        self._battle_notify(
                            battle, f"NRBATTLE_LEFT1 {battle['id']} {player.id}\n")
            if not battle["members"]:
                del self.battles[battle["id"]]
        return gone

    def snapshot_for(self, player, now):
        if self._started is None:
            self._started = now
        self.tick += 1
        lines = []
        for other in sorted(self.players.values(), key=lambda p: p.id):
            if other.id == player.id or not _same_world(player, other):
                continue
            age_ms = int((now - other.last_seen) * 1000)
            if age_ms < 0:
                age_ms = 0
            x, y, z = other.pos
            lines.append(
                f"NRP1 {other.id} {age_ms} {other.name} {other.world} "
                f"{x:.3f} {y:.3f} {z:.3f} {other.yaw:.4f} {other.speed:.3f} {other.flags} "
                f"{other.level} {zone_of(other.world, other.pos)}")
        head = f"NRSNAP1 {self.tick} {len(lines)}\n"
        npc_lines = []
        if player.world != "00000000":
            for npc in NPCS:
                if npc.world != player.world:
                    continue
                (x, y, z), yaw, speed = npc.state(now, self._started)
                npc_lines.append(
                    f"NRNPC1 {npc.id} {npc.name} {npc.kind} {npc.world} "
                    f"{x:.3f} {y:.3f} {z:.3f} {yaw:.4f} {speed:.3f} 0")
        all_lines = lines + npc_lines
        return (head + "\n".join(all_lines) + ("\n" if all_lines else "")).encode("ascii")

    def build_snapshots(self, now):
        self.expire(now)
        out = []
        for p in self.players.values():
            for payload in self.pending.pop(p.token, []):
                out.append((payload, p.addr))
            out.append((self.snapshot_for(p, now), p.addr))
        return out


def serve(bind, port, expire_s, verbose, max_players=32, name="NarutoRoam",
          state_file=None):
    server = RoamServer(expire_s=expire_s, verbose=verbose,
                        max_players=max_players, name=name, state_file=state_file)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((bind, port))
    sock.settimeout(0.05)
    print(f"[roam-server] '{server.name}' listening on {bind}:{port} "
          f"(expire {expire_s}s, max {max_players} players)", flush=True)
    try:
        while True:
            try:
                data, addr = sock.recvfrom(65536)
            except socket.timeout:
                data = None
            except OSError:
                # Windows raises ConnectionResetError (10054) here when a
                # client socket closed with our datagram in flight (ICMP
                # port unreachable). One vanished client must not kill
                # the server for everyone else.
                data = None
                time.sleep(0.01)
            now = time.monotonic()
            if data is not None:
                for payload, dest in server.handle(data, addr, now):
                    try:
                        sock.sendto(payload, dest)
                    except OSError:
                        pass
            for payload, dest in server.build_snapshots(now):
                try:
                    sock.sendto(payload, dest)
                except OSError:
                    pass
    except KeyboardInterrupt:
        print("[roam-server] stopped", flush=True)
    finally:
        sock.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bind", default="127.0.0.1",
                        help="address to bind (default 127.0.0.1; use 0.0.0.0 for LAN)")
    parser.add_argument("--port", type=int, default=7777)
    parser.add_argument("--expire", type=float, default=6.0,
                        help="seconds without a packet before a player is dropped")
    parser.add_argument("--max-players", type=int, default=32,
                        help="maximum simultaneous players (default 32)")
    parser.add_argument("--name", default="NarutoRoam",
                        help="server name reported by NRSTATUS1 (default NarutoRoam)")
    parser.add_argument("--state-file", default=None,
                        help="JSON file persisting ryo/inventory per token")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    serve(args.bind, args.port, args.expire, args.verbose,
          max_players=args.max_players, name=args.name, state_file=args.state_file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
