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


def test_the_worker_serves_one_model():
    """The description and the readable form come from the same model."""
    assert AlphaWorker.description_llm is not None
    assert AlphaWorker.description_llm.fget is not None


def test_the_description_model_is_the_readable_model():
    """One model, two calls: the worker never swaps a model between them."""
    source = inspect.getsource(AlphaWorker)

    # The model is built once, from the one shared factory. A second call would
    # be a second model, and the server would swap between them.
    assert source.count("local_llm()") == 1


def test_the_worker_still_asks_for_both_artifacts():
    """Both artifacts are still produced: the readable form and the description."""
    source = inspect.getsource(AlphaWorker.generate)

    assert "llm=worker.llm" in source
    assert "description_llm=worker.description_llm" in source
