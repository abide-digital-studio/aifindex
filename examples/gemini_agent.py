"""用 Google Gemini（google-genai function calling）操作本機檔案索引。

    pip install google-genai
    export GEMINI_API_KEY=...
    python examples/gemini_agent.py "找出最近一週改過、跟合約有關的檔案"

模型預設 gemini-3.8-flash，可用環境變數 AIFINDEX_GEMINI_MODEL 覆寫。
預設只有讀取工具，加上 --allow-write 才能修改索引。
"""

from __future__ import annotations

import os
import sys

from google import genai
from google.genai import types

from aifindex.tools import make_dispatcher, system_prompt, tool_schemas

MODEL = os.environ.get("AIFINDEX_GEMINI_MODEL", "gemini-3.8-flash")
MAX_TURNS = 10


def build_config(allow_write: bool = False) -> types.GenerateContentConfig:
    decls = [types.FunctionDeclaration(**d) for d in tool_schemas("gemini", include_write=allow_write)]
    return types.GenerateContentConfig(
        system_instruction=system_prompt(allow_write),
        tools=[types.Tool(function_declarations=decls)],
        # 由這支程式自己執行工具，才能套用參數檢查和讀寫限制
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


def run(question: str, client: genai.Client | None = None, allow_write: bool = False) -> str:
    client = client or genai.Client()
    config = build_config(allow_write)
    call = make_dispatcher(allow_write=allow_write)
    contents: list = [types.Content(role="user", parts=[types.Part(text=question)])]
    for _ in range(MAX_TURNS):
        resp = client.models.generate_content(model=MODEL, contents=contents, config=config)
        calls = resp.function_calls or []
        if not calls:
            return resp.text or ""
        contents.append(resp.candidates[0].content)
        parts = [types.Part.from_function_response(name=c.name, response=call(c.name, dict(c.args or {})))
                 for c in calls]
        contents.append(types.Content(role="user", parts=parts))
    return "（已達工具呼叫次數上限）"


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--allow-write"]
    print(run(" ".join(args) or "我的電腦裡有哪些專案？", allow_write="--allow-write" in sys.argv))
