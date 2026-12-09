// Network free-roam mode: presence between peer guests in the same open
// world (not fights). Each client runs the ordinary guest in the free-roam
// world; the host reads its own player object's transform from the
// interpolation tracks (gpu/interpolation/transforms.h), sends it to the
// relay (tools/network/roam_server.py), and receives the other players'
// transforms to place on companion objects of its own world -- for this
// view block only, so the guest logic never sees them. Combat, quests and
// physics stay local to each guest; only presence is shared.

#pragma once

#include <array>
#include <chrono>
#include <cstdint>
#include <deque>
#include <map>
#include <mutex>
#include <string>
#include <vector>

#include <rex/cvar.h>

REXCVAR_DECLARE(bool, roam_network);
REXCVAR_DECLARE(std::string, net_host);
REXCVAR_DECLARE(uint32_t, net_port);
REXCVAR_DECLARE(std::string, net_name);
REXCVAR_DECLARE(uint32_t, net_player_object);
REXCVAR_DECLARE(uint32_t, net_avatar_object);
REXCVAR_DECLARE(bool, net_trace_objects);
REXCVAR_DECLARE(uint32_t, net_level);
REXCVAR_DECLARE(std::string, net_command_file);
REXCVAR_DECLARE(std::string, net_log_file);

namespace roamnet {

struct PlayerState {
  uint32_t id = 0;
  std::string name;
  uint32_t world = 0;
  std::array<float, 3> pos{};
  float yaw = 0.0f;
  float speed = 0.0f;
  uint32_t flags = 0;  // 1 moving, 2 not in a world yet.
  int64_t age_ms = 0;
  uint32_t level = 1;    // v2 tail; 1 for v1 snapshots.
  std::string zone;      // v2 tail: server zone name at the last report.
};

struct NpcState {
  uint32_t id = 0;
  std::string name;
  std::string kind;  // merchant | trainer | wanderer
  uint32_t world = 0;
  std::array<float, 3> pos{};
  float yaw = 0.0f;
  float speed = 0.0f;
  uint32_t flags = 0;
};

// The wire format (tools/network/roam_server.py), pure functions.
std::string FormatHello(const std::string& token, const std::string& name);
std::string FormatState(const std::string& token, uint32_t seq, uint32_t world,
                        const std::array<float, 3>& pos, float yaw, float speed, uint32_t flags);
std::string SanitizeName(const std::string& name);
bool ParseWelcome(const std::string& datagram, uint32_t& id);
bool ParseSnapshot(const std::string& datagram, uint64_t& tick, std::vector<PlayerState>& players);
bool ParseSnapshot(const std::string& datagram, uint64_t& tick,
                   std::vector<PlayerState>& players, std::vector<NpcState>& npcs);
bool ParseTradeOfferId(const std::string& datagram, uint32_t& trade_id);
bool ParseBattleEventId(const std::string& datagram, uint32_t& battle_id);

// Online mode v2 (economy, trade, chat, NPCs): wire formats, pure.
std::string FormatHello2(const std::string& token, const std::string& name);
std::string FormatState2(const std::string& token, uint32_t seq, uint32_t world,
                         const std::array<float, 3>& pos, float yaw, float speed,
                         uint32_t flags, uint32_t level);
std::string FormatProfile(const std::string& token);
std::string FormatChat(const std::string& token, const std::string& text);
std::string FormatTradeOffer(const std::string& token, uint32_t target_id,
                             const std::string& item, uint32_t qty, uint32_t ryo);
std::string FormatTradeReply(const std::string& token, uint32_t trade_id,
                             const std::string& action);
std::string FormatShop(const std::string& token, bool buy, const std::string& item,
                       uint32_t qty);
std::string FormatTalk(const std::string& token, uint32_t npc_id);
// Battle lobby (Xbox Live style sessions), pure wire formats.
std::string FormatBattleCreate(const std::string& token, const std::string& name);
std::string FormatBattleList(const std::string& token);
std::string FormatBattleJoin(const std::string& token, uint32_t battle_id);
std::string FormatBattleLeave(const std::string& token, uint32_t battle_id);
std::string FormatBattleReady(const std::string& token, uint32_t battle_id, bool ready);
std::string FormatBattleStart(const std::string& token, uint32_t battle_id);
std::string FormatBattleHit(const std::string& token, uint32_t battle_id,
                            uint32_t target_id, uint32_t dmg);
// A human command line from the player's command file -> wire datagram.
// Returns "" when the line needs no packet; `note` then explains (help text,
// errors). `pending_trade` is the last offer this client received (0 = none).
std::string TranslateCommand(const std::string& line, const std::string& token,
                             uint32_t pending_trade, std::string& note,
                             uint32_t pending_battle = 0);

// The remote players, with a small interpolation buffer per player
// (sampled 100 ms in the past). Pure: driven by the caller's clock.
class RemotePlayers {
 public:
  void Apply(const PlayerState& state, std::chrono::steady_clock::time_point now);
  void Prune(std::chrono::steady_clock::time_point now, std::chrono::milliseconds max_age);
  // The interpolated state of a player at `at`; false when unknown.
  bool Sample(uint32_t id, std::chrono::steady_clock::time_point at, PlayerState& out) const;
  std::vector<uint32_t> Ids() const;

 private:
  struct Track {
    PlayerState last;
    std::deque<std::pair<std::chrono::steady_clock::time_point, PlayerState>> samples;
  };
  mutable std::mutex mutex_;
  std::map<uint32_t, Track> tracks_;
};

// The session: socket and receive thread. Start is a no-op unless
// roam_network is on; Stop unregisters from the transforms hook.
void Start();
void Stop();
bool Started();
// The player object locked so far (0 when none); for logs and tests.
uint32_t PlayerObject();
uint32_t LocalId();

}  // namespace roamnet
