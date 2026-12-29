"""The local language model this project talks to, and how it is built.

Every `ChatOllama` of the project is built here, so the model, its temperature
and its context limits live in one place instead of being repeated at each call
site. The Ollama server keeps every model on one GPU and serializes the
requests, so the choices below are also the choices about what the run pays.

The GPU is the preferred device, never a requirement: when there is no usable
GPU (no `nvidia-smi`, a failing probe, or `OLLAMA_FORCE_CPU=1`), clients built
here carry `num_gpu=0` so Ollama runs the model on the CPU, and when a request
fails *because of* the GPU the caller retries it once on a CPU copy
(`cpu_fallback_llm`). Inference therefore never depends on the GPU being there:
the run continues on the CPU, and only an unreachable Ollama server degrades to
the deterministic text as before.
"""

import os
import shutil
import subprocess

import httpx
from langchain_ollama import ChatOllama

# The server every model talks to.
BASE_URL = "http://localhost:11434"

MODEL = "hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M"
TEMPERATURE = 0.1

# How long one HTTP call to Ollama may stay silent before it is abandoned.
# Ollama serializes every request of the pool on one GPU, so a call can wait
# for its turn as well as generate; 120 s is the same ceiling the maintenance
# script's inference check uses. It bounds one request, not the whole alpha:
# an httpx read timeout resets on every byte, so a server that keeps sending
# tokens is never cut, and the server keeps generating after the client gives
# up (a client timeout is not a cancellation).
REQUEST_TIMEOUT_SECONDS = 120

_GPU_AVAILABLE: bool | None = None

# Words in an error chain that mean "the GPU is the problem": a CUDA/driver
# failure, no usable device, or a GPU out-of-memory. A plain transport or
# timeout error carries none of these and is never retried on the CPU, because
# the CPU copy would fail the same way.
_GPU_FAILURE_MARKERS = (
    "cuda", "nvidia", "cudnn", "cublas", "gpu", "out of memory",
)


def gpu_available() -> bool:
    """True when this machine exposes a usable NVIDIA GPU right now.

    Probed once per process (`nvidia-smi -L`) and cached: it only decides the
    initial placement of a client. A GPU that breaks mid-run is handled at the
    request level instead (`is_gpu_failure` + `cpu_fallback_llm`), so a stale
    cache entry cannot strand inference on a dead device. `OLLAMA_FORCE_CPU`
    (1/true/yes) forces the CPU regardless of the probe.
    """
    forced = os.environ.get("OLLAMA_FORCE_CPU", "").strip().lower()
    if forced in ("1", "true", "yes"):
        return False
    global _GPU_AVAILABLE
    if _GPU_AVAILABLE is not None:
        return _GPU_AVAILABLE
    binary = shutil.which("nvidia-smi")
    if binary is None:
        _GPU_AVAILABLE = False
        return False
    try:
        result = subprocess.run(
            [binary, "-L"], capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.TimeoutExpired):
        _GPU_AVAILABLE = False
        return False
    _GPU_AVAILABLE = result.returncode == 0 and "GPU" in (result.stdout or "")
    return _GPU_AVAILABLE


def is_gpu_failure(error: BaseException) -> bool:
    """True when `error` (or its cause chain) blames the GPU.

    The whole exception chain is searched, because Ollama surfaces a runner
    failure as a generic HTTP/transport error whose cause carries the CUDA
    text; an HTTP error response body is searched too.
    """
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen and len(parts) < 10:
        seen.add(id(current))
        parts.append(str(current))
        response = getattr(current, "response", None)
        if response is not None:
            body = getattr(response, "text", None)
            if isinstance(body, str):
                parts.append(body)
        current = current.__cause__ or current.__context__
    text = " ".join(parts).lower()
    return any(marker in text for marker in _GPU_FAILURE_MARKERS)


def cpu_fallback_llm(llm):
    """A copy of `llm` pinned to the CPU (`num_gpu=0`), or None when there is none.

    None when the client already runs on the CPU (a retry would be the same
    request) or has no `model_copy`. `model_copy` keeps the same HTTP client,
    so the timeout set by `local_llm` still applies to the CPU copy.
    """
    if llm is None or getattr(llm, "num_gpu", None) == 0:
        return None
    copy = getattr(llm, "model_copy", None)
    if copy is None:
        return None
    try:
        return copy(update={"num_gpu": 0})
    except Exception:
        return None


def local_llm(temperature: float = TEMPERATURE, timeout: float | None = None,
              force_cpu: bool = False) -> ChatOllama:
    """The one model of the project, kept warm between calls.

    `timeout` is the HTTP timeout of the client, in seconds; None keeps the
    httpx default of the ollama client (no timeout), which is what the
    callers that did not ask for a bound get.

    `force_cpu` pins the model to the CPU (`num_gpu=0`). Without it the
    placement follows `gpu_available()`: GPU when one is usable, CPU when it
    is not, so a machine without a GPU still serves inference instead of
    failing the first request.

    `num_ctx` must hold a whole readable-alpha prompt: measured on `T1_A`, the
    system prompt is 875 tokens and the payload 2994, so a window of 2048 makes
    Ollama reject the request (or, worse, cut it silently) and the model answers
    the truncated tail. The window is set below that measured need on request;
    the KV cache it allocates on the host scales with it.
    """
    options: dict = {}
    if force_cpu or not gpu_available():
        options["num_gpu"] = 0
    return ChatOllama(
        model=MODEL,
        base_url=BASE_URL,
        temperature=temperature,
        # The timeout is a property of the httpx client, not of this instance:
        # passed per call it would land in the Ollama request body, and it
        # would also have to be re-passed on every bound copy (`bind`,
        # `with_structured_output`). Set on the client, it covers every call
        # this instance makes.
        client_kwargs=({"timeout": timeout} if timeout is not None else {}),
        num_ctx=4096,
        num_predict=512,
        keep_alive="5m",
        reasoning=False,
        **options,
    )


def preload_model() -> bool:
    """Load the model on the server now, so the first alpha does not pay for it.

    An empty generate with the production `keep_alive` and context window
    makes Ollama load the runner with the same shape the planner will use.
    When no GPU is usable the load is pinned to the CPU (`num_gpu=0`), the same
    placement `local_llm` would request, so the warm-up exercises the device
    the run will actually use. Failure is not fatal: an unreachable server
    already degrades to the deterministic text on the first alpha, and pool
    initialisation must not become a new way for a run to die. Returns True
    when the server answered.
    """
    try:
        use_cpu = not gpu_available()
        loaded = httpx.get(f"{BASE_URL}/api/ps", timeout=5)
        if loaded.status_code == 200 and any(
            row.get("name") == MODEL for row in loaded.json().get("models", [])
        ):
            return True
        request_options = {"num_ctx": 4096, "num_predict": 0}
        if use_cpu:
            request_options["num_gpu"] = 0
        response = httpx.post(
            f"{BASE_URL}/api/generate",
            json={
                "model": MODEL,
                "prompt": "",
                "keep_alive": "5m",
                "stream": False,
                "options": request_options,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        return response.status_code == 200
    except httpx.HTTPError:
        return False
