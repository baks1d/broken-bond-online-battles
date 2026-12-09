"""End-to-end test of online mode v2 over real UDP sockets.

Starts roam_server.py on a free loopback port with a temp state file,
then drives two synthetic players through: HELLO2 profiles, presence +
NPC snapshots, chat, NPC shop buy/sell, player trade offer/accept with
server-side balances, NPC talk, and persistence across a server restart.

Run: python tools/network/e2e_online_test.py
Exit 0 and one JSON summary line on success.
"""
import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE / "roam_server.py"
WORLD = "580027bc"
NEAR_MERCHANT = (176.0, -18.0, -1.9)


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Sim:
    def __init__(self, port, token, name):
        self.token = token
        self.name = name
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.1)
        self.sock.connect(("127.0.0.1", port))
        self.seq = 0
        self.lines = []
        self.welcome = None
        self.wallet = None
        self.inv = {}

    def send(self, text):
        self.sock.send(text.encode())  # connected socket: peer fixed at connect()

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                continue
            for line in data.decode("ascii", "replace").splitlines():
                self.lines.append(line)
                if line.startswith("NRWELCOME1 "):
                    self.welcome = int(line.split()[1])
                elif line.startswith("NRWALLET1 "):
                    self.wallet = int(line.split()[1])
                elif line.startswith("NRINV1 "):
                    self.inv = {}
                    for kv in line.split()[1].split(","):
                        k, v = kv.split("=")
                        self.inv[k] = int(v)

    def state(self, pos, level=3):
        self.seq += 1
        x, y, z = pos
        self.send(f"NRSTATE2 {self.token} {self.seq} {WORLD} {x} {y} {z} 0.5 0.0 1 {level}\n")

    def has(self, prefix, since=0):
        return any(l.startswith(prefix) for l in self.lines[since:])

    def find(self, prefix, since=0):
        return [l for l in self.lines[since:] if l.startswith(prefix)]


def start_server(port, state_file):
    proc = subprocess.Popen(
        [sys.executable, str(SERVER), "--bind", "127.0.0.1", "--port", str(port),
         "--state-file", str(state_file), "-v"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(0.8)
    if proc.poll() is not None:
        raise RuntimeError(f"server exited early: {proc.stdout.read() if proc.stdout else ''}")
    return proc


def main():
    checks = {}

    def check(name, ok, detail=""):
        checks[name] = {"ok": bool(ok), "detail": detail}
        if not ok:
            raise AssertionError(f"{name}: {detail}")

    with tempfile.TemporaryDirectory() as td:
        state_file = Path(td) / "state.json"
        port = free_port()
        proc = start_server(port, state_file)
        try:
            p1 = Sim(port, "aaaa1111", "Trader1")
            p2 = Sim(port, "bbbb2222", "Trader2")
            p1.send("NRHELLO2 aaaa1111 Trader1\n")
            p2.send("NRHELLO2 bbbb2222 Trader2\n")
            p1.pump(0.6); p2.pump(0.6)
            check("hello2_welcome", p1.welcome == 1 and p2.welcome == 2,
                  f"p1={p1.welcome} p2={p2.welcome}")
            check("starter_profile", p1.wallet == 1000 and p1.inv.get("kunai") == 3,
                  f"wallet={p1.wallet} inv={p1.inv}")

            for i in range(6):
                p1.state((176.0, -18.0, -1.9))
                p2.state((177.0, -18.0, -1.9))
                p1.pump(0.25); p2.pump(0.25)
            check("presence_and_npc_snapshot",
                  p1.has("NRP1 2 ") and p2.has("NRP1 1 ")
                  and p1.has("NRNPC1 1 Tenten merchant")
                  and p1.has("NRNPC1 3 Wanderer wanderer"),
                  f"p1 saw p2={p1.has('NRP1 2 ')} npc={p1.has('NRNPC1 1 ')}")

            since = len(p2.lines)
            p1.send("NRCHAT1 aaaa1111 hello trade\n")
            p1.pump(0.4); p2.pump(0.6)
            check("chat", any("hello trade" in l for l in p2.lines[since:]),
                  str(p2.lines[since:since + 3]))

            p2.send("NRBUY1 bbbb2222 ration 1\n")
            p2.pump(0.6)
            check("npc_shop_buy", p2.wallet == 960 and p2.inv.get("ration") == 3,
                  f"wallet={p2.wallet} inv={p2.inv}")

            p1.send("NRTALK1 aaaa1111 1\n")
            p1.pump(0.5)
            check("npc_talk", p1.has("NRNPCTALK1 1 Tenten "), str(p1.lines[-2:]))

            since2 = len(p2.lines)
            p1.send(f"NRTRADE1 aaaa1111 {p2.welcome} kunai 2 50\n")
            p1.pump(0.4); p2.pump(0.6)
            offers = p2.find("NRTRADE_OFFER1", since2)
            check("trade_offer", len(offers) == 1, str(offers))
            tid = offers[0].split()[1]
            p2.send(f"NRTRADE2 bbbb2222 {tid} accept\n")
            p1.pump(0.6); p2.pump(0.6)
            check("trade_done_balances",
                  p1.has("NRTRADE_DONE1") and p1.wallet == 1050
                  and p1.inv.get("kunai") == 1 and p2.wallet == 910
                  and p2.inv.get("kunai") == 5,
                  f"p1 wallet={p1.wallet} kunai={p1.inv.get('kunai')} "
                  f"p2 wallet={p2.wallet} kunai={p2.inv.get('kunai')}")

            p1.send("NRSELL1 aaaa1111 shuriken 1\n")
            p1.pump(0.6)
            check("npc_shop_sell", p1.wallet == 1065 and p1.inv.get("shuriken") == 4,
                  f"wallet={p1.wallet} inv={p1.inv}")

            # Battle lobby: create -> list -> join -> ready -> start -> hits -> KO.
            p1.send("NRBATTLE1 aaaa1111 ArenaNight\n")
            p1.pump(0.5)
            created = p1.find("NRBATTLE_CREATED1")
            check("battle_create", len(created) == 1, str(created))
            bid = created[0].split()[1]
            p2.send("NRBATTLES1 bbbb2222\n")
            p2.pump(0.5)
            check("battle_list",
                  any(l.startswith(f"NRBAT1 {bid} ArenaNight Trader1 1 lobby")
                      for l in p2.lines),
                  str(p2.lines[-3:]))
            p2.send(f"NRBATTLEJOIN1 bbbb2222 {bid}\n")
            p2.pump(0.5)
            check("battle_join", p2.has("NRBATTLE_OK1"), str(p2.lines[-2:]))
            p1.send(f"NRREADY1 aaaa1111 {bid} 1\n")
            p2.send(f"NRREADY1 bbbb2222 {bid} 1\n")
            sent_ready = False
            for _ in range(10):
                p1.pump(0.3); p2.pump(0.3)
                if p1.has("NRBATTLE_READY1") and p2.has("NRBATTLE_READY1"):
                    sent_ready = True
                    break
            check("battle_ready_broadcast", sent_ready, "ready lines missing")
            p1.send(f"NRBATTLESTART1 aaaa1111 {bid}\n")
            p1.pump(0.5); p2.pump(0.5)
            check("battle_start", p1.has("NRBATTLE_START1") and p2.has("NRBATTLE_START1"),
                  "start line missing")
            for _ in range(4):
                p1.send(f"NRHIT1 aaaa1111 {bid} {p2.welcome} 25\n")
                p1.pump(0.25); p2.pump(0.25)
            check("battle_hit_ko",
                  any(l.startswith(f"NRHIT1 {bid} 1 2 25 0") for l in p2.lines)
                  and any(l.startswith(f"NRBATTLE_END1 {bid} 1 Trader1") for l in p2.lines),
                  str([l for l in p2.lines if "HIT" in l or "BATTLE_END" in l][-4:]))
        finally:
            proc.terminate()
            proc.wait(timeout=5)

        # Persistence: same token keeps ryo/inventory after a restart.
        port = free_port()
        proc = start_server(port, state_file)
        try:
            p1 = Sim(port, "aaaa1111", "Trader1")
            p1.send("NRHELLO2 aaaa1111 Trader1\n")
            p1.pump(0.8)
            check("persistence_restart", p1.wallet == 1065 and p1.inv.get("kunai") == 1,
                  f"wallet={p1.wallet} inv={p1.inv}")
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    ok = all(c["ok"] for c in checks.values())
    print(json.dumps({"ok": ok, "checks": checks}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
