// Fixed-step regional simulation, standalone prototype, not an NRBATTLE adapter.
#pragma once
#include "collision.h"
#include "entities.h"
#include <map>
#include <optional>
namespace narutoengine {
struct Input {
  std::uint64_t sequence=0;
  double x=0,y=0;
};
struct PlayerSnapshot {
  std::uint32_t id;
  Position position;
  std::uint64_t acknowledged;
};
class Region {
  struct Player {
    EntityId entity;
    Input input{};
    std::uint64_t received_at=0;
  };
  std::uint32_t world_;
  unsigned capacity_;
  double speed_, rate_;
  CollisionWorld collision_;
  EntityRegistry entities_;
  std::map<std::uint32_t,Player> players_;
  std::uint64_t tick_=0;
 public:
  Region(std::uint32_t world,unsigned capacity,double speed,double rate,
         CollisionWorld collision)
      :world_(world),capacity_(capacity),speed_(speed),rate_(rate),
       collision_(std::move(collision)) {
    if(!world || capacity<1 || capacity>256 || !std::isfinite(speed) ||
       speed<=0 || speed>1000 || !std::isfinite(rate) || rate<1 || rate>120)
      throw std::invalid_argument("invalid region configuration");
  }
  bool Join(std::uint32_t id,Position spawn) {
    if(!id || players_.contains(id) || players_.size()>=capacity_ ||
       !collision_.IsFree(spawn)) return false;
    auto entity=entities_.Create({EntityKind::Player,spawn,world_,{}});
    try { players_.emplace(id,Player{entity,{},tick_}); }
    catch(...) { entities_.Remove(entity); throw; }
    return true;
  }
  bool Leave(std::uint32_t id) {
    auto it=players_.find(id);
    if(it==players_.end()) return false;
    entities_.Remove(it->second.entity); players_.erase(it); return true;
  }
  // Accept intent, not client coordinates. Authentication belongs to caller.
  bool Submit(std::uint32_t id,Input in) {
    auto it=players_.find(id);
    if(it==players_.end() || in.sequence<=it->second.input.sequence ||
       !std::isfinite(in.x) || !std::isfinite(in.y) ||
       std::abs(in.x)>1 || std::abs(in.y)>1) return false;
    auto len=std::hypot(in.x,in.y);
    if(len>1) {in.x/=len;in.y/=len;}
    it->second.input=in;it->second.received_at=tick_;return true;
  }
  void Tick() {
    ++tick_;
    for(auto& [id,p]:players_) {
      // A stale intent does not keep moving forever after a lost connection.
      if(tick_-p.received_at>static_cast<std::uint64_t>(std::ceil(rate_*0.5))) continue;
      auto pos=entities_.Find(p.entity)->position;
      auto m=collision_.Move(pos,p.input.x*speed_/rate_,p.input.y*speed_/rate_);
      entities_.Move(p.entity,m.position);
    }
  }
  std::optional<PlayerSnapshot> PlayerState(std::uint32_t id) const {
    auto it=players_.find(id);
    if(it==players_.end()) return std::nullopt;
    return PlayerSnapshot{id,entities_.Find(it->second.entity)->position,it->second.input.sequence};
  }
  std::vector<PlayerSnapshot> Snapshot(std::uint32_t viewer,double radius,
                                        unsigned limit=31) const {
    auto v=PlayerState(viewer);
    if(!v) return {};
    std::vector<Presence> all;
    for(auto& [id,p]:players_)
      all.push_back({id,world_,entities_.Find(p.entity)->position});
    std::vector<PlayerSnapshot> result;
    for(auto id:Visible({viewer,world_,v->position},all,radius,limit))
      result.push_back(*PlayerState(id));
    return result;
  }
  std::uint64_t TickNumber() const { return tick_; }
  std::size_t PlayerCount() const { return players_.size(); }
};
} // namespace narutoengine
