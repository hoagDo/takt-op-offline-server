#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
GAME_PACKAGE="com.dgames.g65002002.google"
GAME_ACTIVITY="${GAME_PACKAGE}/com.dena.lcx.unity.UnityActivity"
FRIDA_BIN="${OFFLINE_FRIDA_PATH:-${SERVER_DIR}/.venv/bin/frida}"
if [ ! -x "${FRIDA_BIN}" ]; then
    FRIDA_BIN="$(command -v frida || true)"
fi
PYTHON_BIN="${OFFLINE_PYTHON_PATH:-${SERVER_DIR}/.venv/bin/python}"
if [ ! -x "${PYTHON_BIN}" ]; then
    PYTHON_BIN="$(command -v python3 || command -v python || true)"
fi
HOST_BRIDGE_IP="${OFFLINE_HOST_IP:-192.168.240.1}"
export OFFLINE_HOST_IP="${HOST_BRIDGE_IP}"
BRIDGE_JS="${SERVER_DIR}/scripts/unified_auth_bridge.js"
CERT_FILE="${SERVER_DIR}/certs/server.crt"
FRIDA_LOG="${SERVER_DIR}/logs/frida_bridge.log"
SERVER_LOG="${SERVER_DIR}/logs/server_daemon.log"

if [ ! -f "${CERT_FILE}" ]; then
    echo "[-] Missing ${CERT_FILE}. Run '${PYTHON_BIN:-python3} scripts/generate_certs.py' first." >&2
    exit 1
fi

NO_CLEANUP=0
SKIP_IPTABLES=0
MAX_LAUNCH_RETRIES=3

for arg in "$@"; do
    case "$arg" in
        --no-cleanup) NO_CLEANUP=1 ;;
        --no-iptables) SKIP_IPTABLES=1 ;;
        -h|--help)
            cat <<'EOF'
Usage: ./scripts/launch_waydroid.sh [--no-cleanup] [--no-iptables]
  Default:
    1. Detects and starts Waydroid (if stopped), waits for ADB authorization.
    2. Adds Waydroid NAT redirect rules (80->8080, 443->8443) via sudo if missing.
    3. Starts server.py --server-only if not already running.
    4. Mounts Waydroid /etc/hosts and system cacerts (server.crt).
    5. Launches the game and attaches unified_auth_bridge.js (auto-retries libhoudini race).
    6. On game exit or Ctrl+C, automatically restores everything it changed.
EOF
            exit 0
            ;;
        *)
            echo "[!] Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

STARTED_WAYDROID=0
STARTED_SERVER=0
SERVER_PID=""
ADDED_IPT_80=0
ADDED_IPT_443=0
MOUNTED_HOSTS=0
MOUNTED_CACERTS=0
ADDED_ADB_FWD=0
SUDO_KEEPALIVE_PID=""
CLEANED_UP=0
DEVICE_SERIAL="${OFFLINE_DEVICE_SERIAL:-}"

detect_waydroid_serial() {
    if [ -n "${DEVICE_SERIAL}" ]; then
        return 0
    fi
    local ip
    ip="$(waydroid status 2>/dev/null | awk '/IP address:/ {print $3; exit}' || true)"
    if [ -n "$ip" ]; then
        DEVICE_SERIAL="${ip}:5555"
    else
        DEVICE_SERIAL="192.168.240.112:5555"
    fi
}

server_is_ready() {
    curl -fsS --max-time 2 http://127.0.0.1:8080/environment 2>/dev/null | grep -q '"applicationId": "65002002"'
}

cleanup() {
    if [ "${CLEANED_UP}" -eq 1 ]; then
        return 0
    fi
    CLEANED_UP=1
    set +e

    if [ "${NO_CLEANUP}" -eq 1 ]; then
        echo "[*] --no-cleanup set; leaving server, iptables, and Waydroid mounts active."
        if [ -n "${SUDO_KEEPALIVE_PID}" ]; then
            kill "${SUDO_KEEPALIVE_PID}" 2>/dev/null || true
        fi
        return 0
    fi

    echo ""
    echo "[*] Cleaning up and restoring previous state..."

    if [ -n "${DEVICE_SERIAL}" ]; then
        if [ "${ADDED_ADB_FWD}" -eq 1 ]; then
            timeout 5 adb -s "${DEVICE_SERIAL}" forward --remove tcp:27042 >/dev/null 2>&1 || true
        fi

        timeout 5 adb -s "${DEVICE_SERIAL}" shell "am force-stop ${GAME_PACKAGE}" >/dev/null 2>&1 || true

        if [ "${MOUNTED_CACERTS}" -eq 1 ]; then
            echo "[*] Restoring Waydroid /system/etc/security/cacerts..."
            timeout 8 adb -s "${DEVICE_SERIAL}" shell "su -c 'umount /system/etc/security/cacerts 2>/dev/null || true; rm -f /data/local/tmp/server.crt'" >/dev/null 2>&1 || true
        fi

        if [ "${MOUNTED_HOSTS}" -eq 1 ]; then
            echo "[*] Restoring Waydroid /etc/hosts..."
            timeout 8 adb -s "${DEVICE_SERIAL}" shell "su -c 'umount /etc/hosts 2>/dev/null || true'" >/dev/null 2>&1 || true
        fi
    fi

    if [ "${STARTED_SERVER}" -eq 1 ] && [ -n "${SERVER_PID}" ]; then
        echo "[*] Stopping offline server (PID ${SERVER_PID})..."
        kill "${SERVER_PID}" 2>/dev/null || true
        for _ in $(seq 1 10); do
            kill -0 "${SERVER_PID}" 2>/dev/null || break
            sleep 0.2
        done
        kill -9 "${SERVER_PID}" 2>/dev/null || true
    fi

    if [ "${ADDED_IPT_80}" -eq 1 ]; then
        echo "[*] Removing iptables NAT rule (waydroid0:80 -> 8080)..."
        sudo -n iptables -t nat -D PREROUTING -i waydroid0 -p tcp --dport 80 -j REDIRECT --to-ports 8080 2>/dev/null \
            || sudo iptables -t nat -D PREROUTING -i waydroid0 -p tcp --dport 80 -j REDIRECT --to-ports 8080 2>/dev/null || true
    fi
    if [ "${ADDED_IPT_443}" -eq 1 ]; then
        echo "[*] Removing iptables NAT rule (waydroid0:443 -> 8443)..."
        sudo -n iptables -t nat -D PREROUTING -i waydroid0 -p tcp --dport 443 -j REDIRECT --to-ports 8443 2>/dev/null \
            || sudo iptables -t nat -D PREROUTING -i waydroid0 -p tcp --dport 443 -j REDIRECT --to-ports 8443 2>/dev/null || true
    fi

    if [ "${STARTED_WAYDROID}" -eq 1 ]; then
        echo "[*] Stopping Waydroid session (started by this launcher)..."
        waydroid session stop >/dev/null 2>&1 || true
    fi

    if [ -n "${SUDO_KEEPALIVE_PID}" ]; then
        kill "${SUDO_KEEPALIVE_PID}" 2>/dev/null || true
    fi

    echo "[+] Cleanup complete. System restored."
}

trap cleanup EXIT INT TERM

mkdir -p "${SERVER_DIR}/logs"

# 1. Ensure Waydroid is running
if ! waydroid status 2>/dev/null | grep -q "Session:[[:space:]]*RUNNING"; then
    echo "[*] Waydroid session is STOPPED. Starting Waydroid UI..."
    nohup waydroid show-full-ui >/dev/null 2>&1 &
    STARTED_WAYDROID=1
    echo "[*] Waiting for Waydroid IP address..."
    for _ in $(seq 1 60); do
        if waydroid status 2>/dev/null | grep -q "IP address:"; then
            break
        fi
        sleep 1
    done
fi
detect_waydroid_serial
echo "[*] Target Waydroid ADB serial: ${DEVICE_SERIAL}"

# 2. Ensure host iptables NAT rules (80->8080, 443->8443) on waydroid0
if [ "${SKIP_IPTABLES}" -eq 0 ]; then
    HAVE_SUDO=0
    if sudo -n true 2>/dev/null; then
        HAVE_SUDO=1
    elif [ -t 0 ]; then
        echo "[*] Checking/configuring Waydroid port redirects (80->8080, 443->8443); sudo password may be requested once..."
        if sudo -v; then
            HAVE_SUDO=1
        fi
    else
        echo "[!] Non-interactive shell without passwordless sudo; skipping iptables check."
    fi

    if [ "${HAVE_SUDO}" -eq 1 ]; then
        (
            while kill -0 "$$" 2>/dev/null; do
                sudo -n true 2>/dev/null || exit 0
                sleep 50
            done
        ) &
        SUDO_KEEPALIVE_PID=$!

        if ! sudo -n iptables -t nat -C PREROUTING -i waydroid0 -p tcp --dport 80 -j REDIRECT --to-ports 8080 2>/dev/null; then
            echo "[*] Adding iptables NAT rule: waydroid0:80 -> 8080"
            sudo -n iptables -t nat -A PREROUTING -i waydroid0 -p tcp --dport 80 -j REDIRECT --to-ports 8080
            ADDED_IPT_80=1
        else
            echo "[+] iptables NAT rule (80->8080) already present."
        fi

        if ! sudo -n iptables -t nat -C PREROUTING -i waydroid0 -p tcp --dport 443 -j REDIRECT --to-ports 8443 2>/dev/null; then
            echo "[*] Adding iptables NAT rule: waydroid0:443 -> 8443"
            sudo -n iptables -t nat -A PREROUTING -i waydroid0 -p tcp --dport 443 -j REDIRECT --to-ports 8443
            ADDED_IPT_443=1
        else
            echo "[+] iptables NAT rule (443->8443) already present."
        fi
    fi
fi

# 3. Ensure offline server is running
if server_is_ready; then
    echo "[+] Offline server is already running."
else
    echo "[*] Starting offline server (server.py --server-only)..."
    (
        cd "${SERVER_DIR}"
        exec "${PYTHON_BIN}" -u server.py --server-only >> "${SERVER_LOG}" 2>&1
    ) &
    SERVER_PID=$!
    STARTED_SERVER=1

    for _ in $(seq 1 40); do
        if server_is_ready; then
            break
        fi
        if ! kill -0 "${SERVER_PID}" 2>/dev/null; then
            echo "[-] Offline server exited unexpectedly! Check ${SERVER_LOG}" >&2
            exit 1
        fi
        sleep 0.5
    done
    if ! server_is_ready; then
        echo "[-] Offline server did not become ready in time. Check ${SERVER_LOG}" >&2
        exit 1
    fi
    echo "[+] Offline server ready (PID ${SERVER_PID})."
fi

# 4. Connect ADB and wait for authorization if needed
echo "[*] Connecting ADB to ${DEVICE_SERIAL}..."
NOTIFIED_UNAUTH=0
for _ in $(seq 1 90); do
    adb connect "${DEVICE_SERIAL}" >/dev/null 2>&1 || true
    STATE="$(adb devices | awk -v s="${DEVICE_SERIAL}" '$1 == s {print $2; exit}')"
    if [ "${STATE}" = "device" ]; then
        echo "[+] ADB connected and authorized."
        break
    elif [ "${STATE}" = "unauthorized" ]; then
        if [ "${NOTIFIED_UNAUTH}" -eq 0 ]; then
            echo "[!] ADB is unauthorized. Please open the Waydroid window, check 'Always allow from this computer', and click Allow..."
            NOTIFIED_UNAUTH=1
        fi
    fi
    sleep 1
done
adb -s "${DEVICE_SERIAL}" wait-for-device

# 5. Mount Waydroid /etc/hosts if needed
echo "[*] Ensuring Waydroid /etc/hosts bind-mount..."
if ! adb -s "${DEVICE_SERIAL}" shell "grep -q lcx-prod-dot-score.mobage.world /etc/hosts 2>/dev/null"; then
    adb -s "${DEVICE_SERIAL}" shell "su -c '
printf \"127.0.0.1       localhost\n::1             ip6-localhost\n${HOST_BRIDGE_IP}   lcx-prod-dot-score.mobage.world lcmx-ps.mobage.world lcmx-dstore.mobage.world score-ww-player-public-api-obt.mobage.world\n\" > /data/local/tmp/hosts
chmod 644 /data/local/tmp/hosts
umount /etc/hosts 2>/dev/null || true
mount -o bind /data/local/tmp/hosts /etc/hosts
'"
    MOUNTED_HOSTS=1
    echo "[+] Waydroid /etc/hosts mounted."
else
    echo "[+] Waydroid /etc/hosts already configured."
fi

# 6. Install server.crt in Waydroid system cacerts and /data/local/tmp/roots.pem if needed
echo "[*] Ensuring server.crt is installed in Waydroid system cacerts and roots.pem..."
CERT_HASH_OLD="$(openssl x509 -inform PEM -subject_hash_old -in "${CERT_FILE}" -noout)"
CERT_HASH_NEW="$(openssl x509 -inform PEM -subject_hash -in "${CERT_FILE}" -noout)"
adb -s "${DEVICE_SERIAL}" push "${CERT_FILE}" /data/local/tmp/roots.pem >/dev/null
adb -s "${DEVICE_SERIAL}" shell "su -c 'chmod 644 /data/local/tmp/roots.pem; mkdir -p /data/data/${GAME_PACKAGE}/files && cp /data/local/tmp/roots.pem /data/data/${GAME_PACKAGE}/files/roots.pem && chmod 644 /data/data/${GAME_PACKAGE}/files/roots.pem'" >/dev/null 2>&1 || true
if ! adb -s "${DEVICE_SERIAL}" shell "[ -f /system/etc/security/cacerts/${CERT_HASH_OLD}.0 ]"; then
    adb -s "${DEVICE_SERIAL}" push "${CERT_FILE}" /data/local/tmp/server.crt >/dev/null
    adb -s "${DEVICE_SERIAL}" shell "su -c '
mkdir -p /data/local/tmp/cacerts_tmp
cp /system/etc/security/cacerts/* /data/local/tmp/cacerts_tmp/
cp /data/local/tmp/server.crt /data/local/tmp/cacerts_tmp/${CERT_HASH_OLD}.0
cp /data/local/tmp/server.crt /data/local/tmp/cacerts_tmp/${CERT_HASH_NEW}.0
mount -t tmpfs tmpfs /system/etc/security/cacerts
cp /data/local/tmp/cacerts_tmp/* /system/etc/security/cacerts/
chmod 644 /system/etc/security/cacerts/*
chcon u:object_r:system_security_cacerts_file:s0 /system/etc/security/cacerts/* 2>/dev/null || true
rm -rf /data/local/tmp/cacerts_tmp
'"
    MOUNTED_CACERTS=1
    echo "[+] server.crt installed into temporary system cacerts (${CERT_HASH_OLD}.0 / ${CERT_HASH_NEW}.0)."
else
    echo "[+] server.crt already present in system cacerts."
fi

# 7. Launch game and attach Frida bridge (with auto-retry on early libhoudini startup race)
ATTEMPT=1
while [ "${ATTEMPT}" -le "${MAX_LAUNCH_RETRIES}" ]; do
    echo "[*] Starting ${GAME_PACKAGE} (attempt ${ATTEMPT}/${MAX_LAUNCH_RETRIES})..."
    adb -s "${DEVICE_SERIAL}" shell "am force-stop ${GAME_PACKAGE}; su -c 'for p in \$(pidof ${GAME_PACKAGE}); do kill -9 \$p 2>/dev/null || true; done'; sleep 1; logcat -c && am start -n ${GAME_ACTIVITY}" >/dev/null

    echo "[*] Waiting for ZygiskFrida Gadget on port 27042..."
    for _ in $(seq 1 30); do
        if adb -s "${DEVICE_SERIAL}" shell "su -c 'ss -tln 2>/dev/null | grep -q 27042 || netstat -tln 2>/dev/null | grep -q 27042'"; then
            break
        fi
        sleep 0.5
    done
    sleep 5

    adb -s "${DEVICE_SERIAL}" forward --remove tcp:27042 >/dev/null 2>&1 || true
    adb -s "${DEVICE_SERIAL}" forward tcp:27042 tcp:27042 >/dev/null
    ADDED_ADB_FWD=1

    echo "[*] Unfreezing ZygiskFrida Gadget and waiting 6s for Unity/libhoudini init..."
    timeout 15 "${PYTHON_BIN}" -u - <<'PYEOF' || true
import frida, time
dev = frida.get_device_manager().add_remote_device("127.0.0.1:27042")
sess = dev.attach("Gadget")
sc = sess.create_script('console.log("UNFREEZE_OK");')
sc.load()
time.sleep(6)
sc.unload()
sess.detach()
PYEOF

    echo "[*] Attaching unified_auth_bridge.js (logging to ${FRIDA_LOG})..."
    echo "[*] Play the game on Waydroid; close the game or press Ctrl+C here to exit and restore everything."
    START_TS="$(date +%s)"

    set +e
    "${PYTHON_BIN}" -u - "${FRIDA_BIN}" "${BRIDGE_JS}" "${FRIDA_LOG}" <<'PYEOF'
import os, pty, select, signal, sys

frida_bin, bridge_js, log_path = sys.argv[1], sys.argv[2], sys.argv[3]
pid, fd = pty.fork()
if pid == 0:
    os.execv(frida_bin, [frida_bin, "-H", "127.0.0.1:27042", "-n", "Gadget", "-l", bridge_js, "-q", "-t", "inf"])

interrupted = False

def _forward_sig(signum, _frame):
    global interrupted
    interrupted = True
    try:
        os.kill(pid, signum)
    except OSError:
        pass

signal.signal(signal.SIGINT, _forward_sig)
signal.signal(signal.SIGTERM, _forward_sig)

bridge_ready = False
tail_buf = b""
with open(log_path, "ab", buffering=0) as logf:
    while True:
        r, _, _ = select.select([fd], [], [], 1.0)
        if r:
            try:
                data = os.read(fd, 4096)
                if not data:
                    break
                os.write(1, data)
                logf.write(data)
                if not bridge_ready:
                    tail_buf = (tail_buf + data)[-4096:]
                    if b"[AuthBridge] All hooks active and ready." in tail_buf:
                        bridge_ready = True
            except OSError:
                break
        if interrupted:
            break

try:
    _, status = os.waitpid(pid, 0)
except ChildProcessError:
    status = 0

if interrupted:
    sys.exit(130)
if not bridge_ready:
    sys.exit(42)
sys.exit(os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else 0)
PYEOF
    FRIDA_RC=$?
    set -e

    ELAPSED="$(( $(date +%s) - START_TS ))"
    if [ "${FRIDA_RC}" -eq 130 ]; then
        break
    fi
    if { [ "${FRIDA_RC}" -eq 42 ] || [ "${ELAPSED}" -lt 15 ]; } && [ "${ATTEMPT}" -lt "${MAX_LAUNCH_RETRIES}" ]; then
        echo "[!] Frida detached before AuthBridge was ready (${ELAPSED}s; likely libhoudini startup race); retrying..."
        ATTEMPT="$((ATTEMPT + 1))"
        sleep 2
        continue
    fi
    break
done
