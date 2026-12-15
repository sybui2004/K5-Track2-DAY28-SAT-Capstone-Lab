# Chia commit và PR

File này dành cho Tùng và Quốc Anh. Nhánh `demo` có bản chạy đầy đủ để đọc và chạy thử. **Không merge `demo` vào `main`, và không tạo nhánh từ `demo`.**

| Thứ tự | Người làm | Nhánh | Phần | Bắt đầu khi |
|---|---|---|---|---|
| 1 | Sỹ | `feature/platform-data` | Platform, Data | PR #1 đã mở |
| 2 | Tùng | `feature/gateway-agent` | Gateway, Agent | PR #1 đã merge |
| 3 | Quốc Anh | `feature/observability-report` | Observability, Kiểm thử, Báo cáo | PR của Tùng đã merge |

## Làm với mỗi commit

1. Chạy lệnh `git checkout origin/demo -- ...` của commit đó để lấy file về.
2. Đọc và chạy thử. Sửa hoặc bổ sung phần mình thấy cần, vì RUBRIC mục G chấm đóng góp kiểm chứng được của từng người.
3. Chạy `uv run pytest -q`, phải đạt hết.
4. `git add` các file đã đổi rồi `git commit`, viết message theo đúng việc mình đã làm.

Kiểm tra `git config user.name` và `git config user.email` trước commit đầu tiên. Email phải là email gắn với tài khoản GitHub của mình.

## Tùng: Gateway, Agent

```bash
git fetch origin
git switch --no-track -c feature/gateway-agent origin/main
```

**Commit 1. LiteLLM gateway và ba MCP server**

```bash
git checkout origin/demo -- infra/litellm services/mcp_servers tests/unit/test_mcp.py
```

**Commit 2. Research agent qua A2A**

```bash
git checkout origin/demo -- services/research_agent tests/unit/test_research_agent.py
```

**Commit 3. Sandbox chạy Python**

```bash
git checkout origin/demo -- infra/sandbox services/sandbox_runner tests/integration tests/unit/test_sandbox_args.py
```

**Commit 4. Agent API: bộ nhớ, duyệt người, chống tạo trùng**

```bash
git checkout origin/demo -- services/agent_api tests/unit/agent_fakes.py tests/unit/test_agent_api.py tests/unit/test_agent_core.py
```

**Mở PR**

```bash
git push -u origin feature/gateway-agent
gh pr create --repo sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab --base main
```

## Quốc Anh: Observability, Kiểm thử, Báo cáo

```bash
git fetch origin
git switch --no-track -c feature/observability-report origin/main
```

**Commit 1. Prometheus, SLO, Grafana, cấu hình ClickHouse**

```bash
git checkout origin/demo -- infra/clickhouse infra/grafana infra/prometheus tests/unit/test_slo.py
```

**Commit 2. Bộ test chấp nhận 10 case**

```bash
git checkout origin/demo -- tests/acceptance tests/unit/test_acceptance_helpers.py
```

**Commit 3. Script kiểm từng chặng, thử tải và gây sự cố**

```bash
git checkout origin/demo -- scripts/verify.py scripts/load.py scripts/chaos.py tests/unit/test_load_math.py
```

**Commit 4. Báo cáo, quyết định thiết kế và bằng chứng**

```bash
git checkout origin/demo -- README.md TEAM.md docs/DECISIONS.md submission evidence
```

Trước commit này, điền link PR của cả ba người vào mục 11 của `submission/REPORT.md`. PR của Quốc Anh chưa có link thì điền ở một commit sau khi đã mở PR.

**Mở PR**

```bash
git push -u origin feature/observability-report
gh pr create --repo sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab --base main
```

## Review

Repo này là fork, nên lệnh tạo PR phải có `--repo` như trên. Nếu tạo trên web, chọn base là repo nhóm, không phải repo khóa học.

| PR của | Người review |
|---|---|
| Sỹ | Tùng |
| Tùng | Quốc Anh |
| Quốc Anh | Sỹ |
