"""Tải mô hình embedding vào ./models/embed một lần, đúng revision đã ghim. Dùng image vLLM nên máy chủ không cần cài gì."""
import hashlib
import os
import subprocess
import sys
import urllib.request

from scripts.init_env import ROOT

IMAGE = "vllm/vllm-openai-cpu:v0.35.0"
REPO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
TARGET = ROOT / "models" / "embed"


def main() -> None:
    stamp = TARGET / ".revision"
    if stamp.exists() and stamp.read_text().strip() == REVISION:
        print("Mô hình embedding đã có sẵn.")
        return
    TARGET.mkdir(parents=True, exist_ok=True)
    code = (f"from huggingface_hub import snapshot_download; snapshot_download('{REPO}', revision='{REVISION}', local_dir='/out', "
            "allow_patterns=['*.json', 'model.safetensors', 'sentencepiece.bpe.model', '1_Pooling/*'])")
    r = subprocess.run(["docker", "run", "--rm", "--entrypoint", "python3", "-e", "HF_HUB_DISABLE_TELEMETRY=1", "-v", f"{TARGET}:/out", IMAGE, "-c", code],
                       env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    if r.returncode:
        raise SystemExit("Không tải được mô hình embedding. Kiểm tra mạng tới huggingface.co rồi chạy lại.")
    stamp.write_text(REVISION, newline="\n")
    print("Đã tải mô hình embedding.")


QWEN_URL = "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/Qwen3.5-4B-Q4_K_M.gguf"
QWEN_SHA256 = "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"


def qwen() -> None:
    """Tải Qwen (2,7 GB) vào ./models/qwen, kiểm SHA-256. Chỉ dùng khi chạy `make up LOCAL=1`."""
    target = ROOT / "models" / "qwen" / QWEN_URL.rsplit("/", 1)[1]
    if target.exists():
        print("Mô hình Qwen đã có sẵn.")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    part, digest = target.with_suffix(".part"), hashlib.sha256()
    with urllib.request.urlopen(QWEN_URL, timeout=60) as r, open(part, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
            digest.update(chunk)
    if digest.hexdigest() != QWEN_SHA256:
        part.unlink()
        raise SystemExit("File Qwen tải về không khớp SHA-256. Hãy chạy lại.")
    part.rename(target)  # chỉ có tên thật khi đã tải đủ và đúng
    print("Đã tải mô hình Qwen.")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
