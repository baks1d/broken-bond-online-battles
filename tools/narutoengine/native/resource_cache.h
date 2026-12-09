// Thread-confined byte resource cache with explicit residency budget.
// The cache does not decode proprietary archives or own GPU allocations.
#pragma once
#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <map>
#include <memory>
#include <string>
#include <vector>
namespace narutoengine {
using Bytes = std::vector<std::byte>;
using Resource = std::shared_ptr<const Bytes>;
class ResourceCache {
  struct Entry { Resource data; std::uint64_t used; };
  std::map<std::string,Entry> entries_;
  std::size_t budget_,resident_=0;
  std::uint64_t clock_=0;
 public:
  explicit ResourceCache(std::size_t budget):budget_(budget) {}
  Resource Find(const std::string& key) {
    auto it=entries_.find(key);
    if(it==entries_.end()) return {};
    it->second.used=++clock_;
    return it->second.data;
  }
  // Existing immutable key cannot be replaced. Use content-addressed keys.
  // Pinned entries remain resident; a failed budget request changes nothing.
  bool Insert(const std::string& key,Bytes data) {
    if(key.empty() || key.size()>1024 || data.empty() || data.size()>budget_ ||
       entries_.contains(key)) return false;
    const auto size=data.size();
    auto need=size>budget_-resident_ ? size-(budget_-resident_) : 0;
    std::vector<std::pair<std::uint64_t,std::string>> candidates;
    for(const auto& [id,e]:entries_)
      if(e.data.use_count()==1) candidates.emplace_back(e.used,id);
    std::sort(candidates.begin(),candidates.end());
    std::vector<std::string> victims;
    std::size_t freed=0;
    for(auto& [age,id]:candidates) {
      if(freed>=need) break;
      freed+=entries_.at(id).data->size();
      victims.push_back(id);
    }
    if(freed<need) return false;
    auto ptr=std::make_shared<const Bytes>(std::move(data));
    // Allocation may throw; no victims have been removed yet.
    entries_.emplace(key,Entry{std::move(ptr),++clock_});
    for(auto& id:victims) {
      resident_-=entries_.at(id).data->size();
      entries_.erase(id);
    }
    resident_+=size;
    return true;
  }
  bool Evict(const std::string& key) {
    auto it=entries_.find(key);
    if(it==entries_.end() || it->second.data.use_count()!=1) return false;
    resident_-=it->second.data->size(); entries_.erase(it); return true;
  }
  // Payload accounting only; allocator overhead, temporary loads and GPU
  // resources need their own budgets. Don't expose this cache to another thread.
  std::size_t ResidentBytes() const { return resident_; }
  std::size_t BudgetBytes() const { return budget_; }
};
} // namespace narutoengine
