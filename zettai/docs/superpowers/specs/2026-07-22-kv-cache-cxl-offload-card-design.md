# KV-Cache CXL Offload Product Card Design

## Summary

Replace the existing **RISCV + XPU Compute Platform** card in the homepage's **Platform Building Blocks** grid with a focused **KV-Cache Offload to CXL Memory** card. The revised card will explain how active KV blocks remain in GPU HBM while colder blocks move to CXL memory under RISC-V RPU policy and descriptor-driven DMA.

This replaces one product-card narrative. It does not add a new homepage section or implement a KV-cache runtime.

## Goals

- Make KV-cache offload to CXL the primary message of the first Platform Building Blocks card.
- Explain the HBM hot tier, CXL capacity tier, RPU policy, and DMA data movement concisely.
- Replace the existing generic compute-platform icon and badges with offload-specific visuals and labels.
- Keep English and Chinese modes complete and equivalent.
- Preserve the existing card layout, visual system, CTA, and adjacent CXL/LPU expansion card.

## Non-Goals

- Adding the previously proposed standalone KV-cache architecture section.
- Changing or removing the adjacent **CXL + LPU Memory and Data-Path Expansion** card.
- Implementing allocation, eviction, prefetch, DMA, CXL access, attention kernels, or model-serving behavior.
- Publishing unmeasured latency, throughput, bandwidth, capacity-saving, or cost claims.
- Redesigning the broader Product Overview or Agentic Workload Architecture sections.

## Placement and Scope

Modify only the first card inside the two-column **Platform Building Blocks** grid in `index.html`. The card remains in its current position beside the CXL/LPU expansion card.

The following existing card elements change:

1. Decorative SVG icon.
2. English fallback title and description.
3. Three technical badges.
4. English and Chinese values for `products.computeTitle` and `products.computeDesc`.

The card's container classes, `#resources` link, icon/button structure, and `products.docsCta` label remain unchanged.

## Content

### English

**Title:** KV-Cache Offload to CXL Memory

**Description:** Keep active KV blocks in GPU HBM and move colder blocks to scalable CXL memory. The RISC-V RPU directs placement, eviction, and prefetch while descriptor-driven DMA moves data between tiers.

**Badges:**

- GPU HBM
- RPU + DMA
- CXL Memory

### Chinese

**Title:** KV Cache 卸载至 CXL 内存

**Description:** 将活跃 KV block 保留在 GPU HBM 中，把较冷的 block 移入可扩展的 CXL memory。RISC-V RPU 负责放置、淘汰和预取决策，描述符驱动 DMA 在内存层级间移动数据。

The badges remain as technical acronyms in both language modes.

## Icon Design

Replace the current cloud-like compute icon with a compact, decorative inline SVG that communicates the tiering flow within the existing `80 × 80` footprint:

- A purple left block represents GPU HBM.
- An amber center node represents RPU + DMA coordination.
- An emerald right block represents CXL memory.
- Two directional paths show offload and prefetch between the tiers.
- Use only native SVG shapes and section-prefixed IDs if markers or definitions are needed.

The icon is marked `aria-hidden="true"` because the adjacent card title and description convey its meaning. It contains no tiny text labels, animation, external images, or interactive behavior.

## Internationalization

Reuse the existing `products.computeTitle` and `products.computeDesc` keys rather than introducing another namespace. Update both English and Chinese dictionary values, and keep the visible English fallback HTML identical to the English dictionary values.

No change to `applyLanguage()` is required.

## Accessibility and Responsive Behavior

- Preserve the semantic `<h3>` and paragraph structure.
- Mark the decorative icon as hidden from assistive technology.
- Keep the current responsive two-column grid, which already stacks on small screens.
- Avoid adding icon text that would become unreadable at the existing `80 × 80` size.
- Preserve current contrast and focus behavior for the CTA.

## Error Handling and Compatibility

The change is static and introduces no network request, user input, or asynchronous state. It remains compatible with the repository's GitHub Pages/Jekyll deployment, CDN-hosted Tailwind setup, and existing language-switching code.

## Verification

Add a focused Python 3.6-compatible standard-library test that verifies:

1. The first Platform Building Blocks card contains the new title, description, badges, and decorative offload SVG.
2. The old **RISCV + XPU Compute Platform** fallback is absent.
3. English and Chinese `products.computeTitle` and `products.computeDesc` values match the approved copy.
4. The adjacent CXL/LPU expansion card remains present and unchanged by the feature commit.
5. No standalone `#kv-cache-offload` section is added.
6. Inline JavaScript remains syntactically valid.
7. No unsupported measured-performance claim appears in the revised card.

Verification also includes `git diff --check`, a served-file comparison through the existing Nginx site, and a desktop/mobile smoke check in both languages.

## Acceptance Criteria

- The first Platform Building Blocks card is titled **KV-Cache Offload to CXL Memory** in English and **KV Cache 卸载至 CXL 内存** in Chinese.
- The card clearly describes HBM-to-CXL KV-cache tiering, RPU policy, and DMA movement.
- Its badges read **GPU HBM**, **RPU + DMA**, and **CXL Memory**.
- The new icon visually represents bidirectional movement between HBM and CXL without relying on tiny text.
- The existing CTA and adjacent CXL/LPU expansion card remain intact.
- The previously proposed standalone offload section is absent.
- English and Chinese switching remains complete and valid.
- No runtime implementation or unsupported measured claim is implied.
