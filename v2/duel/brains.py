"""Asks the outside models that play The Frenchie and The Penny-Pincher.

No key is ever handled here. The cloud session's proxy adds the Authorization
header, so this module sends none, as in the trial of 28 December 2026.

Models are tried one after another. Any failure (429 busy, an error, an answer
that is not the JSON asked for) moves on to the next one. When all have failed,
one second pass is made later. Then the character sits the session out, and
every attempt is recorded so that the page can say why.

`accepts` must only check that an answer can be read. It must not look at
whether the orders are any good: an absurd order is the character's own, and the
engine refuses it in public.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONFIG = json.loads((Path(__file__).resolve().parents[1] / "config.json").read_text("utf-8"))

#: (url, JSON body or None for a GET, seconds) -> (HTTP status, 0 if none; body)
Transport = Callable[[str, dict | None, int], tuple[int, str]]

#: Anything shaped like a key: the known prefixes, whatever follows a word such as
#: "api_key" or "token", and any unbroken run of 32 letters and digits (Mistral's).
_KEYS = re.compile(
    r"\b(?:gsk_|sk-)[A-Za-z0-9_-]{8,}"
    r"|bearer\s+\S+"
    r"|(?:api[_-]?key|secret|token|password|authorization)[\"']?\s*[:=]\s*\S+"
    r"|[A-Za-z0-9]{32,}",
    re.I,
)


def _hide_keys(text: str) -> str:
    """Hide first, cut to length afterwards: half a key is still a leak."""
    return _KEYS.sub("[key removed]", text)


def curl(url: str, body: dict | None, seconds: int) -> tuple[int, str]:
    """curl rather than urllib: it is what the trial proved behind the proxy.
    `-q` ignores the user's own curl settings, which could add a header."""
    command = ["curl", "-q", "-sS", "--max-time", str(seconds), "-w", "\n%{http_code}", url]
    if body is not None:
        command += ["-H", "Content-Type: application/json", "--data-binary", "@-"]
    try:
        done = subprocess.run(
            command, input=json.dumps(body) if body is not None else "",
            capture_output=True, encoding="utf-8", errors="replace", timeout=seconds + 10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 0, str(exc)
    text, _, code = done.stdout.rpartition("\n")
    status = int(code) if code.isdigit() else 0
    return status, text or done.stderr


@dataclass
class Answer:
    """`data` is None when nobody answered: the character sits out."""

    data: Any = None
    service: str | None = None
    model: str | None = None
    attempts: list[dict] = field(default_factory=list)

    @property
    def absent(self) -> str | None:
        if self.data is not None:
            return None
        models = len({(a["service"], a["model"]) for a in self.attempts})
        return f"none of its {models} models answered"


def parse_json(text: str) -> Any:
    """The JSON object in an answer, even with words around it. Some models print
    their thoughts first, between two marks, and those may hold brackets."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in the answer")
    return json.loads(text[start : end + 1], strict=False)


def _content(raw: str) -> tuple[str, str | None]:
    reply = json.loads(raw)
    text = reply["choices"][0]["message"]["content"]
    if isinstance(text, list):  # some services answer in parts
        text = "".join(p.get("text") or "" for p in text if isinstance(p, dict))
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty answer")
    return text, reply.get("model")


# --- which free models ----------------------------------------------------------


def _is_free(model: Any) -> bool:
    if not isinstance(model, dict):
        return False
    id_, price = model.get("id"), model.get("pricing")
    if not isinstance(id_, str) or not id_.endswith(":free") or id_.startswith("~"):
        return False  # "~" marks an alias of a model listed under its own name
    if not isinstance(price, dict) or not {"prompt", "completion"} <= set(price):
        return False
    try:
        costs = [float(p) for p in price.values() if isinstance(p, (str, int, float))]
    except ValueError:
        return False
    outputs = (model.get("architecture") or {}).get("output_modalities") or ["text"]
    return not any(costs) and "text" in outputs


def _health(raw: str) -> tuple[float, str] | None:
    """(availability of the best endpoint, its provider), or None if it is down.

    `uptime_last_30m` decides. The `status` code only breaks ties: a model the
    trial got answers from is listed with a negative one. Unknown uptime ranks
    after every known one above zero.
    """
    best = None
    for e in json.loads(raw)["data"]["endpoints"]:
        up = e.get("uptime_last_30m")
        if up == 0:
            continue
        rank = (float(up) if up is not None else 0.0, e.get("status") or 0)
        if best is None or rank > best[0]:
            best = (rank, str(e.get("provider_name")))
    return (best[0][0] + best[0][1] / 1000, best[1]) if best else None


def free_models(get: Transport, service: dict, limit: int, seconds: int = 20) -> tuple[list[str], str]:
    """Models to try, in order, and where the list came from ("listing" or "fallback").

    Preferred models come first when they are up. The others follow by
    availability, one per provider before a second from the same one, because a
    busy provider is usually busy for all its models.
    """
    try:
        status, raw = get(service["listing"], None, seconds)
        if status != 200:
            raise ValueError(f"listing answered {status}")
        listed = [m["id"] for m in json.loads(raw)["data"] if _is_free(m)]
        up: dict[str, tuple[float, str]] = {}
        for id_ in listed:
            try:
                status, raw = get(f"{service['listing']}/{id_}/endpoints", None, seconds)
                health = _health(raw) if status == 200 else (0.0, id_.split("/")[0])
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                health = (0.0, id_.split("/")[0])  # unknown is not down
            if health:
                up[id_] = health
        if not up:
            raise ValueError("no free model is up")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return service["fallback"][:limit], "fallback"

    chosen = [m for m in service["preferred"] if m in up]
    used = {p: [up[m][1] for m in chosen].count(p) for p in {v[1] for v in up.values()}}
    rest = sorted((m for m in up if m not in chosen), key=lambda m: -up[m][0])
    while rest and len(chosen) < limit:
        fewest = min(used[up[m][1]] for m in rest)
        pick = next(m for m in rest if used[up[m][1]] == fewest)
        rest.remove(pick)
        chosen.append(pick)
        used[up[pick][1]] += 1
    return chosen[:limit], "listing"


# --- asking ----------------------------------------------------------------------


def ask(
    character: str,
    prompt: str,
    accepts: Callable[[Any], bool],
    transport: Transport = curl,
    sleep: Callable[[float], None] = time.sleep,
    config: dict = CONFIG,
    passes: tuple[int, ...] = (1, 2),
) -> Answer:
    """The first readable answer for `character`, or an `Answer` without data.

    A session gives one pass at a time (`passes`): it waits for the second one itself,
    since a command cannot last longer than ten minutes in the cloud."""
    result, lists = Answer(), {}
    for attempt in passes:
        if attempt == 2 and 1 in passes:
            sleep(config["second_pass_after_seconds"])
        for name in config["brains"][character]:
            service = config["services"][name]
            if name not in lists or lists[name][1] == "fallback":
                lists[name] = (
                    free_models(transport, service, config["max_models_per_service"])
                    if "listing" in service
                    else (service["models"], "config")
                )
            models, source = lists[name]
            for model in models:
                note = dict(service=name, model=model, listed_by=source, turn=attempt)
                body = dict(
                    model=model,
                    max_tokens=service.get("max_tokens", config["max_tokens"]),
                    messages=[dict(role="user", content=prompt)],
                )
                status, raw = transport(service["url"], body, config["timeout_seconds"])
                note["status"] = status
                try:
                    if status != 200:
                        raise ValueError("busy" if status == 429 else f"error: {_hide_keys(raw)[:200]}")
                    text, answered_by = _content(raw)
                    data = parse_json(text)
                    if not accepts(data):
                        raise ValueError("not the answer asked for")
                except (ValueError, KeyError, IndexError, TypeError, AttributeError,
                        RecursionError) as exc:
                    why = _hide_keys(str(exc))
                    result.attempts.append({**note, "ok": False, "why": why[:200]})
                    continue
                result.attempts.append({**note, "ok": True})
                result.data, result.service = data, name
                result.model = answered_by or model
                return result
    return result
