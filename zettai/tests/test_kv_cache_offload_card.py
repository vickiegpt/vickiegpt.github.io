import json
from pathlib import Path
import re
import subprocess
import unittest
import xml.etree.ElementTree as ElementTree


REPO_ROOT = Path(__file__).resolve().parents[1]
INDEX_HTML = REPO_ROOT / "index.html"

ENGLISH_TITLE = "KV-Cache Offload to CXL Memory"
ENGLISH_DESC = (
    "Keep active KV blocks in GPU HBM and move colder blocks to scalable CXL "
    "memory. The RISC-V RPU directs placement, eviction, and prefetch while "
    "descriptor-driven DMA moves data between tiers."
)
CHINESE_TITLE = "KV Cache 卸载至 CXL 内存"
CHINESE_DESC = (
    "将活跃 KV block 保留在 GPU HBM 中，把较冷的 block 移入可扩展的 CXL memory。"
    "RISC-V RPU 负责放置、淘汰和预取决策，描述符驱动 DMA 在内存层级间移动数据。"
)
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


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def normalized_i18n_text(fragment, key):
    pattern = (
        r"<(?P<tag>[A-Za-z][\w:-]*)\b[^>]*\bdata-i18n=[\"']%s[\"'][^>]*>"
        r"(?P<body>.*?)</(?P=tag)\s*>" % re.escape(key)
    )
    match = re.search(pattern, fragment, re.DOTALL)
    if match is None:
        return None
    return " ".join(re.sub(r"<[^>]+>", " ", match.group("body")).split())


class KVCacheOffloadCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = INDEX_HTML.read_text(encoding="utf-8")
        start = cls.html.find("<!-- KV-Cache CXL Offload -->")
        end = cls.html.find("<!-- CXL/LPU Expansion -->", start)
        cls.card = cls.html[start:end] if start >= 0 and end > start else ""
        cls.inline_scripts = re.findall(
            r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>',
            cls.html,
            re.IGNORECASE | re.DOTALL,
        )
        translation_script = next(
            script for script in cls.inline_scripts if "var translations =" in script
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

    def parsed_card(self):
        self.assertTrue(self.card, "KV-cache offload card is missing")
        match = re.search(r"(<div\b.*</div>)\s*$", self.card, re.DOTALL)
        self.assertIsNotNone(match, "offload card wrapper is missing")
        try:
            return ElementTree.fromstring(match.group(1))
        except ElementTree.ParseError as error:
            self.fail("offload card is not well-formed XML-compatible HTML: %s" % error)

    def test_first_card_has_approved_copy_and_badges(self):
        root = self.parsed_card()
        self.assertEqual(
            ENGLISH_TITLE,
            normalized_i18n_text(self.card, "products.computeTitle"),
        )
        self.assertEqual(
            ENGLISH_DESC,
            normalized_i18n_text(self.card, "products.computeDesc"),
        )
        self.assertNotIn("RISCV + XPU Compute Platform", self.card)

        badges = [
            " ".join((span.text or "").split())
            for span in root.iter()
            if local_name(span.tag) == "span" and span.get("data-i18n") is None
        ]
        self.assertEqual(["GPU HBM", "RPU + DMA", "CXL Memory"], badges)

    def test_icon_is_decorative_and_encodes_bidirectional_tiering(self):
        root = self.parsed_card()
        svgs = [element for element in root.iter() if local_name(element.tag) == "svg"]
        self.assertEqual(1, len(svgs))
        svg = svgs[0]
        self.assertEqual("80", svg.get("width"))
        self.assertEqual("80", svg.get("height"))
        self.assertEqual("0 0 100 100", svg.get("viewBox"))
        self.assertEqual("true", svg.get("aria-hidden"))
        self.assertEqual("false", svg.get("focusable"))

        tiers = {
            element.get("data-tier")
            for element in svg.iter()
            if element.get("data-tier")
        }
        controllers = {
            element.get("data-controller")
            for element in svg.iter()
            if element.get("data-controller")
        }
        flows = [
            element
            for element in svg.iter()
            if element.get("data-flow") is not None
        ]
        self.assertEqual({"gpu-hbm", "cxl-memory"}, tiers)
        self.assertEqual({"rpu-dma"}, controllers)
        self.assertCountEqual(
            [element.get("data-flow") for element in flows],
            ["offload", "prefetch"],
        )
        self.assertTrue(all(element.get("marker-end") for element in flows))

        ids = [element.get("id") for element in svg.iter() if element.get("id")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(value.startswith("kv-card-") for value in ids))
        marker_ids = {
            element.get("id")
            for element in svg.iter()
            if local_name(element.tag) == "marker"
        }
        for flow in flows:
            marker = re.fullmatch(r"url\(#([^)]+)\)", flow.get("marker-end"))
            self.assertIsNotNone(marker)
            self.assertIn(marker.group(1), marker_ids)

        forbidden = {"animate", "foreignObject", "image", "text"}
        present = {local_name(element.tag) for element in svg.iter()}
        self.assertFalse(forbidden.intersection(present))

    def test_change_stays_in_the_existing_card_scope(self):
        self.assertTrue(self.card, "KV-cache offload card is missing")
        self.assertNotIn('id="kv-cache-offload"', self.html)
        self.assertEqual(
            "CXL + LPU Memory and Data-Path Expansion",
            normalized_i18n_text(self.html, "products.expansionTitle"),
        )
        self.assertEqual(
            "A programmable CXL/LPU card extends the platform with external memory, "
            "local SSD capacity, QSFP-DD networking, and BMC monitoring. It is aimed "
            "at long-horizon agent state, retrieval indexes, artifact stores, "
            "memory-resident services, networking, and storage offload.",
            normalized_i18n_text(self.html, "products.expansionDesc"),
        )
        self.assertRegex(
            self.card,
            r'(?s)<a\b[^>]*href="#resources"[^>]*>.*?'
            r'data-i18n="products\.docsCta"',
        )
        self.assertNotRegex(
            self.card,
            r"(?:\d+(?:\.\d+)?\s*(?:%|x|×|ns|us|µs|ms|s|GB/s|Gb/s|GBps|"
            r"IOPS|TOPS|TFLOPS|tokens/(?:s|sec)))",
        )

    def test_compute_card_translations_match_approved_copy(self):
        expected = {
            "en": {"computeTitle": ENGLISH_TITLE, "computeDesc": ENGLISH_DESC},
            "zh": {"computeTitle": CHINESE_TITLE, "computeDesc": CHINESE_DESC},
        }
        for language, values in expected.items():
            products = self.translations[language]["products"]
            for key, value in values.items():
                self.assertEqual(
                    value,
                    products[key],
                    "%s.products.%s" % (language, key),
                )

    def test_all_inline_javascript_parses(self):
        for index, script in enumerate(self.inline_scripts):
            result = subprocess.run(
                ["node", "--check"],
                input=script,
                universal_newlines=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.assertEqual(
                0,
                result.returncode,
                "inline script %d failed syntax check:\n%s" % (index, result.stderr),
            )


if __name__ == "__main__":
    unittest.main()
