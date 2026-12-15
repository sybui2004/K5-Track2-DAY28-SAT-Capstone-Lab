"""Tạo khóa ảo LiteLLM riêng cho từng service. Chạy lại an toàn."""
from scripts.stack import ENV, http

LITELLM = "http://127.0.0.1:28108"

# Ngân sách reset mỗi ngày để chạy test nhiều lần không bị khóa; tổng chi vẫn bị chặn ở nhà cung cấp.
KEYS = {
    "agent-api": ("LITELLM_KEY_AGENT", ["llm"], 1.0),
    "research-agent": ("LITELLM_KEY_RESEARCH", ["llm"], 0.5),
    "pipeline": ("LITELLM_KEY_PIPELINE", ["embed"], 0.1),
    "mcp-knowledge": ("LITELLM_KEY_KNOWLEDGE", ["embed"], 0.1),
}

MCP_SERVERS = {"agent-api": ["mcp_data", "mcp_knowledge", "mcp_actions"], "research-agent": ["mcp_knowledge"]}


def ensure_keys() -> None:
    master = ENV["LITELLM_MASTER_KEY"]
    for alias, (name, models, budget) in KEYS.items():
        spec = {"key": ENV[name], "models": models, "max_budget": budget, "budget_duration": "1d"}
        spec["object_permission"] = {"mcp_servers": MCP_SERVERS.get(alias, [])}
        exists, _ = http("GET", f"{LITELLM}/key/info?key={ENV[name]}", token=master)
        path = "/key/update" if exists == 200 else "/key/generate"
        if exists != 200:
            spec["key_alias"] = alias
        status, body = http("POST", LITELLM + path, spec, token=master)
        if status != 200:
            raise SystemExit(f"Không tạo được khóa {alias}: HTTP {status} {str(body)[:300]}")
        print(f"khóa LiteLLM {alias}: {'cập nhật' if exists == 200 else 'tạo mới'}")


if __name__ == "__main__":
    ensure_keys()
