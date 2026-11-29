import io
import json
import ssl
import sys
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.http_api import OfflineGameHandler, ThreadedHTTPServer, ThreadedHTTPSServer
from config import CERT_FILE, KEY_FILE, MASTERDATA_DIR, MASTERDATA_VERSION
from protocol.codec import decrypt_master_password, unpack
from server_core.protocol import BOOTSTRAP_COMMON_KEY


@contextmanager
def _local_api():
    server = ThreadedHTTPServer(("127.0.0.1", 0), OfflineGameHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    with (patch("api.http_api.load_save_data", return_value={}),
          patch("api.http_api.log")):
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            thread.join()
            server.server_close()


@contextmanager
def _local_https_api():
    server = ThreadedHTTPSServer(("127.0.0.1", 0), OfflineGameHandler, CERT_FILE, KEY_FILE)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    with (patch("api.http_api.load_save_data", return_value={}),
          patch("api.http_api.log")):
        thread.start()
        try:
            yield f"https://127.0.0.1:{server.server_address[1]}", ssl._create_unverified_context()
        finally:
            server.shutdown()
            thread.join()
            server.server_close()


class MasterdataDeliveryTests(unittest.TestCase):
    def test_assets_advertises_a_downloadable_version_and_empty_zip_password(self):
        with _local_api() as base_url:
            with urllib.request.urlopen(base_url + "/public/assets") as response:
                body = json.loads(unpack(bytes.fromhex(response.read().decode("ascii")),
                                         BOOTSTRAP_COMMON_KEY))

        asset = body["assets_info"]
        self.assertTrue(asset["needUpdateMasterData"])
        self.assertEqual(asset["masterDataUrl"],
                         "https://score-ww-player-public-api-obt.mobage.world"
                         f"/public/masterdata/{MASTERDATA_VERSION}")
        self.assertEqual(decrypt_master_password(asset["pwd"], BOOTSTRAP_COMMON_KEY), "")

    def test_download_returns_all_server_tables_as_an_unencrypted_zip(self):
        with _local_api() as base_url:
            with urllib.request.urlopen(
                    f"{base_url}/public/masterdata/{MASTERDATA_VERSION}") as response:
                self.assertEqual(response.headers["Content-Type"], "application/zip")
                content = response.read()

        master_dir = Path(MASTERDATA_DIR)
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertEqual(set(archive.namelist()), {path.name for path in master_dir.glob("*.json")})
            self.assertEqual(len(archive.infolist()), 241)
            self.assertFalse(any(item.flag_bits & 1 for item in archive.infolist()))
            self.assertIsNone(archive.testzip())
            rows = json.loads(archive.read("EquipmentExchangeMaster.json"))
            shop_rows = {int(row["id"]): row for row in
                         json.loads(archive.read("ShopProductMaster.json"))}
        expected = json.loads((master_dir / "EquipmentExchangeMaster.json").read_text(encoding="utf-8"))
        self.assertEqual(rows, expected)
        rainbow_topup = shop_rows[10001]
        self.assertEqual((rainbow_topup["costType"], rainbow_topup["costId"],
                          rainbow_topup["discountedPrice"], rainbow_topup["rmbPrice"]),
                         (1, 212000001, 60, 0))
        rainbow_purchase = shop_rows[17001]
        self.assertEqual((rainbow_purchase["costType"], rainbow_purchase["costId"],
                          rainbow_purchase["discountedPrice"], rainbow_purchase["rmbPrice"]),
                         (1, 212000001, 60, 0))
        self.assertFalse([row["id"] for row in shop_rows.values()
                          if row.get("costType") == 2 and int(row.get("rmbPrice", 0)) > 0])

    def test_https_listener_serves_the_same_masterdata_zip(self):
        with _local_https_api() as (base_url, ssl_context):
            with urllib.request.urlopen(
                    f"{base_url}/public/masterdata/{MASTERDATA_VERSION}", context=ssl_context) as response:
                content = response.read()
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertEqual(len(archive.infolist()), 241)
            self.assertIsNone(archive.testzip())

    def test_download_rejects_another_version(self):
        with _local_api() as base_url:
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(base_url + "/public/masterdata/not-the-current-version")
        self.assertEqual(error.exception.code, 404)
        error.exception.close()


if __name__ == "__main__":
    unittest.main()
