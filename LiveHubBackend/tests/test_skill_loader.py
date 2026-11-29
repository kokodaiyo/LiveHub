import unittest
from pathlib import Path

from core.skill_loader import SkillManager


class LiveHubSkillTests(unittest.TestCase):
    def setUp(self):
        self.manager = SkillManager(str(Path(__file__).resolve().parents[1] / "skills"))
        self.manager.load()

    def test_only_four_livehub_skills_load(self):
        self.assertEqual(len(self.manager.skills), 4)
        self.assertEqual(self.manager.errors, [])
        self.assertTrue(all("livehub_" in skill.path for skill in self.manager.skills))

    def test_shared_and_specialist_skills_are_scoped_to_agent(self):
        billing = self.manager.prompt_for("物业费怎么算", "billing")
        fault = self.manager.prompt_for("电梯停了", "fault")
        self.assertIn("本小区知识与出处边界", billing)
        self.assertIn("物业收费答疑", billing)
        self.assertNotIn("物业故障处理", billing)
        self.assertIn("本小区知识与出处边界", fault)
        self.assertIn("物业故障处理", fault)
        self.assertNotIn("物业收费答疑", fault)

    def test_active_skills_exclude_saas_instructions(self):
        content = "\n".join(skill.content for skill in self.manager.skills)
        for term in ("自动续费", "API Key", "订单号", "退款到账"):
            self.assertNotIn(term, content)


if __name__ == "__main__":
    unittest.main()
