import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server_core.storage import apply_offline_rewards, offline_reward_updates


class OfflineRewardsTests(unittest.TestCase):
    def test_wallet_and_inventory_rewards(self):
        save = {
            "player": {"coins": 5, "paid_gems": 11, "free_gems": 7,
                       "paid_stones": 3, "free_stones": 4, "stamina": 990},
            "inventory": {"items": [{"id": 30001, "count": 2}]},
        }
        player, inventory = apply_offline_rewards(save, {
            106000001: 10, 110000001: 20, 113000001: 4,
            201000001: 2, 202000001: 4, 211000001: 6, 212000001: 20,
            114000001: 2, 115000001: 3,
            30001: 3, 30002: 1, 999: -5,
        })
        self.assertEqual((player["coins"], player["stamina"], player["exp"],
                          player["paid_gems"], player["free_gems"],
                          player["paid_stones"], player["free_stones"]),
                         (15, 999, 4, 13, 11, 9, 24))
        self.assertEqual(inventory["items"], [
            {"id": 30001, "count": 5}, {"id": 114000001, "count": 2},
            {"id": 115000001, "count": 3}, {"id": 30002, "count": 1},
        ])

    def test_memory_rewards_create_distinct_equipment_instances(self):
        save = {"player": {}, "inventory": {"items": []}}

        apply_offline_rewards(save, {102010007: 2})

        equipments = save["equipments"]
        self.assertEqual([row["id"] for row in equipments], [102010007, 102010007])
        self.assertEqual(len({row["player_equipment_id"] for row in equipments}), 2)
        self.assertEqual(save["inventory"]["items"], [])
        self.assertEqual(offline_reward_updates(save)["equipments"], equipments)

    def test_consume_contents_spends_each_wallet_currency_from_its_own_bucket(self):
        from server_core.rpc_api import _consume_contents

        save = {"player": {"paid_gems": 10, "free_gems": 20,
                           "paid_stones": 30, "free_stones": 40}}

        self.assertTrue(_consume_contents(save, {
            201000001: 1, 202000001: 2, 211000001: 3, 212000001: 4,
        }))
        self.assertEqual(save["player"], {
            "paid_gems": 9, "free_gems": 18, "paid_stones": 27, "free_stones": 36,
        })

    def test_generic_wallet_rewards_credit_free_gems_and_stones(self):
        save = {"player": {"free_gems": 5, "paid_gems": 10,
                            "free_stones": 3, "paid_stones": 7}}

        apply_offline_rewards(save, {107000001: 4, 108000001: 6})

        self.assertEqual(save["player"], {"free_gems": 9, "paid_gems": 10,
                                          "free_stones": 9, "paid_stones": 7})

    def test_generic_wallet_cost_spends_free_first_and_is_atomic(self):
        from server_core.rpc_api import _consume_contents

        save = {
            "player": {"free_gems": 5, "paid_gems": 10,
                       "free_stones": 4, "paid_stones": 8},
            "inventory": {"items": [{"id": 115000001, "count": 2}]},
        }
        before = {"player": dict(save["player"]),
                  "inventory": {"items": [dict(save["inventory"]["items"][0])]}}

        self.assertFalse(_consume_contents(save, {107000001: 8, 108000001: 13,
                                                  115000001: 1}))
        self.assertEqual(save, before)
        self.assertTrue(_consume_contents(save, {107000001: 8, 108000001: 7,
                                                 115000001: 1}))
        self.assertEqual(save["player"], {"free_gems": 0, "paid_gems": 7,
                                          "free_stones": 0, "paid_stones": 5})
        self.assertEqual(save["inventory"]["items"][0]["count"], 1)


if __name__ == "__main__":
    unittest.main()
