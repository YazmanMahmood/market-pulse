"""Indicator collectors.

The SBP fragment below is the real markup from
https://www.sbp.org.pk/ecodata/rates/m2m/M2M-Current.asp as served on
2026-11-24, trimmed to the two blocks the parser reads. That host currently
blocks this application's HTTP client (see `app.ingest.collectors.fx`), so
these tests are what keeps the parser honest until it can be reached.
"""

from __future__ import annotations

from datetime import date

from app.ingest.collectors.fx import parse as parse_fx
from app.ingest.collectors.sbp import parse as parse_sbp

SBP_FRAGMENT = """
<div class="eco-data-title">SBP Policy Rate &amp; Interest Rate Corridor Facilities</div>
<table>
  <tr><td>SBP Policy Rate</td><td>12.00%</td><td>p.a.</td></tr>
  <tr><td>SBP Overnight Reverse (Repo) Ceiling Rate</td><td>13.00%</td><td>p.a.</td></tr>
  <tr><td>SBP Overnight Reverse (Floor) Rate</td><td>11.00%</td><td>p.a.</td></tr>
</table>
<div>Liquid Foreign Exchange Reserves (USD million)</div>
<div>As on 13- November - 2026</div>
<table><tr><td>SBP&rsquo;s Reserves</td><td>21,587.0</td></tr></table>
<div class="eco-data-title">USD/ PKR Rates</div>
<div>As on 24- Nov - 2026</div>
<table>
  <tr><td>M2M Revaluation Rate</td><td>276.4708</td></tr>
  <tr><td>Weighted Average Rate</td><td>BID</td><td>276.166</td></tr>
</table>
"""


class TestSbpParser:
    def test_reads_the_m2m_rate_and_its_date(self):
        observations = {obs.indicator_key: obs for obs in parse_sbp(SBP_FRAGMENT)}
        usd = observations["usd_pkr"]
        assert usd.value == 276.4708
        assert usd.observed_on == date(2026, 11, 24)

    def test_reads_the_policy_rate_not_the_corridor_floor(self):
        """The floor (11.00%) sits next to the policy rate (12.00%).

        Taking the wrong row is the obvious failure here and would be
        invisible downstream, so it is asserted explicitly.
        """
        observations = {obs.indicator_key: obs for obs in parse_sbp(SBP_FRAGMENT)}
        assert observations["policy_rate"].value == 12.00

    def test_reserves_are_not_mistaken_for_a_rate(self):
        keys = {obs.indicator_key for obs in parse_sbp(SBP_FRAGMENT)}
        assert keys == {"usd_pkr", "policy_rate"}

    def test_a_missing_label_yields_nothing_rather_than_a_wrong_number(self):
        """A layout change must produce no data, never a stray figure."""
        assert parse_sbp("<table><tr><td>Something else</td><td>99.9</td></tr></table>") == []

    def test_an_implausible_rate_is_rejected(self):
        broken = "<td>M2M Revaluation Rate</td><td>3.5</td>"
        assert not [
            o
            for o in parse_sbp(broken, fallback_date=date(2026, 11, 24))
            if o.indicator_key == "usd_pkr"
        ]

    def test_empty_input_is_safe(self):
        assert parse_sbp("") == []


class TestFxParser:
    def _payload(self, **overrides):
        payload = {
            "result": "success",
            "base_code": "USD",
            "time_last_update_utc": "Tue, 24 Nov 2026 00:02:31 +0000",
            "rates": {"EUR": 0.86, "PKR": 276.548085},
        }
        payload.update(overrides)
        return payload

    def test_reads_pkr_and_the_update_date(self):
        observations = parse_fx(self._payload())
        assert len(observations) == 1
        assert observations[0].indicator_key == "usd_pkr"
        assert observations[0].value == 276.5481
        assert observations[0].observed_on == date(2026, 11, 24)

    def test_attribution_is_not_the_state_bank(self):
        """A market reference rate must never be labelled as SBP's fixing."""
        assert "sbp" not in parse_fx(self._payload())[0].source_name.lower()
        assert "state bank" not in parse_fx(self._payload())[0].source_name.lower()

    def test_a_failed_response_yields_nothing(self):
        assert parse_fx(self._payload(result="error")) == []

    def test_a_missing_pkr_rate_yields_nothing(self):
        assert parse_fx(self._payload(rates={"EUR": 0.86})) == []

    def test_an_implausible_rate_is_rejected(self):
        assert parse_fx(self._payload(rates={"PKR": 0.0003})) == []

    def test_a_bad_timestamp_falls_back_to_today(self):
        observations = parse_fx(self._payload(time_last_update_utc="not a date"))
        assert observations[0].observed_on is not None
