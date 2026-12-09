#pragma once

// The minimal HUD of the online free-roam world (roam_hud.cpp): the title
// draws its HUD, menus, subtitles and loading screens through one Flash UI
// material (screen_layer.h), so the online mode removes the elements that
// belong to the single-player HUD (the team portraits and health bars, the
// money and item counters, the mission prompts) by the screen area of the
// draw. The subtitles at the bottom and full-width layers (fades, letterbox,
// menus) stay.
//
// The filter applies only to the world key of the free-roam session; the
// title and story worlds keep every draw. Override the key with
// --roam_hud_world=<hex> if the online mode loads another world, and set
// --roam_hud=false to keep the original HUD.

#include <array>
#include <cstdint>

#include <rex/cvar.h>

REXCVAR_DECLARE(bool, roam_hud);
REXCVAR_DECLARE(uint32_t, roam_hud_world);
REXCVAR_DECLARE(bool, roam_hud_trace);

namespace gpu::roam_hud {

// True while the current world is the online free-roam world and the
// minimal HUD is on.
bool Active();

// Whether this Flash UI draw is one of the HUD elements the online mode
// drops. `bounds` is the draw's rectangle in normalized device coordinates
// from FlashBounds (min x, max x, min y, max y); +1 is the top of the screen.
bool HiddenFlash(const std::array<float, 4>& bounds);

}  // namespace gpu::roam_hud
