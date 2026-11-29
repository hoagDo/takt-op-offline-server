import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from protocol.protobuf_utils import encode_int, protobuf_fields
from server_core.rpc_mission import (_battle_pass_season, _receive_battle_pass_level_reward,
                                    _receive_login_reward, _record_login_day)
from server_core.storage import load_master_rows


class LiveOpsTests(unittest.TestCase):
    def test_battle_pass_claim_checks_level_season_and_prevents_duplicate(self):
        save = {
            "player": {"region": 1, "coins": 0, "free_stones": 0},
            "inventory": {"items": []},
            "progress": {"battle_pass": {"level": 2, "claimed_level_rewards": []}},
        }
        season = _battle_pass_season(save, 1800000000)
        stage = next(row for row in load_master_rows("BattlePassSeasonStageMaster")
                     if row["battlePassSeasonId"] == season["id"] and row["stageLevel"] == 1)
        reward = next(row for row in load_master_rows("BattlePassLevelMaster")
                      if row["region"] == 1 and row["stageId"] == stage["id"] and row["expLevel"] == 2)
        writes = []
        request = encode_int(1, 2)
        with patch("server_core.storage.update_save_data", side_effect=writes.append):
            response = _receive_battle_pass_level_reward(
                request, save, "10001", b"common", b"system", 1800000000,
                lambda *_: b"fresh-common",
            )
            self.assertEqual(len(writes), 1)
            self.assertEqual(save["progress"]["battle_pass"]["claimed_level_rewards"],
                             [f"{season['id']}:{stage['id']}:2"])
            _receive_battle_pass_level_reward(request, save, "10001", b"common", b"system", 1800000000,
                                              lambda *_: b"fresh-common")
            self.assertEqual(len(writes), 1)

        reward_contents = {int(entry.split(":", 1)[0]): int(entry.split(":", 1)[1])
                           for entry in reward["rewards"]}
        if 106000001 in reward_contents:
            self.assertEqual(save["player"]["coins"], reward_contents[106000001])
        self.assertIn((1, 2, b"fresh-common"), list(protobuf_fields(response)))

    def test_login_days_increment_once_per_day_and_claim_is_idempotent(self):
        save = {"player": {"free_stones": 0}, "inventory": {"items": []}, "progress": {}}
        writes = []
        with patch("server_core.storage.update_save_data", side_effect=writes.append):
            _record_login_day(save, 1800000000)
            _record_login_day(save, 1800000000)
            self.assertEqual(save["progress"]["login_rewards"]["login_days"], 1)
            _record_login_day(save, 1800086400)
            self.assertEqual(save["progress"]["login_rewards"]["login_days"], 2)

            request = encode_int(1, 10002) + encode_int(2, 1)
            response = _receive_login_reward(
                request, save, "10001", b"common", b"system", 1800086400,
                lambda *_: b"fresh-common",
            )
            self.assertEqual(save["player"]["free_stones"], 200)
            self.assertEqual(save["progress"]["login_rewards"]["claimed_reward_ids"], [1])
            _receive_login_reward(request, save, "10001", b"common", b"system", 1800086400,
                                  lambda *_: b"fresh-common")
            self.assertEqual(save["player"]["free_stones"], 200)
        self.assertIn((1, 2, b"fresh-common"), list(protobuf_fields(response)))

    def test_login_reward_character_id_unlocks_character_instead_of_inventory_item(self):
        save = {
            "characters": [], "player": {}, "inventory": {"items": []},
            "progress": {"login_rewards": {"login_days": 8, "last_login_date": "2026-10-26",
                                             "claimed_reward_ids": []}},
        }
        request = encode_int(1, 20001) + encode_int(2, 8)

        with patch("server_core.storage.update_save_data"):
            _receive_login_reward(request, save, "10001", b"common", b"system", 1800000000,
                                  lambda *_: b"fresh-common")

        self.assertTrue(any(row["id"] == 101000032 for row in save["characters"]))
        self.assertFalse(any(item["id"] == 101000032 for item in save["inventory"]["items"]))
        self.assertEqual(save["progress"]["login_rewards"]["claimed_reward_ids"], [28])


if __name__ == "__main__":
    unittest.main()
