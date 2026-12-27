"""Phase 2 - Replay fraudTest.csv into the Redpanda topic `transactions`.

Role: read the test period in time order, send each transaction as JSON (key = cc_num),
at an adjustable speed (transactions per second).

TODO (phase 2)
"""
