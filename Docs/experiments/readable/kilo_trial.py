"""Try the Kilo gateway model with one call, and print what it answered.

The gateway speaks the OpenAI chat-completions protocol, so the model is a
`ChatOpenAI` pointed at its base URL. The key is read from `.env`
(`KILO_API_KEY`); the repository root is on sys.path so the file runs as
`uv run ./Docs/experiments/readable/kilo_trial.py`.
"""

import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

llm = ChatOpenAI(
    model="kilo-auto/free",
    base_url="https://ai-gateway.kilo.ai/api/v1",
    api_key=SecretStr(os.environ["KILO_API_KEY"]),
    temperature=0.5939,
    max_completion_tokens=512,
    timeout=60,
    max_retries=0,
)

print("key set:", bool(os.environ.get("KILO_API_KEY")))
start = time.perf_counter()
answer = llm.invoke("Do you know vietnam?")
print(f"latency: {time.perf_counter() - start:.2f}s")
print("content:", repr(answer.content)[:200])
print("usage:", answer.usage_metadata)
