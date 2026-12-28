# Re-test with isolated reviewer and judge calls (written before any call)

Change under test: `--safe-mode --strict-mcp-config --system-prompt "You are a helpful assistant."`
added to `--tools ""`. Every call fails if the model is offered a tool or MCP server; input tokens
are reported. Same models, cases, run counts and judging rules as the earlier runs that day.

Compare with: `llm_results_sonnet-5-6.json` (judge, 26/27), `probe_results_2026-12.json` (planted
defects) and `clean_results_2026-12.json` (8/36 correct-code runs blocked). Those runs had CLAUDE.md
and git status in context. A change in counts cannot be attributed to one of the flags, since they
were added together. Differences of one or two runs out of 3 to 6 are not read as real.
