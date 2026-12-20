"""The local language model this project talks to, and how it is built.

Every `ChatOllama` of the project is built here, so the model, its temperature
and its context limits live in one place instead of being repeated at each call
site. The Ollama server keeps every model on one GPU and serializes the
requests, so the choices below are also the choices about what the run pays.
"""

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


def local_llm(temperature: float = TEMPERATURE, timeout: float | None = None) -> ChatOllama:
    """The one model of the project, kept warm between calls.

    `timeout` is the HTTP timeout of the client, in seconds; None keeps the
    httpx default of the ollama client (no timeout), which is what the
    callers that did not ask for a bound get.

    `num_ctx` must hold a whole readable-alpha prompt: measured on `T1_A`, the
    system prompt is 875 tokens and the payload 2994, so a window of 2048 makes
    Ollama reject the request (or, worse, cut it silently) and the model answers
    the truncated tail. The window is set below that measured need on request;
    the KV cache it allocates on the host scales with it.
    """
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
    )
