import sys

if sys.version_info < (3, 11):
    raise SystemExit("Cần Python 3.11 trở lên. Chỉ định bản khác bằng: make up PY=python3.12")
