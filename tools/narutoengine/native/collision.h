// Independent XY collision prototype. Never use as a replacement for guest physics
// until real geometry, scale, and character dimensions are verified.
#pragma once
#include "world_runtime.h"
#include <limits>
namespace narutoengine {
struct Box2 { double min_x,min_y,max_x,max_y; };
inline bool Valid(Box2 b) {
  return Valid(Position{b.min_x,b.min_y,0}) && Valid(Position{b.max_x,b.max_y,0}) &&
         b.min_x<b.max_x && b.min_y<b.max_y;
}
struct MoveResult { Position position; bool blocked; };
class CollisionWorld {
  Box2 bounds_;
  std::vector<Box2> obstacles_;
  double radius_;
  static bool Inside(Box2 b,double x,double y) {
    return x>=b.min_x && x<=b.max_x && y>=b.min_y && y<=b.max_y;
  }
  static Box2 Expand(Box2 b,double r) {
    return {b.min_x-r,b.min_y-r,b.max_x+r,b.max_y+r};
  }
  // Segment vs expanded AABB: conservative square footprint.
  static double Impact(Box2 b,Position p,double dx,double dy) {
    double lo=0,hi=1;
    auto slab=[&](double v,double d,double mn,double mx) {
      if (std::abs(d)<1e-12) return v>=mn && v<=mx;
      auto a=(mn-v)/d,c=(mx-v)/d;
      if(a>c) std::swap(a,c);
      lo=std::max(lo,a);hi=std::min(hi,c);
      return lo<=hi;
    };
    return slab(p.x,dx,b.min_x,b.max_x) && slab(p.y,dy,b.min_y,b.max_y)
      ? lo : std::numeric_limits<double>::infinity();
  }
 public:
  CollisionWorld(Box2 bounds,std::vector<Box2> obstacles,double radius)
      : bounds_(bounds),obstacles_(std::move(obstacles)),radius_(radius) {
    if (!Valid(bounds_) || !std::isfinite(radius_) || radius_<0 ||
        radius_*2>=bounds_.max_x-bounds_.min_x ||
        radius_*2>=bounds_.max_y-bounds_.min_y || obstacles_.size()>10000)
      throw std::invalid_argument("invalid collision configuration");
    for(auto b:obstacles_) if(!Valid(b)) throw std::invalid_argument("invalid obstacle");
  }
  bool IsFree(Position p) const {
    if(!Valid(p) || !Inside(Expand(bounds_,-radius_),p.x,p.y)) return false;
    for(auto b:obstacles_) if(Inside(Expand(b,radius_),p.x,p.y)) return false;
    return true;
  }
  MoveResult Move(Position p,double dx,double dy) const {
    if(!IsFree(p) || !std::isfinite(dx) || !std::isfinite(dy) ||
       std::abs(dx)>1e7 || std::abs(dy)>1e7) return {p,true};
    auto b=Expand(bounds_,-radius_);
    auto tx=std::clamp(p.x+dx,b.min_x,b.max_x);
    auto ty=std::clamp(p.y+dy,b.min_y,b.max_y);
    // Clip the original ray at the world boundary, preserving direction.
    double stop=1;
    if(dx!=0) stop=std::min(stop,(tx-p.x)/dx);
    if(dy!=0) stop=std::min(stop,(ty-p.y)/dy);
    bool blocked=stop<1;
    for(auto o:obstacles_) {
      auto hit=Impact(Expand(o,radius_),p,dx,dy);
      if(hit<=stop) {
        stop=std::max(0.0,hit-1e-6/std::max(1.0,std::hypot(dx,dy)));
        blocked=true;
      }
    }
    Position end{p.x+dx*stop,p.y+dy*stop,p.z};
    if(!IsFree(end)) return {p,true};
    return {end,blocked};
  }
};
} // namespace narutoengine
