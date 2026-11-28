"""换位预留确定性业务测试。

覆盖题目场景与规则：
1. 测绘口径：签字齐全且生效的最新版本才是口径，草稿/被替代版本不算。
2. 可换入余量 = 测绘可用面积 - 既有展位占用，而不是场馆登记总余量。
3. 同展期已确认预留合计不得超过当次生效测绘余量。
4. 断线重投按 client_request_id 复用原预留，不重复占量。
5. 放弃只归还本预留自己名下的面积，同申请人其他预留不受影响。
6. 未确认/放弃的一方保留原展位。
7. 测绘口径变化会把超出新余量的已确认预留回退为待确认。
8. 没有生效测绘或签字不齐全时不能发放/生效。
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import swap
from app.store import store

VENUE = "A馆主展厅"
VENUE_B = "B馆多功能厅"
PERIOD = "2026秋季科技文化博览会"


class SwapTestBase(unittest.TestCase):
    """每个用例使用独立的数据快照，避免共享内存仓库互相污染。"""

    def setUp(self):
        self._tables = copy.deepcopy(store._tables)
        self._counters = copy.deepcopy(store._id_counters)
        self._events = copy.deepcopy(store.event_log.entries)
        store.rebuild_indices()

    def tearDown(self):
        store._tables = self._tables
        store._id_counters = self._counters
        store.event_log.entries = self._events
        store.rebuild_indices()

    def issue(self, **values):
        entry, errors, reused = swap.issue_reservation(values)
        self.assertEqual(errors, [], f"受理不应报错: {errors}")
        return entry, reused


class TestSurveyCaliber(SwapTestBase):
    """测绘口径：哪份真正生效。"""

    def test_effective_survey_is_signed_v2_not_superseded_v1(self):
        effective = swap.effective_survey(VENUE, PERIOD)
        self.assertIsNotNone(effective)
        self.assertEqual(effective["测绘编号"], "SURV-2026-0002")
        self.assertEqual(effective["版本"], "v2")
        self.assertEqual(effective["测绘可用面积"], 1012)

    def test_unsigned_draft_never_effective(self):
        draft = store.find("venue_survey", 3)
        self.assertFalse(draft["签字齐全"])
        self.assertNotEqual(swap.effective_survey(VENUE, PERIOD)["id"], 3)

    def test_candidate_view_marks_which_is_effective(self):
        items = swap.survey_candidates(VENUE, PERIOD)
        by_id = {item["id"]: item for item in items}
        self.assertTrue(by_id[2]["is_effective"])
        self.assertFalse(by_id[1]["is_effective"])
        self.assertFalse(by_id[3]["is_effective"])
        self.assertIn("不参与裁决", by_id[1]["口径说明"])
        self.assertIn("签字不齐全", by_id[3]["口径说明"])

    def test_activate_unsigned_survey_rejected(self):
        result = swap.activate_survey(3)
        self.assertFalse(result["ok"])
        self.assertIn("签字不齐全", result["reason"])


class TestAvailabilityView(SwapTestBase):
    """可换入余量：测绘可用面积 - 既有展位占用。"""

    def test_measured_remaining_uses_survey_and_occupancy(self):
        snapshot = swap.capacity_snapshot(VENUE, PERIOD)
        self.assertEqual(snapshot["existing_occupancy"]["total"], 1000)
        self.assertEqual(snapshot["survey_area"], 1012)
        self.assertEqual(snapshot["measured_remaining"], 12)
        self.assertEqual(snapshot["available_for_swap"], 12)

    def test_venue_total_remaining_is_bigger_and_not_the_caliber(self):
        # 场馆登记可用面积 2000 - 已用 1000 = 1000，但不是换位可用口径。
        snapshot = swap.capacity_snapshot(VENUE, PERIOD)
        self.assertEqual(snapshot["venue_total_remaining"], 1000)
        self.assertNotEqual(snapshot["venue_total_remaining"], snapshot["measured_remaining"])

    def test_availability_view_lists_venue_period_pairs(self):
        view = swap.swap_view(VENUE, PERIOD)
        self.assertEqual(view["total"], 1)
        self.assertEqual(view["items"][0]["measured_remaining"], 12)


class TestScenarioTwoCurators(SwapTestBase):
    """题目场景：20㎡ 先受理、更正测绘余 12㎡、12㎡ 后受理。"""

    def test_seed_reservations_have_expected_status(self):
        zhang = store.find("swap_reservation", 1)
        qian = store.find("swap_reservation", 2)
        self.assertEqual(zhang["status"], "待确认")
        self.assertEqual(zhang["换入面积"], 20)
        self.assertEqual(qian["status"], "待确认")
        self.assertEqual(qian["换入面积"], 12)

    def test_zhang_20_cannot_confirm_under_12_remaining(self):
        result = swap.confirm_reservation(1)
        self.assertFalse(result["ok"])
        self.assertIn("不足", result["reason"])
        self.assertEqual(store.find("swap_reservation", 1)["status"], "待确认")

    def test_qian_12_can_confirm_under_12_remaining(self):
        result = swap.confirm_reservation(2)
        self.assertTrue(result["ok"], result["reason"])
        self.assertEqual(result["reservation"]["status"], "已确认")
        self.assertEqual(result["reservation"]["确认测绘"], "SURV-2026-0002")

    def test_confirmed_total_never_exceeds_effective_remaining(self):
        swap.confirm_reservation(2)
        snapshot = swap.capacity_snapshot(VENUE, PERIOD)
        self.assertEqual(snapshot["confirmed_area"], 12)
        self.assertLessEqual(snapshot["confirmed_area"], snapshot["measured_remaining"])
        # 12㎡ 被占后，20㎡ 更不可能确认
        self.assertFalse(swap.confirm_reservation(1)["ok"])

    def test_unconfirmed_party_keeps_original_booth(self):
        result = swap.confirm_reservation(1)
        retained = result["evaluation"]["retained_booth"]
        self.assertEqual(retained["展位编号"], "BOOT-A01")
        self.assertEqual(retained["面积"], 600)

    def test_sheet_shows_linked_vs_effective_survey(self):
        sheet = swap.reservation_sheet(1)
        self.assertTrue(sheet["ok"])
        evaluation = sheet["evaluation"]
        self.assertEqual(evaluation["linked_survey"]["测绘编号"], "SURV-2026-0001")
        self.assertFalse(evaluation["linked_survey_effective"])
        self.assertEqual(evaluation["effective_survey"]["测绘编号"], "SURV-2026-0002")
        self.assertFalse(sheet["confirmable"])
        self.assertEqual(sheet["retained_booth"]["展位编号"], "BOOT-A01")

    def test_qian_sheet_is_confirmable_and_linked_survey_effective(self):
        sheet = swap.reservation_sheet(2)
        self.assertTrue(sheet["confirmable"])
        self.assertTrue(sheet["evaluation"]["linked_survey_effective"])
        self.assertEqual(sheet["retained_booth"]["展位编号"], "BOOT-A02")

    def test_board_reports_both_reservations(self):
        board = swap.swap_board()
        self.assertEqual(board["total"], 2)
        self.assertEqual(board["confirmable_count"], 1)
        self.assertEqual(board["pending_count"], 2)


class TestIdempotentResubmission(SwapTestBase):
    """断线重投：只认原来的那份预留。"""

    def test_same_request_id_returns_same_reservation(self):
        before = len(store.rows("swap_reservation"))
        entry, reused = self.issue(
            **{
                "场馆名称": VENUE,
                "展期": PERIOD,
                "申请人": "张策展",
                "原展位": "BOOT-A01",
                "换入面积": 20,
                "client_request_id": "req-zhang-20",
            }
        )
        self.assertTrue(reused)
        self.assertEqual(entry["id"], 1)
        self.assertEqual(len(store.rows("swap_reservation")), before)

    def test_different_request_id_creates_new_reservation(self):
        before = len(store.rows("swap_reservation"))
        entry, reused = self.issue(
            **{
                "场馆名称": VENUE,
                "展期": PERIOD,
                "申请人": "张策展",
                "原展位": "BOOT-A01",
                "换入面积": 5,
                "client_request_id": "req-zhang-retry-2",
            }
        )
        self.assertFalse(reused)
        self.assertNotEqual(entry["id"], 1)
        self.assertEqual(len(store.rows("swap_reservation")), before + 1)

    def test_resubmit_after_confirm_still_returns_same_confirmed_row(self):
        swap.confirm_reservation(2)
        entry, reused = self.issue(
            **{
                "场馆名称": VENUE,
                "展期": PERIOD,
                "申请人": "钱总监",
                "原展位": "BOOT-A02",
                "换入面积": 12,
                "client_request_id": "req-qian-12",
            }
        )
        self.assertTrue(reused)
        self.assertEqual(entry["status"], "已确认")


class TestAbandonReleasesOnlyOwnArea(SwapTestBase):
    """放弃只归还自己名下的面积。"""

    def _confirm_two_on_venue_b(self):
        first, _ = self.issue(
            **{
                "场馆名称": VENUE_B,
                "展期": PERIOD,
                "申请人": "甲",
                "原展位": "BOOT-B01",
                "换入面积": 200,
                "client_request_id": "req-jia",
            }
        )
        second, _ = self.issue(
            **{
                "场馆名称": VENUE_B,
                "展期": PERIOD,
                "申请人": "甲",
                "原展位": "BOOT-B01",
                "换入面积": 100,
                "client_request_id": "req-jia-2",
            }
        )
        self.assertTrue(swap.confirm_reservation(first["id"])["ok"])
        self.assertTrue(swap.confirm_reservation(second["id"])["ok"])
        return first, second

    def test_abandon_confirmed_releases_exact_area(self):
        first, second = self._confirm_two_on_venue_b()
        before = swap.capacity_snapshot(VENUE_B, PERIOD)
        self.assertEqual(before["confirmed_area"], 300)

        result = swap.abandon_reservation(first["id"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["released_area"], 200)

        after = swap.capacity_snapshot(VENUE_B, PERIOD)
        self.assertEqual(after["confirmed_area"], 100)
        self.assertEqual(store.find("swap_reservation", second["id"])["status"], "已确认")
        self.assertEqual(after["available_for_swap"], before["available_for_swap"] + 200)

    def test_abandon_pending_releases_nothing(self):
        zhang = store.find("swap_reservation", 1)
        before = swap.capacity_snapshot(VENUE, PERIOD)
        result = swap.abandon_reservation(zhang["id"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["released_area"], 0)
        after = swap.capacity_snapshot(VENUE, PERIOD)
        self.assertEqual(after["available_for_swap"], before["available_for_swap"])
        self.assertEqual(zhang["status"], "已放弃")

    def test_abandon_keeps_retained_booth(self):
        result = swap.abandon_reservation(1)
        self.assertEqual(result["retained_booth"]["展位编号"], "BOOT-A01")


class TestSurveyActivationRollsBackOverLimit(SwapTestBase):
    """测绘口径变化：已确认超出新余量的预留回退，最终合计不超口径。"""

    def test_activation_rolls_back_confirmed_over_new_limit(self):
        # 先让场景回到“v1 是唯一签字版本”，在 24㎡ 口径下确认 A馆 20㎡。
        v1 = store.find("venue_survey", 1)
        v2 = store.find("venue_survey", 2)
        v1["status"] = "已签署"
        v2["签字齐全"] = False
        v2["status"] = "草稿"
        result = swap.confirm_reservation(1)
        self.assertTrue(result["ok"], result["reason"])
        self.assertEqual(swap.capacity_snapshot(VENUE, PERIOD)["confirmed_area"], 20)

        # 测绘员送回签字齐全的更正结果（12㎡），确认合计被压回口径内。
        v2["签字齐全"] = True
        v2["签署时间"] = "2026-09-08"
        v2["status"] = "待生效"
        activation = swap.activate_survey(2)
        self.assertTrue(activation["ok"], activation["reason"])
        rolled = activation["rolled_back"]
        self.assertEqual(len(rolled), 1)
        self.assertEqual(rolled[0]["受理编号"], "SWAP-2026-0001")
        self.assertEqual(store.find("swap_reservation", 1)["status"], "待确认")

        snapshot = swap.capacity_snapshot(VENUE, PERIOD)
        self.assertEqual(snapshot["confirmed_area"], 0)
        self.assertLessEqual(snapshot["confirmed_area"], snapshot["measured_remaining"])
        self.assertEqual(store.find("swap_reservation", 1)["保留展位"], "BOOT-A01")

    def test_activation_keeps_reservations_within_new_limit(self):
        swap.confirm_reservation(2)
        activation = swap.activate_survey(2)  # 补完生效手续
        self.assertTrue(activation["ok"])
        self.assertEqual(activation["rolled_back"], [])
        self.assertEqual(store.find("swap_reservation", 2)["status"], "已确认")

    def test_signed_correction_governs_before_activation(self):
        # v2 尚在“待生效”办理中，但签字齐全，已经是裁决口径（12㎡）。
        v2 = store.find("venue_survey", 2)
        self.assertEqual(v2["status"], "待生效")
        self.assertEqual(swap.effective_survey(VENUE, PERIOD)["id"], 2)
        self.assertFalse(swap.confirm_reservation(1)["ok"])
        self.assertTrue(swap.confirm_reservation(2)["ok"])

    def test_activate_stale_signed_survey_rejected(self):
        # v1 签字齐全但被 v2 覆盖，不能再作为生效口径。
        store.find("venue_survey", 1)["status"] = "待生效"
        result = swap.activate_survey(1)
        self.assertFalse(result["ok"])
        self.assertIn("不是", result["reason"])


class TestIssueValidation(SwapTestBase):
    """发放预留的边界条件。"""

    def test_reject_when_no_effective_survey(self):
        entry, errors, _ = swap.issue_reservation({
            "场馆名称": "C馆临展区",
            "展期": PERIOD,
            "申请人": "王运营",
            "原展位": "BOOT-A01",
            "换入面积": 10,
            "client_request_id": "req-no-survey",
        })
        self.assertIsNone(entry)
        self.assertTrue(any("生效测绘" in error for error in errors))

    def test_reject_booth_not_in_venue(self):
        entry, errors, _ = swap.issue_reservation({
            "场馆名称": VENUE,
            "展期": PERIOD,
            "申请人": "张策展",
            "原展位": "BOOT-B01",
            "换入面积": 5,
            "client_request_id": "req-wrong-venue",
        })
        self.assertIsNone(entry)
        self.assertTrue(any("不属于" in error for error in errors))

    def test_over_cap_request_still_accepted_as_pending(self):
        # 余量 12㎡ 时申请 20㎡ 仍可受理（拿到受理编号），但不能确认。
        entry, _ = self.issue(
            **{
                "场馆名称": VENUE,
                "展期": PERIOD,
                "申请人": "张策展",
                "原展位": "BOOT-A01",
                "换入面积": 20,
                "client_request_id": "req-over",
            }
        )
        self.assertEqual(entry["status"], "待确认")
        self.assertTrue(entry["abnormal"])
        self.assertFalse(swap.confirm_reservation(entry["id"])["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
