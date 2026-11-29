import { claudeEnvironment, fetchVerifiedBytes } from './runtime.js';

// Boots Linux (unkernel, compiled to WebAssembly) with MVVM's mvvm_wasix as
// PID 1. The overlay initramfs carries the static aarch64 runner, Node.js
// (WASIX32, AOT-compiled by MVVM's wamrc) and Claude Code; the per-session
// credentials go in a small cpio appended here, never on the command line.

export const UNKERNEL_VERSION = '0.2.0-261128-df6d726';
const SDK_URL = `/claude/assets/unkernel/web.js?rev=${UNKERNEL_VERSION}`;
const MANIFEST_PATH = '/mvvm-unkernel/manifest.json';
const OVERLAY_PATTERN = /^\/mvvm-unkernel\/overlay-([0-9a-f]{64})\.cpio\.gz$/;
const WISP_URL = 'wss://wisp.mercurywork.shop/';
const MAX_OVERLAY_BYTES = 1024 * 1024 * 1024;
const MIN_MEMORY_MIB = 1024;
const MAX_MEMORY_MIB = 3584;
const SHA256 = /^[0-9a-f]{64}$/;
const SESSION_ENV_PATH = 'etc/mvvm/session.env';
export const MVVM_CMDLINE = 'console=hvc0 rdinit=/sbin/mvvm quiet';

const encoder = new TextEncoder();

function manifestError(message) {
  return new Error(`Invalid MVVM runtime manifest: ${message}`);
}

function nonEmptyString(value) {
  return typeof value === 'string' && value.length > 0 && value.length <= 256;
}

export function validateMvvmManifest(manifest) {
  if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) {
    throw manifestError('expected an object');
  }
  const overlay = OVERLAY_PATTERN.exec(manifest.overlay ?? '');
  if (
    manifest.schema !== 1
    || manifest.runtime !== 'mvvm-unkernel'
    || !SHA256.test(manifest.sha256)
    || overlay?.[1] !== manifest.sha256
    || !Number.isSafeInteger(manifest.size)
    || manifest.size < 1
    || manifest.size > MAX_OVERLAY_BYTES
    || manifest.unkernelVersion !== UNKERNEL_VERSION
    || !Number.isSafeInteger(manifest.memoryMiB)
    || manifest.memoryMiB < MIN_MEMORY_MIB
    || manifest.memoryMiB > MAX_MEMORY_MIB
    || !nonEmptyString(manifest.mvvmCommit)
    || !nonEmptyString(manifest.nodeVersion)
    || !nonEmptyString(manifest.claudeVersion)
  ) {
    throw manifestError('contract mismatch');
  }
  return manifest;
}

function validateManifestUrl(url) {
  const parsed = new URL(url);
  if (
    parsed.protocol !== 'https:'
    || parsed.hostname !== 'asplos.dev'
    || parsed.port !== ''
    || parsed.pathname !== MANIFEST_PATH
    || parsed.search !== ''
    || parsed.hash !== ''
  ) {
    throw manifestError('unexpected manifest URL');
  }
  return parsed;
}

function hex8(value) {
  return value.toString(16).padStart(8, '0');
}

function concatAligned(parts) {
  const align = (length) => (length + 3) & ~3;
  const total = parts.reduce((sum, part) => sum + align(part.byteLength), 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += align(part.byteLength);
  }
  return out;
}

// A newc ("070701") cpio archive, the format the kernel unpacks into the
// initramfs. Entries: { name, mode, data? } with names relative to /.
export function createCpioArchive(entries) {
  const parts = [];
  let ino = 1;
  for (const entry of [...entries, { name: 'TRAILER!!!', mode: 0, trailer: true }]) {
    const name = encoder.encode(`${entry.name}\0`);
    const data = entry.data ?? new Uint8Array(0);
    const directory = (entry.mode & 0o170000) === 0o040000;
    const header = encoder.encode(`070701${[
      entry.trailer ? 0 : ino++,
      entry.mode,
      0, 0,
      directory ? 2 : 1,
      0,
      data.byteLength,
      0, 0, 0, 0,
      name.byteLength,
      0,
    ].map(hex8).join('')}`);
    parts.push(concatAligned([new Uint8Array([...header, ...name])]), data);
  }
  return concatAligned(parts);
}

export function sessionEnvironmentFile(capability) {
  const lines = Object.entries(claudeEnvironment(capability)).map(([key, value]) => {
    if (!/^[A-Z_][A-Z0-9_]*$/.test(key) || /[\0\r\n]/.test(value)) {
      throw new Error('Invalid session environment');
    }
    return `${key}=${value}\n`;
  });
  return encoder.encode(lines.join(''));
}

// The bundled base initramfs, the MVVM overlay and the session archive,
// each starting on a 4-byte boundary as the kernel's unpacker requires.
export function buildInitrd(base, overlay, capability) {
  const session = createCpioArchive([
    { name: 'etc', mode: 0o040755 },
    { name: 'etc/mvvm', mode: 0o040755 },
    { name: SESSION_ENV_PATH, mode: 0o100600, data: sessionEnvironmentFile(capability) },
  ]);
  return concatAligned([base, overlay, session]);
}

export async function launchMvvmUnkernel(options, adapters = {}) {
  const {
    capability,
    wispUrl,
    manifestUrl,
    columns = 80,
    rows = 24,
  } = options;
  const isolated = options.isolated ?? globalThis.crossOriginIsolated;
  if (isolated !== true) {
    throw new Error('This runtime requires a cross-origin isolated page');
  }
  if (wispUrl !== WISP_URL) throw new Error('Invalid WISP endpoint');
  const parsedManifestUrl = validateManifestUrl(manifestUrl);
  if (typeof capability !== 'string' || capability.length < 1 || capability.length > 4096) {
    throw new Error('Invalid relay capability');
  }

  const fetchImpl = adapters.fetchImpl ?? options.fetchImpl ?? fetch;
  const manifestResponse = await fetchImpl(parsedManifestUrl.href, {
    cache: 'no-store',
    credentials: 'same-origin',
  });
  if (!manifestResponse.ok) throw new Error('MVVM runtime manifest unavailable');
  const manifest = validateMvvmManifest(await manifestResponse.json());
  const overlayUrl = new URL(manifest.overlay, parsedManifestUrl);
  const overlay = await fetchVerifiedBytes(overlayUrl.href, manifest, {
    fetchImpl,
    onProgress: options.onProgress,
  });

  options.onPhase?.('compiling');
  const sdkLoader = adapters.sdkLoader ?? (() => import(/* @vite-ignore */ SDK_URL));
  const sdk = await sdkLoader();
  const compileKernel = adapters.compileKernel
    ?? ((url) => WebAssembly.compileStreaming(fetchImpl(url, { credentials: 'omit' })));
  const kernel = await compileKernel(sdk.bundledKernelUrl);
  const base = sdk.bundledBoot(kernel).initrd;
  if (!base) throw new Error('The unkernel build has no bundled initramfs');

  options.onPhase?.('booting');
  const vm = await sdk.createKernel({
    worker: true,
    kernel,
    initrd: buildInitrd(base, overlay, capability),
    cmdline: MVVM_CMDLINE,
    memoryMiB: manifest.memoryMiB,
    memoryFallbackMiB: [3072, 2560, 2048].filter((size) => size < manifest.memoryMiB),
    net: { kind: 'net', backend: { kind: 'wisp', servers: wispUrl } },
    consoleSize: {
      cols: Math.max(20, Math.min(240, Math.trunc(columns))),
      rows: Math.max(5, Math.min(100, Math.trunc(rows))),
    },
  });
  return { manifest, vm };
}

function runtimeAbortError() {
  const error = new Error('Browser runtime startup was cancelled');
  error.name = 'AbortError';
  return error;
}

async function stopVm(vm) {
  if (!vm) return;
  try {
    vm.stop?.({ code: 0, reason: 'stopped by the page' });
  } catch {
    // The kernel may already have exited.
  }
  await vm.exited?.catch(() => {});
}

// Same contract as BrowserNodeRuntime (start/stop/resize), for RuntimeController.
export class UnkernelMvvmRuntime {
  constructor(options = {}, adapters = {}) {
    this.options = options;
    this.adapters = adapters;
    this.launch = adapters.launch ?? launchMvvmUnkernel;
    this.state = 'idle';
    this.generation = 0;
    this.resources = null;
    this.startPromise = null;
    this.disposables = [];
  }

  async start(capability, terminal) {
    if (this.state !== 'idle') {
      throw new Error('A browser Linux runtime is already active');
    }
    if (!terminal || typeof terminal.write !== 'function') {
      throw new TypeError('A writable terminal is required');
    }

    const generation = ++this.generation;
    this.state = 'starting';
    const startPromise = (async () => {
      try {
        const resources = await this.launch(
          { ...this.options, capability, columns: terminal.cols, rows: terminal.rows },
          this.adapters,
        );
        const vm = resources?.vm;
        if (generation !== this.generation) {
          await stopVm(vm);
          throw runtimeAbortError();
        }
        if (!vm) throw new Error('unkernel did not return a kernel');
        this.resources = resources;
        const unsubscribe = vm.onOutput((bytes) => {
          if (generation === this.generation) terminal.write(bytes.slice());
        });
        this.disposables = [
          { dispose: unsubscribe },
          terminal.onData?.((data) => {
            if (generation === this.generation) vm.write(data);
          }),
          terminal.onResize?.(({ cols, rows }) => this.resize(cols, rows)),
        ].filter(Boolean);
        this.state = 'running';

        void vm.exited.then(
          (result) => {
            if (generation !== this.generation) return;
            this.state = 'exited';
            this.options.onExit?.({ exitCode: result?.code, reason: result?.reason });
          },
          (error) => {
            if (generation !== this.generation) return;
            this.state = 'failed';
            this.options.onError?.(error);
          },
        );
        return resources;
      } catch (error) {
        if (generation === this.generation) this.state = 'idle';
        throw error;
      }
    })();

    this.startPromise = startPromise;
    try {
      return await startPromise;
    } finally {
      if (this.startPromise === startPromise) this.startPromise = null;
    }
  }

  resize(cols, rows) {
    if (!this.resources?.vm || this.state !== 'running') return;
    const columns = Math.max(20, Math.min(500, Math.trunc(cols)));
    const lines = Math.max(5, Math.min(200, Math.trunc(rows)));
    if (!Number.isFinite(columns) || !Number.isFinite(lines)) return;
    this.resources.vm.resize(columns, lines);
  }

  async stop() {
    const generation = ++this.generation;
    if (this.state === 'idle' && !this.startPromise && !this.resources) return;
    this.state = 'stopping';

    if (this.startPromise) await this.startPromise.catch(() => {});
    if (generation !== this.generation) return;

    const resources = this.resources;
    const disposables = this.disposables;
    this.resources = null;
    this.disposables = [];
    for (const disposable of [...disposables].reverse()) disposable?.dispose?.();
    await stopVm(resources?.vm);
    if (generation === this.generation) this.state = 'idle';
  }
}
