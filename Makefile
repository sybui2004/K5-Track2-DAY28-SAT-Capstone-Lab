# Chỉ cần Docker, Python 3.11+ và make. Windows: chạy trong Git Bash.
PY ?= $(shell python3 -c "print('python3')" 2>/dev/null || echo python)
SEED ?= 28
export PYTHONUTF8 := 1
# LOCAL=1: mô hình chat chạy trên GPU của máy (cần NVIDIA, 4 GB VRAM)
export LOCAL_LLM := $(LOCAL)

.PHONY: help models up test load chaos verify stop status unit reseed reset scan
help:
	@echo "make models          tải mô hình embedding vào ./models (một lần)"
	@echo "make up              dựng cả hệ, chạy lại an toàn"
	@echo "make up LOCAL=1      như trên, nhưng mô hình chat là Qwen trên GPU của máy"
	@echo "make status          trạng thái 22 container và địa chỉ các trang"
	@echo "make test            10 case chấp nhận (CASES=4,7,10 TEST_SEED=5 để chọn)"
	@echo "make verify          kiểm từng chặng CP1..CP6 (CP=cp3 để chọn)"
	@echo "make load            thử tải có số đo (khoảng 5 phút)"
	@echo "make chaos           giết từng service, đo phục hồi (ONLY=kafka để chọn)"
	@echo "make unit            unit test và test SLO, cần uv"
	@echo "make scan            tìm bí mật bị lộ trong file, git và log"
	@echo "make reseed SEED=777 thay dữ liệu mẫu, chờ Gold khớp"
	@echo "make stop            dừng, giữ dữ liệu"
	@echo "make reset CONFIRM=1 xóa sạch dữ liệu"

models:
	@$(PY) -m scripts.fetch_model
up:
	@$(PY) -m scripts.ctl up
test:
	@$(PY) -m tests.acceptance.run $(if $(CASES),--cases $(CASES)) $(if $(TEST_SEED),--seed $(TEST_SEED)) $(if $(POISON),--poison $(POISON))
load:
	@$(PY) -m scripts.load
chaos:
	@$(PY) -m scripts.chaos $(ONLY)
verify:
	@$(PY) -m scripts.verify $(CP)
stop:
	@$(PY) -m scripts.ctl stop
status:
	@$(PY) -m scripts.ctl status
unit:
	uv run pytest -q
reseed:
	@$(PY) -m scripts.ctl reseed --seed $(SEED)
reset:
	@$(PY) -m scripts.ctl reset --confirm "$(CONFIRM)"
scan:
	@$(PY) -m scripts.scan_secrets
