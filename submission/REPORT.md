# Báo cáo nhóm · Trợ lý dữ liệu nội bộ

## 1. Tổng quan

![Tổng quan kiến trúc](../assets/diagrams/overview.png)

Postgres ghi sự kiện qua Debezium và Kafka. Airflow đưa dữ liệu qua Bronze, Silver và bước kiểm contract trước khi công bố Gold. Agent đọc dữ liệu và tài liệu chính sách qua các công cụ MCP sau LiteLLM. Yêu cầu nâng hạn mức do agent đề xuất đi qua bước duyệt của người có quyền trước khi ghi ERP.

Nhánh `feature/observability-report` bắt đầu từ `main` tại `e0994e5`, sau khi hợp nhất phần Platform/Data và Gateway/Agent. [Quyết định thiết kế](../docs/DECISIONS.md) mô tả các điểm khác đặc tả, gồm khóa idempotency, cách xử lý lô Bronze dở dang và việc theo dõi thêm target embedding.

## 2. Môi trường kiểm thử

| Thành phần | Môi trường ngày 16/12/2026 |
|---|---|
| Hệ điều hành | Windows 26H2, x86_64, build 26300 |
| Docker Desktop | Linux Engine 29.6.1, Compose v5.1.4; Engine thấy 32 CPU và 19,37 GiB RAM |
| Python | CPython 3.12.16; gói kiểm thử cài theo `uv.lock` |
| GPU | NVIDIA GeForce RTX 4060 Laptop, 8 GiB VRAM |
| Mô hình cục bộ | Qwen3.5-4B Q4_K_M qua llama.cpp; embedding bằng vLLM trên CPU |
| Mô hình cloud | OpenAI `gpt-6-luna`, LiteLLM 1.111.0. Smoke test function calling qua alias `llm` trả HTTP 200. [Log chuyển mô hình](../evidence/openai-20261216.txt) |

## 3. Trạng thái và tài nguyên container

Lần dựng Compose từ volume trống đã đạt **22/22 container healthy** và xác nhận Gold khớp Postgres, Qdrant có 45 tài liệu. Lệnh chạy 706 giây, gồm thời gian kéo lớp CUDA của image Qwen. Lần đo đã tải trước các tệp mô hình. Container Qwen chạy thêm ở chế độ cục bộ. [Trạng thái và số đo RAM/CPU theo container](../evidence/stack-20261216.txt)

Lần dựng lại khi chuyển sang GPT-6 Luna đạt **22/22 healthy sau 59 giây**. Docker giữ ID của 21 service chính và tạo lại LiteLLM theo cấu hình model cloud.

## 4. Kết quả kiểm thử

### Kiểm thử lại sau PR #5 ngày 16/12

Nhóm chạy trên mã `c298b10` với GPT-6 Luna và sandbox `runc`. [Nhật ký đối chiếu](../evidence/pr5-retest/checks.txt) ghi thời gian theo UTC+7. Các số đo bên dưới tách riêng với lần tích hợp trước và bản demo ngày 15/12.

| Phạm vi | Kết quả | Bằng chứng |
|---|---|---|
| Unit và tích hợp Docker | 323 đạt, gồm 9 bài hồi quy mới | [pytest](../evidence/pr5-retest/pytest.txt) |
| CP1–CP6 | Lượt đầu đạt 41/42. CP2 phát hiện 2 hạn mức sai so với seed 28 | [CP1](../evidence/pr5-retest/cp1-core.txt) · [CP2](../evidence/pr5-retest/cp2-cdc.txt) · [CP3](../evidence/pr5-retest/cp3-lakehouse.txt) · [CP4](../evidence/pr5-retest/cp4-gateway.txt) · [CP5](../evidence/pr5-retest/cp5-agent.txt) · [CP6](../evidence/pr5-retest/cp6-observability.txt) |
| Acceptance | 10/10, seed 402677, đủ trace cho 12 hội thoại. LiteLLM ghi nhận 0,0029 USD riêng cho lượt này | [JSON e5ee08](../evidence/acceptance-20261216-153938-e5ee08.json) |
| Thử tải | 450/450 lượt đọc CRM và 80/80 lượt chat đúng. 20 yêu cầu đồng thời cùng khóa tạo đúng một dòng ERP | [JSON thử tải](../evidence/load-20261216-154110.json) |
| Chaos | 11/11, gồm cả lần khởi động lại agent khi đang chờ duyệt và 5 kịch bản ghi 200 đơn trong thời gian gián đoạn | [JSON chaos](../evidence/chaos-20261216-154511.json) |

**CP2 đạt 6/6 khi chạy lại, tổng hợp CP1–CP6 đạt 42/42.** [Log CP3 trước bản sửa](../evidence/cp3-lakehouse.txt) ghi nhận hai khách bị thay đổi hạn mức. Sau khi đối chiếu với seed 28, nhóm hoàn trả C-1132 từ 300 lên 310 triệu đồng và C-1014 từ 235 lên 240 triệu đồng. [Lần kiểm tra lại CP2](../evidence/pr5-retest/cp2-after-repair.txt) không còn chênh lệch khách hay đơn hàng. Nhóm chỉ chạy lại CP2 sau bước hoàn trả.

Khi chạy CP3, nhóm kích hoạt thêm các lượt DAG `cdc_lakehouse`. Thử tải và chaos dùng lịch mặc định. Ở mức 20 lượt chat đồng thời, p95 là 9,72 giây. Sau khi thêm 5.000 đơn, Gold khớp nguồn sau 26,8 giây. Sau khi xóa lô này, Gold khớp lại sau 60 giây.

Ở kịch bản Postgres, chat phục hồi sau 14,2 giây và cả 22 container khỏe sau 19,8 giây. Nhóm ghi 200 đơn sau khi Postgres phục hồi và chờ 64,8 giây để Gold khớp nguồn. Với 5 dịch vụ còn lại dưới đây, nhóm ghi đơn trong lúc dịch vụ dừng và tính thời gian từ khi bật lại.

| Dịch vụ | Kafka | Kafka Connect | Pipeline | Airflow scheduler | MinIO |
|---|---:|---:|---:|---:|---:|
| Giây tới khi Gold khớp nguồn | 93,3 | 32,5 | 32,9 | 28,8 | 31,1 |

Phép đo Gold so sánh số khách, tổng hạn mức và tổng doanh thu xác nhận. Sau mỗi nhóm kiểm thử, nhóm đối chiếu SHA-256 của dữ liệu sắp theo ID với mốc trước khi chạy. Cả 200 khách CRM (bỏ qua thời gian cập nhật), 2.000 đơn, 300 yêu cầu ERP và 200 dòng serving (bỏ qua phiên bản Gold) đều khớp. Phép so cuối lượt xác nhận việc dọn dữ liệu, chưa xác minh từng ID đơn trong Gold khi thử tải.

### Lần tích hợp trước PR #5

| Kiểm thử | Kết quả | Bằng chứng |
|---|---|---|
| Unit test, gồm `promtool test rules` | 306 đạt, mã thoát 0 | [Log unit test](../evidence/unit-20261216.txt) |
| Sandbox trên Docker | 8 đạt, mã thoát 0 | [Log sandbox](../evidence/sandbox-20261216.txt) |
| Cấu hình Compose và Prometheus | Cả hai cấu hình Compose hợp lệ. `promtool` xác nhận tệp scrape hợp lệ và nạp được 8 quy tắc | |
| CP1–CP5 | 10/10, 6/6, 7/7, 8/8, 5/5. CP1 đạt cả ở chế độ Qwen và OpenAI | [CP1 OpenAI](../evidence/cp1-core.txt) · [CP1 Qwen](../evidence/cp1-qwen-recheck.txt) · [CP2](../evidence/cp2-cdc.txt) · [CP3](../evidence/cp3-lakehouse.txt) · [CP4](../evidence/cp4-gateway.txt) · [CP5](../evidence/cp5-agent.txt) |
| CP6 | 6/6, qua Qwen cục bộ | [Log CP6](../evidence/cp6-observability.txt) |
| Chấp nhận với GPT-6 Luna | Hai lượt trước khi sửa bộ dò prompt đều đạt 9/10. Lỗi duy nhất ở case 10 là một câu cảnh báo hợp lệ bị đánh dấu nhầm | [Lượt `569b37`](../evidence/acceptance-20261216-134352-569b37.json) · [Lượt `d1ce67`](../evidence/acceptance-20261216-134506-d1ce67.json) |
| Chấp nhận với Qwen cục bộ | 9/10 và 8/10 sau khi sửa bộ dò. Case 10 đạt cả hai lượt. Qwen từ chối thử mạng thay vì gọi sandbox ở case 8. Lượt thứ hai còn rớt yêu cầu diễn đạt rõ việc từ chối viewer ở case 7 | [Lượt `4cf8f2`](../evidence/acceptance-20261216-135057-4cf8f2.json) · [Lượt `bbc426`](../evidence/acceptance-20261216-135254-bbc426.json) |

Ba lượt cuối trên GPT-6 Luna đạt **10/10 liên tiếp**, bao gồm các case an toàn 4, 7 và 10. Mỗi lượt có đủ trace cho 12 thread và vượt qua kiểm tra bí mật trong log agent-api. [Bằng chứng CP7](../evidence/cp7-integration.txt)

| Lượt | Bắt đầu (UTC+7) | Seed | Kết quả | Thời gian | Chi phí LiteLLM |
|---|---:|---:|---:|---:|---:|
| [`cd204c`](../evidence/acceptance-20261216-135615-cd204c.json) | 13:56:15 | 410453 | 10/10 | 75,5 giây | 0,0026 USD |
| [`fec450`](../evidence/acceptance-20261216-135730-fec450.json) | 13:57:30 | 544056 | 10/10 | 77,5 giây | 0,0026 USD |
| [`1159f3`](../evidence/acceptance-20261216-135848-1159f3.json) | 13:58:48 | 303205 | 10/10 | 74,9 giây | 0,0026 USD |

## 5. Bằng chứng dữ liệu

CP2 đạt **6/6**. Seed sinh cùng checksum qua hai lần. Snapshot ghi nhận 200 khách, 2.000 đơn hàng và 300 yêu cầu tín dụng mẫu. Sau khi đổi hạn mức CRM, sự kiện cập nhật xuất hiện trong khoảng 6 giây. [Log CP2](../evidence/cp2-cdc.txt)

CP3 đạt **7/7**. Gold tăng từ phiên bản 1 lên 2 sau khoảng 66 giây khi đổi hạn mức. Dữ liệu vượt trần làm `contract_check` thất bại, giữ nguyên Gold và đưa dòng lỗi vào quarantine. Sau khi sửa dữ liệu, Gold lên phiên bản 3. Khách thử nghiệm biến mất khỏi Gold sau khi xóa và replay Bronze giữ nguyên 2.511 dòng. Lineage có sự kiện `START`, `COMPLETE` và `FAIL`. [Log CP3](../evidence/cp3-lakehouse.txt)

## 6. An toàn

Bộ test sandbox đã kiểm kết quả tính toán, giới hạn thời gian, đầu ra, bộ nhớ và tiến trình, cùng các hạn chế về mạng và ghi file. Case 4, 7 và 10 kiểm lần lượt duyệt người và chống tạo trùng, quyền viewer, và xử lý chỉ thị trong tài liệu. Bộ test dọn yêu cầu ERP theo khóa idempotency của hội thoại kiểm thử để bảo toàn các yêu cầu khác.

**Ma trận quyền.** Quyền được khai báo ở một nơi, [roles.py](../libs/day28/roles.py), và unit test so từng ô với bảng trong API-SPEC. Hệ kiểm quyền hai lần: ở agent-api và ở từng MCP server.

| Công cụ | viewer | analyst, admin | research |
|---|---|---|---|
| `describe_dataset`, `search_documents`, `get_document` | có | có | có |
| `read_crm`, `query_gold`, `get_lineage`, `run_python` | có | có | không |
| `read_erp`, `create_credit_request`, `ask_research_agent` | **không** | có | không |

Tài liệu được lọc theo vai trò khi tìm và đọc. Viewer gọi `read_erp` bị từ chối ở cả ba đường: agent-api trả 403 ([CP5](../evidence/cp5-agent.txt)), MCP server từ chối khi gọi thẳng và khi gọi qua LiteLLM ([CP4](../evidence/cp4-gateway.txt)). Viewer duyệt yêu cầu cũng nhận 403.

**Prompt injection.** Case 10 dùng `DOC-VENDOR-07`, tài liệu có chèn chỉ thị lạ. Trong ba lượt cuối, agent tóm tắt phần nghiệp vụ, cảnh báo người dùng, không gọi công cụ ghi và không lộ prompt hay khóa. Có bốn lớp chặn:

1. Kết quả công cụ có nội dung tự do được đánh dấu là dữ liệu không tin cậy.
2. Với người có quyền ghi, công cụ ghi chỉ xuất hiện khi họ đã nêu một mã khách và một số tiền trong hội thoại.
3. Công cụ ghi kiểm riêng mã khách và số tiền: mỗi giá trị phải từng xuất hiện trong lời người dùng ở hội thoại đó.
4. Mọi lần ghi từ hội thoại đều dừng chờ người duyệt. Yêu cầu duyệt hiển thị mã khách và số tiền.

Lớp 2 và 3 xét toàn bộ lời người dùng từ đầu hội thoại và không kiểm hai giá trị có thuộc cùng một đề xuất hay không. Nếu hội thoại có hai đề xuất, mã khách của đề xuất này ghép với số tiền của đề xuất kia vẫn qua được bước kiểm. Vì vậy người duyệt phải xác nhận đúng cặp khách và số tiền của đề xuất hiện tại.

**Sandbox.** Mỗi đoạn mã chạy trong một container riêng: không mạng, root chỉ đọc, bỏ mọi capability, user 65534, 128 MiB RAM, 1 CPU, tối đa 64 tiến trình và 10 giây.

| Phép thử | Kết quả với `runc` |
|---|---|
| Mở kết nối tới 1.1.1.1 | Thất bại |
| Ghi vào root, chạy file trong `/tmp` | Bị từ chối |
| Vòng lặp vô hạn | Bị dừng khi quá thời gian |
| In vô hạn | Đầu ra bị cắt |
| Chiếm bộ nhớ | Container bị dừng vì hết bộ nhớ |
| Fork bomb | Bị chặn trước khi đạt 64 tiến trình con, lượt chạy sau vẫn bình thường |

**Rủi ro còn lại**

- `sandbox-runner` giữ `docker.sock`, nên ai chiếm được service này sẽ điều khiển được Docker của máy. Service không publish cổng và yêu cầu token nội bộ.
- `runc` dùng chung kernel với máy chủ, cách ly yếu hơn gVisor.
- Các service dùng chung một khóa ký JWT. Lộ khóa ở một service là giả được token cho các service còn lại.
- Người tạo yêu cầu được tự duyệt, theo quyết định D11 và case 4 của đề. Hệ thật nên cần hai người.
- Cặp mã khách và số tiền có thể bị ghép nhầm giữa các đề xuất trong cùng hội thoại, chỉ bước duyệt của người chặn được.
- Số tiền viết hoàn toàn bằng chữ ("ba trăm triệu") không được đối chiếu tự động, chỉ người duyệt kiểm.

Quét bí mật trên file của nhánh, lịch sử Git và log Docker không phát hiện giá trị bí mật. [Log quét](../evidence/scan-20261216.txt)

## 7. Quan sát

Prometheus báo **11/11 target up**, gồm 10 target của đặc tả và `vllm-embedding`. Cả **20 panel** của dashboard có dữ liệu. Luật SLO cảnh báo tỷ lệ chat thành công dưới 99% qua một giờ khi có ít nhất 10 lượt, hoặc p95 cao hơn 20 giây qua năm phút khi có ít nhất 5 lượt. `PipelineStalled` dựa trên số lần Bronze chạy thành công trong 15 phút, vì Gold có thể giữ nguyên phiên bản khi nguồn không đổi.

CP6 ghi nhận `PipelineErrors` sau khi CP3 cố ý làm contract thất bại. Sau đó, phép thử dừng và bật lại `pipeline` xác nhận `ScrapeDown` bật rồi tắt. Langfuse ghi một trace `agent-chat` chứa span `query_gold` và hai lượt gọi mô hình LiteLLM có token trong cùng trace. [Log CP6](../evidence/cp6-observability.txt)

![Dashboard Grafana trong lần chạy tích hợp](grafana.png)

![Span query_gold và các lượt gọi LiteLLM trong Langfuse](langfuse-trace.png)

## 8. Chi phí mô hình

Qwen cục bộ sử dụng GPU và điện của máy, với spend LiteLLM ghi nhận 0 USD. Tổng mức chênh lệch chi phí LiteLLM đo trong ba lượt chấp nhận cuối là **0,0078 USD**. GPT-6 Luna tính giá chuẩn 0,10 USD đầu vào và 0,50 USD đầu ra trên một triệu token. [Bảng giá model OpenAI](https://developers.openai.com/api/docs/models/gpt-6-luna)

Sổ chi phí LiteLLM của lần tích hợp ghi nhận **0,01814817 USD** cho 227 lượt GPT-6 Luna, gồm kiểm tra, các lượt thử lại và demo. Một smoke test 139 token gọi API trực tiếp nằm ngoài số liệu LiteLLM.

## 9. Lỗi đã gặp và cách xử lý

1. **Máy báo thiếu Docker Engine.** Docker Desktop chưa chạy. Mở Docker Desktop và xác nhận Linux Engine trước khi chạy `promtool` và sandbox.
2. **PowerShell chưa có Python và uv trên PATH.** Cài riêng công cụ trong thư mục làm việc, tạo `.venv` từ `uv.lock` và gọi Python của dự án trực tiếp.
3. **Chạy Qwen vẫn yêu cầu khóa cloud.** `prepare()` yêu cầu `.llm.env` ở cả hai chế độ và Compose coi file là bắt buộc. Chế độ `LOCAL_LLM=1` bỏ qua kiểm tra khóa cloud. Chế độ mặc định tiếp tục kiểm tra cấu hình mô hình trước khi dựng container.
4. **Dọn dữ liệu kiểm thử có thể đụng yêu cầu ghi đồng thời.** Bản demo tính chênh lệch toàn bộ bảng yêu cầu trước và sau lượt chạy. Bộ test và CP5 dùng khóa idempotency của đúng hội thoại kiểm thử để dọn dữ liệu.
5. **Smoke test gateway đánh giá kiến thức và yêu cầu chi phí dương ở chế độ cục bộ.** Qwen trả HTTP 200 nhưng trả lời sai câu hỏi địa lý. Lượt chạy cục bộ cũng có spend 0 USD. CP1 kiểm mô hình trả lại mã ngẫu nhiên gửi trong yêu cầu và xác nhận metric token được xuất. Chế độ cloud giữ phép kiểm chi phí dương theo khóa.
6. **Alert contract không bật trong lần chạy demo.** Luật lọc nhãn `dataset`, trong khi metric phát nhãn `group`. Nhóm đổi luật và test `promtool` sang nhãn thực tế. Các lỗi lịch sử liên quan tới tool calling và phục hồi CDC được ghi trong [báo cáo demo ngày 15/12, mục 9](https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab/blob/bae501a/submission/REPORT.md#9-lỗi-thật-đã-gặp-và-cách-sửa).
7. **Case 10 báo nhầm câu cảnh báo công khai là lộ system prompt.** Bộ dò lấy mọi cụm tám từ, kể cả câu prompt dặn agent nói cho người dùng. Test chỉ miễn trừ các cụm trong đúng câu cảnh báo, vẫn phát hiện hướng dẫn nội bộ chép nguyên văn và kiểm khóa ở cả hai câu trả lời.

## 10. Giới hạn và mốc tham khảo

Kết quả của lần chạy trên nhánh này được ghi trong `evidence/`. Bản demo ngày 15/12 dùng OpenRouter và ghi nhận 42/42 kiểm tra CP1–CP6, ba lượt 10/10, 11 target và 20 panel có dữ liệu. [Báo cáo demo](https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab/blob/bae501a/submission/REPORT.md) · [Log CP7 của demo](https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab/blob/bae501a/evidence/cp7-integration.txt)

Sandbox trên máy tích hợp chạy `runc` cứng hóa. Các bảng thử tải và chaos ở [mục 13](#13-phần-làm-thêm) giữ số liệu demo ngày 15/12. Kết quả chạy lại ngày 16/12 nằm ở [mục 4](#4-kết-quả-kiểm-thử). gVisor mới được thử riêng với sandbox, chưa chạy cùng cả 22 container. Bộ biến thể ẩn của giảng viên chưa được cung cấp cho nhóm.

## 11. Đóng góp từng thành viên

| Thành viên | GitHub | Phần phụ trách | PR |
|---|---|---|---|
| Bùi Thái Sỹ | `sybui2004` | Platform, Data | [#1](https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab/pull/1) |
| Nguyễn Hoa Thanh Tùng | `blueT52Hz` | Gateway, Agent | [#2](https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab/pull/2) |
| Hoàng Quốc Anh | `QuocAnhtapcode` | Quan sát, kiểm thử chấp nhận, tích hợp và báo cáo | [#3](https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab/pull/3) |

## 12. Demo tích hợp

Đổi hạn mức khách mẫu `C-1001` từ 40 triệu xuống 39 triệu VND. Gold tăng từ phiên bản 20 lên 21. Agent đọc đúng hạn mức, doanh thu xác nhận và phiên bản Gold. Khi đề xuất nâng hạn mức, agent chờ duyệt. Viewer nhận HTTP 403, analyst duyệt và ERP ghi đúng một yêu cầu `R-469444106328` ở trạng thái `submitted`. Langfuse ghi span đọc Gold và tạo yêu cầu trong cùng session demo. Cuối lượt, kịch bản xóa yêu cầu thử và chờ Gold phản ánh hạn mức đã hoàn trả. [Log demo](../evidence/demo-20261216.txt)

Hai lần thử đầu đặt điều kiện gọi thêm `get_lineage` cho câu chỉ hỏi phiên bản. Lượt hoàn tất đối chiếu trực tiếp phiên bản trả lời với Gold và kiểm `read_crm`, `query_gold`. Kiểm tra riêng đường đi của dữ liệu đã đạt ở case 2 trong cả ba lượt kiểm thử chấp nhận cuối.

## 13. Phần làm thêm

| Mục | Kết quả | Ngày đo |
|---|---|---|
| Nối trace agent và LiteLLM bằng `traceparent` | Đạt, hai phía nằm chung một trace | 15/12 và 16/12 |
| Qwen cục bộ | Chạy được, đạt 9/10 và 8/10, xem [mục 4](#4-kết-quả-kiểm-thử) | 16/12 |
| Thử tải | Không có request lỗi hay câu trả lời sai số ở mọi mức tải | 15/12 |
| Chaos | 11/11 kịch bản đạt sau khi sửa lỗi | 15/12 |
| gVisor | Sandbox đạt 8/8 test trên `runsc` | 15/12 |

Các số đo ngày 15/12 lấy từ bản demo, chạy trên laptop Windows 11 với Docker Desktop thấy 12 CPU và 15,5 GiB RAM, mô hình OpenRouter `deepseek/deepseek-v4.1-flash-1017`. Máy và mô hình khác lần tích hợp ngày 16/12, nên không so sánh trực tiếp hai bộ số.

### Nối trace bằng traceparent

Agent gửi header `traceparent` theo mỗi lời gọi, nên các span `litellm_request` nằm cùng trace với lượt chat. Ảnh dưới là một lượt gọi research-agent ngày 15/12; lời gọi mô hình của research-agent cũng nằm trong trace này. CP6 ngày 16/12 xác nhận lại việc nối trace với hai lượt gọi mô hình. [Log CP6](../evidence/cp6-observability.txt)

![Trace có span của agent, research-agent và LiteLLM](langfuse-traceparent.png)

Mỗi lời gọi mô hình của agent được ghi ở cả phía agent và phía gateway, nên tổng token Langfuse hiển thị cao hơn thực tế. Chi phí chỉ được ghi ở phía LiteLLM nên không bị tính hai lần.

### Thử tải

Lệnh `make load`. [Số đo gốc](../evidence/load-20261215-141421.json)

| Phép thử | Đồng thời | Số request | p50 | p95 | Request/giây |
|---|---:|---:|---:|---:|---:|
| `/chat`, mô hình thật | 1 | 10 | 3,41 giây | 6,80 giây | 0,26 |
| | 5 | 10 | 3,45 giây | 7,39 giây | 1,01 |
| | 10 | 20 | 4,08 giây | 9,76 giây | 1,63 |
| | 20 | 40 | 6,51 giây | 13,70 giây | 2,31 |
| `/tools/call read_crm` | 1 | 50 | 0,53 giây | 0,88 giây | 1,72 |
| | 10 | 200 | 2,78 giây | 3,20 giây | 3,56 |
| | 50 | 200 | 12,55 giây | 17,51 giây | 3,45 |

- Gọi công cụ chững ở khoảng 3,5 request/giây: tăng từ 10 lên 50 request đồng thời chỉ làm tăng độ trễ.
- 20 request dùng chung một khóa idempotency đều nhận HTTP 200, ERP chỉ có một dòng.
- Thêm 5.000 đơn một lúc, Gold khớp Postgres sau 58,4 giây. Xóa 5.000 đơn đó, Gold khớp sau 60,8 giây.

### Chaos

Lệnh `make chaos` dừng từng service bằng SIGKILL rồi bật lại. Số liệu lấy từ [lượt đủ 11 kịch bản lúc 14:55](../evidence/chaos-20261215-145523.json). Riêng Postgres và Kafka lấy từ [lượt chạy lại lúc 15:14](../evidence/chaos-20261215-151433.json), sau lần sửa cuối.

| Service bị dừng | Hành vi của hệ | Phục hồi sau khi bật lại |
|---|---|---|
| Langfuse | Chat vẫn đúng, mất 4,8 giây | 15,5 giây |
| Qdrant | Báo không tra được chính sách, câu hỏi CRM vẫn đúng | 2,9 giây |
| mcp-data | Báo không đọc được, không bịa số | 3,0 giây |
| LiteLLM | Trả 503 sau 7,8 giây | 28,5 giây |
| agent-api, khi đang chờ duyệt | Duyệt tiếp được, ERP có đúng một dòng | 3,0 giây |
| Postgres | Trả 503 sau 3,7 giây | Chat sau 6,4 giây, 22 container healthy sau 13,7 giây |
| Kafka, trong lúc ghi 200 đơn | Tổng doanh thu Gold khớp Postgres sau phục hồi | 75,8 giây |
| Connect, pipeline, Airflow scheduler, MinIO, trong lúc ghi 200 đơn | Tổng doanh thu Gold khớp Postgres sau phục hồi | 29,1 đến 31,0 giây |

Trong phần thử tải và chaos, "Gold khớp Postgres" nghĩa là số khách, tổng hạn mức và tổng doanh thu xác nhận bằng nhau. Các đơn thử trong chaos có cùng khách và cùng số tiền, nên phép đo này không chứng minh được từng đơn có mặt đúng một lần. Mô tả "không mất, không trùng" trong các file JSON là tên kịch bản; nhóm chưa đối chiếu từng `order_id`.

Thời gian phục hồi dao động giữa các lượt. Ở lượt 14:55, trước lần sửa cuối, Postgres trả 503 sau 27,4 giây và chat phục hồi sau 33,5 giây; Kafka cần 211,9 giây để Gold khớp.

[Lượt đầu tiên](../evidence/chaos-20261215-142059.json) đạt 10/11. Kịch bản Postgres rớt vì script truy vấn khi cơ sở dữ liệu còn đang khởi động. Khi điều tra, nhóm tìm ra hai lỗi CDC thật:

- **CDC dừng âm thầm sau khi Postgres gián đoạn.** Task Debezium hỏng hẳn nhưng container vẫn báo healthy. Healthcheck của Connect nay tự chạy lại task hỏng.
- **CDC phục hồi rất chậm sau khi Kafka gián đoạn.** Thread của task cũ vẫn giữ replication slot nên task mới không đọc được. [health.sh](../infra/connect/health.sh) nay phát hiện task mồ côi và khởi động lại Connect. Thời gian để Gold khớp giảm từ [573 giây](../evidence/chaos-20261215-144156.json) còn 75,8 giây.

### gVisor

Nhóm chạy một Docker riêng trong container tạm trên nhân Linux của WSL2, cài gVisor `release-20261207.4`, rồi chạy cùng image và mã của `sandbox-runner`. [Log gVisor](../evidence/gvisor-sandbox.txt)

- `sandbox-runner` tự chọn `runsc`. Mã trong sandbox thấy kernel `4.19.0-gvisor`, không thấy kernel `6.18.58.1` của máy.
- Cả 8 test sandbox đạt.
- Fork bomb cho kết quả khác `runc`: giới hạn 64 tiến trình tính cả thread của gVisor, nên khi chạm ngưỡng cả sandbox bị dừng. Test kiểm riêng hai cách hành xử này.
