// Standalone NarutoEngine entity registry. No pointers into guest memory.
#pragma once
#include "world_runtime.h"
#include <limits>
#include <optional>
#include <string>
#include <utility>
namespace narutoengine {
enum class EntityKind { Player, Npc, StaticProp, Portal };
struct EntityId {
  std::uint32_t slot=0, generation=0;
  auto operator<=>(const EntityId&) const = default;
};
struct Entity {
  EntityKind kind=EntityKind::StaticProp;
  Position position{};
  std::uint32_t world=0;
  std::string asset;
};
class EntityRegistry {
  struct Slot { std::uint32_t generation=1; std::optional<Entity> value; };
  std::vector<Slot> slots_;
  std::vector<std::uint32_t> free_;
  std::size_t count_=0;
 public:
  static constexpr std::size_t kMaxEntities=100000;
  EntityId Create(Entity value) {
    if (!Valid(value.position) || !value.world || value.asset.size()>256)
      throw std::invalid_argument("invalid entity");
    if (count_>=kMaxEntities) throw std::length_error("entity limit");
    std::uint32_t index;
    if (free_.empty()) {
      if (slots_.size()>=kMaxEntities) throw std::length_error("slot limit");
      index=static_cast<std::uint32_t>(slots_.size());
      slots_.emplace_back();
    } else { index=free_.back(); free_.pop_back(); }
    auto& slot=slots_[index];
    slot.value.emplace(std::move(value)); ++count_;
    return {index,slot.generation};
  }
  const Entity* Find(EntityId id) const {
    if (id.slot>=slots_.size()) return nullptr;
    auto& s=slots_[id.slot];
    return s.generation==id.generation && s.value ? &*s.value : nullptr;
  }
  bool Move(EntityId id,Position position) {
    if (!Valid(position) || !Find(id)) return false;
    slots_[id.slot].value->position=position; return true;
  }
  bool Remove(EntityId id) {
    if (!Find(id)) return false;
    auto& s=slots_[id.slot];
    s.value.reset(); --count_;
    // Retire a slot before wrapping generation, so old handles never revive.
    if (s.generation!=std::numeric_limits<std::uint32_t>::max()) {
      ++s.generation; free_.push_back(id.slot);
    }
    return true;
  }
  // Borrowed pointers returned by Find are valid only until next mutation.
  std::vector<EntityId> Ids() const {
    std::vector<EntityId> result; result.reserve(count_);
    for (std::uint32_t i=0;i<slots_.size();++i)
      if (slots_[i].value) result.push_back({i,slots_[i].generation});
    return result;
  }
  std::size_t Size() const { return count_; }
};
} // namespace narutoengine
