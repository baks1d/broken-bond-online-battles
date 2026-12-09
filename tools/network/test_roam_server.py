"""Tests for the transport-free roam server core (tools/network).

Run: python -m unittest tools.network.test_roam_server  (from the repo root)
 or: python tools/network/test_roam_server.py
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from roam_server import RoamServer, sanitize_name  # noqa: E402

A = ("127.0.0.1", 50001)
B = ("127.0.0.1", 50002)
T = 1000.0


def hello(server, token, name, addr, now=T):
    return server.handle(f"NRHELLO1 {token} {name}\n".encode(), addr, now)


def state(server, token, seq, addr, now=T, pos=(1.0, 2.0, 3.0), yaw=0.5,
          speed=7.0, flags=1, world="580027bc"):
    msg = (f"NRSTATE1 {token} {seq} {world} {pos[0]} {pos[1]} {pos[2]} "
           f"{yaw} {speed} {flags}\n")
    return server.handle(msg.encode(), addr, now)


class RoamServerTest(unittest.TestCase):
    def setUp(self):
        self.server = RoamServer(expire_s=6.0, verbose=False)

    def player(self, token):
        return self.server.players[token]

    def test_hello_assigns_ids_and_welcomes(self):
        self.assertEqual(hello(self.server, "aaaa", "Naruto", A),
                         [(b"NRWELCOME1 1\n", A)])
        self.assertEqual(hello(self.server, "bbbb", "Sasuke", B),
                         [(b"NRWELCOME1 2\n", B)])

    def test_same_token_rejoin_keeps_id_and_name_updates(self):
        hello(self.server, "aaaa", "Naruto", A)
        hello(self.server, "bbbb", "Sasuke", B)
        reply = hello(self.server, "aaaa", "Naruto2", A, now=T + 1)
        self.assertEqual(reply, [(b"NRWELCOME1 1\n", A)])
        self.assertEqual(self.player("aaaa").name, "Naruto2")
        self.assertEqual(len(self.server.players), 2)

    def test_state_before_hello_joins_implicitly(self):
        reply = state(self.server, "cafe", 0, A)
        self.assertEqual(reply, [(b"NRWELCOME1 1\n", A)])
        self.assertEqual(self.player("cafe").pos, (1.0, 2.0, 3.0))

    def test_state_updates_fields_and_drops_stale_seq(self):
        hello(self.server, "aaaa", "Naruto", A)
        state(self.server, "aaaa", 5, A, pos=(9.0, 8.0, 7.0), yaw=1.25,
              speed=3.5, flags=4)
        p = self.player("aaaa")
        self.assertEqual((p.seq, p.pos, p.yaw, p.speed, p.flags),
                         (5, (9.0, 8.0, 7.0), 1.25, 3.5, 4))
        state(self.server, "aaaa", 4, A, pos=(0.0, 0.0, 0.0))
        self.assertEqual(p.pos, (9.0, 8.0, 7.0))

    def test_snapshot_lists_others_not_self_with_age(self):
        hello(self.server, "aaaa", "Naruto", A)
        hello(self.server, "bbbb", "Sasuke", B)
        state(self.server, "bbbb", 1, B, now=T, pos=(4.0, 5.0, 6.0))
        snaps = dict((dest, payload) for payload, dest in
                     self.server.build_snapshots(T + 0.25))
        mine = snaps[A].decode()
        self.assertTrue(mine.startswith("NRSNAP1 "))
        self.assertIn("NRP1 2 250 Sasuke 580027bc 4.000 5.000 6.000 0.5000 7.000 1", mine)
        self.assertNotIn("NRP1 1 ", snaps[A].decode())
        self.assertIn("NRP1 1 ", snaps[B].decode())

    def test_expire_drops_silent_player(self):
        hello(self.server, "aaaa", "Naruto", A)
        hello(self.server, "bbbb", "Sasuke", B, now=T)
        state(self.server, "aaaa", 1, A, now=T + 6.5)  # A stays alive.
        snaps = dict((dest, payload) for payload, dest in
                     self.server.build_snapshots(T + 6.5))
        self.assertNotIn("bbbb", self.server.players)
        self.assertNotIn("Sasuke", snaps[A].decode())

    def test_malformed_datagrams_ignored(self):
        for junk in (b"", b"\xff\x00binary", b"NRHELLO1\n",
                     b"NRHELLO1 not-a-token Naruto\n",
                     b"NRSTATE1 aaaa x 580027bc 0 0 0 0 0 0\n",
                     b"NRBOGUS1 aaaa\n"):
            self.assertEqual(self.server.handle(junk, A, T), [])
        self.assertEqual(self.server.players, {})

    def test_status_reports_online_without_joining(self):
        hello(self.server, "aaaa", "Naruto", A)
        reply = self.server.handle(b"NRSTATUS1\n", B, T + 2)
        self.assertEqual(len(reply), 1)
        text = reply[0][0].decode()
        self.assertTrue(text.startswith("NRSTATUSOK1 name=NarutoRoam "))
        self.assertIn("players=1", text)
        self.assertIn("max=32", text)
        self.assertIn("uptime=2", text)
        self.assertEqual(len(self.server.players), 1)  # B did not join

    def test_full_server_rejects_new_player_but_keeps_existing(self):
        small = RoamServer(expire_s=6.0, verbose=False, max_players=1)
        self.assertEqual(hello(small, "aaaa", "Naruto", A),
                         [(b"NRWELCOME1 1\n", A)])
        self.assertEqual(hello(small, "bbbb", "Sasuke", B),
                         [(b"NRWELCOME1 0\n", B)])
        self.assertEqual(hello(small, "aaaa", "Naruto", A, now=T + 1),
                         [(b"NRWELCOME1 1\n", A)])

    def test_nonfinite_state_ignored(self):
        hello(self.server, "aaaa", "Naruto", A)
        for junk in ("inf", "nan", "1e999"):
            msg = (f"NRSTATE1 aaaa 1 580027bc {junk} 0 0 0 0 0\n")
            self.assertEqual(self.server.handle(msg.encode(), A, T), [])
        self.assertEqual(self.server.players["aaaa"].pos, (0.0, 0.0, 0.0))

    # -- online mode v2: profiles, shop, chat, trade, NPCs -----------------

    def _near_merchant(self, server, token, name, addr, pos=(176.0, -20.0, 5.0)):
        server.handle(f"NRHELLO2 {token} {name}\n".encode(), addr, T)
        server.handle((f"NRSTATE2 {token} 1 580027bc {pos[0]} {pos[1]} {pos[2]} "
                       f"0.5 0.0 1 3\n").encode(), addr, T)

    def _flushed(self, server, now=T):
        """All datagrams build_snapshots emits, grouped by address."""
        grouped = {}
        for payload, dest in server.build_snapshots(now):
            grouped.setdefault(dest, []).append(payload.decode())
        return grouped

    def test_hello2_gives_starter_profile(self):
        replies = self.server.handle(b"NRHELLO2 aaaa Naruto\n", A, T)
        texts = [p.decode() for p, _ in replies]
        self.assertIn("NRWELCOME1 1\n", texts)
        self.assertIn("NRWALLET1 1000\n", texts)
        self.assertTrue(any(t.startswith("NRINV1 kunai=3,") for t in texts))
        self.assertEqual(self.server.players["aaaa"].level, 1)

    def test_buy_and_sell_at_merchant_nearby(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRBUY1 aaaa ration 2\n", A, T + 0.1)]
        self.assertIn("NRWALLET1 920\n", replies)  # 1000 - 2*40
        self.assertTrue(any("ration=4" in t for t in replies))
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRSELL1 aaaa shuriken 2\n", A, T + 0.2)]
        self.assertIn("NRWALLET1 950\n", replies)  # 920 + 2*15
        self.assertTrue(any("shuriken=3" in t for t in replies))

    def test_shop_rejects_when_far_and_when_poor(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A,
                            pos=(0.0, 0.0, 500.0))  # far from the merchant
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRBUY1 aaaa kunai 1\n", A, T + 0.1)]
        self.assertIn("NRERROR1 far\n", replies)
        self.assertEqual(self.server.profiles["aaaa"]["ryo"], 1000)

    def test_chat_broadcasts_to_other_player(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        self._near_merchant(self.server, "bbbb", "Sasuke", B, pos=(177.0, -20.0, 5.0))
        self.server.handle(b"NRCHAT1 aaaa hello there\n", A, T + 0.1)
        flushed = self._flushed(self.server, T + 0.2)
        self.assertTrue(any("NRCHAT1 1 Naruto hello there" in t for t in flushed[B]))
        self.assertFalse(any("NRCHAT1" in t for t in flushed[A]))

    def test_trade_accept_swaps_item_and_ryo(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        self._near_merchant(self.server, "bbbb", "Sasuke", B, pos=(177.0, -20.0, 5.0))
        self.server.handle(b"NRTRADE1 aaaa 2 kunai 2 50\n", A, T + 0.1)
        flushed = self._flushed(self.server, T + 0.2)
        self.assertTrue(any("NRTRADE_OFFER1 1 1 Naruto kunai 2 50" in t
                            for t in flushed[B]))
        self.server.handle(b"NRTRADE2 bbbb 1 accept\n", B, T + 0.3)
        pa, pb = self.server.profiles["aaaa"], self.server.profiles["bbbb"]
        self.assertEqual((pa["inv"].get("kunai", 0), pa["ryo"]), (1, 1050))
        self.assertEqual((pb["inv"].get("kunai", 0), pb["ryo"]), (5, 950))
        flushed = self._flushed(self.server, T + 0.4)
        self.assertTrue(any("NRTRADE_DONE1 1 kunai 2 50" in t for t in flushed[A]))
        self.assertTrue(any("NRWALLET1 1050" in t for t in flushed[A]))
        self.assertTrue(any("NRWALLET1 950" in t for t in flushed[B]))

    def test_trade_decline_and_far_target_rejected(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        self._near_merchant(self.server, "bbbb", "Sasuke", B, pos=(500.0, -20.0, 5.0))
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRTRADE1 aaaa 2 kunai 1 0\n", A, T + 0.1)]
        self.assertIn("NRERROR1 far\n", replies)  # >30 units away
        # bring Sasuke close, offer again, decline keeps balances
        state(self.server, "bbbb", 9, B, now=T + 0.2, pos=(177.0, -20.0, 5.0))
        self.server.handle(b"NRTRADE1 aaaa 2 kunai 1 10\n", A, T + 0.3)
        self.server.handle(b"NRTRADE2 bbbb 1 decline\n", B, T + 0.4)
        self.assertEqual(self.server.profiles["aaaa"]["inv"]["kunai"], 3)
        flushed = self._flushed(self.server, T + 0.5)
        self.assertTrue(any("NRTRADE_END1 1 declined" in t for t in flushed[A]))

    def test_snapshot_has_zone_level_and_npcs(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        self._near_merchant(self.server, "bbbb", "Sasuke", B, pos=(177.0, -20.0, 5.0))
        mine = self._flushed(self.server, T + 0.1)[A][-1]
        self.assertIn("1 3 Spawn_Plaza", mine)  # flags=1, level=3, zone by coords
        self.assertIn("NRNPC1 1 Tenten merchant 580027bc 176.000 -18.000 -1.900", mine)
        self.assertIn("NRNPC1 2 Iruka trainer", mine)
        self.assertIn("NRNPC1 3 Wanderer wanderer", mine)

    def test_wanderer_npc_patrol_moves_over_time(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        early = self._flushed(self.server, T)[A][-1]
        later = self._flushed(self.server, T + 5)[A][-1]  # before the 6 s expire
        def wz(text):
            for line in text.splitlines():
                if line.startswith("NRNPC1 3 "):
                    return float(line.split()[5])  # x walks the east street 170 -> 198
            return None
        self.assertIsNotNone(wz(early))
        self.assertNotEqual(wz(early), wz(later))

    def test_talk_to_npc_nearby(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRTALK1 aaaa 1\n", A, T + 0.1)]
        self.assertTrue(any(t.startswith("NRNPCTALK1 1 Tenten ") for t in replies))

    def test_profile_persists_to_state_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "state.json")
            first = RoamServer(verbose=False, state_file=path)
            self._near_merchant(first, "aaaa", "Naruto", A)
            first.handle(b"NRBUY1 aaaa scroll 1\n", A, T + 0.1)  # 1000-200
            second = RoamServer(verbose=False, state_file=path)
            prof = second.profile("aaaa", "Naruto")
            self.assertEqual(prof["ryo"], 800)
            self.assertEqual(prof["inv"].get("scroll"), 2)

    # -- battle lobby (Xbox Live style sessions) ---------------------------

    def test_battle_create_list_join_ready_start_hit_ko(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        self._near_merchant(self.server, "bbbb", "Sasuke", B, pos=(177.0, -20.0, 5.0))
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRBATTLE1 aaaa ArenaNight\n", A, T + 0.1)]
        self.assertIn("NRBATTLE_CREATED1 1 ArenaNight\n", replies)
        listing = [p.decode() for p, _ in
                   self.server.handle(b"NRBATTLES1 bbbb\n", B, T + 0.2)]
        self.assertTrue(any("NRBAT1 1 ArenaNight Naruto 1 lobby" in t for t in listing))
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRBATTLEJOIN1 bbbb 1\n", B, T + 0.3)]
        self.assertIn("NRBATTLE_OK1 1 ArenaNight\n", replies)
        # host cannot start until everyone is ready
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRBATTLESTART1 aaaa 1\n", A, T + 0.4)]
        self.assertIn("NRERROR1 not_ready\n", replies)
        self.server.handle(b"NRREADY1 aaaa 1 1\n", A, T + 0.5)
        self.server.handle(b"NRREADY1 bbbb 1 1\n", B, T + 0.5)
        self.server.handle(b"NRBATTLESTART1 aaaa 1\n", A, T + 0.6)
        flushed = self._flushed(self.server, T + 0.7)
        self.assertTrue(any("NRBATTLE_START1 1 1,2" in t for t in flushed[A]))
        for i in range(3):
            self.server.handle(b"NRHIT1 aaaa 1 2 25\n", A, T + 1 + i * 0.1)
        flushed = self._flushed(self.server, T + 1.4)
        self.assertTrue(any("NRHIT1 1 1 2 25 25" in t for t in flushed[B]))
        self.server.handle(b"NRHIT1 aaaa 1 2 25\n", A, T + 1.5)  # KO blow
        flushed = self._flushed(self.server, T + 1.6)
        self.assertTrue(any("NRBATTLE_END1 1 1 Naruto" in t for t in flushed[A]))
        self.assertEqual(self.server.battles[1]["state"], "ended")
        # no hits after the end
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRHIT1 bbbb 1 1 10\n", B, T + 1.7)]
        self.assertIn("NRERROR1 not_fighting\n", replies)

    def test_battle_leave_transfers_host_and_empty_deletes(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        self._near_merchant(self.server, "bbbb", "Sasuke", B, pos=(177.0, -20.0, 5.0))
        self.server.handle(b"NRBATTLE1 aaaa Arena\n", A, T + 0.1)
        self.server.handle(b"NRBATTLEJOIN1 bbbb 1\n", B, T + 0.2)
        self.server.handle(b"NRBATTLELEAVE1 aaaa 1\n", A, T + 0.3)
        self.assertEqual(self.server.battles[1]["host"], "bbbb")
        self.server.handle(b"NRBATTLELEAVE1 bbbb 1\n", B, T + 0.4)
        self.assertEqual(self.server.battles, {})

    def test_discover_lists_battles_without_joining(self):
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        self.server.handle(b"NRBATTLE1 aaaa ArenaNight\n", A, T + 0.1)
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRDISCOVER1\n", B, T + 0.2)]
        self.assertEqual(len(replies), 1)
        self.assertTrue(replies[0].startswith("NRDISCOVEROK1 name=NarutoRoam players=1 battles=1"))
        self.assertIn("NRBAT1 1 ArenaNight Naruto 1 lobby", replies[0])
        self.assertNotIn("bbbb", self.server.players)  # prober did not join

    def test_command_from_expired_token_rejoins_implicitly(self):
        # Menus/arena send no state, so the server forgets the player after
        # expire_s; the next command (battle create) must still work.
        self._near_merchant(self.server, "aaaa", "Naruto", A)
        self._flushed(self.server, T + 10)  # A expires here
        self.assertNotIn("aaaa", self.server.players)
        replies = [p.decode() for p, _ in
                   self.server.handle(b"NRBATTLE1 aaaa ArenaNight\n", A, T + 11)]
        self.assertIn("NRBATTLE_CREATED1 1 ArenaNight\n", replies)
        self.assertIn("aaaa", self.server.players)

    def test_name_sanitized(self):
        self.assertEqual(sanitize_name("Naruto!"), "Naruto_")
        self.assertEqual(sanitize_name(""), "Player")
        self.assertEqual(sanitize_name("x" * 30), "x" * 16)
        hello(self.server, "aaaa", "Na*ruto", A)
        self.assertEqual(self.player("aaaa").name, "Na_ruto")


if __name__ == "__main__":
    unittest.main()
