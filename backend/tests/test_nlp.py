import json

import pytest
from app.models import DictionaryEntry
from app.providers.llm import FakeLlm
from app.seed.reference import parse_cedict, parse_hsk
from app.services.dictionary import best_definition
from app.services.nlp import Segmenter
from app.services.pinyin_util import numbered_to_marks, sentence_pinyin, word_pinyin
from app.services.transcript_read import usefulness
from app.services.translate import _parse, translate_lines


@pytest.mark.parametrize(
    ("numbered", "marked"),
    [
        ("ni3 hao3", "nǐ hǎo"),
        ("lu:4 se4", "lǜ sè"),
        ("xiu1 xi5", "xiū xi"),
        ("gou3", "gǒu"),
        ("dui4", "duì"),
        ("Bei3 jing1", "Běi jīng"),
        ("liu2", "liú"),
    ],
)
def test_numbered_to_marks(numbered: str, marked: str) -> None:
    assert numbered_to_marks(numbered) == marked


def test_context_aware_pinyin() -> None:
    assert word_pinyin("银行") == "yín háng"
    assert word_pinyin("行走") == "xíng zǒu"
    assert word_pinyin("觉得") == "jué de"
    # 不/一 sandhi applied at sentence level
    assert sentence_pinyin(["不", "要"]) == ["bú", "yào"]
    assert sentence_pinyin(["不", "好"]) == ["bù", "hǎo"]
    assert sentence_pinyin(["一", "个"]) == ["yí", "gè"]


@pytest.fixture(scope="module")
def segmenter() -> Segmenter:
    return Segmenter(extra_words=["越来越"])


def test_segmenter_keeps_slang_and_offsets(segmenter: Segmenter) -> None:
    toks = segmenter.tokenize("这家店的味道真的绝了，我已经饿死了！")
    words = [t.word for t in toks]
    assert "绝了" in words
    assert "饿死了" in words
    assert all(
        t.word == "这家店的味道真的绝了，我已经饿死了！"[t.start : t.start + len(t.word)]
        for t in toks
    )
    punct = [t for t in toks if not t.is_word]
    assert {t.word for t in punct} == {"，", "！"}


def test_segmenter_user_dictionary(tmp_path) -> None:
    d = tmp_path / "dict.txt"
    d.write_text("蚌埠住了 100 l\n小红书博主 50 n\n", encoding="utf-8")
    seg = Segmenter(user_dict=str(d))
    assert "小红书博主" in [t.word for t in seg.tokenize("她是一个小红书博主")]


def test_frequency_weight_and_usefulness(segmenter: Segmenter) -> None:
    assert 0 < segmenter.frequency_weight("的") <= 1
    assert segmenter.frequency_weight("的") > segmenter.frequency_weight("火锅")
    assert segmenter.frequency_weight("zzzqqq") == 0
    assert usefulness(1, 1.0) > usefulness(6, 1.0) > usefulness(None, 1.0)


def test_parse_cedict_and_hsk() -> None:
    lines = iter(["# comment", "銀行 银行 [yin2 hang2] /bank/CL:家[jia1],個|个[ge4]/"])
    [(simp, trad, pin, defs)] = list(parse_cedict(lines))
    assert (simp, trad, pin) == ("银行", "銀行", "yín háng")
    assert defs == ["bank", "CL:家[jia1],個|个[ge4]"]
    hsk = parse_hsk(
        [
            {"s": "爱", "l": ["n1", "o1"], "f": [{"i": {"y": "ài"}}]},
            {"s": "阿拉伯语", "l": ["n7"], "f": []},
            {"s": "旧词", "l": ["o3"]},
        ]
    )
    assert hsk == {"爱": (1, "ài"), "阿拉伯语": (7, "")}


def test_best_definition_prefers_matching_pinyin() -> None:
    entries = [
        DictionaryEntry(
            id=1,
            simplified="行",
            traditional="行",
            pinyin="háng",
            definitions=["row; line", "profession"],
        ),
        DictionaryEntry(
            id=2,
            simplified="行",
            traditional="行",
            pinyin="xíng",
            definitions=["to walk", "to go", "capable", "OK"],
        ),
    ]
    assert best_definition("行", "xíng", entries) == "to walk; to go; capable"
    assert best_definition("行", "háng", entries).startswith("row")
    stub = [
        DictionaryEntry(
            id=3,
            simplified="X",
            traditional="X",
            pinyin="x",
            definitions=["variant of Y", "real meaning"],
        )
    ]
    assert best_definition("X", "x", stub) == "real meaning"


async def test_translate_lines_with_fake_llm() -> None:
    out = await translate_lines(FakeLlm(), ["你好", "再见"])
    assert out == ["[EN] 你好", "[EN] 再见"]
    assert _parse('noise {"translations": ["a"]} trailing', 1) == ["a"]
    assert _parse(json.dumps({"translations": ["a"]}), 2) is None
    assert _parse("not json", 1) is None


async def test_translate_lines_survives_provider_failure() -> None:
    from app.core.errors import UpstreamError

    class Down:
        name = "down"

        async def complete(self, *a, **k) -> str:
            raise UpstreamError("boom")

    assert await translate_lines(Down(), ["你好"]) == [None]


def test_segmenter_splits_non_dictionary_compounds() -> None:
    lex = {"吃", "火锅", "别", "跟", "我", "你好", "今天", "我们", "去", "吧", "太", "饱"}
    seg = Segmenter(lexicon=lex)
    assert [t.word for t in seg.tokenize("今天我们去吃火锅吧")] == [
        "今天",
        "我们",
        "去",
        "吃",
        "火锅",
        "吧",
    ]
    toks = seg.tokenize("别跟我抢")
    assert [t.word for t in toks] == ["别", "跟", "我", "抢"]
    assert [t.start for t in toks] == [0, 1, 2, 3]
    # Slang from the bundled dictionary is never split.
    assert "绝了" in [t.word for t in seg.tokenize("真的绝了")]
