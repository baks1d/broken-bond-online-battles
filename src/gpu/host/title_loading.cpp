// What the title is loading (common/title_loading.h): its loading screen and
// its worlds.
//
// The screen is an object with its own thread (sub_827F8AA0, entered only as a
// thread). sub_827F83E8 shows it and sub_827F7F50 hides it; sub_827F70C0, which
// names the "LoadingNoLoc" movie, calls both, and the hide has ten callers. The
// three were paired with Rise of a Ninja's loading screen (sub_82685460 show,
// sub_82684C48 hide, sub_82685AB8 thread) by instruction similarity (0.65, 0.74
// and 0.59, each well ahead of the next candidate) and by their callees; the
// hide calls the same 67-instruction helper between the same two imports. The
// hooks bracket the show and the hide with the flag and, in the native mode,
// record each loading with its Swaps and duration.
//
// sub_827B6A18 is the loader of a world file (".wow", the string it reads at
// 0x820D6A60), paired with Rise's sub_8264B3B0 (similarity 0.65, the same
// callees in the same order): it takes the file's key in r3 and looks the file
// up with it. Nothing calls it directly. The hook notes the key before the
// load, so the pipelines of the first draws of the world are recorded with it,
// and posts the pipelines the list knows for that world to the asynchronous
// threads (shaders/pipelines.h), which compile at the highest priority while
// the loading screen is up. In Rise a world is a burst of some sixty .wow
// files and the last key of the burst identifies it; how Broken Bond groups
// its files was not measured.
#include "gpu/common/title_loading.h"
#include "gpu/host/services.h"
#include "network/roam_net.h"
#include "gpu/d3d/d3d.h"
#include "gpu/d3d/frame.h"
#include "gpu/shaders/pipelines.h"
#include <chrono>
#include <fmt/format.h>
#include <rex/cvar.h>
#include <rex/hook.h>
#include <rex/logging.h>

REXCVAR_DEFINE_BOOL(free_roam_trace, false, "broken_bond/Development",
                    "Trace selected startup and Konoha world-load evidence to the session log");

extern "C" void __imp__sub_827F83E8(PPCContext& __restrict, uint8_t*);
extern "C" void __imp__sub_827F7F50(PPCContext& __restrict, uint8_t*);
extern "C" void __imp__sub_827B6A18(PPCContext& __restrict, uint8_t*);
extern "C" void __imp__sub_827B40E0(PPCContext& __restrict, uint8_t*);

namespace {
std::atomic<uint64_t> loading_swap_begin{0};
std::atomic<int64_t> loading_began_ns{0};

// Names and IDs checked against the supported disc's BF64 catalog. A streamed
// resource (including Human_Player) is not evidence that the player is spawned,
// that the area is active, or that gameplay input has been enabled.
const char* RoamLandmark(uint32_t key) {
  switch (key) {
    case gpu::kTitleMenuWorldKey: return "StartMenu";
    case 0x02000273: return "Human_Player";
    case 0x3f00ca5b: return "Prologue";
    case 0x56006cbc: return "Prologue_Fight_Arena";
    case 0x580027bc: return "Demo_E3Demo_KonohaG01";
    case 0xe1000ff3: return "KonohaG01";
    default: return nullptr;
  }
}
}  // namespace

REX_HOOK_RAW(sub_827F83E8) {
  gpu::title_loadings.fetch_add(1, std::memory_order_relaxed);
  loading_swap_begin.store(gpu::swaps.load(std::memory_order_relaxed), std::memory_order_relaxed);
  loading_began_ns.store(std::chrono::steady_clock::now().time_since_epoch().count(), std::memory_order_relaxed);
  gpu::title_loading.store(true, std::memory_order_relaxed);
  if (REXCVAR_GET(free_roam_trace)) {
    REXLOG_INFO("[roam-trace] load-screen begin={} caller={:08x}",
                gpu::title_loadings.load(std::memory_order_relaxed), uint32_t(ctx.lr));
  }
  __imp__sub_827F83E8(ctx, base);
}

REX_HOOK_RAW(sub_827F7F50) {
  const uint32_t caller = uint32_t(ctx.lr);
  __imp__sub_827F7F50(ctx, base);
  const bool was_loading = gpu::title_loading.exchange(false, std::memory_order_relaxed);
  if (REXCVAR_GET(free_roam_trace) && was_loading) {
    REXLOG_INFO("[roam-trace] load-screen end={} caller={:08x}",
                gpu::title_loadings.load(std::memory_order_relaxed), caller);
  }
  if (!was_loading || !gpu::Active()) return;
  const auto began = std::chrono::steady_clock::time_point(
      std::chrono::steady_clock::duration(loading_began_ns.load(std::memory_order_relaxed)));
  const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - began);
  gpu::host::Record("native-d3d-title-loading", fmt::format("\"number\":{},\"ms\":{},\"swap_begin\":{},\"swap_end\":{}",
                                                            gpu::title_loadings.load(std::memory_order_relaxed), ms.count(),
                                                            loading_swap_begin.load(std::memory_order_relaxed),
                                                            gpu::swaps.load(std::memory_order_relaxed)));
}

REX_HOOK_RAW(sub_827B6A18) {
  const uint32_t key = ctx.r3.u32;
  if (key == 0 || key == 0xFFFFFFFFu) return __imp__sub_827B6A18(ctx, base);
  gpu::world_key.store(key, std::memory_order_relaxed);
  const uint32_t number = gpu::world_loads.fetch_add(1, std::memory_order_relaxed) + 1;
  const bool active = gpu::Active();
  // The player's pipeline list takes the pipelines created since its last
  // save, only while the loading screen shows: most world loads stream areas
  // in during play, where the save could cost frames.
  if (active && gpu::TitleLoading()) gpu::SavePlayerPipelines("loading-screen");
  const uint64_t swap = gpu::swaps.load(std::memory_order_relaxed);
  const auto began = std::chrono::steady_clock::now();
  const gpu::WorldPrefetch prefetch = active ? gpu::PrefetchWorldPipelines(key) : gpu::WorldPrefetch{};
  const char* landmark = REXCVAR_GET(free_roam_trace) ? RoamLandmark(key) : nullptr;
  const uint32_t caller = uint32_t(ctx.lr);
  const bool loading_at_entry = landmark && gpu::TitleLoading();
  __imp__sub_827B6A18(ctx, base);
  if (landmark) {
    REXLOG_INFO("[roam-trace] sector seq={} key={:08x} name={} loaded={} caller={:08x} "
                "loading_begin={} loading_end={} swap={}",
                number, key, landmark, ctx.r3.u32 != 0, caller, loading_at_entry,
                gpu::TitleLoading(), swap);
  }
  // A world is some sixty files (its sectors); only the ones the list knows
  // are recorded. The pipelines by world are in pipelines.json.
  if (!active || !prefetch.listed) return;
  const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - began);
  gpu::host::Record("native-d3d-world-loading",
                    fmt::format("\"number\":{},\"key\":\"{:08x}\",\"loaded\":{},\"ms\":{},\"swap\":{},"
                                "\"title_loading\":{},\"listed\":{},\"posted\":{},\"present\":{},\"unresolved\":{}",
                                number, key, ctx.r3.u32 != 0, ms.count(), swap, gpu::TitleLoading(), prefetch.listed,
                                prefetch.posted, prefetch.present, prefetch.unresolved));
}

// This records the request at the original queue, not merely its eventual WOW
// sector callback. The opcode and value are raw guest arguments, not proof of
// WOL selection or player spawn. Do not retain or dereference requests.
//
// The network free-roam mode (roam_network, network/roam_net.h) is the one
// exception: Story's first transition queues the prologue WOL 5100c709
// (opcodes 2 and 3); with the mode on, that pair is redirected to the
// original E3 demo WOL 580027bd, the walkable Konoha of the demo, so every
// client enters the same open world instead of the prologue fight. Nothing
// else is substituted, and nothing changes with the mode off.
REX_HOOK_RAW(sub_827B40E0) {
  if (REXCVAR_GET(free_roam_trace)) {
    REXLOG_INFO("[roam-trace] world-request opcode={} value={:08x} caller={:08x}",
                ctx.r4.u32, ctx.r5.u32, uint32_t(ctx.lr));
  }
  if (REXCVAR_GET(roam_network) && ctx.r5.u32 == 0x5100C709u &&
      (ctx.r4.u32 == 2 || ctx.r4.u32 == 3)) {
    ctx.r5.u32 = 0x580027BD;
    REXLOG_INFO("[roam-net] free-roam world request opcode={} 5100c709 -> 580027bd (Konoha demo)",
                ctx.r4.u32);
  }
  __imp__sub_827B40E0(ctx, base);
}
