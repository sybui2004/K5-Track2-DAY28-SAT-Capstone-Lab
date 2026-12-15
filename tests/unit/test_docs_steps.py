import json
from pathlib import Path

import pytest

from pipeline.steps import contract, docs

SPEC = Path(__file__).parents[2] / "contracts" / "silver.yaml"


class FakeIndex:
    def __init__(self):
        self.points = {}

    def revisions(self):
        return {k: v[1]["revision"] for k, v in self.points.items()}

    def upsert(self, items):
        self.points.update({doc["doc_id"]: (vec, doc) for doc, vec in items})

    def delete(self, doc_ids):
        for d in doc_ids:
            self.points.pop(d, None)


class FakeEmbedder:
    def __init__(self, size=384):
        self.size, self.batches = size, []

    def __call__(self, texts):
        self.batches.append(len(texts))
        return [[0.1] * self.size for _ in texts]


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "documents"
    f.mkdir()
    return f


def write(folder, doc_id="DOC-CREDIT-01", content="Nội dung A", role="viewer", category="credit"):
    (folder / f"{doc_id}.json").write_text(
        json.dumps({"id": doc_id, "title": "Tiêu đề", "category": category, "min_role": role, "content": content}), encoding="utf-8")


def run_all(store, folder, index, embed=None, run="r"):
    changed = docs.bronze(store, folder, run)["changed"]
    if changed:
        docs.silver(store, run)
        contract.run(store, SPEC, "docs", run)
        docs.embed(store, index, embed or FakeEmbedder(), run)
    return changed


def test_same_revision_not_appended(store, folder):
    write(folder)
    index = FakeIndex()
    assert run_all(store, folder, index) is True
    assert run_all(store, folder, index) is False
    assert store.read("bronze/documents").num_rows == 1


def test_revert_to_older_content_is_picked_up(store, folder):
    index = FakeIndex()
    for text in ("Nội dung A", "Nội dung B", "Nội dung A"):
        write(folder, content=text)
        assert run_all(store, folder, index) is True
        assert index.points["DOC-CREDIT-01"][1]["content"] == text


def test_delete_then_readd(store, folder):
    index = FakeIndex()
    write(folder); write(folder, "DOC-OPS-01", category="ops")
    run_all(store, folder, index)
    (folder / "DOC-CREDIT-01.json").unlink()
    run_all(store, folder, index)
    assert index.points.keys() == {"DOC-OPS-01"}
    write(folder)
    run_all(store, folder, index)
    assert index.points.keys() == {"DOC-OPS-01", "DOC-CREDIT-01"}


def test_wrong_dimension_raises_and_is_retried(store, folder):
    write(folder)
    index = FakeIndex()
    with pytest.raises(ValueError, match="384"):
        run_all(store, folder, index, FakeEmbedder(768))
    assert run_all(store, folder, index) is True and len(index.points) == 1


def test_batches_of_16_and_only_changed_documents(store, folder):
    for i in range(40):
        write(folder, f"DOC-OPS-{i:02d}", category="ops")
    index, embed = FakeIndex(), FakeEmbedder()
    run_all(store, folder, index, embed)
    assert embed.batches == [16, 16, 8]
    write(folder, "DOC-OPS-00", content="Đã sửa", category="ops")
    embed = FakeEmbedder()
    run_all(store, folder, index, embed)
    assert embed.batches == [1]


@pytest.mark.parametrize("kw", [{"role": "boss"}, {"category": "misc"}, {"content": "  "}, {"doc_id": "TAI-LIEU-1"}])
def test_invalid_document_blocks_embed(store, folder, kw):
    write(folder, **kw)
    index = FakeIndex()
    with pytest.raises(contract.ContractViolation):
        run_all(store, folder, index)
    assert index.points == {}


def test_groups_do_not_share_state(store, folder, source):
    from pipeline.steps import bronze, silver
    bronze.run(store, source, "r"); silver.run(store, "r"); contract.run(store, SPEC, "cdc", "r")
    before = store.read_json("contracts/latest-cdc.json")
    write(folder)
    run_all(store, folder, FakeIndex())
    assert store.read_json("contracts/latest-cdc.json") == before


def test_broken_files_are_set_aside_and_the_rest_still_flows(store, folder):
    write(folder), write(folder, "DOC-OPS-01", category="ops")
    docs.bronze(store, folder, "r1")
    before = set(docs._latest(store))
    kept = sorted(before)[0]
    (folder / f"{kept}.json").write_text("{hỏng", encoding="utf-8")  # file cũ bị hỏng: giữ bản đang có, không coi là đã xóa
    (folder / "thieu-id.json").write_text('{"title": "x"}', encoding="utf-8")
    good = {"id": "DOC-VENDOR-50", "title": "Mới", "category": "vendor", "min_role": "viewer", "content": "Nội dung mới đủ dài để qua kiểm tra."}
    (folder / "bom.json").write_text(json.dumps(good, ensure_ascii=False), encoding="utf-8-sig")
    (folder / "zz-trung.json").write_text(json.dumps({**good, "title": "Trùng mã"}), encoding="utf-8")
    result = docs.bronze(store, folder, "r2")
    latest = docs._latest(store)
    assert set(latest) == before | {"DOC-VENDOR-50"} and all(r["op"] == "u" for r in latest.values())
    assert json.loads(latest["DOC-VENDOR-50"]["doc_json"])["title"] == "Mới"
    assert {q["file"] for q in result["quarantined_files"]} == {f"{kept}.json", "thieu-id.json", "zz-trung.json"}


def test_embedder_asks_the_server_to_truncate_long_documents():
    import httpx

    from pipeline.index import LiteLLMEmbedder
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.0] * 384}]})
    e = LiteLLMEmbedder("http://x", "k")
    e.client = httpx.Client(base_url="http://x", transport=httpx.MockTransport(handler))
    e(["dài " * 5000])
    assert sent[0]["truncate_prompt_tokens"] == 512


def write_as(folder, name, doc_id):
    write(folder, doc_id)
    (folder / f"{doc_id}.json").rename(folder / name)


def test_broken_file_named_differently_from_its_id_keeps_the_document(store, folder):
    write_as(folder, "policy.json", "DOC-CREDIT-01"), write(folder, "DOC-OPS-01", category="ops")
    index = FakeIndex()
    run_all(store, folder, index)
    (folder / "policy.json").write_text("{hỏng", encoding="utf-8")
    write(folder, "DOC-OPS-01", "Nội dung B", category="ops")
    for run in ("r2", "r3"):                                 # hỏng qua nhiều lần chạy vẫn phải nhớ
        run_all(store, folder, index, run=run)
        assert set(index.points) == {"DOC-CREDIT-01", "DOC-OPS-01"}
    (folder / "policy.json").unlink()                        # xóa thật thì vẫn phải gỡ
    run_all(store, folder, index, run="r4")
    assert set(index.points) == {"DOC-OPS-01"}


def test_file_to_id_map_survives_a_crash_while_writing_bronze(store, folder, monkeypatch):
    write_as(folder, "policy.json", "DOC-CREDIT-01"), write(folder, "DOC-OPS-01", category="ops")
    append = store.append

    def append_then_die(*a):
        append(*a)
        raise OSError("mất kết nối")
    monkeypatch.setattr(store, "append", append_then_die)
    with pytest.raises(OSError):
        docs.bronze(store, folder, "r1")
    monkeypatch.undo()
    (folder / "policy.json").write_text("{hỏng", encoding="utf-8")
    docs.bronze(store, folder, "r2")
    assert docs._latest(store)["DOC-CREDIT-01"]["op"] == "u"
