// The standard input frames (input_standard.h). No sockets and no device
// access live here: producers call PushVirtualFrame, the guest reads
// through VirtualPadDriver.

#include "input_standard.h"

#include <algorithm>
#include <cmath>
#include <cstring>

REXCVAR_DEFINE_UINT32(standard_virtual_pads, 0, "broken_bond/Online",
                      "Standard virtual pads fed by the online input layer (0-4, default off)");

namespace broken_bond::input_std {
namespace {

void Put16(std::array<uint8_t, 16>& out, size_t at, uint16_t value) {
  out[at] = uint8_t(value);
  out[at + 1] = uint8_t(value >> 8);
}
void Put32(std::array<uint8_t, 16>& out, size_t at, uint32_t value) {
  Put16(out, at, uint16_t(value));
  Put16(out, at + 2, uint16_t(value >> 16));
}
uint16_t Get16(const std::array<uint8_t, 16>& in, size_t at) {
  return uint16_t(in[at]) | uint16_t(uint16_t(in[at + 1]) << 8);
}
uint32_t Get32(const std::array<uint8_t, 16>& in, size_t at) {
  return uint32_t(Get16(in, at)) | uint32_t(Get16(in, at + 2)) << 16;
}

void ClampPair(int16_t& x, int16_t& y) {
  const double vx = x, vy = y;
  const double length = std::hypot(vx, vy);
  if (length <= 32767.0 || length == 0.0)
    return;
  const double scale = 32767.0 / length;
  x = int16_t(std::lround(vx * scale));
  y = int16_t(std::lround(vy * scale));
}

}  // namespace

FrameContent ContentOf(const InputFrame& frame) {
  return {frame.buttons, frame.lt, frame.rt, frame.lx, frame.ly, frame.rx, frame.ry};
}

InputFrame FrameFromState(const rex::input::X_INPUT_STATE& state) {
  const auto& pad = state.gamepad;
  return {0,
          uint16_t(pad.buttons),
          pad.left_trigger,
          pad.right_trigger,
          int16_t(pad.thumb_lx),
          int16_t(pad.thumb_ly),
          int16_t(pad.thumb_rx),
          int16_t(pad.thumb_ry)};
}

void FillState(const InputFrame& frame, uint32_t packet, rex::input::X_INPUT_STATE* out) {
  std::memset(out, 0, sizeof(*out));
  out->packet_number = packet;
  out->gamepad.buttons = frame.buttons;
  out->gamepad.left_trigger = frame.lt;
  out->gamepad.right_trigger = frame.rt;
  out->gamepad.thumb_lx = frame.lx;
  out->gamepad.thumb_ly = frame.ly;
  out->gamepad.thumb_rx = frame.rx;
  out->gamepad.thumb_ry = frame.ry;
}

void ClampSticks(InputFrame& frame) {
  ClampPair(frame.lx, frame.ly);
  ClampPair(frame.rx, frame.ry);
}

void Sanitize(InputFrame& frame) {
  frame.buttons &= kValidButtons;
  ClampSticks(frame);
}

std::array<uint8_t, 16> Pack(const InputFrame& frame) {
  std::array<uint8_t, 16> out{};
  Put32(out, 0, frame.tick);
  Put16(out, 4, frame.buttons);
  out[6] = frame.lt;
  out[7] = frame.rt;
  Put16(out, 8, uint16_t(frame.lx));
  Put16(out, 10, uint16_t(frame.ly));
  Put16(out, 12, uint16_t(frame.rx));
  Put16(out, 14, uint16_t(frame.ry));
  return out;
}

bool Unpack(const std::array<uint8_t, 16>& bytes, InputFrame& out) {
  out.tick = Get32(bytes, 0);
  out.buttons = Get16(bytes, 4);
  out.lt = bytes[6];
  out.rt = bytes[7];
  out.lx = int16_t(Get16(bytes, 8));
  out.ly = int16_t(Get16(bytes, 10));
  out.rx = int16_t(Get16(bytes, 12));
  out.ry = int16_t(Get16(bytes, 14));
  return true;
}

bool TickSource::Push(const InputFrame& frame) {
  InputFrame copy = frame;
  Sanitize(copy);
  std::lock_guard lock(mutex_);
  if (last_sampled_ && copy.tick <= *last_sampled_)
    return false;  // Too late: that tick was already served.
  for (const auto& held : frames_)
    if (held.tick == copy.tick)
      return false;  // Duplicate tick.
  const auto at = std::lower_bound(frames_.begin(), frames_.end(), copy.tick,
                                   [](const InputFrame& held, uint32_t tick) { return held.tick < tick; });
  frames_.insert(at, copy);
  while (frames_.size() > 512)
    frames_.pop_front();
  return true;
}

InputFrame TickSource::Sample(uint32_t tick) const {
  std::lock_guard lock(mutex_);
  if (!last_sampled_ || tick > *last_sampled_)
    last_sampled_ = tick;
  InputFrame out;
  out.tick = tick;
  size_t held_at = frames_.size();
  for (size_t i = 0; i < frames_.size(); ++i) {
    if (frames_[i].tick <= tick)
      held_at = i;
    else
      break;
  }
  if (held_at == frames_.size())
    return out;  // Nothing at or before the tick: neutral.
  out = frames_[held_at];
  out.tick = tick;
  // Everything before the held frame can never be served again.
  frames_.erase(frames_.begin(), frames_.begin() + static_cast<long>(held_at));
  return out;
}

InputFrame TickSource::Latest() const {
  std::lock_guard lock(mutex_);
  if (frames_.empty()) {
    InputFrame out;
    out.tick = last_sampled_.value_or(0);
    return out;
  }
  return frames_.back();
}

void TickSource::Reset() {
  std::lock_guard lock(mutex_);
  frames_.clear();
  last_sampled_.reset();
}

VirtualPadDriver::VirtualPadDriver(std::vector<std::shared_ptr<TickSource>> sources)
    : rex::input::InputDriver(nullptr, 0) {
  sources.resize(std::min(sources.size(), kMaxPlayers));
  for (auto& source : sources)
    if (!source)
      source = std::make_shared<TickSource>();
  sources_ = std::move(sources);
  last_.assign(sources_.size(), Last{});
}

void VirtualPadDriver::EnumerateDevices(std::vector<rex::input::DeviceInfo>& out) {
  for (size_t i = 0; i < sources_.size(); ++i) {
    rex::input::DeviceInfo info{};
    info.id = rex::input::DeviceId(uint64_t(i) + 1);
    info.key = "virtual:" + std::to_string(i);
    info.name = "Standard virtual pad " + std::to_string(i);
    info.synthetic = true;
    out.push_back(info);
  }
}

rex::X_RESULT VirtualPadDriver::GetDeviceState(rex::input::DeviceId id,
                                               rex::input::X_INPUT_STATE* out_state) {
  const uint64_t raw = uint64_t(id);
  if (raw == 0 || raw > sources_.size())
    return X_ERROR_DEVICE_NOT_CONNECTED;
  const size_t player = size_t(raw - 1);
  const InputFrame frame = sources_[player]->Latest();
  uint32_t packet = 0;
  {
    std::lock_guard lock(mutex_);
    auto& last = last_[player];
    const auto content = ContentOf(frame);
    if (!last.seen || !(last.content == content))
      ++last.packet;
    last.content = content;
    last.seen = true;
    packet = last.packet;
  }
  if (out_state)
    FillState(frame, packet, out_state);
  return X_ERROR_SUCCESS;
}

rex::X_RESULT VirtualPadDriver::GetDeviceCapabilities(
    rex::input::DeviceId id, uint32_t, rex::input::X_INPUT_CAPABILITIES* out_caps) {
  const uint64_t raw = uint64_t(id);
  if (raw == 0 || raw > sources_.size())
    return X_ERROR_DEVICE_NOT_CONNECTED;
  if (out_caps) {  // A standard gamepad, as the SDK's NOP driver reports it.
    std::memset(out_caps, 0, sizeof(*out_caps));
    out_caps->type = 0x01;
    out_caps->sub_type = 0x01;
    out_caps->gamepad.buttons = kValidButtons;
    out_caps->gamepad.left_trigger = 0xFF;
    out_caps->gamepad.right_trigger = 0xFF;
    out_caps->gamepad.thumb_lx = int16_t(0x7FFF);
    out_caps->gamepad.thumb_ly = int16_t(0x7FFF);
    out_caps->gamepad.thumb_rx = int16_t(0x7FFF);
    out_caps->gamepad.thumb_ry = int16_t(0x7FFF);
    out_caps->vibration.left_motor_speed = 0xFFFF;
    out_caps->vibration.right_motor_speed = 0xFFFF;
  }
  return X_ERROR_SUCCESS;
}

rex::X_RESULT VirtualPadDriver::SetDeviceVibration(rex::input::DeviceId id,
                                                     rex::input::X_INPUT_VIBRATION*) {
  const uint64_t raw = uint64_t(id);
  return raw >= 1 && raw <= sources_.size() ? X_ERROR_SUCCESS
                                            : X_ERROR_DEVICE_NOT_CONNECTED;
}

rex::X_RESULT VirtualPadDriver::GetDeviceKeystroke(rex::input::DeviceId id, uint32_t,
                                                     rex::input::X_INPUT_KEYSTROKE*) {
  const uint64_t raw = uint64_t(id);
  return raw >= 1 && raw <= sources_.size() ? X_ERROR_EMPTY
                                            : X_ERROR_DEVICE_NOT_CONNECTED;
}

namespace {
class CompositeAssignmentImpl final : public rex::input::DeviceAssignment {
 public:
  CompositeAssignmentImpl(std::unique_ptr<rex::input::DeviceAssignment> fallback, size_t pads)
      : fallback_(std::move(fallback)), pads_(pads) {}
  void OnDevicesChanged(const std::vector<rex::input::DeviceInfo>& devices) override {
    {
      std::lock_guard lock(mutex_);
      devices_ = devices;
    }
    if (fallback_)
      fallback_->OnDevicesChanged(devices);
  }
  void DevicesForUser(uint32_t user, std::vector<rex::input::DeviceId>& out) const override {
    out.clear();
    if (fallback_)
      fallback_->DevicesForUser(user, out);
    if (user >= pads_)
      return;
    const std::string key = "virtual:" + std::to_string(user);
    std::lock_guard lock(mutex_);
    for (const auto& device : devices_)
      if (device.key == key &&
          std::find(out.begin(), out.end(), device.id) == out.end())
        out.push_back(device.id);
  }

 private:
  std::unique_ptr<rex::input::DeviceAssignment> fallback_;
  size_t pads_;
  mutable std::mutex mutex_;
  std::vector<rex::input::DeviceInfo> devices_;
};
}  // namespace

std::unique_ptr<rex::input::DeviceAssignment> CompositeAssignment(
    std::unique_ptr<rex::input::DeviceAssignment> fallback, size_t virtual_pads) {
  return std::make_unique<CompositeAssignmentImpl>(std::move(fallback),
                                               std::min(virtual_pads, kMaxPlayers));
}

std::shared_ptr<TickSource> VirtualSource(size_t player) {
  static std::array<std::shared_ptr<TickSource>, kMaxPlayers> sources = {
      std::make_shared<TickSource>(), std::make_shared<TickSource>(),
      std::make_shared<TickSource>(), std::make_shared<TickSource>()};
  if (player >= kMaxPlayers)
    return nullptr;
  return sources[player];
}

bool PushVirtualFrame(size_t player, const InputFrame& frame) {
  const auto source = VirtualSource(player);
  return source && source->Push(frame);
}

void ResetVirtualPads() {
  for (size_t i = 0; i < kMaxPlayers; ++i)
    VirtualSource(i)->Reset();
}

}  // namespace broken_bond::input_std
