import os
import json
import socket
import sys
import threading
import time
from urllib.request import urlopen
from concurrent import futures

import grpc

from .config import (CERT_FILE, GRPC_INSECURE_PORT, GRPC_SSL_PORT, HTTP_PORT, HTTPS_PORT, KEY_FILE, LOG_FILE, SAVE_FILE)
from .client_bootstrap import start_game_bridge
from api.http_api import OfflineGameHandler, ThreadedHTTPServer, ThreadedHTTPSServer
from .rpc_api import TakashoGenericRpcHandler
from .storage import log, validate_masterdata
from .masterdata_catalog import preload_all_tables

def start_http():
    httpd = ThreadedHTTPServer(("0.0.0.0", HTTP_PORT), OfflineGameHandler)
    log(f"[*] Offline Game HTTP Server listening on 0.0.0.0:{HTTP_PORT}")
    while True:
        try:
            httpd.serve_forever()
        except Exception as e:
            log(f"[-] HTTP server error: {e}")
            time.sleep(0.5)

def start_https():
    httpd = ThreadedHTTPSServer(("0.0.0.0", HTTPS_PORT), OfflineGameHandler, CERT_FILE, KEY_FILE)
    log(f"[*] Offline Game HTTPS Server listening on 0.0.0.0:{HTTPS_PORT}")
    while True:
        try:
            httpd.serve_forever()
        except Exception as e:
            log(f"[-] HTTPS server error: {e}")
            time.sleep(0.5)

def start_grpc():
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    server.add_generic_rpc_handlers((TakashoGenericRpcHandler(),))
    if not server.add_insecure_port(f"0.0.0.0:{GRPC_INSECURE_PORT}"):
        raise OSError(f"Could not bind gRPC insecure port {GRPC_INSECURE_PORT}")
    
    if os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE):
        with open(KEY_FILE, "rb") as f:
            key_data = f.read()
        with open(CERT_FILE, "rb") as f:
            cert_data = f.read()
        server_creds = grpc.ssl_server_credentials(((key_data, cert_data),))
        if not server.add_secure_port(f"0.0.0.0:{GRPC_SSL_PORT}", server_creds):
            raise OSError(f"Could not bind gRPC SSL port {GRPC_SSL_PORT}")
        log(f"[*] Takasho gRPC Server listening on insecure 0.0.0.0:{GRPC_INSECURE_PORT} and SSL 0.0.0.0:{GRPC_SSL_PORT}")
    else:
        raise FileNotFoundError(
            "gRPC SSL listener requires certs/server.crt and certs/server.key. "
            "Run 'python scripts/generate_certs.py' first."
        )
    
    server.start()
    server.wait_for_termination()

def main():
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    if not (os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE)):
        raise FileNotFoundError(
            f"Missing TLS certificate/key ({CERT_FILE}, {KEY_FILE}). "
            "Run 'python scripts/generate_certs.py' first."
        )
    validate_masterdata()
    indexed_tables = preload_all_tables()
    print(f"[+] Indexed {indexed_tables} MasterData tables into catalog memory cache.")
    print("=== takt op. Symphony Dedicated Offline Server ===")
    print(f"Save Data File: {SAVE_FILE}")
    print(f"Server Log:     {LOG_FILE}")
    print("Masterdata JSON: 241 validated")
    auto_launch = "--server-only" not in sys.argv[1:] and os.environ.get("OFFLINE_AUTO_LAUNCH_GAME", "1") != "0"
    open_ports = [port for port in (HTTP_PORT, HTTPS_PORT, GRPC_INSECURE_PORT, GRPC_SSL_PORT) if _port_open(port)]
    if open_ports:
        if len(open_ports) != 4 or not _existing_server_is_ready():
            log(f"[!] Required server ports are already occupied: {open_ports}; stopping to avoid a duplicate server.")
            return
        log("[+] Existing offline server is healthy; reusing its listeners.")
        if auto_launch:
            try:
                start_game_bridge()
            except Exception as error:
                log(f"[!] Game launch failed while reusing the server: {error}")
        return

    threads = [
        threading.Thread(target=start_http, daemon=True),
        threading.Thread(target=start_https, daemon=True),
        threading.Thread(target=start_grpc, daemon=True),
    ]
    for thread in threads:
        thread.start()
    if auto_launch:
        deadline = time.time() + 20
        while time.time() < deadline:
            if all(_port_open(port) for port in (HTTP_PORT, HTTPS_PORT, GRPC_INSECURE_PORT, GRPC_SSL_PORT)):
                break
            time.sleep(0.25)
        else:
            log("[!] Not launching game: one or more server listeners did not become ready.")
            return
        try:
            start_game_bridge()
        except Exception as error:
            log(f"[!] Server is running, but automatic game launch failed: {error}")
            log("[!] You can still use the running server; see README for emulator/Frida requirements.")
    try:
        for thread in threads:
            thread.join()
    except KeyboardInterrupt:
        print("\nServer stopped by user.")

def _port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False

def _existing_server_is_ready():
    try:
        with urlopen(f"http://127.0.0.1:{HTTP_PORT}/environment", timeout=3) as response:
            return response.status == 200 and json.load(response).get("applicationId") == "65002002"
    except Exception:
        return False
