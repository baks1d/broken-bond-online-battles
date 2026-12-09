// The standard input frames (src/input_standard.h): the 16-byte wire form,
// sanitizing, tick-ordered hold-last sources, the virtual pad driver and
// its composite assignment. No devices, sockets or game.

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <memory>
#include <vector>

#include "input_standard.h"

namespace {
int failures = 0;
void Check(bool ok, const char* what) {
  if (!ok) {
    std::fprintf(stderr, "FAILED: %s\n", what);
    ++failures;
  }
}
}  // namespace

int main() {
  using namespace broken_bond::input_std;
  using rex::input::DeviceId;
  using rex::input::DeviceInfo;

  // Wire form: little-endian tick first, then the pad content, round-trip.
  const InputFrame wire{0xDEADBEEFu, 0xF3FF, 1, 254, -32768, 32767, -1, 0};
  const auto bytes = Pack(wire);
  Check(bytes[0] == 0xEF && bytes[1] == 0xBE && bytes[2] == 0xAD && bytes[3] == 0xDE,
        "pack tick little-endian");
  InputFrame back{};
  Check(Unpack(bytes, back) && back == wire, "pack/unpack round-trip");
  Check(Pack(InputFrame{}).size() == 16, "wire size");

  // Sanitize: reserved button bits are masked, sticks land on the circle.
  InputFrame dirty{7, 0xFFFF, 3, 4, 32767, 32767, -32768, 0};
  Sanitize(dirty);
  Check(dirty.buttons == kValidButtons, "sanitize masks reserved buttons");
  Check(dirty.lx > 23000 && dirty.lx < 23300 && dirty.ly > 23000 && dirty.ly < 23300,
        "sanitize clamps stick pair to the circle");
  Check(dirty.rx == -32767 && dirty.ry == 0, "sanitize keeps an in-range axis");

  // Conversions with the guest-visible state keep every field.
  rex::input::X_INPUT_STATE state{};
  state.packet_number = 9;
  state.gamepad.buttons = 0x2000;
  state.gamepad.left_trigger = 7;
  state.gamepad.right_trigger = 8;
  state.gamepad.thumb_lx = 100;
  state.gamepad.thumb_ly = -200;
  state.gamepad.thumb_rx = 300;
  state.gamepad.thumb_ry = -400;
  const InputFrame frame = FrameFromState(state);
  Check(frame.tick == 0 && frame.buttons == 0x2000 && frame.lt == 7 && frame.rt == 8 &&
            frame.lx == 100 && frame.ly == -200 && frame.rx == 300 && frame.ry == -400,
        "frame from state");
  rex::input::X_INPUT_STATE filled{};
  FillState(frame, 42, &filled);
  Check(filled.packet_number == 42 && filled.gamepad.buttons == 0x2000 &&
            filled.gamepad.thumb_ry == -400,
        "state from frame");

  // TickSource: hold-last sampling, duplicates and late frames dropped,
  // out-of-order pushes inside the window accepted.
  TickSource source;
  const InputFrame neutral10 = source.Sample(9);
  Check(neutral10.tick == 9 && neutral10.Neutral(), "sample before first frame is neutral");
  Check(source.Push({10, 0x1000, 0, 0, 0, 0, 0, 0}), "push tick 10");
  Check(source.Push({12, 0, 0, 0, 0, 10000, 0, 0}), "push tick 12");
  Check(source.Push({11, 0x2000, 0, 0, 0, 0, 0, 0}), "push tick 11 out of order");
  Check(!source.Push({11, 0x4000, 0, 0, 0, 0, 0, 0}), "duplicate tick rejected");
  const InputFrame at10 = source.Sample(10);
  Check(at10.tick == 10 && at10.buttons == 0x1000, "sample tick 10");
  const InputFrame at11 = source.Sample(11);
  Check(at11.tick == 11 && at11.buttons == 0x2000, "sample tick 11 re-stamped");
  Check(!source.Push({11, 0x8000, 0, 0, 0, 0, 0, 0}), "late frame rejected");
  const InputFrame at13 = source.Sample(13);
  Check(at13.tick == 13 && at13.ly == 10000, "sample holds last frame across a gap");
  Check(source.Latest().tick == 12 && source.Latest().ly == 10000, "latest frame");
  source.Reset();
  Check(source.Latest().Neutral() && source.Sample(1).Neutral(), "reset clears the source");

  // VirtualPadDriver: standard capabilities, held frames, packet bumps
  // only on content change, unknown devices rejected.
  auto pad_source = std::make_shared<TickSource>();
  VirtualPadDriver driver({pad_source});
  Check(driver.Setup() == X_STATUS_SUCCESS, "driver setup");
  std::vector<DeviceInfo> devices;
  driver.EnumerateDevices(devices);
  Check(devices.size() == 1 && devices[0].key == "virtual:0" && devices[0].synthetic,
        "one virtual device");
  const DeviceId id = devices[0].id;
  rex::input::X_INPUT_STATE pad_state{};
  Check(driver.GetDeviceState(id, &pad_state) == X_ERROR_SUCCESS && pad_state.gamepad.buttons == 0 &&
            pad_state.packet_number != 0,
        "virtual pad connected and neutral before frames");
  const uint32_t first_packet = pad_state.packet_number;
  Check(pad_source->Push({1, 0x1000, 0, 0, 16384, 0, 0, 0}), "push pad frame");
  Check(driver.GetDeviceState(id, &pad_state) == X_ERROR_SUCCESS &&
            pad_state.gamepad.buttons == 0x1000 && pad_state.gamepad.thumb_lx == 16384 &&
            pad_state.packet_number != first_packet,
        "virtual pad serves the pushed frame");
  const uint32_t changed_packet = pad_state.packet_number;
  Check(pad_source->Push({2, 0x1000, 0, 0, 16384, 0, 0, 0}), "push same content next tick");
  Check(driver.GetDeviceState(id, &pad_state) == X_ERROR_SUCCESS &&
            pad_state.packet_number == changed_packet,
        "packet holds while content holds");
  rex::input::X_INPUT_CAPABILITIES caps{};
  Check(driver.GetDeviceCapabilities(id, 0, &caps) == X_ERROR_SUCCESS &&
            caps.gamepad.buttons == kValidButtons,
        "standard capabilities");
  Check(driver.GetDeviceKeystroke(id, 0, nullptr) == X_ERROR_EMPTY, "no keystrokes on a pad");
  Check(driver.GetDeviceState(DeviceId(99), &pad_state) == X_ERROR_DEVICE_NOT_CONNECTED,
        "unknown device rejected");

  // CompositeAssignment: fallback routing plus virtual:N to player N.
  auto assignment = CompositeAssignment(std::make_unique<rex::input::SlotAssignment>(), 1);
  DeviceInfo local{};
  local.id = DeviceId(7);
  local.ordinal = 1;
  local.key = "pad-local";
  std::vector<DeviceInfo> all = devices;
  all.push_back(local);
  assignment->OnDevicesChanged(all);
  std::vector<DeviceId> user0, user1;
  assignment->DevicesForUser(0, user0);
  assignment->DevicesForUser(1, user1);
  Check(std::count(user0.begin(), user0.end(), id) == 1, "virtual pad assigned once to player 0");
  Check(std::find(user1.begin(), user1.end(), local.id) != user1.end() &&
            std::find(user1.begin(), user1.end(), id) == user1.end(),
        "fallback routing kept for player 1");

  // The producer registry the network layer will push through.
  ResetVirtualPads();
  Check(PushVirtualFrame(1, {5, 0x2000, 0, 0, 0, 0, 0, 0}) && VirtualSource(1)->Latest().buttons == 0x2000,
        "registry push");
  Check(!PushVirtualFrame(kMaxPlayers, {6, 0, 0, 0, 0, 0, 0, 0}), "registry bounds");
  ResetVirtualPads();

  if (failures == 0)
    std::printf("input_standard: all checks passed\n");
  return failures ? 1 : 0;
}
