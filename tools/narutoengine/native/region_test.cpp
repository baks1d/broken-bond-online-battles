#include "region.h"
#include <iostream>
#include <limits>
#include <stdexcept>
using namespace narutoengine;
static void check(bool b,const char* s) { if(!b) throw std::runtime_error(s); }
int main() {
  EntityRegistry store;
  auto id=store.Create({EntityKind::Npc,{0,0,0},1,"test"});
  check(store.Find(id)!=nullptr,"entity created");
  check(store.Remove(id) && !store.Remove(id),"remove");
  auto next=store.Create({EntityKind::Npc,{1,2,3},1,"test"});
  check(next.slot==id.slot && next.generation!=id.generation && !store.Find(id),"stale handle");
  check(store.Move(next,{4,5,6}) && store.Find(next)->position.z==6,"move");
  CollisionWorld collision({-100,-100,100,100},{{10,-5,20,5}},0.5);
  auto hit=collision.Move({0,0,0},100,0);
  check(hit.blocked && hit.position.x>9.49 && hit.position.x<9.5,"swept wall");
  auto boundary=collision.Move({0,0,0},-1000,0);
  check(boundary.blocked && boundary.position.x==-99.5,"world boundary");
  auto clear=collision.Move({0,10,2},40,0);
  check(!clear.blocked && clear.position.x==40 && clear.position.z==2,"clear movement");
  Region region(0x580027bc,32,8,20,collision);
  for(unsigned i=1;i<=32;++i) check(region.Join(i,{0,10,0}),"join");
  check(!region.Join(33,{0,10,0}) && !region.Join(1,{0,10,0}),"cap and duplicate");
  check(!region.Submit(1,{1,2,0}),"malformed input");
  check(region.Submit(1,{1,1,1}) && !region.Submit(1,{1,0,0}),"replay");
  region.Tick();
  check(std::hypot(region.PlayerState(1)->position.x,region.PlayerState(1)->position.y-10)<0.401,"speed limit");
  check(region.Snapshot(1,100).size()==31,"visibility");
  for(int i=0;i<20;++i) region.Tick();
  auto before=region.PlayerState(1)->position;
  region.Tick();
  check(region.PlayerState(1)->position.x==before.x,"stale input stops");
  check(region.Leave(32) && region.Join(33,{0,10,0}),"reuse capacity");
  for(std::uint64_t t=2;t<10002;++t) {
    check(region.Submit(1,{t,1,0}),"valid sequence");
    region.Tick();
    check(collision.IsFree(region.PlayerState(1)->position),"no collision escape");
  }
  std::cout<<"Entity, collision and regional simulation tests passed\n";
}
