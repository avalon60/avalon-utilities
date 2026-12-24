# OLMON-3 telemetry integrity remediation

Status: draft

Revision: 1

Date: 23 December 2026

## Scope

Correct the packaged telemetry shared by the terminal and web dashboards.
Preserve the existing export fields and quality names where practical.
Preserve in-flight dashboard changes. The independent standalone script
does not consume this history and is outside this plan's implementation scope.

## Event time and attribution

Use local, same-boot journal monotonic timestamps in the history monotonic
clock domain. Validate clock and identity metadata before using evidence.
Retain relevant event-time evidence within the retained history horizon,
deduplicate records and handle late records using the same ordering rules
as timely records. Reconcile historical corrections through the existing
snapshot and WebSocket update path. Keep the wall clock for display and
export. Use the journal source time for freshness decisions.

Distinguish operations using the service invocation, runner stream, slot,
task and prompt start. Bound an operation by compatible start, phase and
reset evidence. Suppress attribution when the evidence cannot distinguish
operations or establish a valid time span.

## Prefill

Calculate live prefill rates from advancing counters over journal time deltas
within one uninterrupted operation. Use the runner's prompt-evaluation
average only as reconstructed evidence, with its reported evaluation
duration. Map spans to the history intervals they overlap. Use half-open
intervals between consecutive actual snapshot times, labelled by the ending
snapshot. A positive overlap qualifies even if the entire operation occurs
between polls. Preserve active-phase rates regardless of interval occupancy.

Keep directly observed rates and independently established zeros. Define a
deterministic rule for competing rates of the same provenance and apply
reconstruction only where the eligible source operation is unambiguous.
Keep unreliable values unknown. Prevent reconstructed values from seeding
LOCF outside the source operation. Keep summary data out of observed-rate
fallbacks.

## Generation

Preserve runner-reported rates and distinguish current, request-average and
rolling statistics. Calculate any counter-derived rate from same-operation
counter deltas and journal elapsed time. Place runner observations by event
time and enforce operation and freshness bounds on held values. Prevent
late or stale records from extending freshness or reopening a completed
operation. Preserve independent request identities.

## Context utilisation

Treat context as an estimate at a point in time. Attribute observations as
of the sample timestamp to the matching model and operation. Account for
reset, compaction, replacement, completion and telemetry loss without
asserting current occupancy from an old operation. Retain last-known
context only with its carried-forward provenance under a compatible model
and source boundary. Leave unknown context unknown where the available
counters do not support an estimate.

## Verification and handoff

Replace tests that inject finished windows with independently controlled
source and drain clocks through journal ingestion and snapshot production.
Cover partial and between-poll intervals, delayed and reordered delivery,
same-drain lifecycle events, clock validation, overlapping and consecutive
requests, stale summaries, resets, LOCF, zero and observation preservation,
and multiple refresh cadences. Check terminal presentation, WebSocket
historical correction, and CSV and JSON parity with retained history.
Run the full Python and browser suites. Update the README, web guide,
legends and help with the three contracts and evidence limitations.

Record the exact candidate, full results, schema implications and any
remaining real-world replay and PyPI readiness limitations. Return the
ticket to Review after the required review and handoff evidence is verified.
