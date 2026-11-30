// MVVM web host for hetGPU guests: runs the same wasm32 guest as
// mvvm_hetgpu_runner (test/hetgpu/*.c, built with wasm-opt --asyncify) in the
// browser, with hetgpu.js (PTX -> WGSL on WebGPU) as the GPU backend.
//
// Asyncify does two jobs here. WebGPU readbacks are asynchronous, so imports
// that must wait (memcpy_dtoh, synchronize, the first launch of a kernel
// shape, mvvm.frame) unwind the guest, await, and rewind it. A checkpoint
// unwinds the guest before a suspension point and writes an MVVMHG snapshot
// (include/mvvm/hetgpu_snapshot.hpp) that native MVVM can resume; native
// snapshots resume here the same way.

const MAGIC = [0x4d, 0x56, 0x56, 0x4d, 0x48, 0x47, 0x00, 0x01]; // "MVVMHG\0\1"
const VERSION = 1;
const PAGE = 4096;
const UNWINDING = 1;
const INVALID_VALUE = 1;
const LAUNCH_FAILED = 719;

async function sha256(bytes) {
  return new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
}

const sameBytes = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
export const hexBytes = (b) => [...b].map((v) => v.toString(16).padStart(2, '0')).join('');

// ------------------------------------------------------------ snapshot codec

class Writer {
  constructor() {
    this.buf = new Uint8Array(1 << 16);
    this.n = 0;
  }
  #room(k) {
    if (this.n + k <= this.buf.length) return;
    let size = this.buf.length * 2;
    while (size < this.n + k) size *= 2;
    const b = new Uint8Array(size);
    b.set(this.buf.subarray(0, this.n));
    this.buf = b;
  }
  raw(bytes) {
    this.#room(bytes.length);
    this.buf.set(bytes, this.n);
    this.n += bytes.length;
  }
  u8(v) {
    this.#room(1);
    this.buf[this.n++] = v;
  }
  u32(v) {
    this.#room(4);
    new DataView(this.buf.buffer).setUint32(this.n, v >>> 0, true);
    this.n += 4;
  }
  u64(v) {
    this.#room(8);
    new DataView(this.buf.buffer).setBigUint64(this.n, BigInt.asUintN(64, BigInt(v)), true);
    this.n += 8;
  }
  str(s) {
    const b = new TextEncoder().encode(s);
    this.u32(b.length);
    this.raw(b);
  }
  bytes() {
    return this.buf.subarray(0, this.n);
  }
}

class Reader {
  constructor(bytes) {
    this.b = bytes;
    this.dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    this.at = 0;
  }
  raw(n) {
    if (n > this.b.length - this.at) throw new Error('snapshot is truncated');
    n = Number(n);
    const s = this.b.subarray(this.at, this.at + n);
    this.at += n;
    return s;
  }
  u8() {
    return this.raw(1)[0];
  }
  u32() {
    this.raw(4);
    return this.dv.getUint32(this.at - 4, true);
  }
  u64() {
    this.raw(8);
    return this.dv.getBigUint64(this.at - 8, true);
  }
  str() {
    return new TextDecoder().decode(this.raw(this.u32()));
  }
  count(minItem) {
    const n = this.u32();
    if (n > (this.b.length - this.at) / minItem) throw new Error('snapshot count is out of range');
    return n;
  }
}

/** Non-zero 4 KiB page runs of linear memory. */
export function chunkMemory(mem) {
  const out = [];
  const zero = (at) => {
    const end = Math.min(at + PAGE, mem.length);
    for (let i = at; i < end; i++) if (mem[i]) return false;
    return true;
  };
  for (let at = 0; at < mem.length; ) {
    if (zero(at)) {
      at += PAGE;
      continue;
    }
    const start = at;
    while (at < mem.length && !zero(at)) at += PAGE;
    out.push({ offset: start, bytes: mem.slice(start, Math.min(at, mem.length)) });
  }
  return out;
}

export async function encodeSnapshot(s) {
  const w = new Writer();
  w.raw(MAGIC);
  w.u32(VERSION);
  w.raw(s.wasmSha256);
  w.str(s.producer);
  w.str(s.entry);
  w.u32(s.args.length);
  for (const a of s.args) w.u32(a);
  w.str(s.pendingImport);
  w.u64(s.calls);
  w.u32(s.asyncData);
  w.u32(s.globals.length);
  for (const g of s.globals) {
    w.str(g.name);
    w.u8(g.kind);
    w.u64(g.bits);
  }
  w.u64(s.memoryBytes);
  w.u32(s.memory.length);
  for (const c of s.memory) {
    w.u64(c.offset);
    w.u64(c.bytes.length);
    w.raw(c.bytes);
  }
  w.u64(s.heapBytes);
  w.u32(s.nextHandle);
  w.u32(s.modules.length);
  for (const m of s.modules) {
    w.u32(m.handle);
    w.str(m.ptx);
  }
  w.u32(s.functions.length);
  for (const f of s.functions) {
    w.u32(f.handle);
    w.u32(f.module);
    w.str(f.name);
  }
  w.u32(s.allocations.length);
  for (const a of s.allocations) {
    w.u64(a.dptr);
    w.u64(a.bytes.length);
    w.raw(a.bytes);
  }
  w.raw(await sha256(w.bytes()));
  return w.bytes().slice();
}

export async function decodeSnapshot(bytes) {
  bytes = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (bytes.length < MAGIC.length + 4 + 64 || !sameBytes(bytes.subarray(0, 8), MAGIC)) {
    throw new Error('not an MVVM hetGPU snapshot');
  }
  const body = bytes.subarray(0, bytes.length - 32);
  if (!sameBytes(await sha256(body), bytes.subarray(body.length))) {
    throw new Error('snapshot checksum mismatch (corrupt or truncated)');
  }
  const r = new Reader(body);
  r.raw(8);
  const version = r.u32();
  if (version !== VERSION) throw new Error(`unsupported snapshot version ${version}`);
  const s = { wasmSha256: r.raw(32).slice(), producer: r.str(), entry: r.str(), args: [] };
  for (let n = r.count(4); n--; ) s.args.push(r.u32() | 0);
  s.pendingImport = r.str();
  s.calls = Number(r.u64());
  s.asyncData = r.u32();
  s.globals = [];
  for (let n = r.count(13); n--; ) {
    const g = { name: r.str(), kind: r.u8(), bits: r.u64() };
    if (g.kind > 3) throw new Error('bad global kind in snapshot');
    s.globals.push(g);
  }
  s.memoryBytes = Number(r.u64());
  s.memory = [];
  for (let n = r.count(16); n--; ) {
    const offset = Number(r.u64());
    const len = Number(r.u64());
    if (offset > s.memoryBytes || len > s.memoryBytes - offset) throw new Error('memory chunk outside memory');
    s.memory.push({ offset, bytes: r.raw(len) });
  }
  s.heapBytes = Number(r.u64());
  s.nextHandle = r.u32();
  s.modules = [];
  for (let n = r.count(8); n--; ) s.modules.push({ handle: r.u32(), ptx: r.str() });
  s.functions = [];
  for (let n = r.count(12); n--; ) s.functions.push({ handle: r.u32(), module: r.u32(), name: r.str() });
  s.allocations = [];
  for (let n = r.count(16); n--; ) {
    const dptr = r.u64();
    s.allocations.push({ dptr, bytes: r.raw(r.u64()) });
  }
  if (r.at !== body.length) throw new Error('trailing bytes in snapshot');
  return s;
}

// ------------------------------------------------------------ wasm metadata

/** Exported mutable globals and their kinds (0 i32, 1 i64, 2 f32, 3 f64),
 * read from the binary because JS cannot see a global's value type. */
export function mutableGlobalExports(wasm) {
  const b = new Uint8Array(wasm);
  let at = 8;
  const leb = () => {
    let v = 0;
    let scale = 1;
    for (;;) {
      const x = b[at++];
      v += (x & 0x7f) * scale;
      scale *= 128;
      if (!(x & 0x80)) return v;
    }
  };
  const name = () => {
    const n = leb();
    const s = new TextDecoder().decode(b.subarray(at, at + n));
    at += n;
    return s;
  };
  const limits = () => {
    const flags = leb();
    leb();
    if (flags & 1) leb();
  };
  const kinds = { 0x7f: 0, 0x7e: 1, 0x7d: 2, 0x7c: 3 };
  const globals = []; // global index -> { kind, mutable }
  const out = [];
  while (at < b.length) {
    const id = b[at++];
    const size = leb();
    const end = at + size;
    if (id === 2) {
      for (let n = leb(); n--; ) {
        name();
        name();
        const kind = b[at++];
        if (kind === 0) leb();
        else if (kind === 1) {
          at++;
          limits();
        } else if (kind === 2) limits();
        else if (kind === 3) {
          const t = b[at++];
          globals.push({ kind: kinds[t], mutable: b[at++] === 1 });
        } else if (kind === 4) {
          at++;
          leb();
        }
      }
    } else if (id === 6) {
      for (let n = leb(); n--; ) {
        const t = b[at++];
        globals.push({ kind: kinds[t], mutable: b[at++] === 1 });
        // skip the constant initializer up to its `end`
        for (let op = b[at++]; op !== 0x0b; op = b[at++]) {
          if (op === 0x41 || op === 0x42 || op === 0x23 || op === 0xd2) leb();
          else if (op === 0x43) at += 4;
          else if (op === 0x44) at += 8;
          else if (op === 0xd0) at++;
          else if (![0x6a, 0x6b, 0x6c, 0x7c, 0x7d, 0x7e].includes(op)) {
            throw new Error(`unsupported global initializer opcode 0x${op.toString(16)}`);
          }
        }
      }
    } else if (id === 7) {
      for (let n = leb(); n--; ) {
        const nm = name();
        const kind = b[at++];
        const index = leb();
        if (kind === 3 && globals[index]?.mutable) {
          if (globals[index].kind === undefined) throw new Error(`global ${nm} has an unsupported type`);
          out.push({ name: nm, kind: globals[index].kind });
        }
      }
    }
    at = end;
  }
  return out;
}

function globalBits(kind, value) {
  const dv = new DataView(new ArrayBuffer(8));
  if (kind === 0) return BigInt(value >>> 0);
  if (kind === 1) return BigInt.asUintN(64, value);
  if (kind === 2) {
    dv.setFloat32(0, value, true);
    return BigInt(dv.getUint32(0, true));
  }
  dv.setFloat64(0, value, true);
  return dv.getBigUint64(0, true);
}

function globalValue(kind, bits) {
  const dv = new DataView(new ArrayBuffer(8));
  dv.setBigUint64(0, BigInt.asUintN(64, bits), true);
  if (kind === 0) return dv.getInt32(0, true);
  if (kind === 1) return dv.getBigInt64(0, true);
  if (kind === 2) return dv.getFloat32(0, true);
  return dv.getFloat64(0, true);
}

// ------------------------------------------------------------ the host

export class MvvmHetGpuHost {
  /**
   * @param {object} o
   * @param {ArrayBuffer|Uint8Array} o.wasm  the asyncified guest
   * @param {import('./hetgpu.js').HetGpu} o.gpu
   * @param {(line: string) => void} [o.log]
   * @param {(cells: Uint32Array, w: number, h: number, gen: number) => (number|Promise<number>|void)} [o.frame]
   */
  static async create({ wasm, gpu, log = console.log, frame }) {
    const bytes = wasm instanceof Uint8Array ? wasm : new Uint8Array(wasm);
    const host = new MvvmHetGpuHost(gpu, log, frame);
    host.wasmSha256 = await sha256(bytes);
    host.globalsMeta = mutableGlobalExports(bytes);
    const { instance } = await WebAssembly.instantiate(bytes, host.#imports());
    host.x = instance.exports;
    for (const f of ['asyncify_start_unwind', 'asyncify_stop_unwind', 'asyncify_start_rewind', 'asyncify_stop_rewind', 'asyncify_get_state', 'mvvm_async_data']) {
      if (typeof host.x[f] !== 'function') throw new Error(`guest does not export ${f} (build it with wasm-opt --asyncify)`);
    }
    return host;
  }

  constructor(gpu, log, frame) {
    this.gpu = gpu;
    this.log = log;
    this.frame = frame;
    this.modules = new Map(); // guest handle -> { ptx, rt }
    this.functions = new Map(); // guest handle -> { module, name, rt }
    this.nextHandle = 1;
    this.calls = 0;
    this.launches = 0;
    this.frames = 0;
    this.rewinding = false;
    this.pending = null;
    this.asyncData = 0;
    this.checkpointAt = 0; // stop before this (1-based) suspension call; 0 = never
    this.checkpointRequested = false;
    this.entry = 'run';
    this.args = [];
    this.lastError = '';
  }

  get memory() {
    return new Uint8Array(this.x.memory.buffer);
  }

  /** Checkpoint before the next suspension point. */
  requestCheckpoint() {
    this.checkpointRequested = true;
  }

  #status(e) {
    this.lastError = e?.message ?? String(e);
    console.warn('hetgpu:', this.lastError);
    return typeof e?.code === 'number' ? e.code : LAUNCH_FAILED;
  }

  #unwind(pending) {
    this.pending = pending;
    this.asyncData = this.x.mvvm_async_data();
    this.x.asyncify_start_unwind(this.asyncData);
    return 0;
  }

  #suspending(name, fn) {
    return (...a) => {
      if (this.rewinding) {
        // Back in the import that unwound: hand back the awaited result, or
        // (after a checkpoint or restore) perform the call now.
        this.rewinding = false;
        this.x.asyncify_stop_rewind();
        const p = this.pending;
        this.pending = null;
        if (p && 'result' in p) return p.result;
      } else {
        this.calls++;
        if (this.checkpointRequested || (this.checkpointAt && this.calls === this.checkpointAt)) {
          this.checkpointRequested = false;
          return this.#unwind({ checkpoint: true, name });
        }
      }
      let r;
      try {
        r = fn(...a);
      } catch (e) {
        return this.#status(e);
      }
      if (r && typeof r.then === 'function') {
        return this.#unwind({ name, promise: r.then((v) => v ?? 0, (e) => this.#status(e)) });
      }
      return r ?? 0;
    };
  }

  #imports() {
    const u8 = () => this.memory;
    const dv = () => new DataView(this.x.memory.buffer);
    const bytes = (p, n) => u8().slice(p >>> 0, (p >>> 0) + (n >>> 0));
    const text = (p, n) => new TextDecoder().decode(u8().subarray(p >>> 0, (p >>> 0) + (n >>> 0)));
    const check = (p, n) => {
      if ((p >>> 0) + (n >>> 0) > this.x.memory.buffer.byteLength) {
        throw Object.assign(new Error('guest pointer out of bounds'), { code: INVALID_VALUE });
      }
    };
    const dptr = (v) => BigInt.asUintN(64, v);
    const gpu = this.gpu;
    const s = (name, fn) => this.#suspending(name, fn);
    return {
      hetgpu: {
        module_load: s('hetgpu.module_load', (out, ptx, len) => {
          check(out, 4);
          check(ptx, len);
          const src = text(ptx, len);
          const rt = gpu.loadModule(src);
          const h = this.nextHandle++;
          this.modules.set(h, { ptx: src, rt });
          dv().setUint32(out >>> 0, h, true);
        }),
        module_get_function: s('hetgpu.module_get_function', (out, module, name, len) => {
          check(out, 4);
          check(name, len);
          const m = this.modules.get(module >>> 0);
          if (!m) return INVALID_VALUE;
          const nm = text(name, len);
          const rt = gpu.getFunction(m.rt, nm);
          const h = this.nextHandle++;
          this.functions.set(h, { module: module >>> 0, name: nm, rt });
          dv().setUint32(out >>> 0, h, true);
        }),
        mem_alloc: s('hetgpu.mem_alloc', (out, size) => {
          check(out, 8);
          dv().setBigUint64(out >>> 0, gpu.alloc(Number(size)), true);
        }),
        mem_free: s('hetgpu.mem_free', (d) => gpu.free(dptr(d))),
        memcpy_htod: s('hetgpu.memcpy_htod', (dst, src, n) => {
          check(src, n);
          return gpu.upload(dptr(dst), bytes(src, n));
        }),
        memcpy_dtoh: s('hetgpu.memcpy_dtoh', (dst, src, n) => {
          check(dst, n);
          return gpu.download(dptr(src), n >>> 0).then((b) => {
            u8().set(b, dst >>> 0);
          });
        }),
        memset_d8: s('hetgpu.memset_d8', (dst, v, n) => gpu.memset(dptr(dst), v & 0xff, n >>> 0)),
        launch_kernel: s('hetgpu.launch_kernel', (f, gx, gy, gz, bx, by, bz, shared, params) => {
          const fn = this.functions.get(f >>> 0);
          if (!fn) return INVALID_VALUE;
          const k = gpu.kernel(fn.rt);
          check(params, 4 * k.params.length);
          const args = k.params.map((p, i) => {
            const at = dv().getUint32((params >>> 0) + 4 * i, true);
            check(at, p.size);
            return bytes(at, p.size);
          });
          this.launches++;
          return gpu.launch(fn.rt, [gx >>> 0, gy >>> 0, gz >>> 0], [bx >>> 0, by >>> 0, bz >>> 0], shared >>> 0, args);
        }),
        synchronize: s('hetgpu.synchronize', () => gpu.synchronize()),
      },
      mvvm: {
        log: (p, n) => this.log(text(p, n)),
        // epoch nanoseconds, like CLOCK_REALTIME in the native runner
        now_ns: () => BigInt(Math.round(performance.timeOrigin * 1e3)) * 1000n + BigInt(Math.round(performance.now() * 1e6)),
        frame: s('mvvm.frame', (p, w, h, gen) => {
          this.frames++;
          if (!this.frame) return 0;
          check(p, 4 * w * h);
          return this.frame(new Uint32Array(this.x.memory.buffer, p >>> 0, (w >>> 0) * (h >>> 0)), w >>> 0, h >>> 0, gen >>> 0);
        }),
        device_name: (p, cap) => {
          const b = new TextEncoder().encode(gpu.deviceName).subarray(0, cap >>> 0);
          u8().set(b, p >>> 0);
          return b.length;
        },
      },
    };
  }

  /**
   * Calls `entry(...args)` until it returns or is checkpointed.
   * `onCheckpoint(snapshotBytes)` returns 'continue' to keep running;
   * anything else stops the run there.
   */
  async run(entry = 'run', args = [], { onCheckpoint } = {}) {
    this.entry = entry;
    this.args = args.map((a) => a | 0);
    return this.#drive(onCheckpoint);
  }

  async #drive(onCheckpoint) {
    const fn = this.x[this.entry];
    if (typeof fn !== 'function') throw new Error(`guest does not export ${this.entry}`);
    for (;;) {
      const result = fn(...this.args);
      if (this.x.asyncify_get_state() !== UNWINDING) {
        if (this.rewinding) throw new Error('guest returned without reaching the restored suspension point');
        return { status: 'finished', result: result | 0 };
      }
      this.x.asyncify_stop_unwind();
      const p = this.pending;
      if (p.checkpoint) {
        const snapshot = await this.snapshot(p.name);
        const action = onCheckpoint ? await onCheckpoint(snapshot) : 'stop';
        this.pending = null;
        if (action !== 'continue') return { status: 'checkpointed', snapshot, pendingImport: p.name };
      } else {
        p.result = await p.promise;
      }
      this.rewinding = true;
      this.x.asyncify_start_rewind(this.asyncData);
    }
  }

  /** Encodes the unwound guest and its device state as an MVVMHG snapshot. */
  async snapshot(pendingImport) {
    await this.gpu.synchronize();
    const allocations = [];
    for (const [dptr, size] of this.gpu.allocations()) {
      allocations.push({ dptr, bytes: await this.gpu.download(dptr, size) });
    }
    const mem = this.memory;
    return encodeSnapshot({
      wasmSha256: this.wasmSha256,
      producer: `mvvm-hetgpu.js on ${this.gpu.deviceName}`,
      entry: this.entry,
      args: this.args,
      pendingImport,
      calls: this.calls,
      asyncData: this.asyncData,
      globals: this.globalsMeta.map(({ name, kind }) => ({ name, kind, bits: globalBits(kind, this.x[name].value) })),
      memoryBytes: mem.length,
      memory: chunkMemory(mem),
      heapBytes: this.gpu.heapBytes,
      nextHandle: this.nextHandle,
      modules: [...this.modules].map(([handle, m]) => ({ handle, ptx: m.ptx })),
      functions: [...this.functions].map(([handle, f]) => ({ handle, module: f.module, name: f.name })),
      allocations,
    });
  }

  /** Loads a snapshot from either host into this fresh instance and runs the
   * guest to completion or to its next checkpoint. */
  async restore(bytes, { onCheckpoint } = {}) {
    const s = await decodeSnapshot(bytes);
    if (!sameBytes(s.wasmSha256, this.wasmSha256)) {
      throw new Error(`snapshot was taken from a different guest .wasm (sha256 ${hexBytes(s.wasmSha256).slice(0, 16)}…)`);
    }
    if (this.calls || this.modules.size) throw new Error('restore needs a fresh host');
    if (s.heapBytes > this.gpu.heapBytes) throw new Error(`snapshot needs a ${s.heapBytes}-byte device heap`);
    const memory = this.x.memory;
    if (s.memoryBytes > memory.buffer.byteLength) memory.grow(Math.ceil((s.memoryBytes - memory.buffer.byteLength) / 65536));
    if (s.memoryBytes !== memory.buffer.byteLength) throw new Error('snapshot memory size does not match the guest');
    const mem = this.memory;
    mem.fill(0);
    for (const c of s.memory) mem.set(c.bytes, c.offset);
    const byName = new Map(s.globals.map((g) => [g.name, g]));
    for (const { name, kind } of this.globalsMeta) {
      const g = byName.get(name);
      if (!g) throw new Error(`snapshot lacks global ${name}`);
      if (g.kind !== kind) throw new Error(`global ${name} changed type`);
      this.x[name].value = globalValue(kind, g.bits);
    }
    if (byName.size !== this.globalsMeta.length) throw new Error('snapshot has globals the guest does not export');
    for (const a of s.allocations) {
      this.gpu.allocAt(a.dptr, a.bytes.length);
      if (a.bytes.length) await this.gpu.upload(a.dptr, a.bytes);
    }
    for (const m of s.modules) this.modules.set(m.handle, { ptx: m.ptx, rt: this.gpu.loadModule(m.ptx) });
    for (const f of s.functions) {
      const m = this.modules.get(f.module);
      if (!m) throw new Error(`kernel ${f.name} refers to a missing module`);
      this.functions.set(f.handle, { module: f.module, name: f.name, rt: this.gpu.getFunction(m.rt, f.name) });
    }
    this.nextHandle = s.nextHandle;
    this.calls = s.calls;
    this.asyncData = s.asyncData;
    this.entry = s.entry;
    this.args = s.args;
    this.restoredFrom = s.producer;
    this.rewinding = true;
    this.x.asyncify_start_rewind(this.asyncData);
    return this.#drive(onCheckpoint);
  }
}
