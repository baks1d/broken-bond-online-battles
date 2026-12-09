// Network free-roam mode (roam_net.h): the UDP session of one guest.

#include "network/roam_net.h"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <map>
#include <memory>
#include <sstream>
#include <string_view>
#include <thread>

#include <rex/logging.h>

#include "gpu/common/title_loading.h"
#include "gpu/interpolation/transforms.h"

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <netdb.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

REXCVAR_DEFINE_BOOL(roam_network, false, "broken_bond/Network",
                    "Join the network free-roam session (presence only; no fights)")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_STRING(net_host, "127.0.0.1", "broken_bond/Network", "Free-roam relay host")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_UINT32(net_port, 7777, "broken_bond/Network", "Free-roam relay UDP port")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_STRING(net_name, "Player", "broken_bond/Network", "Player name in the session")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_UINT32(net_player_object, 0, "broken_bond/Network",
                      "Guest address of the local player object; 0 locks it automatically")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_UINT32(net_avatar_object, 0, "broken_bond/Network",
                      "Guest address of the companion shown as the first remote player; 0 picks one")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_BOOL(net_trace_objects, false, "broken_bond/Network",
                    "Log the mounted skinned objects (player identification evidence)");
REXCVAR_DEFINE_UINT32(net_level, 1, "broken_bond/Network", "Level reported to the online server")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_STRING(net_command_file, "", "broken_bond/Network",
                      "File with online commands to send (one per line; empty = net_commands_<name>.txt)")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_STRING(net_log_file, "", "broken_bond/Network",
                      "File receiving chat/trade/shop events (empty = net_log_<name>.txt)")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

namespace roamnet {
namespace {

using Clock = std::chrono::steady_clock;

std::string HexToken() {
  uint64_t x = uint64_t(Clock::now().time_since_epoch().count()) * 0x9E3779B97F4A7C15ull;
#ifdef _WIN32
  x ^= uint64_t(GetCurrentProcessId()) << 32;
#endif
  x ^= x >> 29;
  x *= 0xBF58476D1CE4E5B9ull;
  x ^= x >> 32;
  char buf[32];
  std::snprintf(buf, sizeof(buf), "%08x%08x", uint32_t(x >> 32), uint32_t(x));
  return buf;
}

#ifdef _WIN32
using SocketFd = SOCKET;
constexpr SocketFd kInvalidSocket = INVALID_SOCKET;
#else
using SocketFd = int;
constexpr SocketFd kInvalidSocket = -1;
#endif

void CloseSocket(SocketFd fd) {
#ifdef _WIN32
  closesocket(fd);
#else
  close(fd);
#endif
}

struct Client {
  SocketFd fd = kInvalidSocket;
  sockaddr_storage addr{};
  socklen_t addrlen = 0;
  std::string token;
  std::string name;
  std::atomic<uint32_t> local_id{0};
  uint32_t seq = 0;
  std::atomic<bool> running{false};
  std::thread thread;
  RemotePlayers remotes;
  RemotePlayers npcs;
  std::string command_file;
  std::string log_file;
  std::mutex log_mutex;
  uint64_t command_offset = 0;
  std::atomic<uint32_t> pending_trade{0};
  std::atomic<uint32_t> last_battle{0};
  std::string roster_sig;  // last roster line written to the net log

  bool Send(const std::string& text) {
    if (fd == kInvalidSocket) return false;
    const int sent = sendto(fd, text.data(), int(text.size()), 0,
                            reinterpret_cast<const sockaddr*>(&addr), addrlen);
    return sent >= 0;
  }
};

std::unique_ptr<Client> client;
std::atomic<uint32_t> locked_player{0};

bool RecvReady(SocketFd fd, int timeout_ms) {
  fd_set set;
  FD_ZERO(&set);
  FD_SET(fd, &set);
  timeval tv{};
  tv.tv_sec = timeout_ms / 1000;
  tv.tv_usec = (timeout_ms % 1000) * 1000;
  return select(int(fd) + 1, &set, nullptr, nullptr, &tv) > 0;
}

void AppendNetLog(Client* self, const std::string& line) {
  if (self->log_file.empty()) return;
  std::lock_guard lock(self->log_mutex);
  std::ofstream out(self->log_file, std::ios::app);
  if (out) out << line << "\n";
}

void PollCommands(Client* self) {
  if (self->command_file.empty()) return;
  std::ifstream in(self->command_file, std::ios::binary | std::ios::ate);
  if (!in) return;
  const std::streamoff size = in.tellg();
  if (size < 0) return;
  if (uint64_t(size) < self->command_offset) self->command_offset = 0;
  if (uint64_t(size) == self->command_offset) return;
  in.seekg(std::streamoff(self->command_offset));
  std::string line;
  while (std::getline(in, line)) {
    self->command_offset = uint64_t(in.tellg());
    if (!line.empty() && line.back() == '\r') line.pop_back();
    const auto first = line.find_first_not_of(" \t");
    if (first == std::string::npos || line[first] == '#') continue;
    std::string note;
    const std::string wire = TranslateCommand(line, self->token,
                                              self->pending_trade.load(), note,
                                              self->last_battle.load());
    if (!wire.empty()) {
      self->Send(wire);
      AppendNetLog(self, "> " + line);
    }
    if (!note.empty()) {
      std::istringstream notes(note);
      std::string part;
      while (std::getline(notes, part)) AppendNetLog(self, "! " + part);
    }
  }
}

void RecvLoop(Client* self) {
  auto last_hello = Clock::now() - std::chrono::seconds(3);
  auto last_commands = Clock::now();
  std::vector<char> buf(65536);
  while (self->running.load()) {
    const auto now = Clock::now();
    if (!self->local_id.load() && now - last_hello >= std::chrono::seconds(2)) {
      self->Send(FormatHello(self->token, self->name));
      self->Send(FormatHello2(self->token, self->name));  // v2: ignored by v1 relays
      last_hello = now;
    }
    if (now - last_commands >= std::chrono::milliseconds(250)) {
      PollCommands(self);
      last_commands = now;
    }
    if (!RecvReady(self->fd, 100)) continue;
#ifndef _WIN32
    const ssize_t got = recv(self->fd, buf.data(), buf.size(), 0);
#else
    const int got = recv(self->fd, buf.data(), int(buf.size()), 0);
#endif
    if (got <= 0) continue;
    const std::string datagram(buf.data(), size_t(got));
    uint32_t id = 0;
    if (ParseWelcome(datagram, id)) {
      if (self->local_id.exchange(id) != id)
        REXLOG_INFO("[roam-net] joined the free-roam session as player {}", id);
      AppendNetLog(self, datagram.substr(0, datagram.find('\n')));
      continue;
    }
    uint64_t tick = 0;
    std::vector<PlayerState> players;
    std::vector<NpcState> npcs;
    if (ParseSnapshot(datagram, tick, players, npcs)) {
      const auto at = Clock::now();
      for (const PlayerState& p : players) self->remotes.Apply(p, at);
      for (const NpcState& n : npcs) {
        PlayerState as_player;
        as_player.id = 1000000 + n.id;  // NPC ids live beside player ids
        as_player.name = n.name;
        as_player.world = n.world;
        as_player.pos = n.pos;
        as_player.yaw = n.yaw;
        as_player.speed = n.speed;
        as_player.flags = n.flags;
        self->npcs.Apply(as_player, at);
      }
      std::string sig = "roster:";
      for (const PlayerState& p : players)
        sig += " " + std::to_string(p.id) + "=" + p.name + "@" +
               (p.zone.empty() ? "?" : p.zone) + "(lv" + std::to_string(p.level) + ")";
      for (const NpcState& n : npcs)
        sig += " npc" + std::to_string(n.id) + "=" + n.name + "(" + n.kind + ")";
      if (sig != self->roster_sig) {
        self->roster_sig = sig;
        AppendNetLog(self, sig);
      }
      continue;
    }
    // Online v2 events: chat, trade, wallet/inventory, NPC talk, errors.
    {
      uint32_t offer = 0;
      if (ParseTradeOfferId(datagram, offer)) self->pending_trade.store(offer);
      uint32_t battle = 0;
      if (ParseBattleEventId(datagram, battle)) self->last_battle.store(battle);
      std::istringstream lines(datagram);
      std::string line;
      while (std::getline(lines, line)) {
        if (line.rfind("NR", 0) == 0 && !line.empty()) {
          REXLOG_INFO("[roam-net] {}", line);
          AppendNetLog(self, line);
        }
      }
    }
  }
}

// Facing of an engine matrix: the third rotation row (+32..+40 bytes of
// the matrix) is the object's forward in the world's axes; the yaw reads
// atan2(x, z) of it. (The trace log prints all three rows, so this stays
// verifiable against the recorded movement.)
float YawOf(const std::array<float, 16>& m) { return std::atan2(m[8], m[10]); }

float Distance(const std::array<float, 3>& a, const std::array<float, 3>& b) {
  const float dx = a[0] - b[0], dy = a[1] - b[1], dz = a[2] - b[2];
  return std::sqrt(dx * dx + dy * dy + dz * dz);
}

struct Session {
  std::map<uint32_t, std::array<float, 3>> prev_pos;
  std::map<uint32_t, float> path;      // Distance walked, per skinned object.
  std::map<uint32_t, float> speed;     // Units per second at the last sample.
  // Distance to the camera per skinned object (Welford): the follow
  // camera keeps the player at a nearly constant offset, while the
  // companions trailing it vary several times more (measured live:
  // std 0.23 for the player against 0.70/0.93 for the companions).
  struct CamStat {
    double mean = 0.0, m2 = 0.0;
    uint64_t n = 0, moving = 0;
    Clock::time_point last_seen{};
  };
  std::map<uint32_t, CamStat> cam_stats;
  // Alone-onset score per skinned object: starts of running while every
  // other character near the camera stands still. The player answers the
  // stick at once; the companions react a beat later (or warp), so the
  // player accumulates the onsets.
  std::map<uint32_t, uint32_t> onsets;
  Clock::time_point prev;
  Clock::time_point send_next{};
  Clock::time_point trace_next{};
  Clock::time_point locked_absent_since{};
  uint32_t world = 0;
};

Session session;

// The transforms view-start callback (main thread).
void OnViewStart(uint8_t* /*base*/, const std::vector<gpu::interpolation::ObjectSample>& samples,
                 std::vector<gpu::interpolation::RemoteOverride>& overrides) {
  if (!client) return;
  const auto now = Clock::now();
  const float dt = session.prev.time_since_epoch().count() ? 
      std::chrono::duration<float>(now - session.prev).count() : 0.0f;
  const uint32_t world = gpu::WorldKey();

  // Per-object speed and walked path (skinned objects are the characters).
  const std::map<uint32_t, float> prev_speeds = session.speed;
  std::map<uint32_t, const gpu::interpolation::ObjectSample*> by_object;
  for (const auto& s : samples) {
    by_object[s.object] = &s;
    const std::array<float, 3> pos{s.values[12], s.values[13], s.values[14]};
    const auto it = session.prev_pos.find(s.object);
    if (it != session.prev_pos.end() && dt > 0.0f) {
      const float step = Distance(it->second, pos);
      session.speed[s.object] = step / dt;
      if (s.skinned) session.path[s.object] += step;
    } else {
      session.speed[s.object] = 0.0f;
    }
    it == session.prev_pos.end() ? session.prev_pos[s.object] = pos : it->second = pos;
  }
  session.prev = now;
  if (world != session.world) {
    session.world = world;
    REXLOG_INFO("[roam-net] world {:08x}", world);
  }

  // Camera-distance statistics per skinned object (see Session). The
  // camera entry's translation is the eye position; the player's offset
  // from it barely varies while it runs.
  const auto cam = gpu::interpolation::LastCamera();
  if (cam.valid) {
    const std::array<float, 3> cam_pos{cam.values[12], cam.values[13], cam.values[14]};
    for (const auto& [object, sample] : by_object) {
      if (!sample->skinned) continue;
      const std::array<float, 3> pos{sample->values[12], sample->values[13], sample->values[14]};
      Session::CamStat& stat = session.cam_stats[object];
      const double d = Distance(cam_pos, pos);
      ++stat.n;
      const double delta = d - stat.mean;
      stat.mean += delta / double(stat.n);
      stat.m2 += delta * (d - stat.mean);
      if (session.speed.count(object) && session.speed[object] > 1.0f) ++stat.moving;
      stat.last_seen = now;
    }
  }
  for (auto it = session.cam_stats.begin(); it != session.cam_stats.end();) {
    it = now - it->second.last_seen > std::chrono::seconds(5) ? session.cam_stats.erase(it)
                                                              : std::next(it);
  }

  // The local player: the object named on the command line, else the
  // skinned object the follow camera holds steadiest while it runs.
  // Locked until the object leaves the world for a few seconds (area
  // streaming rebuilds the characters at new addresses).
  const uint32_t named = REXCVAR_GET(net_player_object);
  uint32_t player = named ? named : locked_player.load();
  const bool player_present = player && by_object.count(player);
  if (named) {
    if (player_present) locked_player.store(named);
  } else if (player && !player_present) {
    if (session.locked_absent_since.time_since_epoch().count() == 0)
      session.locked_absent_since = now;
    if (now - session.locked_absent_since > std::chrono::seconds(3)) {
      REXLOG_INFO("[roam-net] player object {:08x} left the world; identification reset", player);
      locked_player.store(0);
      player = 0;
    }
  }
  // Alone onsets (see Session): a character that starts running while
  // every other character near the camera was standing still.
  {
    std::vector<uint32_t> near_objects;
    for (const auto& [object, sample] : by_object) {
      if (!sample->skinned) continue;
      const auto stat = session.cam_stats.find(object);
      if (stat != session.cam_stats.end() && stat->second.mean < 12.0)
        near_objects.push_back(object);
    }
    for (const uint32_t object : near_objects) {
      const float before = prev_speeds.count(object) ? prev_speeds.at(object) : 0.0f;
      const float now_speed = session.speed.count(object) ? session.speed[object] : 0.0f;
      if (before >= 0.5f || now_speed <= 2.0f) continue;
      bool alone = true;
      for (const uint32_t other : near_objects) {
        if (other != object && prev_speeds.count(other) && prev_speeds.at(other) >= 0.5f) {
          alone = false;
          break;
        }
      }
      if (alone) ++session.onsets[object];
    }
  }
  if (!player) {
    uint32_t best = 0, second = 0;
    for (const auto& [object, count] : session.onsets) {
      if (!by_object.count(object)) continue;
      if (!best || count > session.onsets[best]) {
        second = best;
        best = object;
      } else if (!second || count > session.onsets[second]) {
        second = object;
      }
    }
    const uint32_t best_count = best ? session.onsets[best] : 0;
    const uint32_t second_count = second ? session.onsets[second] : 0;
    if (best && best_count >= 3 && best_count > second_count + 1) {
      locked_player.store(best);
      player = best;
      session.locked_absent_since = {};
      REXLOG_INFO("[roam-net] player object {:08x} ({} alone onsets, next {})",
                  best, best_count, second_count);
    }
  }
  if (player_present) session.locked_absent_since = {};

  // Trace: the evidence to check the identification and the facing.
  if (REXCVAR_GET(net_trace_objects) && now >= session.trace_next) {
    session.trace_next = now + std::chrono::milliseconds(500);
    const auto cam = gpu::interpolation::LastCamera();
    if (cam.valid)
      REXLOG_INFO("[roam-net-trace] cam entry={:08x} pos={:.3f},{:.3f},{:.3f} "
                  "r0={:.3f},{:.3f},{:.3f} r2={:.3f},{:.3f},{:.3f}",
                  cam.entry, cam.values[12], cam.values[13], cam.values[14],
                  cam.values[0], cam.values[1], cam.values[2],
                  cam.values[8], cam.values[9], cam.values[10]);
    std::vector<const gpu::interpolation::ObjectSample*> sorted;
    for (const auto& s : samples)
      if (s.skinned) sorted.push_back(&s);
    std::sort(sorted.begin(), sorted.end(),
              [](const auto* a, const auto* b) { return a->object < b->object; });
    for (const auto* s : sorted) {
      const auto it = session.speed.find(s->object);
      const auto stat = session.cam_stats.find(s->object);
      const double cam_std = stat != session.cam_stats.end() && stat->second.n
                                 ? std::sqrt(stat->second.m2 / double(stat->second.n))
                                 : 0.0;
      REXLOG_INFO("[roam-net-trace] obj={:08x} root={:08x} mat={:08x} pos={:.3f},{:.3f},{:.3f} "
                  "speed={:.2f} path={:.1f} camdist={:.2f}+-{:.2f} onsets={} r0={:.3f},{:.3f},{:.3f} "
                  "r1={:.3f},{:.3f},{:.3f} r2={:.3f},{:.3f},{:.3f}{}",
                  s->object, s->root, s->matrix, s->values[12], s->values[13], s->values[14],
                  it == session.speed.end() ? 0.0f : it->second,
                  session.path.count(s->object) ? session.path[s->object] : 0.0f,
                  stat == session.cam_stats.end() ? 0.0 : stat->second.mean, cam_std,
                  session.onsets.count(s->object) ? session.onsets[s->object] : 0u,
                  s->values[0], s->values[1], s->values[2], s->values[4], s->values[5],
                  s->values[6], s->values[8], s->values[9], s->values[10],
                  s->object == player ? " PLAYER" : "");
    }
  }

  // Own state, 20 Hz.
  if (now >= session.send_next) {
    session.send_next = now + std::chrono::milliseconds(50);
    std::array<float, 3> pos{};
    float yaw = 0.0f, speed = 0.0f;
    uint32_t flags = 2;  // Not in a world with an identified player yet.
    if (player && by_object.count(player)) {
      const auto& s = *by_object[player];
      pos = {s.values[12], s.values[13], s.values[14]};
      yaw = YawOf(s.values);
      speed = session.speed.count(player) ? session.speed[player] : 0.0f;
      flags = speed > 0.5f ? 1u : 0u;
    }
    client->Send(FormatState2(client->token, client->seq++, world, pos, yaw, speed, flags,
                              REXCVAR_GET(net_level)));
  }

  // Remote players on companion objects of this world, 100 ms behind.
  // The world key is the last streamed sector, which two clients load at
  // different moments, so the gate is the identified player and a sane
  // distance instead: avatars are the skinned characters near the local
  // player (the companions in formation), nearest first.
  client->remotes.Prune(now, std::chrono::seconds(6));
  client->npcs.Prune(now, std::chrono::seconds(6));
  const auto at = now - std::chrono::milliseconds(100);
  std::array<float, 3> player_pos{};
  const bool have_player = player && by_object.count(player);
  if (have_player) {
    const auto& s = *by_object[player];
    player_pos = {s.values[12], s.values[13], s.values[14]};
  }
  std::vector<uint32_t> candidates;
  if (have_player) {
    std::vector<std::pair<float, uint32_t>> nearby;
    for (const auto& s : samples) {
      if (!s.skinned || s.object == player) continue;
      const std::array<float, 3> pos{s.values[12], s.values[13], s.values[14]};
      const float d = Distance(player_pos, pos);
      if (d < 15.0f) nearby.emplace_back(d, s.object);
    }
    std::sort(nearby.begin(), nearby.end());
    for (const auto& [d, object] : nearby) candidates.push_back(object);
  }
  const uint32_t named_avatar = REXCVAR_GET(net_avatar_object);
  size_t used = 0;
  // Players first (the named avatar slot is theirs), server NPCs after:
  // both take companion objects nearest the local player, in order.
  auto place_roster = [&](RemotePlayers& roster, bool allow_named) {
    for (const uint32_t id : roster.Ids()) {
      PlayerState remote;
      if (!roster.Sample(id, at, remote)) continue;
      if (!have_player || (remote.flags & 2u) || remote.world == 0) continue;
      if (Distance(player_pos, remote.pos) > 20000.0f) continue;
      uint32_t avatar = 0;
      if (allow_named && named_avatar && used == 0 && by_object.count(named_avatar) &&
          named_avatar != player) {
        avatar = named_avatar;
      } else {
        while (used < candidates.size() && candidates[used] == named_avatar) ++used;
        if (used >= candidates.size()) break;
        avatar = candidates[used];
      }
      ++used;
      gpu::interpolation::RemoteOverride override;
      override.object = avatar;
      override.position = remote.pos;
      overrides.push_back(override);
    }
  };
  place_roster(client->remotes, true);
  place_roster(client->npcs, false);
  static Clock::time_point override_log_next{};
  if (!overrides.empty() && now >= override_log_next) {
    override_log_next = now + std::chrono::seconds(5);
    for (const auto& o : overrides)
      REXLOG_INFO("[roam-net] remote player on object {:08x} at {:.2f},{:.2f},{:.2f}",
                  o.object, o.position[0], o.position[1], o.position[2]);
  }
  // Solo by default: a companion with no remote player on it is hidden
  // under the ground for this view block (its logic is untouched; the
  // place comes back in Restore). Remote players appear nearby by
  // taking the companions' places, nearest first.
  if (have_player) {
    std::vector<uint32_t> assigned;
    for (const auto& o : overrides) assigned.push_back(o.object);
    for (const uint32_t candidate : candidates) {
      if (std::find(assigned.begin(), assigned.end(), candidate) != assigned.end()) continue;
      gpu::interpolation::RemoteOverride hide;
      hide.object = candidate;
      hide.position = {player_pos[0], player_pos[1], player_pos[2] - 500.0f};
      overrides.push_back(hide);
    }
  }
}

}  // namespace

std::string SanitizeName(const std::string& name) {
  std::string out;
  for (const char c : name) {
    const bool ok = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                    (c >= '0' && c <= '9') || c == '_' || c == '-';
    out.push_back(ok ? c : '_');
    if (out.size() >= 16) break;
  }
  return out.empty() ? "Player" : out;
}

std::string FormatHello(const std::string& token, const std::string& name) {
  return "NRHELLO1 " + token + " " + SanitizeName(name) + "\n";
}

std::string FormatState(const std::string& token, uint32_t seq, uint32_t world,
                        const std::array<float, 3>& pos, float yaw, float speed, uint32_t flags) {
  char buf[256];
  std::snprintf(buf, sizeof(buf), "NRSTATE1 %s %u %08x %.3f %.3f %.3f %.4f %.3f %u\n",
                token.c_str(), seq, world, pos[0], pos[1], pos[2], yaw, speed, flags);
  return buf;
}

bool ParseWelcome(const std::string& datagram, uint32_t& id) {
  static constexpr std::string_view kTag = "NRWELCOME1 ";
  if (!datagram.starts_with(kTag)) return false;
  char* end = nullptr;
  const unsigned long value = std::strtoul(datagram.c_str() + kTag.size(), &end, 10);
  if (end == datagram.c_str() + kTag.size()) return false;
  id = uint32_t(value);
  return true;
}

bool ParseSnapshot(const std::string& datagram, uint64_t& tick,
                   std::vector<PlayerState>& players, std::vector<NpcState>& npcs) {
  players.clear();
  npcs.clear();
  std::istringstream lines(datagram);
  std::string line;
  if (!std::getline(lines, line)) return false;
  {
    std::istringstream head(line);
    std::string tag;
    unsigned long long n = 0;
    if (!(head >> tag >> tick >> n) || tag != "NRSNAP1") return false;
  }
  while (std::getline(lines, line)) {
    if (line.empty()) continue;
    std::istringstream row(line);
    std::string tag;
    if (!(row >> tag)) continue;
    if (tag == "NRP1") {
      PlayerState p;
      std::string world;
      long long age = 0;
      if (!(row >> p.id >> age >> p.name >> world >> p.pos[0] >> p.pos[1] >> p.pos[2] >>
            p.yaw >> p.speed >> p.flags))
        continue;
      long long level = 0;
      if (row >> level) {
        p.level = uint32_t(std::clamp<long long>(level, 1, 100));
        row >> p.zone;
      }
      p.world = uint32_t(std::strtoul(world.c_str(), nullptr, 16));
      p.age_ms = age;
      players.push_back(std::move(p));
    } else if (tag == "NRNPC1") {
      NpcState n;
      std::string world;
      if (!(row >> n.id >> n.name >> n.kind >> world >> n.pos[0] >> n.pos[1] >> n.pos[2] >>
            n.yaw >> n.speed >> n.flags))
        continue;
      n.world = uint32_t(std::strtoul(world.c_str(), nullptr, 16));
      npcs.push_back(std::move(n));
    }
  }
  return true;
}

bool ParseSnapshot(const std::string& datagram, uint64_t& tick,
                   std::vector<PlayerState>& players) {
  std::vector<NpcState> npcs;
  return ParseSnapshot(datagram, tick, players, npcs);
}

bool ParseTradeOfferId(const std::string& datagram, uint32_t& trade_id) {
  static constexpr std::string_view kTag = "NRTRADE_OFFER1 ";
  if (!datagram.starts_with(kTag)) return false;
  char* end = nullptr;
  const unsigned long value = std::strtoul(datagram.c_str() + kTag.size(), &end, 10);
  if (end == datagram.c_str() + kTag.size()) return false;
  trade_id = uint32_t(value);
  return true;
}

std::string FormatHello2(const std::string& token, const std::string& name) {
  return "NRHELLO2 " + token + " " + SanitizeName(name) + "\n";
}

std::string FormatState2(const std::string& token, uint32_t seq, uint32_t world,
                         const std::array<float, 3>& pos, float yaw, float speed,
                         uint32_t flags, uint32_t level) {
  char buf[256];
  std::snprintf(buf, sizeof(buf), "NRSTATE2 %s %u %08x %.3f %.3f %.3f %.4f %.3f %u %u\n",
                token.c_str(), seq, world, pos[0], pos[1], pos[2], yaw, speed, flags, level);
  return buf;
}

std::string FormatProfile(const std::string& token) {
  return "NRPROFILE1 " + token + "\n";
}

std::string FormatChat(const std::string& token, const std::string& text) {
  return "NRCHAT1 " + token + " " + text + "\n";
}

std::string FormatTradeOffer(const std::string& token, uint32_t target_id,
                             const std::string& item, uint32_t qty, uint32_t ryo) {
  char buf[256];
  std::snprintf(buf, sizeof(buf), "NRTRADE1 %s %u %s %u %u\n", token.c_str(), target_id,
                item.c_str(), qty, ryo);
  return buf;
}

std::string FormatTradeReply(const std::string& token, uint32_t trade_id,
                             const std::string& action) {
  char buf[128];
  std::snprintf(buf, sizeof(buf), "NRTRADE2 %s %u %s\n", token.c_str(), trade_id,
                action.c_str());
  return buf;
}

std::string FormatShop(const std::string& token, bool buy, const std::string& item,
                       uint32_t qty) {
  char buf[160];
  std::snprintf(buf, sizeof(buf), "%s %s %s %u\n", buy ? "NRBUY1" : "NRSELL1",
                token.c_str(), item.c_str(), qty);
  return buf;
}

std::string FormatTalk(const std::string& token, uint32_t npc_id) {
  char buf[96];
  std::snprintf(buf, sizeof(buf), "NRTALK1 %s %u\n", token.c_str(), npc_id);
  return buf;
}

bool ParseBattleEventId(const std::string& datagram, uint32_t& battle_id) {
  for (const char* tag : {"NRBATTLE_CREATED1 ", "NRBATTLE_OK1 ", "NRBATTLE_START1 "}) {
    const std::string_view prefix(tag);
    if (!datagram.starts_with(prefix)) continue;
    char* end = nullptr;
    const unsigned long value = std::strtoul(datagram.c_str() + prefix.size(), &end, 10);
    if (end == datagram.c_str() + prefix.size()) return false;
    battle_id = uint32_t(value);
    return true;
  }
  return false;
}

std::string FormatBattleCreate(const std::string& token, const std::string& name) {
  return "NRBATTLE1 " + token + " " + SanitizeName(name) + "\n";
}

std::string FormatBattleList(const std::string& token) {
  return "NRBATTLES1 " + token + "\n";
}

std::string FormatBattleJoin(const std::string& token, uint32_t battle_id) {
  char buf[96];
  std::snprintf(buf, sizeof(buf), "NRBATTLEJOIN1 %s %u\n", token.c_str(), battle_id);
  return buf;
}

std::string FormatBattleLeave(const std::string& token, uint32_t battle_id) {
  char buf[96];
  std::snprintf(buf, sizeof(buf), "NRBATTLELEAVE1 %s %u\n", token.c_str(), battle_id);
  return buf;
}

std::string FormatBattleReady(const std::string& token, uint32_t battle_id, bool ready) {
  char buf[96];
  std::snprintf(buf, sizeof(buf), "NRREADY1 %s %u %u\n", token.c_str(), battle_id,
                ready ? 1u : 0u);
  return buf;
}

std::string FormatBattleStart(const std::string& token, uint32_t battle_id) {
  char buf[96];
  std::snprintf(buf, sizeof(buf), "NRBATTLESTART1 %s %u\n", token.c_str(), battle_id);
  return buf;
}

std::string FormatBattleHit(const std::string& token, uint32_t battle_id,
                            uint32_t target_id, uint32_t dmg) {
  char buf[128];
  std::snprintf(buf, sizeof(buf), "NRHIT1 %s %u %u %u\n", token.c_str(), battle_id,
                target_id, dmg);
  return buf;
}

std::string TranslateCommand(const std::string& line, const std::string& token,
                             uint32_t pending_trade, std::string& note,
                             uint32_t pending_battle) {
  note.clear();
  std::istringstream words(line);
  std::string verb;
  if (!(words >> verb)) return "";
  auto num = [](const std::string& s, uint32_t& out) {
    try {
      const long long v = std::stoll(s);
      if (v < 0) return false;
      out = uint32_t(v);
      return true;
    } catch (...) {
      return false;
    }
  };
  if (verb == "chat" || verb == "say") {
    std::string rest;
    std::getline(words, rest);
    const auto first = rest.find_first_not_of(" \t");
    if (first == std::string::npos) {
      note = "chat needs text: chat <text>";
      return "";
    }
    return FormatChat(token, rest.substr(first));
  }
  if (verb == "profile" || verb == "status" || verb == "me") {
    return FormatProfile(token);
  }
  if (verb == "trade") {
    std::string item, qty_s, ryo_s, target_s;
    if (!(words >> target_s >> item >> qty_s >> ryo_s)) {
      note = "usage: trade <player_id> <item|none> <qty> <ryo>";
      return "";
    }
    uint32_t target = 0, qty = 0, ryo = 0;
    if (!num(target_s, target) || !num(qty_s, qty) || !num(ryo_s, ryo)) {
      note = "trade: ids and amounts must be numbers";
      return "";
    }
    return FormatTradeOffer(token, target, item, qty, ryo);
  }
  if (verb == "accept" || verb == "decline" || verb == "cancel") {
    std::string tid_s;
    uint32_t tid = pending_trade;
    if ((words >> tid_s) && !num(tid_s, tid)) {
      note = verb + ": bad trade id";
      return "";
    }
    if (tid == 0) {
      note = verb + ": no pending trade (usage: " + verb + " [trade_id])";
      return "";
    }
    return FormatTradeReply(token, tid, verb == "cancel" ? "cancel" : verb);
  }
  if (verb == "buy" || verb == "sell") {
    std::string item, qty_s = "1";
    if (!(words >> item)) {
      note = "usage: " + verb + " <item> [qty]  (kunai shuriken ration antidote scroll)";
      return "";
    }
    words >> qty_s;
    uint32_t qty = 0;
    if (!num(qty_s, qty) || qty == 0) {
      note = verb + ": bad quantity";
      return "";
    }
    return FormatShop(token, verb == "buy", item, qty);
  }
  if (verb == "talk") {
    std::string id_s;
    uint32_t npc_id = 0;
    if (!(words >> id_s) || !num(id_s, npc_id)) {
      note = "usage: talk <npc_id>  (1=Tenten merchant, 2=Iruka trainer, 3=Wanderer)";
      return "";
    }
    return FormatTalk(token, npc_id);
  }
  if (verb == "battle") {
    std::string name;
    if (!(words >> name)) name = "Arena";
    return FormatBattleCreate(token, name);
  }
  if (verb == "battles" || verb == "listbattles") {
    return FormatBattleList(token);
  }
  if (verb == "joinbattle" || verb == "join") {
    std::string id_s;
    uint32_t bid = 0;
    if (!(words >> id_s) || !num(id_s, bid)) {
      note = "usage: join <battle_id> (see: battles)";
      return "";
    }
    return FormatBattleJoin(token, bid);
  }
  if (verb == "leavebattle" || verb == "leave") {
    std::string id_s;
    uint32_t bid = pending_battle;
    if ((words >> id_s) && !num(id_s, bid)) {
      note = "leave: bad battle id";
      return "";
    }
    if (bid == 0) {
      note = "leave: no current battle (usage: leave [battle_id])";
      return "";
    }
    return FormatBattleLeave(token, bid);
  }
  if (verb == "ready") {
    uint32_t bid = pending_battle;
    bool ready = true;
    std::string a;
    if (words >> a) {
      uint32_t v = 0;
      if (!num(a, v)) {
        note = "usage: ready [battle_id] [0|1]";
        return "";
      }
      if (v <= 1 && pending_battle != 0 && !std::string(a).empty()) {
        // A lone 0/1 right after a known battle is the ready flag.
        std::string extra;
        if (!(words >> extra)) {
          ready = v == 1;
        } else {
          uint32_t v2 = 0;
          if (!num(extra, v2)) {
            note = "usage: ready [battle_id] [0|1]";
            return "";
          }
          bid = v;
          ready = v2 <= 1 ? v2 == 1 : true;
        }
      } else {
        bid = v;
        std::string b;
        if (words >> b) {
          uint32_t v2 = 0;
          if (!num(b, v2)) {
            note = "usage: ready [battle_id] [0|1]";
            return "";
          }
          ready = v2 != 0;
        }
      }
    }
    if (bid == 0) {
      note = "ready: no current battle (usage: ready [battle_id] [0|1])";
      return "";
    }
    return FormatBattleReady(token, bid, ready);
  }
  if (verb == "startbattle" || verb == "start") {
    std::string id_s;
    uint32_t bid = pending_battle;
    if ((words >> id_s) && !num(id_s, bid)) {
      note = "startbattle: bad battle id";
      return "";
    }
    if (bid == 0) {
      note = "startbattle: no current battle (usage: startbattle [battle_id])";
      return "";
    }
    return FormatBattleStart(token, bid);
  }
  if (verb == "hit") {
    std::string a, b, c;
    if (!(words >> a)) {
      note = "usage: hit <target_id> [dmg] | hit <battle_id> <target_id> <dmg>";
      return "";
    }
    uint32_t x = 0, y = 10, z = 0;
    if (!num(a, x)) {
      note = "hit: bad number";
      return "";
    }
    if (words >> b) {
      if (!num(b, y)) {
        note = "hit: bad number";
        return "";
      }
      if (words >> c) {
        if (!num(c, z)) {
          note = "hit: bad number";
          return "";
        }
        return FormatBattleHit(token, x, y, z);
      }
    }
    if (pending_battle == 0) {
      note = "hit: no current battle (usage: hit <battle_id> <target_id> <dmg>)";
      return "";
    }
    return FormatBattleHit(token, pending_battle, x, y);
  }
  note = "unknown command (try: help)\n"
         "commands: chat <text> | trade <id> <item> <qty> <ryo> | accept | decline | "
         "buy <item> [qty] | sell <item> [qty] | talk <npc_id> | profile | "
         "battle [name] | battles | join <id> | ready [id] [0|1] | startbattle [id] | "
         "hit <target_id> [dmg] | leave [id] | help";
  return "";
}

void RemotePlayers::Apply(const PlayerState& state, Clock::time_point now) {
  std::lock_guard lock(mutex_);
  Track& track = tracks_[state.id];
  track.last = state;
  track.samples.emplace_back(now, state);
  while (track.samples.size() > 32) track.samples.pop_front();
}

void RemotePlayers::Prune(Clock::time_point now, std::chrono::milliseconds max_age) {
  std::lock_guard lock(mutex_);
  for (auto it = tracks_.begin(); it != tracks_.end();) {
    const auto& samples = it->second.samples;
    it = samples.empty() || now - samples.back().first > max_age ? tracks_.erase(it) : std::next(it);
  }
}

bool RemotePlayers::Sample(uint32_t id, Clock::time_point at, PlayerState& out) const {
  std::lock_guard lock(mutex_);
  const auto it = tracks_.find(id);
  if (it == tracks_.end() || it->second.samples.empty()) return false;
  const auto& samples = it->second.samples;
  if (samples.size() == 1 || at <= samples.front().first) {
    out = samples.front().second;
    return true;
  }
  if (at >= samples.back().first) {
    out = samples.back().second;
    return true;
  }
  for (size_t i = 1; i < samples.size(); ++i) {
    if (samples[i].first < at) continue;
    const auto& [t0, a] = samples[i - 1];
    const auto& [t1, b] = samples[i];
    const float span = std::chrono::duration<float>(t1 - t0).count();
    const float f = span > 0.0f ? std::chrono::duration<float>(at - t0).count() / span : 0.0f;
    out = b;
    for (int k = 0; k < 3; ++k) out.pos[k] = a.pos[k] + (b.pos[k] - a.pos[k]) * f;
    float dyaw = b.yaw - a.yaw;
    while (dyaw > 3.14159265f) dyaw -= 6.2831853f;
    while (dyaw < -3.14159265f) dyaw += 6.2831853f;
    out.yaw = a.yaw + dyaw * f;
    return true;
  }
  out = samples.back().second;
  return true;
}

std::vector<uint32_t> RemotePlayers::Ids() const {
  std::lock_guard lock(mutex_);
  std::vector<uint32_t> ids;
  for (const auto& [id, track] : tracks_) ids.push_back(id);
  return ids;
}

void Start() {
  if (client || !REXCVAR_GET(roam_network)) return;
#ifdef _WIN32
  WSADATA wsa{};
  if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
    REXLOG_ERROR("[roam-net] Winsock failed to start");
    return;
  }
#endif
  auto self = std::make_unique<Client>();
  self->token = HexToken();
  self->name = SanitizeName(REXCVAR_GET(net_name));
  self->command_file = REXCVAR_GET(net_command_file);
  if (self->command_file.empty())
    self->command_file = "net_commands_" + self->name + ".txt";
  self->log_file = REXCVAR_GET(net_log_file);
  if (self->log_file.empty()) self->log_file = "net_log_" + self->name + ".txt";

  addrinfo hints{};
  hints.ai_family = AF_INET;
  hints.ai_socktype = SOCK_DGRAM;
  addrinfo* resolved = nullptr;
  const std::string port = std::to_string(REXCVAR_GET(net_port));
  if (getaddrinfo(REXCVAR_GET(net_host).c_str(), port.c_str(), &hints, &resolved) != 0 ||
      !resolved) {
    REXLOG_ERROR("[roam-net] cannot resolve {}:{}", REXCVAR_GET(net_host), port);
    return;
  }
  std::memcpy(&self->addr, resolved->ai_addr, resolved->ai_addrlen);
  self->addrlen = resolved->ai_addrlen;
  freeaddrinfo(resolved);

  self->fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
  if (self->fd == kInvalidSocket) {
    REXLOG_ERROR("[roam-net] cannot open a UDP socket");
    return;
  }
  if (connect(self->fd, reinterpret_cast<const sockaddr*>(&self->addr), self->addrlen) != 0) {
    REXLOG_ERROR("[roam-net] cannot connect to {}:{}", REXCVAR_GET(net_host), port);
    CloseSocket(self->fd);
    return;
  }
  self->Send(FormatHello(self->token, self->name));
  self->Send(FormatHello2(self->token, self->name));
  self->running.store(true);
  Client* raw = self.get();
  self->thread = std::thread([raw] { RecvLoop(raw); });
  client = std::move(self);
  gpu::interpolation::SetViewStartCallback(&OnViewStart);
  REXLOG_INFO("[roam-net] free-roam session to {}:{} as {} (token {})",
              REXCVAR_GET(net_host), port, client->name, client->token);
  REXLOG_INFO("[roam-net] online commands in {}; events in {}", client->command_file,
              client->log_file);
}

void Stop() {
  gpu::interpolation::SetViewStartCallback({});
  if (!client) return;
  client->running.store(false);
  if (client->thread.joinable()) client->thread.join();
  if (client->fd != kInvalidSocket) CloseSocket(client->fd);
  client.reset();
  locked_player.store(0);
}

bool Started() { return client != nullptr; }
uint32_t PlayerObject() { return locked_player.load(); }
uint32_t LocalId() { return client ? client->local_id.load() : 0; }

}  // namespace roamnet
