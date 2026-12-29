"""The outside models, played by fakes. No test here opens a connection."""

import json
import subprocess

import pytest

from v2.duel import brains
from v2.duel.brains import CONFIG, ask, curl, free_models

ROUTER = CONFIG["services"]["openrouter"]
LISTING, CHAT = ROUTER["listing"], ROUTER["url"]
GROQ = CONFIG["services"]["groq"]["url"]
NVIDIA, FLINT = ROUTER["preferred"]
QWEN = CONFIG["services"]["groq"]["models"][0]


def said(data, model=None):
    text = data if isinstance(data, str) else json.dumps(data)
    return 200, json.dumps({"model": model, "choices": [{"message": {"content": text}}]})


BUSY = (429, '{"error": {"message": "rate limited"}}')


class Outside:
    """Every service at once. `free` is {model: (provider, uptime, status)}."""

    def __init__(self, free=None, groq=BUSY, answers=None):
        self.free, self.groq, self.answers = free, groq, answers or {}
        self.calls, self.waits = [], []

    def __call__(self, url, body, seconds):
        if body is None:
            return self._list(url)
        self.calls.append(body["model"])
        reply = self.groq if url == GROQ else self.answers.get(body["model"], BUSY)
        return reply.pop(0) if isinstance(reply, list) else reply

    def _list(self, url):
        if self.free is None:
            return 503, "down"
        if url == LISTING:
            free = dict(prompt="0", completion="0")
            paid = dict(prompt="0.000001", completion="0")
            return 200, json.dumps({"data": [
                *({"id": m, "pricing": free} for m in self.free),
                {"id": "big/paid", "pricing": paid},
                {"id": "sly/not-really:free", "pricing": paid},
                {"id": "sly/no-price:free"},
                {"id": "~nvidia/latest:free", "pricing": free},
                {"id": "paint/images:free", "pricing": free,
                 "architecture": {"output_modalities": ["image"]}},
            ]})
        model = url.removeprefix(LISTING + "/").removesuffix("/endpoints")
        entry = self.free[model]
        if entry == "broken":
            return 500, "oops"
        provider, uptime, status = entry
        return 200, json.dumps({"data": {"endpoints": [
            {"provider_name": provider, "uptime_last_30m": uptime, "status": status}]}})

    def ask(self, accepts=lambda d: "orders" in d):
        return ask("pincher", "play", accepts, transport=self, sleep=self.waits.append)


# --- which models -----------------------------------------------------------------


def test_preferred_first_then_the_most_available_one_provider_at_a_time():
    outside = Outside({
        "a/one:free": ("Alpha", 99, 0), "a/two:free": ("Alpha", 98, 0),
        "b/one:free": ("Beta", 60, 0), "c/one:free": ("Gamma", 97, 0),
        FLINT: ("Recursive", 80, 0), NVIDIA: ("Nvidia", 100, -2),
        "nvidia/other:free": ("Nvidia", 100, 0),
    })
    models, source = free_models(outside, ROUTER, 10)
    assert source == "listing"
    # Alpha's second and Nvidia's second only after every other provider had its turn.
    assert models == [NVIDIA, FLINT, "a/one:free", "c/one:free", "b/one:free",
                      "nvidia/other:free", "a/two:free"]


def test_a_model_that_is_down_is_left_out_even_when_preferred():
    outside = Outside({NVIDIA: ("Nvidia", 0, -5), FLINT: ("Recursive", None, 0),
                       "a/one:free": ("Alpha", 5, 0), "z/unclear:free": "broken"})
    models, _ = free_models(outside, ROUTER, 10)
    # Unknown availability is not "down": kept, but after the known ones.
    assert models == [FLINT, "a/one:free", "z/unclear:free"]


def test_nothing_that_costs_money_is_ever_tried():
    outside = Outside({"a/one:free": ("Alpha", 99, 0)})
    assert free_models(outside, ROUTER, 10)[0] == ["a/one:free"]
    assert all(m.endswith(":free") for m in ROUTER["preferred"] + ROUTER["fallback"])


@pytest.mark.parametrize("answer", [(503, "down"), (0, "timeout"), (200, "<html>"), (200, "[]"),
                                    (200, '{"data": []}'), (200, '{"data": [null]}')])
def test_the_written_list_serves_when_the_listing_fails(answer):
    models, source = free_models(lambda *a: answer, ROUTER, 3)
    assert (models, source) == (ROUTER["fallback"][:3], "fallback")


# --- asking --------------------------------------------------------------------------


def test_groq_comes_first_and_one_answer_is_enough():
    outside = Outside({}, groq=said({"orders": []}, "qwen"))
    answer = outside.ask()
    assert (answer.data, answer.service, answer.model) == ({"orders": []}, "groq", "qwen")
    assert len(outside.calls) == 1 and outside.waits == [] and answer.absent is None


def test_a_busy_model_passes_the_turn_to_the_next():
    outside = Outside({NVIDIA: ("Nvidia", 100, 0), FLINT: ("Recursive", 100, 0)},
                      answers={FLINT: said('Sure! {"orders": [1]} Good luck.')})
    answer = outside.ask()
    assert outside.calls == [QWEN, NVIDIA, FLINT]
    assert answer.data == {"orders": [1]} and answer.model == FLINT
    assert [a["ok"] for a in answer.attempts] == [False, False, True]
    assert answer.attempts[0]["status"] == 429 and answer.attempts[0]["why"] == "busy"


def test_one_second_pass_later_and_only_one():
    outside = Outside({NVIDIA: ("Nvidia", 100, 0)}, answers={NVIDIA: [BUSY, said({"orders": []})]})
    assert outside.ask().model == NVIDIA
    assert outside.waits == [CONFIG["second_pass_after_seconds"]]

    outside = Outside({NVIDIA: ("Nvidia", 100, 0)})
    answer = outside.ask()
    assert outside.calls == [QWEN, NVIDIA] * 2 and len(outside.waits) == 1
    assert answer.data is None and answer.absent == "none of its 2 models answered"
    assert [a["turn"] for a in answer.attempts] == [1, 1, 2, 2]


def test_when_everything_is_down_the_absence_is_recorded_with_every_attempt():
    outside = Outside(None, groq=(0, "could not connect"))
    answer = outside.ask()
    assert answer.absent == f"none of its {1 + len(ROUTER['fallback'])} models answered"
    assert {a["listed_by"] for a in answer.attempts} == {"config", "fallback"}
    json.dumps(answer.attempts)


@pytest.mark.parametrize("reply", [
    (200, "not json"), (200, "{}"), (200, '{"choices": []}'), said(""), said("no braces"),
    said("{broken"), said({"other": 1}), (200, '{"choices": [{"message": {"content": null}}]}'),
    (500, "{}"),
])
def test_an_unreadable_answer_counts_as_none(reply):
    outside = Outside({NVIDIA: ("Nvidia", 100, 0)}, groq=reply, answers={NVIDIA: said({"orders": []})})
    assert outside.ask().model == NVIDIA


def test_an_absurd_order_is_an_answer_and_is_not_asked_again():
    absurd = {"orders": [{"action": "BUY", "ticker": "NEM", "usd": 900, "stop": 106.52}]}
    outside = Outside({}, groq=said(absurd))
    assert outside.ask().data == absurd and len(outside.calls) == 1


def test_the_frenchie_asks_mistral_alone():
    urls = []
    ask("frenchie", "joue", lambda d: True, sleep=lambda s: None,
        transport=lambda url, body, s: urls.append(url) or BUSY)
    assert set(urls) == {CONFIG["services"]["mistral"]["url"]} and len(urls) == 2


# --- keys ---------------------------------------------------------------------------------


def test_no_authorization_header_is_ever_sent(monkeypatch):
    seen = []

    def fake_run(command, **kw):
        seen.append((command, kw["input"]))
        return subprocess.CompletedProcess(command, 0, '{"ok": 1}\n200', "")

    monkeypatch.setattr(brains.subprocess, "run", fake_run)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_" + "x" * 30)
    assert curl(GROQ, {"model": "m"}, 5) == (200, '{"ok": 1}')
    assert curl(LISTING, None, 5) == (200, '{"ok": 1}')
    sent = json.dumps(seen).lower()
    assert "authorization" not in sent and "bearer" not in sent and "gsk_" not in sent
    assert all(command[1] == "-q" for command, _ in seen)


def test_a_key_echoed_by_a_service_is_not_recorded():
    key = "gsk_" + "a1B2" * 8
    answer = Outside({}, groq=(401, f"bad key {key} in Bearer abcdef")).ask()
    assert key not in json.dumps(answer.attempts) and "abcdef" not in json.dumps(answer.attempts)
