import importlib.util
import sys
import unittest
from pathlib import Path

import _support  # noqa: F401  (sets up the ``wsp`` package in sys.modules)

ROOT = Path(__file__).resolve().parents[1]

# Execute the plugin entry point under the ``wsp`` package so its relative
# imports resolve, without disturbing the shared test package.
_spec = importlib.util.spec_from_file_location("wsp_plugin_init", ROOT / "__init__.py")
plugin = importlib.util.module_from_spec(_spec)
plugin.__package__ = "wsp"
sys.modules["wsp_plugin_init"] = plugin
_spec.loader.exec_module(plugin)


class RoutingTests(unittest.TestCase):
    def test_skill_frontmatter_description_has_triggers(self):
        path = ROOT / "skills" / "webscraper" / "SKILL.md"
        meta = plugin.read_skill_frontmatter(path)
        self.assertEqual(meta.get("name"), "webscraper")
        description = str(meta.get("description", "")).lower()
        self.assertIn("scrape this website", description)
        self.assertIn("scrape this url", description)

    def test_routing_text_names_the_real_sequence(self):
        text = plugin.ROUTING_TEXT
        self.assertIn("tool_search", text)
        self.assertIn("scrape_smart", text)
        self.assertIn("terminal", text)
        self.assertIn("tool_call", text)
        self.assertIn("directly", text)
        self.assertLess(len(text), 1000)

    def test_register_wires_prompt_section_and_skill_description(self):
        captured = {"tools": [], "commands": [], "sections": [], "skills": []}

        class Ctx:
            def register_tool(self, **kwargs):
                captured["tools"].append(kwargs["name"])

            def register_command(self, name, handler, **kwargs):
                captured["commands"].append(name)

            def register_system_prompt_section(self, section_id, content, position="after_memory"):
                captured["sections"].append((section_id, content, position))

            def register_skill(self, name, path, description="", frontmatter=None):
                captured["skills"].append((name, description))

        plugin.register(Ctx())

        self.assertEqual(len(captured["tools"]), 6)
        self.assertIn("scrape", captured["commands"])
        self.assertEqual(captured["sections"][0][0], "webscraper.routing")
        self.assertEqual(captured["sections"][0][2], "after_memory")
        self.assertTrue(captured["skills"])
        skill_name, description = captured["skills"][0]
        self.assertEqual(skill_name, "webscraper")
        self.assertIn("scrape this website", description.lower())


if __name__ == "__main__":
    unittest.main()
