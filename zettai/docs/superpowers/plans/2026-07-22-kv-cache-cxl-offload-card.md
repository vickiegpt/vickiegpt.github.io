# KV-Cache CXL Offload Product Card Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the homepage's existing RISCV + XPU Compute Platform card with a bilingual KV-cache-to-CXL offload card while preserving the adjacent expansion card and the rest of the page.

**Architecture:** Keep the current Platform Building Blocks grid and mutate only its first card: replace the decorative SVG, fallback copy, badges, and two existing `products` translation values. Add one dependency-free Python 3.6 `unittest` module that extracts the card and translation object from `index.html`, validates scope and accessibility, and uses Node only for JavaScript evaluation/syntax checking.

**Tech Stack:** Static HTML5, native inline SVG, existing Tailwind utility classes, existing vanilla JavaScript i18n, Python 3.6 standard library, Node.js syntax checking.

---

## File Map

- Modify: `index.html:353-380` — replace the first Platform Building Blocks card.
- Modify: `index.html:776-777` — update English `products.computeTitle` and `products.computeDesc`.
- Modify: `index.html:925-926` — update Chinese `products.computeTitle` and `products.computeDesc`.
- Create: `tests/test_kv_cache_offload_card.py` — focused structure, scope, translation, claim, and syntax tests.
- Reference only: `docs/superpowers/specs/2026-07-22-kv-cache-cxl-offload-card-design.md`.

The live `master` checkout contains unrelated uncommitted edits elsewhere in `index.html`. Implement in a new worktree from commit `65e865a`; do not stage, overwrite, or absorb those live edits.

### Task 1: Replace the first Platform Building Blocks card

**Files:**
- Create: `tests/test_kv_cache_offload_card.py`
- Modify: `index.html:353-380`

- [ ] **Step 1: Write the failing card structure and scope tests**

Create `tests/test_kv_cache_offload_card.py` with:

```python
from pathlib import Path
import re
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


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the tests and verify the old card fails them**

Run:

```bash
docker exec nifty_poitras sh -lc '
  cd /root/.config/superpowers/worktrees/zettai/kv-cache-cxl-offload-card &&
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
    -s tests -p "test_kv_cache_offload_card.py" -v
'
```

Expected: `Ran 3 tests` and `FAILED (failures=3)` because the new card/comment is absent.

- [ ] **Step 3: Replace the first card with the minimal approved implementation**

Replace the block beginning with `<!-- Compute Platform -->` and ending immediately before `<!-- CXL/LPU Expansion -->` with:

```html
                <!-- KV-Cache CXL Offload -->
                <div class="border border-slate-200 rounded-lg p-6 hover:shadow-md transition-shadow">
                    <div class="mb-4">
                        <svg width="80" height="80" viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg" aria-hidden="true" focusable="false">
                            <defs>
                                <marker id="kv-card-offload-arrow" markerWidth="7" markerHeight="6" refX="6" refY="3" orient="auto">
                                    <polygon points="0 0, 7 3, 0 6" fill="#f59e0b"/>
                                </marker>
                                <marker id="kv-card-prefetch-arrow" markerWidth="7" markerHeight="6" refX="6" refY="3" orient="auto">
                                    <polygon points="0 0, 7 3, 0 6" fill="#14b8a6"/>
                                </marker>
                            </defs>

                            <g data-tier="gpu-hbm">
                                <rect x="5" y="25" width="24" height="50" rx="5" fill="#8b5cf6" stroke="#6d28d9" stroke-width="2"/>
                                <rect x="10" y="32" width="14" height="7" rx="2" fill="#ddd6fe"/>
                                <rect x="10" y="46" width="14" height="7" rx="2" fill="#c4b5fd"/>
                                <rect x="10" y="60" width="14" height="7" rx="2" fill="#a78bfa"/>
                            </g>

                            <g data-controller="rpu-dma">
                                <circle cx="50" cy="50" r="12" fill="#fbbf24" stroke="#d97706" stroke-width="2"/>
                                <path d="M 44 50 H 56 M 50 44 V 56" stroke="#78350f" stroke-width="2.5" stroke-linecap="round"/>
                            </g>

                            <g data-tier="cxl-memory">
                                <rect x="71" y="18" width="24" height="64" rx="5" fill="#10b981" stroke="#047857" stroke-width="2"/>
                                <rect x="76" y="27" width="14" height="9" rx="2" fill="#d1fae5"/>
                                <rect x="76" y="45" width="14" height="9" rx="2" fill="#a7f3d0"/>
                                <rect x="76" y="63" width="14" height="9" rx="2" fill="#6ee7b7"/>
                            </g>

                            <path data-flow="offload" d="M 29 37 C 40 25, 60 25, 71 37" fill="none" stroke="#f59e0b" stroke-width="3" stroke-linecap="round" marker-end="url(#kv-card-offload-arrow)"/>
                            <path data-flow="prefetch" d="M 71 63 C 60 75, 40 75, 29 63" fill="none" stroke="#14b8a6" stroke-width="3" stroke-linecap="round" marker-end="url(#kv-card-prefetch-arrow)"/>
                        </svg>
                    </div>
                    <h3 class="text-xl font-serif font-bold text-slate-900 mb-2" data-i18n="products.computeTitle">KV-Cache Offload to CXL Memory</h3>
                    <p class="text-sm text-slate-600 mb-4 leading-relaxed" data-i18n="products.computeDesc">
                        Keep active KV blocks in GPU HBM and move colder blocks to scalable CXL memory. The RISC-V RPU directs placement, eviction, and prefetch while descriptor-driven DMA moves data between tiers.
                    </p>
                    <div class="flex flex-wrap gap-2 mb-4">
                        <span class="bg-slate-100 text-slate-700 text-xs font-mono font-medium px-2.5 py-1 rounded">GPU HBM</span>
                        <span class="bg-slate-100 text-slate-700 text-xs font-mono font-medium px-2.5 py-1 rounded">RPU + DMA</span>
                        <span class="bg-slate-100 text-slate-700 text-xs font-mono font-medium px-2.5 py-1 rounded">CXL Memory</span>
                    </div>
                    <a href="#resources" class="inline-flex items-center gap-1.5 text-sm font-medium text-brand-600 hover:text-brand-800 transition-colors">
                        <i data-lucide="file-text" class="w-4 h-4"></i>
                        <span data-i18n="products.docsCta">View product documents</span>
                    </a>
                </div>

```

- [ ] **Step 4: Run the three focused tests and verify GREEN**

Run the command from Step 2.

Expected: `Ran 3 tests` and `OK`.

- [ ] **Step 5: Review and commit the card increment**

Run:

```bash
docker exec nifty_poitras sh -lc '
  cd /root/.config/superpowers/worktrees/zettai/kv-cache-cxl-offload-card &&
  git diff --check &&
  git diff -- index.html tests/test_kv_cache_offload_card.py
'
```

Confirm only `index.html` and `tests/test_kv_cache_offload_card.py` changed, then commit:

```bash
docker exec nifty_poitras sh -lc '
  cd /root/.config/superpowers/worktrees/zettai/kv-cache-cxl-offload-card &&
  git add index.html tests/test_kv_cache_offload_card.py &&
  git commit -m "feat: replace compute card with CXL KV-cache offload"
'
```

### Task 2: Localize the card and protect inline JavaScript

**Files:**
- Modify: `tests/test_kv_cache_offload_card.py`
- Modify: `index.html:776-777`
- Modify: `index.html:925-926`

- [ ] **Step 1: Add the failing translation test and syntax check**

Add these imports to `tests/test_kv_cache_offload_card.py`:

```python
import json
import subprocess
```

Add these constants after `ENGLISH_DESC`:

```python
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
```

Add this code to `setUpClass` after assigning `cls.card`:

```python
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
```

Add these two test methods:

```python
    def test_compute_card_translations_match_approved_copy(self):
        expected = {
            "en": {
                "computeTitle": ENGLISH_TITLE,
                "computeDesc": ENGLISH_DESC,
            },
            "zh": {
                "computeTitle": CHINESE_TITLE,
                "computeDesc": CHINESE_DESC,
            },
        }
        for language, values in expected.items():
            products = self.translations[language]["products"]
            for key, value in values.items():
                self.assertEqual(value, products[key], "%s.products.%s" % (language, key))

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
```

- [ ] **Step 2: Run the five tests and verify translation RED**

Run the focused test command from Task 1.

Expected: the three card tests and JavaScript syntax test pass; `test_compute_card_translations_match_approved_copy` fails because the dictionaries still contain the old compute-platform values.

- [ ] **Step 3: Update the existing English and Chinese dictionary values**

Replace only the English `products.computeTitle` and `products.computeDesc` values with:

```javascript
                        computeTitle: 'KV-Cache Offload to CXL Memory',
                        computeDesc: 'Keep active KV blocks in GPU HBM and move colder blocks to scalable CXL memory. The RISC-V RPU directs placement, eviction, and prefetch while descriptor-driven DMA moves data between tiers.',
```

Replace only the Chinese values with:

```javascript
                        computeTitle: 'KV Cache 卸载至 CXL 内存',
                        computeDesc: '将活跃 KV block 保留在 GPU HBM 中，把较冷的 block 移入可扩展的 CXL memory。RISC-V RPU 负责放置、淘汰和预取决策，描述符驱动 DMA 在内存层级间移动数据。',
```

Do not change `applyLanguage()`, any other product strings, or the technical badges.

- [ ] **Step 4: Run the complete five-test suite and verify GREEN**

Run the focused command again.

Expected: `Ran 5 tests` and `OK`.

- [ ] **Step 5: Review and commit the localization increment**

Run `git diff --check` and inspect the diff, then commit:

```bash
docker exec nifty_poitras sh -lc '
  cd /root/.config/superpowers/worktrees/zettai/kv-cache-cxl-offload-card &&
  git add index.html tests/test_kv_cache_offload_card.py &&
  git commit -m "feat: localize CXL KV-cache offload card"
'
```

### Task 3: Verify scope and integration safety

**Files:**
- Verify: `index.html`
- Verify: `tests/test_kv_cache_offload_card.py`

- [ ] **Step 1: Run the complete automated checks without bytecode artifacts**

```bash
docker exec nifty_poitras sh -lc '
  cd /root/.config/superpowers/worktrees/zettai/kv-cache-cxl-offload-card &&
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
    -s tests -p "test_kv_cache_offload_card.py" -v &&
  git diff --check &&
  git status --short --branch
'
```

Expected: five passing tests, no whitespace errors, and a clean feature worktree.

- [ ] **Step 2: Confirm the implementation diff contains only intended paths**

```bash
docker exec nifty_poitras sh -lc '
  cd /root/.config/superpowers/worktrees/zettai/kv-cache-cxl-offload-card &&
  git diff --name-only 65e865a..HEAD &&
  git diff --check 65e865a..HEAD &&
  git diff --stat 65e865a..HEAD
'
```

Expected paths: `index.html` and `tests/test_kv_cache_offload_card.py` only.

- [ ] **Step 3: Verify preservation of the adjacent expansion card and discarded-section absence**

```bash
docker exec nifty_poitras sh -lc '
  cd /root/.config/superpowers/worktrees/zettai/kv-cache-cxl-offload-card &&
  grep -n "KV-Cache Offload to CXL Memory\|CXL + LPU Memory and Data-Path Expansion" index.html &&
  ! grep -q "id=\"kv-cache-offload\"" index.html
'
```

Expected: the new card and adjacent expansion card are found; the standalone section is not.

- [ ] **Step 4: Integrate without overwriting live user changes, then verify Nginx**

Before integration, inspect the live checkout with `git status --short` and `git diff -- index.html`. Merge or cherry-pick only if Git can preserve the unrelated live edits. After integration, run:

```bash
docker exec nifty_poitras sh -lc '
  cd /www/wwwroot/victoryang00.cn/zettai &&
  PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
    -s tests -p "test_kv_cache_offload_card.py" -v &&
  curl -kfsS -H "Host: victoryang00.cn" https://127.0.0.1/zettai/ |
  cmp - index.html
'
```

Expected: five passing tests; Nginx serves the live edited file byte-for-byte. The pre-existing TOPS and resource-card edits remain present and uncommitted unless the user separately commits them.

- [ ] **Step 5: Smoke-check both languages at desktop and mobile widths**

Open `https://victoryang00.cn/zettai/` at `1440×900` and `390×844`. Switch languages with the existing toggle and confirm:

- The first building-block card shows the approved English/Chinese copy.
- The three badges and icon remain legible without overflow.
- The adjacent CXL/LPU card is unchanged.
- No standalone KV-cache section appears later on the page.

Do not push. Local `master` has no upstream, and the deployment workflow triggers only from `main`.
