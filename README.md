# takt op. Symphony — Local Offline Server

A clean-room, non-commercial local server implementation for **takt op. Symphony** (`com.dgames.g65002002.google`), created for **End-of-Service (EoS) game preservation and research** so players can run and experience the game locally on their own machines.

> [!IMPORTANT]
> **Legal & Preservation Notice**
> - This repository contains **only original Python/JavaScript server & bridge code**.
> - It does **NOT** include, host, or distribute any copyrighted game binaries (`.apk` / `.xapk` / `.obb`), art/audio/Spine assets, decrypted MasterData tables, or archive decryption keys.
> - You must independently supply your own legally obtained game client and decrypted MasterData JSON files.
> - This project is strictly **non-commercial**, **offline/local-only**, and is not affiliated with or endorsed by DeNA, Bandai Namco Filmworks, Game Studio, or any rights holders.

---

## Implemented Features

The server emulates both the DeNA LCX HTTP/HTTPS bootstrap layer and the Takasho gRPC gameplay backend, persisting all progress locally to `data/offline_save.json`:

- **Authentication & Bootstrap (HTTP/HTTPS):** Environment/module init, offline LCX auth token & realm routing, unencrypted MasterData ZIP delivery, and non-invasive Frida Java/TLS bridge (`scripts/unified_auth_bridge.js`) without modifying the APK on disk.
- **Story & Combat (PVE):** Chapter/section progression (`StartSectionV1`, `UpdateSectionV1`, `FinishSectionV1`), story & battle settlement (`StartBattleV1`, `FinishBattleV1`), first-clear rewards, and deck management.
- **Musicart Roster & Progression:** Roster loading, EXP leveling, Rank Up / Range Awakening, Scale panel activation, skill setup, Memories (equipment) leveling/fitting/rank-up, and Harmony (Phonemes & Suit Chains).
- **Gacha (Score Reading):** Banner list, odds display, pull history, rate/pity state, and draw settlement for Musicart & Memory banners.
- **Exploration, Bonds & Tea Break:** 3D hub/location state, exploration events, Private Talk keywords, gift giving, and Bond rewards.
- **Expedition (Crusade) & Underground:** Map entry, node movement, battle/event settlement, and chest claims.
- **LiveOps / Economy / Misc:** Local Mail inbox & claim-all, Shop & Gem-to-Stone conversion, Missions, Achievements, Daily Quests, Battle Pass, Check-in / Login events, and Mini-games.

---

## Architecture & Ports

| Service | Protocol | Default Port | Purpose |
| :--- | :--- | :---: | :--- |
| LCX Bootstrap HTTP | HTTP | `8080` | Redirected from Android port `80` |
| LCX Bootstrap HTTPS | HTTPS (TLS) | `8443` | Redirected from Android port `443` + MasterData ZIP download |
| Takasho gRPC (Plain) | gRPC | `50051` | Local insecure gRPC fallback |
| Takasho gRPC (TLS) | gRPC over TLS | `50052` | Primary encrypted game RPC endpoint |

---

## Prerequisites

1. **Python 3.10+** (tested on Python 3.10 – 3.14).
2. **Android Platform Tools (`adb`)** available in your `PATH` (or configured via `OFFLINE_ADB_PATH`).
3. **Android environment with Root + Frida**, one of:
   - **Windows (Recommended / Most Tested):** **MuMu Player 12** (or LDPlayer) with Root enabled and `frida-server` pushed to `/data/local/tmp/frida-server`.
   - **Physical Android Device (ARM64, Rooted):** Rooted via Magisk/KernelSU with `frida-server` matching the device ABI.
   - **Linux:** **Waydroid** with root (`su`) and ZygiskFrida / `frida-server` (automated launcher included at `scripts/launch_waydroid.sh`).
4. **Your own game installation (`com.dgames.g65002002.google`)** installed on the Android device/emulator.
5. **Your own 241 decrypted MasterData JSON tables** extracted from your copy of the game.

---

## Installation & Setup

### Step 1: Clone & Install Python Dependencies

```bash
git clone https://github.com/hoagDo/takt-op-offline-server.git
cd takt-op-offline-server

python3 -m venv .venv
```

Activate the virtual environment and install dependencies:

- **Linux / macOS (bash/zsh):**
  ```bash
  source .venv/bin/activate
  pip install -r requirements.txt
  ```
- **Linux (fish):**
  ```fish
  source .venv/bin/activate.fish
  pip install -r requirements.txt
  ```
- **Windows (PowerShell):**
  ```powershell
  .\.venv\Scripts\Activate.ps1
  pip install -r requirements.txt
  ```

> **Note:** If you only want to run the backend (`--server-only`) without automatic Frida attachment, only `grpcio` and `cryptography` are required.

---

### Step 2: Generate Local Self-Signed TLS Certificates

The HTTPS (`8443`) and gRPC TLS (`50052`) listeners require a local certificate and key in `certs/`. Generate them locally:

```bash
python scripts/generate_certs.py
```

If you are playing from a **physical Android phone on your Wi-Fi/LAN**, include your PC's LAN IP in the certificate SAN:

```bash
python scripts/generate_certs.py --host-ip 192.168.1.50 --force
```

This creates:
- `certs/server.crt`
- `certs/server.key`

---

### Step 3: Supply Your MasterData JSONs (Full Gameplay vs. Quick Demo Mode)

The server requires **241 MasterData `.json` files** inside `data/masterdata_working/` (or the directory set via `OFFLINE_MASTERDATA_DIR`).

#### Option 3A — Full Gameplay: Supply Your Own Decrypted MasterData

On an Android device/emulator with your legally obtained client installed, the game stores its local MasterData archive under:

```text
/Android/data/com.dgames.g65002002.google/files/masterdata/
```

> This repository does **not** distribute game data, archives, or decryption keys. You must independently obtain/prepare the **241 decrypted `.json` table files** from your own backup.

Once you have your 241 decrypted `.json` files (e.g., `ChapterMaster.json`, `BattleCharacterMaster.json`, `AdvBattleMaster.json`, `GachaMaster.json`, `ItemMaster.json`, etc.), place them directly inside:

```text
data/masterdata_working/
```

Make sure all 241 `.json` files sit directly inside `data/masterdata_working/` (not nested in a subfolder). On startup, `server.py` validates all 241 JSON arrays, caches them in memory, and serves them as an unencrypted ZIP at `/public/masterdata/<version>`.

#### Option 3B — Quick Demo / Home-UI Mode (No Game Data Required)

Want to boot the server and enter the Home UI immediately without supplying game MasterData? Generate **241 clean-room synthetic placeholder JSON tables** (30 minimal schema stubs + 211 empty arrays, containing **zero** copyrighted game text, assets, or stats):

```bash
python scripts/init_demo_masterdata.py
```

| Feature | Demo Mode (`init_demo_masterdata.py`) | Full Mode (Your 241 Real MasterData JSONs) |
| :--- | :---: | :---: |
| Boot HTTP/HTTPS/gRPC server & pass startup validation | ✅ | ✅ |
| Bypass Title/Shutdown & complete LCX + Takasho gRPC auth | ✅ | ✅ |
| Enter Home UI (`HomeScene`), view currencies & Conductor profile | ✅ | ✅ |
| Local Welcome Mail inbox & starter roster preview (`Demo Unit`) | ✅ | ✅ |
| Real Story / ADV dialogue & chapters | ❌ | ✅ |
| Real Combat / Skills / Stages / Battle settlement | ❌ | ✅ |
| Gacha (Score Reading) banners & draws | ❌ | ✅ |
| Exploration, Tea Break, Bonds, Private Talk, Shop, Crusade, Underground, Minigames | ❌ | ✅ |

---

### Step 4: Initialize a Starter Save Profile

Create a fresh starter profile at `data/offline_save.json`:

```bash
python scripts/init_save.py
```

Optional flags:

```bash
# Customize Conductor name and unlock all open characters & story chapters
python scripts/init_save.py --name "Conductor" --unlock-characters --unlock-chapters --force

# (Optional) Unlock all items, Memories, Private Talk keywords, and Phonemes from your MasterData
python scripts/unlock_full_inventory.py
```

---

## Running the Game

### Option A: Windows + MuMu Player 12 (or Standard Rooted Emulator)

1. **Enable Root & ADB** in MuMu Player 12 settings (default ADB port is `127.0.0.1:16384`).
2. **Install `frida-server`** matching your emulator architecture (`x86_64` for MuMu 12 on x64 PCs) and match the version to your installed `frida-tools`:
   ```powershell
   adb connect 127.0.0.1:16384
   adb -s 127.0.0.1:16384 push frida-server /data/local/tmp/frida-server
   adb -s 127.0.0.1:16384 shell "su -c 'chmod 755 /data/local/tmp/frida-server'"
   ```
3. **Push the TLS root certificate** so gRPC TLS trusts your local server:
   ```powershell
   adb -s 127.0.0.1:16384 push certs/server.crt /data/local/tmp/roots.pem
   adb -s 127.0.0.1:16384 shell "chmod 644 /data/local/tmp/roots.pem"
   ```
4. **Start the server + automatic ADB/iptables/Frida bridge:**
   ```powershell
   $env:OFFLINE_DEVICE_SERIAL="127.0.0.1:16384"
   $env:OFFLINE_HOST_IP="10.0.2.2"
   python server.py
   ```

What `server.py` automatically does:
- Validates the 241 MasterData tables and starts HTTP (`8080`), HTTPS (`8443`), gRPC (`50051`), and gRPC TLS (`50052`).
- Connects to ADB and adds Android NAT redirect rules (`80 -> 10.0.2.2:8080`, `443 -> 10.0.2.2:8443`).
- Starts `/data/local/tmp/frida-server` (if not already running).
- Launches `com.dgames.g65002002.google` and attaches `scripts/unified_auth_bridge.js`.

---

### Option B: Linux + Waydroid

Prerequisites on Linux:
- Waydroid installed with `libhoudini` (ARM64 translation) and `su` (Magisk/root) + ZygiskFrida Gadget (listening on `27042`) or `frida-server`.
- `openssl`, `curl`, `iptables`, and `adb` installed on the host.

Run the automated launcher:

```bash
./scripts/launch_waydroid.sh
```

The launcher will:
1. Start Waydroid (if stopped) and wait for ADB authorization.
2. Add temporary host NAT rules on `waydroid0` (`80 -> 8080`, `443 -> 8443`).
3. Start `server.py --server-only` in the background.
4. Bind-mount `/etc/hosts` and temporarily install `certs/server.crt` into Waydroid's system `cacerts` + `/data/local/tmp/roots.pem`.
5. Launch the game and attach `scripts/unified_auth_bridge.js`.
6. Automatically clean up and restore all rules/mounts when you exit or press `Ctrl+C`.

Pass `--no-cleanup` to keep everything active after exiting, or `--no-iptables` if you manage firewall/NAT rules manually.

> **Waydroid x86_64 note:** On `x86_64` hosts running ARM64 Unity IL2CPP via `libhoudini`, Java-layer hooks work normally through ZygiskFrida, but native ARM64 `libil2cpp.so` hooking may be limited compared to a native ARM64 rooted Android device.

---

### Option C: Physical Rooted Android Phone (ARM64)

1. Connect the phone over USB (or Wi-Fi ADB) on the same LAN as your PC.
2. Regenerate certificates with your PC's LAN IP (e.g., `192.168.1.50`):
   ```bash
   python scripts/generate_certs.py --host-ip 192.168.1.50 --force
   ```
3. Push `frida-server-arm64` and `certs/server.crt`:
   ```bash
   adb push frida-server /data/local/tmp/frida-server
   adb shell "su -c 'chmod 755 /data/local/tmp/frida-server'"
   adb push certs/server.crt /data/local/tmp/roots.pem
   ```
4. Ensure your PC firewall allows inbound TCP on ports `8080`, `8443`, `50051`, and `50052`.
5. Launch the server with your device serial and PC LAN IP:
   ```bash
   OFFLINE_DEVICE_SERIAL="<your-device-serial>" OFFLINE_HOST_IP="192.168.1.50" python server.py
   ```

---

### Server-Only Mode

To run only the HTTP/HTTPS/gRPC listeners without launching ADB or Frida:

```bash
python server.py --server-only
```

Verify the server is healthy:

```bash
curl http://127.0.0.1:8080/environment
```

---

## Configuration (Environment Variables)

See `.env.example` for defaults:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `OFFLINE_MASTERDATA_DIR` | `./data/masterdata_working` | Folder containing the 241 decrypted MasterData JSON files |
| `OFFLINE_SAVE_FILE` | `./data/offline_save.json` | Path to the persistent player save JSON |
| `OFFLINE_SERVER_TIME` | `1717200000` | Frozen Unix timestamp (`2024-06-01T00:00:00Z`) |
| `OFFLINE_AUTO_LAUNCH_GAME` | `1` | Set to `0` to skip ADB/Frida launch (same as `--server-only`) |
| `OFFLINE_DEVICE_SERIAL` | `127.0.0.1:16384` | Target ADB device/emulator serial |
| `OFFLINE_HOST_IP` | `10.0.2.2` | Host IP reachable from inside Android (`192.168.240.1` on Waydroid) |
| `OFFLINE_ADB_PATH` | auto (`PATH`) | Custom path to `adb` executable |
| `OFFLINE_FRIDA_PATH` | auto (`PATH`) | Custom path to `frida` CLI executable |
| `OFFLINE_FRIDA_SERVER_PATH` | `/data/local/tmp/frida-server` | Path to `frida-server` on the Android device |

---

## Running Tests

Once your certificates and decrypted MasterData tables are in place, run the unit test suite:

```bash
python -m unittest discover -s tests -v
```

To run protocol/bootstrap tests that do not require MasterData:

```bash
python -m unittest tests/test_takasho_codec.py tests/test_protobuf_utils.py tests/test_client_bootstrap.py -v
```

---

## Project Structure

```text
takt-op-offline-server/
├── server.py                  # Main entry point
├── config.py                  # Environment & port configuration
├── explore_server.py          # Exploration RPC state & handlers
├── gacha_server.py            # Gacha banner, odds, pity & draw engine
├── offline_roster.py          # Character ID mapping helpers
├── api/
│   └── http_api.py            # HTTP/HTTPS bootstrap, auth & MasterData ZIP endpoints
├── protocol/
│   ├── codec.py               # Takasho transport encryption/framing codec
│   └── protobuf_utils.py      # Low-level Protobuf encoder/decoder helpers
├── server_core/
│   ├── app.py                 # HTTP/HTTPS/gRPC server runner
│   ├── client_bootstrap.py    # ADB, iptables DNAT & Frida launcher
│   ├── masterdata_catalog.py  # In-memory MasterData table cache
│   ├── protocol.py            # Common protobuf message builders
│   ├── rpc_api.py             # Main Takasho gRPC dispatcher
│   ├── rpc_battle.py          # Story, PVE battle & Crusade handlers
│   ├── rpc_bond.py            # Bonds, Gifts, Private Talk & Memory Quests
│   ├── rpc_mail.py            # Local Mail inbox & rewards
│   ├── rpc_minigame.py        # Mini-game handlers
│   ├── rpc_mission.py         # Missions, Achievements, Daily Quests, Battle Pass, Check-in
│   ├── rpc_player.py          # Inventory, Wallet, Shop, Musicarts, Memories & Phonemes
│   ├── rpc_shared.py          # Shared content/cost utilities
│   ├── rpc_underground.py     # Underground mode handlers
│   └── storage.py             # Thread-safe atomic JSON save storage & MasterData validation
├── scripts/
│   ├── generate_certs.py      # Generate local self-signed TLS certs
│   ├── init_demo_masterdata.py # Generate 241 synthetic demo MasterData tables
│   ├── init_save.py           # Create starter offline_save.json
│   ├── unlock_full_inventory.py # Optional helper to unlock all items/memories/phonemes
│   ├── unified_auth_bridge.js # Frida Java/TLS/auth bridge script
│   └── launch_waydroid.sh     # Automated Linux/Waydroid launcher
├── tests/                     # Unit test suite
├── certs/                     # Local TLS certs (gitignored)
├── data/                      # Save file & user-supplied MasterData (gitignored)
└── logs/                      # Runtime logs (gitignored)
```

---

## Troubleshooting

- **`Expected 241 masterdata JSON files`**: Make sure you placed all 241 decrypted `.json` files directly inside `data/masterdata_working/` (not nested in a subfolder), or set `OFFLINE_MASTERDATA_DIR`.
- **`Missing TLS certificate/key`**: Run `python scripts/generate_certs.py` before starting the server.
- **gRPC SSL handshake fails / stuck at login**: Verify `/data/local/tmp/roots.pem` exists on Android, is world-readable (`chmod 644`), and matches your current `certs/server.crt`. If connecting over LAN, ensure your PC's IP was passed to `--host-ip` when generating `server.crt`.
- **`Required server ports are already occupied`**: Another process is using `8080`, `8443`, `50051`, or `50052`. Stop the conflicting service or reuse the running server.
- **Frida version mismatch**: Ensure the major/minor version of `frida-server` on Android matches the `frida` Python package (`frida --version`).

---

## License

The original server and tooling code in this repository is licensed under the **[GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE)**.

In short: if you modify this code and distribute it **or run a modified version as a network server for others**, you must make the complete corresponding source code publicly available under AGPL-3.0. All game trademarks, characters, assets, and data remain the property of their respective owners.
