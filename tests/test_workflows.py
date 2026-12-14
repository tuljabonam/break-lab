"""Invariants for whole cursor-chain comparison."""
import copy
import unittest

from breaklab.workflows import compare_workflows


def page(cursor, ids, nxt, status=200):
    return {"request_cursor": cursor, "status": status,
            "body": {"items": [{"id": val} for val in ids], "next_cursor": nxt}}


def scenario(old, new, **settings):
    return {"scenarios": [{"id": "test", "settings": settings,
                           "old": {"pages": old}, "new": {"pages": new}}]}


def codes(data):
    return {f["code"] for f in compare_workflows(data)}


class WorkflowTests(unittest.TestCase):
    def test_identical_complete_chains(self):
        chain = [page(None, [1, 2], "next"), page("next", [3], None)]
        self.assertEqual(compare_workflows(scenario(chain, chain)), [])

    def test_missing_last_item(self):
        a = [page(None, [1, 2], "n"), page("n", [3, 4], None)]
        b = [page(None, [1, 2], "n"), page("n", [3], None)]
        self.assertIn("workflow.items_missing", codes(scenario(a, b)))

    def test_page_size_change_not_breaking_when_all_items_present(self):
        a = [page(None, [1], "n"), page("n", [2, 3], None)]
        b = [page(None, [1, 2], "x"), page("x", [3], None)]
        self.assertEqual(compare_workflows(scenario(a, b)), [])

    def test_duplicate_page_boundary(self):
        a = [page(None, [1], "n"), page("n", [2], None)]
        b = [page(None, [1], "n"), page("n", [1, 2], None)]
        self.assertIn("workflow.duplicate_ids", codes(scenario(a, b)))

    def test_cursor_mismatch(self):
        a = [page(None, [1], "n"), page("bad", [2], None)]
        self.assertIn("workflow.cursor_chain_mismatch", codes(scenario(a, a)))

    def test_repeated_cursor(self):
        a = [page(None, [1], "n"), page("n", [2], "n")]
        self.assertIn("workflow.cursor_cycle", codes(scenario(a, a)))

    def test_truncated_capture(self):
        a = [page(None, [1], "n")]
        self.assertIn("workflow.truncated_capture", codes(scenario(a, a)))

    def test_order_drift_opt_in(self):
        a = [page(None, [1, 2], None)]
        b = [page(None, [2, 1], None)]
        self.assertEqual(compare_workflows(scenario(a, b)), [])
        self.assertIn("workflow.order_changed", codes(scenario(a, b, order_sensitive=True)))

    def test_new_results_are_review_not_breaking_by_default(self):
        a = [page(None, [1], None)]
        b = [page(None, [1, 2], None)]
        f = compare_workflows(scenario(a, b))
        self.assertEqual(f[0]["severity"], "warning")

    def test_missing_items_path(self):
        a = [page(None, [1], None)]
        a[0]["body"].pop("items")
        self.assertIn("workflow.path_missing", codes(scenario(a, a)))

    def test_max_pages(self):
        with self.assertRaises(ValueError):
            compare_workflows(scenario([page(None, [1], "n"), page("n", [2], None)], [page(None, [1], None)], max_pages=1))

    def test_id_type_changes(self):
        a = [page(None, [1], None)]
        b = [page(None, ["1"], None)]
        self.assertIn("workflow.items_missing", codes(scenario(a, b)))

    def test_ids_not_in_report(self):
        a = [page(None, ["user-secret-123"], None)]
        b = [page(None, [], None)]
        self.assertNotIn("user-secret-123", str(compare_workflows(scenario(a, b))))

    def test_invalid_status_ends_comparison(self):
        a = [page(None, [1], None)]
        b = [page(None, [1], None, status=500)]
        self.assertIn("workflow.page_status", codes(scenario(a, b)))
        self.assertIn("workflow.comparison_partial", codes(scenario(a, b)))

    def test_invalid_scenarios(self):
        for data in ({}, {"scenarios": {}}, {"scenarios": [{"id": ""}]}):
            with self.subTest(data=data), self.assertRaises((ValueError, KeyError)):
                compare_workflows(data)


if __name__ == "__main__":
    unittest.main()
