"""Business impact and forecasting.

What a detected event is estimated to do to one business's revenue, costs and
supply chain -- separated throughout from what was actually collected.

The division of labour between the model and this package is the point:

* `analyst` asks the model for *percentages and reasoning*, bounded by a
  schema, about an event the pipeline already retrieved and stored.
* `baseline` turns the owner's own stated turnover into a PKR range, or
  returns None.
* `estimate` does the arithmetic. **Every rupee figure in the product is
  computed here**, as a validated percentage applied to that baseline. The
  model is never asked for a money amount, so it can never invent one, and
  with no baseline the figures are NULL and the UI says "Insufficient data".
* `aggregate` and `series` roll stored rows up for the dashboard. They read
  what was saved; they do not re-estimate anything.
"""

from app.impact.baseline import RevenueBaseline, parse_annual_revenue_pkr
from app.impact.estimate import ImpactMath, compute_money

__all__ = [
    "ImpactMath",
    "RevenueBaseline",
    "compute_money",
    "parse_annual_revenue_pkr",
]
