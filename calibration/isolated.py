"""The call used by the calibration runners: the same command as agent_common.call_claude(), with
stream-json output so that every call records its model and input tokens, and fails if the model was
offered any tool or MCP server."""
import json, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agent_common import claude_command

TOKEN_KEYS = ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")


def call(prompt, model="sonnet", tools=None, timeout=300):
    """Returns (text, modelUsage, input_tokens)."""
    proc = subprocess.run(
        [*claude_command(prompt, model, tools), "--output-format", "stream-json", "--verbose"],
        capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise RuntimeError(f"claude exited {proc.returncode}: {(proc.stderr or proc.stdout)[-300:]}")
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    init = next(e for e in events if e.get("subtype") == "init")
    result = next(e for e in events if e.get("type") == "result")
    if init.get("tools") or init.get("mcp_servers"):
        raise RuntimeError(f"not isolated: {len(init.get('tools', []))} tools, "
                           f"{len(init.get('mcp_servers', []))} MCP servers")
    if result.get("is_error") or not result.get("result", "").strip():
        raise RuntimeError(f"failed call: {str(result.get('result'))[:300]}")
    usage = result.get("modelUsage", {})
    tokens = sum(m.get(k, 0) for m in usage.values() for k in TOKEN_KEYS)
    return result["result"].strip(), usage, tokens
