# OLMON-1 web dashboard remediation plan

Status: draft

Revision: 1

Date: 22 December 2026

Ticket: OLMON-1 - Web Option

Engineer approval: the user approved this draft in the conversation. Independent
review remains outstanding; a material revision requires renewed approval.

## Purpose and authority

Remediate the existing OLMON implementation against the OLMON-1 requirements,
including its visual reference and the existing standalone terminal's behaviour.
This is a plan for review, not evidence that implementation or acceptance has
been completed. The ticket description remains authoritative for its scope.

## Evidence and known gaps

- The screenshot supplied by the user shows empty panels, a blank context
  chart and a persistent connecting message. The server log shows successful
  delivery of the page and assets; a missing favicon does not explain this.
- `olmon/src/olmon/web/static/index.html` declares `contextChart`, whereas
  `dashboard.js` initialises `ctxChart`. Chart initialisation precedes the
  WebSocket connection. Verify the resulting browser exception and repair it.
- The WebSocket object is assigned to `state.ws`, while its event handlers set
  status text on that object rather than the existing `el.ws` element. Verify
  and correct connection status reporting independently of Ollama status.
- The completion report records that browser interaction was not validated.
  Its description of `olmon.py` as a thin compatibility launcher conflicts
  with the current standalone implementation. Its completion claims need
  reassessment against the current files and actual evidence.
- The ticket has a dashboard mockup image attachment. The user has confirmed
  that it should provide a general idea of the intended look and feel, rather
  than a pixel-exact specification. Its contents have not yet been inspected
  for this plan. The screenshot supplied in this conversation shows the
  current result, not the intended design. Inspect the mockup before finalising
  the visual approach; do not invent details or treat it as already verified.
- The terminal's LOCF control affects carried-forward throughput, not retained
  context. The web series code appears to intend the same distinction, but
  parity with the current standalone telemetry semantics is not yet verified.

## Scope and approach

1. Inspect the ticket's mockup and use its salient layout, visual hierarchy
   and colours as a general guide to the look and feel. Adapt it to the actual
   data, controls and screen sizes; exact reproduction is not required. Compare
   it with the current dashboard and the ticket's required sections; document
   any material ambiguity before changing the interface. Preserve accessibility,
   meaningful status labels and offline bundled assets.
2. Reproduce the startup failure in a real browser. Correct chart element
   mapping and WebSocket status handling, and make initialisation failures and
   disconnected or reconnecting states visible. Verify that snapshots and
   subsequent updates render and that reconnect restores current history.
   Preserve the existing versioned API and read-only security boundary.
3. Refine the existing HTML, CSS and JavaScript to reflect the reference and
   meet the ticket's desktop, tablet and mobile requirements. Provide the
   required service, model, inference, prefill and resource information and
   usable history charts. Check collapsible sections, chart expansion, pause,
   range selection, live return, legend, scales, export and saved preferences;
   implement or repair missing ticket requirements within the approved scope.
4. Compare equivalent telemetry and history in standalone terminal and web
   modes, including observed, unknown, zero, reconstructed and carried-forward
   samples. Preserve throughput expiry and request boundaries, independent
   context retention, and the meaning of LOCF. Fix confirmed discrepancies in
   the shared core or presentation as appropriate; do not change LOCF semantics
   without separate approval. Verify historical corrections and multiple
   clients without duplicate collection.
5. Audit the remaining OLMON-1 criteria, including CLI compatibility,
   packaging, local assets, safe default binding and documented deployment.
   Resolve confirmed defects within ticket scope and explicitly record any
   evidence gaps. Correct the README and completion report to describe the
   actual launcher, observed behaviour and validation; do not claim completion
   based solely on mocks or syntax checks.

## Verification and acceptance

The user selected focused testing. Cover the changed behaviour and all
mandatory ticket and repository checks; expand the scope if the audit reveals
additional affected contracts. Tests should assert observable behaviour rather
than incidental layout structure.

- Browser: page loads without initialisation errors; all three charts and
  panels render; connection and Ollama availability are independently clear;
  live updates, disconnect, reconnect and history correction work.
- Presentation: compare the rendered interface with the reference at desktop
  size, and inspect usable tablet and mobile layouts, contrast, controls and
  keyboard accessibility. Capture the basis for any visual deviations.
- Telemetry: verify LOCF on/off, expiry, request boundaries, retained context,
  unknown versus zero, reconstructed prefill and matching terminal/web values
  with representative fixtures. Check live Ollama where available and record
  journal, AMD and NVIDIA coverage separately.
- Controls and service: verify chart interactions, export, preferences,
  independent collection, multiple clients, bounded retention and recovery.
- Regression and distribution: run relevant existing tests and required
  packaging and CLI checks, including installed wheel assets and a terminal
  without web dependencies. Record commands, results and unavailable checks.

Acceptance requires the ticket's criteria to be met or outstanding items to
remain explicitly open; do not mark the ticket complete with unverified live
behaviour. Treat the visual reference and actual browser results as required
evidence, not as conclusions inferred from source code.

## Decisions, risks and review gates

- Keep FastAPI, vanilla JavaScript, bundled ECharts and the shared telemetry
  architecture unless investigation establishes a reason to change them.
- Avoid changing public CLI, API, history semantics or standalone script
  behaviour without analysing compatibility and the ticket requirements.
- The ticket's reference image remains unavailable to this planning pass;
  its inspection may require a revision of this plan.
- This revision has not received independent requirements or engineering
  review or approval. Required role assignments and review evidence must be
  resolved under repository policy before implementation. Confirm ownership
  and the ready-to-Doing transition under the Vikunja workflow before coding.
- The user requested implementation and approved this draft. Record independent
  review and any required approval of the reviewed revision before coding.
  Attach the authoritative plan and remediation/handoff evidence to the
  existing ticket through an authorised supported route. Do not change ticket
  state merely because this draft exists.
