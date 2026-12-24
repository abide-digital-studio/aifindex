"""用 OpenAI（Responses API function calling）操作本機檔案索引。

    pip install openai
    export OPENAI_API_KEY=...
    python examples/openai_agent.py "找出最近一週改過、跟合約有關的檔案"

模型預設 gpt-6.2-sol，可用環境變數 AIFINDEX_OPENAI_MODEL 覆寫。
預設只有讀取工具，加上 --allow-write 才能修改索引。
"""

from __future__ import annotations

import json
import os
import sys

from openai import OpenAI

from aifindex.tools import make_dispatcher, system_prompt, tool_schemas

MODEL = os.environ.get("AIFINDEX_OPENAI_MODEL", "gpt-6.2-sol")
MAX_TURNS = 10


def run(question: str, client: OpenAI | None = None, allow_write: bool = False) -> str:
    client = client or OpenAI()
    tools = tool_schemas("openai", include_write=allow_write)
    call = make_dispatcher(allow_write=allow_write)
    items: list = [{"role": "user", "content": question}]
    for _ in range(MAX_TURNS):
        resp = client.responses.create(model=MODEL, instructions=system_prompt(allow_write), input=items, tools=tools)
        calls = [o for o in resp.output if o.type == "function_call"]
        if not calls:
            return resp.output_text
        items += resp.output
        for c in calls:
            result = call(c.name, json.loads(c.arguments or "{}"))
            items.append({"type": "function_call_output", "call_id": c.call_id,
                          "output": json.dumps(result, ensure_ascii=False, default=str)})
    return "（已達工具呼叫次數上限）"


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--allow-write"]
    print(run(" ".join(args) or "我的電腦裡有哪些專案？", allow_write="--allow-write" in sys.argv))
