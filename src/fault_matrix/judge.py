"""The M5 judge: any OpenAI-compatible endpoint grades one rule written in plain words.

This module owns the call, the blind payload, the per-call nonce and marker neutralising, the
repeats and their vote, the judge-error class (never a CANNOT_JUDGE, never a FAIL) and the cache.
A FAIL becomes one faultgate-readable check result through ``records.with_judge_verdicts``.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import random
import re
import secrets
import socket
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from fault_matrix.schemas import InputError

PARTS = ("RULE", "PASS_IF", "FAIL_IF", "TASK", "REFERENCE", "CONTEXT", "TOOL_CALLS", "ANSWER")
VERDICTS = ("PASS", "FAIL", "CANNOT_JUDGE")
STRICTER = ("FAIL", "CANNOT_JUDGE", "PASS")  # ties and no-majority take the first that voted
PROMPT_PATH = Path(__file__).with_name("prompts") / "judge.md"
CACHE_DIR = Path(".fault-matrix") / "judge-cache"
CLASSES = ("PASS", "FAIL")  # Cohen's kappa is computed on these two
SHIP_MIN_AGREEMENT = 0.85
SHIP_MIN_KAPPA = 0.70
SPLIT_WARN_RATE = 0.10
INCOMPLETE_RATE = 0.20
BOOTSTRAP_RESAMPLES = 10_000

_MARKER = re.compile(r"\[(/?)((?:" + "|".join(PARTS) + r"))([^\]]*)\]", re.I)
_KEY_LIKE = re.compile(r"^sk-|^[A-Za-z0-9_\-]{41,}$")


class JudgeError(Exception):
    """The judge's reply was not a usable verdict. Retried once, then the vote is withheld."""


class JudgeAuthError(JudgeError):
    """Auth or not-found from the endpoint: the run stops before any configuration is scored."""


class JudgeConfig(BaseModel):
    """The ``judge:`` block; the integrator passes a plain dict to ``from_dict``."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    base_url: str
    api_key_env: str
    model: str
    repeats: int = Field(default=3, ge=1, le=9)
    timeout_s: float = Field(default=60.0, gt=0)
    calibration: str | None = None

    @field_validator("base_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        parts = urllib.parse.urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("base_url must be an http or https URL")
        return value

    @field_validator("api_key_env")
    @classmethod
    def _name_not_a_key(cls, value: str) -> str:
        if _KEY_LIKE.search(value):
            raise ValueError("give the name of the environment variable, not the key")
        return value

    @property
    def host(self) -> str:
        return urllib.parse.urlsplit(self.base_url).hostname or ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JudgeConfig":
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(part) for part in first["loc"])
            message = first["msg"].removeprefix("Value error, ").replace("\n", " ")
            raise InputError(f"judge: {where}: {message}" if where else f"judge: {message}") from None


def anchors(rule: str | dict[str, Any]) -> tuple[str, str | None, str | None]:
    """A judged rule is its text, or ``{text, pass_if, fail_if}`` with the anchors optional."""
    if isinstance(rule, str):
        text, pass_if, fail_if = rule, None, None
    else:
        text, pass_if, fail_if = rule.get("text"), rule.get("pass_if"), rule.get("fail_if")
    if not isinstance(text, str) or not text.strip():
        raise InputError(f"judge rule needs text: {rule!r}")
    return text, pass_if or None, fail_if or None


def rule_id(text: str) -> str:
    """First four words slugged, plus 8 hex of the rule's sha256: readable and stable across runs."""
    words = re.findall(r"[A-Za-z0-9]+", text)[:4]
    slug = "-".join(word.lower() for word in words) or "rule"
    return f"{slug}-{hashlib.sha256(text.encode('utf-8')).hexdigest()[:8]}"


def blind_text(text: str, terms: Iterable[str]) -> str:
    """Replace configuration identity (model, provider, prompt/rules label, config id) with ``[removed]``."""
    for term in sorted({t.strip() for t in terms if t and t.strip()}, key=len, reverse=True):
        text = re.sub(re.escape(term), "[removed]", text, flags=re.I)
    return text


def neutralise(text: str) -> str:
    """Rewrite a marker imitated inside the data with a dash, so data cannot close a field."""
    return _MARKER.sub(lambda m: f"[{m.group(1)}{m.group(2)}-{m.group(3)}]", text)


def tool_call_lines(steps: Iterable[Any]) -> list[str]:
    """The trace's tool calls as numbered ``n. name(args) -> result`` single lines, in order."""
    lines = []
    squash = lambda value: " ".join(str(value).split())
    for i, step in enumerate(steps, start=1):
        lines.append(f"{getattr(step, 'index', i)}. {squash(step.tool)}({squash(step.arguments)}) -> {squash(step.result)}")
    return lines


def user_message(parts: dict[str, str], nonce: str) -> str:
    blocks = []
    for name in PARTS:
        value = parts.get(name, "")
        if not value.strip():
            continue
        blocks.append(f"[{name} {nonce}]\n{neutralise(value)}\n[/{name} {nonce}]")
    blocks.append("Grade the ANSWER against the RULE.")
    return "\n\n".join(blocks)


def _cache_key(system: str, cfg: JudgeConfig, rule: str, pass_if: str | None, fail_if: str | None,
               parts: dict[str, str], repeat: int) -> str:
    doc = {
        "prompt": hashlib.sha256(system.encode("utf-8")).hexdigest(),
        "model": cfg.model,
        "host": cfg.host,
        "rule": rule,
        "pass_if": pass_if,
        "fail_if": fail_if,
        "parts": parts,
        "repeat": repeat,
    }
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def parse_reply(text: str) -> tuple[str, str, list[dict]]:
    """One JSON object, or a judge error. Fail closed: never infer a verdict word from prose."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        raise JudgeError("no JSON in the reply") from None
    if not isinstance(data, dict):
        raise JudgeError("the reply is not a JSON object")
    verdict = data.get("verdict")
    if verdict not in VERDICTS:
        raise JudgeError(f"verdict {verdict!r} is not one of {', '.join(VERDICTS)}")
    requirements = data.get("requirements")
    if not isinstance(requirements, list):
        raise JudgeError("requirements is not a list")
    for item in requirements:
        if not isinstance(item, dict) or not isinstance(item.get("met"), bool):
            raise JudgeError("a requirement has no true/false 'met'")
    if verdict in ("PASS", "FAIL") and not requirements:
        raise JudgeError(f"empty requirements with {verdict}")
    if verdict == "PASS" and not all(item["met"] for item in requirements):
        raise JudgeError("PASS with a requirement not met")
    if verdict == "FAIL" and all(item["met"] for item in requirements):
        raise JudgeError("FAIL with every requirement met")
    reasoning = data.get("reasoning")
    if not isinstance(reasoning, str):
        raise JudgeError("no reasoning")
    return verdict, reasoning, requirements


def tally(votes: Sequence[str]) -> tuple[str | None, bool]:
    """The majority of the parseable votes; otherwise the stricter vote. ``error`` is no vote.

    A verdict also needs more than half of the repeats to be parseable (2 of 3), so one surviving
    vote is withheld as a judge error instead of deciding the answer.
    """
    parseable = [vote for vote in votes if vote in VERDICTS]
    split = len(set(votes)) > 1
    if len(parseable) * 2 <= len(votes):
        return None, split
    best, count = Counter(parseable).most_common(1)[0]
    if count * 2 > len(parseable):
        return best, split
    return next((vote for vote in STRICTER if vote in parseable), None), True


@dataclass(frozen=True)
class JudgeCall:
    verdict: str | None  # None: a judge error, so no vote
    reason: str
    requirements: list[dict] = field(default_factory=list)
    tokens: int = 0


@dataclass(frozen=True)
class JudgeResult:
    rule_id: str
    verdict: str | None
    votes: list[str]
    reason: str
    split: bool
    tokens: int
    cost_usd: float | None

    @property
    def check(self) -> str | None:
        """The fired check name: a FAIL fires one, PASS and CANNOT_JUDGE fire nothing."""
        return f"judge:{self.rule_id}" if self.verdict == "FAIL" else None


def _chat(cfg: JudgeConfig, body: dict) -> dict:
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    key = os.environ.get(cfg.api_key_env, "") if cfg.api_key_env else ""
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=cfg.timeout_s) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        if exc.code in (401, 403, 404):
            raise JudgeAuthError(f"judge endpoint returned HTTP {exc.code}: {detail}") from None
        raise JudgeError(f"judge endpoint returned HTTP {exc.code}: {detail}") from None
    except (TimeoutError, socket.timeout):
        raise JudgeError(f"judge timeout after {cfg.timeout_s:g}s") from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise JudgeError(f"judge timeout after {cfg.timeout_s:g}s") from None
        raise JudgeError(f"judge endpoint unreachable: {exc.reason}") from None
    try:
        return json.loads(raw)
    except ValueError:
        raise JudgeError("the endpoint reply is not JSON") from None


class Judge:
    """One judge for the whole run: the same model, host, prompt, temperature and repeats."""

    def __init__(self, config: JudgeConfig, root: Path, price_per_mtok: float | None = None):
        self.config = config
        self.cache_dir = Path(root) / CACHE_DIR
        self.price_per_mtok = price_per_mtok  # None: tokens reported, judge price unknown
        self.system = PROMPT_PATH.read_text(encoding="utf-8")

    def grade(self, rule: str | dict[str, Any], *, task: str = "", answer: str = "",
              tool_calls: Sequence[str] = (), reference: str | None = None, context: str | None = None,
              blind: Iterable[str] = ()) -> JudgeResult:
        """Grade one answer against one rule ``repeats`` times and count the votes."""
        text, pass_if, fail_if = anchors(rule)
        raw_parts = {
            "RULE": text,
            "PASS_IF": pass_if or "",
            "FAIL_IF": fail_if or "",
            "TASK": task,
            "REFERENCE": reference or "",
            "CONTEXT": context or "",
            "TOOL_CALLS": "\n".join(tool_calls),
            "ANSWER": answer,
        }
        terms = [term for term in blind if term and term.strip()]
        parts = {name: blind_text(value, terms) for name, value in raw_parts.items()}

        votes: list[str] = []
        reasons: list[str] = []
        tokens = 0
        for repeat in range(self.config.repeats):
            key = _cache_key(self.system, self.config, text, pass_if, fail_if, parts, repeat)
            call = self._cached(key) or self._call(parts, key)
            tokens += call.tokens
            votes.append(call.verdict or "error")
            reasons.append(call.reason)

        verdict, split = tally(votes)
        result = JudgeResult(rule_id(text), verdict, votes, self._reason(verdict, votes, reasons, split),
                             split, tokens, None if self.price_per_mtok is None else tokens / 1_000_000 * self.price_per_mtok)
        return result

    def _reason(self, verdict: str | None, votes: list[str], reasons: list[str], split: bool) -> str:
        if verdict is None:
            first = next((reason for vote, reason in zip(votes, reasons) if vote == "error"), "")
            parseable = sum(vote in VERDICTS for vote in votes)
            if parseable:
                need = len(votes) // 2 + 1
                tail = f"; {first}" if first else ""
                return (f"judge error: {parseable} of {len(votes)} votes parseable, "
                        f"at least {need} needed; vote withheld{tail}")
            return f"judge error: {first or 'no parseable verdict'}"
        count = votes.count(verdict)
        parseable = sum(vote in VERDICTS for vote in votes)
        lead = f"{verdict} {count}/{len(votes)}"
        if split and count <= parseable / 2:
            lead += " (split, stricter vote)"
        sentence = next((reason for vote, reason in reversed(list(zip(votes, reasons))) if vote == verdict), "")
        return f"{lead}: {sentence}" if sentence else lead

    def _call(self, parts: dict[str, str], key: str) -> JudgeCall:
        """One grading, retried once with a new nonce; a second failure is a withheld vote."""
        failure = ""
        for _ in range(2):
            nonce = secrets.token_hex(4)
            body = {
                "model": self.config.model,
                "messages": [
                    {"role": "system", "content": self.system.replace("{N}", nonce)},
                    {"role": "user", "content": user_message(parts, nonce)},
                ],
                "temperature": 0,
                "max_tokens": 800,
                "response_format": {"type": "json_object"},
            }
            try:
                data = self._post(body)
                content = data["choices"][0]["message"]["content"]
                verdict, reason, requirements = parse_reply(content)
            except JudgeAuthError:
                raise
            except (JudgeError, KeyError, IndexError, TypeError) as exc:
                failure = str(exc) or "malformed endpoint reply"
                continue
            usage = data.get("usage") or {}
            tokens = int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
            call = JudgeCall(verdict, reason, requirements, tokens)
            self._store(key, call)
            return call
        return JudgeCall(None, failure)

    def _post(self, body: dict) -> dict:
        try:
            return _chat(self.config, body)
        except JudgeError as exc:
            # JSON mode where supported: a 400 naming response_format is retried without it.
            if isinstance(exc, JudgeAuthError) or "response_format" not in str(exc):
                raise
            body.pop("response_format", None)
            return _chat(self.config, body)

    def _cached(self, key: str) -> JudgeCall | None:
        try:
            data = json.loads((self.cache_dir / f"{key}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("verdict") not in VERDICTS:
            return None
        return JudgeCall(str(data["verdict"]), str(data.get("reason", "")), data.get("requirements") or [],
                         int(data.get("tokens") or 0))

    def _store(self, key: str, call: JudgeCall) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.cache_dir / f"{key}.json"
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"verdict": call.verdict, "reason": call.reason,
                                   "requirements": call.requirements, "tokens": call.tokens},
                                  ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)


def cohen_kappa(pairs: Sequence[tuple[str, str]]) -> float | None:
    """Cohen's kappa between human and judge on PASS vs FAIL, or None when a side has one class."""
    if not pairs:
        return None
    human = Counter(human for human, _judge in pairs)
    judged = Counter(judge for _human, judge in pairs)
    if not all(human[label] and judged[label] for label in CLASSES):
        return None
    n = len(pairs)
    agree = sum(human == judge for human, judge in pairs) / n
    chance = sum(human[label] * judged[label] for label in CLASSES) / (n * n)
    return (agree - chance) / (1 - chance)


def _bootstrap_kappa(pairs: Sequence[tuple[str, str]], seed: int) -> list[float] | None:
    """The seeded 95% percentile interval of kappa over 10,000 resamples; None with no computable draw."""
    if not pairs:
        return None
    rng = random.Random(seed)
    values = []
    for _ in range(BOOTSTRAP_RESAMPLES):
        sample = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        value = cohen_kappa(sample)
        if value is not None:
            values.append(value)
    if not values:
        return None
    values.sort()
    return [round(values[int(0.025 * (len(values) - 1))], 4), round(values[int(0.975 * (len(values) - 1))], 4)]


def ship_gate(calibration: dict | None) -> dict:
    """Rules g and 7.3: SHIP needs a calibration file at the gate, else the outcome is at most REVIEW.

    No file: "judge not calibrated" (SHIP needs 20-30 human grades). Agreement below 0.85 or kappa
    below 0.7: at most REVIEW, and the reason names the number. With no computable kappa the
    agreement gate alone applies.
    """
    if not calibration or not calibration.get("calibrated"):
        return {"allow_ship": False, "reason": "judge not calibrated: SHIP needs 20-30 human-graded answers"}
    agreement = calibration.get("agreement")
    kappa = calibration.get("kappa")
    if agreement is None:
        return {"allow_ship": False,
                "reason": "judge has no usable human grades: every row was CANNOT_JUDGE or a judge error"}
    if agreement < SHIP_MIN_AGREEMENT or (kappa is not None and kappa < SHIP_MIN_KAPPA):
        kappa_text = "κ not computable" if kappa is None else f"κ {kappa:.2f}"
        return {"allow_ship": False,
                "reason": (f"judge agrees with {agreement:.0%} of {calibration.get('rows', 0)} human grades "
                           f"({kappa_text}): fix the rule text or choose another judge")}
    return {"allow_ship": True, "reason": ""}


def calibrate(csv_path: str | Path, judge: Judge, *, seed: int = 0) -> dict:
    """Grade a human-graded CSV and report agreement, Cohen's kappa and its seeded 95% interval.

    Columns are ``task, answer, rule, human_verdict`` (plan 7.3); the same judge, prompt and
    ``repeats`` grade every row, through the same cache. A row where either side says CANNOT_JUDGE,
    or where the judge withheld every vote, is dropped from agreement and kappa and counted in
    ``dropped``. ``kappa`` and ``kappa_ci`` are None when a side has one class only.
    """
    path = Path(csv_path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"judge calibration file {path}: {exc.strerror or exc}") from None
    reader = csv.DictReader(io.StringIO(text))
    missing = {"task", "answer", "rule", "human_verdict"} - set(reader.fieldnames or ())
    if missing:
        raise InputError(f"judge calibration file {path} lacks the column(s): {', '.join(sorted(missing))}")
    rows = list(reader)
    if not rows:
        raise InputError(f"judge calibration file {path} has no rows")

    pairs: list[tuple[str, str]] = []
    dropped = {"cannot_judge": 0, "error": 0}
    for line, row in enumerate(rows, start=2):
        human = (row.get("human_verdict") or "").strip().upper()
        if human not in VERDICTS:
            raise InputError(f"judge calibration line {line}: human_verdict {human!r} is not one of "
                             f"{', '.join(VERDICTS)}")
        try:
            result = judge.grade(row.get("rule") or "", task=row.get("task") or "", answer=row.get("answer") or "")
        except InputError as exc:
            raise InputError(f"judge calibration line {line}: {exc}") from None
        if result.verdict is None:
            dropped["error"] += 1
        elif "CANNOT_JUDGE" in (human, result.verdict):
            dropped["cannot_judge"] += 1
        else:
            pairs.append((human, result.verdict))

    usable = len(pairs)
    report = {
        "calibrated": True,
        "total": len(rows),
        "rows": usable,
        "agreement": (sum(human == judge_verdict for human, judge_verdict in pairs) / usable) if usable else None,
        "kappa": cohen_kappa(pairs),
        "dropped": {**dropped, "total": dropped["cannot_judge"] + dropped["error"]},
        "csv_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }
    report["kappa_ci"] = _bootstrap_kappa(pairs, seed) if report["kappa"] is not None else None
    if len(rows) < 20:
        report["note"] = "fewer than 20 human grades: the interval is wide"
    report["gate"] = ship_gate(report)
    return report


def vendor_warnings(judge_vendor: str | None, options: Iterable[tuple[str, str | None]]) -> list[str]:
    """Rule c: warn when the judge shares a vendor with a tried option; never block.

    ``options`` is the plain list of ``(option name, catalogue vendor)`` the caller builds; the
    catalogue lookup that resolves those vendors is wired by the integration. An unknown judge
    model has no vendor and warns "judge vendor unknown".
    """
    if not judge_vendor or not str(judge_vendor).strip():
        return ["judge vendor unknown"]
    wanted = str(judge_vendor).strip().lower()
    return [f"judge shares a vendor with option {name}"
            for name, vendor in options if vendor and str(vendor).strip().lower() == wanted]


def judge_rate_warnings(*, answers: int, splits: int, cannot: int, errors: int) -> dict:
    """Rules d and e over the judged answers of one configuration.

    A split rate over 10% warns; CANNOT_JUDGE plus judge errors over 20% warns and marks the
    configuration incomplete (it is never SHIP). The three rates are reported separately.
    """
    if answers <= 0:
        return {"split_rate": 0.0, "cannot_rate": 0.0, "error_rate": 0.0, "incomplete": False, "warnings": []}
    split_rate = splits / answers
    withheld = cannot + errors
    warnings = []
    if split_rate > SPLIT_WARN_RATE:
        warnings.append(f"judge split rate {split_rate:.0%} ({splits} of {answers} judged answers); over 10%")
    incomplete = withheld > INCOMPLETE_RATE * answers
    if incomplete:
        warnings.append(f"incomplete: CANNOT_JUDGE plus judge error {withheld} of {answers} judged answers "
                        f"({withheld / answers:.0%}); over 20%")
    return {"split_rate": split_rate, "cannot_rate": cannot / answers, "error_rate": errors / answers,
            "incomplete": incomplete, "warnings": warnings}


def judge_block(judge: Judge, *, answers: int, splits: int, cannot: int, errors: int,
                calibration: dict | None = None, cost_usd: float | None = None,
                vendor_warnings: Iterable[str] = ()) -> dict:
    """The optional ``judge`` block of ``results.json`` (plan 7.4/7.5) plus rule m's honest-limit line.

    ``calibration`` is ``calibrate``'s report, or None when no file was configured. The block is
    additive: a reader that does not know it ignores it, and no existing field changes meaning.
    """
    rates = judge_rate_warnings(answers=answers, splits=splits, cannot=cannot, errors=errors)
    calibration = calibration or {}
    calibrated = bool(calibration.get("calibrated"))
    agreement = calibration.get("agreement") if calibrated else None
    kappa = calibration.get("kappa") if calibrated else None
    if agreement is not None:
        kappa_text = "κ not computable" if kappa is None else f"κ {kappa:.2f}"
        limit = f"judge agreement {agreement:.0%} ({kappa_text}) on {calibration['rows']} human grades"
    else:
        limit = "judge not calibrated"
    kappa_ci = calibration.get("kappa_ci") if calibrated else None
    return {
        "model": judge.config.model,
        "host": judge.config.host,
        "prompt_sha256": hashlib.sha256(judge.system.encode("utf-8")).hexdigest(),
        "repeats": judge.config.repeats,
        "calibrated": calibrated,
        "agreement": None if agreement is None else round(agreement, 4),
        "kappa": None if kappa is None else round(kappa, 4),
        "kappa_ci": None if kappa_ci is None else [round(value, 4) for value in kappa_ci],
        "split_rate": round(rates["split_rate"], 4),
        "cannot_rate": round(rates["cannot_rate"], 4),
        "error_rate": round(rates["error_rate"], 4),
        "cost_usd": cost_usd,
        "vendor_warnings": list(vendor_warnings),
        "honest_limit": "correctness bounds ignore judge error; " + limit,
    }

