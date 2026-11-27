"""A scripted provider for tests: plays back the replies it's given and
records every request, so tests can check what the model was sent."""
import copy
import itertools

from .base import END, TOOL_CALLS, Message, Provider, Reply, ToolCall


class FakeProvider(Provider):
    name = "fake"

    def __init__(self, replies=(), model="fake-model"):
        self.model = model
        self.replies = list(replies)
        self.calls = []  # (system, messages, tools) per chat()
        self._ids = itertools.count(1)

    def chat(self, system, messages, tools):
        self.calls.append((system, copy.deepcopy(messages), list(tools)))
        if not self.replies:
            raise AssertionError("FakeProvider ran out of scripted replies")
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply(messages)
        if isinstance(reply, Exception):
            raise reply
        return reply

    # Helpers to script replies.
    @staticmethod
    def text(content):
        return Reply(Message("assistant", content), END, {"input_tokens": 0, "output_tokens": 0})

    def call(self, tool, /, _say="", **arguments):
        """A reply calling `tool` with `arguments` (which may well include
        "name" or "text"), optionally saying `_say` too."""
        tool_call = ToolCall(id=f"fake_{next(self._ids)}", name=tool, arguments=arguments)
        message = Message("assistant", _say, tool_calls=[tool_call])
        return Reply(message, TOOL_CALLS, {"input_tokens": 0, "output_tokens": 0})
