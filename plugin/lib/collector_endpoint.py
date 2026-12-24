"""Where prawduct's stats reports go: the one home of the collector's address.

``lib.contribution`` sends to it. The module imports nothing, so a reader that needs only the
address takes on none of the client's reach: the test suite's guard against reaching the live
collector runs in every test, and whatever it imports is in every test's dependency closure.
"""

from __future__ import annotations

#: prawduct's collector (`collector/`), deployed on the owner's Cloudflare account. A plugin
#: constant and never configuration, so no setting can point a product's reports anywhere else.
#: An empty endpoint refuses every send.
COLLECTOR_ENDPOINT = "https://prawduct-collector.brooks-76d.workers.dev/v1/report"
