"""Phase 2 - Card history in streaming.

Role: keep, for each card (cc_num), the state needed to compute the same history features as
features.py (last 24 h of transactions, totals, last transaction time, merchants already paid),
because window functions are not allowed on a stream.

TODO (phase 2)
"""
