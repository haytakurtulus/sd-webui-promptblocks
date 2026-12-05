"""Civitai page buttons for the LoRAs of a block (design notes section 48). Fake files in tmp_path only."""

import json
import os
import re
import types
import urllib.parse

import pytest

from pb_core import lora_info as li

EXT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_lora(folder, stem, info=None, raw_info=None, ext=".safetensors"):
    """A fake LoRA file (content irrelevant here) plus an optional <stem>.civitai.info."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (stem + ext)
    path.write_bytes(b"\x00" * 16)
    side = folder / (stem + ".civitai.info")
    if info is not None:
        side.write_text(json.dumps(info), encoding="utf-8")
    elif raw_info is not None:
        side.write_bytes(raw_info)
    return str(path)


def resolver_for(*paths):
    """Forge-like resolver where every file is known by its stem only."""
    table = {os.path.splitext(os.path.basename(p))[0]: p for p in paths}
    return li.forge_resolver(table, dict(table), {})


# ---------------------------------------------------------------- URL building

def test_page_url_normal():
    assert li.civitai_page_url(570655, 1073250) == "https://civitai.com/models/570655?modelVersionId=1073250"
    assert li.civitai_info_url({"modelId": 5, "id": 7}) == ("https://civitai.com/models/5?modelVersionId=7", "")


@pytest.mark.parametrize("model_id, version_id", [
    (None, 7), (5, None),                       # missing
    (0, 7), (5, 0),                             # zero
    (-5, 7), (5, -7),                           # negative
    ("5", 7), (5, "7"), ("abc", "x"),           # strings
    (5.0, 7), (5, 7.5), (float("nan"), 7), (float("inf"), 7),  # floats
    (2 ** 53, 7), (5, 10 ** 30),                # huge
    (True, 7), (5, False),                      # bools are no ids
    ([5], 7), ({"id": 5}, 7),                   # other JSON types
])
def test_page_url_needs_two_positive_integer_ids(model_id, version_id):
    assert li.civitai_page_url(model_id, version_id) == ""
    url, reason = li.civitai_info_url({"modelId": model_id, "id": version_id})
    assert url == "" and reason


def test_page_url_largest_id_ok():
    big = li.MAX_CIVITAI_ID
    assert li.civitai_page_url(big, 1) == "https://civitai.com/models/%d?modelVersionId=1" % big


def test_info_without_ids():
    assert li.civitai_info_url({})[0] == ""
    assert li.civitai_info_url({"model": {"id": 5}, "modelVersionId": 7})[0] == ""
    assert li.civitai_info_url([1, 2])[0] == ""
    assert li.civitai_info_url(None)[0] == ""


@pytest.mark.parametrize("stem", ["my lora", "saber (fate)", "Çılgın_ğüş", "雪ミク", "a&b=c", "x#y", "a/b?c%d+e",
                                  "q\"'<>"])
def test_search_url_encoding(stem):
    url = li.civitai_search_url(stem)
    prefix = "https://civitai.com/search/models?query="
    assert url.startswith(prefix)
    query = url[len(prefix):]
    # Nothing in the query can end it or start a fragment / another parameter, and it decodes back.
    assert not re.search(r"[ &#?=/+<>\"']", query)
    assert urllib.parse.unquote(query) == stem
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["query"] == [stem]


def test_search_url_examples():
    assert li.civitai_search_url("my lora") == "https://civitai.com/search/models?query=my%20lora"
    assert li.civitai_search_url("a&b#c") == "https://civitai.com/search/models?query=a%26b%23c"
    assert li.civitai_search_url("ü") == "https://civitai.com/search/models?query=%C3%BC"
    assert li.civitai_search_url(None) == "https://civitai.com/search/models?query="


# ---------------------------------------------------------------- resolving like Forge

def test_resolve_by_stem_and_alias(tmp_path):
    a = make_lora(tmp_path, "saber_v2")
    entry = types.SimpleNamespace(filename=a)  # Forge's NetworkOnDisk has .filename
    resolve = li.forge_resolver({"saber_v2": entry}, {"saber_v2": entry, "saberOut": entry}, {"none": 1})
    assert resolve("saber_v2") == a
    assert resolve("saberOut") == a
    assert resolve("other") is None


def test_resolve_is_case_sensitive(tmp_path):
    a = make_lora(tmp_path, "Saber_V2")
    resolve = li.forge_resolver({"Saber_V2": a}, {"Saber_V2": a, "SaberOut": a}, {})
    assert resolve("Saber_V2") == a
    assert resolve("saber_v2") is None
    assert resolve("saberout") is None
    assert li.lora_link("saber_v2", resolve)["kind"] == "missing"


def test_resolve_forbidden_alias_only_as_stem(tmp_path):
    # Two files share the alias "shared": Forge marks it forbidden (lower case) and then resolves only stems.
    a, b = make_lora(tmp_path, "one"), make_lora(tmp_path, "shared")
    resolve = li.forge_resolver({"one": a, "shared": b}, {"one": a, "shared": a, "two": b},
                                {"shared": 1, "none": 1})
    assert resolve("shared") == b       # the stem wins
    assert resolve("Shared") is None    # forbidden by lower case, no such stem
    assert resolve("one") == a


def test_resolver_tolerates_bad_input():
    resolve = li.forge_resolver(None, None, None)
    assert resolve("x") is None and resolve(None) is None and resolve("") is None
    resolve = li.forge_resolver({}, {"x": object()}, {})
    assert resolve("x") is None


# ---------------------------------------------------------------- lora_link / lora_links

def test_link_page(tmp_path):
    p = make_lora(tmp_path, "saber_v2", info={"modelId": 11, "id": 22, "model": {"name": "Saber"}})
    link = li.lora_link("saber_v2", resolver_for(p), li.CivitaiCache())
    assert link == {"name": "saber_v2", "kind": "page", "url": "https://civitai.com/models/11?modelVersionId=22",
                    "title": "saber_v2\nOpen the Civitai page"}


def test_link_search_when_no_info(tmp_path):
    p = make_lora(tmp_path / "sub dir", "my lora & co #1")
    link = li.lora_link("my lora & co #1", resolver_for(p), li.CivitaiCache())
    assert link["kind"] == "search"
    assert link["url"] == "https://civitai.com/search/models?query=my%20lora%20%26%20co%20%231"
    assert "no .civitai.info file" in link["title"] and link["title"].startswith("my lora & co #1\n")


def test_link_search_uses_file_stem_for_alias(tmp_path):
    p = make_lora(tmp_path, "file_stem")
    resolve = li.forge_resolver({"file_stem": p}, {"file_stem": p, "AliasName": p}, {})
    link = li.lora_link("AliasName", resolve, li.CivitaiCache())
    assert link["kind"] == "search" and link["url"].endswith("query=file_stem")
    assert link["name"] == "AliasName"


@pytest.mark.parametrize("raw, word", [
    (b"{not json", "bad JSON"),
    (b"\xff\xfe\x00bad", "not UTF-8"),
    (b"[1, 2]", "not a JSON object"),
    (b"", "bad JSON"),
    (json.dumps({"modelId": "11", "id": 22}).encode(), "no valid model / version id"),
    (json.dumps({"modelId": 11}).encode(), "no valid model / version id"),
    (b"[" * 100000 + b"]" * 100000, "bad JSON"),
], ids=["bad-json", "not-utf8", "list", "empty", "string-id", "no-version", "deep"])
def test_link_broken_info_falls_back_to_search(tmp_path, raw, word):
    p = make_lora(tmp_path, "broken", raw_info=raw)
    link = li.lora_link("broken", resolver_for(p), li.CivitaiCache())
    assert link["kind"] == "search" and link["url"].endswith("query=broken")
    assert word in link["title"]


def test_link_info_is_a_folder(tmp_path):
    p = make_lora(tmp_path, "odd")
    (tmp_path / "odd.civitai.info").mkdir()
    assert li.lora_link("odd", resolver_for(p), li.CivitaiCache())["kind"] == "search"


def test_link_missing(tmp_path):
    link = li.lora_link("ghost", resolver_for(), li.CivitaiCache())
    assert link == {"name": "ghost", "kind": "missing", "url": "", "title": "ghost\nLoRA file not found"}


def test_link_missing_when_file_deleted_after_scan(tmp_path):
    p = make_lora(tmp_path, "gone", info={"modelId": 1, "id": 2})
    resolve = resolver_for(p)
    os.remove(p)
    assert li.lora_link("gone", resolve, li.CivitaiCache())["kind"] == "missing"


def test_link_resolver_errors_mean_missing():
    def boom(name):
        raise RuntimeError("x")
    assert li.lora_link("a", boom)["kind"] == "missing"
    assert li.lora_link("a", None)["kind"] == "missing"
    assert li.lora_link("a", lambda n: 42)["kind"] == "missing"


def test_link_pt_file(tmp_path):
    p = make_lora(tmp_path, "old", info={"modelId": 3, "id": 4}, ext=".pt")
    assert li.lora_link("old", resolver_for(p), li.CivitaiCache())["kind"] == "page"


def test_links_dedupe_order_and_strings_only(tmp_path):
    a = make_lora(tmp_path, "a", info={"modelId": 1, "id": 2})
    b = make_lora(tmp_path, "b")
    out = li.lora_links(["b", 5, None, "a", "b", "", "zz", {"x": 1}, ["a"], "a"], resolver_for(a, b),
                        li.CivitaiCache())
    assert [(x["name"], x["kind"]) for x in out] == [("b", "search"), ("a", "page"), ("zz", "missing")]
    assert li.lora_links("abc", resolver_for(a)) == []
    assert li.lora_links(None, resolver_for(a)) == []


def test_links_cap_50(tmp_path):
    names = ["n%03d" % i for i in range(120)]
    out = li.lora_links(names + names, resolver_for(), li.CivitaiCache())
    assert len(out) == li.MAX_LINK_NAMES == 50
    assert [x["name"] for x in out] == names[:50]


def test_only_civitai_urls(tmp_path):
    paths = [make_lora(tmp_path, "p", info={"modelId": 1, "id": 2}), make_lora(tmp_path, "javascript:alert(1)"
                                                                              .replace(":", "_")),
             make_lora(tmp_path, "s")]
    out = li.lora_links(["p", "javascript_alert(1)", "s", "missing"], resolver_for(*paths), li.CivitaiCache())
    for x in out:
        assert x["url"] == "" or x["url"].startswith("https://civitai.com/"), x
        assert set(x) == {"name", "kind", "url", "title"} and x["kind"] in li.LINK_KINDS


# ---------------------------------------------------------------- names from the form fields

def test_names_in_texts_order_and_dedupe():
    lora = "<lora:first:0.8> <lyco:Second:1>"
    text = "1girl, <lora:third:0.5>, <LORA:first:1>, <lora:with space:1>"
    subs = ["<lora:fourth:1>", "", None, "<lora:third:1>"]
    ad = ["<lora:fifth>", "<lora:second:1>"]
    assert li.names_in_texts([lora, text] + subs + ad) == ["first", "Second", "third", "with space", "fourth",
                                                          "fifth", "second"]


def test_names_in_texts_cap_and_bad_input():
    text = " ".join("<lora:n%d:1>" % i for i in range(80))
    assert li.names_in_texts([text]) == ["n%d" % i for i in range(50)]
    assert li.names_in_texts(None) == [] and li.names_in_texts("x") == []
    assert li.names_in_texts(["<lora::1>", "<lora:>", "no tags"]) == []


def test_js_lora_name_regex_matches_server():
    js = open(os.path.join(EXT, "javascript", "promptblocks_30_tab.js"), encoding="utf-8").read()
    m = re.search(r"const LORA_NAME_RE = /(.+)/gi;", js)
    assert m and m.group(1) == li._LORA_NAME.pattern
    assert li._LORA_NAME.flags & re.IGNORECASE
    m = re.search(r"const LORA_LINKS_MAX = (\d+);", js)
    assert m and int(m.group(1)) == li.MAX_LINK_NAMES
    assert "https://civitai.com/" in js  # the JS refuses any other URL


# ---------------------------------------------------------------- cache

def test_cache_reads_once_and_invalidates_on_mtime(tmp_path):
    p = make_lora(tmp_path, "c", info={"modelId": 1, "id": 2})
    side = tmp_path / "c.civitai.info"
    cache = li.CivitaiCache()
    resolve = resolver_for(p)
    assert li.lora_link("c", resolve, cache)["url"].endswith("/models/1?modelVersionId=2")
    assert li.lora_link("c", resolve, cache)["url"].endswith("/models/1?modelVersionId=2")
    assert cache.reads == 1
    st = os.stat(side)
    side.write_text(json.dumps({"modelId": 3, "id": 4}), encoding="utf-8")  # same size
    os.utime(side, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert li.lora_link("c", resolve, cache)["url"].endswith("/models/3?modelVersionId=4")
    assert cache.reads == 2


def test_cache_same_mtime_new_size_is_read_again(tmp_path):
    p = make_lora(tmp_path, "c", info={"modelId": 1, "id": 2})
    side = tmp_path / "c.civitai.info"
    cache = li.CivitaiCache()
    li.lora_link("c", resolver_for(p), cache)
    st = os.stat(side)
    side.write_text(json.dumps({"modelId": 1234, "id": 5678}), encoding="utf-8")
    os.utime(side, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert li.lora_link("c", resolver_for(p), cache)["url"].endswith("/models/1234?modelVersionId=5678")


def test_cache_info_removed_and_added(tmp_path):
    p = make_lora(tmp_path, "c", info={"modelId": 1, "id": 2})
    side = tmp_path / "c.civitai.info"
    cache = li.CivitaiCache()
    assert li.lora_link("c", resolver_for(p), cache)["kind"] == "page"
    st = os.stat(side)
    side.unlink()
    assert li.lora_link("c", resolver_for(p), cache)["kind"] == "search"
    side.write_text(json.dumps({"modelId": 8, "id": 9}), encoding="utf-8")
    # Same size; the clock tick may be the same as the first file's, so the new mtime is set explicitly.
    os.utime(side, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert li.lora_link("c", resolver_for(p), cache)["url"].endswith("/models/8?modelVersionId=9")


def test_cache_broken_then_fixed(tmp_path):
    p = make_lora(tmp_path, "c", raw_info=b"{broken")
    side = tmp_path / "c.civitai.info"
    cache = li.CivitaiCache()
    assert li.lora_link("c", resolver_for(p), cache)["kind"] == "search"
    st = os.stat(side)
    side.write_text(json.dumps({"modelId": 8, "id": 9}), encoding="utf-8")
    os.utime(side, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert li.lora_link("c", resolver_for(p), cache)["kind"] == "page"


def test_cache_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(li, "_CACHE_LIMIT", 3)
    cache = li.CivitaiCache()
    paths = [make_lora(tmp_path, "f%d" % i, info={"modelId": i + 1, "id": 1}) for i in range(5)]
    resolve = resolver_for(*paths)
    for i in range(5):
        assert li.lora_link("f%d" % i, resolve, cache)["kind"] == "page"
    assert len(cache._data) <= 3
