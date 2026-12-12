"""Auditable briefs: facts in, verified sentences out.

Every number in a brief comes from a Fact computed in Python. A brief is a list
of sentences, each listing the fact IDs it uses. The verifier rejects a brief if

* a fact ID is unknown or belongs to another state, week or release;
* a number, date or percentage in the text is not a rendered value of a fact
  the sentence cites;
* the text names a different state;
* it uses causal language ("caused by", "due to", ...) without citing a source
  record that itself makes that attribution;
* it uses an accusatory term (listed in config/blocked_terms.txt).

Optional model mode: a small open model (default Qwen2.5-0.5B-Instruct, run
locally on CPU) only picks which fact IDs to explain and writes a short
headline with no numbers. Templates insert every number. If the model output
fails verification, the brief falls back to the deterministic template.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .context import NO_EVIDENCE, Context, TAG_DISASTER, TAG_LAYOFF, TAG_REPORTING, TAG_UNEXPLAINED
from .geo import STATE_NAMES

CAUSAL = re.compile(r"\b(caused by|due to|because of|driven by|result(?:ed)? of|resulting from|"
                    r"led to|triggered by|attributable to|owing to|stems? from)\b", re.I)
# Accusatory wording is not allowed in public output; a weekly count cannot show intent.
BLOCKED_TERMS_PATH = Path(__file__).resolve().parents[2] / "config" / "blocked_terms.txt"


def load_blocked_terms(path: Path = BLOCKED_TERMS_PATH) -> re.Pattern:
    """Compile the blocked-term patterns listed in config/blocked_terms.txt."""
    terms = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    if not terms:
        raise ValueError(f"no blocked terms listed in {path}")
    return re.compile(r"\b(" + "|".join(f"(?:{t})" for t in terms) + r")\b", re.I)


BANNED_TERMS = load_blocked_terms()
NUM = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?%?")
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")

NEXT_CHECK = {
    TAG_REPORTING: "Next check: the revised figure in next week's release and the state's own notices.",
    TAG_DISASTER: "Next check: FEMA designated areas and the state's comment in next week's release.",
    TAG_LAYOFF: "Next check: WARN notices and next week's continued claims.",
    TAG_UNEXPLAINED: "Next check: ask the state agency for a comment and watch next week's revision.",
}


@dataclass
class Fact:
    id: str
    kind: str
    state: str
    week_ending: str
    release_date: str
    value: float | None
    unit: str
    text: str                 # rendered, with the number formatted
    source_url: str
    attributes_cause: bool = False


@dataclass
class Sentence:
    text: str
    fact_ids: list[str] = field(default_factory=list)


@dataclass
class Brief:
    state: str
    week_ending: str
    release_date: str
    sentences: list[Sentence]
    mode: str = "template"
    tags: list[str] = field(default_factory=list)

    def text(self) -> str:
        return " ".join(s.text for s in self.sentences)


def fmt_int(v: float) -> str:
    return f"{int(round(v)):,}"


def fmt_signed(v: float) -> str:
    return f"{int(round(v)):+,}"


def build_facts(row: dict, ctx: Context, release_url: str) -> list[Fact]:
    st, wk, rd = row["state"], str(pd.Timestamp(row["week_ending"]).date()), str(pd.Timestamp(row["release_date"]).date())
    mk = lambda i, kind, v, unit, text, url=release_url, cause=False: Fact(  # noqa: E731
        f"{st}-{wk}-{i}", kind, st, wk, rd, v, unit, text, url, cause)
    facts = []
    if row.get("value") is not None:
        label = "advance" if row["status"] == "advance" else row["status"]
        facts.append(mk("F1", "value", row["value"], "claims",
                        f"{fmt_int(row['value'])} initial claims ({label})"))
    else:
        facts.append(mk("F1", "value", None, "claims", "no advance initial-claims figure (missing)"))
    if row.get("rs_expected") is not None and pd.notna(row.get("rs_expected")):
        facts.append(mk("F2", "expected", row["rs_expected"], "claims",
                        f"about {fmt_int(row['rs_expected'])} expected"))
        facts.append(mk("F3", "robust_z", row["rs_z"], "z", f"robust z {row['rs_z']:.1f}"))
        if row.get("excess") is not None and pd.notna(row.get("excess")):
            per = row.get("excess_per_100k")
            per_txt = f" ({per:+.0f} per 100k covered workers)" if per is not None and pd.notna(per) else ""
            facts.append(mk("F4", "excess", row["excess"], "claims",
                            f"{fmt_signed(row['excess'])} claims versus expected{per_txt}"))
    if row.get("prev_revised") is not None and pd.notna(row.get("prev_revised")):
        facts.append(mk("F5", "prev_revised", row["prev_revised"], "claims",
                        f"{fmt_int(row['prev_revised'])} in the prior week (revised; reported on a "
                        f"different basis, so not directly comparable)"))
    if row.get("cw_value") is not None and pd.notna(row.get("cw_value")):
        z = row.get("cw_z")
        ztxt = f", robust z {z:.1f}" if z is not None and pd.notna(z) else ""
        facts.append(mk("F6", "continued", row["cw_value"], "claims",
                        f"{fmt_int(row['cw_value'])} continued claims for the week before{ztxt}"))
    dmz = row.get("division_median_z")
    if dmz is not None and pd.notna(dmz):
        facts.append(mk("F7", "division", dmz, "z", f"other states in the {row.get('division')} division at "
                        f"median robust z {dmz:.1f}"))
    for k, flag in enumerate(filter(None, str(row.get("dq_flags") or "").split(","))):
        facts.append(mk(f"D{k + 1}", "data_quality", None, "", DQ_TEXT.get(flag, flag)))
    for k, rec in enumerate(ctx.records):
        cause = rec.kind == "dol_release_note"
        facts.append(mk(f"C{k + 1}", f"context:{rec.kind}", None, "",
                        f"{rec.title}" + (f" ({rec.detail})" if rec.detail and rec.kind != "state_comment"
                                          else (f": {rec.detail}" if rec.detail else "")),
                        rec.url, cause))
    return facts


DQ_TEXT = {
    "missing": "the state is missing from this release's advance table",
    "estimated": "the advance figure is marked as an estimate in the release",
    "large_revision": "last week's advance figure was revised by 25% or more",
    "repeat_of_prior_week": "the advance figure exactly repeats the prior week's revised figure",
    "cw_repeat_of_prior_week": "continued claims exactly repeat the prior week",
}


def template_brief(row: dict, facts: list[Fact], tags: list[str]) -> Brief:
    by = {f.id.rsplit("-", 1)[-1]: f for f in facts}
    st, wk, rd = facts[0].state, facts[0].week_ending, facts[0].release_date
    name = STATE_NAMES.get(st, st)
    s = []
    moved = [f"What moved? {name}, week ending {wk} (DOL release {rd}): {by['F1'].text}"]
    ids = [by["F1"].id]
    for k in ("F2", "F3", "F4"):
        if k in by:
            moved.append(by[k].text)
            ids.append(by[k].id)
    s.append(Sentence("; ".join(moved) + ".", ids))
    if "F5" in by:
        s.append(Sentence(f"Prior week: {by['F5'].text}.", [by["F5"].id]))
    extra = [by[k] for k in ("F6", "F7") if k in by]
    if extra:
        s.append(Sentence("Also: " + "; ".join(f.text for f in extra) + ".", [f.id for f in extra]))
    dq = [f for f in facts if f.kind == "data_quality"]
    if dq:
        s.append(Sentence("Data quality: " + "; ".join(f.text for f in dq) + ".", [f.id for f in dq]))
    ctx = [f for f in facts if f.kind.startswith("context:")]
    if ctx:
        s.append(Sentence("What do we know? Context, not cause: " + " | ".join(f.text for f in ctx) + ".",
                          [f.id for f in ctx]))
    else:
        s.append(Sentence("What do we know? " + NO_EVIDENCE, []))
    s.append(Sentence("Tags: " + "; ".join(tags) + ". " + NEXT_CHECK[tags[0]], []))
    return Brief(st, wk, rd, s, "template", tags)


# --------------------------------------------------------------------------- verifier
@dataclass
class Verdict:
    ok: bool
    problems: list[str]


def _allowed_tokens(facts: list[Fact]) -> set[str]:
    toks = set()
    for f in facts:
        toks.update(NUM.findall(f.text))
        toks.update(DATE.findall(f.text))
        toks.update({f.week_ending, f.release_date})
    return {t.lstrip("+") for t in toks}


def verify(brief: Brief, facts: dict[str, Fact]) -> Verdict:
    problems = []
    other_states = {n for s, n in STATE_NAMES.items() if s != brief.state}
    own = STATE_NAMES.get(brief.state, brief.state)
    for i, s in enumerate(brief.sentences):
        cited = []
        for fid in s.fact_ids:
            f = facts.get(fid)
            if f is None:
                problems.append(f"s{i}: unknown fact {fid}")
                continue
            if (f.state, f.week_ending, f.release_date) != (brief.state, brief.week_ending, brief.release_date):
                problems.append(f"s{i}: fact {fid} is for another state/week/release")
                continue
            cited.append(f)
        header = {brief.week_ending, brief.release_date}
        allowed = _allowed_tokens(cited) | header
        # literal source text quoted inside context facts is allowed verbatim
        text = s.text
        for f in cited:
            text = text.replace(f.text, " ")
        for tok in DATE.findall(text):
            if tok not in allowed:
                problems.append(f"s{i}: date {tok} not in cited facts")
        text_nodates = DATE.sub(" ", text)
        for tok in NUM.findall(text_nodates):
            if tok.lstrip("+") not in allowed:
                problems.append(f"s{i}: number {tok} not in cited facts")
        scrub = s.text.replace(own, " ")
        for f in cited:
            scrub = scrub.replace(f.text, " ")
        for n in other_states:
            if re.search(r"\b" + re.escape(n) + r"\b", scrub) and not (n == "Virginia" and "West Virginia" == own):
                problems.append(f"s{i}: mentions another state ({n})")
        for m in CAUSAL.finditer(scrub):
            # allowed only when the words after the phrase repeat an attribution
            # that a cited source makes itself (e.g. DOL: "Affected by Hurricane Irma")
            tail = re.split(r"[.;|,]", scrub[m.end():], maxsplit=1)[0].strip().lower().split()
            target = " ".join(tail[:2])
            if not target or not any(f.attributes_cause and target in f.text.lower() for f in cited):
                problems.append(f"s{i}: causal language without a source that makes the attribution")
        if BANNED_TERMS.search(scrub):
            problems.append(f"s{i}: accusatory term")
    return Verdict(not problems, problems)


# --------------------------------------------------------------------------- model mode
PROMPT = """You help a state unemployment-insurance analyst. Pick the 2-4 most important fact IDs
below for a short note, and write ONE headline sentence of at most 20 words that
contains NO numbers and NO dates and does not claim any cause. Coinciding events
are context, not causes. Reply with JSON only: {{"fact_ids": [...], "headline": "..."}}

State: {state}. Week ending: {week}. Tags: {tags}.
Facts:
{facts}
"""


class ModelWriter:
    """Optional local model. Needs: pip install -e '.[llm]'."""

    def __init__(self, model_id: str = "Qwen/Qwen2.5-0.5B-Instruct", max_new_tokens: int = 120):
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.model_id = model_id
        self.tok = AutoTokenizer.from_pretrained(model_id)
        self.model = AutoModelForCausalLM.from_pretrained(model_id)
        self.max_new_tokens = max_new_tokens

    def __call__(self, brief_inputs: dict) -> str:
        msgs = [{"role": "user", "content": PROMPT.format(**brief_inputs)}]
        ids = self.tok.apply_chat_template(msgs, add_generation_prompt=True, return_tensors="pt")
        if not hasattr(ids, "shape"):          # newer transformers return a dict-like batch
            ids = ids["input_ids"]
        out = self.model.generate(ids, max_new_tokens=self.max_new_tokens, do_sample=False)
        return self.tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True)


def model_brief(row: dict, facts: list[Fact], tags: list[str], writer) -> tuple[Brief, dict]:
    """Ask the model for fact IDs + headline; verify; fall back to template on any failure."""
    base = template_brief(row, facts, tags)
    fdict = {f.id: f for f in facts}
    listing = "\n".join(f"{f.id}: {f.text}" for f in facts)
    raw = writer(dict(state=STATE_NAMES.get(base.state, base.state), week=base.week_ending,
                      tags="; ".join(tags), facts=listing))
    info = {"raw": raw, "parsed": False, "fallback": True, "problems": []}
    try:
        m = re.search(r"\{.*\}", raw, re.S)
        obj = json.loads(m.group(0)) if m else {}
        ids = [i for i in obj.get("fact_ids", []) if isinstance(i, str)]
        headline = str(obj.get("headline", "")).strip()
        info["parsed"] = bool(headline)
    except (json.JSONDecodeError, AttributeError):
        ids, headline = [], ""
    info["unsupported_numbers"] = len(NUM.findall(DATE.sub(" ", headline))) + len(DATE.findall(headline))
    if not headline:
        info["problems"] = ["unparseable model output"]
        return base, info
    selected = [fdict[i] for i in ids if i in fdict]
    cand = Brief(base.state, base.week_ending, base.release_date,
                 [Sentence(headline, [])] + [Sentence(f"Key fact: {f.text}.", [f.id]) for f in selected]
                 + base.sentences, "model", tags)
    # unknown IDs are a verification failure, not silently dropped
    bad_ids = [i for i in ids if i not in fdict]
    v = verify(cand, fdict)
    problems = v.problems + [f"unknown fact {i}" for i in bad_ids]
    info["problems"] = problems
    if problems:
        return base, info
    info["fallback"] = False
    return cand, info
