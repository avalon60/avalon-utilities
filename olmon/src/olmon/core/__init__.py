"""Shared, presentation-independent Ollama telemetry core.

This subpackage owns Ollama API communication, journal monitoring, request
and throughput tracking, prefill reconstruction, LOCF, history management and
system resource collection. It must not depend on terminal rendering, ANSI
escape sequences, HTML, JavaScript or any web framework.
"""
