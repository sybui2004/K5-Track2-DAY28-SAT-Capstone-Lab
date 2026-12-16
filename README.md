# Trợ lý dữ liệu nội bộ · Capstone Day 28

Trợ lý tiếng Việt cho một nhà phân phối thiết bị văn phòng. Nó trả lời về khách hàng, đơn hàng, hạn mức tín dụng và chính sách nội bộ bằng dữ liệu thật của hệ thống, và được đề xuất **nâng hạn mức**, nhưng chỉ ghi vào ERP sau khi người có quyền duyệt. Cả hệ gồm 22 container, chạy bằng Docker Compose trên một laptop.

![Tổng quan kiến trúc](assets/diagrams/overview.png)

## Chạy từ máy trống

Cần Docker với ít nhất 12 GiB RAM và 6 CPU, Python 3.11 trở lên, `git` và `make`. Bộ unit test dùng Python 3.12 theo `uv.lock`. Trên Windows, chạy các lệnh `make` trong Git Bash.

```bash
git clone https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab && cd K5-Track2-DAY28-SAT-Capstone-Lab
printf 'LLM_API_KEY=<khóa OpenAI của bạn>\nLLM_MODEL=openai/gpt-6-luna\n' > .llm.env && chmod 600 .llm.env
make up        # dựng tất cả và chờ tới khi dữ liệu đã đi hết CDC -> Gold -> Qdrant
make test      # 10 case chấp nhận, gọi mô hình thật
make verify    # kiểm từng chặng CP1 đến CP6, khoảng 15 phút
```

- `make up` tự sinh mọi mật khẩu vào `.env` và tự tải mô hình embedding. Chạy lại bao nhiêu lần cũng được.
- Đổi mô hình: sửa `LLM_MODEL` theo định dạng LiteLLM rồi chạy lại `make up`. File cũng nhận `OPENROUTER_API_KEY`, `OPENAI_API_KEY` hoặc `ANTHROPIC_API_KEY`. Mô hình phải hỗ trợ tool calling.
- Để thử Qwen cục bộ trên máy có GPU NVIDIA, chạy `make up LOCAL=1`. Lần đầu tải mô hình 2,7 GB; chế độ này chạy được khi chưa có `.llm.env`.
- Mật khẩu đăng nhập các trang nằm trong `.env`: `ANALYST_PASSWORD`, `VIEWER_PASSWORD`, `AIRFLOW_ADMIN_PASSWORD`, `GRAFANA_ADMIN_PASSWORD`, `LANGFUSE_ADMIN_PASSWORD` (email `admin@example.com`).

Nếu máy Windows chưa có `make`, chạy bằng Python từ thư mục repo:

```powershell
python -m scripts.ctl up
python -m scripts.verify
python -m tests.acceptance.run
```

Để dùng Qwen trong PowerShell, đặt `$env:LOCAL_LLM = '1'` trước khi gọi các lệnh trên.

| Lệnh | Việc |
|---|---|
| `make status` | trạng thái 22 container và địa chỉ các trang |
| `make test CASES=4,7,10 TEST_SEED=5` | chạy lại đúng một số case với đúng dữ liệu đã chọn |
| `make reseed SEED=777` | thay toàn bộ dữ liệu mẫu, chờ Gold khớp Postgres |
| `make up LOCAL=1` | thay mô hình cloud bằng Qwen chạy trên GPU NVIDIA 4 GB, không cần mạng sau khi đã tải; `make up` để quay về |
| `make load` | thử tải có số đo, khoảng 5 phút |
| `make chaos` | giết từng service rồi đo phục hồi, khoảng 15 phút (`ONLY=kafka` để chọn) |
| `make unit` | unit test và test luật SLO (cần [uv](https://docs.astral.sh/uv/)) |
| `make scan` | tìm giá trị bí mật bị lộ trong file, lịch sử git và log |
| `make stop` / `make reset CONFIRM=1` | dừng và giữ dữ liệu / xóa sạch dữ liệu |

## Hỏi thử

```bash
A=http://127.0.0.1:28101; PASS=$(sed -n 's/^ANALYST_PASSWORD=//p' .env)
T=$(curl -s $A/auth/login -H 'content-type: application/json' -d "{\"username\":\"analyst\",\"password\":\"$PASS\"}" | jq -r .access_token)
curl -s $A/chat -H "authorization: Bearer $T" -H 'content-type: application/json' -d '{"message":"Rà soát khách C-1001","thread_id":"demo"}' | jq
```

Câu hỏi tạo yêu cầu trả về `status: approval_required`. Duyệt bằng `POST /chat/resume` với `{"thread_id":"demo","approve":true}`.

## Cổng (chỉ bind 127.0.0.1)

| Cổng | Dịch vụ | Cổng | Dịch vụ |
|---|---|---|---|
| 28101 | agent-api (`/docs`) | 28109 | Langfuse |
| 28102 | Airflow | 28111 | research-agent (A2A) |
| 28103, 28104 | MinIO API, giao diện | 28112 | mcp-data |
| 28105 | Grafana | 28113 | mcp-knowledge |
| 28106 | Prometheus | 28114 | mcp-actions |
| 28107 | Qdrant | 28115 | Kafka Connect |
| 28108 | LiteLLM | 28116 | pipeline |

## Mã nguồn nằm ở đâu

| Thư mục | Nội dung |
|---|---|
| [compose.yaml](compose.yaml), [infra/](infra/) | 22 service, cấu hình Postgres, Connect, Airflow, LiteLLM, Prometheus, Grafana |
| [services/](services/) | pipeline, 3 MCP server, research-agent, sandbox-runner, agent-api; chung một [Dockerfile](services/Dockerfile) |
| [libs/day28/](libs/day28/) | JWT, ma trận quyền, đọc số tiền, client MCP dùng chung |
| [contracts/](contracts/), [data/documents/](data/documents/) | hợp đồng dữ liệu và 45 tài liệu chính sách |
| [scripts/](scripts/), [tests/](tests/) | `make up`, kiểm từng chặng, unit test, 10 case chấp nhận |
| [evidence/](evidence/) | đầu ra thật của từng chặng và từng lần chạy bộ chấp nhận |

Đọc thêm: [quyết định thiết kế](docs/DECISIONS.md), [báo cáo](submission/REPORT.md), [thành viên](TEAM.md). Đề bài gốc: [kiến trúc](docs/ARCHITECTURE.md), [service](docs/SERVICES.md), [dữ liệu](docs/DATA-SPEC.md), [API](docs/API-SPEC.md), [case chấp nhận](tests/ACCEPTANCE.md), [rubric](RUBRIC.md), [lỗi thường gặp](TROUBLESHOOTING.md).
