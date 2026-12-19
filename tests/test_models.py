import asyncio

import pytest

from harness.models.pool import (
    Completion,
    ModelPool,
    ModelUnavailable,
    NoCapacity,
    RateLimited,
    Scope,
    Target,
)


class FakeClock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeTransport:
    """Answers per key: 'ok' or 'limited'; records every call."""

    def __init__(self, behaviour: dict[str, str], price_out=0.0):
        self.behaviour = behaviour
        self.calls: list[tuple[str, str]] = []

    async def complete(self, key, model, messages, schema, max_tokens):
        self.calls.append((key, model))
        if self.behaviour.get(key) == "limited":
            raise RateLimited(retry_after=30)
        if self.behaviour.get(key) == "cut":
            raise ModelUnavailable(f"{model}: answer cut off or empty", rest=False, input_tokens=100,
                                   output_tokens=10_000)  # fmt: skip
        if self.behaviour.get(key) == "refuses":
            raise ModelUnavailable(f"{model}: refused by the provider's filter", refused=True)
        text = "0.5" if self.behaviour.get(key) == "number" else '{"ok": true}'
        return Completion(text=text, model=model, input_tokens=100, output_tokens=20)


def pool(transports, scopes, routes, clock=None, **kw):
    return ModelPool(transports=transports, scopes=scopes, routes=routes, clock=clock or FakeClock(), **kw)


MSG = [{"role": "user", "content": "hi"}]


async def test_a_limited_key_hands_over_to_the_next_key_of_the_same_provider():
    gemini = FakeTransport({"g1": "limited", "g2": "ok"})
    p = pool(
        {"gemini": gemini},
        [Scope("gemini", "g1"), Scope("gemini", "g2")],
        {"plan": [Target("gemini", "gemini-3.8-flash")]},
    )

    out = await p.complete("plan", MSG)

    assert out.provider == "gemini" and out.scope == "gemini#2"
    assert gemini.calls == [("g1", "gemini-3.8-flash"), ("g2", "gemini-3.8-flash")]
    assert p.switches[-1]["from"] == "gemini#1"


async def test_when_every_groq_key_is_limited_the_role_falls_to_the_next_provider():
    groq = FakeTransport({"q1": "limited"})
    gemini = FakeTransport({"g1": "ok"})
    p = pool(
        {"groq": groq, "gemini": gemini},
        [Scope("groq", "q1"), Scope("gemini", "g1")],
        {"read": [Target("groq", "openai/gpt-oss-120b"), Target("gemini", "gemini-3.8-flash")]},
    )

    out = await p.complete("read", MSG)

    assert out.provider == "gemini"


async def test_a_key_at_its_minute_limit_is_skipped_without_a_call():
    clock = FakeClock()
    gemini = FakeTransport({"g1": "ok", "g2": "ok"})
    p = pool(
        {"gemini": gemini},
        [Scope("gemini", "g1"), Scope("gemini", "g2")],
        {"plan": [Target("gemini", "gemini-3.8-flash")]},
        clock=clock,
        limits={("gemini", "gemini-3.8-flash"): {"rpm": 2, "rpd": 100}},
    )

    for _ in range(3):
        await p.complete("plan", MSG)

    assert [k for k, _ in gemini.calls] == ["g1", "g1", "g2"]
    clock.t += 61
    await p.complete("plan", MSG)
    assert gemini.calls[-1][0] == "g1"


HAIKU_PRICE = {("anthropic", "claude-haiku-5-5"): {"input": 0.10, "output": 0.50}}


async def test_a_paid_call_that_could_pass_the_cap_is_refused_before_it_is_sent():
    haiku = FakeTransport({"a1": "ok"})
    p = pool(
        {"anthropic": haiku},
        [Scope("anthropic", "a1")],
        {"examine": [Target("anthropic", "claude-haiku-5-5")]},
        prices=HAIKU_PRICE,
        spent_usd=5.4999,
        cap_usd=5.50,
    )

    with pytest.raises(NoCapacity):
        await p.complete("examine", MSG, max_tokens=4000)

    assert haiku.calls == []


async def test_paid_calls_add_their_reported_cost_to_the_running_total():
    haiku = FakeTransport({"a1": "ok"})
    p = pool(
        {"anthropic": haiku},
        [Scope("anthropic", "a1")],
        {"examine": [Target("anthropic", "claude-haiku-5-5")]},
        prices=HAIKU_PRICE,
        spent_usd=1.0,
        cap_usd=5.50,
    )

    out = await p.complete("examine", MSG)

    # 100 input tokens at $0.10/M + 20 output tokens at $0.50/M
    assert out.cost_usd == pytest.approx(0.00002)
    assert p.spent_usd == pytest.approx(1.00002)


def test_the_shipped_config_routes_reading_to_groq_first_and_uses_no_paid_model():
    from harness.models.config import build_pool

    p = build_pool(env={"GROQ_API_KEY": "q", "GEMINI_API_KEYS": "g1, g2"})

    assert p.routes["read"][0] == Target("groq", "openai/gpt-oss-120b")
    assert [s.name for s in p.scopes["gemini"]] == ["gemini#1", "gemini#2"]
    paid = [t for targets in p.routes.values() for t in targets if t.provider == "anthropic"]
    assert paid == []


async def test_a_rolling_daily_limit_does_not_refill_at_midnight():
    clock = FakeClock(1_062_000.0)  # 23:00 Pacific
    groq = FakeTransport({"q1": "ok"})
    p = pool(
        {"groq": groq},
        [Scope("groq", "q1")],
        {"read": [Target("groq", "openai/gpt-oss-120b")]},
        clock=clock,
        limits={("groq", "openai/gpt-oss-120b"): {"rpd": 2, "rolling": True}},
    )

    await p.complete("read", MSG)
    await p.complete("read", MSG)
    clock.t += 2 * 3600  # 01:00 Pacific, next calendar day
    with pytest.raises(NoCapacity):
        await p.complete("read", MSG)
    clock.t += 86400 - 2 * 3600
    await p.complete("read", MSG)

    assert len(groq.calls) == 3


def test_small_discovery_calls_go_to_groq_first_and_the_mold_stays_on_gemini():
    from harness.models.config import build_pool

    p = build_pool(env={})

    assert p.routes["discover_small"][0].provider == "groq"
    assert p.routes["discover"][0].provider == "gemini"


async def test_a_model_that_errors_hands_over_to_the_next_model():
    from harness.models.pool import ModelUnavailable

    class Broken(FakeTransport):
        async def complete(self, key, model, messages, schema, max_tokens):
            raise ModelUnavailable("503 overloaded")

    groq = FakeTransport({"q": "ok"})
    p = pool(
        {"gemini": Broken({}), "groq": groq},
        [Scope("gemini", "g1"), Scope("groq", "q")],
        {"discover": [Target("gemini", "flash"), Target("groq", "oss")]},
    )

    out = await p.complete("discover", MSG)

    assert out.provider == "groq"
    assert "503" in p.switches[0]["reason"]


async def test_a_model_that_just_errored_is_left_alone_for_a_while():
    from harness.models.pool import ModelUnavailable

    class Broken(FakeTransport):
        async def complete(self, key, model, messages, schema, max_tokens):
            self.calls.append((key, model))
            raise ModelUnavailable("timed out")

    clock, broken = FakeClock(), Broken({})
    p = pool(
        {"gemini": broken, "groq": FakeTransport({})},
        [Scope("gemini", "g1"), Scope("groq", "q")],
        {"discover": [Target("gemini", "flash"), Target("groq", "oss")]},
        clock=clock,
    )

    await p.complete("discover", MSG)
    await p.complete("discover", MSG)
    assert len(broken.calls) == 1

    clock.t += 600
    await p.complete("discover", MSG)
    assert len(broken.calls) == 2


async def test_a_limit_on_one_model_leaves_the_same_keys_other_models_usable():
    class PerModel(FakeTransport):
        async def complete(self, key, model, messages, schema, max_tokens):
            if model == "oss-120b":
                raise RateLimited(retry_after=30)
            return await super().complete(key, model, messages, schema, max_tokens)

    p = pool(
        {"groq": PerModel({})},
        [Scope("groq", "q")],
        {"read": [Target("groq", "oss-120b"), Target("groq", "qwen")]},
    )

    assert (await p.complete("read", MSG)).model == "qwen"


async def test_a_request_one_model_cannot_do_does_not_rest_that_model():
    from harness.models.pool import ModelUnavailable

    class CutsOffLongAnswers(FakeTransport):
        async def complete(self, key, model, messages, schema, max_tokens):
            if max_tokens > 1000:
                raise ModelUnavailable("answer cut off", rest=False)
            return await super().complete(key, model, messages, schema, max_tokens)

    p = pool(
        {"groq": CutsOffLongAnswers({}), "gemini": FakeTransport({})},
        [Scope("groq", "q"), Scope("gemini", "g")],
        {"read": [Target("groq", "oss"), Target("gemini", "flash")]},
    )

    assert (await p.complete("read", MSG, max_tokens=4000)).provider == "gemini"
    assert (await p.complete("read", MSG, max_tokens=500)).provider == "groq"


async def test_a_route_can_ask_a_model_for_less_reasoning():
    class Records(FakeTransport):
        async def complete(self, key, model, messages, schema, max_tokens, effort=None):
            self.effort = effort
            return await super().complete(key, model, messages, schema, max_tokens)

    from harness.models.config import parse_target

    groq = Records({})
    route = [parse_target("groq/openai/gpt-oss-120b@low")]
    p = pool({"groq": groq}, [Scope("groq", "q")], {"discover": route})

    out = await p.complete("discover", MSG)

    assert (out.model, groq.effort) == ("openai/gpt-oss-120b", "low")


async def test_a_patient_role_waits_out_a_short_limit_instead_of_using_a_weaker_model():
    class LimitedOnce(FakeTransport):
        async def complete(self, key, model, messages, schema, max_tokens):
            if not self.calls:
                self.calls.append((key, model))
                raise RateLimited(retry_after=3)
            return await super().complete(key, model, messages, schema, max_tokens)

    clock, waits = FakeClock(), []

    async def sleep(seconds):
        waits.append(seconds)
        clock.t += seconds

    def routed(role, retry_after_model):
        return pool(
            {"groq": retry_after_model, "openrouter": FakeTransport({})},
            [Scope("groq", "q"), Scope("openrouter", "o")],
            {role: [Target("groq", "oss"), Target("openrouter", "free")]},
            clock=clock,
            patience_s={"discover": 20},
            sleep=sleep,
        )

    assert (await routed("discover", LimitedOnce({})).complete("discover", MSG)).provider == "groq"
    assert waits and waits[0] >= 3

    # a customer is waiting on a reading, so it moves on at once
    waits.clear()
    assert (await routed("read", LimitedOnce({})).complete("read", MSG)).provider == "openrouter"
    assert waits == []


async def test_a_token_per_minute_limit_shrinks_the_answer_room_or_skips_the_model():
    seen = []

    class Recording(FakeTransport):
        async def complete(self, key, model, messages, schema, max_tokens, **kw):
            seen.append((model, max_tokens))
            return await super().complete(key, model, messages, schema, max_tokens)

    models = pool(
        {"groq": Recording({}), "openrouter": Recording({})},
        [Scope("groq", "q"), Scope("openrouter", "o")],
        {"implement": [Target("groq", "oss"), Target("openrouter", "free")]},
        limits={("groq", "oss"): {"tpm": 8000}},
    )

    await models.complete("implement", [{"role": "user", "content": "x" * 3000}], max_tokens=16000)
    await models.complete("implement", [{"role": "user", "content": "x" * 21000}], max_tokens=16000)

    assert seen == [("oss", 6700), ("free", 16000)]


def test_a_timed_out_answer_does_not_rest_the_model():
    import httpx
    import openai

    from harness.models.transports import _unavailable

    timeout = openai.APITimeoutError(request=httpx.Request("POST", "https://x.test"))
    server = openai.InternalServerError(
        "down", response=httpx.Response(503, request=timeout.request), body=None
    )

    assert _unavailable("m", timeout).rest is False
    assert _unavailable("m", server).rest is True


async def test_a_model_that_refuses_is_not_asked_again_for_hours():
    clock = FakeClock()
    strict, other = FakeTransport({"k1": "refuses"}), FakeTransport({"k2": "ok"})
    models = pool(
        {"strict": strict, "other": other},
        [Scope("strict", "k1"), Scope("other", "k2")],
        {"examine": [Target("strict", "m1"), Target("other", "m2")]},
        clock=clock,
    )

    await models.complete("examine", MSG)
    clock.t += 3600
    await models.complete("examine", MSG)

    assert strict.calls == [("k1", "m1")]
    assert len(other.calls) == 2


async def test_the_providers_own_charge_counts_toward_the_cap_not_the_list_price():
    class Charging(FakeTransport):
        async def complete(self, *args, **kwargs):
            out = await super().complete(*args, **kwargs)
            out.charged_usd = 2.0
            return out

    p = pool(
        {"anthropic": Charging({"a1": "ok"})},
        [Scope("anthropic", "a1")],
        {"examine": [Target("anthropic", "claude-haiku-5-5")]},
        prices=HAIKU_PRICE,
        cap_usd=3.0,
    )

    out = await p.complete("examine", MSG)

    assert (out.cost_usd, p.spent_usd) == (2.0, 2.0)


def test_openrouter_is_asked_for_no_more_than_a_models_listed_price():
    from harness.models.transports import OpenAICompatible

    transport = OpenAICompatible("openrouter", ceilings={"qwen/qwen4-35b-a3b": (0.02, 0.15)})

    assert transport.ceiling("qwen/qwen4-35b-a3b") == {"prompt": 0.02, "completion": 0.15}
    assert transport.ceiling("deepseek/deepseek-v4.1-flash") == {"prompt": 0.1, "completion": 0.6}


def test_every_seat_of_the_panel_can_plan_and_build_with_a_priced_model():
    import yaml

    from harness.models.config import DEFAULT_CONFIG, panel_seats

    cfg = yaml.safe_load(DEFAULT_CONFIG.read_text())
    seats = panel_seats()
    firsts = {cfg["routes"][s][0].split("@")[0] for s in seats}

    assert len(seats) == 7
    assert all(s.replace("implement", "plan", 1) in cfg["routes"] for s in seats)
    assert len(firsts) == 3
    assert firsts <= set(cfg["prices"])


async def test_an_answer_that_is_not_the_json_object_asked_for_goes_to_the_next_model():
    """Through Sim Hours' gateway gpt-oss once answered a schema'd question with a bare 0.5."""
    t = FakeTransport({"k1": "number", "k2": "ok"})
    p = pool(
        {"a": t, "b": t},
        [Scope("a", "k1"), Scope("b", "k2")],
        {"discover_small": [Target("a", "m1"), Target("b", "m2")]},
        prices={("a", "m1"): {"input": 1.0, "output": 1.0}},
    )

    out = await p.complete("discover_small", MSG, schema={"type": "object"})

    assert out.model == "m2"
    assert p.spent_usd > 0


async def test_answers_cut_off_still_count_against_the_cap():
    """134 cut-off answers once cost $3.66 while the pool counted none of it."""
    t = FakeTransport({"k1": "cut"})
    p = pool({"a": t}, [Scope("a", "k1")], {"examine": [Target("a", "m1")]},
             prices={("a", "m1"): {"input": 1.0, "output": 10.0}}, cap_usd=0.25)  # fmt: skip

    for _ in range(5):
        with pytest.raises(NoCapacity):
            await p.complete("examine", MSG, max_tokens=10_000)

    assert p.spent_usd >= 0.2
    assert len(t.calls) <= 3


def test_the_cap_counts_only_what_was_spent_after_it_was_set(tmp_path):
    from harness.models.config import build_pool

    config = tmp_path / "models.yaml"
    config.write_text("routes: {}\ncap_usd: 1.30\ncap_counted_from_usd: 8.0\n")

    p = build_pool(env={}, path=config, spent_usd=9.0)

    assert p.cap_usd == 1.30
    assert p.spent_usd == 1.0
    assert build_pool(env={}, path=config, spent_usd=2.0).spent_usd == 0.0


async def test_a_model_that_times_out_twice_in_a_row_is_rested():
    from harness.models.pool import ModelUnavailable

    class TimesOut(FakeTransport):
        calls = 0

        async def complete(self, key, model, messages, schema, max_tokens):
            TimesOut.calls += 1
            raise ModelUnavailable("APITimeoutError", rest=False)

    p = pool(
        {"gemini": TimesOut({}), "groq": FakeTransport({})},
        [Scope("gemini", "g"), Scope("groq", "q")],
        {"discover": [Target("gemini", "flash"), Target("groq", "oss")]},
    )

    for _ in range(4):
        assert (await p.complete("discover", MSG)).provider == "groq"

    assert TimesOut.calls == 2


async def test_a_call_kept_alive_without_an_answer_is_given_up():
    from types import SimpleNamespace

    from harness.models.transports import OpenAICompatible

    async def never(**_):
        await asyncio.sleep(30)

    transport = OpenAICompatible("openrouter", timeout_s=0.05)
    completions = SimpleNamespace(create=never)
    transport._client = lambda key: SimpleNamespace(chat=SimpleNamespace(completions=completions))

    with pytest.raises(ModelUnavailable, match="no full answer"):
        await transport.complete("k", "m", [], None, 10)


async def test_the_wait_for_busy_models_is_shared_by_one_call():
    clock, slept = FakeClock(), []

    async def sleep(seconds):
        slept.append(seconds)
        clock.t += seconds

    models = pool(
        {
            "free": FakeTransport({"k1": "limited", "k2": "limited", "k3": "limited"}),
            "paid": FakeTransport({}),
        },
        [Scope("free", "k1"), Scope("free", "k2"), Scope("free", "k3"), Scope("paid", "k")],
        {"discover": [Target("free", "a"), Target("paid", "b")]},
        clock=clock,
        patience_s={"discover": 60},
        sleep=sleep,
    )

    assert (await models.complete("discover", MSG)).provider == "paid"
    assert sum(slept) <= 62
