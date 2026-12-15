"""Tìm giá trị bí mật thật ở nơi không được có: log container, file sẽ lên git, lịch sử git. Chỉ in tên biến và nơi tìm thấy."""
import re
import subprocess

from scripts.init_env import ROOT, parse
from scripts.stack import ENV, compose

PUBLIC = {"LANGFUSE_PUBLIC_KEY"}
SHAPES = re.compile(r"sk-or-v1-[0-9a-f]{20,}|sk-ant-[\w-]{20,}|sk-proj-[\w-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")


def secrets() -> dict[str, str]:
    values = {**ENV, **parse(ROOT / ".llm.env")}
    return {k: v for k, v in values.items() if len(v) >= 12 and k not in PUBLIC and re.search("KEY|SECRET|TOKEN|PASSWORD|SALT", k)}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True).stdout


def main() -> int:
    known, found = secrets(), []

    def look(where: str, text: str) -> None:
        found.extend(f"{name} trong {where}" for name, value in known.items() if value in text)
        if SHAPES.search(text):
            found.append(f"chuỗi giống khóa trong {where}")
    files = [f for f in git("ls-files", "-co", "--exclude-standard", "-z").split("\0") if f]
    for name in files:
        path = ROOT / name
        if path.is_file():
            look(name, path.read_bytes().decode("utf-8", "replace"))
    look("lịch sử git", git("log", "-p", "--all", "--no-color"))
    logs = compose("logs", "--no-color", check=False)
    look("log container", logs)
    print(f"Đã quét {len(known)} giá trị bí mật trên {len(files)} file, lịch sử git và {len(logs) // 1024} KiB log")
    for f in sorted(set(found)):
        print("  LỘ:", f)
    print("Không tìm thấy bí mật nào." if not found else f"{len(set(found))} chỗ lộ.")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
