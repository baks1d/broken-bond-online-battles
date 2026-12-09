// The network free-roam protocol and roster (src/network/roam_net.h):
// wire formats against tools/network/roam_server.py and the 100 ms
// interpolation of the remote players. No sockets, no game.

#include <array>
#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

#include "network/roam_net.h"
#include "gpu/interpolation/transforms.h"

// roam_net.cpp registers with the transforms hook of the game; the test
// links none of it, so the two entry points are inert stubs here.
namespace gpu::interpolation {
void SetViewStartCallback(ViewStartCallback) {}
CameraSample LastCamera() { return {}; }
}  // namespace gpu::interpolation

namespace {
int failures = 0;
void Check(bool ok, const char* what) {
  if (!ok) {
    std::fprintf(stderr, "FAILED: %s\n", what);
    ++failures;
  }
}
bool Near(float a, float b) { return std::fabs(a - b) < 1e-3f; }
}  // namespace

int main() {
  using namespace roamnet;
  using Clock = std::chrono::steady_clock;

  Check(SanitizeName("Naruto!") == "Naruto_", "sanitize punctuation");
  Check(SanitizeName("").empty() == false && SanitizeName("") == "Player", "sanitize empty");
  Check(SanitizeName(std::string(30, 'x')).size() == 16, "sanitize length");
  Check(FormatHello("0123abcd", "Na ruto") == "NRHELLO1 0123abcd Na_ruto\n", "hello format");

  const std::string state = FormatState("0123abcd", 7, 0x580027BC, {1.0f, 2.0f, 3.0f}, 0.5f, 7.0f, 1);
  Check(state == "NRSTATE1 0123abcd 7 580027bc 1.000 2.000 3.000 0.5000 7.000 1\n",
        "state format");

  uint32_t id = 0;
  Check(ParseWelcome("NRWELCOME1 3\n", id) && id == 3, "welcome parse");
  Check(!ParseWelcome("NRWELCOME1\n", id), "welcome rejects empty");

  uint64_t tick = 0;
  std::vector<PlayerState> players;
  const char* snap =
      "NRSNAP1 42 2\n"
      "NRP1 2 12 Sasuke 580027bc 4.000 5.000 6.000 0.5000 7.000 1\n"
      "NRP1 3 40 Sakura 01002e36 -1.500 0.000 2.250 -1.2500 0.000 2\n";
  Check(ParseSnapshot(snap, tick, players) && tick == 42 && players.size() == 2, "snapshot parse");
  Check(players[0].id == 2 && players[0].name == "Sasuke" && players[0].world == 0x580027BC &&
            Near(players[0].pos[0], 4.0f) && Near(players[0].yaw, 0.5f) && players[0].age_ms == 12,
        "snapshot player fields");
  Check(!ParseSnapshot("NRBOGUS1 1 0\n", tick, players), "snapshot rejects other tags");

  // v2 snapshot: level/zone tail on players, NPC lines after them.
  const char* snap2 =
      "NRSNAP1 43 1\n"
      "NRP1 2 12 Sasuke 580027bc 4.000 5.000 6.000 0.5000 7.000 1 5 Spawn_Plaza\n"
      "NRNPC1 1 Tenten merchant 580027bc 176.000 -18.000 -1.900 -1.5708 0.000 0\n"
      "NRNPC1 3 Wanderer wanderer 580027bc 170.000 -16.000 -1.940 1.5708 4.000 0\n";
  std::vector<NpcState> npcs;
  Check(ParseSnapshot(snap2, tick, players, npcs) && players.size() == 1 &&
            npcs.size() == 2,
        "v2 snapshot parses players and npcs");
  Check(players[0].level == 5 && players[0].zone == "Spawn_Plaza", "v2 level/zone tail");
  Check(npcs[0].name == "Tenten" && npcs[0].kind == "merchant" && Near(npcs[0].pos[0], 176.0f),
        "v2 npc fields");
  Check(Near(npcs[1].pos[0], 170.0f) && Near(npcs[1].speed, 4.0f), "v2 wanderer fields");

  // v2 wire formats.
  Check(FormatHello2("0123abcd", "Naruto") == "NRHELLO2 0123abcd Naruto\n", "hello2 format");
  Check(FormatState2("0123abcd", 7, 0x580027BC, {1.0f, 2.0f, 3.0f}, 0.5f, 7.0f, 1, 5) ==
            "NRSTATE2 0123abcd 7 580027bc 1.000 2.000 3.000 0.5000 7.000 1 5\n",
        "state2 format");
  Check(FormatProfile("0123abcd") == "NRPROFILE1 0123abcd\n", "profile format");
  Check(FormatChat("0123abcd", "hello there") == "NRCHAT1 0123abcd hello there\n", "chat format");
  Check(FormatTradeOffer("0123abcd", 2, "kunai", 2, 50) ==
            "NRTRADE1 0123abcd 2 kunai 2 50\n",
        "trade offer format");
  Check(FormatTradeReply("0123abcd", 9, "accept") == "NRTRADE2 0123abcd 9 accept\n",
        "trade reply format");
  Check(FormatShop("0123abcd", true, "ration", 2) == "NRBUY1 0123abcd ration 2\n", "buy format");
  Check(FormatShop("0123abcd", false, "kunai", 1) == "NRSELL1 0123abcd kunai 1\n", "sell format");
  Check(FormatTalk("0123abcd", 1) == "NRTALK1 0123abcd 1\n", "talk format");
  uint32_t offer_tid = 0;
  Check(ParseTradeOfferId("NRTRADE_OFFER1 9 1 Naruto kunai 2 50\n", offer_tid) &&
            offer_tid == 9,
        "trade offer id parse");

  // Human command lines -> wire.
  std::string note;
  Check(TranslateCommand("chat hello there", "tok", 0, note) == "NRCHAT1 tok hello there\n",
        "command chat");
  Check(TranslateCommand("trade 2 kunai 2 50", "tok", 0, note) == "NRTRADE1 tok 2 kunai 2 50\n",
        "command trade");
  Check(TranslateCommand("accept", "tok", 9, note) == "NRTRADE2 tok 9 accept\n",
        "command accept uses pending trade");
  Check(TranslateCommand("accept", "tok", 0, note).empty() && !note.empty(),
        "command accept without pending trade explains");
  Check(TranslateCommand("buy ration 2", "tok", 0, note) == "NRBUY1 tok ration 2\n",
        "command buy");
  Check(TranslateCommand("sell kunai", "tok", 0, note) == "NRSELL1 tok kunai 1\n",
        "command sell defaults qty 1");
  Check(TranslateCommand("talk 3", "tok", 0, note) == "NRTALK1 tok 3\n", "command talk");
  Check(TranslateCommand("profile", "tok", 0, note) == "NRPROFILE1 tok\n", "command profile");
  Check(TranslateCommand("bogus", "tok", 0, note).empty() && note.find("commands:") != std::string::npos,
        "command unknown prints help");

  // Battle lobby wire formats and commands.
  Check(FormatBattleCreate("tok", "ArenaNight") == "NRBATTLE1 tok ArenaNight\n", "battle create format");
  Check(FormatBattleList("tok") == "NRBATTLES1 tok\n", "battle list format");
  Check(FormatBattleJoin("tok", 3) == "NRBATTLEJOIN1 tok 3\n", "battle join format");
  Check(FormatBattleReady("tok", 3, true) == "NRREADY1 tok 3 1\n", "battle ready format");
  Check(FormatBattleStart("tok", 3) == "NRBATTLESTART1 tok 3\n", "battle start format");
  Check(FormatBattleHit("tok", 3, 2, 25) == "NRHIT1 tok 3 2 25\n", "battle hit format");
  uint32_t bid = 0;
  Check(ParseBattleEventId("NRBATTLE_CREATED1 4 Arena\n", bid) && bid == 4, "battle created parse");
  Check(ParseBattleEventId("NRBATTLE_START1 7 1,2\n", bid) && bid == 7, "battle start parse");
  Check(TranslateCommand("battle Arena", "tok", 0, note) == "NRBATTLE1 tok Arena\n",
        "command battle create");
  Check(TranslateCommand("battles", "tok", 0, note) == "NRBATTLES1 tok\n", "command battles list");
  Check(TranslateCommand("join 4", "tok", 0, note) == "NRBATTLEJOIN1 tok 4\n", "command join battle");
  Check(TranslateCommand("ready", "tok", 0, note, 4) == "NRREADY1 tok 4 1",
        "command ready uses current battle");
  Check(TranslateCommand("startbattle", "tok", 0, note, 4) == "NRBATTLESTART1 tok 4\n",
        "command startbattle");
  Check(TranslateCommand("hit 2 25", "tok", 0, note, 4) == "NRHIT1 tok 4 2 25\n",
        "command hit in current battle");
  Check(TranslateCommand("hit 4 2 10", "tok", 0, note) == "NRHIT1 tok 4 2 10\n",
        "command hit with explicit battle");
  Check(TranslateCommand("leave", "tok", 0, note, 4) == "NRBATTLELEAVE1 tok 4\n",
        "command leave battle");

  // Interpolation: linear between the bracketing samples, clamped outside.
  RemotePlayers roster;
  const auto t0 = Clock::now();
  PlayerState a;
  a.id = 2;
  a.pos = {0.0f, 0.0f, 0.0f};
  a.yaw = 0.0f;
  PlayerState b = a;
  b.pos = {10.0f, 0.0f, 20.0f};
  b.yaw = 1.0f;
  roster.Apply(a, t0);
  roster.Apply(b, t0 + std::chrono::milliseconds(100));
  PlayerState out;
  Check(roster.Sample(2, t0 - std::chrono::seconds(1), out) && Near(out.pos[0], 0.0f),
        "sample before first clamps");
  Check(roster.Sample(2, t0 + std::chrono::milliseconds(50), out) && Near(out.pos[0], 5.0f) &&
            Near(out.pos[2], 10.0f) && Near(out.yaw, 0.5f),
        "sample interpolates");
  Check(roster.Sample(2, t0 + std::chrono::seconds(5), out) && Near(out.pos[0], 10.0f),
        "sample after last clamps");
  Check(!roster.Sample(9, t0, out), "unknown player");
  Check(roster.Ids() == std::vector<uint32_t>{2}, "roster ids");
  roster.Prune(t0 + std::chrono::seconds(5), std::chrono::seconds(6));
  Check(roster.Sample(2, t0, out), "not pruned within max age");
  roster.Prune(t0 + std::chrono::seconds(20), std::chrono::seconds(6));
  Check(!roster.Sample(2, t0, out), "pruned after max age");

  std::printf("%s\n", failures ? "roam_net_test FAILED" : "roam_net_test OK");
  return failures ? 1 : 0;
}
