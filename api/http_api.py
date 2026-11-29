import io
import json
import ssl
import socketserver
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from protocol.codec import pack
from config import GRPC_SSL_PORT, HOST_BRIDGE_IP, MASTERDATA_DIR, MASTERDATA_VERSION, server_timestamp
from protocol import codec
from server_core.protocol import BOOTSTRAP_COMMON_KEY, make_encrypted_password
from server_core.storage import load_save_data, log, update_save_data


def _masterdata_archive():
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        for path in sorted(Path(MASTERDATA_DIR).glob("*.json")):
            output.write(path, path.name)
    return archive.getvalue()


def _offline_iap_products():
    shop_path = Path(MASTERDATA_DIR) / "ShopProductMaster.json"
    rows = json.loads(shop_path.read_text(encoding="utf-8"))
    by_lcx = {}
    for row in rows:
        pid = str(row.get("lcxProductId") or "").strip()
        if not pid:
            continue
        price = int(row.get("discountedPrice") or row.get("labeledPrice") or 0)
        desc = str(row.get("localizeKey") or row.get("name") or pid)
        if pid not in by_lcx or (price > 0 and by_lcx[pid][0] == 0):
            by_lcx[pid] = (price, desc)
    products = []
    for pid in sorted(by_lcx):
        price, desc = by_lcx[pid]
        products.append({
            "storeProduct": {"store": "GOOGLE", "id": pid},
            "tier": str(price),
            "productPayload": "",
            "tierPrice": str(price),
            "priceCode": "Free Echomond",
            "displayPrice": f"{price} Free Echomond",
            "exchanged": False,
            "productDescription": desc,
            "description": desc,
            "title": desc,
            "currency": "USD",
            "price": float(price),
            "period": "",
            "store": "GOOGLE",
            "productId": pid,
            "groupId": "",
            "priority": 0,
        })
    return products


class ThreadedHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

class ThreadedHTTPSServer(ThreadedHTTPServer):
    def __init__(self, server_address, RequestHandlerClass, certfile, keyfile):
        super().__init__(server_address, RequestHandlerClass)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(certfile=certfile, keyfile=keyfile)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(10.0)
        try:
            ssl_sock = self.context.wrap_socket(sock, server_side=True)
            return ssl_sock, addr
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            raise

class OfflineGameHandler(BaseHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, ssl.SSLError, BrokenPipeError, OSError):
            pass

    def log_message(self, format, *args):
        log(f"[HTTP] {format % args}")

    def _set_headers(self, status=200, content_type="application/json; charset=utf-8", content_length=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if content_length is not None:
            self.send_header("Content-Length", str(content_length))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS, PUT")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Requested-With")
        self.end_headers()

    def do_OPTIONS(self):
        self._set_headers(200)

    def do_GET(self):
        self._handle_request("GET")

    def do_POST(self):
        self._handle_request("POST")

    def do_PUT(self):
        self._handle_request("PUT")

    def _handle_request(self, method):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length > 0 else b""
        
        log_entry = f"[{method}] {self.path} (Length: {content_length})"
        if body:
            log_entry += f" Payload: {body.decode('utf-8', errors='ignore')[:300]}"
        log(log_entry)

        masterdata_path = f"/public/masterdata/{MASTERDATA_VERSION}"
        request_path = urlsplit(self.path).path
        if method == "GET" and request_path.startswith("/public/masterdata/"):
            if request_path != masterdata_path:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            response_bytes = _masterdata_archive()
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(len(response_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(response_bytes)
            self.wfile.flush()
            return

        save_data = load_save_data()
        player = save_data.get("player", {})
        characters = save_data.get("characters", [])
        inventory = save_data.get("inventory", {})
        progress = save_data.get("progress", {})

        agreements_list = [
            {
                "id": 1,
                "agreement_id": 1,
                "type": 1,
                "agreement_type": 1,
                "title": "User Agreement",
                "name": "User Agreement",
                "agreement_name": "User Agreement",
                "url": "https://lcx-prod-dot-score.mobage.world/agreement",
                "agreement_url": "https://lcx-prod-dot-score.mobage.world/agreement",
                "content": "takt op. Symphony User Agreement",
                "text": "takt op. Symphony User Agreement",
                "data": "takt op. Symphony User Agreement",
                "version": "1.0",
                "agreement_version": "1.0",
                "agreed": True,
                "is_agreed": 1,
                "has_agreed": True,
                "required": 1
            },
            {
                "id": 2,
                "agreement_id": 2,
                "type": 2,
                "agreement_type": 2,
                "title": "Privacy Policy",
                "name": "Privacy Policy",
                "agreement_name": "Privacy Policy",
                "url": "https://lcx-prod-dot-score.mobage.world/privacy",
                "agreement_url": "https://lcx-prod-dot-score.mobage.world/privacy",
                "content": "takt op. Symphony Privacy Policy",
                "text": "takt op. Symphony Privacy Policy",
                "data": "takt op. Symphony Privacy Policy",
                "version": "1.0",
                "agreement_version": "1.0",
                "agreed": True,
                "is_agreed": 1,
                "has_agreed": True,
                "required": 1
            }
        ]
        agreement_obj = {
            "disable": True,
            "isNative": False,
            "title": "User Agreement",
            "content": "takt op. Symphony User Agreement",
            "version": "1.0",
            "mainUrl": "https://lcx-prod-dot-score.mobage.world/agreement",
            "agreement": agreements_list,
            "agreements": agreements_list,
            "list": agreements_list,
            "items": agreements_list,
            "data": agreements_list
        }

        if "environment" in self.path or "/v1/env" in self.path:
            mock_response = {
                "applicationId": "65002002",
                "isProd": True,
                "code": 0,
                "status": "OK",
                "msg": "success",
                "data": {
                    "environment": "live",
                    "region": "ap",
                    "sandbox": False,
                    "server_time": server_timestamp(),
                    "maintenance": False,
                    "auth_server": "https://lcx-prod-dot-score.mobage.world",
                    "dstore_url": "https://lcx-prod-dot-score.mobage.world",
                    "agreement": agreement_obj,
                    "agreements": agreements_list,
                    "agreement_data": agreements_list,
                    "agreement_list": agreements_list
                }
            }
        elif "module/init" in self.path or "module" in self.path:
            mock_response = {
                # LCX deserializes the response root as ModuleConfigEntity.
                "code": 0,
                "status": "OK",
                "msg": "success",
                "agreements": agreement_obj,
                "auth": [],
                "ad": [],
                "payment": [],
                "share": [],
                "googleCollection": False,
                "walletEnabled": False,
            }
        elif "identity/user-id-token" in self.path:
            mock_response = {
                "lcxUserIdToken": "OFFLINE_LCX_ID_TOKEN_10001",
                "code": 0,
                "status": "OK",
                "msg": "success",
                "data": {"lcxUserIdToken": "OFFLINE_LCX_ID_TOKEN_10001"}
            }
        elif "identity/link-state" in self.path:
            mock_response = {
                "hasAnyLink": True,
                "code": 0,
                "status": "OK",
                "msg": "success",
                "data": {"hasAnyLink": True}
            }
        elif "realms" in self.path:
            server_entry = {
                "initial_realm_id": "1",
                "name": "Offline Conductor (Local)",
                "game_server": f"{HOST_BRIDGE_IP}:{GRPC_SSL_PORT}",
                "http_server": "https://score-ww-player-public-api-obt.mobage.world",
                "status": 1,
                "extra_info2": "",
            }
            mock_response = {"realms": [server_entry]}
        elif "assets" in self.path:
            enc_pwd = make_encrypted_password("")
            domain = "https://score-ww-player-public-api-obt.mobage.world"
            master_data_url = f"{domain}/public/masterdata/{MASTERDATA_VERSION}"
            asset_info = {
                "masterDataVersion": MASTERDATA_VERSION,
                "master_data_version": MASTERDATA_VERSION,
                "masterDataUrl": master_data_url,
                "master_data_url": master_data_url,
                # shortcut: force refresh until runtime proves the local cache is compatible.
                "needUpdateMasterData": True,
                "need_update_master_data": True,
                "needUpdateAssetBundle": False,
                "need_update_asset_bundle": False,
                "hasDirtyFile": False,
                "has_dirty_file": False,
                "assetsBundleVersion": "e681396a-4e90-4671-9ad3-c7827eecb0b7",
                "assets_bundle_version": "e681396a-4e90-4671-9ad3-c7827eecb0b7",
                "assetsBundleUrl": "",
                "assets_bundle_url": "",
                "encrypted_password": enc_pwd,
                "pwd": enc_pwd,
                "password": enc_pwd,
                "domain": domain,
                "backupMasterDataUrl": "",
                "backup_master_data_url": "",
                "backupAssetsBundleUrl": "",
                "backup_assets_bundle_url": "",
                "backupDomain": "",
                "backup_domain": ""
            }
            mock_response = {
                "code": 0,
                "status": "OK",
                "msg": "success",
                "encrypted_password": enc_pwd,
                "pwd": enc_pwd,
                "password": enc_pwd,
                "assets_info": asset_info,
                "backup_assets_info": asset_info,
                "data": asset_info,
                "assets": asset_info,
                "asset": asset_info,
                **asset_info
            }
        elif "sync" in self.path or "save" in self.path:
            if body:
                try:
                    payload = json.loads(body.decode("utf-8"))
                    update_save_data(payload)
                except Exception:
                    pass
            mock_response = {
                "code": 0,
                "status": "OK",
                "msg": "save_success",
                "data": {"sync_time": server_timestamp(), "status": "SAVED"}
            }
        elif "tw/initV2" in self.path:
            mock_response = {
                "code": 0,
                "status": "OK",
                "msg": "success",
                "data": {"init": True, "tracking": False}
            }
        elif "public/basic" in self.path or "basic" in self.path:
            config_obj = {
                "business_id": "YD00105416910467",
                "businessId": "YD00105416910467",
                "sdk_version": "5.4.5",
                "validate_url": "https://lcx-prod-dot-score.mobage.world/yidun",
                "url": "https://lcx-prod-dot-score.mobage.world/yidun"
            }
            config_str = json.dumps(config_obj)
            mock_response = {
                "code": 0,
                "status": "OK",
                "msg": "success",
                "config_data": config_str,
                "config": config_obj,
                "data": {
                    "config_data": config_str,
                    "config": config_obj,
                    **config_obj
                }
            }
        elif "public/announcements" in self.path:
            mock_response = {
                "code": 0,
                "status": "OK",
                "msg": "success",
                "pop_type": 3,
                "popType": 3,
                "announcements": [],
                "list": [],
                "items": [],
                "has_announcement": False,
                "hasAnnouncement": False,
                "data": {
                    "pop_type": 3,
                    "popType": 3,
                    "list": [],
                    "announcements": [],
                    "items": [],
                    "has_announcement": False,
                    "hasAnnouncement": False
                }
            }
        elif "/announcement/" in self.path or self.path.startswith("/announcement"):
            # LCX PostAnnouncementEntity / PreAnnouncementEntity
            mock_response = {
                "canSkip": True,
                "can_skip": True,
                "announcement": None,
                "announcementType": "0",
                "code": 0,
                "status": "OK",
                "msg": "success"
            }
        elif "/iap/product" in self.path:
            # Expose all offline ShopProductMaster LCX entries priced in Free Echomond
            mock_response = _offline_iap_products()
        elif any(k in self.path for k in ["/subs/product", "/iap/purchase-summary"]):
            # LCX Subscription / PurchaseSummary lists expect raw JSON array
            mock_response = []
        elif "wallet/user-balance" in self.path:
            # LCX WalletBalanceResponseEntity (supports both balances and list schemas)
            mock_response = {
                "userId": player.get("uid", "10001"),
                "balances": [],
                "list": [],
                "code": 0,
                "status": "OK",
                "msg": "success"
            }
        elif "currency-exchange" in self.path:
            # LCX StoreBalanceResponseEntity
            mock_response = {
                "userId": player.get("uid", "10001"),
                "balances": [],
                "code": 0,
                "status": "OK",
                "msg": "success"
            }
        else:
            mock_response = {
                "code": 0,
                "status": "OK",
                "msg": "success",
                "data": {
                    "token": "OFFLINE_LOCAL_TOKEN_10001",
                    "uid": player.get("uid", "10001"),
                    "userId": player.get("uid", "10001"),
                    "player_id": player.get("uid", "10001"),
                    "account_name": player.get("name", "Conductor"),
                    "name": player.get("name", "Conductor"),
                    "level": player.get("level", 60),
                    "exp": player.get("exp", 999999),
                    "stamina": player.get("stamina", 999),
                    "free_gems": player.get("free_gems", 999999),
                    "paid_gems": player.get("paid_gems", 999999),
                    "coins": player.get("coins", 99999999),
                    "characters": characters,
                    "character_list": characters,
                    "chara_list": characters,
                    "inventory": inventory,
                    "progress": progress,
                    "session_key": "MOCK_SESSION_KEY_001",
                    "expire_time": 2147483647,
                    "environment": "live",
                    "region": "ap",
                    "sandbox": False,
                    "server_time": server_timestamp(),
                    "maintenance": False,
                    "auth_server": "https://lcx-prod-dot-score.mobage.world",
                    "dstore_url": "https://lcx-prod-dot-score.mobage.world",
                    "agreement": agreement_obj,
                    "agreements": agreements_list
                }
            }

        response_bytes = json.dumps(mock_response, ensure_ascii=False).encode("utf-8")
        if self.path.split("?", 1)[0].startswith("/public/"):
            response_bytes = codec.pack(response_bytes, BOOTSTRAP_COMMON_KEY).hex().encode("ascii")
            self._set_headers(200, "text/plain; charset=us-ascii", content_length=len(response_bytes))
        else:
            self._set_headers(200, content_length=len(response_bytes))
        self.wfile.write(response_bytes)
        self.wfile.flush()
