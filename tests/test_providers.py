"""三家 SDK 的工具格式與範例 agent 迴圈測試（以假 API 回應模擬，不需要 API key）。"""

import importlib.util
import json
import os
import sys

import pytest

from aifindex.mcp_server import build_server
from aifindex.scanner import scan_all
from aifindex.tools import TOOLS, call_tool, tool_schemas

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")


def http_lib():
    """新版 SDK 改用 httpx2，舊版用 httpx；兩者 API 相同。"""
    try:
        import httpx2

        return httpx2
    except ImportError:
        return pytest.importorskip("httpx")


def load_example(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(EXAMPLES, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def indexed(env, monkeypatch):
    scan_all(env["conn"], env["cfg"])
    monkeypatch.setenv("AIFINDEX_CONFIG", env["cfg_path"])
    return env


# ---------- 格式 ----------

def test_schema_shapes():
    names = [t["name"] for t in TOOLS]
    oa = tool_schemas("openai", include_write=True)
    assert [t["name"] for t in oa] == names and all(t["type"] == "function" and "parameters" in t for t in oa)
    oc = tool_schemas("openai-chat", include_write=True)
    assert all(t["type"] == "function" and t["function"]["name"] in names for t in oc)
    an = tool_schemas("anthropic", include_write=True)
    assert all(set(t) == {"name", "description", "input_schema"} for t in an)
    ge = tool_schemas("gemini", include_write=True)
    assert all("type" not in t and t["name"] in names for t in ge)
    ro = tool_schemas("openai")
    assert {t["name"] for t in ro} == {t["name"] for t in TOOLS if not t["write"]}
    for t in TOOLS:  # OpenAI 名稱規則：a-z A-Z 0-9 _ -，最長 64
        assert len(t["name"]) <= 64 and t["name"].replace("_", "").isalnum()


def test_gemini_declarations_validate():
    types = pytest.importorskip("google.genai.types")
    decls = [types.FunctionDeclaration(**d) for d in tool_schemas("gemini", include_write=True)]
    tool = types.Tool(function_declarations=decls)
    assert len(tool.function_declarations) == len(TOOLS)


def test_mcp_tools_match_registry():
    import asyncio

    tools = asyncio.run(build_server(allow_write=True).list_tools())
    by_name = {t.name: t for t in tools}
    assert set(by_name) == {t["name"] for t in TOOLS}
    for spec in TOOLS:
        mcp_schema = getattr(by_name[spec["name"]], "input_schema", None) or by_name[spec["name"]].inputSchema
        assert set(mcp_schema.get("properties", {})) == set(spec["parameters"]["properties"]), spec["name"]
    ro = {t.name for t in asyncio.run(build_server().list_tools())}
    assert ro == {t["name"] for t in TOOLS if not t["write"]}


def test_call_tool_errors_and_read_only(indexed):
    cfg = indexed["cfg"]
    assert "error" in call_tool("nope", {}, cfg)
    assert "缺少必要參數" in call_tool("get_file", {}, cfg)["error"]
    assert "PermissionError" in call_tool("remove_from_index", {"path": "/x"}, cfg)["error"]
    # 各家模型常把沒用到的參數傳成 null 或空字串
    r = call_tool("search_files", {"query": "合約", "ext": "", "project": None, "limit": 5}, cfg)
    assert r["count"] == 1


# ---------- OpenAI（Responses API） ----------

def test_openai_agent_loop(indexed):
    openai = pytest.importorskip("openai")
    httpx = http_lib()
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        if len(sent) == 1:
            output = [{"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "search_files",
                       "arguments": json.dumps({"query": "合約"}), "status": "completed"}]
        else:
            output = [{"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                       "content": [{"type": "output_text", "text": "找到 projA/README.md", "annotations": []}]}]
        return httpx.Response(200, json={"id": f"resp_{len(sent)}", "object": "response", "created_at": 0,
                                         "model": body["model"], "status": "completed", "output": output,
                                         "parallel_tool_calls": True, "tool_choice": "auto", "tools": []})

    client = openai.OpenAI(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    answer = load_example("openai_agent").run("找合約", client=client, allow_write=True)
    assert answer == "找到 projA/README.md"
    assert {t["name"] for t in sent[0]["tools"]} == {t["name"] for t in TOOLS}
    out = [i for i in sent[1]["input"] if i.get("type") == "function_call_output"]
    assert out[0]["call_id"] == "call_1" and json.loads(out[0]["output"])["count"] == 1


# ---------- Anthropic（Messages API） ----------

def test_anthropic_agent_loop(indexed):
    anthropic = pytest.importorskip("anthropic")
    httpx = http_lib()
    p = indexed["root"] + "/projA/README.md"
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        if len(sent) == 1:
            content = [{"type": "tool_use", "id": "tu_1", "name": "update_file_info",
                        "input": {"path": p, "add_tags": ["合約"]}}]
            stop = "tool_use"
        else:
            content = [{"type": "text", "text": "已加上標籤"}]
            stop = "end_turn"
        return httpx.Response(200, json={"id": f"msg_{len(sent)}", "type": "message", "role": "assistant",
                                         "model": body["model"], "content": content, "stop_reason": stop,
                                         "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})

    client = anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert load_example("anthropic_agent").run("幫 README 加標籤", client=client, allow_write=True) == "已加上標籤"
    result = sent[1]["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "tu_1"
    assert json.loads(result["content"])["tags"] == "合約"
    assert {t["name"] for t in sent[0]["tools"]} == {t["name"] for t in TOOLS}


def test_anthropic_default_hides_write_tools(indexed):
    anthropic = pytest.importorskip("anthropic")
    httpx = http_lib()
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": "x",
                                         "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
                                         "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})

    client = anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    load_example("anthropic_agent").run("hi", client=client)
    assert "remove_from_index" not in {t["name"] for t in sent[0]["tools"]}


# ---------- Google Gemini（google-genai） ----------

def test_gemini_agent_loop(indexed):
    types = pytest.importorskip("google.genai.types")
    calls = []

    class FakeModels:
        def generate_content(self, model, contents, config):
            calls.append(list(contents))
            if len(calls) == 1:
                data = {"candidates": [{"content": {"role": "model", "parts": [
                    {"function_call": {"name": "recent_changes", "args": {"days": 1}}}]}}]}
            else:
                data = {"candidates": [{"content": {"role": "model", "parts": [{"text": "最近有 4 個檔案"}]}}]}
            return types.GenerateContentResponse.model_validate(data)

    class FakeClient:
        models = FakeModels()

    mod = load_example("gemini_agent")
    assert mod.run("最近改了什麼", client=FakeClient()) == "最近有 4 個檔案"
    fr = calls[1][-1].parts[0].function_response
    assert fr.name == "recent_changes" and fr.response["count"] == 4
    cfg = mod.build_config(allow_write=True)
    assert len(cfg.tools[0].function_declarations) == len(TOOLS)
    assert cfg.automatic_function_calling.disable is True


def test_cli_tools_and_call(indexed, capsys):
    from aifindex.cli import main

    for fmt in ("openai", "openai-chat", "anthropic", "gemini", "json"):
        assert main(["tools", "--format", fmt, "--allow-write"]) == 0
        assert len(json.loads(capsys.readouterr().out)) == len(TOOLS)
        assert main(["tools", "--format", fmt]) == 0
        assert len(json.loads(capsys.readouterr().out)) == sum(not t["write"] for t in TOOLS)
    assert main(["call", "search_files", '{"query": "合約"}']) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 1
    with pytest.raises(SystemExit):
        main(["call", "remove_from_index", '{"path": "/x"}'])
    capsys.readouterr()
    assert main(["mcp-config", "--client", "all"]) == 0
    out = capsys.readouterr().out
    assert "claude mcp add aifindex" in out and "[mcp_servers.aifindex]" in out and "mcpServers" in out


def test_cli_call_key_value(indexed, capsys):
    from aifindex.cli import main

    p = indexed["root"] + "/projA/README.md"
    assert main(["call", "search_files", "query=合約", "limit=5"]) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 1
    assert main(["call", "update_file_info", f"path={p}", "add_tags=甲,乙", "--allow-write"]) == 0
    assert json.loads(capsys.readouterr().out)["tags"] == "甲,乙"
    assert main(["call", "search_files", "bogus=1"]) == 1


def test_mcp_config_paths_and_write_flag(indexed, capsys, monkeypatch):
    """印出的指令可以直接貼上，路徑有空格也能用；預設不開放寫入。"""
    import shlex

    from aifindex import cli

    monkeypatch.setattr(cli, "executable", lambda: "/Users/me/我的 工具/.venv/bin/aifindex")
    assert cli.main(["mcp-config", "--client", "claude-code"]) == 0
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert shlex.split(line)[-2:] == ["/Users/me/我的 工具/.venv/bin/aifindex", "mcp"]
    assert cli.main(["mcp-config"]) == 0
    assert "--allow-write" not in capsys.readouterr().out
    assert cli.main(["mcp-config", "--allow-write"]) == 0
    assert capsys.readouterr().out.count("--allow-write") >= 5
