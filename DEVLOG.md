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
