from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = ROOT / "absurd-research-lab"


class SkillStructureTestCase(unittest.TestCase):
    def test_core_skill_frontmatter_is_portable(self):
        text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        frontmatter = text.split("---", 2)[1]
        fields = {
            line.split(":", 1)[0].strip()
            for line in frontmatter.splitlines()
            if ":" in line
        }
        self.assertEqual(fields, {"name", "description"})
        self.assertIn("name: absurd-research-lab", frontmatter)
        self.assertIn("应对 Token 消耗指标", frontmatter)

    def test_all_skill_relative_links_resolve(self):
        missing = []
        for document in SKILL_ROOT.rglob("*.md"):
            text = document.read_text(encoding="utf-8")
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", text):
                if re.match(r"^(?:https?://|#)", target):
                    continue
                path = document.parent / target.split("#", 1)[0]
                if not path.exists():
                    missing.append(f"{document.relative_to(ROOT)} -> {target}")
        self.assertEqual(missing, [])

    def test_codex_metadata_invokes_the_skill(self):
        metadata = (SKILL_ROOT / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("$absurd-research-lab", metadata)


if __name__ == "__main__":
    unittest.main()
