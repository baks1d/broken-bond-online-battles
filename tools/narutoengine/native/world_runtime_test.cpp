#include "world_runtime.h"
#include <iostream>
#include <limits>
#include <stdexcept>
using namespace narutoengine;
static void check(bool b,const char* s) { if (!b) throw std::runtime_error(s); }
int main() {
  StreamingPlanner p;
  check(p.Cell({-1,-65,0})==Sector{-1,-2},"negative coordinates");
  auto a=p.Update({172.958,-15.328,-1.944});
  check(a.center==Sector{2,-1},"documented spawn");
  check(a.load.size()==8 && a.load.front().sector==a.center,"center-first cap");
  check(p.Update({172.958,-15.328,-1.944}).load.empty(),"duplicate requests");
  for (auto t:a.load) check(p.Complete(t,true),"complete");
  check(!p.Complete(a.load.front(),true),"duplicate completion");
  auto b=p.Update({172.958,-15.328,-1.944});
  check(p.ActiveCount()==8 && b.activate.size()==8,"activation");
  for (auto t:b.load) check(p.Complete(t,true),"complete second batch");
  for (int i=0;i<10000;++i) {
    auto q=p.Update({double(i)*64,0,0});
    check(p.PendingCount()<=8,"inflight budget");
    check(p.ActiveCount()<=9,"active budget");
    check(p.ResidentCount()<=49,"resident budget after update");
    for (auto t:q.load) check(p.Complete(t,true),"walking completion");
  }
  StreamingPlanner retry;
  auto r=retry.Update({0,0,0});
  auto old=r.load.front();
  check(retry.Complete(old,false),"failure completion");
  auto next=retry.Update({0,0,0});
  check(next.load.size()==1 && next.load[0].sector==old.sector &&
        next.load[0].id!=old.id,"retry ticket");
  check(!retry.Complete(old,true),"stale result");
  check(retry.Complete(next.load[0],true),"retry success");
  constexpr auto world=0x580027bcu;
  Presence viewer{1,world,{0,0,0}};
  std::vector<Presence> others{{2,world,{1,0,0}},{3,0,{0,0,0}},
    {4,world,{100,0,0}},{5,world,{2,0,0}},{2,world,{3,0,0}},
    {6,world,{0,0,std::numeric_limits<double>::quiet_NaN()}}};
  check(Visible(viewer,others,10,32)==std::vector<std::uint32_t>{2,5},"world/range/dedupe");
  check(Visible(viewer,others,10,1)==std::vector<std::uint32_t>{2},"cap");
  check(Visible({1,0,{0,0,0}},others,10,32).empty(),"unknown world");
  bool rejected=false;
  try { p.Cell({std::numeric_limits<double>::infinity(),0,0}); }
  catch(const std::invalid_argument&) { rejected=true; }
  check(rejected,"nonfinite coordinate");
  std::cout<<"NarutoEngine runtime tests passed\n";
}
