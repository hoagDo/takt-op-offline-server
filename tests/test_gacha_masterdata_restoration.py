import unittest

from server_core.storage import load_master_rows


class GachaMasterdataRestorationTests(unittest.TestCase):
    def test_new_year_banner_costs_match_their_guaranteed_siblings(self):
        rows = {int(row["id"]): row for row in load_master_rows("GachaMaster")}
        for banner_id, sibling_id in ((1033, 34), (1034, 33)):
            with self.subTest(banner_id=banner_id):
                self.assertEqual(rows[banner_id]["drawOneCost"], rows[sibling_id]["drawOneCost"])
                self.assertEqual(rows[banner_id]["drawOneCost2"], rows[sibling_id]["drawOneCost2"])
                self.assertEqual(
                    rows[banner_id]["drawOneCostDefaultIndex"],
                    rows[sibling_id]["drawOneCostDefaultIndex"],
                )


if __name__ == "__main__":
    unittest.main()
