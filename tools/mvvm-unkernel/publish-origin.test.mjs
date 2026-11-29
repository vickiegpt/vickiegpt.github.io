import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { chmod, mkdtemp, mkdir, readdir, readFile, utimes, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const root = resolve(fileURLToPath(new URL("../../", import.meta.url)));
const publisher = join(root, "tools/mvvm-unkernel/publish-origin.sh");
const PUBLIC_BASE = "https://asplos.test/mvvm-unkernel";
const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");

async function fixture(dirName = "doc root;not-a-command") {
  const temp = await mkdtemp(join(tmpdir(), "mvvm-origin-"));
  const docroot = join(temp, dirName);
  await mkdir(docroot);
  const overlay = join(temp, "overlay.cpio.gz");
  const bytes = gzipSync(Buffer.from("070701 overlay fixture"));
  await writeFile(overlay, bytes);
  for (const [name, age] of [["a", 300], ["b", 200]]) {
    const old = join(docroot, `overlay-${name.repeat(64)}.cpio.gz`);
    await writeFile(old, name);
    const when = Date.now() / 1000 - age;
    await utimes(old, when, when);
  }
  await writeFile(join(docroot, "probe.json"), "{}");
  const curl = join(temp, "curl");
  await writeFile(curl, `#!/usr/bin/env bash
set -euo pipefail
url="\${@: -1}"
cat -- "$FAKE_DOCROOT/\${url#"$FAKE_PUBLIC_BASE/"}"
if [[ "\${FAKE_CORRUPT:-0}" == 1 ]]; then printf x; fi
`);
  await chmod(curl, 0o755);
  return { temp, docroot, overlay, bytes, curl };
}

function run(item, { corrupt = false, env = {} } = {}) {
  return spawnSync("bash", [publisher, item.overlay], {
    cwd: root,
    encoding: "utf8",
    env: {
      ...process.env,
      ORIGIN_EXEC: "env",
      ORIGIN_DIR: item.docroot,
      PUBLIC_BASE,
      CURL_BIN: item.curl,
      FAKE_DOCROOT: item.docroot,
      FAKE_PUBLIC_BASE: PUBLIC_BASE,
      FAKE_CORRUPT: corrupt ? "1" : "0",
      MVVM_COMMIT: "0123abc",
      NODE_VERSION: "v25.0.0-pre",
      CLAUDE_VERSION: "2.0.0",
      ...env,
    },
  });
}

describe("MVVM origin publisher", () => {
  it("uploads by content hash, then points the manifest at it and prunes", async () => {
    const item = await fixture();
    const result = run(item);
    assert.equal(result.status, 0, result.stderr);
    const sha = sha256(item.bytes);
    const manifest = JSON.parse(await readFile(join(item.docroot, "manifest.json"), "utf8"));
    assert.equal(manifest.overlay, `/mvvm-unkernel/overlay-${sha}.cpio.gz`);
    assert.equal(manifest.sha256, sha);
    assert.equal(manifest.size, item.bytes.length);
    assert.equal(manifest.memoryMiB, 3072);
    assert.deepEqual(await readFile(join(item.docroot, `overlay-${sha}.cpio.gz`)), item.bytes);
    assert.deepEqual((await readdir(item.docroot)).sort(), [
      "manifest.json",
      `overlay-${"b".repeat(64)}.cpio.gz`,
      `overlay-${sha}.cpio.gz`,
    ].sort());
  });

  it("leaves the manifest alone when the public copy does not verify", async () => {
    const item = await fixture();
    const result = run(item, { corrupt: true });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /manifest left unchanged/);
    assert.ok(!(await readdir(item.docroot)).includes("manifest.json"));
  });

  it("quotes every word for the remote shell when publishing over ssh", async () => {
    const item = await fixture("doc root;it's $HOME");
    const bin = join(item.temp, "bin");
    const sshLog = join(item.temp, "ssh.log");
    await mkdir(bin);
    await writeFile(join(bin, "ssh"), `#!/usr/bin/env bash
[[ "\${@: -2:1}" == origin.test ]] || { echo "bad ssh: $*" >&2; exit 1; }
echo "\${@: -1}" >> "$FAKE_SSH_LOG"
exec sh -c "\${@: -1}"
`);
    await writeFile(join(bin, "docker"), `#!/usr/bin/env bash
[[ "$1 $2 $3" == "exec -i origin-box" ]] || { echo "bad docker: $*" >&2; exit 1; }
shift 3
exec "$@"
`);
    await chmod(join(bin, "ssh"), 0o755);
    await chmod(join(bin, "docker"), 0o755);
    const result = run(item, {
      env: {
        ORIGIN_EXEC: "",
        ORIGIN_SSH: "origin.test",
        ORIGIN_CONTAINER: "origin-box",
        FAKE_SSH_LOG: sshLog,
        PATH: `${bin}:${process.env.PATH}`,
      },
    });
    assert.equal(result.status, 0, result.stderr);
    assert.match(await readFile(sshLog, "utf8"), /docker/);
    const sha = sha256(item.bytes);
    assert.deepEqual(await readFile(join(item.docroot, `overlay-${sha}.cpio.gz`)), item.bytes);
    const manifest = JSON.parse(await readFile(join(item.docroot, "manifest.json"), "utf8"));
    assert.equal(manifest.sha256, sha);
    assert.ok(!(await readdir(item.docroot)).includes("probe.json"));
  });

  it("uploads nothing when the manifest would not pass the browser contract", async () => {
    const item = await fixture();
    const before = (await readdir(item.docroot)).sort();
    const result = run(item, { env: { MVVM_COMMIT: "", MEMORY_MIB: "8192" } });
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /Invalid MVVM runtime manifest/);
    assert.deepEqual((await readdir(item.docroot)).sort(), before);
  });
});
