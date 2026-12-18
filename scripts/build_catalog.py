#!/usr/bin/env python3
"""Build data/videos.json from the confirmed posts and excluded snapshots.

The snapshots are the only text source. Prompts are left null: the files
mark 公開 / 部分公開 / 未公開 / 未取得, but they do not include wording that
can be checked against the post. Opus 5.6 is copied through unchanged.

``build`` reproduces the first confirmed catalog. ``merge_snapshot`` keeps
every id already in a catalog and appends the third confirmed snapshot.
``merge_fourth`` does the same for the fourth confirmed snapshot.
``merge_fifth`` does the same for the fifth confirmed snapshot.
``merge_sixth`` does the same for the sixth confirmed snapshot.
``merge_seventh`` does the same for the seventh confirmed snapshot.
``merge_eighth`` does the same for the eighth confirmed snapshot.
``merge_ninth`` appends the ninth-batch delta onto the eighth confirmed catalog.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL_ID = "2131466959531442389"
TZ_SUFFIX = "Asia/Hong_Kong(UTC+8)"

CATEGORY_LABELS = {
    "code": "代碼場景",
    "game": "遊戲與互動",
    "av": "影片、地圖與聲音",
    "comparison": "對照",
}
SECTION_LABELS = {
    "official": "官方發布與發布脈絡",
    "pricing": "額度、速度與價格",
    "benchmarks": "實測與基準轉述",
    "benchmark-roundup": "基準整理",
    "comparison": "對照，不進畫廊",
}
# official 這一節同時收官方分區，以及對不上價格、基準或對照的發布說明。

COMP_CUE = re.compile(
    r"\bvs\.?\b|\bversus\b|對照|對比|对比|比較|比较|相比|"
    r"same prompt|同\s*prompt|同題|同题|同屏|"
    r"split-?screen|並排|并排|上下同步",
    re.I,
)
GAME_CUE = re.compile(
    r"遊戲|游戏|可玩|playable|模擬器|模拟器|\bsimulator\b|"
    r"\bfps\b|\brpg\b|\bgames?\b|射擊|射击|關卡|关卡",
    re.I,
)
CODE_CUE = re.compile(
    r"three\.?\s*js|\bhtml\b|\bsvg\b|\bcss\b|\breact\b|\bblender\b|"
    r"代碼|代码|編程|编程|\bcoding\b|\bcode\b|前端|網站|网站|webgl|shader|"
    r"單檔|单档|single html|\bpython\b|c\+\+|匯編|汇编|\bassembly\b|源碼|源码",
    re.I,
)
ROUNDUP_CUE = re.compile(
    r"roundup|熱帖榜|热帖榜|官方数字整理|官方數字整理|"
    r"汇总成|彙總成|整理一下發布|整理一下发布|"
    r"發布的時間線|发布的时间线|發布時間線|发布时间线|"
    r"時間線現狀|时间线现状|24\s*小[时時]热帖|24\s*小[时時]熱帖",
    re.I,
)
BENCH_CUE = re.compile(
    r"基準|基准|benchmark|跑分|評測|评测|實測|实测|測評|测评|"
    r"terminal-?bench|swe-?bench|leaderboard|榜單|榜单|"
    r"幻覺|幻觉|hallucin|\bscore\b|得分|artificial analysis",
    re.I,
)
PRICE_CUE = re.compile(
    r"價格|价格|額度|额度|用量|\busage\b|定價|定价|美元|便宜|"
    r"收費|收费|訂閱|订阅|rate limit|限額|限额|成本|"
    r"\$\s*\d|3\s*[x×]\b|3倍|不加價|不加价|tokens?/s|tok/s|token/s",
    re.I,
)

# Longer / more specific patterns first. Spans that overlap a kept match are dropped.
# Versions are a single decimal digit so prices like "GPT 5.33" are not models.
# Short personal names (Mimo、Kimi) are not treated as model ids.
TARGET_SPECS: list[tuple[str, str]] = [
    ("opus", r"opus\s*(?:5|4)\.\d(?!\d)"),
    ("sonnet", r"sonnet\s*5\.\d(?!\d)"),
    ("fabel", r"fabel(?:\s*5(?:\.\d(?!\d))?)?(?!\d)"),
    ("fable", r"fable(?:\s*5(?:\.\d(?!\d))?)?(?!\d)"),
    ("neon", r"(?<![a-z])neon(?:\s*[34](?!\d))?(?![a-z])"),
    ("gemini", r"gemini(?:\s*\d(?!\d)(?:\.\d(?!\d))?)?(?:\s+krypton)?"),
    ("gpt62", r"gpt-?\s*6\.2(?!\d)(?:\s*astra)?|(?<![\d.])6\.2(?!\d)(?:\s*astra)?"),
    ("gpt5", r"gpt[-\s]?5\.\d(?!\d)"),
    ("minimax", r"minimax(?:-m\d+)?"),
    ("tripo", r"(?<![a-z])tripo(?![a-z])"),
    ("qwen", r"qwen\d?"),
    ("grok", r"(?<![a-z])grok(?![a-z])"),
    ("deepseek", r"deepseek"),
    ("kling", r"(?<![a-z])kling(?![a-z])"),
    ("claude", r"(?<![a-z])claude(?![a-z])"),
]
TARGET_RES = [(name, re.compile(rx, re.I)) for name, rx in TARGET_SPECS]
TECH_SPECS = [
    (re.compile(r"three\.?\s*js", re.I), "Three.js"),
    (re.compile(r"\bblender\b", re.I), "Blender"),
    (re.compile(r"\bhtml\b", re.I), "HTML"),
    (re.compile(r"\bsvg\b", re.I), "SVG"),
    (re.compile(r"\breact\b", re.I), "React"),
    (re.compile(r"webgl", re.I), "WebGL"),
    (re.compile(r"\bpython\b", re.I), "Python"),
    (re.compile(r"c\+\+", re.I), "C++"),
    (re.compile(r"\brust\b", re.I), "Rust"),
    (re.compile(r"匯編|汇编|\bassembly\b", re.I), "匯編"),
    (re.compile(r"\bcss\b", re.I), "CSS"),
    (re.compile(r"minecraft", re.I), "Minecraft"),
    (re.compile(r"\bgodot\b", re.I), "Godot"),
    (re.compile(r"\bunity\b", re.I), "Unity"),
    (re.compile(r"\bsuno\b", re.I), "Suno"),
    (re.compile(r"\bkicad\b", re.I), "KiCAD"),
]
PRESERVE_RES = [
    re.compile(r"opus\s*5\.6", re.I),
    re.compile(r"sonnet\s*5\.6", re.I),
]
TIME_RE = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")


def title_of(summary: str) -> str:
    text = summary.replace("**", "").replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    first = re.split(r"[。！？!?]", text, maxsplit=1)[0].strip(" ：:;,-")
    if len(first) < 2:
        first = text
    if len(first) > 42:
        first = first[:42].rstrip() + "…"
    return first or "未命名"


def created_at(time_hkt: str, post_id: str) -> str:
    match = TIME_RE.match(time_hkt or "")
    if not match:
        raise SystemExit(f"{post_id} has no HKT timestamp: {time_hkt!r}")
    return f"{match.group(1)} {TZ_SUFFIX}"


def slug_for(handle: str, post_id: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9_]+", "", handle.lower()) or "user"
    slug = f"{base}-{post_id[-6:]}"
    if slug in used:
        slug = f"{base}-{post_id[-10:]}"
    if slug in used:
        slug = f"{base}-{post_id}"
    used.add(slug)
    return slug


def _label_target(kind: str, raw: str) -> str:
    compact = re.sub(r"\s+", " ", raw).strip()
    lower = compact.lower()
    if kind == "opus":
        version = re.search(r"(?:5|4)\.\d", lower).group(0)
        return f"Opus {version}"
    if kind == "sonnet":
        version = re.search(r"5\.\d", lower).group(0)
        return f"Sonnet {version}"
    if kind == "fabel":
        version = re.search(r"5(?:\.\d)?", lower)
        return "Fabel" if version is None else f"Fabel {version.group(0)}"
    if kind == "fable":
        version = re.search(r"5(?:\.\d)?", lower)
        return "Fable" if version is None else f"Fable {version.group(0)}"
    if kind == "neon":
        version = re.search(r"\d(?:\.\d)?", lower)
        return "Neon" if version is None else f"Neon {version.group(0)}"
    if kind == "gemini":
        version = re.search(r"\d(?:\.\d)?", lower)
        name = "Gemini" if version is None else f"Gemini {version.group(0)}"
        if "krypton" in lower and "Krypton" not in name:
            name += " Krypton"
        return name
    if kind == "gpt62":
        return "GPT-6.2 Astra" if "astra" in lower else "GPT-6.2"
    if kind == "gpt5":
        version = re.search(r"5\.\d", lower).group(0)
        return f"GPT-{version}"
    if kind == "minimax":
        suffix = re.search(r"-m\d+", lower)
        return "MiniMax" if suffix is None else f"MiniMax{suffix.group(0).upper()}"
    if kind == "qwen":
        suffix = re.search(r"\d", lower)
        return "Qwen" if suffix is None else f"Qwen{suffix.group(0)}"
    if kind == "kling":
        return "Kling"
    if kind == "tripo":
        return "Tripo"
    if kind == "deepseek":
        return "DeepSeek"
    if kind == "grok":
        return "Grok"
    if kind == "kimi":
        return "Kimi"
    if kind == "mimo":
        return "Mimo"
    if kind == "claude":
        return "Claude"
    return compact


def comparison_targets(summary: str) -> list[str]:
    spans: list[tuple[int, int, str]] = []
    for kind, pattern in TARGET_RES:
        for match in pattern.finditer(summary):
            spans.append((match.start(), match.end(), _label_target(kind, match.group(0))))
    spans.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    kept: list[tuple[int, int, str]] = []
    for start, end, label in spans:
        if any(not (end <= prev_start or start >= prev_end) for prev_start, prev_end, _ in kept):
            continue
        kept.append((start, end, label))
    kept.sort()
    specific = {"Opus", "Fable", "Fabel", "Sonnet"}
    labels: list[str] = []
    for _, _, label in kept:
        if label in labels:
            continue
        labels.append(label)
    if any(label.split()[0] in specific or label.startswith("Fable") or label.startswith("Fabel") or label.startswith("Opus") or label.startswith("Sonnet") for label in labels):
        labels = [label for label in labels if label != "Claude"]
    return labels


def is_comparison(summary: str) -> bool:
    return COMP_CUE.search(summary) is not None and bool(comparison_targets(summary))


def gallery_category(summary: str) -> str:
    if is_comparison(summary):
        return "comparison"
    if GAME_CUE.search(summary):
        return "game"
    if CODE_CUE.search(summary):
        return "code"
    return "av"


def context_section(summary: str) -> str:
    if ROUNDUP_CUE.search(summary):
        return "benchmark-roundup"
    if BENCH_CUE.search(summary):
        return "benchmarks"
    if PRICE_CUE.search(summary):
        return "pricing"
    if is_comparison(summary):
        return "comparison"
    return "official"


def tech_of(summary: str) -> list[str]:
    found = []
    for pattern, label in TECH_SPECS:
        if pattern.search(summary) and label not in found:
            found.append(label)
    return found


def prompt_note(flag: str) -> str:
    if flag == "公開":
        return "本快照標為公開，但附件沒有可逐字核對的提示詞原文，prompt 留空。"
    if flag == "部分公開":
        return "本快照標為部分公開，但附件沒有可逐字核對的提示詞原文，prompt 留空。"
    if flag == "未取得":
        return "本快照未取得可逐字核對的提示詞，prompt 留空。"
    return "本快照標為未公開，沒有可逐字核對的提示詞。"


def caveats_for(post: dict, category: str | None) -> list[str]:
    notes = ["作者自述，本庫沒有獨立復現。"]
    if post.get("prelaunch_claim"):
        notes.append("官宣前宣稱（prelaunch）。官方主帖時間是 2026-12-12 03:11:38 香港時間。")
    if category == "comparison":
        notes.append("對照標籤來自作者原文，不是本庫復現。作者寫 Opus 5.6 的，這裡保留 5.6。")
    flag = post.get("public_prompt")
    if flag in {"公開", "部分公開"}:
        notes.append(prompt_note(flag))
    return notes


def metric_number(value: object) -> int | None:
    """Keep a real count. Digit strings become ints. Unknown stays null."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def metrics_of(
    post: dict,
    snapshot: str = f"2026-12-12 14:24:37 {TZ_SUFFIX}",
    normalize: bool = False,
) -> dict:
    raw = post.get("metrics") or {}

    def pick(key: str) -> object:
        value = raw.get(key)
        if not normalize:
            return value
        return metric_number(value)

    return {
        "views": pick("views"),
        "likes": pick("likes"),
        "bookmarks": pick("bookmarks"),
        "retweets": pick("retweets"),
        "quotes": pick("quotes"),
        "replies": pick("replies"),
        "snapshot": snapshot,
    }


def base_record(
    post: dict,
    used_slugs: set[str],
    snapshot: str | None = None,
    normalize_metrics: bool = False,
) -> dict:
    handle = post["handle"]
    post_id = str(post["id"])
    url = post["url"]
    expected = f"https://x.com/{handle}/status/{post_id}"
    if url != expected:
        raise SystemExit(f"{post_id} url {url} != {expected}")
    summary = post["summary_zh"]
    return {
        "id": post_id,
        "slug": slug_for(handle, post_id, used_slugs),
        "author": handle,
        "author_url": f"https://x.com/{handle}",
        "post_url": url,
        "title": title_of(summary),
        "summary": summary,
        "created_at": created_at(post["time_hkt"], post_id),
        "text": summary,
        "media": [],
        "metrics": metrics_of(
            post,
            snapshot or f"2026-12-12 14:24:37 {TZ_SUFFIX}",
            normalize=normalize_metrics,
        ),
        "prelaunch_claim": bool(post.get("prelaunch_claim")),
        "public_prompt_flag": post.get("public_prompt") or "未公開",
        "post_kind": post.get("post_kind"),
        "source": post.get("source"),
        "has_visuals": bool(post.get("has_visuals")),
        "partition_source": post.get("partition"),
    }


def to_gallery(
    post: dict,
    used_slugs: set[str],
    snapshot: str | None = None,
    normalize_metrics: bool = False,
) -> dict:
    summary = post["summary_zh"]
    category = gallery_category(summary)
    record = base_record(post, used_slugs, snapshot, normalize_metrics)
    record.update(
        {
            "in_seed": True,
            "surfaced_via": None,
            "category": category,
            "seed_category": "同 prompt 對比" if category == "comparison" else "畫面演示",
            "attribution": "creator_reported",
            "independently_reproduced": False,
            "comparison_with": comparison_targets(summary) if category == "comparison" else [],
            "tech": tech_of(summary),
            "prompt": None,
            "prompt_partial": False,
            "prompt_note": prompt_note(post.get("public_prompt") or "未公開"),
            "prompt_file": None,
            "preview_url": None,
            "preview_frame_reviewed": False,
            "caveats": caveats_for(post, category),
        }
    )
    return record


def to_context(
    post: dict,
    used_slugs: set[str],
    section: str,
    snapshot: str | None = None,
    normalize_metrics: bool = False,
) -> dict:
    record = base_record(post, used_slugs, snapshot, normalize_metrics)
    summary = post["summary_zh"]
    record.update(
        {
            "section": section,
            "counts_as_video": False,
            "comparison_with": comparison_targets(summary) if is_comparison(summary) else [],
            "caveats": caveats_for(post, "comparison" if section == "comparison" else None),
        }
    )
    return record


def to_excluded(
    post: dict,
    used_slugs: set[str],
    snapshot: str | None = None,
    normalize_metrics: bool = False,
) -> dict:
    record = base_record(post, used_slugs, snapshot, normalize_metrics)
    record.update(
        {
            "counts_as_video": False,
            "exclude_reason": post.get("exclude_reason") or "",
            "caveats": caveats_for(post, None),
        }
    )
    return record


def preserve_strings(records: list[dict]) -> list[dict]:
    found = []
    for record in records:
        text = record["text"]
        if PRESERVE_RES[0].search(text):
            found.append({"id": record["id"], "needle": "Opus 5.6"})
        if PRESERVE_RES[1].search(text):
            found.append({"id": record["id"], "needle": "Sonnet 5.6"})
    return found


def build(posts_path: Path, excluded_path: Path) -> dict:
    posts_doc = json.loads(posts_path.read_text(encoding="utf-8"))
    excluded_doc = json.loads(excluded_path.read_text(encoding="utf-8"))
    posts = posts_doc["posts"]
    excluded_items = excluded_doc["items"]
    if posts_doc.get("generated_at_hkt") != "2026-12-12 14:24:37 香港時間":
        raise SystemExit(f"unexpected posts generated_at {posts_doc.get('generated_at_hkt')}")
    if excluded_doc.get("count") != 1400 or len(excluded_items) != 1400:
        raise SystemExit("excluded snapshot is not 1400 rows")
    partitions = Counter(post["partition"] for post in posts)
    if partitions != Counter({"gallery": 746, "context": 824, "official": 21}):
        raise SystemExit(f"partition counts changed: {partitions}")
    if len({post["id"] for post in posts}) != len(posts):
        raise SystemExit("posts.json ids are not unique")
    if len({item["id"] for item in excluded_items}) != len(excluded_items):
        raise SystemExit("excluded.json ids are not unique")
    overlap = {str(post["id"]) for post in posts} & {str(item["id"]) for item in excluded_items}
    if overlap:
        raise SystemExit(f"excluded ids also appear in posts: {sorted(overlap)[:8]}")

    used: set[str] = set()
    gallery = []
    context = []
    for post in posts:
        partition = post["partition"]
        if partition == "gallery":
            gallery.append(to_gallery(post, used))
        elif partition == "official":
            context.append(to_context(post, used, "official"))
        elif partition == "context":
            context.append(to_context(post, used, context_section(post["summary_zh"])))
        else:
            raise SystemExit(f"unexpected partition {partition}")
    excluded = [to_excluded(item, used) for item in excluded_items]

    if not any(item["id"] == OFFICIAL_ID and item["section"] == "official" for item in context):
        raise SystemExit("official announcement post missing from context.official")
    if any(item["id"] == OFFICIAL_ID for item in gallery):
        raise SystemExit("official announcement post must not be in the gallery")

    category_counts = {key: 0 for key in CATEGORY_LABELS}
    category_counts.update(Counter(item["category"] for item in gallery))
    section_counts = {key: 0 for key in SECTION_LABELS}
    section_counts.update(Counter(item["section"] for item in context))
    prelaunch_kept = sum(1 for item in gallery + context if item["prelaunch_claim"])
    records = gallery + context + excluded
    meta = {
        "model_name": "GPT-6.3 Astra",
        "also_known_as": ["Astra 6.3"],
        "model_status": "officially_announced",
        "official_release_confirmed": True,
        "official_announce_hkt": f"2026-12-12 03:11:38 {TZ_SUFFIX}",
        "official_announce_url": f"https://x.com/OpenAI/status/{OFFICIAL_ID}",
        "official_post_id": OFFICIAL_ID,
        "collection_status": "in_progress",
        "collection_status_zh": "整理中",
        "batch": "first_confirmed",
        "batch_note": "首批已確認案例，不是最終全集。之後還會補上尚未確認的案例。",
        "generated_at_hkt": f"2026-12-12 14:24:37 {TZ_SUFFIX}",
        "window": posts_doc.get("window"),
        "timezone": TZ_SUFFIX,
        "snapshot_label": "2026-12-12 14:24:37 香港時間",
        "independently_reproduced": False,
        "source_counts": {
            "kept": 1591,
            "gallery_partition": 746,
            "context_partition": 824,
            "official_partition": 21,
            "excluded": 1400,
        },
        "seed_post_count": len(records),
        "gallery_count": len(gallery),
        "gallery_in_seed_count": len(gallery),
        "gallery_resolved_original_count": 0,
        "context_count": len(context),
        "excluded_count": len(excluded),
        "prompt_file_count": 0,
        "prompt_partial_count": 0,
        "prelaunch_claim_count": prelaunch_kept,
        "excluded_prelaunch_claim_count": sum(1 for item in excluded if item["prelaunch_claim"]),
        "category_counts": category_counts,
        "category_labels": CATEGORY_LABELS,
        "section_counts": section_counts,
        "section_labels": SECTION_LABELS,
        "preserve_strings": preserve_strings(records),
        "classification": (
            "gallery：先對照（點名其他模型且有 vs／對比／same prompt／並排等），"
            "再遊戲，再代碼場景，其餘為影片、地圖與聲音。"
            "posts.json 的 official 全部進 context.official。"
            "context：先基準整理，再實測與基準，再額度速度價格，再對照，其餘歸官方發布脈絡。"
            "excluded.json 只進 excluded。"
        ),
    }
    if meta["gallery_count"] != 746 or meta["context_count"] != 845 or meta["excluded_count"] != 1400:
        raise SystemExit(
            f"counts gallery={meta['gallery_count']} context={meta['context_count']} excluded={meta['excluded_count']}"
        )
    if meta["prelaunch_claim_count"] != 22:
        raise SystemExit(f"prelaunch kept {meta['prelaunch_claim_count']} != 22")
    if meta["seed_post_count"] != 2991:
        raise SystemExit(f"seed {meta['seed_post_count']} != 2991")
    return {"meta": meta, "gallery": gallery, "context": context, "excluded": excluded}


BATCH3_SNAPSHOT = f"2026-12-12 19:20:00 {TZ_SUFFIX}"
BATCH3_POSTS_SHA256 = "654c9b4456369b4548c49cd48307641d0c80b94e36c04cf1578df98c16647c77"
BATCH3_EXCLUDED_SHA256 = "23fe8ca1557d6317378b22895293ed90483d5b64eb57b52826504a1bd395b702"
BATCH4_SNAPSHOT = f"2026-12-13 18:40:00 {TZ_SUFFIX}"
BATCH4_POSTS_SHA256 = "1717798ec60382a9a627375f0c315e865ded17ac1f3af0121003a477de7cc1b5"
BATCH4_EXCLUDED_SHA256 = "cb3b90ff88a1594b89b8847ed5406fb18299baa64b56aa9c5315e445ab396d93"
BATCH4_ADDED = {"gallery": 775, "context": 200, "official": 1, "excluded": 852}
BATCH5_SNAPSHOT = f"2026-12-14 18:45 {TZ_SUFFIX}"
BATCH5_POSTS_SHA256 = "57061aa824bf9bca3ba1081307a2ec9b40ebb5742cfd9add33836cc0f18e90dc"
BATCH5_EXCLUDED_SHA256 = "7fe9497593c4562b565ad772eb08207017e27bb931182a091b0c52a98a4fd066"
BATCH5_ADDED = {"gallery": 1601, "context": 566, "excluded": 3014}
BATCH6_SNAPSHOT = f"2026-12-15 18:42 {TZ_SUFFIX}"
BATCH6_POSTS_SHA256 = "5a0927a939414bfcb65107480dc061ab36869c275a7424ee2742f98cb2eae776"
BATCH6_EXCLUDED_SHA256 = "49788dee9c98b11b78426cff0fbaa689d19217269d9fb5634477f624b3d4893c"
BATCH6_ADDED = {"gallery": 1442, "context": 366, "official": 1, "excluded": 2229}
BATCH7_SNAPSHOT = f"2026-12-16 18:46 {TZ_SUFFIX}"
BATCH7_POSTS_SHA256 = "ba1aca36be7968093b67349300e9931090e62755e6d764efec29860c64ed6285"
BATCH7_EXCLUDED_SHA256 = "6ebdf23d0f51d3a4bf3caa916286fb809d5aa9b0fddcd0a80e5e6d6df3b3cea1"
BATCH7_ADDED = {"gallery": 1489, "context": 269, "official": 0, "excluded": 2166}
BATCH8_SNAPSHOT = f"2026-12-17 18:38:41 {TZ_SUFFIX}"
BATCH8_POSTS_SHA256 = "7dde08d6d4c8c685efa91f77c8972782ab10a3b5cd32eb16ec3fc5b052f332da"
BATCH8_EXCLUDED_SHA256 = "0dbb777128e44f684fb623c8488fd658bda1f2694efc048dbe7e290da597fb06"
BATCH8_ADDED = {"gallery": 1077, "context": 571, "official": 1, "excluded": 2250}
BATCH9_SNAPSHOT = f"2026-12-18 18:29:58 {TZ_SUFFIX}"
BATCH9_POSTS_SHA256 = "ffed845bbaae5a78987be7a488ebdca3b6c064d674db89b662252d90cb496cda"
BATCH9_EXCLUDED_SHA256 = "769b40b956fbe37426a5f4dac2afa280142de223a27e63df62080bd28904e467"
BATCH9_ADDED = {"gallery": 552, "context": 365, "official": 0, "excluded": 1690}
BATCH9_WINDOW = (
    "第七批（至 2026-12-16 18:17:04 香港時間）＋ 2026-12-16 18:17:04 之後至 2026-12-17 18:17:40 香港時間；"
    "另依老闆指定加入 @Elleelledu 原帖 2133133951069983210（2026-12-16 17:35:40 香港時間）"
    "＋ 2026-12-17 18:17:40 之後至 2026-12-18 18:11:34 香港時間"
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump_catalog(data: dict) -> str:
    """Serialize catalog JSON without rewriting U+2028 already stored as ``\\u2028``."""
    text = json.dumps(data, ensure_ascii=False, indent=2)
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return text + "\n"


def merge_snapshot(base_path: Path, posts_path: Path, excluded_path: Path) -> dict:
    """Keep every first-batch row and id. Add the third-batch snapshot around them.

    Rows already in gallery or context stay as they are, including preview URLs.
    Rows that the third batch moves out of excluded are rebuilt into gallery or
    context with the same id and slug. Nothing is dropped to hit a target count.
    """
    posts_sha = sha256_file(posts_path)
    excluded_sha = sha256_file(excluded_path)
    if posts_sha != BATCH3_POSTS_SHA256:
        raise SystemExit(f"posts.json sha256 {posts_sha} != locked third batch")
    if excluded_sha != BATCH3_EXCLUDED_SHA256:
        raise SystemExit(f"excluded.json sha256 {excluded_sha} != locked third batch")

    base = json.loads(base_path.read_text(encoding="utf-8"))
    posts_doc = json.loads(posts_path.read_text(encoding="utf-8"))
    excluded_doc = json.loads(excluded_path.read_text(encoding="utf-8"))
    if posts_doc.get("generated_at_hkt") != "2026-12-12 19:20:00 香港時間":
        raise SystemExit(f"unexpected posts generated_at {posts_doc.get('generated_at_hkt')}")
    if excluded_doc.get("generated_at_hkt") != "2026-12-12 19:20:00 香港時間":
        raise SystemExit(f"unexpected excluded generated_at {excluded_doc.get('generated_at_hkt')}")

    posts = posts_doc["posts"]
    excluded_items = excluded_doc["items"]
    partitions = Counter(post["partition"] for post in posts)
    if partitions != Counter({"gallery": 952, "context": 965, "official": 21}):
        raise SystemExit(f"partition counts changed: {dict(partitions)}")
    if excluded_doc.get("count") != 1558 or len(excluded_items) != 1558:
        raise SystemExit("excluded snapshot is not 1558 rows")
    if len({str(post["id"]) for post in posts}) != len(posts):
        raise SystemExit("posts.json ids are not unique")
    if len({str(item["id"]) for item in excluded_items}) != len(excluded_items):
        raise SystemExit("excluded.json ids are not unique")
    post_by_id = {str(post["id"]): post for post in posts}
    excluded_by_id = {str(item["id"]): item for item in excluded_items}
    if post_by_id.keys() & excluded_by_id.keys():
        raise SystemExit("excluded ids also appear in posts")

    baseline = {
        bucket: {item["id"]: copy.deepcopy(item) for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    live = {
        bucket: {item["id"]: item for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    old_ids = set(baseline["gallery"]) | set(baseline["context"]) | set(baseline["excluded"])
    if len(old_ids) != sum(len(rows) for rows in baseline.values()):
        raise SystemExit("base catalog has duplicate ids")

    for post_id, post in post_by_id.items():
        if post_id in baseline["gallery"] and post["partition"] != "gallery":
            raise SystemExit(f"first-batch gallery id {post_id} changed partition")
        if post_id in baseline["context"]:
            source = baseline["context"][post_id]["partition_source"]
            if source == "official" and post["partition"] != "official":
                raise SystemExit(f"official id {post_id} left the official partition")
            if source != "official" and post["partition"] != "context":
                raise SystemExit(f"first-batch context id {post_id} changed partition")
        if post_id in baseline["gallery"] or post_id in baseline["context"]:
            continue
        if post_id not in baseline["excluded"] and post_id not in old_ids:
            continue
    missing = sorted(old_ids - (set(post_by_id) | set(excluded_by_id)))
    if missing:
        raise SystemExit(
            f"{len(missing)} first-batch ids are absent from the third batch, "
            f"for example {missing[:8]}. They were not dropped."
        )

    used = {item["slug"] for rows in baseline.values() for item in rows.values()}
    if len(used) != len(old_ids):
        raise SystemExit("base catalog has duplicate slugs")

    def blank_prompt_flag(post: dict) -> dict:
        if post.get("public_prompt"):
            return post
        copied = dict(post)
        copied["public_prompt"] = "未取得"
        return copied

    def fresh(post: dict, kind: str, section: str | None = None, preserved_slug: str | None = None) -> dict:
        local = set(used)
        if preserved_slug:
            local.discard(preserved_slug)
        row = blank_prompt_flag(post)
        if kind == "gallery":
            record = to_gallery(row, local, BATCH3_SNAPSHOT, normalize_metrics=True)
        elif kind == "context":
            record = to_context(row, local, section or "official", BATCH3_SNAPSHOT, normalize_metrics=True)
        else:
            if not row.get("partition"):
                row = dict(row)
                row["partition"] = "excluded"
            record = to_excluded(row, local, BATCH3_SNAPSHOT, normalize_metrics=True)
        if preserved_slug:
            record["slug"] = preserved_slug
        elif record["slug"] in used:
            raise SystemExit(f"slug collision {record['slug']} for {record['id']}")
        else:
            used.add(record["slug"])
        if record.get("prompt") not in (None,):
            raise SystemExit(f"refusing a prompt that is not verbatim on {record['id']}")
        return record

    gallery: list[dict] = []
    context: list[dict] = []
    excluded: list[dict] = []
    added = Counter()
    rescued = Counter()
    for post in posts:
        post_id = str(post["id"])
        partition = post["partition"]
        if partition == "gallery" and post_id in live["gallery"]:
            gallery.append(live["gallery"][post_id])
        elif partition == "gallery":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            gallery.append(fresh(post, "gallery", preserved_slug=preserved))
            if preserved:
                rescued["gallery"] += 1
            else:
                added["gallery"] += 1
        elif partition == "official" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "official":
            context.append(fresh(post, "context", "official"))
            added["official"] += 1
        elif partition == "context" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "context":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            context.append(fresh(post, "context", context_section(post["summary_zh"]), preserved))
            if preserved:
                rescued["context"] += 1
            else:
                added["context"] += 1
        else:
            raise SystemExit(f"unexpected partition {partition}")

    for item in excluded_items:
        post_id = str(item["id"])
        if post_id in live["excluded"]:
            excluded.append(live["excluded"][post_id])
        elif post_id in old_ids:
            raise SystemExit(f"third batch excludes an id that was already kept: {post_id}")
        else:
            excluded.append(fresh(item, "excluded"))
            added["excluded"] += 1

    for bucket, rows in (("gallery", gallery), ("context", context)):
        for item in rows:
            if item["id"] not in baseline[bucket]:
                continue
            if item is not live[bucket][item["id"]] or item != baseline[bucket][item["id"]]:
                raise SystemExit(f"first-batch {bucket} row changed: {item['id']}")
    for item in excluded:
        if item["id"] not in baseline["excluded"]:
            continue
        if item is not live["excluded"][item["id"]] or item != baseline["excluded"][item["id"]]:
            raise SystemExit(f"first-batch excluded row changed: {item['id']}")

    kept_ids = {item["id"] for item in gallery + context + excluded}
    if not old_ids <= kept_ids:
        raise SystemExit(f"dropped first-batch ids: {sorted(old_ids - kept_ids)[:8]}")
    if len(gallery) != 952 or len(context) != 986 or len(excluded) != 1558:
        raise SystemExit(
            "mapped counts "
            f"gallery={len(gallery)} context={len(context)} excluded={len(excluded)} "
            f"added={dict(added)} rescued={dict(rescued)}. "
            "Expected 952/986/1558 from the locked snapshot. Rows were not added or removed to force that."
        )

    records = gallery + context + excluded
    category_counts = {key: 0 for key in CATEGORY_LABELS}
    category_counts.update(Counter(item["category"] for item in gallery))
    section_counts = {key: 0 for key in SECTION_LABELS}
    section_counts.update(Counter(item["section"] for item in context))
    prelaunch_kept = sum(1 for item in gallery + context if item["prelaunch_claim"])
    if prelaunch_kept != 22:
        raise SystemExit(
            f"prelaunch kept {prelaunch_kept} != 22. "
            "The count was not edited to match; check which rows flipped."
        )
    official_rows = [item for item in context if item["partition_source"] == "official"]
    if len(official_rows) != 21:
        raise SystemExit(f"official partition in context is {len(official_rows)} != 21")
    if any(item.get("prompt") not in (None,) for item in gallery):
        raise SystemExit("a gallery prompt was filled without verbatim post text")

    meta = {
        "model_name": "GPT-6.3 Astra",
        "also_known_as": ["Astra 6.3"],
        "model_status": "officially_announced",
        "official_release_confirmed": True,
        "official_announce_hkt": f"2026-12-12 03:11:38 {TZ_SUFFIX}",
        "official_announce_url": f"https://x.com/OpenAI/status/{OFFICIAL_ID}",
        "official_post_id": OFFICIAL_ID,
        "collection_status": "in_progress",
        "collection_status_zh": "整理中",
        "batch": "third_confirmed",
        "batch_note": (
            "已併入首批與第三批已確認案例，不是最終全集。"
            "之後還會補上尚未確認的案例。首批條目的 id 與內文保留，沒有刪除。"
        ),
        "generated_at_hkt": BATCH3_SNAPSHOT,
        "window": posts_doc.get("window"),
        "timezone": TZ_SUFFIX,
        "snapshot_label": "2026-12-12 19:20:00 香港時間",
        "prior_snapshot_label": "2026-12-12 14:24:37 香港時間",
        "snapshot_sha256": {"posts": posts_sha, "excluded": excluded_sha},
        "independently_reproduced": False,
        "source_counts": {
            "kept": len(gallery) + len(context),
            "gallery_partition": partitions["gallery"],
            "context_partition": partitions["context"],
            "official_partition": partitions["official"],
            "excluded": len(excluded),
        },
        "seed_post_count": len(records),
        "gallery_count": len(gallery),
        "gallery_in_seed_count": sum(1 for item in gallery if item["in_seed"]),
        "gallery_resolved_original_count": sum(1 for item in gallery if not item["in_seed"]),
        "context_count": len(context),
        "excluded_count": len(excluded),
        "prompt_file_count": sum(1 for item in gallery if item["prompt"] is not None),
        "prompt_partial_count": sum(1 for item in gallery if item["prompt"] is not None and item["prompt_partial"]),
        "prelaunch_claim_count": prelaunch_kept,
        "excluded_prelaunch_claim_count": sum(1 for item in excluded if item["prelaunch_claim"]),
        "category_counts": category_counts,
        "category_labels": CATEGORY_LABELS,
        "section_counts": section_counts,
        "section_labels": SECTION_LABELS,
        "preserve_strings": preserve_strings(records),
        "merge_counts": {
            "added": dict(added),
            "rescued_from_excluded": dict(rescued),
        },
        "classification": (
            "gallery：先對照（點名其他模型且有 vs／對比／same prompt／並排等），"
            "再遊戲，再代碼場景，其餘為影片、地圖與聲音。"
            "posts.json 的 official 全部進 context.official。"
            "context：先基準整理，再實測與基準，再額度速度價格，再對照，其餘歸官方發布脈絡。"
            "excluded.json 只進 excluded。"
            "第三批沿用同一分區。首批 id 保留；第三批從排除收回的 id 改入畫廊或脈絡，id 不變。"
        ),
    }
    print(
        f"merge preserved_ids={len(old_ids)} added={dict(added)} "
        f"rescued_from_excluded={dict(rescued)}"
    )
    return {"meta": meta, "gallery": gallery, "context": context, "excluded": excluded}


def merge_fourth(base_path: Path, posts_path: Path, excluded_path: Path) -> dict:
    """Keep every third-batch row and id. Append the fourth-batch snapshot.

    Rows already in gallery, context, or excluded stay as they are, including
    preview URLs and the snapshot their metrics were taken from. Nothing is
    dropped to hit a target count. The fourth batch does not move an excluded
    id back into the gallery or context.
    """
    posts_sha = sha256_file(posts_path)
    excluded_sha = sha256_file(excluded_path)
    if posts_sha != BATCH4_POSTS_SHA256:
        raise SystemExit(f"posts.json sha256 {posts_sha} != locked fourth batch")
    if excluded_sha != BATCH4_EXCLUDED_SHA256:
        raise SystemExit(f"excluded.json sha256 {excluded_sha} != locked fourth batch")

    base = json.loads(base_path.read_text(encoding="utf-8"))
    posts_doc = json.loads(posts_path.read_text(encoding="utf-8"))
    excluded_doc = json.loads(excluded_path.read_text(encoding="utf-8"))
    if posts_doc.get("generated_at_hkt") != "2026-12-13 18:40:00 香港時間":
        raise SystemExit(f"unexpected posts generated_at {posts_doc.get('generated_at_hkt')}")
    if excluded_doc.get("generated_at_hkt") != "2026-12-13 18:40:00 香港時間":
        raise SystemExit(f"unexpected excluded generated_at {excluded_doc.get('generated_at_hkt')}")
    if base.get("meta", {}).get("batch") != "third_confirmed":
        raise SystemExit("fourth batch must merge onto the third confirmed catalog")

    posts = posts_doc["posts"]
    excluded_items = excluded_doc["items"]
    partitions = Counter(post["partition"] for post in posts)
    if partitions != Counter({"gallery": 1727, "context": 1165, "official": 22}):
        raise SystemExit(f"partition counts changed: {dict(partitions)}")
    if excluded_doc.get("count") != 2410 or len(excluded_items) != 2410:
        raise SystemExit("excluded snapshot is not 2410 rows")
    if len(posts) != 2914:
        raise SystemExit(f"posts.json has {len(posts)} rows, expected 2914")
    if len({str(post["id"]) for post in posts}) != len(posts):
        raise SystemExit("posts.json ids are not unique")
    if len({str(item["id"]) for item in excluded_items}) != len(excluded_items):
        raise SystemExit("excluded.json ids are not unique")
    post_by_id = {str(post["id"]): post for post in posts}
    excluded_by_id = {str(item["id"]): item for item in excluded_items}
    if post_by_id.keys() & excluded_by_id.keys():
        raise SystemExit("excluded ids also appear in posts")

    baseline = {
        bucket: {item["id"]: copy.deepcopy(item) for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    live = {
        bucket: {item["id"]: item for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    old_ids = set(baseline["gallery"]) | set(baseline["context"]) | set(baseline["excluded"])
    if len(old_ids) != sum(len(rows) for rows in baseline.values()):
        raise SystemExit("base catalog has duplicate ids")
    kept_before = set(baseline["gallery"]) | set(baseline["context"])
    if len(kept_before) != 1938 or len(baseline["excluded"]) != 1558:
        raise SystemExit(
            f"base catalog is not the third batch "
            f"(kept={len(kept_before)} excluded={len(baseline['excluded'])})"
        )

    for post_id, post in post_by_id.items():
        if post_id in baseline["gallery"] and post["partition"] != "gallery":
            raise SystemExit(f"existing gallery id {post_id} changed partition")
        if post_id in baseline["context"]:
            source = baseline["context"][post_id]["partition_source"]
            if source == "official" and post["partition"] != "official":
                raise SystemExit(f"official id {post_id} left the official partition")
            if source != "official" and post["partition"] != "context":
                raise SystemExit(f"existing context id {post_id} changed partition")
        if post_id in baseline["gallery"] or post_id in baseline["context"]:
            item = live["gallery"].get(post_id) or live["context"][post_id]
            if item["author"] != post["handle"] or item["post_url"] != post["url"]:
                raise SystemExit(f"existing id {post_id} changed handle or url")
            continue
        if post_id not in baseline["excluded"] and post_id not in old_ids:
            continue
        if post_id in baseline["excluded"]:
            raise SystemExit(f"fourth batch keeps an id that was excluded: {post_id}")
    missing = sorted(old_ids - (set(post_by_id) | set(excluded_by_id)))
    if missing:
        raise SystemExit(
            f"{len(missing)} existing ids are absent from the fourth batch, "
            f"for example {missing[:8]}. They were not dropped."
        )

    used = {item["slug"] for rows in baseline.values() for item in rows.values()}
    if len(used) != len(old_ids):
        raise SystemExit("base catalog has duplicate slugs")

    def blank_prompt_flag(post: dict) -> dict:
        if post.get("public_prompt"):
            return post
        copied = dict(post)
        copied["public_prompt"] = "未取得"
        return copied

    def fresh(post: dict, kind: str, section: str | None = None, preserved_slug: str | None = None) -> dict:
        local = set(used)
        if preserved_slug:
            local.discard(preserved_slug)
        row = blank_prompt_flag(post)
        if kind == "gallery":
            record = to_gallery(row, local, BATCH4_SNAPSHOT, normalize_metrics=True)
        elif kind == "context":
            record = to_context(row, local, section or "official", BATCH4_SNAPSHOT, normalize_metrics=True)
        else:
            if not row.get("partition"):
                row = dict(row)
                row["partition"] = "excluded"
            record = to_excluded(row, local, BATCH4_SNAPSHOT, normalize_metrics=True)
        if preserved_slug:
            record["slug"] = preserved_slug
        elif record["slug"] in used:
            raise SystemExit(f"slug collision {record['slug']} for {record['id']}")
        else:
            used.add(record["slug"])
        if record.get("prompt") not in (None,):
            raise SystemExit(f"refusing a prompt that is not verbatim on {record['id']}")
        return record

    gallery: list[dict] = []
    context: list[dict] = []
    excluded: list[dict] = []
    added = Counter()
    rescued = Counter()
    for post in posts:
        post_id = str(post["id"])
        partition = post["partition"]
        if partition == "gallery" and post_id in live["gallery"]:
            gallery.append(live["gallery"][post_id])
        elif partition == "gallery":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            gallery.append(fresh(post, "gallery", preserved_slug=preserved))
            if preserved:
                rescued["gallery"] += 1
            else:
                added["gallery"] += 1
        elif partition == "official" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "official":
            context.append(fresh(post, "context", "official"))
            added["official"] += 1
        elif partition == "context" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "context":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            context.append(fresh(post, "context", context_section(post["summary_zh"]), preserved))
            if preserved:
                rescued["context"] += 1
            else:
                added["context"] += 1
        else:
            raise SystemExit(f"unexpected partition {partition}")

    for item in excluded_items:
        post_id = str(item["id"])
        if post_id in live["excluded"]:
            existing = live["excluded"][post_id]
            if existing["author"] != item["handle"] or existing["post_url"] != item["url"]:
                raise SystemExit(f"existing excluded id {post_id} changed handle or url")
            excluded.append(existing)
        elif post_id in old_ids:
            raise SystemExit(f"fourth batch excludes an id that was already kept: {post_id}")
        else:
            excluded.append(fresh(item, "excluded"))
            added["excluded"] += 1

    for bucket, rows in (("gallery", gallery), ("context", context)):
        for item in rows:
            if item["id"] not in baseline[bucket]:
                continue
            if item is not live[bucket][item["id"]] or item != baseline[bucket][item["id"]]:
                raise SystemExit(f"existing {bucket} row changed: {item['id']}")
    for item in excluded:
        if item["id"] not in baseline["excluded"]:
            continue
        if item is not live["excluded"][item["id"]] or item != baseline["excluded"][item["id"]]:
            raise SystemExit(f"existing excluded row changed: {item['id']}")

    kept_ids = {item["id"] for item in gallery + context + excluded}
    if not old_ids <= kept_ids:
        raise SystemExit(f"dropped existing ids: {sorted(old_ids - kept_ids)[:8]}")
    if len(gallery) != 1727 or len(context) != 1187 or len(excluded) != 2410:
        raise SystemExit(
            "mapped counts "
            f"gallery={len(gallery)} context={len(context)} excluded={len(excluded)} "
            f"added={dict(added)} rescued={dict(rescued)}. "
            "Expected 1727/1187/2410 from the locked snapshot. Rows were not added or removed to force that."
        )
    if dict(added) != BATCH4_ADDED or dict(rescued):
        raise SystemExit(f"fourth-batch delta changed added={dict(added)} rescued={dict(rescued)}")

    identity: dict[str, tuple[str, dict]] = {}
    for item in gallery:
        identity[item["id"]] = ("gallery", item)
    for item in context:
        source = item.get("partition_source")
        identity[item["id"]] = ("official" if source == "official" else "context", item)
    if set(identity) != set(post_by_id):
        raise SystemExit("catalog kept ids do not match posts.json")
    for post_id, post in post_by_id.items():
        partition, item = identity[post_id]
        if partition != post["partition"] or item["author"] != post["handle"] or item["post_url"] != post["url"]:
            raise SystemExit(f"id, handle, url, or partition drifted for {post_id}")
    if {item["id"] for item in excluded} != set(excluded_by_id):
        raise SystemExit("excluded ids do not match excluded.json")

    records = gallery + context + excluded
    category_counts = {key: 0 for key in CATEGORY_LABELS}
    category_counts.update(Counter(item["category"] for item in gallery))
    section_counts = {key: 0 for key in SECTION_LABELS}
    section_counts.update(Counter(item["section"] for item in context))
    prelaunch_kept = sum(1 for item in gallery + context if item["prelaunch_claim"])
    if prelaunch_kept != 22:
        raise SystemExit(
            f"prelaunch kept {prelaunch_kept} != 22. "
            "The count was not edited to match; check which rows flipped."
        )
    official_rows = [item for item in context if item["partition_source"] == "official"]
    if len(official_rows) != 22:
        raise SystemExit(f"official partition in context is {len(official_rows)} != 22")
    if any(item.get("prompt") not in (None,) for item in gallery):
        raise SystemExit("a gallery prompt was filled without verbatim post text")

    meta = {
        "model_name": "GPT-6.3 Astra",
        "also_known_as": ["Astra 6.3"],
        "model_status": "officially_announced",
        "official_release_confirmed": True,
        "official_announce_hkt": f"2026-12-12 03:11:38 {TZ_SUFFIX}",
        "official_announce_url": f"https://x.com/OpenAI/status/{OFFICIAL_ID}",
        "official_post_id": OFFICIAL_ID,
        "collection_status": "in_progress",
        "collection_status_zh": "整理中",
        "batch": "fourth_confirmed",
        "batch_note": (
            "已併入首批、第三批與第四批已確認案例，不是最終全集。"
            "之後還會補上尚未確認的案例。先前已收錄條目的 id 與內文保留，沒有刪除。"
        ),
        "generated_at_hkt": BATCH4_SNAPSHOT,
        "window": posts_doc.get("window"),
        "timezone": TZ_SUFFIX,
        "snapshot_label": "2026-12-13 18:40:00 香港時間",
        "prior_snapshot_label": "2026-12-12 19:20:00 香港時間",
        "earliest_snapshot_label": "2026-12-12 14:24:37 香港時間",
        "snapshot_sha256": {"posts": posts_sha, "excluded": excluded_sha},
        "independently_reproduced": False,
        "source_counts": {
            "kept": len(gallery) + len(context),
            "gallery_partition": partitions["gallery"],
            "context_partition": partitions["context"],
            "official_partition": partitions["official"],
            "excluded": len(excluded),
        },
        "seed_post_count": len(records),
        "gallery_count": len(gallery),
        "gallery_in_seed_count": sum(1 for item in gallery if item["in_seed"]),
        "gallery_resolved_original_count": sum(1 for item in gallery if not item["in_seed"]),
        "context_count": len(context),
        "excluded_count": len(excluded),
        "prompt_file_count": sum(1 for item in gallery if item["prompt"] is not None),
        "prompt_partial_count": sum(1 for item in gallery if item["prompt"] is not None and item["prompt_partial"]),
        "prelaunch_claim_count": prelaunch_kept,
        "excluded_prelaunch_claim_count": sum(1 for item in excluded if item["prelaunch_claim"]),
        "category_counts": category_counts,
        "category_labels": CATEGORY_LABELS,
        "section_counts": section_counts,
        "section_labels": SECTION_LABELS,
        "preserve_strings": preserve_strings(records),
        "merge_counts": {
            "added": dict(added),
            "rescued_from_excluded": dict(rescued),
        },
        "classification": (
            "gallery：先對照（點名其他模型且有 vs／對比／same prompt／並排等），"
            "再遊戲，再代碼場景，其餘為影片、地圖與聲音。"
            "posts.json 的 official 全部進 context.official。"
            "context：先基準整理，再實測與基準，再額度速度價格，再對照，其餘歸官方發布脈絡。"
            "excluded.json 只進 excluded。"
            "第四批沿用同一分區。先前 id 保留；本批只追加新 id，沒有從排除收回，也沒有改分區。"
        ),
    }
    print(
        f"merge preserved_ids={len(old_ids)} kept_before={len(kept_before)} "
        f"added={dict(added)} rescued_from_excluded={dict(rescued)}"
    )
    return {"meta": meta, "gallery": gallery, "context": context, "excluded": excluded}


def merge_fifth(base_path: Path, posts_path: Path, excluded_path: Path) -> dict:
    """Keep every fourth-batch row and id. Append the fifth-batch snapshot.

    Rows already in gallery, context, or excluded stay as they are, including
    preview URLs and the snapshot their metrics were taken from. Nothing is
    dropped to hit a target count. The fifth batch does not move an excluded
    id back into the gallery or context.
    """
    posts_sha = sha256_file(posts_path)
    excluded_sha = sha256_file(excluded_path)
    if posts_sha != BATCH5_POSTS_SHA256:
        raise SystemExit(f"posts.json sha256 {posts_sha} != locked fifth batch")
    if excluded_sha != BATCH5_EXCLUDED_SHA256:
        raise SystemExit(f"excluded.json sha256 {excluded_sha} != locked fifth batch")

    base = json.loads(base_path.read_text(encoding="utf-8"))
    posts_doc = json.loads(posts_path.read_text(encoding="utf-8"))
    excluded_doc = json.loads(excluded_path.read_text(encoding="utf-8"))
    if posts_doc.get("generated_at_hkt") != "2026-12-14 18:45 香港時間":
        raise SystemExit(f"unexpected posts generated_at {posts_doc.get('generated_at_hkt')}")
    if excluded_doc.get("generated_at_hkt") != "2026-12-14 18:45 香港時間":
        raise SystemExit(f"unexpected excluded generated_at {excluded_doc.get('generated_at_hkt')}")
    if base.get("meta", {}).get("batch") != "fourth_confirmed":
        raise SystemExit("fifth batch must merge onto the fourth confirmed catalog")
    fourth_label = base["meta"].get("snapshot_label")
    third_label = base["meta"].get("prior_snapshot_label")
    earliest_label = base["meta"].get("earliest_snapshot_label")
    if (fourth_label, third_label, earliest_label) != (
        "2026-12-13 18:40:00 香港時間",
        "2026-12-12 19:20:00 香港時間",
        "2026-12-12 14:24:37 香港時間",
    ):
        raise SystemExit("base snapshot labels are not the fourth confirmed catalog")

    posts = posts_doc["posts"]
    excluded_items = excluded_doc["items"]
    partitions = Counter(post["partition"] for post in posts)
    if partitions != Counter({"gallery": 3328, "context": 1731, "official": 22}):
        raise SystemExit(f"partition counts changed: {dict(partitions)}")
    if excluded_doc.get("count") != 5424 or len(excluded_items) != 5424:
        raise SystemExit("excluded snapshot is not 5424 rows")
    if len(posts) != 5081:
        raise SystemExit(f"posts.json has {len(posts)} rows, expected 5081")
    if len({str(post["id"]) for post in posts}) != len(posts):
        raise SystemExit("posts.json ids are not unique")
    if len({str(item["id"]) for item in excluded_items}) != len(excluded_items):
        raise SystemExit("excluded.json ids are not unique")
    post_by_id = {str(post["id"]): post for post in posts}
    excluded_by_id = {str(item["id"]): item for item in excluded_items}
    if post_by_id.keys() & excluded_by_id.keys():
        raise SystemExit("excluded ids also appear in posts")

    baseline = {
        bucket: {item["id"]: copy.deepcopy(item) for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    live = {
        bucket: {item["id"]: item for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    old_ids = set(baseline["gallery"]) | set(baseline["context"]) | set(baseline["excluded"])
    if len(old_ids) != sum(len(rows) for rows in baseline.values()):
        raise SystemExit("base catalog has duplicate ids")
    kept_before = set(baseline["gallery"]) | set(baseline["context"])
    if len(kept_before) != 2914 or len(baseline["excluded"]) != 2410:
        raise SystemExit(
            f"base catalog is not the fourth batch "
            f"(kept={len(kept_before)} excluded={len(baseline['excluded'])})"
        )

    for post_id, post in post_by_id.items():
        if post_id in baseline["gallery"] and post["partition"] != "gallery":
            raise SystemExit(f"existing gallery id {post_id} changed partition")
        if post_id in baseline["context"]:
            source = baseline["context"][post_id]["partition_source"]
            if source == "official" and post["partition"] != "official":
                raise SystemExit(f"official id {post_id} left the official partition")
            if source != "official" and post["partition"] != "context":
                raise SystemExit(f"existing context id {post_id} changed partition")
        if post_id in baseline["gallery"] or post_id in baseline["context"]:
            item = live["gallery"].get(post_id) or live["context"][post_id]
            if item["author"] != post["handle"] or item["post_url"] != post["url"]:
                raise SystemExit(f"existing id {post_id} changed handle or url")
            continue
        if post_id not in baseline["excluded"] and post_id not in old_ids:
            continue
        if post_id in baseline["excluded"]:
            raise SystemExit(f"fifth batch keeps an id that was excluded: {post_id}")
    missing = sorted(old_ids - (set(post_by_id) | set(excluded_by_id)))
    if missing:
        raise SystemExit(
            f"{len(missing)} existing ids are absent from the fifth batch, "
            f"for example {missing[:8]}. They were not dropped."
        )

    used = {item["slug"] for rows in baseline.values() for item in rows.values()}
    if len(used) != len(old_ids):
        raise SystemExit("base catalog has duplicate slugs")

    def blank_prompt_flag(post: dict) -> dict:
        if post.get("public_prompt"):
            return post
        copied = dict(post)
        copied["public_prompt"] = "未取得"
        return copied

    def fresh(post: dict, kind: str, section: str | None = None, preserved_slug: str | None = None) -> dict:
        local = set(used)
        if preserved_slug:
            local.discard(preserved_slug)
        row = blank_prompt_flag(post)
        if kind == "gallery":
            record = to_gallery(row, local, BATCH5_SNAPSHOT, normalize_metrics=True)
        elif kind == "context":
            record = to_context(row, local, section or "official", BATCH5_SNAPSHOT, normalize_metrics=True)
        else:
            if not row.get("partition"):
                row = dict(row)
                row["partition"] = "excluded"
            record = to_excluded(row, local, BATCH5_SNAPSHOT, normalize_metrics=True)
        if preserved_slug:
            record["slug"] = preserved_slug
        elif record["slug"] in used:
            raise SystemExit(f"slug collision {record['slug']} for {record['id']}")
        else:
            used.add(record["slug"])
        if record.get("prompt") not in (None,):
            raise SystemExit(f"refusing a prompt that is not verbatim on {record['id']}")
        return record

    gallery: list[dict] = []
    context: list[dict] = []
    excluded: list[dict] = []
    added = Counter()
    rescued = Counter()
    for post in posts:
        post_id = str(post["id"])
        partition = post["partition"]
        if partition == "gallery" and post_id in live["gallery"]:
            gallery.append(live["gallery"][post_id])
        elif partition == "gallery":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            gallery.append(fresh(post, "gallery", preserved_slug=preserved))
            if preserved:
                rescued["gallery"] += 1
            else:
                added["gallery"] += 1
        elif partition == "official" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "official":
            context.append(fresh(post, "context", "official"))
            added["official"] += 1
        elif partition == "context" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "context":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            context.append(fresh(post, "context", context_section(post["summary_zh"]), preserved))
            if preserved:
                rescued["context"] += 1
            else:
                added["context"] += 1
        else:
            raise SystemExit(f"unexpected partition {partition}")

    for item in excluded_items:
        post_id = str(item["id"])
        if post_id in live["excluded"]:
            existing = live["excluded"][post_id]
            if existing["author"] != item["handle"] or existing["post_url"] != item["url"]:
                raise SystemExit(f"existing excluded id {post_id} changed handle or url")
            excluded.append(existing)
        elif post_id in old_ids:
            raise SystemExit(f"fifth batch excludes an id that was already kept: {post_id}")
        else:
            excluded.append(fresh(item, "excluded"))
            added["excluded"] += 1

    for bucket, rows in (("gallery", gallery), ("context", context)):
        for item in rows:
            if item["id"] not in baseline[bucket]:
                continue
            if item is not live[bucket][item["id"]] or item != baseline[bucket][item["id"]]:
                raise SystemExit(f"existing {bucket} row changed: {item['id']}")
    for item in excluded:
        if item["id"] not in baseline["excluded"]:
            continue
        if item is not live["excluded"][item["id"]] or item != baseline["excluded"][item["id"]]:
            raise SystemExit(f"existing excluded row changed: {item['id']}")

    kept_ids = {item["id"] for item in gallery + context + excluded}
    if not old_ids <= kept_ids:
        raise SystemExit(f"dropped existing ids: {sorted(old_ids - kept_ids)[:8]}")
    if len(gallery) != 3328 or len(context) != 1753 or len(excluded) != 5424:
        raise SystemExit(
            "mapped counts "
            f"gallery={len(gallery)} context={len(context)} excluded={len(excluded)} "
            f"added={dict(added)} rescued={dict(rescued)}. "
            "Expected 3328/1753/5424 from the locked snapshot. Rows were not added or removed to force that."
        )
    if dict(added) != BATCH5_ADDED or dict(rescued):
        raise SystemExit(f"fifth-batch delta changed added={dict(added)} rescued={dict(rescued)}")

    identity: dict[str, tuple[str, dict]] = {}
    for item in gallery:
        identity[item["id"]] = ("gallery", item)
    for item in context:
        source = item.get("partition_source")
        identity[item["id"]] = ("official" if source == "official" else "context", item)
    if set(identity) != set(post_by_id):
        raise SystemExit("catalog kept ids do not match posts.json")
    for post_id, post in post_by_id.items():
        partition, item = identity[post_id]
        if partition != post["partition"] or item["author"] != post["handle"] or item["post_url"] != post["url"]:
            raise SystemExit(f"id, handle, url, or partition drifted for {post_id}")
    if {item["id"] for item in excluded} != set(excluded_by_id):
        raise SystemExit("excluded ids do not match excluded.json")

    records = gallery + context + excluded
    category_counts = {key: 0 for key in CATEGORY_LABELS}
    category_counts.update(Counter(item["category"] for item in gallery))
    section_counts = {key: 0 for key in SECTION_LABELS}
    section_counts.update(Counter(item["section"] for item in context))
    prelaunch_kept = sum(1 for item in gallery + context if item["prelaunch_claim"])
    if prelaunch_kept != 22:
        raise SystemExit(
            f"prelaunch kept {prelaunch_kept} != 22. "
            "The count was not edited to match; check which rows flipped."
        )
    official_rows = [item for item in context if item["partition_source"] == "official"]
    if len(official_rows) != 22:
        raise SystemExit(f"official partition in context is {len(official_rows)} != 22")
    if any(item.get("prompt") not in (None,) for item in gallery):
        raise SystemExit("a gallery prompt was filled without verbatim post text")

    meta = {
        "model_name": "GPT-6.3 Astra",
        "also_known_as": ["Astra 6.3"],
        "model_status": "officially_announced",
        "official_release_confirmed": True,
        "official_announce_hkt": f"2026-12-12 03:11:38 {TZ_SUFFIX}",
        "official_announce_url": f"https://x.com/OpenAI/status/{OFFICIAL_ID}",
        "official_post_id": OFFICIAL_ID,
        "collection_status": "in_progress",
        "collection_status_zh": "整理中",
        "batch": "fifth_confirmed",
        "batch_note": (
            "已併入首批、第三批、第四批與第五批已確認案例，不是最終全集。"
            "之後還會補上尚未確認的案例。先前已收錄條目的 id 與內文保留，沒有刪除。"
        ),
        "generated_at_hkt": BATCH5_SNAPSHOT,
        "window": posts_doc.get("window"),
        "timezone": TZ_SUFFIX,
        "snapshot_label": "2026-12-14 18:45 香港時間",
        "prior_snapshot_label": fourth_label,
        "third_snapshot_label": third_label,
        "earliest_snapshot_label": earliest_label,
        "snapshot_sha256": {"posts": posts_sha, "excluded": excluded_sha},
        "independently_reproduced": False,
        "source_counts": {
            "kept": len(gallery) + len(context),
            "gallery_partition": partitions["gallery"],
            "context_partition": partitions["context"],
            "official_partition": partitions["official"],
            "excluded": len(excluded),
        },
        "seed_post_count": len(records),
        "gallery_count": len(gallery),
        "gallery_in_seed_count": sum(1 for item in gallery if item["in_seed"]),
        "gallery_resolved_original_count": sum(1 for item in gallery if not item["in_seed"]),
        "context_count": len(context),
        "excluded_count": len(excluded),
        "prompt_file_count": sum(1 for item in gallery if item["prompt"] is not None),
        "prompt_partial_count": sum(1 for item in gallery if item["prompt"] is not None and item["prompt_partial"]),
        "prelaunch_claim_count": prelaunch_kept,
        "excluded_prelaunch_claim_count": sum(1 for item in excluded if item["prelaunch_claim"]),
        "category_counts": category_counts,
        "category_labels": CATEGORY_LABELS,
        "section_counts": section_counts,
        "section_labels": SECTION_LABELS,
        "preserve_strings": preserve_strings(records),
        "merge_counts": {
            "added": dict(added),
            "rescued_from_excluded": dict(rescued),
        },
        "classification": (
            "gallery：先對照（點名其他模型且有 vs／對比／same prompt／並排等），"
            "再遊戲，再代碼場景，其餘為影片、地圖與聲音。"
            "posts.json 的 official 全部進 context.official。"
            "context：先基準整理，再實測與基準，再額度速度價格，再對照，其餘歸官方發布脈絡。"
            "excluded.json 只進 excluded。"
            "第五批沿用同一分區。先前 id 保留；本批只追加新 id，沒有從排除收回，也沒有改分區。"
        ),
    }
    print(
        f"merge preserved_ids={len(old_ids)} kept_before={len(kept_before)} "
        f"added={dict(added)} rescued_from_excluded={dict(rescued)}"
    )
    return {"meta": meta, "gallery": gallery, "context": context, "excluded": excluded}


def merge_sixth(base_path: Path, posts_path: Path, excluded_path: Path) -> dict:
    """Keep every fifth-batch row and id. Append the sixth-batch snapshot.

    Rows already in gallery, context, or excluded stay as they are, including
    preview URLs and the snapshot their metrics were taken from. Nothing is
    dropped to hit a target count. The sixth batch does not move an excluded
    id back into the gallery or context.
    """
    posts_sha = sha256_file(posts_path)
    excluded_sha = sha256_file(excluded_path)
    if posts_sha != BATCH6_POSTS_SHA256:
        raise SystemExit(f"posts.json sha256 {posts_sha} != locked sixth batch")
    if excluded_sha != BATCH6_EXCLUDED_SHA256:
        raise SystemExit(f"excluded.json sha256 {excluded_sha} != locked sixth batch")

    base = json.loads(base_path.read_text(encoding="utf-8"))
    posts_doc = json.loads(posts_path.read_text(encoding="utf-8"))
    excluded_doc = json.loads(excluded_path.read_text(encoding="utf-8"))
    if posts_doc.get("generated_at_hkt") != "2026-12-15 18:42 香港時間":
        raise SystemExit(f"unexpected posts generated_at {posts_doc.get('generated_at_hkt')}")
    if excluded_doc.get("generated_at_hkt") != "2026-12-15 18:42 香港時間":
        raise SystemExit(f"unexpected excluded generated_at {excluded_doc.get('generated_at_hkt')}")
    if base.get("meta", {}).get("batch") != "fifth_confirmed":
        raise SystemExit("sixth batch must merge onto the fifth confirmed catalog")
    fifth_label = base["meta"].get("snapshot_label")
    fourth_label = base["meta"].get("prior_snapshot_label")
    third_label = base["meta"].get("third_snapshot_label")
    earliest_label = base["meta"].get("earliest_snapshot_label")
    if (fifth_label, fourth_label, third_label, earliest_label) != (
        "2026-12-14 18:45 香港時間",
        "2026-12-13 18:40:00 香港時間",
        "2026-12-12 19:20:00 香港時間",
        "2026-12-12 14:24:37 香港時間",
    ):
        raise SystemExit("base snapshot labels are not the fifth confirmed catalog")

    posts = posts_doc["posts"]
    excluded_items = excluded_doc["items"]
    partitions = Counter(post["partition"] for post in posts)
    if partitions != Counter({"gallery": 4770, "context": 2097, "official": 23}):
        raise SystemExit(f"partition counts changed: {dict(partitions)}")
    if excluded_doc.get("count") != 7653 or len(excluded_items) != 7653:
        raise SystemExit("excluded snapshot is not 7653 rows")
    if len(posts) != 6890:
        raise SystemExit(f"posts.json has {len(posts)} rows, expected 6890")
    if len({str(post["id"]) for post in posts}) != len(posts):
        raise SystemExit("posts.json ids are not unique")
    if len({str(item["id"]) for item in excluded_items}) != len(excluded_items):
        raise SystemExit("excluded.json ids are not unique")
    post_by_id = {str(post["id"]): post for post in posts}
    excluded_by_id = {str(item["id"]): item for item in excluded_items}
    if post_by_id.keys() & excluded_by_id.keys():
        raise SystemExit("excluded ids also appear in posts")

    baseline = {
        bucket: {item["id"]: copy.deepcopy(item) for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    live = {
        bucket: {item["id"]: item for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    old_ids = set(baseline["gallery"]) | set(baseline["context"]) | set(baseline["excluded"])
    if len(old_ids) != sum(len(rows) for rows in baseline.values()):
        raise SystemExit("base catalog has duplicate ids")
    kept_before = set(baseline["gallery"]) | set(baseline["context"])
    if len(kept_before) != 5081 or len(baseline["excluded"]) != 5424:
        raise SystemExit(
            f"base catalog is not the fifth batch "
            f"(kept={len(kept_before)} excluded={len(baseline['excluded'])})"
        )

    for post_id, post in post_by_id.items():
        if post_id in baseline["gallery"] and post["partition"] != "gallery":
            raise SystemExit(f"existing gallery id {post_id} changed partition")
        if post_id in baseline["context"]:
            source = baseline["context"][post_id]["partition_source"]
            if source == "official" and post["partition"] != "official":
                raise SystemExit(f"official id {post_id} left the official partition")
            if source != "official" and post["partition"] != "context":
                raise SystemExit(f"existing context id {post_id} changed partition")
        if post_id in baseline["gallery"] or post_id in baseline["context"]:
            item = live["gallery"].get(post_id) or live["context"][post_id]
            if item["author"] != post["handle"] or item["post_url"] != post["url"]:
                raise SystemExit(f"existing id {post_id} changed handle or url")
            continue
        if post_id not in baseline["excluded"] and post_id not in old_ids:
            continue
        if post_id in baseline["excluded"]:
            raise SystemExit(f"sixth batch keeps an id that was excluded: {post_id}")
    missing = sorted(old_ids - (set(post_by_id) | set(excluded_by_id)))
    if missing:
        raise SystemExit(
            f"{len(missing)} existing ids are absent from the sixth batch, "
            f"for example {missing[:8]}. They were not dropped."
        )

    used = {item["slug"] for rows in baseline.values() for item in rows.values()}
    if len(used) != len(old_ids):
        raise SystemExit("base catalog has duplicate slugs")

    def blank_prompt_flag(post: dict) -> dict:
        if post.get("public_prompt"):
            return post
        copied = dict(post)
        copied["public_prompt"] = "未取得"
        return copied

    def fresh(post: dict, kind: str, section: str | None = None, preserved_slug: str | None = None) -> dict:
        local = set(used)
        if preserved_slug:
            local.discard(preserved_slug)
        row = blank_prompt_flag(post)
        if kind == "gallery":
            record = to_gallery(row, local, BATCH6_SNAPSHOT, normalize_metrics=True)
        elif kind == "context":
            record = to_context(row, local, section or "official", BATCH6_SNAPSHOT, normalize_metrics=True)
        else:
            if not row.get("partition"):
                row = dict(row)
                row["partition"] = "excluded"
            record = to_excluded(row, local, BATCH6_SNAPSHOT, normalize_metrics=True)
        if preserved_slug:
            record["slug"] = preserved_slug
        elif record["slug"] in used:
            raise SystemExit(f"slug collision {record['slug']} for {record['id']}")
        else:
            used.add(record["slug"])
        if record.get("prompt") not in (None,):
            raise SystemExit(f"refusing a prompt that is not verbatim on {record['id']}")
        return record

    gallery: list[dict] = []
    context: list[dict] = []
    excluded: list[dict] = []
    added = Counter()
    rescued = Counter()
    for post in posts:
        post_id = str(post["id"])
        partition = post["partition"]
        if partition == "gallery" and post_id in live["gallery"]:
            gallery.append(live["gallery"][post_id])
        elif partition == "gallery":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            gallery.append(fresh(post, "gallery", preserved_slug=preserved))
            if preserved:
                rescued["gallery"] += 1
            else:
                added["gallery"] += 1
        elif partition == "official" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "official":
            context.append(fresh(post, "context", "official"))
            added["official"] += 1
        elif partition == "context" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "context":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            context.append(fresh(post, "context", context_section(post["summary_zh"]), preserved))
            if preserved:
                rescued["context"] += 1
            else:
                added["context"] += 1
        else:
            raise SystemExit(f"unexpected partition {partition}")

    for item in excluded_items:
        post_id = str(item["id"])
        if post_id in live["excluded"]:
            existing = live["excluded"][post_id]
            if existing["author"] != item["handle"] or existing["post_url"] != item["url"]:
                raise SystemExit(f"existing excluded id {post_id} changed handle or url")
            excluded.append(existing)
        elif post_id in old_ids:
            raise SystemExit(f"sixth batch excludes an id that was already kept: {post_id}")
        else:
            excluded.append(fresh(item, "excluded"))
            added["excluded"] += 1

    for bucket, rows in (("gallery", gallery), ("context", context)):
        for item in rows:
            if item["id"] not in baseline[bucket]:
                continue
            if item is not live[bucket][item["id"]] or item != baseline[bucket][item["id"]]:
                raise SystemExit(f"existing {bucket} row changed: {item['id']}")
    for item in excluded:
        if item["id"] not in baseline["excluded"]:
            continue
        if item is not live["excluded"][item["id"]] or item != baseline["excluded"][item["id"]]:
            raise SystemExit(f"existing excluded row changed: {item['id']}")

    kept_ids = {item["id"] for item in gallery + context + excluded}
    if not old_ids <= kept_ids:
        raise SystemExit(f"dropped existing ids: {sorted(old_ids - kept_ids)[:8]}")
    if len(gallery) != 4770 or len(context) != 2120 or len(excluded) != 7653:
        raise SystemExit(
            "mapped counts "
            f"gallery={len(gallery)} context={len(context)} excluded={len(excluded)} "
            f"added={dict(added)} rescued={dict(rescued)}. "
            "Expected 4770/2120/7653 from the locked snapshot. Rows were not added or removed to force that."
        )
    if dict(added) != BATCH6_ADDED or dict(rescued):
        raise SystemExit(f"sixth-batch delta changed added={dict(added)} rescued={dict(rescued)}")

    identity: dict[str, tuple[str, dict]] = {}
    for item in gallery:
        identity[item["id"]] = ("gallery", item)
    for item in context:
        source = item.get("partition_source")
        identity[item["id"]] = ("official" if source == "official" else "context", item)
    if set(identity) != set(post_by_id):
        raise SystemExit("catalog kept ids do not match posts.json")
    for post_id, post in post_by_id.items():
        partition, item = identity[post_id]
        if partition != post["partition"] or item["author"] != post["handle"] or item["post_url"] != post["url"]:
            raise SystemExit(f"id, handle, url, or partition drifted for {post_id}")
    if {item["id"] for item in excluded} != set(excluded_by_id):
        raise SystemExit("excluded ids do not match excluded.json")

    records = gallery + context + excluded
    category_counts = {key: 0 for key in CATEGORY_LABELS}
    category_counts.update(Counter(item["category"] for item in gallery))
    section_counts = {key: 0 for key in SECTION_LABELS}
    section_counts.update(Counter(item["section"] for item in context))
    prelaunch_kept = sum(1 for item in gallery + context if item["prelaunch_claim"])
    if prelaunch_kept != 22:
        raise SystemExit(
            f"prelaunch kept {prelaunch_kept} != 22. "
            "The count was not edited to match; check which rows flipped."
        )
    official_rows = [item for item in context if item["partition_source"] == "official"]
    if len(official_rows) != 23:
        raise SystemExit(f"official partition in context is {len(official_rows)} != 23")
    if any(item.get("prompt") not in (None,) for item in gallery):
        raise SystemExit("a gallery prompt was filled without verbatim post text")

    meta = {
        "model_name": "GPT-6.3 Astra",
        "also_known_as": ["Astra 6.3"],
        "model_status": "officially_announced",
        "official_release_confirmed": True,
        "official_announce_hkt": f"2026-12-12 03:11:38 {TZ_SUFFIX}",
        "official_announce_url": f"https://x.com/OpenAI/status/{OFFICIAL_ID}",
        "official_post_id": OFFICIAL_ID,
        "collection_status": "in_progress",
        "collection_status_zh": "整理中",
        "batch": "sixth_confirmed",
        "batch_note": (
            "已併入首批、第三批、第四批、第五批與第六批已確認案例，不是最終全集。"
            "之後還會補上尚未確認的案例。先前已收錄條目的 id 與內文保留，沒有刪除。"
        ),
        "generated_at_hkt": BATCH6_SNAPSHOT,
        "window": posts_doc.get("window"),
        "timezone": TZ_SUFFIX,
        "snapshot_label": "2026-12-15 18:42 香港時間",
        "prior_snapshot_label": fifth_label,
        "fourth_snapshot_label": fourth_label,
        "third_snapshot_label": third_label,
        "earliest_snapshot_label": earliest_label,
        "snapshot_sha256": {"posts": posts_sha, "excluded": excluded_sha},
        "independently_reproduced": False,
        "source_counts": {
            "kept": len(gallery) + len(context),
            "gallery_partition": partitions["gallery"],
            "context_partition": partitions["context"],
            "official_partition": partitions["official"],
            "excluded": len(excluded),
        },
        "seed_post_count": len(records),
        "gallery_count": len(gallery),
        "gallery_in_seed_count": sum(1 for item in gallery if item["in_seed"]),
        "gallery_resolved_original_count": sum(1 for item in gallery if not item["in_seed"]),
        "context_count": len(context),
        "excluded_count": len(excluded),
        "prompt_file_count": sum(1 for item in gallery if item["prompt"] is not None),
        "prompt_partial_count": sum(1 for item in gallery if item["prompt"] is not None and item["prompt_partial"]),
        "prelaunch_claim_count": prelaunch_kept,
        "excluded_prelaunch_claim_count": sum(1 for item in excluded if item["prelaunch_claim"]),
        "category_counts": category_counts,
        "category_labels": CATEGORY_LABELS,
        "section_counts": section_counts,
        "section_labels": SECTION_LABELS,
        "preserve_strings": preserve_strings(records),
        "merge_counts": {
            "added": dict(added),
            "rescued_from_excluded": dict(rescued),
        },
        "classification": (
            "gallery：先對照（點名其他模型且有 vs／對比／same prompt／並排等），"
            "再遊戲，再代碼場景，其餘為影片、地圖與聲音。"
            "posts.json 的 official 全部進 context.official。"
            "context：先基準整理，再實測與基準，再額度速度價格，再對照，其餘歸官方發布脈絡。"
            "excluded.json 只進 excluded。"
            "第六批沿用同一分區。先前 id 保留；本批只追加新 id，沒有從排除收回，也沒有改分區。"
        ),
    }
    print(
        f"merge preserved_ids={len(old_ids)} kept_before={len(kept_before)} "
        f"added={dict(added)} rescued_from_excluded={dict(rescued)}"
    )
    return {"meta": meta, "gallery": gallery, "context": context, "excluded": excluded}


def merge_seventh(base_path: Path, posts_path: Path, excluded_path: Path) -> dict:
    """Keep every sixth-batch row and id. Append the seventh-batch snapshot.

    Rows already in gallery, context, or excluded stay as they are, including
    preview URLs and the snapshot their metrics were taken from. Nothing is
    dropped to hit a target count. The seventh batch does not move an excluded
    id back into the gallery or context.
    """
    posts_sha = sha256_file(posts_path)
    excluded_sha = sha256_file(excluded_path)
    if posts_sha != BATCH7_POSTS_SHA256:
        raise SystemExit(f"posts.json sha256 {posts_sha} != locked seventh batch")
    if excluded_sha != BATCH7_EXCLUDED_SHA256:
        raise SystemExit(f"excluded.json sha256 {excluded_sha} != locked seventh batch")

    base = json.loads(base_path.read_text(encoding="utf-8"))
    posts_doc = json.loads(posts_path.read_text(encoding="utf-8"))
    excluded_doc = json.loads(excluded_path.read_text(encoding="utf-8"))
    if posts_doc.get("generated_at_hkt") != "2026-12-16 18:46 香港時間":
        raise SystemExit(f"unexpected posts generated_at {posts_doc.get('generated_at_hkt')}")
    if excluded_doc.get("generated_at_hkt") != "2026-12-16 18:46 香港時間":
        raise SystemExit(f"unexpected excluded generated_at {excluded_doc.get('generated_at_hkt')}")
    if base.get("meta", {}).get("batch") != "sixth_confirmed":
        raise SystemExit("seventh batch must merge onto the sixth confirmed catalog")
    sixth_label = base["meta"].get("snapshot_label")
    fifth_label = base["meta"].get("prior_snapshot_label")
    fourth_label = base["meta"].get("fourth_snapshot_label")
    third_label = base["meta"].get("third_snapshot_label")
    earliest_label = base["meta"].get("earliest_snapshot_label")
    if (sixth_label, fifth_label, fourth_label, third_label, earliest_label) != (
        "2026-12-15 18:42 香港時間",
        "2026-12-14 18:45 香港時間",
        "2026-12-13 18:40:00 香港時間",
        "2026-12-12 19:20:00 香港時間",
        "2026-12-12 14:24:37 香港時間",
    ):
        raise SystemExit("base snapshot labels are not the sixth confirmed catalog")

    posts = posts_doc["posts"]
    excluded_items = excluded_doc["items"]
    partitions = Counter(post["partition"] for post in posts)
    if partitions != Counter({"gallery": 6259, "context": 2366, "official": 23}):
        raise SystemExit(f"partition counts changed: {dict(partitions)}")
    if excluded_doc.get("count") != 9819 or len(excluded_items) != 9819:
        raise SystemExit("excluded snapshot is not 9819 rows")
    if len(posts) != 8648:
        raise SystemExit(f"posts.json has {len(posts)} rows, expected 8648")
    if len({str(post["id"]) for post in posts}) != len(posts):
        raise SystemExit("posts.json ids are not unique")
    if len({str(item["id"]) for item in excluded_items}) != len(excluded_items):
        raise SystemExit("excluded.json ids are not unique")
    post_by_id = {str(post["id"]): post for post in posts}
    excluded_by_id = {str(item["id"]): item for item in excluded_items}
    if post_by_id.keys() & excluded_by_id.keys():
        raise SystemExit("excluded ids also appear in posts")

    baseline = {
        bucket: {item["id"]: copy.deepcopy(item) for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    live = {
        bucket: {item["id"]: item for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    old_ids = set(baseline["gallery"]) | set(baseline["context"]) | set(baseline["excluded"])
    if len(old_ids) != sum(len(rows) for rows in baseline.values()):
        raise SystemExit("base catalog has duplicate ids")
    kept_before = set(baseline["gallery"]) | set(baseline["context"])
    if len(kept_before) != 6890 or len(baseline["excluded"]) != 7653:
        raise SystemExit(
            f"base catalog is not the sixth batch "
            f"(kept={len(kept_before)} excluded={len(baseline['excluded'])})"
        )

    for post_id, post in post_by_id.items():
        if post_id in baseline["gallery"] and post["partition"] != "gallery":
            raise SystemExit(f"existing gallery id {post_id} changed partition")
        if post_id in baseline["context"]:
            source = baseline["context"][post_id]["partition_source"]
            if source == "official" and post["partition"] != "official":
                raise SystemExit(f"official id {post_id} left the official partition")
            if source != "official" and post["partition"] != "context":
                raise SystemExit(f"existing context id {post_id} changed partition")
        if post_id in baseline["gallery"] or post_id in baseline["context"]:
            item = live["gallery"].get(post_id) or live["context"][post_id]
            if item["author"] != post["handle"] or item["post_url"] != post["url"]:
                raise SystemExit(f"existing id {post_id} changed handle or url")
            continue
        if post_id not in baseline["excluded"] and post_id not in old_ids:
            continue
        if post_id in baseline["excluded"]:
            raise SystemExit(f"seventh batch keeps an id that was excluded: {post_id}")
    missing = sorted(old_ids - (set(post_by_id) | set(excluded_by_id)))
    if missing:
        raise SystemExit(
            f"{len(missing)} existing ids are absent from the seventh batch, "
            f"for example {missing[:8]}. They were not dropped."
        )

    used = {item["slug"] for rows in baseline.values() for item in rows.values()}
    if len(used) != len(old_ids):
        raise SystemExit("base catalog has duplicate slugs")

    def blank_prompt_flag(post: dict) -> dict:
        if post.get("public_prompt"):
            return post
        copied = dict(post)
        copied["public_prompt"] = "未取得"
        return copied

    def fresh(post: dict, kind: str, section: str | None = None, preserved_slug: str | None = None) -> dict:
        local = set(used)
        if preserved_slug:
            local.discard(preserved_slug)
        row = blank_prompt_flag(post)
        if kind == "gallery":
            record = to_gallery(row, local, BATCH7_SNAPSHOT, normalize_metrics=True)
        elif kind == "context":
            record = to_context(row, local, section or "official", BATCH7_SNAPSHOT, normalize_metrics=True)
        else:
            if not row.get("partition"):
                row = dict(row)
                row["partition"] = "excluded"
            record = to_excluded(row, local, BATCH7_SNAPSHOT, normalize_metrics=True)
        if preserved_slug:
            record["slug"] = preserved_slug
        elif record["slug"] in used:
            raise SystemExit(f"slug collision {record['slug']} for {record['id']}")
        else:
            used.add(record["slug"])
        if record.get("prompt") not in (None,):
            raise SystemExit(f"refusing a prompt that is not verbatim on {record['id']}")
        return record

    gallery: list[dict] = []
    context: list[dict] = []
    excluded: list[dict] = []
    added = Counter()
    rescued = Counter()
    for post in posts:
        post_id = str(post["id"])
        partition = post["partition"]
        if partition == "gallery" and post_id in live["gallery"]:
            gallery.append(live["gallery"][post_id])
        elif partition == "gallery":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            gallery.append(fresh(post, "gallery", preserved_slug=preserved))
            if preserved:
                rescued["gallery"] += 1
            else:
                added["gallery"] += 1
        elif partition == "official" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "official":
            context.append(fresh(post, "context", "official"))
            added["official"] += 1
        elif partition == "context" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "context":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            context.append(fresh(post, "context", context_section(post["summary_zh"]), preserved))
            if preserved:
                rescued["context"] += 1
            else:
                added["context"] += 1
        else:
            raise SystemExit(f"unexpected partition {partition}")

    for item in excluded_items:
        post_id = str(item["id"])
        if post_id in live["excluded"]:
            existing = live["excluded"][post_id]
            if existing["author"] != item["handle"] or existing["post_url"] != item["url"]:
                raise SystemExit(f"existing excluded id {post_id} changed handle or url")
            excluded.append(existing)
        elif post_id in old_ids:
            raise SystemExit(f"seventh batch excludes an id that was already kept: {post_id}")
        else:
            excluded.append(fresh(item, "excluded"))
            added["excluded"] += 1

    for bucket, rows in (("gallery", gallery), ("context", context)):
        for item in rows:
            if item["id"] not in baseline[bucket]:
                continue
            if item is not live[bucket][item["id"]] or item != baseline[bucket][item["id"]]:
                raise SystemExit(f"existing {bucket} row changed: {item['id']}")
    for item in excluded:
        if item["id"] not in baseline["excluded"]:
            continue
        if item is not live["excluded"][item["id"]] or item != baseline["excluded"][item["id"]]:
            raise SystemExit(f"existing excluded row changed: {item['id']}")

    kept_ids = {item["id"] for item in gallery + context + excluded}
    if not old_ids <= kept_ids:
        raise SystemExit(f"dropped existing ids: {sorted(old_ids - kept_ids)[:8]}")
    if len(gallery) != 6259 or len(context) != 2389 or len(excluded) != 9819:
        raise SystemExit(
            "mapped counts "
            f"gallery={len(gallery)} context={len(context)} excluded={len(excluded)} "
            f"added={dict(added)} rescued={dict(rescued)}. "
            "Expected 6259/2389/9819 from the locked snapshot. Rows were not added or removed to force that."
        )
    for key in ("gallery", "context", "official", "excluded"):
        added.setdefault(key, 0)
    if dict(added) != BATCH7_ADDED or dict(rescued):
        raise SystemExit(f"seventh-batch delta changed added={dict(added)} rescued={dict(rescued)}")

    identity: dict[str, tuple[str, dict]] = {}
    for item in gallery:
        identity[item["id"]] = ("gallery", item)
    for item in context:
        source = item.get("partition_source")
        identity[item["id"]] = ("official" if source == "official" else "context", item)
    if set(identity) != set(post_by_id):
        raise SystemExit("catalog kept ids do not match posts.json")
    for post_id, post in post_by_id.items():
        partition, item = identity[post_id]
        if partition != post["partition"] or item["author"] != post["handle"] or item["post_url"] != post["url"]:
            raise SystemExit(f"id, handle, url, or partition drifted for {post_id}")
    if {item["id"] for item in excluded} != set(excluded_by_id):
        raise SystemExit("excluded ids do not match excluded.json")

    records = gallery + context + excluded
    category_counts = {key: 0 for key in CATEGORY_LABELS}
    category_counts.update(Counter(item["category"] for item in gallery))
    section_counts = {key: 0 for key in SECTION_LABELS}
    section_counts.update(Counter(item["section"] for item in context))
    prelaunch_kept = sum(1 for item in gallery + context if item["prelaunch_claim"])
    if prelaunch_kept != 22:
        raise SystemExit(
            f"prelaunch kept {prelaunch_kept} != 22. "
            "The count was not edited to match; check which rows flipped."
        )
    official_rows = [item for item in context if item["partition_source"] == "official"]
    if len(official_rows) != 23:
        raise SystemExit(f"official partition in context is {len(official_rows)} != 23")
    if any(item.get("prompt") not in (None,) for item in gallery):
        raise SystemExit("a gallery prompt was filled without verbatim post text")

    meta = {
        "model_name": "GPT-6.3 Astra",
        "also_known_as": ["Astra 6.3"],
        "model_status": "officially_announced",
        "official_release_confirmed": True,
        "official_announce_hkt": f"2026-12-12 03:11:38 {TZ_SUFFIX}",
        "official_announce_url": f"https://x.com/OpenAI/status/{OFFICIAL_ID}",
        "official_post_id": OFFICIAL_ID,
        "collection_status": "in_progress",
        "collection_status_zh": "整理中",
        "batch": "seventh_confirmed",
        "batch_note": (
            "已併入首批、第三批、第四批、第五批、第六批與第七批已確認案例，不是最終全集。"
            "之後還會補上尚未確認的案例。先前已收錄條目的 id 與內文保留，沒有刪除。"
        ),
        "generated_at_hkt": BATCH7_SNAPSHOT,
        "window": posts_doc.get("window"),
        "timezone": TZ_SUFFIX,
        "snapshot_label": "2026-12-16 18:46 香港時間",
        "prior_snapshot_label": sixth_label,
        "fourth_snapshot_label": fourth_label,
        "third_snapshot_label": third_label,
        "earliest_snapshot_label": earliest_label,
        "snapshot_sha256": {"posts": posts_sha, "excluded": excluded_sha},
        "independently_reproduced": False,
        "source_counts": {
            "kept": len(gallery) + len(context),
            "gallery_partition": partitions["gallery"],
            "context_partition": partitions["context"],
            "official_partition": partitions["official"],
            "excluded": len(excluded),
        },
        "seed_post_count": len(records),
        "gallery_count": len(gallery),
        "gallery_in_seed_count": sum(1 for item in gallery if item["in_seed"]),
        "gallery_resolved_original_count": sum(1 for item in gallery if not item["in_seed"]),
        "context_count": len(context),
        "excluded_count": len(excluded),
        "prompt_file_count": sum(1 for item in gallery if item["prompt"] is not None),
        "prompt_partial_count": sum(1 for item in gallery if item["prompt"] is not None and item["prompt_partial"]),
        "prelaunch_claim_count": prelaunch_kept,
        "excluded_prelaunch_claim_count": sum(1 for item in excluded if item["prelaunch_claim"]),
        "category_counts": category_counts,
        "category_labels": CATEGORY_LABELS,
        "section_counts": section_counts,
        "section_labels": SECTION_LABELS,
        "preserve_strings": preserve_strings(records),
        "merge_counts": {
            "added": dict(added),
            "rescued_from_excluded": dict(rescued),
        },
        "classification": (
            "gallery：先對照（點名其他模型且有 vs／對比／same prompt／並排等），"
            "再遊戲，再代碼場景，其餘為影片、地圖與聲音。"
            "posts.json 的 official 全部進 context.official。"
            "context：先基準整理，再實測與基準，再額度速度價格，再對照，其餘歸官方發布脈絡。"
            "excluded.json 只進 excluded。"
            "第六批、第七批沿用同一分區。先前 id 保留；本批只追加新 id，沒有從排除收回，也沒有改分區。"
        ),
    }
    print(
        f"merge preserved_ids={len(old_ids)} kept_before={len(kept_before)} "
        f"added={dict(added)} rescued_from_excluded={dict(rescued)}"
    )
    return {"meta": meta, "gallery": gallery, "context": context, "excluded": excluded}


def merge_eighth(base_path: Path, posts_path: Path, excluded_path: Path) -> dict:
    """Keep every seventh-batch row and id. Append the eighth-batch snapshot.

    Rows already in gallery, context, or excluded stay as they are, including
    preview URLs and the snapshot their metrics were taken from. Nothing is
    dropped to hit a target count. The eighth batch does not move an excluded
    id back into the gallery or context.

    The shipped ``data/videos.json`` for this batch is the supplied catalog,
    not this function's return value. New rows there already carry preview
    URLs, and some category, section, and title labels differ from the
    heuristics below. Do not write this function's output over that file.
    """
    posts_sha = sha256_file(posts_path)
    excluded_sha = sha256_file(excluded_path)
    if posts_sha != BATCH8_POSTS_SHA256:
        raise SystemExit(f"posts.json sha256 {posts_sha} != locked eighth batch")
    if excluded_sha != BATCH8_EXCLUDED_SHA256:
        raise SystemExit(f"excluded.json sha256 {excluded_sha} != locked eighth batch")

    base = json.loads(base_path.read_text(encoding="utf-8"))
    posts_doc = json.loads(posts_path.read_text(encoding="utf-8"))
    excluded_doc = json.loads(excluded_path.read_text(encoding="utf-8"))
    if posts_doc.get("generated_at_hkt") != "2026-12-17 18:38:41 香港時間":
        raise SystemExit(f"unexpected posts generated_at {posts_doc.get('generated_at_hkt')}")
    if excluded_doc.get("generated_at_hkt") != "2026-12-17 18:38:41 香港時間":
        raise SystemExit(f"unexpected excluded generated_at {excluded_doc.get('generated_at_hkt')}")
    if base.get("meta", {}).get("batch") != "seventh_confirmed":
        raise SystemExit("eighth batch must merge onto the seventh confirmed catalog")
    seventh_label = base["meta"].get("snapshot_label")
    sixth_label = base["meta"].get("prior_snapshot_label")
    fourth_label = base["meta"].get("fourth_snapshot_label")
    third_label = base["meta"].get("third_snapshot_label")
    earliest_label = base["meta"].get("earliest_snapshot_label")
    if (seventh_label, sixth_label, fourth_label, third_label, earliest_label) != (
        "2026-12-16 18:46 香港時間",
        "2026-12-15 18:42 香港時間",
        "2026-12-13 18:40:00 香港時間",
        "2026-12-12 19:20:00 香港時間",
        "2026-12-12 14:24:37 香港時間",
    ):
        raise SystemExit("base snapshot labels are not the seventh confirmed catalog")

    posts = posts_doc["posts"]
    excluded_items = excluded_doc["items"]
    partitions = Counter(post["partition"] for post in posts)
    if partitions != Counter({"gallery": 7336, "context": 2937, "official": 24}):
        raise SystemExit(f"partition counts changed: {dict(partitions)}")
    if excluded_doc.get("count") != 12069 or len(excluded_items) != 12069:
        raise SystemExit("excluded snapshot is not 12069 rows")
    if len(posts) != 10297:
        raise SystemExit(f"posts.json has {len(posts)} rows, expected 10297")
    if len({str(post["id"]) for post in posts}) != len(posts):
        raise SystemExit("posts.json ids are not unique")
    if len({str(item["id"]) for item in excluded_items}) != len(excluded_items):
        raise SystemExit("excluded.json ids are not unique")
    post_by_id = {str(post["id"]): post for post in posts}
    excluded_by_id = {str(item["id"]): item for item in excluded_items}
    if post_by_id.keys() & excluded_by_id.keys():
        raise SystemExit("excluded ids also appear in posts")

    baseline = {
        bucket: {item["id"]: copy.deepcopy(item) for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    live = {
        bucket: {item["id"]: item for item in base[bucket]}
        for bucket in ("gallery", "context", "excluded")
    }
    old_ids = set(baseline["gallery"]) | set(baseline["context"]) | set(baseline["excluded"])
    if len(old_ids) != sum(len(rows) for rows in baseline.values()):
        raise SystemExit("base catalog has duplicate ids")
    kept_before = set(baseline["gallery"]) | set(baseline["context"])
    if len(kept_before) != 8648 or len(baseline["excluded"]) != 9819:
        raise SystemExit(
            f"base catalog is not the seventh batch "
            f"(kept={len(kept_before)} excluded={len(baseline['excluded'])})"
        )

    for post_id, post in post_by_id.items():
        if post_id in baseline["gallery"] and post["partition"] != "gallery":
            raise SystemExit(f"existing gallery id {post_id} changed partition")
        if post_id in baseline["context"]:
            source = baseline["context"][post_id]["partition_source"]
            if source == "official" and post["partition"] != "official":
                raise SystemExit(f"official id {post_id} left the official partition")
            if source != "official" and post["partition"] != "context":
                raise SystemExit(f"existing context id {post_id} changed partition")
        if post_id in baseline["gallery"] or post_id in baseline["context"]:
            item = live["gallery"].get(post_id) or live["context"][post_id]
            if item["author"] != post["handle"] or item["post_url"] != post["url"]:
                raise SystemExit(f"existing id {post_id} changed handle or url")
            continue
        if post_id not in baseline["excluded"] and post_id not in old_ids:
            continue
        if post_id in baseline["excluded"]:
            raise SystemExit(f"eighth batch keeps an id that was excluded: {post_id}")
    missing = sorted(old_ids - (set(post_by_id) | set(excluded_by_id)))
    if missing:
        raise SystemExit(
            f"{len(missing)} existing ids are absent from the eighth batch, "
            f"for example {missing[:8]}. They were not dropped."
        )

    used = {item["slug"] for rows in baseline.values() for item in rows.values()}
    if len(used) != len(old_ids):
        raise SystemExit("base catalog has duplicate slugs")

    def blank_prompt_flag(post: dict) -> dict:
        if post.get("public_prompt"):
            return post
        copied = dict(post)
        copied["public_prompt"] = "未取得"
        return copied

    def fresh(post: dict, kind: str, section: str | None = None, preserved_slug: str | None = None) -> dict:
        local = set(used)
        if preserved_slug:
            local.discard(preserved_slug)
        row = blank_prompt_flag(post)
        if kind == "gallery":
            record = to_gallery(row, local, BATCH8_SNAPSHOT, normalize_metrics=True)
        elif kind == "context":
            record = to_context(row, local, section or "official", BATCH8_SNAPSHOT, normalize_metrics=True)
        else:
            if not row.get("partition"):
                row = dict(row)
                row["partition"] = "excluded"
            record = to_excluded(row, local, BATCH8_SNAPSHOT, normalize_metrics=True)
        if preserved_slug:
            record["slug"] = preserved_slug
        elif record["slug"] in used:
            raise SystemExit(f"slug collision {record['slug']} for {record['id']}")
        else:
            used.add(record["slug"])
        if record.get("prompt") not in (None,):
            raise SystemExit(f"refusing a prompt that is not verbatim on {record['id']}")
        return record

    gallery: list[dict] = []
    context: list[dict] = []
    excluded: list[dict] = []
    added = Counter()
    rescued = Counter()
    for post in posts:
        post_id = str(post["id"])
        partition = post["partition"]
        if partition == "gallery" and post_id in live["gallery"]:
            gallery.append(live["gallery"][post_id])
        elif partition == "gallery":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            gallery.append(fresh(post, "gallery", preserved_slug=preserved))
            if preserved:
                rescued["gallery"] += 1
            else:
                added["gallery"] += 1
        elif partition == "official" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "official":
            context.append(fresh(post, "context", "official"))
            added["official"] += 1
        elif partition == "context" and post_id in live["context"]:
            context.append(live["context"][post_id])
        elif partition == "context":
            preserved = live["excluded"][post_id]["slug"] if post_id in live["excluded"] else None
            context.append(fresh(post, "context", context_section(post["summary_zh"]), preserved))
            if preserved:
                rescued["context"] += 1
            else:
                added["context"] += 1
        else:
            raise SystemExit(f"unexpected partition {partition}")

    for item in excluded_items:
        post_id = str(item["id"])
        if post_id in live["excluded"]:
            existing = live["excluded"][post_id]
            if existing["author"] != item["handle"] or existing["post_url"] != item["url"]:
                raise SystemExit(f"existing excluded id {post_id} changed handle or url")
            excluded.append(existing)
        elif post_id in old_ids:
            raise SystemExit(f"eighth batch excludes an id that was already kept: {post_id}")
        else:
            excluded.append(fresh(item, "excluded"))
            added["excluded"] += 1

    for bucket, rows in (("gallery", gallery), ("context", context)):
        for item in rows:
            if item["id"] not in baseline[bucket]:
                continue
            if item is not live[bucket][item["id"]] or item != baseline[bucket][item["id"]]:
                raise SystemExit(f"existing {bucket} row changed: {item['id']}")
    for item in excluded:
        if item["id"] not in baseline["excluded"]:
            continue
        if item is not live["excluded"][item["id"]] or item != baseline["excluded"][item["id"]]:
            raise SystemExit(f"existing excluded row changed: {item['id']}")

    kept_ids = {item["id"] for item in gallery + context + excluded}
    if not old_ids <= kept_ids:
        raise SystemExit(f"dropped existing ids: {sorted(old_ids - kept_ids)[:8]}")
    if len(gallery) != 7336 or len(context) != 2961 or len(excluded) != 12069:
        raise SystemExit(
            "mapped counts "
            f"gallery={len(gallery)} context={len(context)} excluded={len(excluded)} "
            f"added={dict(added)} rescued={dict(rescued)}. "
            "Expected 7336/2961/12069 from the locked snapshot. Rows were not added or removed to force that."
        )
    for key in ("gallery", "context", "official", "excluded"):
        added.setdefault(key, 0)
    if dict(added) != BATCH8_ADDED or dict(rescued):
        raise SystemExit(f"eighth-batch delta changed added={dict(added)} rescued={dict(rescued)}")

    identity: dict[str, tuple[str, dict]] = {}
    for item in gallery:
        identity[item["id"]] = ("gallery", item)
    for item in context:
        source = item.get("partition_source")
        identity[item["id"]] = ("official" if source == "official" else "context", item)
    if set(identity) != set(post_by_id):
        raise SystemExit("catalog kept ids do not match posts.json")
    for post_id, post in post_by_id.items():
        partition, item = identity[post_id]
        if partition != post["partition"] or item["author"] != post["handle"] or item["post_url"] != post["url"]:
            raise SystemExit(f"id, handle, url, or partition drifted for {post_id}")
    if {item["id"] for item in excluded} != set(excluded_by_id):
        raise SystemExit("excluded ids do not match excluded.json")

    records = gallery + context + excluded
    category_counts = {key: 0 for key in CATEGORY_LABELS}
    category_counts.update(Counter(item["category"] for item in gallery))
    section_counts = {key: 0 for key in SECTION_LABELS}
    section_counts.update(Counter(item["section"] for item in context))
    prelaunch_kept = sum(1 for item in gallery + context if item["prelaunch_claim"])
    if prelaunch_kept != 22:
        raise SystemExit(
            f"prelaunch kept {prelaunch_kept} != 22. "
            "The count was not edited to match; check which rows flipped."
        )
    official_rows = [item for item in context if item["partition_source"] == "official"]
    if len(official_rows) != 24:
        raise SystemExit(f"official partition in context is {len(official_rows)} != 24")
    if any(item.get("prompt") not in (None,) for item in gallery):
        raise SystemExit("a gallery prompt was filled without verbatim post text")

    meta = {
        "model_name": "GPT-6.3 Astra",
        "also_known_as": ["Astra 6.3"],
        "model_status": "officially_announced",
        "official_release_confirmed": True,
        "official_announce_hkt": f"2026-12-12 03:11:38 {TZ_SUFFIX}",
        "official_announce_url": f"https://x.com/OpenAI/status/{OFFICIAL_ID}",
        "official_post_id": OFFICIAL_ID,
        "collection_status": "in_progress",
        "collection_status_zh": "整理中",
        "batch": "eighth_confirmed",
        "batch_note": (
            "已併入首批、第三批、第四批、第五批、第六批、第七批與第八批已確認案例，不是最終全集。"
            "之後還會補上尚未確認的案例。先前已收錄條目的 id 與內文保留，沒有刪除。"
        ),
        "generated_at_hkt": BATCH8_SNAPSHOT,
        "window": posts_doc.get("window"),
        "timezone": TZ_SUFFIX,
        "snapshot_label": "2026-12-17 18:38:41 香港時間",
        "prior_snapshot_label": seventh_label,
        "fourth_snapshot_label": fourth_label,
        "third_snapshot_label": third_label,
        "earliest_snapshot_label": earliest_label,
        "snapshot_sha256": {"posts": posts_sha, "excluded": excluded_sha},
        "independently_reproduced": False,
        "source_counts": {
            "kept": len(gallery) + len(context),
            "gallery_partition": partitions["gallery"],
            "context_partition": partitions["context"],
            "official_partition": partitions["official"],
            "excluded": len(excluded),
        },
        "seed_post_count": len(records),
        "gallery_count": len(gallery),
        "gallery_in_seed_count": sum(1 for item in gallery if item["in_seed"]),
        "gallery_resolved_original_count": sum(1 for item in gallery if not item["in_seed"]),
        "context_count": len(context),
        "excluded_count": len(excluded),
        "prompt_file_count": sum(1 for item in gallery if item["prompt"] is not None),
        "prompt_partial_count": sum(1 for item in gallery if item["prompt"] is not None and item["prompt_partial"]),
        "prelaunch_claim_count": prelaunch_kept,
        "excluded_prelaunch_claim_count": sum(1 for item in excluded if item["prelaunch_claim"]),
        "category_counts": category_counts,
        "category_labels": CATEGORY_LABELS,
        "section_counts": section_counts,
        "section_labels": SECTION_LABELS,
        "preserve_strings": preserve_strings(records),
        "merge_counts": {
            "added": dict(added),
            "rescued_from_excluded": dict(rescued),
        },
        "classification": (
            "gallery：先對照（點名其他模型且有 vs／對比／same prompt／並排等），"
            "再遊戲，再代碼場景，其餘為影片、地圖與聲音。"
            "posts.json 的 official 全部進 context.official。"
            "context：先基準整理，再實測與基準，再額度速度價格，再對照，其餘歸官方發布脈絡。"
            "excluded.json 只進 excluded。"
            "第六批、第七批、第八批沿用同一分區。先前 id 保留；本批只追加新 id，沒有從排除收回，也沒有改分區。"
        ),
    }
    print(
        f"merge preserved_ids={len(old_ids)} kept_before={len(kept_before)} "
        f"added={dict(added)} rescued_from_excluded={dict(rescued)}"
    )
    return {"meta": meta, "gallery": gallery, "context": context, "excluded": excluded}


def merge_ninth(base_path: Path, posts_path: Path, excluded_path: Path) -> dict:
    """Keep every eighth-batch row and id. Append the ninth-batch delta.

    ``posts_path`` is the added-versus-eighth-batch file, not the full
    posts.json. ``excluded_path`` is only the newly excluded rows. Rows already
    in gallery, context, or excluded stay as they are, including preview URLs
    and the snapshot their metrics were taken from. Nothing is dropped, no
    partition changes, and no excluded id is brought back.

    The locked full-snapshot hashes are the ninth-batch manifest values. This
    function does not rehash a full posts.json, because the input is the delta.
    """
    base = json.loads(base_path.read_text(encoding="utf-8"))
    posts_doc = json.loads(posts_path.read_text(encoding="utf-8"))
    excluded_doc = json.loads(excluded_path.read_text(encoding="utf-8"))
    if posts_doc.get("generated_at_hkt") != "2026-12-18 18:29:58 香港時間":
        raise SystemExit(f"unexpected posts generated_at {posts_doc.get('generated_at_hkt')}")
    if posts_doc.get("added_vs_batch8") != 917:
        raise SystemExit(f"added_vs_batch8 is {posts_doc.get('added_vs_batch8')} != 917")
    if posts_doc.get("partitions") != {"official": 0, "gallery": 552, "context": 365}:
        raise SystemExit(f"delta partition header changed: {posts_doc.get('partitions')}")
    if base.get("meta", {}).get("batch") != "eighth_confirmed":
        raise SystemExit("ninth batch must merge onto the eighth confirmed catalog")
    eighth_label = base["meta"].get("snapshot_label")
    if eighth_label != "2026-12-17 18:38:41 香港時間":
        raise SystemExit("base snapshot label is not the eighth confirmed catalog")
    if (
        base["meta"].get("gallery_count") != 7336
        or base["meta"].get("context_count") != 2961
        or base["meta"].get("excluded_count") != 12069
        or base["meta"].get("seed_post_count") != 22366
    ):
        raise SystemExit("base catalog counts are not the eighth confirmed catalog")

    posts = posts_doc["posts"]
    if isinstance(excluded_doc, dict):
        excluded_items = excluded_doc["items"]
    elif isinstance(excluded_doc, list):
        excluded_items = excluded_doc
    else:
        raise SystemExit("excluded delta is neither a list nor an object")
    partitions = Counter(post["partition"] for post in posts)
    if partitions != Counter({"gallery": 552, "context": 365}):
        raise SystemExit(f"delta partition counts changed: {dict(partitions)}")
    if len(posts) != 917:
        raise SystemExit(f"delta posts has {len(posts)} rows, expected 917")
    if len(excluded_items) != 1690:
        raise SystemExit(f"excluded delta has {len(excluded_items)} rows, expected 1690")
    if len({str(post["id"]) for post in posts}) != len(posts):
        raise SystemExit("delta post ids are not unique")
    if len({str(item["id"]) for item in excluded_items}) != len(excluded_items):
        raise SystemExit("excluded delta ids are not unique")
    post_by_id = {str(post["id"]): post for post in posts}
    excluded_by_id = {str(item["id"]): item for item in excluded_items}
    if post_by_id.keys() & excluded_by_id.keys():
        raise SystemExit("excluded delta ids also appear in the kept delta")

    baseline = {
        bucket: [copy.deepcopy(item) for item in base[bucket]]
        for bucket in ("gallery", "context", "excluded")
    }
    old_ids = {item["id"] for rows in baseline.values() for item in rows}
    if len(old_ids) != sum(len(rows) for rows in baseline.values()):
        raise SystemExit("base catalog has duplicate ids")
    if len(baseline["gallery"]) != 7336 or len(baseline["context"]) != 2961 or len(baseline["excluded"]) != 12069:
        raise SystemExit("base row counts are not the eighth confirmed catalog")
    overlap = (set(post_by_id) | set(excluded_by_id)) & old_ids
    if overlap:
        raise SystemExit(
            f"{len(overlap)} ninth-batch ids are already in the catalog, for example {sorted(overlap)[:8]}"
        )

    used = {item["slug"] for rows in baseline.values() for item in rows}
    if len(used) != len(old_ids):
        raise SystemExit("base catalog has duplicate slugs")

    def blank_prompt_flag(post: dict) -> dict:
        if post.get("public_prompt"):
            return post
        copied = dict(post)
        copied["public_prompt"] = "未取得"
        return copied

    def fresh(post: dict, kind: str, section: str | None = None) -> dict:
        local = set(used)
        row = blank_prompt_flag(post)
        if kind == "gallery":
            record = to_gallery(row, local, BATCH9_SNAPSHOT, normalize_metrics=True)
        elif kind == "context":
            record = to_context(row, local, section or "official", BATCH9_SNAPSHOT, normalize_metrics=True)
        else:
            if not row.get("partition"):
                row = dict(row)
                row["partition"] = "excluded"
            record = to_excluded(row, local, BATCH9_SNAPSHOT, normalize_metrics=True)
        if record["slug"] in used:
            raise SystemExit(f"slug collision {record['slug']} for {record['id']}")
        used.add(record["slug"])
        if record.get("prompt") not in (None,):
            raise SystemExit(f"refusing a prompt that is not verbatim on {record['id']}")
        return record

    gallery = list(base["gallery"])
    context = list(base["context"])
    excluded = list(base["excluded"])
    added = Counter()
    for post in posts:
        partition = post["partition"]
        if partition == "gallery":
            gallery.append(fresh(post, "gallery"))
            added["gallery"] += 1
        elif partition == "context":
            context.append(fresh(post, "context", context_section(post["summary_zh"])))
            added["context"] += 1
        elif partition == "official":
            context.append(fresh(post, "context", "official"))
            added["official"] += 1
        else:
            raise SystemExit(f"unexpected partition {partition}")
    for item in excluded_items:
        excluded.append(fresh(item, "excluded"))
        added["excluded"] += 1

    if gallery[: len(baseline["gallery"])] != baseline["gallery"]:
        raise SystemExit("an existing gallery row changed")
    if context[: len(baseline["context"])] != baseline["context"]:
        raise SystemExit("an existing context row changed")
    if excluded[: len(baseline["excluded"])] != baseline["excluded"]:
        raise SystemExit("an existing excluded row changed")
    if len(gallery) != 7888 or len(context) != 3326 or len(excluded) != 13759:
        raise SystemExit(
            "mapped counts "
            f"gallery={len(gallery)} context={len(context)} excluded={len(excluded)} "
            f"added={dict(added)}. "
            "Expected 7888/3326/13759. Rows were not added or removed to force that."
        )
    for key in ("gallery", "context", "official", "excluded"):
        added.setdefault(key, 0)
    if dict(added) != BATCH9_ADDED:
        raise SystemExit(f"ninth-batch delta changed added={dict(added)}")
    kept_ids = [item["id"] for item in gallery + context + excluded]
    if len(kept_ids) != len(set(kept_ids)) or len(kept_ids) != 24973:
        raise SystemExit("merged catalog ids are not unique")
    if not old_ids <= set(kept_ids):
        raise SystemExit("dropped existing ids")

    records = gallery + context + excluded
    category_counts = Counter(item["category"] for item in gallery)
    section_counts = Counter(item["section"] for item in context)
    prelaunch_kept = sum(1 for item in gallery + context if item["prelaunch_claim"])
    if prelaunch_kept != 22:
        raise SystemExit(
            f"prelaunch kept {prelaunch_kept} != 22. "
            "The count was not edited to match; check which rows flipped."
        )
    official_rows = [item for item in context if item["partition_source"] == "official"]
    if len(official_rows) != 24:
        raise SystemExit(f"official partition in context is {len(official_rows)} != 24")
    if any(item.get("prompt") not in (None,) for item in gallery):
        raise SystemExit("a gallery prompt was filled without verbatim post text")
    if any(not item["in_seed"] for item in gallery):
        raise SystemExit("a gallery row is no longer in the seed")

    meta = base["meta"]
    meta["batch"] = "ninth_confirmed"
    meta["batch_note"] = (
        "已併入首批、第三批、第四批、第五批、第六批、第七批、第八批與第九批已確認案例，不是最終全集。"
        "之後還會補上尚未確認的案例。先前已收錄條目的 id 與內文保留，沒有刪除。"
    )
    meta["generated_at_hkt"] = BATCH9_SNAPSHOT
    meta["window"] = BATCH9_WINDOW
    meta["snapshot_label"] = "2026-12-18 18:29:58 香港時間"
    meta["prior_snapshot_label"] = eighth_label
    meta["snapshot_sha256"] = {"posts": BATCH9_POSTS_SHA256, "excluded": BATCH9_EXCLUDED_SHA256}
    meta["source_counts"]["kept"] = len(gallery) + len(context)
    meta["source_counts"]["gallery_partition"] = 7888
    meta["source_counts"]["context_partition"] = 3302
    meta["source_counts"]["official_partition"] = 24
    meta["source_counts"]["excluded"] = len(excluded)
    meta["seed_post_count"] = len(records)
    meta["gallery_count"] = len(gallery)
    meta["gallery_in_seed_count"] = sum(1 for item in gallery if item["in_seed"])
    meta["gallery_resolved_original_count"] = sum(1 for item in gallery if not item["in_seed"])
    meta["context_count"] = len(context)
    meta["excluded_count"] = len(excluded)
    meta["prompt_file_count"] = sum(1 for item in gallery if item["prompt"] is not None)
    meta["prompt_partial_count"] = sum(
        1 for item in gallery if item["prompt"] is not None and item["prompt_partial"]
    )
    meta["prelaunch_claim_count"] = prelaunch_kept
    meta["excluded_prelaunch_claim_count"] = sum(1 for item in excluded if item["prelaunch_claim"])
    for key in meta["category_counts"]:
        meta["category_counts"][key] = category_counts[key]
    for key in meta["section_counts"]:
        meta["section_counts"][key] = section_counts[key]
    new_rows = gallery[len(baseline["gallery"]) :] + context[len(baseline["context"]) :] + excluded[len(baseline["excluded"]) :]
    meta["preserve_strings"] = list(meta["preserve_strings"]) + preserve_strings(new_rows)
    meta["merge_counts"] = {
        "added": {
            "gallery": added["gallery"],
            "context": added["context"],
            "official": added["official"],
            "excluded": added["excluded"],
        },
        "rescued_from_excluded": {},
    }
    meta["classification"] = (
        "gallery：先對照（點名其他模型且有 vs／對比／same prompt／並排等），"
        "再遊戲，再代碼場景，其餘為影片、地圖與聲音。"
        "posts.json 的 official 全部進 context.official。"
        "context：先基準整理，再實測與基準，再額度速度價格，再對照，其餘歸官方發布脈絡。"
        "excluded.json 只進 excluded。"
        "第六批、第七批、第八批、第九批沿用同一分區。先前 id 保留；本批只追加新 id，沒有從排除收回，也沒有改分區。"
    )
    base["gallery"] = gallery
    base["context"] = context
    base["excluded"] = excluded
    print(
        f"merge preserved_ids={len(old_ids)} "
        f"added={dict(added)} rescued_from_excluded={{}}"
    )
    print("categories", dict(meta["category_counts"]))
    print("sections", dict(meta["section_counts"]))
    return base


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("posts")
    parser.add_argument("excluded")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "videos.json")
    parser.add_argument(
        "--base",
        type=Path,
        help="existing videos.json; keep its rows and ids, then add this snapshot",
    )
    parser.add_argument(
        "--ninth",
        action="store_true",
        help="posts is the ninth-batch added-vs-batch8 delta; excluded is only the new excluded rows",
    )
    args = parser.parse_args()
    if args.ninth:
        if not args.base:
            raise SystemExit("--ninth requires --base")
        data = merge_ninth(args.base, Path(args.posts), Path(args.excluded))
    elif args.base:
        posts_sha = sha256_file(Path(args.posts))
        if posts_sha == BATCH8_POSTS_SHA256:
            data = merge_eighth(args.base, Path(args.posts), Path(args.excluded))
        elif posts_sha == BATCH7_POSTS_SHA256:
            data = merge_seventh(args.base, Path(args.posts), Path(args.excluded))
        elif posts_sha == BATCH6_POSTS_SHA256:
            data = merge_sixth(args.base, Path(args.posts), Path(args.excluded))
        elif posts_sha == BATCH5_POSTS_SHA256:
            data = merge_fifth(args.base, Path(args.posts), Path(args.excluded))
        elif posts_sha == BATCH4_POSTS_SHA256:
            data = merge_fourth(args.base, Path(args.posts), Path(args.excluded))
        else:
            data = merge_snapshot(args.base, Path(args.posts), Path(args.excluded))
    else:
        data = build(Path(args.posts), Path(args.excluded))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(dump_catalog(data), encoding="utf-8")
    meta = data["meta"]
    print(
        f"wrote {args.out} gallery={meta['gallery_count']} "
        f"context={meta['context_count']} excluded={meta['excluded_count']}"
    )
    print("categories", meta["category_counts"])
    print("sections", meta["section_counts"])
    print("preserve", len(meta["preserve_strings"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
