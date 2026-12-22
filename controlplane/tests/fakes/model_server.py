"""A stand-in for a model server's chat endpoint, as the eval runner sees it."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from controlplane.features.evals.asker import CaseFailed


@dataclass
class FakeModelServer:
    """Answers each chat by its last user message: from `answers`, else `default`.

    A message listed in `errors` fails with that error text instead. `before_answer` runs
    before each answer (for example to undeploy the model in the middle of a run)."""

    answers: dict[str, str] = field(default_factory=dict)
    default: str = ""
    errors: dict[str, str] = field(default_factory=dict)
    asked: list[tuple[str, dict]] = field(default_factory=list)
    before_answer: Callable[[int], Awaitable[None]] | None = None
    # Per model server (by URL): question -> answer, used before `answers` (so two versions
    # can score differently).
    answers_by_url: dict[str, dict[str, str]] = field(default_factory=dict)

    async def __call__(self, url: str, body: dict, limit_seconds: float) -> str:
        self.asked.append((url, body))
        if self.before_answer is not None:
            await self.before_answer(len(self.asked))
        question = body["messages"][-1]["content"]
        if question in self.errors:
            raise CaseFailed(self.errors[question])
        own = self.answers_by_url.get(url, {})
        if question in own:
            return own[question]
        return self.answers.get(question, self.default)
