"""The local language model this project talks to, and how it is built.

Every `ChatOllama` of the project is built here, so the model, its temperature
and its context limits live in one place instead of being repeated at each call
site. The Ollama server keeps every model on one GPU and serializes the
requests, so the choices below are also the choices about what the run pays.
"""

from langchain_ollama import ChatOllama

# The server every model talks to.
BASE_URL = "http://localhost:11434"

MODEL = "hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M "
TEMPERATURE = 0.6


def local_llm(temperature=TEMPERATURE):
    """The one model of the project, kept warm between calls.

    `num_ctx` must hold a whole readable-alpha prompt: measured on `T1_A`, the
    system prompt is 875 tokens and the payload 2994, so a window of 2048 makes
    Ollama reject the request (or, worse, cut it silently) and the model answers
    the truncated tail. 8192 holds the largest blend seen so far with room for
    the answer.
    """
    return ChatOllama(
        model=MODEL,
        base_url=BASE_URL,
        temperature=temperature,
        num_ctx=8192,
        num_predict=512,
        keep_alive="15m",
        reasoning=False,
    )
