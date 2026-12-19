import json
import re
from typing import Protocol

from app.config import settings
from app.documents.retrieval import STOPWORDS, tokenise


class AIProviderError(Exception):
    pass


class LLMProvider(Protocol):
    def complete(self, system: str, user: str, max_tokens: int) -> str: ...


class AnthropicProvider:
    def __init__(self, api_key: str, model: str, client=None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=2)
        self._client = client
        self._model = model

    def complete(self, system: str, user: str, max_tokens: int) -> str:
        try:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
        except Exception as error:
            raise AIProviderError("The AI provider request failed") from error
        text = "".join(block.text for block in response.content if getattr(block, "type", "") == "text")
        if not text.strip():
            raise AIProviderError("The AI provider returned an empty response")
        return text


PASSAGE = re.compile(r"^\[(\d+)\] (.*?)(?=^\[\d+\] |\Z)", re.DOTALL | re.MULTILINE)
SENTENCES = re.compile(r"(?<=[.!?])\s+")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCES.split(" ".join(text.split())) if len(s.split()) >= 4]


def _keyword(sentence: str) -> str | None:
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{4,}", sentence) if tokenise(w)[0] not in STOPWORDS]
    return max(words, key=len) if words else None


class StubProvider:
    def complete(self, system: str, user: str, max_tokens: int) -> str:
        task = re.search(r"TASK=(\w+)", system)
        count_match = re.search(r"COUNT=(\d+)", system)
        count = int(count_match.group(1)) if count_match else 5
        notes = re.search(r"<notes>\n(.*?)\n</notes>", user, re.DOTALL)
        passages = [(int(n), body.strip()) for n, body in PASSAGE.findall(notes.group(1))] if notes else []
        if not passages:
            return "NOT_IN_NOTES"
        task_name = task.group(1) if task else "ask"
        if task_name in {"ask", "explain"}:
            number, body = passages[0]
            return f"{' '.join(_sentences(body)[:2]) or body[:200]} [{number}]"
        sentences = [s for _, body in passages for s in _sentences(body)]
        if task_name == "summary":
            return " ".join(sentences[:5])
        if task_name == "notes":
            return "\n".join(f"- {s}" for s in sentences[:8])
        if task_name == "quiz":
            return json.dumps({"questions": self._quiz(sentences, count)})
        if task_name == "flashcards":
            return json.dumps({"cards": self._cards(sentences, count)})
        return "NOT_IN_NOTES"

    def _quiz(self, sentences: list[str], count: int) -> list[dict]:
        items = [(s, _keyword(s)) for s in sentences]
        items = [(s, k) for s, k in items if k]
        pool = sorted({k for _, k in items}, key=str.lower)
        questions = []
        for sentence, answer in items[:count]:
            distractors = [k for k in pool if k.lower() != answer.lower()][:3]
            options = sorted({answer, *distractors}, key=str.lower)
            if len(options) < 2:
                options = sorted({answer, "None of these"}, key=str.lower)
            questions.append(
                {
                    "question": sentence.replace(answer, "_____", 1),
                    "options": options,
                    "answer_index": options.index(answer),
                    "explanation": f"The notes say: {sentence}",
                }
            )
        return questions

    def _cards(self, sentences: list[str], count: int) -> list[dict]:
        cards = []
        for sentence in sentences:
            keyword = _keyword(sentence)
            if keyword:
                cards.append({"front": keyword, "back": sentence})
            if len(cards) >= count:
                break
        return cards


_cached: dict[str, LLMProvider] = {}


def build_provider() -> LLMProvider:
    wants_anthropic = settings.ai_provider == "anthropic" or (
        settings.ai_provider == "auto" and settings.anthropic_api_key
    )
    if wants_anthropic:
        if not settings.anthropic_api_key:
            raise AIProviderError("ANTHROPIC_API_KEY is not configured")
        key = f"anthropic:{settings.ai_model}:{settings.anthropic_api_key[-6:]}"
        if key not in _cached:
            _cached[key] = AnthropicProvider(settings.anthropic_api_key, settings.ai_model)
        return _cached[key]
    return _cached.setdefault("stub", StubProvider())
