from typing import Callable


class FakeClient:
    def __init__(self, responder: Callable[[list[dict]], str]):
        self.responder = responder
        self.calls: list[list[dict]] = []

    def complete(self, messages: list[dict]) -> str:
        self.calls.append([dict(m) for m in messages])
        return self.responder(messages)
