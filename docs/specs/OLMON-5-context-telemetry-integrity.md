# OLMON-5 context telemetry integrity

Status: draft

Revision: 3 (supersedes revision 2)

## Observed facts

- Zen's Ollama journal records task 4395 with a slot capacity of 153,600 and a
  prompt length of 59,349. The first cache line reports 33,792 tokens.
  The first timing line reports 1,536 processed tokens and progress 0.60.
  The last progress line reports 25,553 processed tokens and progress 1.00.
  The final timings report 25,557 evaluated prompt tokens and 177 generated
  tokens. Task 3418 reports an initial cache count of zero and evaluates
  all 36,372 prompt tokens. Task 2429 logs a restored checkpoint at
  `n_past = 87749`.
- Zen's journal and installed runner both report build `52f6e0247`,
  the commit tagged b12734 that Ollama 0.40.19 pins. In that source, the progress
  fraction is the slot's current prompt token count divided by the task's
  total prompt length, rounded to two decimal places for logging. The timing
  line's token counter counts newly processed prompt tokens. The trim line
  labelled `cached n_tokens` logs the current slot prompt length and can
  recur as the prompt grows. At the start of processing, the runner assigns
  the retained prefix length from `n_past` and clears the processed counter.
  `n_gen` is a cumulative generation count for the request. Context shift
  reports the retained and discarded portions of the slot prompt.
  [Ollama runner pin](https://github.com/ollama/ollama/pull/19917/files)
  [llama.cpp b12734 release](https://github.com/ggml-org/llama.cpp/releases/tag/b12734)
  [Pinned runner source](https://github.com/ggml-org/llama.cpp/blob/b12734/tools/server/server-context.cpp)
- OLMON parses the timing line for prefill throughput and stores its progress
  fraction. That branch sets neither context occupancy nor its source
  timestamp. The first generation sample can seed context from the full
  prompt length. The collector classifies fresh context estimates as
  `observed`, and the chart uses that field to select the solid context series.

## Derived conclusions

- The early sample in task 4395 represents approximately 35,328 occupied
  tokens, or 23.0% of the slot. The rounded progress independently gives
  about 35,609 tokens, within the rounding error. The prompt header gives
  capacity and planned length and cannot alone establish occupancy.
- Cache trace records directly provide the slot position. Where these
  records are missing, compatible progress and prompt-length evidence can
  provide an approximate position. A progress value of 1.00 alone cannot
  establish that the prompt finished.

## Open evidence

- Replay representative uncached, cached and generation traces before treating the proposal as
  verified across those paths. Runner variants with different counter
  semantics require their own evidence. Verify cache restoration and
  compaction paths separately.

## Contract impact

- Change the journal-derived context and prefill interpretation in the
  packaged collector, the browser chart and legend presentation, and the
  packaged terminal renderer and documentation.
- Preserve export field names and units. Verify history, snapshot and
  WebSocket updates and JSON and CSV values through their existing entry
  points. Review quality vocabulary before changing any exported value.
- Audit the independent standalone terminal monitor for the same context
  behaviour. Its parser, request selection and chart consume a separate
  implementation of the affected contract and must meet the terminal criteria.
- Extend telemetry, event-time replay, terminal, browser and export tests.
  The historical engineering transcript documents prior work.

## Proposed remediation and verification

1. Extend the existing event-time collector. Track context evidence by
   service invocation, runner stream, slot, task and prompt boundary. Use
   attributable absolute positions where present. Use the rounded timing
   fraction and known prompt length as an estimate where compatible. Keep
   throughput based on newly processed tokens. Never add a cached prefix
   again to a position that already includes it.
2. Rebase occupancy on a confirmed phase transition or compaction where
   available. Account for generation deltas once and invalidate estimates
   when the source, request, capacity or reset evidence breaks attribution.
   Apply delayed records at their source timestamps using the existing
   historical correction path. Preserve unknown gaps.
3. Define fresh telemetry-derived estimates, carried-forward estimates,
   retrospective reconstruction, confirmed zero and unknown. Review existing
   quality values and keep export fields compatible. Align the chart and
   expanded legends, tooltips, context header, terminal, JSON, CSV and docs.
   Use a solid line for fresh context estimates and a dashed line for
   carried-forward estimates. Verify prefill rate labels and styles too.
4. Use redacted Zen journal replay and synthetic tests for long prefill,
   cached and uncached prompts, generation, compaction, resets, missing and
   delayed records, held estimates and presentation/export parity. Run
   `python -m pytest` and `node --test tests/test_dashboard.cjs` from
   `olmon/`. Check both terminal entry points and the packaged web dashboard.

The candidate and verification results will identify the exact reviewed
revision for the Vikunja handoff.
