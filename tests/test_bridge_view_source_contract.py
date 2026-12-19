from pathlib import Path
import unittest


SOURCE = Path(__file__).resolve().parents[1] / "tools" / "bridge_src" / "AIBridge.cs"


class BridgeViewSourceContract(unittest.TestCase):
    def test_view_preserves_clues_and_emits_rainbow_rule_metadata(self):
        source = SOURCE.read_text(encoding="utf-8")
        self.assertIn("CLUE_TAGS_EXTRA", source)
        self.assertIn("CLUE_TAGS", source)
        self.assertIn("clue-rule ", source)
        self.assertIn("clueVisible", source)
        self.assertIn("metaInfo.Contains(\"[#']\")", source)
        self.assertIn("metaInfo.Contains(\"[#]\")", source)

    def test_view_keeps_signed_and_multidigit_clues_in_details(self):
        source = SOURCE.read_text(encoding="utf-8")
        self.assertIn("n != int.MinValue", source)
        self.assertIn("Append(n).Append('\\n')", source)
        self.assertIn('details.Append("clue ").Append(x)', source)


if __name__ == "__main__":
    unittest.main()
