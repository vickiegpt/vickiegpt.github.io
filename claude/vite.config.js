import { resolve } from "node:path";
import {
  copyFileSync,
  cpSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  writeFileSync,
} from "node:fs";
import { defineConfig } from "vite";

const root = import.meta.dirname;
const sdkRoot = resolve(root, "node_modules/@wasmer/sdk");
const sdkOutput = resolve(root, "assets/wasmer-sdk");
const unkernelRoot = resolve(root, "node_modules/unkernel");
const unkernelOutput = resolve(root, "assets/unkernel");

// The static edge serves only known extensions as JavaScript, so the
// browser build of unkernel is published with .js module names. Its Web
// Workers are inline blobs; the GL/Vulkan renderers are not published.
function copyUnkernelSdkAssets() {
  const modules = [
    ["dist/web.mjs", "web.js"],
    ["dist/_chunks/core.mjs", "_chunks/core.js"],
    ["dist/_chunks/vk-host.mjs", "_chunks/vk-host.js"],
    ["dist/_chunks/vk-shader.mjs", "_chunks/vk-shader.js"],
  ];
  return {
    name: "copy-unkernel-sdk-assets",
    closeBundle() {
      mkdirSync(resolve(unkernelOutput, "_chunks"), { recursive: true });
      for (const [source, target] of modules) {
        const code = readFileSync(resolve(unkernelRoot, source), "utf8");
        const rewritten = code.replace(
          /(["'])(\.\.?\/(?:_chunks\/)?(?:core|web|vk-host|vk-shader))\.mjs\1/g,
          "$1$2.js$1",
        );
        if (/(["'])\.\.?\/[^"']+\.mjs\1/.test(rewritten.replace(/["']\.\/virgl\.mjs["']/g, ""))) {
          throw new Error(`Unsupported unkernel module layout in ${source}`);
        }
        writeFileSync(resolve(unkernelOutput, target), rewritten);
      }
      for (const file of ["dist/unkernel.wasm", "LICENSE", "LICENSE-MIT", "THIRD-PARTY.md"]) {
        copyFileSync(resolve(unkernelRoot, file), resolve(unkernelOutput, file.replace("dist/", "")));
      }
    },
  };
}

function copyWasmerSdkAssets() {
  return {
    name: "copy-wasmer-sdk-assets",
    closeBundle() {
      mkdirSync(resolve(sdkOutput, "dist"), { recursive: true });
      for (const file of [
        "index.js",
        "browser-worker.js",
        "capi-worker-bridge.js",
        "node-network-rpc.js",
      ]) {
        copyFileSync(resolve(sdkRoot, "dist", file), resolve(sdkOutput, "dist", file));
      }
      const workerPath = resolve(sdkOutput, "dist", "browser-worker.js");
      const worker = readFileSync(workerPath, "utf8");
      const source = `globalThis.onmessage = ({ data }) => {
    void handleMessage(data).catch((error) => {
        console.error("Wasmer SDK worker failed:", error);
    });
};`;
      const replacement = `const messageQueue = [];
let processingMessages = false;
globalThis.onmessage = ({ data }) => {
    messageQueue.push(data);
    void drainMessages();
};
async function drainMessages() {
    if (processingMessages)
        return;
    processingMessages = true;
    try {
        while (messageQueue.length > 0) {
            await handleMessage(messageQueue.shift());
        }
    }
    catch (error) {
        console.error("Wasmer SDK worker failed:", error);
    }
    finally {
        processingMessages = false;
        if (messageQueue.length > 0)
            void drainMessages();
    }
}`;
      if (!worker.includes(source)) {
        throw new Error("Unsupported @wasmer/sdk browser-worker.js layout");
      }
      writeFileSync(workerPath, worker.replace(source, replacement));
      cpSync(resolve(sdkRoot, "pkg"), resolve(sdkOutput, "pkg"), { recursive: true });
      const snippets = resolve(sdkOutput, "pkg", "snippets");
      for (const entry of readdirSync(snippets)) {
        const directory = resolve(snippets, entry);
        const acornMjs = resolve(directory, "acorn.mjs");
        if (!existsSync(acornMjs)) continue;
        const acornJs = resolve(directory, "acorn.js");
        renameSync(acornMjs, acornJs);
        const inline = resolve(directory, "inline0.js");
        writeFileSync(
          inline,
          readFileSync(inline, "utf8").replace("./acorn.mjs", "./acorn.js"),
        );
      }
    },
  };
}

export default defineConfig({
  plugins: [copyWasmerSdkAssets(), copyUnkernelSdkAssets()],
  build: {
    target: "es2022",
    outDir: "assets",
    emptyOutDir: true,
    sourcemap: false,
    cssCodeSplit: false,
    lib: {
      entry: {
        app: resolve(root, "app.js"),
        "wasmer-sdk/dist/wisp-network": resolve(sdkRoot, "dist/wisp-network.js"),
      },
      formats: ["es"],
      fileName: (_format, entryName) => `${entryName}.js`,
      cssFileName: "styles",
    },
    rollupOptions: {
      external: [
        "/claude/assets/wasmer-sdk/dist/index.js",
        "/claude/assets/wasmer-sdk/dist/index.js?rev=17268e5",
      ],
      output: {
        chunkFileNames: "chunks/[name]-[hash].js",
        assetFileNames: "[name][extname]",
      },
    },
  },
});
