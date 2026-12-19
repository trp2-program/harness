import asyncio
import json

import anthropic
import openai

from harness.models.pool import Completion, ModelUnavailable, RateLimited

BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "openrouter": "https://openrouter.ai/api/v1",
}


def _retry_after(err) -> float:
    try:
        return float(err.response.headers.get("retry-after", 60))
    except (AttributeError, TypeError, ValueError):
        return 60.0


def _unavailable(model: str, err) -> ModelUnavailable:
    status = getattr(err, "status_code", None)
    # 4xx and a long answer running out of time are about this request; anything else is the service
    about_request = (status and status < 500) or "Timeout" in type(err).__name__
    return ModelUnavailable(f"{model}: {type(err).__name__} {str(err)[:300]}", rest=not about_request)


class OpenAICompatible:
    """Groq, Gemini and OpenRouter through their OpenAI-compatible endpoints."""

    def __init__(
        self, provider: str, timeout_s: float = 60.0, ceilings: dict | None = None, base_url: str = ""
    ):
        self.base_url = base_url or BASE_URLS[provider]
        self.timeout_s = timeout_s
        self.ceilings = ceilings or {}
        self._clients: dict[str, openai.AsyncOpenAI] = {}

    def _client(self, key: str) -> openai.AsyncOpenAI:
        if key not in self._clients:
            self._clients[key] = openai.AsyncOpenAI(
                api_key=key, base_url=self.base_url, timeout=self.timeout_s, max_retries=0
            )
        return self._clients[key]

    def ceiling(self, model: str) -> dict:
        """US dollars per million tokens: the model's listed price, else a default for unlisted ones."""
        prompt, completion = self.ceilings.get(model, (0.1, 0.6))
        return {"prompt": prompt, "completion": completion}

    async def complete(
        self, key, model, messages, schema, max_tokens, effort=None, timeout_s=None
    ) -> Completion:
        extra = {}
        if "openrouter" in self.base_url:
            # the fastest provider under a price ceiling; without one, the fastest charged 5x the cheapest
            extra["provider"] = {"sort": "throughput", "max_price": self.ceiling(model)}
            extra["usage"] = {"include": True}
        if effort == "none" and "openrouter" in self.base_url:
            extra["reasoning"] = {"enabled": False}
        kwargs = {"reasoning_effort": effort} if effort and effort != "none" else {}
        if extra:
            kwargs["extra_body"] = extra
        if schema:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "schema": schema, "strict": True},
            }
        limit = timeout_s or self.timeout_s
        try:
            # a busy provider sends keep-alive bytes, which a wait between bytes never notices
            async with asyncio.timeout(2 * limit):
                r = await self._client(key).chat.completions.create(
                    model=model,
                    messages=messages,
                    max_completion_tokens=max_tokens,
                    timeout=limit,
                    **kwargs,
                )
        except TimeoutError as e:
            raise ModelUnavailable(f"{model}: no full answer in {2 * limit:.0f} s", rest=False) from e
        except openai.RateLimitError as e:
            raise RateLimited(_retry_after(e)) from e
        except openai.PermissionDeniedError as e:
            raise ModelUnavailable(f"{model}: {str(e)[:300]}", refused=True) from e
        except openai.APIError as e:
            raise _unavailable(model, e) from e
        usage, choice = r.usage, r.choices[0]
        paid = {
            "input_tokens": usage.prompt_tokens if usage else 0,
            "output_tokens": usage.completion_tokens if usage else 0,
            "charged_usd": (getattr(usage, "model_extra", None) or {}).get("cost") if usage else None,
        }
        if choice.finish_reason == "content_filter":
            raise ModelUnavailable(f"{model}: refused by the provider's filter", refused=True, **paid)
        if choice.finish_reason == "length" or not choice.message.content:
            raise ModelUnavailable(f"{model}: answer cut off or empty", rest=False, **paid)
        return Completion(
            text=choice.message.content,
            model=model,
            input_tokens=usage.prompt_tokens if usage else 0,
            output_tokens=usage.completion_tokens if usage else 0,
            charged_usd=(getattr(usage, "model_extra", None) or {}).get("cost") if usage else None,
        )


class Anthropic:
    def __init__(self, base_url: str | None = None, timeout_s: float = 60.0):
        self.base_url = base_url
        self.timeout_s = timeout_s
        self._clients: dict[str, anthropic.AsyncAnthropic] = {}

    async def complete(
        self, key, model, messages, schema, max_tokens, effort=None, timeout_s=None
    ) -> Completion:
        client = self._clients.setdefault(
            key,
            anthropic.AsyncAnthropic(
                api_key=key, base_url=self.base_url, timeout=self.timeout_s, max_retries=0
            ),
        )
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        turns = [m for m in messages if m["role"] != "system"]
        output_config: dict = {"effort": effort or "low"}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        try:
            r = await client.messages.create(
                model=model,
                max_tokens=max_tokens,
                messages=turns,
                output_config=output_config,
                timeout=timeout_s or self.timeout_s,
                **({"system": system} if system else {}),
            )
        except anthropic.RateLimitError as e:
            raise RateLimited(_retry_after(e)) from e
        except anthropic.APIError as e:
            raise _unavailable(model, e) from e
        text = "".join(b.text for b in r.content if b.type == "text")
        if r.stop_reason == "refusal":
            text = json.dumps({"refused": True})
        return Completion(
            text=text, model=model, input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens
        )
