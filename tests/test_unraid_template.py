import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class UnraidTemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = ET.parse(ROOT / "unraid-templates" / "discord-voice-announcer.xml").getroot()

    def test_container_values(self):
        self.assertEqual(self.root.tag, "Container")
        self.assertEqual(self.root.findtext("Repository"), "ghcr.io/mchusky/discord-voice-announcer:latest")
        self.assertEqual(self.root.findtext("Network"), "bridge")
        self.assertEqual(self.root.findtext("Privileged"), "false")

    def test_security_runtime(self):
        extras = self.root.findtext("ExtraParams")
        for keyword in ("--init", "--read-only", "--tmpfs /tmp:", "--log-driver=none", "--cap-drop=ALL", "--security-opt=no-new-privileges:true"):
            with self.subTest(keyword=keyword):
                self.assertIn(keyword, extras)

    def test_no_ports_or_volumes(self):
        self.assertIsNone(self.root.find("Port"))
        self.assertIsNone(self.root.find("Volume"))

    def test_required_variables(self):
        configs = {elem.get("Target"): elem for elem in self.root.findall("Config")}
        self.assertEqual(configs["DISCORD_TOKEN"].get("Mask"), "true")
        self.assertEqual(configs["DISCORD_TOKEN"].get("Required"), "true")
        self.assertEqual(configs["GUILD_ID"].get("Required"), "true")
        self.assertEqual(configs["TTS_VOICE"].get("Default"), "en-US-JennyNeural")

    def test_all_files_present(self):
        for file_name in ("Dockerfile", "compose.yaml", "README.md", "LICENSE", "icon.png", ".github/workflows/docker-publish.yml"):
            self.assertTrue((ROOT / file_name).exists(), file_name)


if __name__ == "__main__":
    unittest.main()
