"""
modal_serve.py — gpt-oss-120b on Modal H100 via vLLM.

Based on Modal's official gpt-oss example:
https://modal.com/docs/examples/gpt_oss_inference

FIRST-TIME SETUP (one-time):
    pip install modal
    modal setup                  # opens browser to authenticate

DEPLOY:
    modal deploy modal_serve.py
    # → prints URL like:
    #   https://<workspace>--commitment-llm-serve.modal.run

ADD TO .env:
    MODAL_ENDPOINT_URL=https://<workspace>--commitment-llm-serve.modal.run
    MODAL_MODEL_NAME=llm
    MODAL_API_KEY=<same value as the VLLM_API_KEY Modal secret>

RUN EVALS (once endpoint is live):
    python -m evals.test_extraction --provider modal --delay 0

COST (H100):
    ~$3.95/hr = $0.066/min
    First run: model download + load takes ~5-10 min → ~$0.55-$0.66 (cached after)
    Subsequent evals: ~3-5 min per full 1,008-case run → ~$0.20-$0.33 each
    scaledown_window=600 keeps the container warm for 10 min between runs

WEIGHTS CACHING:
    Modal Volumes are used so model weights survive across cold starts.
    First deploy downloads ~60GB; every subsequent start loads from the Volume.
"""
import json

import modal

# ── Model ──────────────────────────────────────────────────────────────────────
MODEL_NAME = "openai/gpt-oss-120b"
# Pin a revision for reproducibility. Set to None to always use HEAD.
# Find the latest commit SHA at: https://huggingface.co/openai/gpt-oss-120b/commits
MODEL_REVISION = None

PORT       = 8000
N_GPU      = 1
MAX_INPUTS = 32   # max concurrent requests per replica; tune with your eval concurrency

# ── Image ─────────────────────────────────────────────────────────────────────
# gpt-oss-120b uses mxfp4 quantisation for its MoE layers — this requires a
# CUDA base image (not debian_slim) and the vLLM flashinfer MoE kernel flag.
# vllm==0.18.1 is pinned: it's the version Modal's official example targets for
# gpt-oss and includes the attention-sink + mxfp4 support.
vllm_image = (
    modal.Image.from_registry(
        "nvidia/cuda:12.8.1-devel-ubuntu22.04",
        add_python="3.12",
    )
    .entrypoint([])
    .uv_pip_install(
        "vllm==0.18.1",
        "huggingface_hub[hf_transfer]==0.36.0",
    )
    .env({
        "VLLM_USE_FLASHINFER_MOE_MXFP4_MXFP8": "1",
        # Allows PyTorch to expand segments rather than requiring a single
        # contiguous block. Fixes the mxfp4 swizzle OOM on H100 (79 GiB)
        # where 7+ GiB of fragmented reserved-but-unallocated memory can't
        # be used for the 1 GiB temporary swizzle buffer.
        "PYTORCH_ALLOC_CONF": "expandable_segments:True",
    })
)

# ── Weight caching ────────────────────────────────────────────────────────────
# Without Volumes, every cold start re-downloads ~60 GB of weights.
# These Volumes are created automatically on first deploy.
hf_cache_vol     = modal.Volume.from_name("huggingface-cache",  create_if_missing=True)
vllm_cache_vol   = modal.Volume.from_name("vllm-cache",         create_if_missing=True)
flashinfer_vol   = modal.Volume.from_name("flashinfer-cache",   create_if_missing=True)

app = modal.App("commitment-llm")


@app.function(
    image=vllm_image,
    gpu=f"H100:{N_GPU}",
    timeout=30 * 60,             # 30-min container timeout; covers model load
    scaledown_window=10 * 60,    # stay warm 10 min; covers back-to-back eval runs
    # SECURITY: the endpoint is public, so vLLM must require an API key.
    # Create once:  modal secret create commitment-llm-key VLLM_API_KEY=<random>
    # and set the same value as MODAL_API_KEY (evals) / LLM_API_KEY (app).
    secrets=[modal.Secret.from_name("commitment-llm-key")],
    volumes={
        "/root/.cache/huggingface": hf_cache_vol,
        "/root/.cache/vllm":        vllm_cache_vol,
        "/root/.cache/flashinfer":  flashinfer_vol,
    },
)
@modal.concurrent(max_inputs=MAX_INPUTS)
@modal.web_server(port=PORT, startup_timeout=30 * 60)
def serve():
    """
    Starts vLLM's OpenAI-compatible API server on port 8000.
    Modal proxies this port to the public URL — all /v1/* paths are reachable.

    Endpoint after deploy:
        POST <MODAL_URL>/v1/chat/completions

    OpenAI SDK usage:
        AsyncOpenAI(base_url="<MODAL_URL>/v1", api_key=os.environ["MODAL_API_KEY"])

    Clients can use either model name:
        model="openai/gpt-oss-120b"   or   model="llm"
    """
    import subprocess

    cmd = [
        "vllm", "serve", MODEL_NAME,
        "--host",   "0.0.0.0",
        "--port",   str(PORT),

        # Serve under both the full HF name and the short alias "llm"
        "--served-model-name", MODEL_NAME, "llm",

        # Context window — prompt (~3k tokens) + JSON response (~400 tokens)
        "--max-model-len",           "8192",
        "--max-num-batched-tokens",  "8192",

        # FP8 KV cache: smaller memory footprint, higher throughput
        "--kv-cache-dtype", "fp8",

        # enforce-eager skips CUDA graph compilation → faster startup, easier
        # to debug errors. Once the model loads reliably, swap to
        # --no-enforce-eager + --compilation-config for faster inference.
        "--enforce-eager",

        "--tensor-parallel-size", str(N_GPU),
        "--gpu-memory-utilization", "0.90",
        "--uvicorn-log-level",     "warning",
    ]

    if MODEL_REVISION:
        cmd += ["--revision", MODEL_REVISION]

    import os
    api_key = os.environ.get("VLLM_API_KEY", "")
    if not api_key:
        raise RuntimeError(
            "VLLM_API_KEY missing — refusing to start an unauthenticated public LLM endpoint. "
            "Run: modal secret create commitment-llm-key VLLM_API_KEY=<random>"
        )
    cmd += ["--api-key", api_key]

    print("[modal] Starting:", " ".join(c if c != api_key else "***" for c in cmd))
    subprocess.Popen(cmd)
