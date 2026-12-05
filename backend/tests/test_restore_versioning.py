"""修订接班单与实施回执的领域测试。

不依赖 pytest/httpx：直接调用领域服务，每个用例使用独立的临时数据库。
运行：WORKBENCH_DB=... python3 -m unittest tests.test_restore_versioning
"""
from __future__ import annotations

import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _fresh_app():
    """为每个用例换一个全新的数据库文件并重新加载存储单例。"""
    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
    tmp.close()
    os.environ["WORKBENCH_DB"] = tmp.name
    import app.store as store_module

    importlib.reload(store_module)
    import app.services.restore_versioning as versioning

    importlib.reload(versioning)
    return versioning, tmp.name


class RestoreVersioningTest(unittest.TestCase):
    def setUp(self):
        self.versioning, self.db_path = _fresh_app()

    def tearDown(self):
        Path(self.db_path).unlink(missing_ok=True)

    def handover(self, artifact="青花瓷瓶"):
        return self.versioning.build_handover(artifact=artifact)

    # ── 新版待办与历史证据按版本挂接 ───────────────────────────────
    def test_current_version_keeps_pending_until_receipt_is_resubmitted(self):
        handover = self.handover()
        self.assertEqual(handover["plan"]["版本"], 2)
        states = {step["工序"]: step for step in handover["steps"]}
        # 旧版已承认的裂纹清洗可以承接到新版。
        self.assertTrue(states["裂纹清洗"]["已完成"])
        self.assertEqual(states["裂纹清洗"]["承接自版本"], 1)
        # 旧版粘结回执发布新版时仍在提交中，不能算作新版已完成。
        self.assertFalse(states["环氧树脂灌注"]["已完成"])
        self.assertFalse(states["多余树脂去除"]["已完成"])
        self.assertFalse(states["显微检查"]["已完成"])
        self.assertIn("环氧树脂灌注", [item["工序"] for item in handover["待办"]])
        # 显微检查未满条件，留在待办，且不在当前可领取。
        self.assertEqual(handover["显微检查"]["状态"], "待办")
        self.assertTrue(handover["显微检查"]["需要领取"])
        self.assertFalse(handover["显微检查"]["当前可领取"])
        self.assertEqual(handover["显微检查"]["阻塞工序"], [3])

    def test_resubmitting_old_receipt_carries_by_original_process_and_material(self):
        result = self.versioning.submit_receipt(
            receipt_no="RCPT-青花瓷瓶-V1-S2", plan_id=2, version=1,
            step_no=2, operator="徐志强", submitted_version=1,
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["counted"])
        handover = self.handover()
        states = {step["工序"]: step for step in handover["steps"]}
        self.assertTrue(states["环氧树脂灌注"]["已完成"])
        self.assertEqual(states["环氧树脂灌注"]["承接自版本"], 1)
        self.assertIn("第1版第2道", result["entry"]["实际完成工序"])
        self.assertEqual(result["entry"]["方案版本"], 1)
        self.assertEqual(result["entry"]["承接版本"], 2)
        # 显微检查仍然未满条件，仍留在待办。
        self.assertTrue(handover["显微检查"]["需要领取"])

    def test_receipt_replay_is_only_counted_once(self):
        first = self.versioning.submit_receipt(
            receipt_no="RCPT-青花瓷瓶-V1-S2", plan_id=2, version=1,
            step_no=2, operator="徐志强", submitted_version=1,
        )
        second = self.versioning.submit_receipt(
            receipt_no="RCPT-青花瓷瓶-V1-S2", plan_id=2, version=1,
            step_no=2, operator="徐志强", submitted_version=1,
        )
        self.assertTrue(first["ok"])
        self.assertTrue(second["duplicate"])
        self.assertFalse(second["counted"])
        # 只有一笔记录，且结论一致。
        rows = [
            row for row in self.versioning._rows("restore_process")
            if row.get("回执编号") == "RCPT-青花瓷瓶-V1-S2"
        ]
        self.assertEqual(len(rows), 1)
        handover = self.handover()
        counted = [
            item for item in handover["steps"][1]["证据"] if item["计入完成"]
        ]
        self.assertEqual(len(counted), 1)

    def test_receipt_on_blocked_step_stays_pending(self):
        result = self.versioning.submit_receipt(
            plan_id=6, version=2, step_no=4, step="显微检查", operator="x",
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "STEP_BLOCKED")
        handover = self.handover()
        micro = handover["显微检查"]
        self.assertFalse(micro["已完成"])
        self.assertEqual(micro["状态"], "待办")

    def test_same_step_number_with_different_name_is_not_counted(self):
        # 旧版第 4 道是表面补色，新版第 4 道是显微检查：序号相同名字不同。
        handover = self.handover()
        self.assertEqual(handover["steps"][3]["工序"], "显微检查")
        self.assertFalse(handover["steps"][3]["已完成"])
        # 显微检查的证据里不存在旧版的表面补色（旧版本来也没有补色回执）。
        self.assertEqual(handover["steps"][3]["证据"], [])
        # 旧版的补色仍作为旧版的待办保留，而不是被新版同名序号吞掉。
        version_one = handover["versions"][0]
        self.assertIn("表面补色", [s["工序"] for s in version_one["步骤"]])
        self.assertFalse(
            next(s for s in version_one["步骤"] if s["工序"] == "表面补色")["已完成"]
        )

    def test_claim_only_picks_next_eligible_step(self):
        claim = self.versioning.claim_step(artifact="青花瓷瓶", operator="李雅琴")
        self.assertTrue(claim["ok"])
        self.assertEqual(claim["entry"]["工序"], "环氧树脂灌注")
        # 显微检查条件未满足时不能领取。
        blocked = self.versioning.claim_step(
            artifact="青花瓷瓶", step_no=4, step="显微检查", operator="李雅琴",
        )
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["code"], "STEP_BLOCKED")

    def test_micro_check_still_needs_claim_after_bond_is_carried(self):
        self.versioning.submit_receipt(
            receipt_no="RCPT-青花瓷瓶-V1-S2", plan_id=2, version=1,
            step_no=2, operator="徐志强", submitted_version=1,
        )
        micro = self.handover()["显微检查"]
        self.assertTrue(micro["需要领取"])
        self.assertFalse(micro["已领取"])
        self.assertFalse(micro["当前可领取"])
        self.assertEqual(micro["状态"], "待办")
        self.assertEqual(micro["阻塞工序"], [3])

    def test_publish_revision_cancels_polish_and_adds_micro_check(self):
        result = self.versioning.publish_revision(
            base_plan_id=2,
            cancel_steps=["表面补色"],
            add_steps=[{"工序": "显微检查", "工艺": "显微检查", "材料": "体视显微镜"}],
            reason="取消补色，增加显微检查",
        )
        self.assertTrue(result["ok"])
        entry = result["entry"]
        steps = [step["工序"] for step in self.versioning.steps_for(entry)]
        self.assertNotIn("表面补色", steps)
        self.assertEqual(entry["版本"], 3)
        self.assertTrue(result["message"].startswith("已发布青花瓷瓶修复方案第 3 版"))
        # 重投同一次修订不创建第 4 版。
        retry = self.versioning.publish_revision(
            base_plan_id=2,
            cancel_steps=["表面补色"],
            add_steps=[{"工序": "显微检查", "工艺": "显微检查", "材料": "体视显微镜"}],
            reason="取消补色，增加显微检查",
        )
        self.assertTrue(retry["duplicate"])
        self.assertEqual(retry["entry"]["版本"], 3)

    def test_versions_keep_own_history(self):
        handover = self.handover()
        versions = {version["版本"]: version for version in handover["versions"]}
        self.assertEqual(set(versions), {1, 2})
        self.assertIn("表面补色", [s["工序"] for s in versions[1]["步骤"]])
        self.assertIn("显微检查", [s["工序"] for s in versions[2]["步骤"]])
        self.assertNotIn("表面补色", [s["工序"] for s in versions[2]["步骤"]])
        # 旧版证据仍挂在旧版本上，不并入新版。
        history = handover["历史实施证据"]
        self.assertTrue(all(item["版本"] == 1 for item in history))


if __name__ == "__main__":
    unittest.main()
