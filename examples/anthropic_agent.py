"""用 Anthropic Claude（Messages API tool use）操作本機檔案索引。

    pip install anthropic
    export ANTHROPIC_API_KEY=...
    python examples/anthropic_agent.py "找出最近一週改過、跟合約有關的檔案"

模型預設 claude-sonnet-5-5，可用環境變數 AIFINDEX_ANTHROPIC_MODEL 覆寫。
預設只有讀取工具，加上 --allow-write 才能修改索引。
（Claude Code／Claude Desktop 使用者直接用 MCP 即可，不需要這支程式。）
"""

from __future__ import annotations

import json
import os
import sys

import anthropic

from aifindex.tools import make_dispatcher, system_prompt, tool_schemas

MODEL = os.environ.get("AIFINDEX_ANTHROPIC_MODEL", "claude-sonnet-5-5")
MAX_TURNS = 10


def run(question: str, client: anthropic.Anthropic | None = None, allow_write: bool = False) -> str:
    client = client or anthropic.Anthropic()
    tools = tool_schemas("anthropic", include_write=allow_write)
    call = make_dispatcher(allow_write=allow_write)
    messages: list = [{"role": "user", "content": question}]
    for _ in range(MAX_TURNS):
        resp = client.messages.create(model=MODEL, max_tokens=4096, system=system_prompt(allow_write),
                                      tools=tools, messages=messages)
        messages.append({"role": "assistant", "content": resp.content})
        uses = [b for b in resp.content if b.type == "tool_use"]
        if resp.stop_reason != "tool_use" or not uses:
            return "".join(b.text for b in resp.content if b.type == "text")
        results = []
        for u in uses:
            result = call(u.name, dict(u.input or {}))
            results.append({"type": "tool_result", "tool_use_id": u.id,
                            "content": json.dumps(result, ensure_ascii=False, default=str),
                            "is_error": "error" in result})
        messages.append({"role": "user", "content": results})
    return "（已達工具呼叫次數上限）"


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--allow-write"]
    print(run(" ".join(args) or "我的電腦裡有哪些專案？", allow_write="--allow-write" in sys.argv))
