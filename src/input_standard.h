// Standard input frames: the one per-player input shape shared by local
// devices, recordings, the live probe and the future online mode.
//
// A frame is a tick-stamped Xbox-layout pad state (buttons, triggers and
// both sticks). Local play already reaches the guest in this shape through
// the configured controls (controls/runtime.h: port routing, remapping and
// dead zones); this layer adds the pieces that path does not have: a
// canonical tick, a fixed 16-byte wire form, stick sanitizing, an ordered
// tick source with hold-last sampling, and virtual pads that a network or
// test producer can feed. Producers push frames with PushVirtualFrame();
// the guest reads them through VirtualPadDriver when the
// standard_virtual_pads cvar enables the pads (0 by default).
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <deque>
#include <memory>
#include <mutex>
#include <optional>
#include <vector>

#include <rex/cvar.h>
#include <rex/input/device_assignment.h>
#include <rex/input/input.h>
#include <rex/input/input_driver.h>

REXCVAR_DECLARE(uint32_t, standard_virtual_pads);

namespace broken_bond::input_std {

// The SDK's X_ERROR_* / X_STATUS_SUCCESS macros name these unqualified.
using rex::X_RESULT;
using rex::X_STATUS;

inline constexpr size_t kMaxPlayers = 4;
// Every XInput button bit except the two reserved ones (0x0C00).
inline constexpr uint16_t kValidButtons = 0xF3FF;
// The guest logic rate the online tick is aligned to (the title's own 30 Hz
// step; rendering interpolates between steps). See docs/configuration.md.
inline constexpr uint32_t kLogicHz = 30;

struct InputFrame {
  uint32_t tick = 0;
  uint16_t buttons = 0;
  uint8_t lt = 0, rt = 0;
  int16_t lx = 0, ly = 0, rx = 0, ry = 0;
  bool operator==(const InputFrame&) const = default;
  bool Neutral() const {
    return buttons == 0 && lt == 0 && rt == 0 && lx == 0 && ly == 0 && rx == 0 && ry == 0;
  }
};

// The pad content of a frame, without its tick.
struct FrameContent {
  uint16_t buttons = 0;
  uint8_t lt = 0, rt = 0;
  int16_t lx = 0, ly = 0, rx = 0, ry = 0;
  bool operator==(const FrameContent&) const = default;
};
FrameContent ContentOf(const InputFrame& frame);

// Conversions to and from the SDK's guest-visible pad state. The tick does
// not cross: the caller owns packet numbering, as every existing driver does.
InputFrame FrameFromState(const rex::input::X_INPUT_STATE& state);
void FillState(const InputFrame& frame, uint32_t packet, rex::input::X_INPUT_STATE* out);

// Masks reserved button bits and clamps each stick pair onto the unit
// circle (the int16 range per axis). Idempotent.
void Sanitize(InputFrame& frame);
void ClampSticks(InputFrame& frame);

// The fixed wire form: tick, buttons, lt, rt, lx, ly, rx, ry, little-endian.
std::array<uint8_t, 16> Pack(const InputFrame& frame);
bool Unpack(const std::array<uint8_t, 16>& bytes, InputFrame& out);

// Thread-safe tick-ordered source with hold-last sampling. Push accepts
// frames in tick order; a frame from an already-sampled tick or with a
// duplicate tick is dropped. Sample(tick) returns the newest frame at or
// before the tick (its content re-stamped with the requested tick), or a
// neutral frame before the first. Latest() is the hold-last view a live
// producer wants. The buffer is bounded; the oldest frames are dropped.
class TickSource {
 public:
  bool Push(const InputFrame& frame);  // Sanitizes its copy; false when dropped.
  InputFrame Sample(uint32_t tick) const;
  InputFrame Latest() const;
  void Reset();

 private:
  mutable std::mutex mutex_;
  mutable std::deque<InputFrame> frames_;
  mutable std::optional<uint32_t> last_sampled_;
};

// A driver serving `virtual:N` pads, one per TickSource. A pad is connected
// (zero states) until its source is fed. GetDeviceState serves Latest() and
// bumps the packet number only when the pad content changes, the same
// contract the replay and live-probe drivers keep. Frames are already in
// standard form: no remapping, dead zones or keypad routing is applied.
class VirtualPadDriver final : public rex::input::InputDriver {
 public:
  explicit VirtualPadDriver(std::vector<std::shared_ptr<TickSource>> sources);
  rex::X_STATUS Setup() override { return X_STATUS_SUCCESS; }
  void EnumerateDevices(std::vector<rex::input::DeviceInfo>& out) override;
  rex::X_RESULT GetDeviceState(rex::input::DeviceId id,
                               rex::input::X_INPUT_STATE* out_state) override;
  rex::X_RESULT GetDeviceCapabilities(rex::input::DeviceId id, uint32_t flags,
                                      rex::input::X_INPUT_CAPABILITIES* out_caps) override;
  rex::X_RESULT SetDeviceVibration(rex::input::DeviceId id,
                                   rex::input::X_INPUT_VIBRATION* vibration) override;
  rex::X_RESULT GetDeviceKeystroke(rex::input::DeviceId id, uint32_t flags,
                                   rex::input::X_INPUT_KEYSTROKE* out_keystroke) override;

 private:
  std::vector<std::shared_ptr<TickSource>> sources_;
  mutable std::mutex mutex_;
  struct Last {
    FrameContent content{};
    uint32_t packet = 0;
    bool seen = false;
  };
  std::vector<Last> last_;
};

// The fallback assignment (the configured local devices) plus virtual:N
// feeding player N. The fallback still sees every device change.
std::unique_ptr<rex::input::DeviceAssignment> CompositeAssignment(
    std::unique_ptr<rex::input::DeviceAssignment> fallback, size_t virtual_pads);

// The four producer-side sources the virtual pads serve. A network layer
// (src/network) pushes remote players' frames here; tests push fixtures.
// Sources are created once and outlive input-system rebuilds.
std::shared_ptr<TickSource> VirtualSource(size_t player);
bool PushVirtualFrame(size_t player, const InputFrame& frame);
void ResetVirtualPads();

}  // namespace broken_bond::input_std
