// Experimental NRWORLD binary payloads; transport/authentication not included.
// Unrelated to the existing NRSTATE and NRBATTLE protocols.
#pragma once
#include "region.h"
#include <bit>
#include <limits>
#include <span>
namespace narutoengine::wire {
static_assert(sizeof(float)==4 && std::numeric_limits<float>::is_iec559);
using Packet=std::vector<std::uint8_t>;
inline constexpr std::size_t kMaxPacket=1200;
inline constexpr std::uint32_t kInputMagic=0x4e574901; // NWI, version 1
inline constexpr std::uint32_t kSnapshotMagic=0x4e575301; // NWS, version 1
inline void U32(Packet& p,std::uint32_t v) {
  for(int n=24;n>=0;n-=8) p.push_back(static_cast<std::uint8_t>(v>>n));
}
inline void U64(Packet& p,std::uint64_t v) {
  U32(p,static_cast<std::uint32_t>(v>>32)); U32(p,static_cast<std::uint32_t>(v));
}
inline void F32(Packet& p,float v) { U32(p,std::bit_cast<std::uint32_t>(v)); }
struct Reader {
  std::span<const std::uint8_t> bytes;
  std::size_t off=0;
  bool U32(std::uint32_t& v) {
    if(bytes.size()-off<4) return false;
    v=0; for(int i=0;i<4;++i) v=(v<<8)|bytes[off++];
    return true;
  }
  bool U64(std::uint64_t& v) {
    std::uint32_t hi,lo;
    if(!U32(hi)||!U32(lo)) return false;
    v=(std::uint64_t(hi)<<32)|lo;return true;
  }
  bool F32(float& v) {
    std::uint32_t bits;if(!U32(bits)) return false;
    v=std::bit_cast<float>(bits); return std::isfinite(v);
  }
  bool Done() const { return off==bytes.size(); }
};
struct InputMessage { std::uint32_t world; Input input; };
inline bool ValidInput(const InputMessage& m) {
  return m.world && m.input.sequence && std::isfinite(m.input.x) &&
    std::isfinite(m.input.y) && std::abs(m.input.x)<=1 && std::abs(m.input.y)<=1;
}
inline Packet Encode(const InputMessage& m) {
  if(!ValidInput(m)) throw std::invalid_argument("invalid input packet");
  Packet p; p.reserve(24);
  U32(p,kInputMagic); U32(p,m.world); U64(p,m.input.sequence);
  F32(p,float(m.input.x)); F32(p,float(m.input.y)); return p;
}
inline std::optional<InputMessage> DecodeInput(std::span<const std::uint8_t> bytes) {
  if(bytes.size()!=24) return std::nullopt;
  Reader r{bytes}; InputMessage m{};std::uint32_t magic;float x,y;
  if(!r.U32(magic)||magic!=kInputMagic||!r.U32(m.world)||
     !r.U64(m.input.sequence)||!r.F32(x)||!r.F32(y)||!r.Done()) return std::nullopt;
  m.input.x=x; m.input.y=y;
  return ValidInput(m)?std::optional<InputMessage>(m):std::nullopt;
}
struct SnapshotMessage {
  std::uint32_t world;
  std::uint64_t tick;
  std::vector<PlayerSnapshot> players;
};
inline Packet Encode(const SnapshotMessage& m) {
  if(!m.world || m.players.size()>32) throw std::invalid_argument("snapshot bounds");
  Packet p; p.reserve(20+24*m.players.size());
  U32(p,kSnapshotMagic);U32(p,m.world);U64(p,m.tick);U32(p,std::uint32_t(m.players.size()));
  std::set<std::uint32_t> ids;
  for(const auto& row:m.players) {
    if(!row.id||!ids.insert(row.id).second||!Valid(row.position))
      throw std::invalid_argument("invalid snapshot entity");
    U32(p,row.id);F32(p,float(row.position.x));F32(p,float(row.position.y));
    F32(p,float(row.position.z));U64(p,row.acknowledged);
  }
  return p;
}
inline std::optional<SnapshotMessage> DecodeSnapshot(std::span<const std::uint8_t> bytes) {
  if(bytes.size()<20||bytes.size()>kMaxPacket) return std::nullopt;
  Reader r{bytes};SnapshotMessage m{};std::uint32_t magic,count;
  if(!r.U32(magic)||magic!=kSnapshotMagic||!r.U32(m.world)||!m.world||
     !r.U64(m.tick)||!r.U32(count)||count>32||bytes.size()!=20+24*count)
    return std::nullopt;
  std::set<std::uint32_t> ids;
  for(std::uint32_t i=0;i<count;++i) {
    PlayerSnapshot row{};float x,y,z;
    if(!r.U32(row.id)||!row.id||!ids.insert(row.id).second||
       !r.F32(x)||!r.F32(y)||!r.F32(z)||!r.U64(row.acknowledged)) return std::nullopt;
    row.position={x,y,z};
    if(!Valid(row.position)) return std::nullopt;
    m.players.push_back(row);
  }
  if(!r.Done()) return std::nullopt;
  return m;
}
} // namespace narutoengine::wire
