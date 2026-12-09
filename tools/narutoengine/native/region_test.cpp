#include "region.h"
#include "guest_observer.h"
#include "resource_cache.h"
#include "world_wire.h"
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
  std::array<float,16> matrix{};
  matrix[12]=172.958f; matrix[13]=-15.328f; matrix[14]=-1.944f;
  check(!ObserveGuest(kKonohaNetworkWorld,0,9,matrix,true),"no player lock");
  check(!ObserveGuest(kKonohaNetworkWorld,9,10,matrix,true),"other object");
  auto observation=ObserveGuest(kKonohaNetworkWorld,9,9,matrix,true);
  check(observation.has_value(),"observed player");
  GuestWorldTracker tracker;
  check(tracker.NeedsReset(*observation),"initial reset");
  tracker.StartWorld(observation->world);
  check(tracker.Observe(*observation).center==Sector{2,-1},"guest coordinate mapping");
  tracker.StopWorld();
  check(tracker.NeedsReset(*observation),"stop invalidates world");
  ResourceCache cache(12);
  check(cache.Insert("a",Bytes(8)),"cache insert");
  auto pinned=cache.Find("a");
  check(pinned && !cache.Insert("b",Bytes(8)) && cache.ResidentBytes()==8,"pinned budget");
  pinned.reset();
  check(cache.Insert("b",Bytes(8)) && !cache.Find("a") && cache.ResidentBytes()==8,"LRU eviction");
  check(!cache.Insert("b",Bytes(2)),"immutable key");
  auto pin=cache.Find("b");
  check(!cache.Evict("b"),"pinned eviction blocked");
  pin.reset();
  check(cache.Evict("b") && cache.ResidentBytes()==0,"released bytes");
  auto input_packet=wire::Encode(wire::InputMessage{kKonohaNetworkWorld,{42,0.5,-1}});
  auto input_decoded=wire::DecodeInput(input_packet);
  check(input_decoded && input_decoded->input.sequence==42 && input_decoded->input.y==-1,"input codec");
  input_packet.pop_back();
  check(!wire::DecodeInput(input_packet),"truncated input");
  auto packet=wire::Encode(wire::SnapshotMessage{kKonohaNetworkWorld,region.TickNumber(),region.Snapshot(1,1000)});
  check(packet.size()==20+31*24 && packet.size()<wire::kMaxPacket,"snapshot packet budget");
  auto decoded=wire::DecodeSnapshot(packet);
  check(decoded && decoded->players.size()==31 && decoded->world==kKonohaNetworkWorld,"snapshot codec");
  packet.push_back(0);
  check(!wire::DecodeSnapshot(packet),"trailing bytes rejected");
  std::cout<<"Entity, collision and regional simulation tests passed\n";
}
