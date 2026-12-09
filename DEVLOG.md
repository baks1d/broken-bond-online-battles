# Naruto: The Broken Bond Online & World Editor — Development log

## 2026-12-09 — Windows baseline

- Workspace: D:\GameDev\NarutoOnline. D: had 157.9 GiB free before baseline work.
- Windows 11 Pro x64 (10.0.26300); AMD Ryzen 5 5500 (6 cores / 12 threads), 31.9 GiB RAM, NVIDIA GeForce RTX 2060 SUPER (driver 32.0.16.2140).
- Existing tools: Git 2.54.0.windows.1, PowerShell 7, Python 3.14, Visual Studio Build Tools 2022 and 2026. CMake, Ninja, and x64 environment batch files are included with both VS Build Tools versions. Check LLVM/Clang, Windows SDK, and spirv-val before source build.
- Pinned upstream v0.2.0-beta at 9ba129837be8066658e27ed9089b90fdff9b6c37: https://github.com/jorjbarbosa/broken-bond-recomp/releases/tag/v0.2.0-beta
- Verified upstream Windows ZIP SHA-256 39d17750c86315978c04f7757176e61038b57d1bdb8a41ba9b35f20304a7dd2c. Extracted to sibling baseline-v0.2.0-beta. This is not a local source build.
- An existing 7,835,516,928-byte ISO was found in Downloads and used read-only. No torrent was activated or downloaded. Game assets, saves, ISO, extracted files, generated code, and build artifacts do not belong in Git.
- The portable binary reached runtime initialization. The isolated baseline-smoke-data log confirms ISO status ready, Title ID 55530825, short executable identity f940b6c9c39036f7a4aa222b8b6f400b, and native Direct3D 12 selected. In-world gameplay and a fresh source build are separate checks, not yet confirmed.
- Source build reference: https://github.com/jorjbarbosa/broken-bond-recomp/blob/v0.2.0-beta/docs/build-and-run.md
- Source build requires default.xex SHA-256 8f70e79443e36b38e44b6a105dad51fb8909fb615d982753cabaac9b15f0d576 (Media ID 09FFE047, version 0.0.0.3); verify from the extracted copy before generation.

### Integration milestones

1. Build from the pinned source; verify story and Fight Mode separately with isolated save/config roots. Do not equate opening an executable with gameplay.
2. Identify both fighter entities and lifecycle in real Fight Mode. The world-loading hook can observe .wow keys; a streamed key is not proof of a ready arena. WorldChangeStep/MainStep can help gate integration. The renderer observes matrices, not confirmed player identity. Input replay exposes live input, but nondeterminism means it is not a lockstep basis.
3. Validate a dedicated localhost server and two actual game clients displaying the same authoritative fight state before attempting LAN, public access, or capacity tests. Headless results must be labeled separately from real-client tests.
4. Trace real resource reads into isolated scratch logs, then document and parse sample archives read-only. BF64 is an unverified lead, not a scene decoder. Ship editor code, not original assets, and prove one real edited scene can round-trip before promising a full editor.

### Verification update

- Extracted 216 files (3,411,863,317 bytes) from the ISO into the ignored game/ directory with the upstream pinned extractor. The original ISO was not modified. The full default.xex SHA-256 exactly matches the expected revision above; verified both default.xex and xeshader.sdb are ignored by Git.
- A separate launch loaded the extracted copy, started the executable's guest code and initialized native D3D12 on the RTX 2060 SUPER, audio and input. It compiled/loading-screen pipelines; the log also records opening the in-game settings menu. This does not yet verify a rendered Fight Mode or Story scene. The test data is in sibling baseline-gameplay-data; crash reporting was local-only.
- CMake 3.31.6, Ninja 1.12.1, and Windows SDK 10.0.26100.0 verified. Official portable LLVM 19.1.5 archive verified using SHA-256 467d1a73ca938f47734af3baac2e78c5e730285469096ee088bb5c9590cabd70 published in the Bazel toolchains LLVM checksum catalog: https://github.com/bazel-contrib/toolchains_llvm/blob/master/toolchain/distributions/github.jsonc
- A Windows source-build pipeline is queued: patched ReXGlue SDK, C++ generation, then native D3D12 build. The first graphics build is intentionally D3D12-only; upstream Vulkan-backed tests and packaging require separate validation. Local logs go to the sibling build-logs folder.
- Parallel resource inspection verified the original naruto.bf has the BF64 signature and 1,780 indexed records with matching length prefixes. This is a verified archive catalog, not a 3D scene decoder or editor.

### Source-build blocker

- Plume, its four renderer dependencies, and all five pinned XenosRecomp dependencies were downloaded at the expected revisions. LLVM archive checksum matched.
- The recursive ReXGlue checkout reached the pinned submodules but Windows denied creation of git symlinks, including libmspack/cabextract/mspack/lzxd.c; MoltenVK and o1heap also reported permission denied. Upstream explicitly checks libmspack for real symlinks before building. No Developer Mode, registry or policy changes were made. Source compilation cannot begin with this checkout until Windows permits the documented symlink-capable checkout.

### Source checkout unblocked

- The owner approved a one-time elevated Git checkout only. Windows UAC repair completed with exit 0. Only absent mode-120000 symlinks in the incomplete Git submodules were restored; no Windows settings or permissions were changed. Verified libmspack lzxd.c is a real symbolic link and recursive submodules match their pinned commits.
- Project-local LLVM 19.1.5 runs with target x86_64-pc-windows-msvc; no global installation or PATH change.
- Upstream synthetic shader container tests passed: 9/9 with Python 3.14.
- Portable D3D12 baseline reported 7,482 pipelines (6,691 created and 791 already present) with zero failures, and displayed the game window at 30.0 FPS. No Fight Mode or Story scene asserted.
- The separate source build was started without an elevated Windows token; SDK CMake identified Clang 19.1.5 and successfully completed C and C++ ABI checks. Build completion has not yet been verified.

### Native Windows build and smoke test complete

- Built the patched ReXGlue SDK (Release, x64, Clang 19.1.5) from pinned submodules. Generated C++ from the verified default.xex and linked the standard Xenos-plugin port: build/game/broken_bond.exe, 50,724,864 bytes.
- Separately compiled the native Direct3D 12 development port with scripts/build-game-native.ps1 -Backend d3d12 -Jobs 8, pinned Plume and XenosRecomp dependencies, Vulkan disabled, and upstream host tests not enabled. The native shader translator wrote a 5,009-entry library report. Ninja completed and returned 0.
- Native executable: build/native/broken_bond.exe, 83,202,048 bytes, SHA-256 702EAAD209F788019098FECC7E54890044BD8E0C60F0A3138AE2E11773ED2DB5. The runtime identifies dev+6e8f35672866.
- Preserved eight runtime, symbol and default files in sibling builds/d3d12-dev-20261209-702eaad2 with manifest SHA256SUMS.txt; each copy checked against its source. This is a local development checkpoint, not a packaged release, and contains no separate original game files or saves.
- Launched the newly built EXE without elevation, pointing at the verified game directory and sibling source-native-smoke-data (separate saves/config). Native D3D12 identified the RTX 2060 SUPER, initialized the guest function table, audio and input, ran the 30 Hz clock and generated loading-screen pipelines. Log shows the in-game settings menu opened and closed. Crash reports remained local-only. Logs: source-native-smoke-data/logs and build-logs/native-d3d12.log. An actual Fight Mode or Story gameplay scene was not independently verified.
- No server, multiplayer, public network exposure, campaign persistence, or 100-player load test was attempted as part of this build milestone.

### Postgame Free Roam investigation (not playable as a separate mode yet)

- Requirement: boot into the original native world in Konoha with a genuinely completed campaign and normal postgame traversal/unlocks, isolated from the owner's Story saves. An early story scene or demo is not this mode.
- Added opt-in free_roam_trace for bounded evidence from original world request queue sub_827B40E0, original WOW loader sub_827B6A18, and original loading-screen boundaries. No new behavior with the flag off, no input macro, and no guest world-request edits are shipped.
- A clean controlled boot loaded StartMenu (01002e36), including shared Human_Player first, before Story entered Prologue_Fight_Arena (56006cbc). Story's first transition queues WOL 5100c709 via paired opcodes 2 and 3 from 827bda6c / 827bda84. Shared player resources at boot are not evidence of a playable character spawn.
- Scratch-only substitution tests loaded original E3 demo WOL 580027bd and ordinary Konoha list e1000ff4. The demo rendered controllable Naruto moving and turning with companions and active missions. The ordinary list loaded KonohaG01 (e1000ff3). Neither diagnostic produced a complete/native postgame campaign; both only retained the blank save. Substitution code was removed before the final build. Preserved the baseline build and local-only diagnostic evidence separately.
- Original XAM emitted Autosave.ninjasave and PlayerSave1.ninjasave with matching package headers in our scratch profiles only. Save.dat is fixed 163,840 bytes with UBISG and observed big-endian revision 3. In the actual populated opening autosave, offset 37 contains WOL 5100c709 and a zlib stream at offset 789 decoded to 43,960 bytes. A blank save contains ffffffff at offset 37. These observations do not expose completion, inventory, quest, ability, or region flags.
- scripts/run-konoha-checkpoint-capture.ps1 starts original Story with explicit separate data and save folders, no legacy migration and no replay. It can resume only a dedicated capture folder created by this workflow. tools/postgame/save_metadata.py inspects only dedicated roam-* folders scoped under the project and reports envelope details without writing or copying data or claiming completion. Four metadata tests pass plus read-only check on a real scratch opening save. No owner save or third-party save was opened or copied.
- Gate remains closed: no independently verified completed seed and no validated completion/unlock serializer. For acceptance, use a genuinely completed scratch profile, restart through the native load route into controllable Naruto in Konoha without the prologue, verify postgame map/remaining-world-coin evidence, travel into an unlocked region, and test a traversal ability plus previously blocked route such as River Crossing toward Orochimaru's secret lair. Only then bind a real startup entry to the dedicated native load path. Do not equate this with installing DLC, Xbox Live, or every achievement.

### Native late-story load investigation

- No completed save is available. Used only the game's own original retail archive and saves generated by our isolated test instances; no personal or third-party save was opened or used.
- Verified related-title checksum hypothesis on all six original scratch saves: offset 9 stores big-endian complement of CRC32 over bytes starting at offset 13, including padding. Two populated native opening autosaves contain three contiguous zlib streams from offset 789, decoded sizes 43,960, 2,880, and 684 bytes. Stream 1 differed by 154 decoded bytes across matched early scratch runs; streams 2 and 3 matched exactly. No known candidate WOL ID appeared as a raw big- or little-endian word in those decoded streams. These observations identify neither completion bits nor traversal/unlock state.
- Read-only metadata inspection found retail Mission 306 Sasuke fight WOL (2f00f0c8), ULD_SasukeFight (2f00f0c1, references Mission 306 and final arena), and Mission 307 hospital WOL (7c0114bc). Mission 306's decoded record includes native Konoha change-world and save/autosave trigger labels; Mission 307 Konoha WOW (7c0114b4) includes a mission-update trigger, but no direct WOL parent reference was found in the archive-name scan. TestMap_Save is Shadow Save ability/trap test content, not a save editor.
- Ran an isolated native Load Game experiment with only the candidate offset-37 WOL and the verified checksum changed on a *copy* of our opening autosave. The original guest menu visibly selected Load Game and the Autosave slot, then queued the original opening 5100c709 and loaded Prologue_Fight_Arena, not Mission 307. The test file still contained 7c0114bc with a valid wrapper checksum afterwards. A world ID alone does not produce a late-stage campaign or the unlocks.
- Read-only inspector now checks the actual checksum and reports up to three bounded contiguous streams; all six tests pass. No editor/writer and no altered save was committed. Postgame mode remains unavailable until a genuine campaign progression/serialization mechanism can be verified by native completion and subsequent Konoha traversal.

### Isolated live controller and native opening checkpoint

- Added Windows native developer option roam_live_probe (off unless set explicitly on the command line). The app requires explicit data, user and cache directories for a new roam-live-* profile beside this repository, independent of Story saves, and refuses redirected scratch children. The launcher declines to start while another Broken Bond process is open.
- Reused the ordinary guest X_INPUT_STATE route for one virtual controller instead of physical devices. Only a fixed controller.txt mailbox in the scratch profile is read; the Windows file handle must resolve to that exact path, be a single-link regular file, and fit in 128 bytes. Commands are ASCII versioned numeric states, monotonically increasing, with XInput bounds and a 1.5-second maximum hold. Missing/invalid/repeated states cannot extend a hold and expiry sends a neutral release. No global input, networking, listeners, or command execution.
- scripts/run-roam-live-probe.ps1 creates a unique isolated session and configures the existing game-only renderer frame captures; tools/postgame/live_probe.py writes one atomic local input publication or converts the newest complete owned capture to PNG. Captures and the native test save stay under the scratch profile, outside Git. Synthetic tests validate bounds, path scope, increasing publication, and incomplete-frame rejection.
- Built the native Windows D3D12 binary. With no prerecorded replay, observed real frames before acting: title and brightness, original save warning, New Game, one D-pad Up from Chunin to Genin, and the original prologue. Guest logs recorded nine accepted short inputs and neutral expiry, WOL 5100c709, arena WOW 56006cbc, and completed loading. The game created its own valid UBISG opening Autosave (5100c709, three zlib streams). No fight victory, campaign completion, unlocked traversal, or postgame mode asserted.
Native live-probe binary SHA-256: ACE871CCCF893321ECC13D88EF0BF6EB150787F6EA723BBE5A52B813E4B7C081.
