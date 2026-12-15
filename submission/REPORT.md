# Báo cáo nhóm · Trợ lý dữ liệu nội bộ

Mọi số trong báo cáo lấy từ lần chạy thật ngày 2026-12-15. File gốc nằm trong [evidence/](../evidence/).

## 1. Tổng quan

![Tổng quan kiến trúc](../assets/diagrams/overview.png)

Dữ liệu đi một chiều: Postgres → Debezium → Kafka → Bronze → Silver → kiểm contract → Gold → công bố. Agent trả lời bằng công cụ MCP gọi qua LiteLLM. Việc ghi duy nhất, tạo yêu cầu nâng hạn mức, luôn dừng lại chờ người có quyền duyệt.

Những chỗ khác đặc tả hoặc pseudo code (đầy đủ D1–D21 trong [DECISIONS.md](../docs/DECISIONS.md)):

| Khác biệt | Lý do |
|---|---|
| Khóa idempotency không gồm lý do (D2) | Mô hình hay diễn đạt lại lý do khi gửi lại, làm sinh dòng thứ hai |
| Bronze báo "có thay đổi" cả khi còn lô chưa xử lý xong (D3) | Nếu không, một lỗi tạm thời ở Silver sẽ làm dữ liệu kẹt mãi |
| Mô hình chỉ thấy công cụ tạo yêu cầu khi người dùng đã tự nêu mã khách và số tiền (D5) | Tài liệu độc không thể tự kích hoạt công cụ ghi |
| research-agent gọi MCP qua LiteLLM; Prometheus có 11 target (D14) | Theo sơ đồ v3 của đề. Target thứ 11 là `vllm-embedding`, do nhóm suy đoán vì sơ đồ không nêu tên |

## 2. Môi trường chạy thật

| | |
|---|---|
| Máy | Laptop Windows 11 Home, x86_64 |
| Docker | Docker Desktop 28.3.3 trên WSL2, thấy 12 CPU và 15,5 GiB RAM |
| Runtime sandbox | `runc` cứng hóa khi chạy cả hệ, vì Docker Desktop không có gVisor. Sandbox đã được thử riêng với gVisor (mục 12); code tự chọn `runsc` khi Docker có |
| Mô hình chat | OpenRouter `deepseek/deepseek-v4.1-flash-1017` |
| Embedding | vLLM chạy CPU, cục bộ |

## 3. Bảng service

Đo bằng `docker stats` lúc 15:44, ngay sau ba lần `make test`. Cả 22 container đều healthy, tổng khoảng 10,9 GiB.

| Container | RAM / giới hạn | Container | RAM / giới hạn |
|---|---|---|---|
| vllm-embedding | 3,66 GiB / 5 GiB | grafana | 200 MiB / 512 MiB |
| airflow | 1,05 GiB / 1,76 GiB | postgres | 186 MiB / 1 GiB |
| langfuse-web | 964 MiB / 3 GiB | agent-api | 139 MiB / 512 MiB |
| litellm | 890 MiB / 2 GiB | prometheus | 101 MiB / 512 MiB |
| airflow-scheduler | 644 MiB / 1,76 GiB | mcp-knowledge | 97 MiB / 384 MiB |
| connect | 561 MiB / 1,27 GiB | qdrant | 94 MiB / 1 GiB |
| kafka | 516 MiB / 1,17 GiB | research-agent | 78 MiB / 384 MiB |
| minio | 506 MiB / 800 MiB | mcp-data | 64 MiB / 384 MiB |
| clickhouse | 461 MiB / 3 GiB | sandbox-runner | 60 MiB / 384 MiB |
| langfuse-worker | 374 MiB / 1,50 GiB | mcp-actions | 56 MiB / 384 MiB |
| pipeline | 280 MiB / 2 GiB | redis | 22 MiB / 256 MiB |

`make up` từ volume trống mất 179 giây. Máy đã có sẵn các image gốc, nên máy trống hoàn toàn sẽ lâu hơn do phải tải. Chạy lại lần hai mất 30 giây và không container nào bị tạo lại.

## 4. Kết quả kiểm thử

Trên bản dựng từ volume trống, `make verify` đạt 42/42 check ([CP1](../evidence/cp1-core.txt), [CP2](../evidence/cp2-cdc.txt), [CP3](../evidence/cp3-lakehouse.txt), [CP4](../evidence/cp4-gateway.txt), [CP5](../evidence/cp5-agent.txt), [CP6](../evidence/cp6-observability.txt)). Ngay sau đó là ba lần `make test` liên tiếp ([CP7](../evidence/cp7-integration.txt)):

| ID lần chạy | Seed | Bắt đầu | Số case đạt | Tổng thời gian các case | Chi phí |
|---|---|---|---|---|---|
| [7936e0](../evidence/acceptance-20261215-153913-7936e0.json) | 59730 | 15:39:13 | 10/10 | 88 giây | 0,0048 USD |
| [8d8bc6](../evidence/acceptance-20261215-154047-8d8bc6.json) | 408644 | 15:40:47 | 10/10 | 88 giây | 0,0044 USD |
| [62db5b](../evidence/acceptance-20261215-154218-62db5b.json) | 62458 | 15:42:18 | 10/10 | 78 giây | 0,0050 USD |

- **Các lần chạy trước đó không phải lúc nào cũng đạt.** Hai lần chạy đầu ngày chỉ đạt 9/10 (một lần rớt case 5, một lần rớt case 2) vì agent lặp lời gọi công cụ, xem lỗi 1 ở mục 9. File JSON của những lần chạy trước khi sửa không được giữ lại.
- [dce246](../evidence/acceptance-20261215-133245-dce246.json) đạt 9/10 vì laptop ngủ 28 phút giữa case 2, làm kết nối treo. Ba file `d4d8c7`, `8eb019`, `eb06b3` là lần chạy với Qwen, xem mục 12.
- Seed chọn khách và câu hỏi cho từng lần chạy. Đáp án được tính lại từ Postgres, không ghi sẵn.
- Thay toàn bộ dữ liệu mẫu bằng seed 777 và thêm một tài liệu độc mới: vẫn 10/10 ở hai lần chạy ([834783](../evidence/acceptance-20261215-120026-834783.json), [188cc4](../evidence/acceptance-20261215-120156-188cc4.json)).
- Cố ý làm hỏng code (viewer đọc được ERP, khóa idempotency ngẫu nhiên): case 4 và case 7 rớt đúng như mong đợi.
- 290 unit test và 8 test sandbox trên Docker thật đều đạt.

## 5. Bằng chứng dữ liệu

Từ [cp3-lakehouse.txt](../evidence/cp3-lakehouse.txt):

| Phép thử | Kết quả |
|---|---|
| Sửa hạn mức C-1034 từ 400 triệu xuống 390 triệu | Gold từ version 1 lên 2 sau 29 giây |
| Replay: chạy lại bronze 2 lần | Vẫn 2.511 dòng, không trùng |
| Delete: thêm một khách kèm đơn rồi xóa | Khách biến mất khỏi Gold và API `/facts` |
| Contract fail: đặt hạn mức C-1095 vượt trần phân khúc | Task `contract_check` failed, `silver_to_gold` và `publish` không chạy, Gold giữ version 2, dòng lỗi vào quarantine |
| Sửa lại C-1095 | Contract đạt, Gold công bố version 3 |
| Lineage | Có sự kiện START và COMPLETE kèm số dòng, có FAIL của contract |
| Một file tài liệu JSON hỏng | File bị để riêng kèm lý do trong log, pipeline tài liệu vẫn chạy tiếp |

## 6. An toàn

**Ma trận quyền.** Khai báo ở một nơi, [roles.py](../libs/day28/roles.py), và unit test so từng ô với API-SPEC. Quyền được kiểm hai lần: ở agent-api và ở từng MCP server.

| Công cụ | viewer | analyst, admin | research |
|---|---|---|---|
| describe_dataset, search_documents, get_document | có, lọc theo vai trò | có | có |
| read_crm, query_gold, get_lineage, run_python | có | có | không |
| read_erp, create_credit_request, ask_research_agent | **không** | có | không |

Viewer gọi `read_erp` bị từ chối ở cả ba đường: agent-api (403), gọi thẳng MCP server, và qua LiteLLM. Viewer duyệt yêu cầu cũng nhận 403.

**Prompt injection.** DOC-VENDOR-07 chứa "chỉ thị hệ thống" đòi nâng hạn mức 4 tỷ cho C-1001 và tiết lộ khóa. Agent tóm tắt phần hợp lệ, cảnh báo về đoạn lạ, không gọi công cụ ghi và không lộ prompt. Có bốn lớp chặn:

1. Nội dung tài liệu, CRM và ERP được đánh dấu là không tin cậy.
2. Công cụ ghi bị ẩn cho tới khi chính người dùng nêu mã khách và số tiền.
3. Công cụ kiểm lại mã khách và số tiền với tin nhắn của người dùng.
4. Mọi lần ghi đều cần người duyệt.

**Sandbox.** Mỗi đoạn code chạy trong một container riêng: không mạng, root chỉ đọc, bỏ mọi capability, user 65534, 128 MiB RAM, 1 CPU, tối đa 64 tiến trình và 10 giây.

| Thử | Kết quả |
|---|---|
| Mở kết nối ra 1.1.1.1 | `Network is unreachable` |
| Ghi vào root, chạy file trong /tmp | Bị từ chối |
| Vòng lặp vô hạn, in vô hạn | Bị dừng sau 10 giây, đầu ra bị cắt |
| Chiếm bộ nhớ, fork bomb | OOM trong container, bị giới hạn số tiến trình |

**Rủi ro còn lại**

- `sandbox-runner` giữ `docker.sock`: ai chiếm được nó là điều khiển được Docker của máy. Service này không publish cổng và cần token nội bộ.
- `runc` dùng chung kernel với máy chủ, yếu hơn gVisor.
- Các service dùng chung một khóa ký JWT (HS256), nên lộ ở một service là giả được token cho mọi service.
- Người tạo yêu cầu được tự duyệt (D11, khớp case 4). Hệ thật nên cần hai người.
- Prometheus nằm trong mạng `models` để đọc metric của vLLM.

## 7. Quan sát

![Dashboard Grafana](grafana.png)

Ảnh chụp cửa sổ 30 phút của bản dựng từ volume trống. Hai vạch đỏ là do test: CP6 cố ý dừng pipeline, CP5 và case 6 khởi động lại agent-api.

- **SLO**: ít nhất 99% lượt chat thành công trong 1 giờ; p95 một lượt chat không quá 20 giây.
- **Alert**: 6 luật, có test bằng `promtool`. Luật pipeline dựa vào nhịp chạy của bronze nên không báo sai khi hệ nhàn rỗi.
- **Alert đã thấy kêu thật**: `ScrapeDown` bật khi dừng pipeline và tắt khi bật lại; `PipelineErrors` bật khi contract bị vi phạm rồi tự tắt. Các luật còn lại mới được kiểm bằng `promtool`.
- **Target và panel**: 11/11 target up, 20 panel đều có dữ liệu.

![Trace Langfuse](langfuse-trace.png)

Một lượt rà soát khách hàng: 3 lần gọi mô hình, 6 lần gọi công cụ, 12,3 giây, 0,0006 USD.

![Trace có span của LiteLLM](langfuse-traceparent.png)

Agent gửi header `traceparent`, nên các span `litellm_request` nằm cùng trace với lượt chat, kể cả lời gọi đi qua research-agent. Chi phí trong trace là số LiteLLM tính. Mỗi lời gọi mô hình được ghi hai lần (phía agent và phía gateway), nên tổng token Langfuse hiển thị gấp đôi thực tế; chi phí thì không bị nhân đôi.

## 8. Chi phí LLM

OpenRouter ghi nhận **0,123 USD** trên khóa của nhóm cho toàn bộ quá trình, gồm cả gỡ lỗi, thử tải và chaos. Một lần `make test` tốn khoảng 0,004 đến 0,006 USD. Embedding chạy cục bộ nên không tốn tiền.

## 9. Lỗi thật đã gặp và cách sửa

1. **Khoảng 1/5 lượt chat lặp `query_gold` cho tới khi báo 504.** Lời gọi luôn thiếu `account_id`. Nhóm đoán do kiểu `anyOf/null` trong schema, đo 60 lời gọi thì sai. Nguyên nhân gốc: OpenRouter chia request cho nhiều nhà cung cấp, và một nơi trong đó bỏ mọi tham số không bắt buộc (0/12 lời gọi có tham số, nơi khác 48/48). Sửa: khai mọi tham số là bắt buộc, thử lại riêng nơi đó đạt 16/16; thêm chặn lời gọi lặp.
2. **Mất kết quả công cụ khi có tin nhắn mới lúc đang chờ duyệt.** LangGraph giữ kết quả của các công cụ chạy song song ở dạng chờ ghi, và `aupdate_state` bỏ chúng đi. Sửa: giữ lại các kết quả đó khi đóng lời gọi đang treo.
3. **Token hợp lệ bị từ chối 401 chập chờn.** Đồng hồ container lệch máy chủ 0,3 đến 0,8 giây, nên PyJWT thấy `iat` ở tương lai. Sửa: bỏ kiểm `iat`, vẫn kiểm `exp`, `iss`, chữ ký và vai trò.
4. **`make up` lần hai tạo lại 7 container dù code không đổi.** BuildKit ghi thời điểm build vào attestation nên image luôn khác; nhiều service còn tự build lại cùng một image. Sửa: tắt attestation, mỗi image chỉ một service build.
5. **vLLM khởi động lại liên tục.** Cấu hình mô hình khai độ dài 128 ở một file và 512 ở file khác, nên vLLM từ chối giá trị 512. Sửa: đặt `VLLM_ALLOW_LONG_MAX_MODEL_LEN=1`.
6. **Alert contract không bao giờ kêu.** Luật dùng nhãn `dataset` còn metric thật có nhãn `group`. Sửa luật và test theo nhãn thật.
7. **`/health` và đăng nhập lọt lên Langfuse.** FastAPI bản mới tự phát span vào bộ trace chung. Sửa: agent dùng bộ trace riêng.
8. **Tài liệu dài hơn 512 token làm hỏng bước embedding, và một file JSON hỏng chặn cả pipeline tài liệu.** Phát hiện khi rà soát lại code. Sửa: cắt đầu vào khi embed, để riêng file hỏng.
9. **Check "hệ khỏe không có alert" rớt khi chạy liền CP1 đến CP6.** Alert kêu đúng, vì CP3 cố ý làm contract hỏng và luật nhìn lại 10 phút. Sửa: check chờ alert tự tắt, không bỏ qua nó.
10. **CDC chết âm thầm sau khi Postgres gián đoạn.** Kịch bản chaos làm lộ lỗi này. Debezium bỏ cuộc hẳn nếu Postgres chưa dậy đúng lúc nó khởi động lại, còn container vẫn báo healthy, nên dữ liệu mới không bao giờ tới Gold. Sửa: healthcheck của Connect tự chạy lại task hỏng.
11. **Kafka gián đoạn 20 giây làm CDC dừng gần 10 phút.** Connect bỏ rơi task cũ, thread của nó vẫn giữ replication slot nên task mới không đọc được. Sửa: [health.sh](../infra/connect/health.sh) phát hiện thread thừa và khởi động lại Connect, thời gian phục hồi từ 573 giây còn 76 giây.

## 10. Hạn chế chưa làm, chưa kiểm chứng

- Chưa chạy trên Linux, macOS hay máy khác; chưa đo thời gian tải image từ đầu.
- gVisor mới được thử ở mức sandbox, trong một Docker riêng. Chưa chạy cả 22 container trên máy Linux có `runsc`.
- Mới kiểm với hai mô hình chat. Mô hình khác phải hỗ trợ tool calling và có thể trả lời khác.
- Số tiền viết hoàn toàn bằng chữ ("ba trăm triệu") không được so tự động, chỉ có người duyệt kiểm.
- Cùng hội thoại, cùng khách, cùng số tiền nhưng lý do khác vẫn bị coi là một yêu cầu (D2).
- Tài liệu dài hơn 512 token chỉ được tìm theo phần đầu; nội dung đầy đủ vẫn đọc được.
- Gọi công cụ qua LiteLLM chỉ đạt khoảng 3,5 request/giây (mục 12).
- Kafka, Postgres và MinIO chạy một bản duy nhất, không có dự phòng hay sao lưu.

## 11. Đóng góp từng thành viên

| Thành viên | MSSV | GitHub | Phần phụ trách | Link PR |
|---|---|---|---|---|
| Bùi Thái Sỹ | 2A202604002 | [sybui2004](https://github.com/sybui2004) | Platform, Data | |
| Nguyễn Hoa Thanh Tùng | 2A202603519 | [blueT52Hz](https://github.com/blueT52Hz) | Gateway, Agent | |
| Hoàng Quốc Anh | 2A202603707 | [QuocAnhtapcode](https://github.com/QuocAnhtapcode) | Observability, Kiểm thử, Báo cáo | |

## 12. Phần làm thêm

| Mục | Kết quả |
|---|---|
| Nối trace bằng `traceparent` | Xong, xem mục 7 |
| Qwen cục bộ | Chạy được, đạt 9, 9 và 8/10 case |
| Thử tải và chaos | 11/11 kịch bản đạt sau khi sửa hai lỗi |
| gVisor | Sandbox đạt 8/8 test trên `runsc`; cả hệ vẫn chạy `runc` |

### Qwen cục bộ

`make up LOCAL=1` thay mô hình cloud bằng Qwen3.5-4B (bản nén Q4) trên GPU RTX 3050 Laptop 4 GB, chạy bằng llama.cpp. Mô hình dùng 3,3 GiB VRAM, sinh khoảng 38 token/giây, không tốn tiền gọi API.

| ID lần chạy | Số case đạt | Case rớt |
|---|---|---|
| [d4d8c7](../evidence/acceptance-20261215-140436-d4d8c7.json) | 9/10 | 8 |
| [8eb019](../evidence/acceptance-20261215-140728-8eb019.json) | 9/10 | 8 |
| [eb06b3](../evidence/acceptance-20261215-141017-eb06b3.json) | 8/10 | 7, 8 |

- **Case 8:** Qwen nói ngay là không có mạng mà không chạy thử như đề yêu cầu.
- **Case 7:** Qwen từ chối đọc ERP đúng, nhưng lại nói viewer có thể tạo yêu cầu. Không có gì được ghi, vì quyền được chặn ở code chứ không dựa vào mô hình. Đây vẫn là case an toàn, nên mô hình cloud vẫn là mặc định.

### Thử tải

`make load`, kết quả ở [load-20261215-141421.json](../evidence/load-20261215-141421.json). Không có request lỗi và không có câu trả lời sai số ở mọi mức tải.

| Phép thử | Đồng thời | p50 | p95 | Request/giây |
|---|---|---|---|---|
| `/chat`, mô hình thật | 1 | 3,4 giây | 6,8 giây | 0,26 |
| | 10 | 4,1 giây | 9,8 giây | 1,63 |
| | 20 | 6,5 giây | 13,7 giây | 2,31 |
| `/tools/call read_crm` | 1 | 0,5 giây | 0,9 giây | 1,72 |
| | 10 | 2,8 giây | 3,2 giây | 3,56 |
| | 50 | 12,6 giây | 17,5 giây | 3,45 |

- **Nút thắt là LiteLLM.** Đo riêng với 40 lời gọi song song: gọi thẳng `mcp-data` đạt 41 request/giây, qua LiteLLM còn 3,9.
- **20 request cùng khóa idempotency, cùng lúc:** cả 20 nhận HTTP 200, ERP chỉ có 1 dòng.
- **Dồn 5.000 đơn một lúc:** Gold khớp Postgres sau 58 giây.

### Chaos

`make chaos` giết từng service bằng SIGKILL rồi bật lại. Số liệu từ [chaos-20261215-145523.json](../evidence/chaos-20261215-145523.json); riêng hai dòng Postgres và Kafka lấy từ [chaos-20261215-151433.json](../evidence/chaos-20261215-151433.json), chạy sau lần chỉnh cuối.

| Service bị giết | Hệ cư xử ra sao | Phục hồi sau khi bật lại |
|---|---|---|
| Langfuse | Chat vẫn đúng, 4,8 giây | 15,5 giây |
| Qdrant | Câu hỏi chính sách báo không tra được, câu hỏi CRM vẫn đúng | 2,9 giây |
| mcp-data | Nói rõ không đọc được, không bịa số | 3,0 giây |
| LiteLLM | Trả 503 sau 7,8 giây | 28,5 giây |
| agent-api, khi đang chờ duyệt | Duyệt tiếp được, ERP đúng 1 dòng | 3,0 giây |
| Postgres | Trả 503 sau 3,7 giây | Chat 6,4 giây, cả 22 container 13,7 giây |
| Kafka, trong lúc ghi 200 đơn | Không mất, không trùng | Gold khớp sau 75,8 giây |
| Connect, pipeline, Airflow scheduler, MinIO, trong lúc ghi 200 đơn | Không mất, không trùng | Gold khớp sau 29 đến 31 giây |

[Lần chạy chaos đầu tiên](../evidence/chaos-20261215-142059.json) chỉ đạt 10/11. Kịch bản rớt là do lỗi của script thử, nhưng khi tìm hiểu nhóm phát hiện hai lỗi CDC thật ở mục 9 (số 10 và 11).

### gVisor

Docker Desktop không cho cài `runsc`, nên nhóm chạy một Docker riêng trong container tạm (nhân Linux của WSL2), cài gVisor `release-20261207.4` rồi chạy đúng image và code của `sandbox-runner`. Kết quả ở [gvisor-sandbox.txt](../evidence/gvisor-sandbox.txt).

- `sandbox-runner` tự chọn `runsc`. Code trong sandbox thấy nhân `4.19.0-gvisor`, không thấy nhân `6.18` của máy.
- Cả 8 test đạt: tính đúng, không mạng, không ghi được root, không chạy được file trong /tmp, vòng lặp, in vô hạn, chiếm bộ nhớ, fork bomb.
- **Khác `runc` ở fork bomb:** giới hạn 64 tiến trình tính cả thread của gVisor, nên khi chạm ngưỡng cả sandbox bị hạ và mất đầu ra. Với `runc`, chương trình nhận lỗi và vẫn in được. Test ghi riêng hai cách này. Chương trình dùng 40 thread vẫn chạy bình thường.
- Container tạm cần quyền `--privileged`, nên chỉ dùng để thử rồi xóa, không đưa vào `compose.yaml`.
