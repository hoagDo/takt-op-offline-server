import os
import shutil
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
BOOTSTRAP_COMMON_KEY_TOKEN = "bPCxu1JLWoSG4LxzPT9AOJBpe0Yarsx1BM3xkytiG0s="
HTTP_PORT, HTTPS_PORT = 8080, 8443
GRPC_INSECURE_PORT, GRPC_SSL_PORT = 50051, 50052
FROZEN_SERVER_TIME = 1717200000
OFFLINE_SERVER_TIME_DEFAULT = FROZEN_SERVER_TIME
MASTERDATA_VERSION = "a9346df6-0c60-44c3-b55b-4f5e090c83dc"
CERT_FILE = str(BASE_DIR / "certs" / "server.crt")
KEY_FILE = str(BASE_DIR / "certs" / "server.key")
LOG_FILE = str(BASE_DIR / "logs" / "server.log")
SAVE_FILE = os.path.abspath(os.environ.get("OFFLINE_SAVE_FILE", BASE_DIR / "data" / "offline_save.json"))
MASTERDATA_DIR = os.path.abspath(os.environ.get(
    "OFFLINE_MASTERDATA_DIR",
    BASE_DIR / "data" / "masterdata_working",
))
ADB_PATH = os.environ.get("OFFLINE_ADB_PATH") or shutil.which("adb") or "adb"
FRIDA_PATH = os.environ.get("OFFLINE_FRIDA_PATH") or shutil.which("frida") or "frida"
FRIDA_SERVER_PATH = os.environ.get("OFFLINE_FRIDA_SERVER_PATH", "/data/local/tmp/frida-server")
DEVICE_SERIAL = os.environ.get("OFFLINE_DEVICE_SERIAL", "127.0.0.1:16384")
HOST_BRIDGE_IP = os.environ.get("OFFLINE_HOST_IP", "10.0.2.2")
GAME_PACKAGE = "com.dgames.g65002002.google"
AUTH_BRIDGE_PATH = str(BASE_DIR / "scripts" / "unified_auth_bridge.js")


def server_timestamp():
    return int(os.environ.get("OFFLINE_SERVER_TIME", FROZEN_SERVER_TIME))
