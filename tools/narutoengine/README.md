# NarutoEngine — Konoha stage 02

This directory is an opt-in standalone research prototype. It deliberately does not change the original host, generated code, SDK patches, existing free-roam server, or battle protocol.

## What is grounded in the fork

- `docs/online-server.md`: loading request 580027bd; observed network key 580027bc; recorded spawn (172.958,-15.328,-1.944). Do not treat the spawn as the Hokage plaza.
- `src/gpu/interpolation/transforms.h`: ObjectSample.values[12..14] contains the object translation. The callback has transient guest addresses.
- `src/network/roam_net.cpp`: OnViewStart is already registered through SetViewStartCallback. If integrating the observer, extend that callback on its owning thread; do not register a second callback. Copy the position only after player identification and world validation, before remote display overrides. Do not retain guest addresses.
- `src/studies/export_trace.cpp`: REX_EXPORT_TRACE records file read requests; pending IO is not proof of completed reads or identified models.
- Guest coordinate units are uncalibrated. The current 64-unit sector size is a configurable placeholder, not a measured physical length.

## Build and test without original game files

From repository root:

```sh
cmake -S tools/narutoengine/native -B build/narutoengine
cmake --build build/narutoengine --config Release
ctest --test-dir build/narutoengine -C Release --output-on-failure
python tools/narutoengine/world_tool.py self-test
python -m unittest discover -s tools/narutoengine -p "test_*.py"
```

These tests exercise synthetic data only. They are not a validation of guest integration or of 32 real players.

## Components and limits

- native/world_runtime.h: sector request planning and same-world distance filtering; no actual guest resource loader.
- native/resource_cache.h: byte cache with explicit payload budget and pinned immutable entries; excludes temporary IO, GPU and allocator overhead.
- native/world_wire.h: versioned network-order input and snapshot payloads, strict decoding; no sockets or authentication. Up to 32 snapshot entities fit within 788 payload bytes.
- native/entities.h: generational IDs; no guest object creation.
- native/collision.h: conservative swept XY rectangle collision; not the original 3D physics, no navigation mesh or player-player collision.
- native/region.h: bounded, fixed-step input simulation; not connected to NRSTATE/NRBATTLE, no authentication, no combat, no network listener.
- native/guest_observer.h: copy-only transform adapter with explicit world reset. The caller must drain the old backend before restart, and discard stale completions.
- world_store.py: SQLite character position and ownership, optimistic revisions and idempotent transfer requests. Single shared database prototype; no distributed authentication, leases, capacity reservation, inventory or economy migration.
- world_tool.py: manifest editor (2D), asset index and read-request analysis.
- guest_trace.py: extract coordinates from existing PLAYER trace lines; never share raw logs, which can include profile tokens.
- publish_world.py: metadata and hashes only; no original asset redistribution. Draft checks are not a signature or independent certification of landmarks.

## Evidence needed from Dot / live game owner

1. Confirm the guest executable revision and world IDs, walk to the Hokage residence and plaza with net_trace_objects enabled. Mark the exact PLAYER samples for doorway, plaza center, spawn and approach paths. Capture scale, axes and floor elevation.
2. Provide sanitized coordinates, archive names and relevant read ranges from the trace, not full logs, protected textures, game executables or profile tokens. Determine which archive entries are the actual Hokage building mesh, materials and collision geometry.
3. Identify real generated functions for scene request/load completion, object allocation/init/destroy, and asset ownership. Record argument layouts, guest thread requirements and rollback behavior with evidence. Confirm whether original map can be reused whole.
4. Determine whether a game entity can be instantiated without a companion mesh and independently destroyed, and whether character simulation supports additional instances. No raw address guesses.
5. Check compatibility of these isolated modules with the latest XSession/LinkApp changes. Avoid changing the working online-battles branch until tests and review.

Example local capture processing:

```sh
python tools/narutoengine/guest_trace.py extract local-game.log points.json
python tools/narutoengine/guest_trace.py mark tools/narutoengine/worlds/konoha.json local-game.log hokage_square 1234 konoha-draft.json
python tools/narutoengine/world_tool.py trace export.log local-reads.json
```

The example line number is illustrative. A position from a trace does not establish a landmark's identity. Verify it visually before reviewing the manifest. Keep all capture files outside Git.

## Integration gates

1. Build standalone tests on Linux and Windows.
2. Use the existing original Konoha route and verify free walking, then identify Hokage landmarks.
3. Attach observer read-only; ensure original rendering and networking still work.
4. Implement a measured resource backend on a single test object. Confirm load, unload, collision, correct memory ownership and frame times.
5. Add a real regional transport and authenticated identities; only then integrate the standalone simulation if it agrees with original character movement and combat.
6. Validate with 2, 4, 8, 16, 32 actual clients, measure FPS, memory and bandwidth. Keep compatibility with existing battles.
