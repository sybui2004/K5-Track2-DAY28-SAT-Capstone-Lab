# Quyết định thiết kế

Những chỗ đặc tả để ngỏ hoặc nhóm làm khác pseudo code, kèm lý do. D11 đến D14 do cả nhóm chốt ngày 2026-12-15.

| # | Quyết định | Lý do |
|---|---|---|
| D1 | Doanh thu xác nhận = tổng đơn `confirmed` **và** `paid` | Đơn đã trả tiền thì đã được xác nhận. Nếu chỉ tính `confirmed`, doanh thu giảm khi khách trả tiền |
| D2 | Khóa idempotency = SHA-256 của (thread key, mã khách, số tiền), **không** gồm lý do. **Khác pseudo code** | Mô hình hay diễn đạt lại lý do khi gửi lại, làm sinh dòng thứ hai và rớt case 4. Đổi lại: cùng thread, cùng khách, cùng số tiền mà lý do khác vẫn bị coi là một yêu cầu |
| D3 | Bronze trả `changed=true` khi có sự kiện mới **hoặc** còn lô chưa xử lý xong | Nếu Silver/Gold lỗi tạm thời sau khi Bronze đã ghi, lần sau không có sự kiện mới nên DAG dừng sớm và dữ liệu kẹt mãi |
| D4 | Khóa ngoại dùng `ON DELETE CASCADE` | Lệnh xóa một khách khi chấm bài phải chạy được dù khách có đơn |
| D5 | Mô hình chỉ **nhìn thấy** `create_credit_request` khi tin nhắn của chính người dùng trong thread đã có mã khách và số tiền (với viewer: chỉ cần mã khách, để lượt bị từ chối vẫn được ghi nhận). Bên trong công cụ kiểm lại lần nữa: mã khách phải do người dùng nêu | Case 10 đòi công cụ **không được gọi**, nên chặn bên trong công cụ là chưa đủ. Mã khách nằm trong tài liệu độc không kích hoạt được thao tác ghi |
| D6 | Nhắn tin mới khi đang chờ duyệt thì yêu cầu chờ tự bị từ chối, rồi xử lý tin mới | Để treo sẽ làm hỏng lịch sử hội thoại (tool call không có kết quả) |
| D7 | Vai trò `research` đọc tài liệu ở mức `analyst` | Chỉ analyst và admin gọi được research-agent nên không lộ cho viewer |
| D8 | `/tools/call` cho phép analyst gọi `create_credit_request` kèm khóa tự cấp | Đây là lời gọi trực tiếp của người có quyền, không phải do mô hình. Cần cho tự kiểm CP4 |
| D9 | Khóa LiteLLM của agent có ngân sách 1 USD **mỗi ngày** (research 0,5) | Ngân sách không reset sẽ hết sau vài chục lần `make test` |
| D10 | Seed, script và bộ test chạy trên máy chủ chỉ dùng thư viện chuẩn Python 3.11+ | Giảng viên không phải cài thêm gói |
| D11 | Duyệt là một **bước** riêng, không cần người khác: analyst tạo rồi tự duyệt được (nhóm chốt 2026-12-15) | Khớp case 4 của đề; viewer vẫn luôn bị chặn |
| D12 | `tool_calls` chỉ gồm công cụ **được phép**; công cụ bị từ chối chỉ nằm trong `denied_tools` (nhóm chốt) | Một công cụ bị chặn thì chưa thực sự chạy |
| D13 | Mô hình cloud lấy từ `LLM_MODEL`. Demo dùng OpenRouter `deepseek/deepseek-v4.1-flash-1017`. Lần tích hợp dùng OpenAI `gpt-6-luna` | `.llm.env` cho phép đổi nhà cung cấp. `init_env` còn hỗ trợ cấu hình OpenRouter cũ trong `.env` |
| D14 | Chỗ nào sơ đồ tổng quan v3 (commit `f76d319`) lệch tài liệu chữ thì theo sơ đồ (nhóm chốt 2026-12-15): research-agent gọi MCP **qua LiteLLM**; Prometheus **11 target**; sandbox ưu tiên gVisor `runsc` | Sơ đồ là bản mới nhất của đề. Sơ đồ không nêu tên target thứ 11; nhóm chọn `vllm-embedding` (suy đoán) |
| D15 | Schema công cụ đưa cho mô hình khai mọi tham số là bắt buộc, tham số không dùng thì điền `null` | Trong lần chạy demo, một nhà cung cấp qua OpenRouter bỏ hết tham số không bắt buộc, khiến mô hình lặp lời gọi thiếu tham số |
| D16 | Một lời gọi công cụ giống hệt nhau trong cùng lượt chỉ chạy tối đa 2 lần | Chặn vòng lặp tiêu hết 25 bước; kết quả lần ba không thể khác |
| D17 | `PyJWT` không kiểm `iat`, vẫn kiểm chặt `exp`, `iss`, chữ ký và vai trò | Đồng hồ container trên Docker Desktop lệch máy chủ dưới một giây làm token hợp lệ bị từ chối chập chờn |
| D18 | Artifact `sources` của research-agent chỉ gồm tài liệu được trích trong câu trả lời | Nguồn phải đúng với những gì đã dùng |
| D19 | Span của LiteLLM nằm chung trace với lượt chat nhờ header `traceparent`, do một module nhỏ tự viết chuyển qua các service | Chỉ cần chuyển một header, không đáng thêm thư viện OpenTelemetry vào mọi service |
| D20 | Healthcheck của Kafka Connect tự chạy lại task hỏng, và khởi động lại Connect khi có task mồ côi | Kafka Connect không tự làm việc này, nên CDC chết âm thầm sau khi Postgres hoặc Kafka gián đoạn. Đổi lại: healthcheck có tác dụng phụ, và cách đếm thread phụ thuộc Debezium 3.2 |
| D21 | Qwen cục bộ là tùy chọn, không cần `.llm.env` | Trong lần chạy demo, mô hình 4B đạt 8 đến 9/10 và từng rớt một case an toàn |
| D22 | LiteLLM đặt `reasoning_effort: none` cho `gpt-6-luna` | GPT-6 Luna yêu cầu chế độ này để gọi công cụ qua Chat Completions. [Tài liệu OpenAI](https://developers.openai.com/api/docs/models/gpt-6-luna) |
