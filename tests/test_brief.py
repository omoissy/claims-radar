import pandas as pd

from claims_radar.brief import Sentence, build_facts, model_brief, template_brief, verify
from claims_radar.context import NO_EVIDENCE, TAG_UNEXPLAINED, Context, ContextRecord

ROW = dict(state="MD", week_ending=pd.Timestamp("2026-12-05"), release_date=pd.Timestamp("2026-12-10"),
           value=2232.0, status="advance", rs_expected=2210.4, rs_z=0.1, excess=21.6, excess_per_100k=0.8,
           prev_revised=2194.0, cw_value=21273.0, cw_z=0.4, division_median_z=0.5, division="South Atlantic",
           dq_flags="")
URL = "https://oui.doleta.gov/press/2026/121026.pdf"


def make(ctx=None, row=ROW):
    ctx = ctx or Context()
    facts = build_facts(row, ctx, URL)
    b = template_brief(row, facts, [TAG_UNEXPLAINED])
    return b, {f.id: f for f in facts}


def test_template_brief_verifies_and_says_no_evidence():
    b, fd = make()
    v = verify(b, fd)
    assert v.ok, v.problems
    assert "2,232" in b.text() and NO_EVIDENCE in b.text()


def test_changed_number_is_rejected():
    b, fd = make()
    b.sentences[0].text = b.sentences[0].text.replace("2,232", "2,332")
    assert not verify(b, fd).ok


def test_number_without_citation_is_rejected():
    b, fd = make()
    b.sentences.append(Sentence("That is a 340% spike.", []))
    v = verify(b, fd)
    assert not v.ok and any("340%" in p for p in v.problems)


def test_wrong_week_fact_is_rejected():
    b, fd = make()
    other = dict(ROW, week_ending=pd.Timestamp("2026-11-28"))
    b2, fd2 = make(row=other)
    b.sentences[0].fact_ids.append(next(iter(fd2)))
    assert not verify(b, {**fd, **fd2}).ok


def test_causal_language_rejected_without_attribution():
    b, fd = make()
    b.sentences.append(Sentence("The rise was caused by layoffs.", []))
    assert not verify(b, fd).ok


def test_causal_language_allowed_only_for_source_attribution():
    ctx = Context([ContextRecord("dol_release_note", "DOL release footnote: Affected by Hurricane Irma", URL, None)])
    b, fd = make(ctx)
    cid = [k for k, f in fd.items() if f.kind == "context:dol_release_note"][0]
    b.sentences.append(Sentence("DOL lists this state as affected by Hurricane Irma.", [cid]))
    assert verify(b, fd).ok
    b.sentences.append(Sentence("Claims rose due to hurricane damage and layoffs.", [cid]))
    assert not verify(b, fd).ok


def test_other_state_and_accusatory_terms_rejected():
    b, fd = make()
    b.sentences.append(Sentence("Virginia stayed flat.", []))
    assert not verify(b, fd).ok
    b2, fd2 = make()
    b2.sentences.append(Sentence("This looks like a scam wave.", []))
    assert not verify(b2, fd2).ok


def test_model_mode_fails_closed():
    b, _ = make()
    facts = build_facts(ROW, Context(), URL)
    bad_outputs = [
        "not json at all",
        '{"fact_ids": ["MD-2026-12-05-F1"], "headline": "Claims jumped 340% due to layoffs"}',
        '{"fact_ids": ["XX-1999-01-01-F9"], "headline": "Maryland claims are steady"}',
    ]
    for out in bad_outputs:
        brief, info = model_brief(ROW, facts, [TAG_UNEXPLAINED], lambda _: out)
        assert brief.mode == "template" and info["fallback"]
    good = '{"fact_ids": ["MD-2026-12-05-F1", "MD-2026-12-05-F5"], "headline": "Maryland claims look steady this week"}'
    brief, info = model_brief(ROW, facts, [TAG_UNEXPLAINED], lambda _: good)
    assert brief.mode == "model" and not info["fallback"]
