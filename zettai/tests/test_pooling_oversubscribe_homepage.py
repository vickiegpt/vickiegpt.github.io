import html as html_module
import json
from pathlib import Path
import re
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
INDEX_HTML = REPO_ROOT / "index.html"

CAMPAIGN = "Your agents. Ready for action."
RESOURCE_POOLS = {"memory", "accelerators", "storage", "data-path"}
MEMORY_TIERS = {"hot", "warm", "cold", "capacity"}
FABRIC_CONTROLS = {"fabric-manager", "rpu-dma", "qos-telemetry"}

EXPECTED_TRANSLATIONS = {
    "en": {
        "nav.fabric": "Pooling",
        "hero.badge": "INFRASTRUCTURE FOR AI AGENTS",
        "hero.title": CAMPAIGN,
        "hero.subtitle": (
            "Connect models and tools. Give every agent room to work."
        ),
        "pooling.title": "The rack, not the node, is the unit of allocation.",
        "pooling.poolTitle": "Pool Everything.",
        "pooling.oversubscribeTitle": "Oversubscribe Everything.",
        "pooling.guardrailTitle": "Policy, not a promise of free capacity.",
    },
    "zh": {
        "nav.fabric": "资源池化",
        "hero.badge": "面向智能体的基础设施",
        "hero.title": "让智能体，开始行动。",
        "hero.subtitle": "连接模型与工具，为每个智能体提供执行与记忆空间。",
        "pooling.title": "让机架而不是节点，成为资源分配单元。",
        "pooling.poolTitle": "池化一切。",
        "pooling.oversubscribeTitle": "超配一切。",
        "pooling.guardrailTitle": "这是策略，不是免费的容量。",
    },
}

NODE_TRANSLATION_PROBE = r"""
const vm = require("vm");
const source = require("fs").readFileSync(0, "utf8");
const context = {document: {addEventListener() {}}};
vm.createContext(context);
vm.runInContext(
  source.replace("var translations =", "globalThis.__translations ="),
  context
);
process.stdout.write(JSON.stringify(context.__translations));
"""


def normalized_text(fragment):
    without_tags = re.sub(r"<[^>]+>", " ", fragment)
    return html_module.unescape(" ".join(without_tags.split()))


def text_for_i18n(fragment, key):
    pattern = (
        r"<(?P<tag>[A-Za-z][\w:-]*)\b[^>]*\b(?:data-i18n|data-i18n-html)="
        r"[\"']%s[\"'][^>]*>(?P<body>.*?)</(?P=tag)\s*>" % re.escape(key)
    )
    match = re.search(pattern, fragment, re.DOTALL)
    return normalized_text(match.group("body")) if match else None


def marker_values(fragment, attribute):
    return set(re.findall(r"\b%s=[\"']([^\"']+)[\"']" % attribute, fragment))


def translation_value(dictionary, path):
    value = dictionary
    for key in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
        if value is None:
            return None
    return value


class PoolingOversubscribeHomepageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX_HTML.read_text(encoding="utf-8")
        hero_start = cls.html.find("<!-- Hero Section -->")
        hero_end = cls.html.find("<!-- Main Content -->", hero_start)
        cls.hero = cls.html[hero_start:hero_end] if hero_start >= 0 else ""

        pooling_start = cls.html.find("<!-- Pooling & Oversubscription -->")
        pooling_end = cls.html.find("<!-- Products Section -->", pooling_start)
        cls.pooling = (
            cls.html[pooling_start:pooling_end]
            if pooling_start >= 0 and pooling_end > pooling_start
            else ""
        )

        inline_scripts = re.findall(
            r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>',
            cls.html,
            re.IGNORECASE | re.DOTALL,
        )
        translation_script = next(
            script for script in inline_scripts if "var translations =" in script
        )
        probe = subprocess.run(
            ["node", "-e", NODE_TRANSLATION_PROBE],
            input=translation_script,
            universal_newlines=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if probe.returncode != 0:
            raise AssertionError(probe.stderr)
        cls.translations = json.loads(probe.stdout)

    def test_agents_are_the_homepage_message(self):
        self.assertRegex(
            self.html,
            r"<title>zett\.ai - Your agents\. Ready for action\.</title>",
        )
        self.assertIn(
            'content="zett.ai | Your agents. Ready for action."',
            self.html,
        )
        self.assertEqual(CAMPAIGN, text_for_i18n(self.hero, "hero.title"))
        self.assertNotIn("RISCV + XPU Infrastructure for Agentic Workloads", self.hero)
        self.assertRegex(
            self.html,
            r'<a\b[^>]*href="#pooling"[^>]*data-i18n="nav\.fabric"',
        )

    def test_pooling_section_models_resources_tiers_and_controls(self):
        self.assertTrue(self.pooling, "pooling section is missing")
        self.assertIn('id="pooling"', self.pooling)
        self.assertEqual(
            RESOURCE_POOLS,
            marker_values(self.pooling, "data-resource-pool"),
        )
        self.assertEqual(
            MEMORY_TIERS,
            marker_values(self.pooling, "data-memory-tier"),
        )
        self.assertEqual(
            FABRIC_CONTROLS,
            marker_values(self.pooling, "data-fabric-control"),
        )

    def test_oversubscription_has_explicit_guardrails_and_boundaries(self):
        self.assertTrue(self.pooling, "pooling section is missing")
        copy = normalized_text(self.pooling)
        copy_lower = copy.lower()
        self.assertIn("policy, not a promise of free capacity", copy_lower)
        for term in (
            "quota",
            "admission control",
            "qos",
            "telemetry",
            "failure isolation",
        ):
            self.assertIn(term, copy_lower)
        self.assertIn("nvlink/nvswitch stays inside the gpu domain", copy_lower)
        self.assertIn("workload-scoped regions", copy_lower)
        self.assertIn("not one globally coherent domain", copy_lower)

    def test_campaign_and_pooling_copy_are_bilingual(self):
        for language, expected in EXPECTED_TRANSLATIONS.items():
            for path, value in expected.items():
                self.assertEqual(
                    value,
                    translation_value(self.translations[language], path),
                    "%s.%s" % (language, path),
                )

        section_keys = set(
            re.findall(
                r'\b(?:data-i18n|data-i18n-html)=["\']([^"\']+)["\']',
                self.pooling,
            )
        )
        self.assertTrue(section_keys, "pooling section has no translation keys")
        for language in ("en", "zh"):
            for key in section_keys:
                self.assertTrue(
                    translation_value(self.translations[language], key),
                    "%s.%s is missing" % (language, key),
                )

    def test_unverified_marketing_claims_are_absent(self):
        self.assertTrue(self.pooling, "pooling section is missing")
        for claim in (
            "9×",
            "9x",
            "50%",
            "5×",
            "5x",
            "75%+",
            "8 virtual LPUs",
            "4096-node production",
            "IB-equivalent",
        ):
            self.assertNotIn(claim, self.pooling)


if __name__ == "__main__":
    unittest.main()
