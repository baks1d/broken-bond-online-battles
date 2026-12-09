// NarutoEngine: renderer-independent streaming planner.
// Guest coordinates are uncalibrated units; XY horizontal, Z elevation.
// This plans requests only. A host must implement resource ownership and IO.
#pragma once
#include <algorithm>
#include <cmath>
#include <compare>
#include <cstdint>
#include <map>
#include <set>
#include <stdexcept>
#include <vector>

namespace narutoengine {
struct Position { double x, y, z; };
struct Sector {
  int x, y;
  auto operator<=>(const Sector&) const = default;
};
struct Config {
  double sector_size = 64.0;
  int active_radius = 1;
  int preload_radius = 2;
  int keep_radius = 3;
  unsigned max_inflight = 8;
};
inline bool Valid(Position p) {
  return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z) &&
    std::abs(p.x) <= 1e7 && std::abs(p.y) <= 1e7 && std::abs(p.z) <= 1e7;
}
inline int Distance(Sector a, Sector b) {
  return std::max(std::abs(a.x-b.x),std::abs(a.y-b.y));
}
struct Ticket { Sector sector; std::uint64_t id; };
struct Plan {
  Sector center;
  std::vector<Ticket> load;
  std::vector<Sector> unload;
  std::vector<Sector> activate;
  std::vector<Sector> deactivate;
};
class StreamingPlanner {
 public:
  explicit StreamingPlanner(Config config = {}) : c_(config) {
    if (!std::isfinite(c_.sector_size) || c_.sector_size < 1 ||
        c_.sector_size > 4096 || c_.active_radius < 0 ||
        c_.active_radius > c_.preload_radius ||
        c_.preload_radius > c_.keep_radius || c_.keep_radius > 16 ||
        c_.max_inflight < 1 || c_.max_inflight > 1024)
      throw std::invalid_argument("invalid streaming configuration");
  }
  Sector Cell(Position p) const {
    if (!Valid(p)) throw std::invalid_argument("invalid position");
    return {int(std::floor(p.x/c_.sector_size)),int(std::floor(p.y/c_.sector_size))};
  }
  // Complete only after the backend has finished loading the specific ticket.
  // False means stale/unknown ticket; caller must discard its own result.
  bool Complete(Ticket t, bool success) {
    auto it = pending_.find(t.sector);
    if (it == pending_.end() || it->second != t.id) return false;
    pending_.erase(it);
    if (success) resident_.insert(t.sector);
    return true;
  }
  // Update on the owning thread, and apply deactivate before unload.
  // Requests already in flight are not cancelled; stale completions are evicted
  // on the next Update. Failures are eligible for retry on the next Update.
  Plan Update(Position position) {
    const auto center = Cell(position);
    Plan p{center,{},{},{},{}};
    for (auto it=active_.begin(); it!=active_.end();) {
      if (Distance(*it,center)>c_.active_radius) {
        p.deactivate.push_back(*it); it=active_.erase(it);
      } else ++it;
    }
    for (auto it=resident_.begin(); it!=resident_.end();) {
      if (Distance(*it,center)>c_.keep_radius) {
        p.unload.push_back(*it); it=resident_.erase(it);
      } else {
        if (Distance(*it,center)<=c_.active_radius && active_.insert(*it).second)
          p.activate.push_back(*it);
        ++it;
      }
    }
    std::vector<Sector> wanted;
    for (int y=-c_.preload_radius; y<=c_.preload_radius; ++y)
      for (int x=-c_.preload_radius; x<=c_.preload_radius; ++x) {
        Sector s{center.x+x,center.y+y};
        if (!resident_.contains(s) && !pending_.contains(s)) wanted.push_back(s);
      }
    std::sort(wanted.begin(),wanted.end(),[&](Sector a,Sector b) {
      auto da=Distance(a,center),db=Distance(b,center);
      return da==db ? a<b : da<db;
    });
    for (auto s:wanted) {
      if (pending_.size()>=c_.max_inflight) break;
      auto id=++sequence_;
      pending_.emplace(s,id);
      p.load.push_back({s,id});
    }
    return p;
  }
  std::size_t ResidentCount() const { return resident_.size(); }
  std::size_t ActiveCount() const { return active_.size(); }
  std::size_t PendingCount() const { return pending_.size(); }
 private:
  Config c_;
  std::uint64_t sequence_=0;
  std::map<Sector,std::uint64_t> pending_;
  std::set<Sector> resident_,active_;
};

// Exact-world interest filtering; no unknown-world wildcard or game mutation.
// Max radius is expressed in guest units, not meters.
struct Presence {
  std::uint32_t id, world;
  Position position;
};
inline std::vector<std::uint32_t> Visible(const Presence& viewer,
    const std::vector<Presence>& others,double radius,unsigned limit) {
  if (!Valid(viewer.position) || !viewer.world || !std::isfinite(radius) ||
      radius < 0 || radius > 1e7) return {};
  std::vector<std::pair<double,std::uint32_t>> ranked;
  for (const auto& other:others) {
    if (!other.id || other.id==viewer.id || other.world!=viewer.world ||
        !Valid(other.position)) continue;
    const auto dx=other.position.x-viewer.position.x,
               dy=other.position.y-viewer.position.y,
               dz=other.position.z-viewer.position.z;
    auto d=dx*dx+dy*dy+dz*dz;
    if (d<=radius*radius) ranked.emplace_back(d,other.id);
  }
  std::sort(ranked.begin(),ranked.end());
  std::set<std::uint32_t> seen;
  std::vector<std::uint32_t> out;
  for (auto [distance,id]:ranked) {
    if (out.size()>=limit) break;
    if (seen.insert(id).second) out.push_back(id);
  }
  return out;
}
} // namespace narutoengine
