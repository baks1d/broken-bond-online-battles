# Online server (network free-roam relay)

The free-roam relay (`tools/network/roam_server.py`) is a small UDP presence
server: clients send `HELLO` once and their player state at 20 Hz; the
server broadcasts everyone else's state. Combat, quests and physics stay
inside each guest instance — only presence (world, position, facing, speed)
is shared. This page covers running it **online** (reachable by other
machines), not just on `127.0.0.1`.

Default port: **7777/UDP**. Presence only expires after 6 s of silence.

## What the players see in game

Start a session with `scripts/run-roam-network.ps1` (or join a remote relay
with `scripts/join-online-server.ps1`). The native host keeps the normal
title and menus; when the story would load the prologue world
(`5100c709`) it loads the E3 demo Konoha (`580027bd`) instead, but only
with `--roam_network` on and only for the prologue's world-request
opcodes 2 and 3.

- The local character starts **alone**. Once the client identifies which
  skinned object is the player, the two AI companions are hidden for each
  render block only (their own logic and positions are untouched and come
  back on the next tick).
- **Remote players appear nearby**, on the companions' meshes, nearest
  first. A remote avatar is the companion's mesh and animation moved to
  the remote's position, so it may look like Sasuke or Sakura rather than
  the other player's character; facing is not replicated yet.
- Remote state is drawn 100 ms in the past and interpolated, so movement
  stays smooth over a slow link.

The player object is found automatically: a character that starts running
while every other nearby character stands still scores an "alone onset";
after 3 onsets the client locks the winner. `--net_player_object=<hex>`
pins a specific object instead (useful for debugging), and the lock is
released after the object leaves the world for 3 s, because area
streaming rebuilds the characters at new addresses.

Diagnostics: `--free_roam_trace=true` logs world requests and the
substitution; `--net_trace_objects=true` logs every skinned object with
its camera distance and onset score, with `PLAYER` on the identified one.

## 1. Host it on this PC (Windows)

```powershell
# PowerShell (run as Administrator once, so the firewall rule can be created)
.\scripts\start-online-server.ps1            # binds 0.0.0.0:7777, prints LAN/public IP
.\scripts\test-online-server.ps1             # status + synthetic join check
.\scripts\stop-online-server.ps1
```

State lives outside the repo in `<workspace>/online-server/`
(`server.json`, `server.log`). The start script prints the PC's LAN
addresses and detected public IP. For players on the internet you still
need one of:

- **Router port-forward:** forward `UDP 7777` on the router to this PC's
  LAN address (printed by the start script). Or
- **A VPS** (below) — simpler and always on.

## 2. Host it on a VPS (Linux, recommended for public play)

Either the Docker image:

```sh
docker build -t naruto-roam tools/network
docker run -d --restart unless-stopped --name naruto-roam \
    -p 7777:7777/udp naruto-roam
```

or the systemd unit (`tools/network/naruto-roam-server.service`): copy it
to `/etc/systemd/system/`, adjust `User=` and the paths, then
`systemctl daemon-reload && systemctl enable --now naruto-roam-server`.
Open `7777/udp` in the provider firewall / `ufw allow 7777/udp`.

Server options: `--bind`, `--port`, `--max-players` (default 32),
`--name`, `--expire`, `--state-file` (persistent ryo/inventory), `-v`.

## 3. Join from another PC

Each player needs the native build and the extracted game
(`scripts/build-game-native.ps1`), then:

```powershell
# Windows client joining a remote relay (starts no local server)
.\scripts\join-online-server.ps1 -ServerHost 203.0.113.10 -Name Naruto
.\scripts\join-online-server.ps1 -ServerHost 192.168.0.192 -Port 7778 -Players 2
```

`-Automated` drives clients through their `controller.txt` mailboxes,
exactly like `scripts/run-roam-network.ps1 -NoServer` on the same host.

## 4. Check that it is online

`NRSTATUS1` (one UDP datagram, joins nobody) is answered with
`NRSTATUSOK1 name=... players=<n> max=<n> uptime=<s> tick=<n>`:

```powershell
.\scripts\test-online-server.ps1 -ServerHost 203.0.113.10 -Port 7777
```

Or with two synthetic players (no game launch), proving both see each
other — run the second in another terminal:

```powershell
python tools/network/probe_server.py --name Agent1 --token a1110001 --expect-other --timeout 120
python tools/network/probe_server.py --name Agent2 --token b2220002
```

## 5. Online mode v2: free world, NPCs, economy, trade

On top of presence, the relay is **server-authoritative for the economy**:
each player token owns a persistent profile (ryo + inventory + level) in
the `--state-file` JSON (the start script keeps it in
`<workspace>/online-server/state.json`). New clients send `NRHELLO2` +
`NRSTATE2` (level included); v1 clients keep working, they just do not
see NPCs or economy either way. Snapshots now carry, per player,
`<level> <zone>`, and server NPCs as `NRNPC1` lines after the players.

**World and NPCs (Konoha, world `580027bc`).** Only the area actually
walked in recorded live-probe traces is mapped: the spawn loop
(`Spawn_Plaza` around `172.958,-15.328,-1.944`) and the east street
(`East_Street` to x~200, ground z~-1.94). Hospital/Academy were never
reached with a trace and are deliberately **not** invented — walk there
with `--net_trace_objects=true` first, then add zones. Server NPCs stand
on that mapped street and render on companion meshes like remote
players: `1 Tenten` (merchant, spawn loop), `2 Iruka` (trainer, east
street end), `3 Wanderer` (patrols the street east↔west). Players in a
different world key do not see each other; snapshots are filtered by
world (the `00000000` "no world yet" state still sees everyone).

**Player commands** go to the client's command file instead of the
original game's UI (which the recompilation does not extend). The run
scripts pass a per-profile `net_commands.txt`; append with
`tools/network/net_cmd.py <file> <command...>`, replies arrive in the
sibling `net_log.txt` (and the game log):

| command | effect |
| --- | --- |
| `chat <text>` | broadcast to players in the same world (1/s rate limit) |
| `profile` | show your ryo + inventory |
| `buy <item> [qty]` / `sell <item> [qty]` | NPC shop — must stand within 30 units of Tenten; items: kunai, shuriken, ration, antidote, scroll |
| `talk <npc_id>` | NPC dialogue (within 30 units) |
| `trade <player_id> <item\|none> <qty> <ryo>` | offer items and/or ryo to a player within 30 units, same world |
| `accept` / `decline` / `cancel` | answer the last received offer (or `accept <trade_id>`) |

Trades are validated twice (offer and accept) and applied atomically by
the server: either both balances move or neither does. Offers expire
after 30 s. Starter profile: 1000 ryo, 3 kunai, 5 shuriken, 2 rations,
1 scroll. Verify without the game:
`python tools/network/e2e_online_test.py` (two synthetic players over
real UDP: shop, chat, trade, NPC talk, persistence across a restart).

## 6. Online battles (Xbox Live-style lobby)

Sessions work like an Xbox Live lobby, on the same relay (no Microsoft
infrastructure — profile tokens are the identities):

```powershell
# Host (binds 0.0.0.0:7777, prints the IP to share)
.\scripts\host-online-battle.ps1
# Other player, same fork/launcher, pointing at the host
.\scripts\play-online-battle.ps1 -ServerHost <host-ip> -Name Friend
```

Flow, via each client's `net_commands.txt` (replies in `net_log.txt`):

1. Host: `battle Arena` → `NRBATTLE_CREATED1 <id> Arena`
2. Guest: `battles` → list; `join <id>` → lobby
3. Both: `ready` → host: `startbattle` (needs ≥2 players, all ready;
   HP resets to 100, `NRBATTLE_START1` broadcast)
4. Fight: `hit <target_id> [dmg]` — the server clamps damage to 1–25,
   tracks HP per battle and broadcasts `NRHIT1 <bid> <from> <to> <dmg> <hp>`;
   at 0 HP the battle ends with `NRBATTLE_END1 <bid> <winner_id> <winner_name>`.
   `leave` exits (host passes to the next member; empty battles vanish,
   expired players are removed from their lobbies too).

What this is and is not: presence/avatars move as in free-roam and the
lobby/HP/winner state is server-authoritative, but damage is delivered
by the `hit` command — the recompiled guest's own combat hits are not
intercepted, and there is no Xbox Live account, matchmaking rating or
NAT traversal beyond port-forward/VPS (see §1–2). Both players need this
fork at the same build plus their own extracted game files;
`python tools/network/e2e_online_test.py` covers the whole lobby flow
(`battle_create/list/join/ready/start/hit_ko` checks).

### Playing through a Hamachi-style VPN (Nebula, open source)

Port-forwards are the annoying part of hosting at home. The supported
alternative is a private mesh VPN — the same workflow as Hamachi, with
the open-source [Nebula](https://github.com/slackhq/nebula) (lighthouse
at the host, virtual IPs in `192.168.100.0/24`; any other VPN —
Hamachi/Tailscale/Radmin — works too, discovery is just UDP on the
virtual subnet):

```powershell
# Host PC (elevated; forward UDP 4242 to this PC or host the lighthouse on a VPS)
.\scripts\vpn\host-battle-vpn.ps1
# Once per friend: bundle with CA + their cert (virtual 192.168.100.N)
.\scripts\vpn\setup-battle-vpn.ps1 -Role Player -PublicHost <host public IP> -Index 2
# Friend PC (elevated): joins the VPN, then lists battles on the subnet
.\scripts\vpn\join-battle-vpn.ps1 -PublicHost <host public IP> -Index 2 -Name Friend
```

`setup-battle-vpn.ps1` downloads the pinned Nebula release, generates
the CA and per-player certificates and writes ready configs (validated
with `nebula -test`); the host script also starts the battle relay.
Battle discovery is probe-based, not a central directory:
`scripts/find-battles.ps1` sends `NRDISCOVER1` (broadcast on LAN
interfaces and/or a unicast sweep of the VPN subnet —
`-ScanSubnet 192.168.100`, since broadcast often does not cross VPNs)
and prints every answering server with its open battles
(`battle #1 'Arena' host=Naruto players=1 state=lobby`). Join the listed
server with `play-online-battle.ps1 -ServerHost 192.168.100.1`.

## 7. Xbox Live substitution (in-guest online menus)

The end goal is that the **guest's own Xbox Live flow** works against
this relay instead of Microsoft's service: main menu → Xbox Live →
search/create/join session → character select → fight, with no command
files. How the pieces map today, from tracing the guest in the recomp
(`--log_level=debug`):

- The guest gates the Xbox Live menu on the profile sign-in state
  (`XamUserGetSigninState`): the SDK hard-coded local-only (`1`), so the
  guest shows «НЕ ВЫПОЛНЕН ВХОД В XBOX LIVE» and never reaches session
  calls. **Phase 1 (this build):** SDK patch
  `patches/rexglue-xlive-relay.patch` makes the kernel report
  Live sign-in (state `2`) when `--xlive_relay=true` (the run scripts
  pass it whenever `--roam_network` is on).
- Session calls themselves are XGI app messages (`XSessionCreate/Search/
  Join/Start`, app `0xFB`) plus `XamSessionCreateHandle` — all currently
  no-op stubs in the SDK that return success and write nothing (handle
  `0xCAFEDEAD`). **Phase 2:** back them with the relay battle lobby
  (`NRBATTLE*`): create = `NRBATTLE1`, search = `NRBATTLES1`/
  `NRDISCOVER1` results filled into `XSESSION_SEARCHRESULT` buffers,
  join/start = `NRBATTLEJOIN1`/`NRBATTLESTART1`.
- With Live sign-in reported, the guest's Xbox Live menu item next
  tries to exit to the dashboard (`XamLoaderLaunchTitle`), which would
  terminate the title. The same SDK patch intercepts that launch while
  `--xlive_relay` is on (stays in the title, logs `XLIVE-RELAY
  intercept LaunchTitle`) and reports the Live service reachable
  (`CXLiveLogon::GetServiceInfo` success), so the guest continues into
  its own online flow instead of leaving the game.
- Server settings live in the F1 game menu (Advanced → Network):
  online on/off, Xbox Live relay sign-in, host/port/player name,
  saved to `broken_bond.toml` and applied on the next start (the
  network session starts with the game).
- Fight traffic: the guest's own XNet/Winsock sockets
  (`NetDll_*`, XNADDR↔IN_ADDR conversion already implemented in the
  SDK) carry gameplay packets between consoles. **Phase 3:** publish
  the relay/NAT address in session host info (XNADDR) so guest sockets
  talk to the other guest — directly over the VPN virtual IP, or
  forwarded by the relay — instead of command-file `hit` messages.

Phase 1 alone does not make guest online battles playable; it unblocks
the menu gate so phases 2–3 can be traced and implemented against the
guest's real calls.

## 8. Limitations (read before exposing it)

- **No authentication or encryption.** The client token is self-chosen;
  anyone who can reach the port can join — and impersonate — any token,
  including its saved ryo/inventory. Treat profiles as public presence
  data, not secure accounts.
- Commands are a text file (`net_commands.txt`), not an in-game window:
  the original game's UI is untouched by the recompilation.
- UDP reachability cannot be verified from the host itself behind NAT —
  test from a different network (phone hotspot / VPS) with
  `test-online-server.ps1`.
- One relay hosts one shared free-roam world; there is no matchmaking or
  lobbies. Players who stop sending for `--expire` seconds disappear
  from snapshots (profiles persist). Combat, quests and physics stay
  inside each guest instance: NPC interaction is dialogue and shop only.
