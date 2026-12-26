# OlMon LOCF investigation and remediation on Zen

## Scope after merging the upstream changes

The upstream project retired the standalone monitor in commit `66eb39d`.
References to that script below describe the earlier investigation. The
packaged terminal and web dashboards now provide the two supported views.
The distribution uses `infer-insights` and the command is `olmon`.

## Follow-up for 0.3.7

**Observed facts.** The running five-second web collector had 113 points
when inspected. It recorded 30 observed, 80 zero and three unknown generation
points. It recorded 29 observed, eight reconstructed, 75 zero and one unknown
prefill point. Neither throughput series had a held point. During task 876,
the runner issued 16 rolling readings from 15:29:23.942 to 15:30:09.693.
The last reading was 31.49 tokens/s. Release followed at 15:30:10.124.
The web sample ending at 15:30:12 included that reading. The next was idle.

During a later live request, Chromium showed one held generation point on a
one-second collector, hid it on a click and restored it on a second click.
The existing five-second service recorded five fresh generation readings
from 15:44:22 to 15:44:42. A separate 22-second terminal comparison produced
six samples with two keypresses and five on an independent five-second clock.

**Derived conclusions.** The web control had no eligible readings to hide
in the original captured history. The terminal loop took another sample
after each throughput or legend keypress and restarted its deadline.
Pressing a display key could therefore change the evidence in the chart.
The 0.3.7 package and standalone monitor redraw the existing sample and keep
the scheduled refresh. The browser labels the control On or Off and counts
held generation and prefill readings within the rendered time window.
Retained context and reconstructed averages are excluded from the count.

**Verification.** Both command-line entry points displayed sample numbers
1, 1, 1, 1, 2 through L, H and L in a pseudo-terminal. The second sample
arrived two seconds after the first at a two-second cadence. The installed
0.3.7 wheel passed the isolated Chromium regression. It compares the visible
generation chart before and after a click on the same history, then verifies
the counts and chart data through WebSocket arrivals. The focused Python
checks passed 98 cases plus the browser case. The Node dashboard suite and
the isolated wheel installation check passed.

**Remaining uncertainty.** The original terminal capture lacks per-key and
per-sample timestamps. The contribution of individual keypresses to specific
bars in that capture remains unverified. The earlier live measurements below
describe the preceding builds.

26 December 2026 · OlMon 0.3.5 · Ollama 0.40.19 · Linux

**What users will see.** A rolling generation reading appears once as fresh.
Only an active request can hold that reading. A short request that reports
only an average leaves a gap for the refresh in which it finishes. Subsequent
known idle polls show zero. Switching LOCF off hides held generation and
prefill. Fresh readings, reconstructed prefill and retained context stay visible.
A run with no eligible holds can look identical in both settings.

## Independent assessment before implementation

### Observed facts

The supplied brief reports 676 unknown generation samples in the web run
and 15 total samples in the terminal comparison. I could not locate
`locf-findings.md`, `verification/locf_harness.py`, `verification/evidence/`
or the original `tests/test_web_locf_e2e.py` in the supplied files or Zen
checkout. The older December 22 Qwen export describes earlier dashboard work.
The browser test here is independent coverage. The original test assertions,
inference duration, installed assets, invocation flags, journal permissions,
raw samples and timing on Liberator remain unverified.

Zen's original packaged engine already retained the latest eligible
`tg_3s` from a completed request in the poll containing the reading, when no
other request was generating. The standalone script had the same rule.
The runner's final `eval time` line populated the request statistics. The
generation chart read the rolling value from the separate `n_gen` message.

The packaged CLI and web service construct the same telemetry engine.
Each process starts an independent journal follower at the tail of the
local Ollama service. They share endpoint parsing, interval and hold settings.
The terminal waits after rendering. The web collector accounts for elapsed
collection time and retains a longer history. Browsers receive initial history,
then appended points and corrections over a WebSocket. Reconnecting to a
running service retrieves its retained samples. A new terminal starts with
empty history. A remote API endpoint alone cannot supply the runner journal.

### Derived conclusions

The two reported sample counts cannot establish a difference between the
displays. One is a count in a single quality class and the other covers a
whole run. Matching requires the same source records, boot and service
identity, model metadata, collection start, refresh boundaries, journal
health, retention and presentation settings. Terminal and web replay agreed
at every sampled point under matched conditions.

The general same-batch loss claim failed independent replay. A generation
reading at 103 s followed by a stop at 104 s produced 12 tokens/s at 105 s
and zero at 110 s. Delivering the records in separate batches preserved the
reading. Holding 12 into the next idle point would invent activity.

A finer aligned polling grid can split a pair of records. It cannot merge
records already separated by a poll. For a fixed separation *d*, fixed poll
period *T* and a uniformly random phase, the probability of sharing an
interval is max(0, 1 − *d* / *T*). Actual delivery can be bursty. A shorter
period also produces more samples per second and more opportunities to hold
an eligible reading, which changes raw counts.

### Open hypotheses

I could not establish which conditions produced the 676 unknowns on Liberator.
A healthy API with no attributable journal events, model changes during a
request, starting late, or a runner with a different log format could all
affect acquisition. The Zen short and long runs below distinguish an operation
that ends between polls from one that supplies a live rolling reading.
They do not establish the cause of the original run.

## Defects demonstrated by replay

A timestamp here is the journal's boot-relative monotonic source time.
It records when the journal received the line. The precise time at which
the runner measured the underlying tokens may be earlier. The collector
uses its monotonic refresh boundary after draining the queue and polling the
API. Wall-clock milliseconds identify chart points for browser updates.

| Evidence and poll times in seconds | Original behaviour | Corrected behaviour |
| --- | --- | --- |
| Rate 12 at 105, release 106, polls 105 and 110 | Observed 12 twice | Observed 12 once, then idle zero |
| Rate 12 at 105, still active at 110 | Second point marked fresh | Second point marked held |
| First interval ends 105. Rate at 103 and stop at 104 arrive at 110 | Replay lost 12 because it used 105 as both interval ends | Correction restores 12 at 105 and keeps 110 idle |
| Positive final token count without a rolling sample, followed by release | Completed work appeared as zero | Unknown at the summary, then idle zero |
| Final evaluation before slot release | A stale rate could survive the timing summary | Final timing closes throughput eligibility |
| Standalone prefill average followed by a new prompt with no counters | An earlier estimate could fill the new gap | The new operation waits for its own evidence |

The initial new tests reproduced ten failures in thirteen cases across
the three entry points. The controls for a reading and release strictly
inside one poll already passed. The older delayed-generation test checks
that completion stays closed and the latest point is idle. Those assertions
alone would also pass if the historical observation disappeared.

## Changes and measurement contract

The packaged engine and `olmon.py` use **(previous poll, current poll]**.
The packaged engine stores the original lower bound alongside each sample's
API, model and journal state. Historical replay can now correct the first
retained point after delayed delivery or eviction. Source ordering and request
identity still come from boot, service invocation, runner stream, slot and
task evidence. Arrival in a later drain does not confer freshness.

The first release or attributable final timing ends throughput eligibility.
A valid rolling reading still belongs to its source interval, even if
completion is in the same drain. A subsequent idle refresh has no right to
repeat it. A release without a rate, or a positive final summary with no
rolling reading, leaves the affected generation point unknown. An explicit
zero count can support zero. The average remains available in request details.
No final average seeds LOCF or a retrospective generation curve.

Generation is a reading of the runner's rolling window at the logged time.
The ending chart interval selects the reading. A partially occupied interval
does not dilute the rate by dividing the token count by the whole poll period.
The final request average uses the runner's total evaluation duration. Neither
that statistic nor the monitor's separate counter-based rolling statistic can
locate a missing short-window observation. Historical corrections update the
corresponding original point. They do not create a fresh measurement at
delivery time.

Live prefill uses compatible counter differences divided by elapsed source
time. Reconstructed prompt averages remain labelled as such. The standalone
script's additional history-wide forward fill was removed because it could
outlive the source operation. Both monitors still hold eligible live prompt
measurements during the prompt phase. The throughput toggle is independent
of context. The wire format, CLI and dashboard assets use the existing
quality vocabulary and controls.

With several active runners the monitor continues to sum eligible active
rates and labels a mixed fresh/held sum as held. A finished request cannot
inflate another active generator. The existing single-point chart selects
the latest eligible completed observation when every generator has finished.
That point cannot recover all within-poll readings or aggregate overlapping
windows. Simultaneous, indistinguishable timestamps and incomplete request
identities remain limits. A new per-runner history or an interval-wide
aggregate would require a decision about units, overlap and provenance.

## Controlled comparison

The checked-in Zen fixture contains 344 redacted records with 75 rolling
generation messages and three stops. The matched replay uses the 105 records
of task 4395, keeps source timestamps, supplies synthetic journal identities
and matches a single 153,600-token model. Collection starts one second before
the first event and continues for two polls after the ending poll. The test
compares each terminal engine sample with the web service's serialised point,
excluding display wall time. It captures ticks before terminal eviction.

| Cadence | Polls per collector | Generation observed / held | Prefill observed / reconstructed / held | Context present |
| --- | ---: | ---: | ---: | ---: |
| 1 s | 125 | 2 / 3 | 105 / 5 / 5 | 120 |
| 5 s | 28 | 1 / 0 | 22 / 1 / 0 | 24 |

The trace reports 18.08 and 15.71 tokens/s about 3.06 s apart. The five-second
alignment places both readings and the release in one interval. The chart
retains 15.71 and never substitutes the final 16.58 tokens/s request average.
A separate control using 8,192 as the model capacity produced no context
points. The engine requires a single attributable model, compatible slot
capacity and an active operation with a usable position. The source can
therefore supply throughput whilst context remains unavailable.

## Installed-wheel and live verification

Zen reported Ollama 0.40.19 at the user-specified API address. Tests used
local SmolLM2 135M with a 2,048-token context and bounded output. The monitor
followed the local journal. Chromium connected to a temporary loopback server
launched by the installed `olmon --web` entry point at a requested 250 ms
cadence. The model was idle before each accepted run. An intervening attempt
stopped at the loaded-model check before issuing a request.

The release wheel and the candidate were installed in a disposable environment.
The candidate was built from the working source using the existing 0.3.5
metadata. Chromium's dashboard and ECharts response bodies matched the
installed JavaScript. The test also executed the control, inspected the
rendered ECharts series and received real WebSocket frames. A separate test
loaded the wheel outside the checkout under isolated Python with deterministic
samples. The candidate wheel SHA-256 was
`9435aa133fdec3434beaa1f510d31554149350822b563bea9e418159b40930cc`.

| Candidate history, including startup and idle | Long request | Short request |
| --- | ---: | ---: |
| Output tokens | 1,536 | 6 |
| History points | 31 | 13 |
| Generation observed / held / unknown / zero | 1 / 5 / 0 / 25 | 0 / 0 / 1 / 12 |
| Prefill observed / held / reconstructed / unknown / zero | 0 / 0 / 1 / 12 / 18 | 0 / 0 / 1 / 12 / 0 |
| Context calculated / retained / unknown / zero | 1 / 16 / 13 / 1 | 0 / 0 / 13 / 0 |
| WebSocket updates during request and settling period | 27 | 9 |

On the long run, the journal's rolling rate was 339.91 tokens/s. Its average
to date was 339.58 and its final average was 334.43. Only 339.91 appeared as
a positive observed generation value. The rolling line arrived 3.053 s after
the new prompt. Release followed 1.589 s later. The last four samples were
idle zeros. Nine updates arrived with LOCF disabled, during which the held
generation series stayed empty. Re-enabling it restored the held history.
The original wheel had also produced one observed and five held points on
a comparable 1,536-token run. No web toggle defect was reproduced.

The short request ended in about 71 ms. It supplied a timing summary and
release without a rolling observation. It had no active-context point at a
poll. Both runs supplied one reconstructed prefill average and **zero live
held prefill points**. The controlled browser test and the captured replay
exercise held prefill independently. A visible change in live prefill remains
unverified for this workload.

## Validation and evidence limits

- Python suite from `olmon/` with the web dependencies, Playwright, Chromium
  and loopback access — 188 passed, 37 warnings. The sandboxed Starlette
  client initially stalled. A host run completed, including WebSocket tests.
- Node dashboard suite — passed. The existing tests retain their assertions.
- The wheel smoke utility verified an isolated terminal installation without
  web dependencies. The separate installed-wheel Playwright test passed.
  It checks a single socket, both throughput series, context, observed
  points, reconstructed averages, incoming held readings and subsequent zero.
- Regression sources are [event-time replay](../tests/test_locf_intervals.py),
  [Chromium](../tests/test_web_locf_e2e.py) and the existing
  [Zen fixture](../tests/fixtures/zen-context-telemetry.jsonl). The browser
  test requires the optional web dependencies, Playwright and Chromium.
  Run `python -m pytest` and `node --test tests/test_dashboard.cjs` in
  `olmon/`. The deterministic tests issue no inference requests.
- The balanced Codex profile allowed bounded coordinator work. The coordinator
  assessed the evidence, implemented the interval fixes and ran the checks.
  The profile disables independent review and defines no independent tester.
- Zen supplied the live and captured evidence. The version string in the
  mocked online fixture is synthetic. No independently identified Liberator
  0.34.2 trace or other runner version was available. Different timing syntax,
  clock provenance, buffering, counter resets and release ordering require
  separate validation. Journal receipt time is the available attribution
  clock. It cannot recover an unlogged model-side measurement window.
