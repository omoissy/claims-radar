import datetime as dt

from claims_radar.ingest.dol_releases import archive_url, parse_release_text

TEXT = """
                          Advance State Claims - Not Seasonally Adjusted

                         Initial Claims Filed During Week Ended September 23   Insured Unemployment For Week Ended September 16
STATE                     Advance              Prior Wk          Change          Advance               Prior Wk         Change
FloridaI                   18,212                10,052            8,160           42,783               43,730              -947
Maryland                    2,232                 2,194               38           21,273               20,445               828
Puerto Rico*I               2,248                 2,416             -168           27,530               28,814             -1,284
Rhode Island                1,158                 1,430             -272           13,034               13,034
US Total                  267,137                263,423             3,714    2,051,865               2,009,875             41,990

Note: Advance claims are not directly comparable to claims reported in prior weeks.
*Denotes OUI staff estimate.
I
 Affected by Hurricane Irma.
"""


def test_parse_markers_and_blank_change():
    rows = parse_release_text(TEXT, dt.date(2017, 9, 28), "u")
    adv = {(r.state, r.metric): r for r in rows if r.source_table == "advance_state_claims"}
    assert adv[("MD", "initial_claims")].value == 2232
    assert adv[("MD", "initial_claims")].week_ending == dt.date(2017, 9, 23)
    assert adv[("MD", "continued_claims")].week_ending == dt.date(2017, 9, 16)
    assert adv[("FL", "initial_claims")].event_note == "Affected by Hurricane Irma"
    assert adv[("FL", "initial_claims")].status == "advance"
    pr = adv[("PR", "initial_claims")]
    assert pr.status == "estimated" and pr.estimate_note == "OUI staff estimate"
    assert adv[("RI", "continued_claims")].value == 13034          # blank change column
    prior = [r for r in rows if r.state == "MD" and r.status == "revised" and r.metric == "initial_claims"]
    assert prior[0].value == 2194 and prior[0].week_ending == dt.date(2017, 9, 16)


def test_archive_url():
    assert archive_url(dt.date(2026, 12, 10)) == "https://oui.doleta.gov/press/2026/121026.pdf"
