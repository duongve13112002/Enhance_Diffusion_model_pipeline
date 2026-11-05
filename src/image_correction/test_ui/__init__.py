"""The R3 test UI (R-267, decision 542): a loopback page that drives the generation, edit and
generate-then-edit flows of already running services and records the user's own verdicts.

The UI starts no model or service. Every deployment value is a validated profile value
(``settings``); the flows run through an injected backend (``runs``), so the package holds no
driver, client or model code of its own.
"""
