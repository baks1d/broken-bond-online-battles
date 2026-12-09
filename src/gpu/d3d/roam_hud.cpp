// The minimal HUD of the online free-roam world (roam_hud.h).
//
// The title's Flash UI draws are quads in a 1280 x 720 orthographic space
// (screen_layer.h) that FlashBounds projects into normalized device
// coordinates, where +1 is the top of the screen. The single-player HUD
// lives in a band at the top: the team portraits with their health bars on
// the left, the money and item counters on the right and the mission
// prompts beside them. A draw whose whole rectangle sits in that band is a
// HUD element and is dropped for the online world; the subtitles at the
// bottom and the full-width layers (fades, letterbox, menus) are kept.
//
// Note that the check uses the draw's own projected bounds, not the screen
// matrix: the matrix is only copied for the aspect-ratio handling, and the
// filter must work at every setting.

#include "gpu/d3d/roam_hud.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>

#include <rex/logging.h>

#include "gpu/common/title_loading.h"

REXCVAR_DEFINE_BOOL(roam_hud, true, "broken_bond/Online",
                    "Minimal HUD in the online free-roam world (no team portraits, money or mission prompts)")
    .lifecycle(rex::cvar::Lifecycle::kHotReload);
REXCVAR_DEFINE_UINT32(roam_hud_world, 0x580027BC, "broken_bond/Online",
                      "World key whose HUD the online mode minimizes")
    .lifecycle(rex::cvar::Lifecycle::kHotReload);
REXCVAR_DEFINE_BOOL(roam_hud_trace, false, "broken_bond/Online",
                    "Log the Flash UI draws the online HUD keeps and removes")
    .debug_only();

namespace gpu::roam_hud {
namespace {

// The bottom edge of the top band, in normalized device coordinates: the
// portraits, their health bars and the counters all sit above it (the top
// 35% of the screen); the subtitles are far below. A draw that starts in
// the band is HUD.
constexpr float kTopBandBottom = 0.30f;

}  // namespace

bool Active() {
  const bool enabled = REXCVAR_GET(roam_hud);
  const uint32_t world = WorldKey();
  const uint32_t expected = REXCVAR_GET(roam_hud_world);
  const bool active = enabled && world != 0 && world == expected;
  // One line per world tells why the filter is on or off; the draw path and
  // the ONLINE badge both call this, so the line appears in every mode.
  static std::atomic<uint32_t> logged{0xFFFFFFFFu};
  uint32_t previous = logged.load(std::memory_order_relaxed);
  while (previous != world) {
    if (logged.compare_exchange_weak(previous, world, std::memory_order_relaxed)) {
      REXLOG_INFO("[roam-hud] world {:08x} expected {:08x} enabled {} active {}", world, expected,
                  enabled, active);
      break;
    }
  }
  return active;
}

bool HiddenFlash(const std::array<float, 4>& bounds) {
  if (!Active()) return false;
  const float width = bounds[1] - bounds[0];
  const float height = bounds[3] - bounds[2];
  if (!(width > 0.0f) || !(height > 0.0f)) return false;
  // A layer that spans the whole width is a fade, a letterbox bar or a menu
  // frame, not a corner element: keep it.
  if (width >= 1.98f) return false;
  const float y0 = std::min(bounds[2], bounds[3]);
  const bool hidden = y0 >= kTopBandBottom;
  if (REXCVAR_GET(roam_hud_trace)) {
    static auto next = std::chrono::steady_clock::time_point{};
    static unsigned calls = 0, in_band = 0;
    static float y0_low = 1.0f, y0_high = -1.0f, y1_low = 1.0f, y1_high = -1.0f;
    ++calls;
    if (hidden) ++in_band;
    y0_low = std::min(y0_low, y0);
    y0_high = std::max(y0_high, y0);
    y1_low = std::min(y1_low, std::max(bounds[2], bounds[3]));
    y1_high = std::max(y1_high, std::max(bounds[2], bounds[3]));
    const auto now = std::chrono::steady_clock::now();
    if (now >= next) {
      next = now + std::chrono::seconds(1);
      REXLOG_INFO("[roam-hud] {} Flash draw(s)/s, {} in the top band; y0 in [{:.2f}, {:.2f}], "
                  "y1 in [{:.2f}, {:.2f}], last {:.2f},{:.2f} x {:.2f},{:.2f}",
                  calls, in_band, y0_low, y0_high, y1_low, y1_high, bounds[0], bounds[1],
                  bounds[2], bounds[3]);
      calls = in_band = 0;
      y0_low = y1_low = 1.0f;
      y0_high = y1_high = -1.0f;
    }
  }
  return hidden;
}

}  // namespace gpu::roam_hud
