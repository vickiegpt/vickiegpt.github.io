# Pooling and Oversubscription Homepage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reposition the zettai.us homepage around a CXL-native rack-scale resource fabric with the campaign line “Pool Everything. Oversubscribe Everything.” while preserving the current product details, bilingual behavior, and user-owned homepage edits.

**Architecture:** Keep the site as one static Tailwind HTML document with inline SVG and the existing English/Chinese translation dictionary. Rewrite the metadata and hero, then add one self-contained `#pooling` section before Product Overview. The section explains pooling, hot/warm/cold/capacity tiering, policy-controlled oversubscription, and control-plane guardrails without publishing unverified performance or cost claims from the source materials.

**Tech Stack:** Static HTML, Tailwind CDN, inline SVG, vanilla JavaScript, Python 3 `unittest`, Node.js syntax checks, Git worktrees, Express static serving

---

## Source and claims contract

- Use the narrative sequence from `Zettai_Stack_LITE.pptx` slides 11–14: rack-level allocation, tier memory, pool compute, then oversubscribe virtual capacity.
- Use the architecture boundaries from `cxl_b200_whitepaper(3).pdf` printed pages 2–6: NVLink/NVSwitch remains inside the GPU domain; CXL regions are workload-scoped; FPGA/RPU DMA moves data; Fabric Manager handles allocation, routing, QoS, telemetry, and failure isolation.
- Use the information hierarchy from `https://expected-it.com/`: symptom, paradigm shift, solution, mechanism, benefits. Do not copy its product names, prose, or quantitative claims.
- Do not claim a deployed 4,096-node system, direct remote CXL as local B200 HBM, IB-equivalent collectives, global flat coherence, measured utilization gains, or measured cost/latency improvements.
- Treat “Oversubscribe Everything” as new campaign copy. Define it as policy-controlled sharing of non-coincident peaks, not free physical capacity.

## File structure

- Create `tests/test_pooling_oversubscribe_homepage.py`: validates the campaign copy, resource/tier model, bilingual translations, safety guardrails, and unverified-claim exclusions.
- Modify `index.html`: updates metadata and hero, adds the new pooling/oversubscription section, adds English/Chinese translations, and changes the first navigation link to the new section.
- Preserve `tests/test_kv_cache_offload_card.py` and the existing KV-cache card unchanged.
- Preserve the live uncommitted `75 TOPS` SVG text and removed CXL/LPU resource card during integration.

### Task 1: Add the focused failing homepage contract

**Files:**
- Create: `tests/test_pooling_oversubscribe_homepage.py`
- Read: `tests/test_kv_cache_offload_card.py`
- Read: `index.html`

- [ ] **Step 1: Add a standard-library regression test**

Create a test that:

```python
CAMPAIGN = "Pool Everything. Oversubscribe Everything."
RESOURCE_POOLS = {"memory", "accelerators", "storage", "data-path"}
TIERS = {"hot", "warm", "cold", "capacity"}
CONTROLS = {"fabric-manager", "rpu-dma", "qos-telemetry"}

def test_campaign_is_the_homepage_message(self):
    self.assertIn("zett.ai - Pool Everything. Oversubscribe Everything.", self.html)
    self.assertEqual(CAMPAIGN, text_for_i18n(self.html, "hero.title"))

def test_pooling_section_models_resources_tiers_and_controls(self):
    self.assertIn('id="pooling"', self.pooling_section)
    self.assertEqual(RESOURCE_POOLS, marker_values(self.pooling_section, "data-resource-pool"))
    self.assertEqual(TIERS, marker_values(self.pooling_section, "data-memory-tier"))
    self.assertEqual(CONTROLS, marker_values(self.pooling_section, "data-fabric-control"))

def test_oversubscription_has_explicit_guardrails(self):
    self.assertIn("policy, not a promise of free capacity", self.pooling_section)
    for term in ("quota", "admission control", "QoS", "telemetry", "failure isolation"):
        self.assertIn(term, normalized_text(self.pooling_section))

def test_unverified_marketing_numbers_are_absent(self):
    for claim in ("9×", "9x", "50%", "5×", "5x", "75%+", "8 virtual LPUs"):
        self.assertNotIn(claim, self.pooling_section)
```

The test must also evaluate the inline translation dictionary with Node’s `vm` module and verify exact English and Chinese values for the campaign, the section title, the oversubscription title, and the guardrail text.

- [ ] **Step 2: Run the focused test and verify RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s tests -p "test_pooling_oversubscribe_homepage.py" -v
```

Expected: the suite fails because the campaign copy, `#pooling` section, resource markers, and translation keys do not exist. Test syntax and translation parsing must succeed.

### Task 2: Reposition metadata, navigation, and hero

**Files:**
- Modify: `index.html:5-12`
- Modify: `index.html:85-115`
- Modify: `index.html:122-208`
- Modify: `index.html` English and Chinese `hero` translation objects
- Test: `tests/test_pooling_oversubscribe_homepage.py`

- [ ] **Step 1: Update the document metadata**

Use:

```html
<title>zett.ai - Pool Everything. Oversubscribe Everything.</title>
<meta name="description" content="zett.ai turns GPU HBM, host DRAM, CXL memory, accelerators, storage, and data paths into a policy-managed rack-scale resource fabric for agentic AI.">
<meta property="og:title" content="zett.ai | Pool Everything. Oversubscribe Everything.">
<meta property="og:description" content="A CXL-native resource fabric for pooling memory, accelerators, storage, and data paths—with policy-controlled oversubscription.">
```

- [ ] **Step 2: Point the first desktop and mobile navigation item to `#pooling`**

Use `data-i18n="nav.fabric"` with English `Pooling` and Chinese `资源池化`. Do not remove the leasing, forum, Agent API, portal, shop, language, or contact controls.

- [ ] **Step 3: Replace the hero copy**

Use the exact English source copy:

```text
Badge: CXL-NATIVE RESOURCE FABRIC
Title: Pool Everything. Oversubscribe Everything.
Subtitle: Make the rack—not the node—the unit of allocation for AI infrastructure.
Description: Pool GPU HBM, host DRAM, CXL memory, accelerators, NVMe, and data paths. Keep hot work close to compute, move colder state through policy-managed tiers, and share non-coincident peaks without giving up quotas, QoS, telemetry, or failure isolation.
Stats: Pool memory | Pool accelerators | Oversubscribe with policy
```

Use the exact Chinese copy:

```text
Badge: CXL 原生资源 Fabric
Title: 池化一切，超配一切。
Subtitle: 让机架而不是单个节点，成为 AI 基础设施的资源分配单元。
Description: 将 GPU HBM、主机 DRAM、CXL 内存、加速器、NVMe 与数据路径纳入共享资源池。热负载贴近计算，冷状态按策略跨层迁移，在保留配额、QoS、遥测与故障隔离的前提下共享非同时峰值。
Stats: 内存池化 | 加速器池化 | 策略化超配
```

Update both visible fallback content and the translation dictionary. Change the inquiry CTA to `Rack-scale CXL fabric` / `机架级 CXL Fabric` and use the email subject `CXL Pooling and Oversubscription Inquiry`.

- [ ] **Step 4: Run the focused test**

Run the Task 1 command. Expected: campaign assertions pass; pooling-section assertions remain red.

### Task 3: Add the pooling and oversubscription section

**Files:**
- Modify: `index.html` immediately before `<!-- Products Section -->`
- Modify: `index.html` English and Chinese translation dictionaries
- Test: `tests/test_pooling_oversubscribe_homepage.py`

- [ ] **Step 1: Add the section shell and core explanation**

Insert `<!-- Pooling & Oversubscription -->` and `<section id="pooling">` with:

```text
Eyebrow: FROM FRAGMENTED HOSTS TO A SHARED RACK
Title: The rack, not the node, is the unit of allocation.
Description: Isolated servers strand memory and accelerators behind host boundaries. Zettai groups capacity into workload-scoped CXL regions, then lets the runtime place, migrate, reclaim, and reassign resources across the rack.
Pool card: Pool Everything.
Pool body: Memory, accelerators, storage, and data paths become independently assignable pools instead of fixed host inventory.
Oversubscribe card: Oversubscribe Everything.
Oversubscribe body: Expose a larger logical resource envelope than the physical hot tier by sharing non-coincident peaks and backing colder work with lower-cost tiers.
Guardrail title: Policy, not a promise of free capacity.
Guardrail body: Fabric Manager admission control enforces tenant quotas, QoS, telemetry, ownership, and failure isolation before capacity is committed.
```

Translate every string into natural Chinese under a new `pooling` dictionary object.

- [ ] **Step 2: Add four resource-pool cards**

Create cards marked exactly as:

```html
<article data-resource-pool="memory">...</article>
<article data-resource-pool="accelerators">...</article>
<article data-resource-pool="storage">...</article>
<article data-resource-pool="data-path">...</article>
```

Their content must cover HBM/DRAM/CXL/NVMe memory tiers, GPU/LPU/XPU reassignment, SSD-backed KV/checkpoint/artifact capacity, and CXL switch plus scoped-window data movement. Avoid deployment or benchmark claims.

- [ ] **Step 3: Add the hot/warm/cold/capacity flow and control plane**

Use four responsive HTML tier cards marked `data-memory-tier="hot|warm|cold|capacity"`:

```text
HOT — GPU HBM — active KV blocks and latency-critical tensors
WARM — Host DRAM — recent context, runtime state, and metadata
COLD — CXL Memory — pooled KV cache, embeddings, and agent memory
CAPACITY — NVMe — checkpoints, artifacts, datasets, and cold pages
```

Add three control chips marked `data-fabric-control="fabric-manager|rpu-dma|qos-telemetry"` for allocation/leases, migration/prefetch, and isolation/observability. Explicitly state that NVLink/NVSwitch remains inside the GPU domain and that CXL resources use workload-scoped regions rather than one globally coherent domain.

- [ ] **Step 4: Run all tests and verify GREEN**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "test_*.py" -v
git diff --check
```

Expected: all old and new tests pass; no whitespace errors.

### Task 4: Review, commit, and integrate without losing live edits

**Files:**
- Modify on feature branch: `index.html`
- Create on feature branch: `tests/test_pooling_oversubscribe_homepage.py`
- Create on feature branch: `docs/superpowers/plans/2026-08-02-pooling-oversubscribe-homepage.md`
- Preserve on live `master`: current unstaged `index.html`

- [ ] **Step 1: Review the feature scope and commit**

Run:

```bash
git diff --check
git diff --stat
git diff -- index.html tests/test_pooling_oversubscribe_homepage.py
git add index.html tests/test_pooling_oversubscribe_homepage.py \
  docs/superpowers/plans/2026-08-02-pooling-oversubscribe-homepage.md
git commit -m "feat: position homepage around pooled CXL fabric"
```

Expected: only the plan, focused test, and homepage are committed.

- [ ] **Step 2: Integrate into dirty live `master`**

In `/www/wwwroot/victoryang00.cn/zettai`:

```bash
git stash push -m "preserve-live-zettai-homepage-before-pooling" -- index.html
git cherry-pick feat/pooling-oversubscribe-homepage
git stash pop stash@{0}
```

Expected: the feature commit applies and the prior live edits return. If the pop conflicts, preserve both the new pooling content and the live `75 TOPS` plus resource-card removal; do not alter other files or existing worktrees.

- [ ] **Step 3: Verify the live source and server**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p "test_*.py" -v
git show --check --format= HEAD
test -z "$(git diff --cached --name-only)"
curl -fsS http://127.0.0.1:3000/zettai/ | cmp - index.html
curl -fsS https://zettai.us/ | grep -F "Pool Everything. Oversubscribe Everything."
```

Also verify `75 TOPS` remains in the live SVG, the removed CXL/LPU resource card remains absent from the live markup, all prior worktrees still exist, and no remote push occurred.

