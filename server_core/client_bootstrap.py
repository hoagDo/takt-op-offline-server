import os
import subprocess
import time

from .config import ADB_PATH, AUTH_BRIDGE_PATH, CERT_FILE, DEVICE_SERIAL, FRIDA_PATH, FRIDA_SERVER_PATH, GAME_PACKAGE, HOST_BRIDGE_IP, LOG_FILE
from .storage import log


def frida_command(pid=None):
    target = ["-p", str(pid)] if pid else ["-f", GAME_PACKAGE]
    return [FRIDA_PATH, "-D", DEVICE_SERIAL, *target, "-l", AUTH_BRIDGE_PATH, "-q", "-t", "inf"]


def adb(*args, timeout=15):
    return subprocess.run([ADB_PATH, "-s", DEVICE_SERIAL, *args], capture_output=True, text=True,
                          errors="replace", timeout=timeout)


def start_game_bridge():
    required = (ADB_PATH, FRIDA_PATH, AUTH_BRIDGE_PATH)
    missing = [path for path in required if not os.path.isfile(path)]
    if missing:
        raise FileNotFoundError("Missing game bootstrap tool(s): " + ", ".join(missing))

    state_error = connect_error = ""
    for attempt in range(5):
        try:
            state = adb("get-state", timeout=3)
        except subprocess.TimeoutExpired:
            state_error = "adb get-state timed out after 3s"
        else:
            if not state.returncode and state.stdout.strip() == "device":
                break
            state_error = f"{state.stdout.strip()} {state.stderr.strip()}".strip()
        try:
            reconnect = subprocess.run([ADB_PATH, "connect", DEVICE_SERIAL], capture_output=True, text=True,
                                       errors="replace", timeout=3)
            connect_error = f"{reconnect.stdout.strip()} {reconnect.stderr.strip()}".strip()
        except subprocess.TimeoutExpired:
            connect_error = "adb connect timed out after 3s"
        if attempt < 4:
            time.sleep(0.5)
    else:
        raise RuntimeError(
            f"MuMu ADB is not ready at {DEVICE_SERIAL}: {state_error}; adb connect: {connect_error}"
        )

    for port, destination in ((443, 8443), (80, 8080)):
        rule = f"-t nat OUTPUT -p tcp --dport {port} -j DNAT --to-destination {HOST_BRIDGE_IP}:{destination}"
        result = adb("shell", "su", "-c", f"iptables {rule.replace('OUTPUT', '-C OUTPUT', 1)}")
        if result.returncode:
            result = adb("shell", "su", "-c", f"iptables {rule.replace('OUTPUT', '-A OUTPUT', 1)}")
        if result.returncode:
            log(f"[!] Could not configure in-container port {port} redirect ({result.stderr.strip()}); "
                f"assuming host waydroid0 PREROUTING redirect is configured.")

    if os.path.isfile(CERT_FILE):
        adb("push", CERT_FILE, "/data/local/tmp/roots.pem")
        adb("shell", "su", "-c",
            f"chmod 644 /data/local/tmp/roots.pem; "
            f"mkdir -p /data/data/{GAME_PACKAGE}/files && "
            f"cp /data/local/tmp/roots.pem /data/data/{GAME_PACKAGE}/files/roots.pem && "
            f"chmod 644 /data/data/{GAME_PACKAGE}/files/roots.pem")

    zygisk_cfg = adb("shell", "test -f /data/local/tmp/re.zyg.fri/config.json && echo yes")
    if zygisk_cfg.stdout.strip() == "yes":
        log("[+] Detected ZygiskFrida on Waydroid; skipping frida-server startup (use scripts/launch_waydroid.sh to attach).")
        return None

    frida_server = adb("shell", "pidof", "frida-server")
    if not frida_server.stdout.strip():
        result = adb("shell", "su", "-c", f"nohup {FRIDA_SERVER_PATH} >/dev/null 2>&1 &")
        if result.returncode:
            raise RuntimeError(f"Could not start frida-server: {result.stderr.strip()}")
        for _ in range(10):
            time.sleep(0.5)
            if adb("shell", "pidof", "frida-server").stdout.strip():
                break
        else:
            raise RuntimeError("frida-server did not start on MuMu")

    game_pid = adb("shell", "pidof", GAME_PACKAGE).stdout.strip().split()
    if not game_pid:
        result = adb("shell", "monkey", "-p", GAME_PACKAGE, "-c", "android.intent.category.LAUNCHER", "1")
        if result.returncode:
            result = adb("shell", "am", "start", "-n", f"{GAME_PACKAGE}/com.dena.lcx.unity.UnityActivity")
        if result.returncode:
            try:
                waydroid_launch = subprocess.run(["waydroid", "app", "launch", GAME_PACKAGE],
                                                 capture_output=True, text=True, errors="replace", timeout=15)
            except FileNotFoundError:
                waydroid_launch = None
            if waydroid_launch is None or waydroid_launch.returncode:
                raise RuntimeError(f"Could not launch {GAME_PACKAGE}: {result.stderr.strip()}")
        for _ in range(30):
            time.sleep(0.5)
            game_pid = adb("shell", "pidof", GAME_PACKAGE).stdout.strip().split()
            if game_pid:
                break
        if not game_pid:
            raise RuntimeError(f"{GAME_PACKAGE} did not start on MuMu")
        time.sleep(5)
    with open(os.path.join(os.path.dirname(LOG_FILE), "frida_bridge.log"), "a", encoding="utf-8") as output:
        process = subprocess.Popen(frida_command(game_pid[0] if game_pid else None), cwd=os.path.dirname(AUTH_BRIDGE_PATH),
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, text=True,
                                   errors="replace")
    time.sleep(2)
    if process.poll() is not None:
        raise RuntimeError(f"Frida auth bridge exited immediately with status {process.returncode}; see frida_bridge.log")
    log(f"[+] Frida auth bridge started (game PID {game_pid[0] if game_pid else 'spawned by Frida'}).")
    return process
