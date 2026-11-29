import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from protocol.protobuf_utils import encode_int, protobuf_fields
from server_core.rpc_player import _exchange_equipment, _purchase_stamina, _set_disguise


class PlayerEconomyTests(unittest.TestCase):
    def test_set_disguise_validates_target_and_persists_the_selection(self):
        save = {"characters": [{"id": 101000001, "unlocked": True}]}
        with patch("server_core.storage.update_save_data") as update:
            self.assertTrue(_set_disguise(encode_int(1, 101000001) + encode_int(2, 144000100),
                                          save, 123))
        self.assertEqual(save["characters"][0]["disguise_id"], 144000100)
        update.assert_called_once_with({"characters": save["characters"]})

        save = {"characters": [{"id": 101000001, "unlocked": True}]}
        with patch("server_core.storage.update_save_data") as update:
            self.assertFalse(_set_disguise(encode_int(1, 101000001) + encode_int(2, 144000101),
                                           save, 123))
        self.assertNotIn("disguise_id", save["characters"][0])
        update.assert_not_called()

    def test_stamina_purchase_uses_master_cost_and_caps_at_999(self):
        save = {"player": {"stamina": 950, "free_stones": 100}, "inventory": {"items": []},
                "progress": {}}
        request = encode_int(1, 0)
        with patch("server_core.storage.update_save_data") as update:
            response = _purchase_stamina(request, save, "10001", b"common", b"system", 123,
                                        lambda *_: b"fresh-common")

        self.assertEqual(save["player"]["stamina"], 999)
        self.assertEqual(save["player"]["free_stones"], 70)
        self.assertEqual(save["progress"]["stamina_purchases"]["counts"], {"0": 1})
        self.assertIn((2, 0, 49), list(protobuf_fields(response)))
        update.assert_called_once()

    def test_equipment_exchange_consumes_only_unlocked_unassigned_input(self):
        save = {
            "player": {}, "inventory": {"items": []},
            "equipments": [
                {"id": 102011016, "player_equipment_id": "fodder", "battle_character_master_id": 0,
                 "is_lock": False},
                {"id": 102011016, "player_equipment_id": "equipped", "battle_character_master_id": 101000001,
                 "is_lock": False},
            ],
        }
        with patch("server_core.storage.update_save_data") as update:
            response = _exchange_equipment(encode_int(1, 102011010), save, "10001", b"common",
                                           b"system", 123, lambda *_: b"fresh-common")

        self.assertEqual([row["player_equipment_id"] for row in save["equipments"]],
                         ["equipped", "offline-102011010"])
        self.assertIn((1, 2, b"fresh-common"), list(protobuf_fields(response)))
        update.assert_called_once()


if __name__ == "__main__":
    unittest.main()
