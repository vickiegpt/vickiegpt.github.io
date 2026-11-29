import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  MVVM_CMDLINE,
  UNKERNEL_VERSION,
  UnkernelMvvmRuntime,
  buildInitrd,
  createCpioArchive,
  launchMvvmUnkernel,
  validateMvvmManifest,
} from '../src/mvvm-runtime.js';

const decoder = new TextDecoder();

async function hash(bytes) {
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  return [...digest].map((byte) => byte.toString(16).padStart(2, '0')).join('');
}

function parseCpio(bytes, offset = 0) {
  const entries = [];
  while (true) {
    assert.equal(offset % 4, 0, 'cpio headers are 4-byte aligned');
    const header = decoder.decode(bytes.subarray(offset, offset + 110));
    assert.equal(header.slice(0, 6), '070701');
    const field = (index) => Number.parseInt(header.slice(6 + index * 8, 14 + index * 8), 16);
    const nameSize = field(11);
    const dataSize = field(6);
    const name = decoder.decode(bytes.subarray(offset + 110, offset + 110 + nameSize - 1));
    const dataStart = (offset + 110 + nameSize + 3) & ~3;
    const data = bytes.subarray(dataStart, dataStart + dataSize);
    offset = (dataStart + dataSize + 3) & ~3;
    if (name === 'TRAILER!!!') return { entries, end: offset };
    entries.push({ name, mode: field(1), data: decoder.decode(data) });
  }
}

async function fixture() {
  const overlay = new Uint8Array([0x1f, 0x8b, 8, 0, 1, 2, 3]);
  const sha256 = await hash(overlay);
  return {
    overlay,
    manifest: {
      schema: 1,
      runtime: 'mvvm-unkernel',
      overlay: `/mvvm-unkernel/overlay-${sha256}.cpio.gz`,
      size: overlay.byteLength,
      sha256,
      unkernelVersion: UNKERNEL_VERSION,
      memoryMiB: 3072,
      mvvmCommit: 'abc1234',
      nodeVersion: 'v25.0.0-pre',
      claudeVersion: '2.0.0',
    },
  };
}

function fakeVm() {
  const vm = {
    output: null,
    written: [],
    resized: [],
    stopped: 0,
    onOutput(listener) {
      vm.output = listener;
      return () => { vm.output = null; };
    },
    write(data) { vm.written.push(data); },
    resize(cols, rows) { vm.resized.push([cols, rows]); },
    stop() {
      vm.stopped += 1;
      vm.finish({ code: 0, reason: 'stopped' });
    },
  };
  vm.exited = new Promise((resolve) => { vm.finish = resolve; });
  return vm;
}

describe('unkernel + MVVM runtime', () => {
  it('accepts only a content-addressed overlay for the pinned unkernel build', async () => {
    const { manifest } = await fixture();
    assert.deepEqual(validateMvvmManifest(manifest), manifest);
    for (const change of [
      { overlay: '/mvvm-unkernel/overlay.cpio.gz' },
      { overlay: `https://attacker.example/overlay-${manifest.sha256}.cpio.gz` },
      { sha256: '0'.repeat(64) },
      { unkernelVersion: '0.1.0' },
      { memoryMiB: 8192 },
    ]) {
      assert.throws(() => validateMvvmManifest({ ...manifest, ...change }), /MVVM runtime manifest/);
    }
  });

  it('writes newc archives the kernel can unpack after a 4-byte aligned overlay', () => {
    const archive = createCpioArchive([
      { name: 'etc', mode: 0o040755 },
      { name: 'etc/a', mode: 0o100644, data: new TextEncoder().encode('hello') },
    ]);
    const { entries, end } = parseCpio(archive);
    assert.equal(end, archive.byteLength);
    assert.deepEqual(entries.map(({ name, mode, data }) => [name, mode, data]), [
      ['etc', 0o040755, ''],
      ['etc/a', 0o100644, 'hello'],
    ]);

    const base = new Uint8Array([1, 2, 3, 4, 5]);
    const overlay = new Uint8Array([6, 7, 8, 9, 10, 11]);
    const initrd = buildInitrd(base, overlay, 'v2.cap.sig');
    assert.deepEqual(initrd.subarray(0, 5), base);
    assert.deepEqual(initrd.subarray(8, 14), overlay);
    const session = parseCpio(initrd, 16).entries.at(-1);
    assert.equal(session.name, 'etc/mvvm/session.env');
    assert.equal(session.mode, 0o100600);
    assert.match(session.data, /^ANTHROPIC_AUTH_TOKEN=v2\.cap\.sig$/m);
    assert.match(session.data, /^ANTHROPIC_BASE_URL=https:\/\/asplos\.dev\/api\/anthropic$/m);
    assert.throws(() => buildInitrd(base, overlay, 'v2.cap\nEVIL=1'), /session environment/);
  });

  it('boots the verified overlay in a worker kernel with credentials outside the command line', async () => {
    const { overlay, manifest } = await fixture();
    const kernelModule = { kernel: true };
    let bootOptions;
    const phases = [];
    const fetched = [];
    const result = await launchMvvmUnkernel({
      capability: 'v2.cap.sig',
      wispUrl: 'wss://wisp.mercurywork.shop/',
      manifestUrl: 'https://asplos.dev/mvvm-unkernel/manifest.json',
      isolated: true,
      columns: 100,
      rows: 30,
      onPhase: (phase) => phases.push(phase),
    }, {
      fetchImpl: async (url) => {
        fetched.push(String(url));
        return String(url).endsWith('manifest.json')
          ? Response.json(manifest)
          : new Response(overlay);
      },
      sdkLoader: async () => ({
        bundledKernelUrl: new URL('https://asplos.dev/claude/assets/unkernel/unkernel.wasm'),
        bundledBoot(module) {
          assert.equal(module, kernelModule);
          return { initrd: new Uint8Array([0x1f, 0x8b, 8]) };
        },
        async createKernel(options) {
          bootOptions = options;
          return fakeVm();
        },
      }),
      compileKernel: async (url) => {
        assert.equal(url.pathname, '/claude/assets/unkernel/unkernel.wasm');
        return kernelModule;
      },
    });

    assert.deepEqual(fetched, [
      'https://asplos.dev/mvvm-unkernel/manifest.json',
      `https://asplos.dev${manifest.overlay}`,
    ]);
    assert.deepEqual(phases, ['compiling', 'booting']);
    assert.deepEqual(result.manifest, manifest);
    assert.equal(bootOptions.worker, true);
    assert.equal(bootOptions.kernel, kernelModule);
    assert.equal(bootOptions.cmdline, MVVM_CMDLINE);
    assert.doesNotMatch(bootOptions.cmdline, /cap/);
    assert.equal(bootOptions.memoryMiB, 3072);
    assert.deepEqual(bootOptions.net, {
      kind: 'net',
      backend: { kind: 'wisp', servers: 'wss://wisp.mercurywork.shop/' },
    });
    assert.deepEqual(bootOptions.consoleSize, { cols: 100, rows: 30 });
    assert.deepEqual(bootOptions.initrd.subarray(4, 4 + overlay.byteLength), overlay);
    assert.match(decoder.decode(bootOptions.initrd), /ANTHROPIC_AUTH_TOKEN=v2\.cap\.sig/);

    await assert.rejects(
      launchMvvmUnkernel({
        capability: 'v2.cap.sig',
        wispUrl: 'wss://wisp.mercurywork.shop/',
        manifestUrl: 'https://asplos.dev/mvvm-unkernel/manifest.json',
        isolated: false,
      }),
      /cross-origin isolated/,
    );
  });

  it('connects the guest console to the terminal and stops the kernel', async () => {
    const vm = fakeVm();
    const exits = [];
    const terminal = {
      cols: 80,
      rows: 24,
      writes: [],
      write(data) { terminal.writes.push(data); },
      onData(listener) {
        terminal.input = listener;
        return { dispose() { terminal.input = null; } };
      },
      onResize(listener) {
        terminal.resizeListener = listener;
        return { dispose() { terminal.resizeListener = null; } };
      },
    };
    const runtime = new UnkernelMvvmRuntime(
      { onExit: (output) => exits.push(output) },
      { launch: async () => ({ vm }) },
    );

    await runtime.start('v2.cap.sig', terminal);
    assert.equal(runtime.state, 'running');
    const shared = new Uint8Array([104, 105]);
    vm.output(shared);
    shared[0] = 0;
    assert.deepEqual(terminal.writes, [new Uint8Array([104, 105])]);
    terminal.input('ls\r');
    assert.deepEqual(vm.written, ['ls\r']);
    terminal.resizeListener({ cols: 120, rows: 40 });
    assert.deepEqual(vm.resized, [[120, 40]]);

    await runtime.stop();
    assert.equal(vm.stopped, 1);
    assert.equal(runtime.state, 'idle');
    assert.equal(terminal.input, null);
    assert.equal(vm.output, null);
    assert.deepEqual(exits, []);
  });
});
