# Zen context telemetry replay

`zen-context-telemetry.jsonl` preserves the 344 redacted source records supplied
for OLMON-5. It contains only telemetry messages and source monotonic/realtime
clocks, with no prompt contents or private journal identity. The runner build
is `52f6e0247` (llama.cpp b12734, pinned by Ollama 0.40.19).

The replay test supplies synthetic boot, service invocation, stream and cursor
identities while preserving original counters and timestamps. Tasks 2429,
3418 and 4395 cover checkpoint restoration, an uncached prompt and a cached
prompt followed by generation. Synthetic tests separately cover quantified
compaction, resets, incompatible counters, delayed delivery and unknown gaps;
the supplied real trace has no quantified compaction example.
