// Read-only translation of Broken Bond's ObjectSample value layout.
// Call from the existing roamnet OnViewStart callback, not as a second
// SetViewStartCallback registration (which would replace the network callback).
#pragma once
#include "world_runtime.h"
#include <array>
#include <optional>
namespace narutoengine {
constexpr std::uint32_t kKonohaRequestedWorld=0x580027bdu;
constexpr std::uint32_t kKonohaNetworkWorld=0x580027bcu;
struct GuestObservation {
  std::uint32_t world;
  Position position;
};
inline std::optional<GuestObservation> ObserveGuest(
    std::uint32_t network_world,std::uint32_t locked_player_object,
    std::uint32_t sampled_object,const std::array<float,16>& values,bool skinned) {
  // Guest object addresses are used only for equality within this callback.
  // Never save or dereference them later; world streaming invalidates them.
  if (!network_world || !locked_player_object || !skinned ||
      sampled_object!=locked_player_object) return std::nullopt;
  Position p{values[12],values[13],values[14]};
  if (!Valid(p)) return std::nullopt;
  return GuestObservation{network_world,p};
}
class GuestWorldTracker {
  Config config_;
  std::optional<std::uint32_t> world_;
  std::optional<StreamingPlanner> planner_;
 public:
  explicit GuestWorldTracker(Config config={}):config_(config) {}
  // Caller must drain/dispose its old backend before entering another world.
  bool NeedsReset(const GuestObservation& observation) const {
    return !world_ || *world_!=observation.world;
  }
  void StartWorld(std::uint32_t world) {
    if (!world) throw std::invalid_argument("unknown world");
    planner_.emplace(config_);
    world_=world;
  }
  // Old backend completions must not be forwarded after StartWorld.
  StreamingPlanner& Planner() {
    if (!planner_) throw std::logic_error("world is not started");
    return *planner_;
  }
  Plan Observe(const GuestObservation& observation) {
    if (NeedsReset(observation)) throw std::logic_error("reset backend first");
    return Planner().Update(observation.position);
  }
  void StopWorld() {
    planner_.reset();
    world_.reset();
  }
};
} // namespace narutoengine
