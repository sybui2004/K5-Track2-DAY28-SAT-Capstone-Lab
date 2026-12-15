"""Chạy container thật trên Docker của máy: uv run pytest tests/integration. Cần image vin-day28/sandbox."""
import docker
import pytest

from sandbox_runner.runner import LABEL, Runner


@pytest.fixture(scope="module")
def runner():
    return Runner(docker.from_env(), timeout=4)


@pytest.fixture(autouse=True)
def nothing_left(runner):
    yield
    assert runner.docker.containers.list(all=True, filters={"label": LABEL}) == []


def test_sum_and_unicode(runner):
    r = runner.run("print(sum(range(100)), 'đồng')")
    assert (r.exit_code, r.stdout, r.timed_out, r.oom_killed) == (0, "4950 đồng\n", False, False)
    assert r.runtime in ("runc", "runsc")


def test_error_is_reported(runner):
    r = runner.run("1/0")
    assert r.exit_code == 1 and "ZeroDivisionError" in r.stderr


def test_network_and_root_write_fail(runner):
    r = runner.run("import socket\ntry:\n s=socket.create_connection(('1.1.1.1',80),2); print('CO MANG')\nexcept OSError as e: print('net', e)\n"
                   "try:\n open('/x','w'); print('GHI DUOC')\nexcept OSError as e: print('fs', e)\nimport os; print(os.getuid())")
    assert "CO MANG" not in r.stdout and "GHI DUOC" not in r.stdout
    assert "net " in r.stdout and "fs " in r.stdout and r.stdout.endswith("65534\n")


def test_tmp_is_writable_but_not_executable(runner):
    r = runner.run("import os,subprocess\nopen('/tmp/a','w').write('#!/bin/sh\\necho CHAY')\nos.chmod('/tmp/a',0o755)\n"
                   "try: print(subprocess.check_output(['/tmp/a']))\nexcept OSError as e: print('chặn', e.errno)")
    assert "chặn 13" in r.stdout


def test_infinite_loop_times_out(runner):
    r = runner.run("print('bat dau', flush=True)\nwhile True: pass")
    assert r.timed_out and r.exit_code == 137 and r.stdout == "bat dau\n" and r.seconds < 10


def test_infinite_print_is_truncated(runner):
    r = runner.run("while True: print('x'*1000)")
    assert r.timed_out and 0 < len(r.stdout) <= 4000


def test_memory_bomb_sets_oom(runner):
    r = runner.run("a=[]\nwhile True: a.append(bytearray(10_000_000))")
    assert r.oom_killed and r.exit_code == 137 and not r.timed_out


def test_fork_bomb_is_contained(runner):
    r = runner.run("import os\nn=0\ntry:\n  while True:\n    if os.fork()==0:\n      import time; time.sleep(30)\n    n+=1\nexcept OSError: print('chặn', n)")
    if r.runtime == "runsc":  # gVisor: pids_limit tính cả thread của chính nó, nên chạm ngưỡng là cả sandbox bị hạ
        assert r.exit_code != 0 and not r.timed_out
    else:
        assert "chặn" in r.stdout and int(r.stdout.split()[1]) < 64
    assert runner.run("print('vẫn chạy')").stdout == "vẫn chạy\n"
