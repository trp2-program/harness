from harness.models.gateway import from_gateway, sandboxed

ENV = {
    "SIMHOURS_MODEL_OPENAI_BASE_URL": "https://models.sandbox.test/v1",
    "SIMHOURS_MODEL_API_KEY": "sk-sandbox",
    "SIMHOURS_BUDGET_USD": "5",
}
OFFERED = [
    "anthropic/claude-haiku-5-5",
    "deepseek/deepseek-v4.1-flash",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen4-35b-a3b",
]


def test_the_sandbox_is_told_apart_by_its_model_service():
    assert sandboxed(ENV)
    assert not sandboxed({"OPENROUTER_API_KEYS": "sk-or"})


def test_only_the_gateway_is_used_and_half_its_budget():
    pool = from_gateway(ENV, offered=OFFERED)

    assert set(pool.scopes) == {"gateway"}
    assert {t.provider for targets in pool.routes.values() for t in targets} == {"gateway"}
    assert pool.cap_usd == 2.5


def test_the_builder_is_preferred_and_the_examiner_is_another_family():
    pool = from_gateway(ENV, offered=OFFERED)

    assert pool.routes["implement"][0].model == "deepseek/deepseek-v4.1-flash"
    assert not pool.routes["examine"][0].model.startswith("deepseek")
    assert pool.routes["read"][0].model == "openai/gpt-oss-120b"


def test_other_voter_seats_get_other_families_when_there_are_any():
    seats = ["implement", "implement_mimo", "implement_qwen"]

    pool = from_gateway(ENV, offered=OFFERED, seats=seats)
    firsts = {pool.routes[s][0].model.split("/")[0] for s in seats}
    alone = from_gateway(ENV, offered=["deepseek/deepseek-v4.1-flash"], seats=seats)

    assert len(firsts) == 3
    assert {alone.routes[s][0].model for s in seats} == {"deepseek/deepseek-v4.1-flash"}
    assert "plan_qwen" in pool.routes


def test_a_model_nobody_listed_still_counts_against_the_budget():
    pool = from_gateway(ENV, offered=["someone/new-model"])

    assert pool.routes["implement"][0].model == "someone/new-model"
    assert pool._cost(pool.routes["implement"][0], 1_000_000, 0) > 0


def test_a_long_listing_seats_preferred_families_not_the_first_in_the_alphabet():
    many = ["ai21/jamba-large", "amazon/nova-pro", *OFFERED, "zhipu/glm-5"]
    seats = ["implement", "implement_mimo", "implement_qwen"]

    pool = from_gateway(ENV, offered=many, seats=seats)

    assert [pool.routes[s][0].model for s in seats] == [
        "deepseek/deepseek-v4.1-flash", "qwen/qwen4-35b-a3b", "anthropic/claude-haiku-5-5",
    ]  # fmt: skip


def test_aliases_and_other_vendors_of_a_family_do_not_take_another_seat():
    many = ["~deepseek/deepseek-v4-flash-latest", "tngtech/deepseek-r1t2-chimera", "openai/gpt-oss-20b:batch",
            "xiaomi/mimo-v2.6-flash", *OFFERED]  # fmt: skip
    seats = ["implement", "implement_mimo", "implement_qwen"]

    pool = from_gateway(ENV, offered=many, seats=seats)

    assert [pool.routes[s][0].model for s in seats] == [
        "deepseek/deepseek-v4.1-flash", "xiaomi/mimo-v2.6-flash", "qwen/qwen4-35b-a3b",
    ]  # fmt: skip
    assert pool.routes["read"][0].model == "openai/gpt-oss-120b"


def test_each_model_reasons_as_much_as_it_does_on_the_routes_outside_the_sandbox():
    pool = from_gateway(ENV, offered=OFFERED)

    assert pool.routes["implement"][0].effort == "none"
    assert pool.routes["read"][0].effort is None
    assert pool.routes["discover_small"][0].effort == "low"
    assert pool.routes["examine"][0].model == "openai/gpt-oss-120b"
    assert pool.routes["examine"][0].effort is None


def test_a_listed_model_is_not_refused_for_costing_more_than_the_default_ceiling():
    pool = from_gateway({**ENV, "SIMHOURS_MODEL_OPENAI_BASE_URL": "https://openrouter.ai/api/v1"},
                        offered=["xiaomi/mimo-v2.6-flash"])  # fmt: skip

    assert pool.transports["gateway"].ceiling("xiaomi/mimo-v2.6-flash") == {
        "prompt": 0.14,
        "completion": 0.28,
    }


def test_the_cheap_qwen4_is_seated_never_qwen4_max():
    many = ["qwen/qwen4-max", "qwen/qwen4-max-thinking", *OFFERED]
    seats = ["implement", "implement_mimo", "implement_qwen"]

    pool = from_gateway(ENV, offered=many, seats=seats)

    used = {t.model for targets in pool.routes.values() for t in targets}
    assert "qwen/qwen4-35b-a3b" in used
    assert not {m for m in used if "max" in m}
