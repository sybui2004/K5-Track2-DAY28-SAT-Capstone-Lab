import pytest

from scripts.init_env import ensure, ensure_llm


def read(path):
    return dict(l.split("=", 1) for l in path.read_text(encoding="utf-8").splitlines() if "=" in l and not l.startswith("#"))


@pytest.fixture
def example(tmp_path):
    p = tmp_path / ".env.example"
    p.write_text("# ghi chú\nJWT_SECRET=\nLITELLM_MASTER_KEY=\nAIRFLOW_FERNET_KEY=\nLANGFUSE_ENCRYPTION_KEY=\n", encoding="utf-8")
    return p


def test_generates_every_missing_secret(tmp_path, example):
    env = tmp_path / ".env"
    created = ensure(env, example, volume_exists=False)
    values = read(env)
    assert set(created) == {"JWT_SECRET", "LITELLM_MASTER_KEY", "AIRFLOW_FERNET_KEY", "LANGFUSE_ENCRYPTION_KEY"}
    assert len(values["JWT_SECRET"]) >= 24
    assert values["LITELLM_MASTER_KEY"].startswith("sk-")
    assert len(values["AIRFLOW_FERNET_KEY"]) == 44
    assert len(values["LANGFUSE_ENCRYPTION_KEY"]) == 64


def test_never_overwrites_and_keeps_extra_lines(tmp_path, example):
    env = tmp_path / ".env"
    env.write_text("JWT_SECRET=cua-toi\nOPENROUTER_API_KEY=abc\n", encoding="utf-8")
    ensure(env, example, volume_exists=True)
    first = env.read_text(encoding="utf-8")
    assert read(env)["JWT_SECRET"] == "cua-toi"
    assert read(env)["OPENROUTER_API_KEY"] == "abc"
    assert ensure(env, example, volume_exists=True) == []
    assert env.read_text(encoding="utf-8") == first


def test_refuses_when_database_exists_but_secrets_are_gone(tmp_path, example):
    with pytest.raises(SystemExit):
        ensure(tmp_path / ".env", example, volume_exists=True)


def test_llm_env_is_built_from_openrouter_values(tmp_path):
    env, llm = tmp_path / ".env", tmp_path / ".llm.env"
    env.write_text("OPENROUTER_API_KEY=k1\nOPENROUTER_MODEL=hang/mo-hinh\n", encoding="utf-8")
    ensure_llm(env, llm)
    assert read(llm) == {"LLM_API_KEY": "k1", "LLM_MODEL": "openrouter/hang/mo-hinh"}
    llm.write_text("LLM_API_KEY=k2\nLLM_MODEL=openai/x\n", encoding="utf-8")
    ensure_llm(env, llm)
    assert read(llm)["LLM_API_KEY"] == "k2"


def test_missing_llm_key_stops_with_instructions(tmp_path):
    with pytest.raises(SystemExit, match="llm.env"):
        ensure_llm(tmp_path / ".env", tmp_path / ".llm.env")
