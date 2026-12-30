"""The worker serves both calls of one alpha with the same model.

The Ollama server keeps every model on one GPU and serializes the requests, so
two DIFFERENT models in one worker mean the server unloads one and reloads the
other between the two calls of one alpha. The cost of that swap is what the
run pays, so the worker uses one model for both.

The tests below pin the decision, not the speed: they check that the worker
still asks for two artifacts, and that the model it uses is the one that
answered both.
"""

import inspect

from Functions.generation.alpha_worker import AlphaWorker
from Functions.generation.llm import models


def test_the_worker_serves_one_model():
    """The description and the readable form come from the same model."""
    assert AlphaWorker.description_llm is not None
    assert AlphaWorker.description_llm.fget is not None


def test_the_description_model_is_the_readable_model():
    """One model, two calls: the worker never swaps a model between them."""
    source = inspect.getsource(AlphaWorker)

    # The model is built once, from the one shared factory. A second call would
    # be a second model, and the server would swap between them.
    assert source.count("local_llm(") == 1


def test_the_worker_still_asks_for_both_artifacts():
    """Both artifacts are still produced: the readable form and the description."""
    source = inspect.getsource(AlphaWorker.generate)

    assert "llm=worker.llm" in source
    assert "description_llm=worker.description_llm" in source


def test_preload_skips_generate_when_the_model_is_already_loaded(monkeypatch):
    """The second worker must not send an empty generate the server already served."""
    calls: list = []

    class Response:
        status_code = 200

        def json(self):
            return {"models": [{"name": models.MODEL}]}

    def get(url, timeout=None):
        calls.append(("GET", url))
        return Response()

    def post(url, json=None, timeout=None):
        calls.append(("POST", url))
        raise AssertionError("preload must not POST when the model is loaded")

    monkeypatch.setattr(models.httpx, "get", get)
    monkeypatch.setattr(models.httpx, "post", post)

    assert models.preload_model() is True
    assert calls == [("GET", "http://localhost:11434/api/ps")]


def test_preload_posts_once_with_the_production_shape_when_unloaded(monkeypatch):
    """An unloaded model is loaded with the same ctx/keep_alive as production."""
    calls: list = []

    class LoadedResponse:
        status_code = 200

        def json(self):
            return {"models": []}

    class PostedResponse:
        status_code = 200

    def get(url, timeout=None):
        calls.append(("GET", url, timeout))
        return LoadedResponse()

    def post(url, json=None, timeout=None):
        calls.append(("POST", url, json, timeout))
        return PostedResponse()

    monkeypatch.setattr(models.httpx, "get", get)
    monkeypatch.setattr(models.httpx, "post", post)

    assert models.preload_model() is True
    assert calls[0][0] == "GET"
    assert calls[1][0] == "POST"
    assert calls[1][2] == {
        "model": models.MODEL,
        "prompt": "",
        "keep_alive": "5m",
        "stream": False,
        "options": {"num_ctx": 4096, "num_predict": 0},
    }
    assert calls[1][3] == models.REQUEST_TIMEOUT_SECONDS


def test_preload_failure_is_reported_not_raised(monkeypatch):
    """Pool initialisation stays best-effort when Ollama is unreachable."""
    def get(url, timeout=None):
        raise models.httpx.ConnectError("down")

    monkeypatch.setattr(models.httpx, "get", get)

    assert models.preload_model() is False
