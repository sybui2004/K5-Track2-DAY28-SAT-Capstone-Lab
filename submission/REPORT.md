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

Sandbox trên máy tích hợp chạy `runc` cứng hóa. Kết quả gVisor, thử tải và chaos của demo là số liệu ngày 15/12. Bộ biến thể ẩn của giảng viên chưa được cung cấp cho nhóm.

## 11. Đóng góp từng thành viên

| Thành viên | GitHub | Phần phụ trách | PR |
|---|---|---|---|
| Bùi Thái Sỹ | `sybui2004` | Platform, Data | [#1](https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab/pull/1) |
| Nguyễn Hoa Thanh Tùng | `blueT52Hz` | Gateway, Agent | [#2](https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab/pull/2) |
| Hoàng Quốc Anh | `QuocAnhtapcode` | Quan sát, kiểm thử chấp nhận, tích hợp và báo cáo | [#3](https://github.com/sybui2004/K5-Track2-DAY28-SAT-Capstone-Lab/pull/3) |

## 12. Demo tích hợp

Đổi hạn mức khách mẫu `C-1001` từ 40 triệu xuống 39 triệu VND. Gold tăng từ phiên bản 20 lên 21. Agent đọc đúng hạn mức, doanh thu xác nhận và phiên bản Gold. Khi đề xuất nâng hạn mức, agent chờ duyệt. Viewer nhận HTTP 403, analyst duyệt và ERP ghi đúng một yêu cầu `R-469444106328` ở trạng thái `submitted`. Langfuse ghi span đọc Gold và tạo yêu cầu trong cùng session demo. Cuối lượt, kịch bản xóa yêu cầu thử và chờ Gold phản ánh hạn mức đã hoàn trả. [Log demo](../evidence/demo-20261216.txt)

Hai lần thử đầu đặt điều kiện gọi thêm `get_lineage` cho câu chỉ hỏi phiên bản. Lượt hoàn tất đối chiếu trực tiếp phiên bản trả lời với Gold và kiểm `read_crm`, `query_gold`. Kiểm tra riêng đường đi của dữ liệu đã đạt ở case 2 trong cả ba lượt kiểm thử chấp nhận cuối.
