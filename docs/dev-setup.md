# Dev setup (Windows laptop, Phase 0)

## Versions that work

| Part | Version |
| --- | --- |
| Windows NVIDIA driver | 621.14 |
| WSL2 distro | Ubuntu 26.04 LTS |
| Docker Desktop | 4.98.0 (WSL integration on for Ubuntu) |
| uv | 0.13.7 |
| Python | 3.12.16 (installed with uv) |
| vLLM image | vllm/vllm-openai:v0.33.0 (pinned, never latest) |
| Model | Qwen/Qwen3-0.6B in ~/models/qwen3-0.6b |
| GPU | RTX 3050 Laptop, 4 GB VRAM |

## Working vLLM command

```bash
docker run --rm --gpus all --ipc=host \
  -p 127.0.0.1:8000:8000 \
  -e HF_HUB_OFFLINE=1 \
  -v ~/models/qwen3-0.6b:/models/qwen3-0.6b:ro \
  vllm/vllm-openai:v0.33.0 \
  /models/qwen3-0.6b \
  --served-model-name qwen3-0.6b \
  --max-model-len 2048 \
  --gpu-memory-utilization 0.6 \
  --enforce-eager
```

## Why these settings

- `--max-model-len 2048` and `--gpu-memory-utilization 0.6` keep memory use low on a 4 GB GPU.
- `--enforce-eager` turns off CUDA graph capture, which saves GPU memory.
- `HF_HUB_OFFLINE=1` stops vLLM from trying to download anything.
- Model folder is mounted read-only (`:ro`).

## Test request

```bash
curl -s http://127.0.0.1:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen3-0.6b","messages":[{"role":"user","content":"Say hello in one short sentence."}],"max_tokens":100,"chat_template_kwargs":{"enable_thinking":false}}'
```

Result: a normal answer, finish_reason "stop".
