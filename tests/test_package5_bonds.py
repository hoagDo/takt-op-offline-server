import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from protocol.protobuf_utils import encode_int, protobuf_fields
from server_core.rpc_bond import (_give_gift, _player_bond_proto,
                                  _receive_bond_level_reward)
from server_core.storage import load_master_rows


class BondRewardsTests(unittest.TestCase):
    def test_claims_manual_bond_reward_once_and_serializes_claimed_level(self):
        save = {
            "player": {"free_stones": 0}, "characters": [{"id": 101000001, "unlocked": True}],
            "inventory": {"items": []},
            "bonds": {"101000001": {"bonds": 100, "talk_level": 1}},
        }
        writes = []
        request = encode_int(1, 101000001) + encode_int(2, 2)
        with patch("server_core.storage.update_save_data", side_effect=writes.append):
            response = _receive_bond_level_reward(
                request, save, "10001", b"common", b"system", 123,
                lambda *_: b"fresh-common",
            )
            self.assertEqual(save["bonds"]["101000001"]["manual_received_levels"], [2])
            self.assertEqual(save["player"]["free_stones"], 10)
            self.assertEqual(save["inventory"]["keywords"], [{"id": 118000151}])
            self.assertEqual(len(writes), 1)

            _receive_bond_level_reward(request, save, "10001", b"common", b"system", 124,
                                       lambda *_: b"fresh-common")
            self.assertEqual(save["player"]["free_stones"], 10)
            self.assertEqual(len(writes), 1)

        bond_proto = _player_bond_proto("10001", 101000001, {
            **save["bonds"]["101000001"], "manual_received_levels": [2, 3],
        }, 125)
        self.assertEqual([value for field, wire, value in protobuf_fields(bond_proto)
                          if field == 15 and wire == 0], [2, 3])
        self.assertIn((1, 2, b"fresh-common"), list(protobuf_fields(response)))

    def test_gift_consumption_adds_item_exp_and_returns_character_reaction(self):
        save = {
            "characters": [{"id": 101000001, "unlocked": True}],
            "inventory": {"items": [{"id": 123000001, "count": 2}]},
            "bonds": {"101000001": {"bonds": 5, "talk_level": 1}},
        }
        writes = []
        request = (encode_int(1, 101000001) + encode_int(2, 123000001) +
                   encode_int(3, 1))
        with patch("server_core.storage.update_save_data", side_effect=writes.append):
            response = _give_gift(request, save, "10001", b"common", b"system", 123,
                                  lambda *_: b"fresh-common")

        self.assertEqual(save["inventory"]["items"][0]["count"], 1)
        gift_item = next(row for row in load_master_rows("ItemMaster") if row["id"] == 123000001)
        self.assertEqual(save["bonds"]["101000001"]["bonds"], 5 + gift_item["exp"])
        self.assertEqual(len(writes), 1)
        reaction = next(value for field, wire, value in protobuf_fields(response)
                        if field == 2 and wire == 2)
        reaction_fields = {field: value for field, wire, value in protobuf_fields(reaction)}
        gift_master = next(row for row in load_master_rows("CharacterGiftMaster")
                           if row["id"] == 101000001)
        self.assertEqual(reaction_fields[3].decode(), gift_master["afterExpression"])


if __name__ == "__main__":
    unittest.main()
