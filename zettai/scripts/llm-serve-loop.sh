#!/usr/bin/env bash
# Supervisor loop for llama-server (no sudo on this box, so no systemd).
# ZettAgent API upstream: OpenAI-compatible, thinking disabled by default.
root=/home/ubuntu/qwen-rvv
key=$(cat "$root/.internal_api_key")
while true; do
  "$root/llama.cpp/build-rvv1024/bin/llama-server" \
    --model "$root/models/Qwen3.5-27B-Q4_K_M.gguf" \
    --alias qwen3.5-27b \
    --threads 32 --threads-batch 32 \
    --ctx-size 8192 --parallel 2 \
    --host 127.0.0.1 --port 8080 \
    --api-key "$key" \
    --reasoning off \
    --chat-template-kwargs '{"enable_thinking":false}' >> "$root/llama-server.log" 2>&1
  echo "$(date -Is) llama-server exited rc=$?, restarting in 5s" >> "$root/llama-server.log"
  sleep 5
done
