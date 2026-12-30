"""A wall-clock deadline shared by every LLM call of one alpha, and the call.

The HTTP timeout of the client bounds INACTIVITY: httpx resets it on every
byte received, so a server that keeps sending tokens is never cut, however
long it takes. The deadline here is the other bound: a monotonic budget for
the whole readable + description pipeline of one alpha, checked before a
request and between two streamed chunks.

A third failure is not a timeout but a cut answer: the streaming parser yields
one object per JSON key it completes, and with optional fields a prefix of the
answer is a valid object. `ask` therefore accepts a structured answer only
after `_complete_structured` has re-validated it against the WHOLE response
text, and a truncated or token-limited answer raises instead of being used.

Two limits cannot be fixed by the client, and are not claimed to be:

- the call is only cut between two chunks, so the last wait is bounded by
  the HTTP timeout, not by the deadline;
- closing the stream closes the connection, which stops the SERVER from
  writing the answer (a write to a closed socket fails), but there is no
  inference-cancellation API in the Ollama protocol: what the server already
  computed is not undone.

The model is asked in streaming mode when a deadline is set, so the check
between chunks is possible at all; without a deadline the plain `invoke` is
used, exactly as before.
"""

import time

import httpx
from pydantic import ValidationError


class DeadlineExpiredError(TimeoutError):
    """The per-alpha LLM budget is exhausted: the remaining calls are skipped."""


class Deadline:
    """A monotonic budget, counted from the moment it is created.

    `seconds=None` means unbounded: `expired()` is always False and `ask`
    falls back to a plain `invoke`.
    """

    def __init__(self, seconds: float | None = None):
        self.seconds = seconds
        self._end = None if not seconds else time.monotonic() + seconds

    def finite(self):
        """True when there is a budget at all (None means unbounded)."""
        return self._end is not None

    def expired(self):
        """True when the budget is spent."""
        return self._end is not None and time.monotonic() >= self._end

    def remaining(self) -> float | None:
        """Seconds left, None when unbounded, 0 when spent."""
        if self._end is None:
            return None
        return max(0.0, self._end - time.monotonic())

    def ask(self, chain, messages, stats=None):
        """Run `chain` on `messages` under this deadline, counting what happened.

        `chain` is the prepared runnable (the model, or its
        `with_structured_output` wrapper). `stats` is the `LlmStats` of the
        worker, or None.

        Raises `DeadlineExpiredError` when the budget is spent before the call or
        between two chunks, `httpx.TimeoutException` when the client timeout
        fires, and whatever the transport or the parser raised otherwise.
        Every outcome is counted before it is re-raised: one attempted
        request, then exactly one of a response or a failure reason.
        """
        if stats is not None:
            stats.add(requests=1)
        if self.expired():
            if stats is not None:
                stats.add(reason="skipped_by_deadline")
            raise DeadlineExpiredError("the per-alpha LLM budget is spent")
        try:
            if not self.finite():
                answer = chain.invoke(messages)
            else:
                answer = None
                stream = chain.stream(messages)
                try:
                    for chunk in stream:
                        answer = _keep_complete(answer, chunk)
                        if self.expired():
                            raise DeadlineExpiredError("the per-alpha LLM budget is spent")
                finally:
                    stream.close()
            if isinstance(answer, dict) and "raw" in answer:
                # The streaming parser's answer: only the complete response is
                # accepted, never the last partial object (see below). The shape
                # is checked on `raw`, which every parser chunk carries, not on
                # `parsed`, which an intermediate chunk can lack.
                answer = _complete_structured(answer)
        except DeadlineExpiredError:
            if stats is not None:
                stats.add(reason="timeouts")
            raise
        except httpx.TimeoutException:
            if stats is not None:
                stats.add(reason="timeouts")
            raise
        except (ValidationError, ValueError):
            if stats is not None:
                stats.add(reason="invalid_outputs")
            raise
        except Exception:
            if stats is not None:
                stats.add(reason="transport_failures")
            raise
        if stats is not None:
            stats.add(responses=1)
        return answer


def _keep_complete(accumulated, chunk):
    """`accumulated` and `chunk` merged into the best answer seen so far.

    A message chunk (the model's own stream) adds: the text is concatenated.

    A structured output does not add: the parser of `with_structured_output`
    appends EVERY key it parsed in that chunk, so the `aliases` list of a
    later chunk is only the aliases seen so far and summing two of those lists
    duplicates entries. For dicts the keys are overwritten instead, never
    summed.

    A structured chunk can also carry the raw text WITHOUT the parsed object,
    because the parser yields one object per completed JSON key. The parsed
    object already received is kept in that case, and `_complete_structured`
    re-validates it against the whole response text afterwards.
    """
    try:
        return accumulated + chunk
    except (TypeError, ValueError):
        if isinstance(accumulated, dict) and isinstance(chunk, dict):
            merged = dict(accumulated)
            merged.update(chunk)
            if chunk.get("parsed") is None and accumulated.get("parsed") is not None:
                merged["parsed"] = accumulated["parsed"]
            return merged
        return chunk


def _complete_structured(answer):
    """The structured answer, re-validated against the WHOLE response text.

    The parser of `with_structured_output(include_raw=True)` yields one object
    per JSON key it completes, so the last object can be a prefix of the
    answer: `{"aliases": [{"node_id": ...}]}` without the keys that were still
    being generated. Optional fields make such a prefix a valid Pydantic
    object, so "the last parsed object exists" is not proof that the model
    finished.

    Three signals of an incomplete answer are checked here, on the accumulated
    raw text:
    - the parser reported an error for the whole stream;
    - the transport never confirmed normal completion: Ollama's terminal chunk
      (`done: true`) did not arrive, or it says `done_reason == "length"`
      (the model stopped on its token budget);
    - the full text does not parse as the schema (a truncated JSON document).
    When none fires, the last object is returned again, rebuilt from the
    complete text. An intentionally omitted optional field is still omitted:
    it is the schema's default, not a missing key of the JSON.

    The `done` flag is what separates "the stream ended" from "the answer is
    complete": a connection that drops after a syntactically complete JSON
    leaves a valid object and no terminal chunk, and the raw text alone cannot
    tell the two apart.
    """
    raw = answer.get("raw")
    error = answer.get("parsing_error")
    parsed = answer.get("parsed")
    if error is not None:
        raise ValueError(f"the structured answer did not parse: {error}")
    metadata = getattr(raw, "response_metadata", None) or {}
    if metadata.get("done") is not True:
        raise ValueError("the stream ended without the terminal completion event: "
                         "the answer is not confirmed complete")
    if metadata.get("done_reason") == "length":
        raise ValueError("the model stopped on its token budget: the answer is truncated")
    if parsed is None:
        raise ValueError("the stream ended without a parsed answer")
    content = getattr(raw, "content", "") or ""
    # The same dict shape as the parser's output, with the object rebuilt from
    # the WHOLE text: a consumer reads `answer["parsed"]`, as with include_raw.
    return {**answer, "parsed": type(parsed).model_validate_json(content)}
