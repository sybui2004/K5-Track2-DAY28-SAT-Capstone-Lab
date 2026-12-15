"""Tạo .env (bí mật ngẫu nhiên) và .llm.env. Chỉ dùng thư viện chuẩn. Không bao giờ ghi đè giá trị đã có."""
import base64
import os
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PG_VOLUME = "vin-day28_pgdata"
KEY_NAMES = ("LLM_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")


def parse(path: Path) -> dict[str, str]:
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                name, value = line.split("=", 1)
                values[name.strip()] = value.strip().strip("\"'")
    return values


def new_secret(name: str) -> str:
    if name == "AIRFLOW_FERNET_KEY":
        return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    if name == "LANGFUSE_ENCRYPTION_KEY":
        return secrets.token_hex(32)
    if name == "LANGFUSE_PUBLIC_KEY":
        return "pk-lf-" + secrets.token_hex(16)
    if name == "LANGFUSE_SECRET_KEY":
        return "sk-lf-" + secrets.token_hex(16)
    if name.startswith("LITELLM_") and name != "LITELLM_DB_PASSWORD":
        return "sk-" + secrets.token_hex(16)
    return secrets.token_hex(16)


def write_private(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")
    os.chmod(path, 0o600)


def is_db_password(name: str) -> bool:
    return name.endswith("_DB_PASSWORD") or name in ("PG_ADMIN_PASSWORD", "CDC_PASSWORD")


def ensure(env_path: Path, example_path: Path, volume_exists: bool) -> list[str]:
    """Sinh mọi biến còn trống. Trả tên các biến vừa sinh."""
    current = parse(env_path)
    missing = [name for name in parse(example_path) if not current.get(name)]
    if volume_exists and (not env_path.exists() or any(is_db_password(n) for n in missing)):
        raise SystemExit(
            f"Volume {PG_VOLUME} đã có dữ liệu nhưng .env thiếu mật khẩu cũ. Khôi phục .env, "
            "hoặc xóa toàn bộ dữ liệu bằng: make reset CONFIRM=1"
        )
    if not missing:
        return []
    empty = {n for n in missing}
    lines = env_path.read_text(encoding="utf-8-sig").splitlines() if env_path.exists() else []
    kept = [l for l in lines if l.split("=", 1)[0].strip() not in empty or l.lstrip().startswith("#")]
    write_private(env_path, "\n".join(kept + [f"{n}={new_secret(n)}" for n in missing]).lstrip("\n") + "\n")
    return missing


def ensure_llm(env_path: Path, llm_path: Path) -> None:
    """Giữ nguyên .llm.env nếu đã có khóa; nếu chưa, dựng từ OPENROUTER_* trong .env."""
    if any(parse(llm_path).get(n) for n in KEY_NAMES):
        return
    env = parse(env_path)
    key, model = env.get("OPENROUTER_API_KEY"), env.get("OPENROUTER_MODEL")
    if not key or not model:
        raise SystemExit(
            "Thiếu khóa mô hình. Tạo file .llm.env gồm hai dòng:\n"
            "  LLM_API_KEY=<khóa của bạn>\n  LLM_MODEL=openrouter/<nhà cung cấp>/<mô hình>"
        )
    model = model if model.startswith("openrouter/") else f"openrouter/{model}"
    write_private(llm_path, f"LLM_API_KEY={key}\nLLM_MODEL={model}\n")


def volume_exists(name: str) -> bool:
    return subprocess.run(["docker", "volume", "inspect", name], capture_output=True).returncode == 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    env_file, llm_file = ROOT / ".env", ROOT / ".llm.env"
    ensure_llm(env_file, llm_file)
    created = ensure(env_file, ROOT / ".env.example", volume_exists(PG_VOLUME))
    print(f".env: sinh mới {len(created)} giá trị; .llm.env: đã có khóa mô hình")
