import sys
import unittest
import json
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from server_core import masterdata_catalog, storage


class MasterdataCatalogTests(unittest.TestCase):
    def test_preload_indexes_all_241_tables_and_storage_reads_the_cache(self):
        self.assertEqual(masterdata_catalog.preload_all_tables(), 241)
        self.assertEqual(set(masterdata_catalog._CATALOG_CACHE),
                         set(masterdata_catalog.ALL_MASTERDATA_TABLES))
        self.assertEqual(set(masterdata_catalog._INDEX_CACHE),
                         set(masterdata_catalog.ALL_MASTERDATA_TABLES))
        self.assertIs(storage.load_master_rows("ItemMaster"),
                      masterdata_catalog.get_catalog_table("ItemMaster"))
        self.assertEqual(storage.get_master_row("ItemMaster", 127000015)["contentType"], 127)

    def test_catalog_rejects_unregistered_tables(self):
        with self.assertRaises(KeyError):
            masterdata_catalog.get_catalog_table("UnregisteredMaster")

    def test_offline_save_keeps_existing_inventory_and_collections(self):
        save_path = Path(storage.SAVE_FILE)
        if not save_path.exists():
            self.skipTest("No local data/offline_save.json present yet; run scripts/init_save.py")
        save = json.loads(save_path.read_text(encoding="utf-8"))
        self.assertIsInstance(save.get("inventory", {}).get("items"), list)
        self.assertIsInstance(save.get("inventory", {}).get("keywords"), list)
        self.assertIsInstance(save.get("equipments"), list)
        self.assertIsInstance(save.get("phonemes"), list)


if __name__ == "__main__":
    unittest.main()
