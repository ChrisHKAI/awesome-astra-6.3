#!/usr/bin/env python3
"""Build data/videos.json from the confirmed posts and excluded snapshots.

The snapshots are the only text source. Prompts are left null: the files
mark 公開 / 部分公開 / 未公開, but they do not include wording that can be
checked against the post. Opus 5.6 is copied through unchanged.
"""

from __future__ import annotations

import argparse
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


def metrics_of(post: dict) -> dict:
    raw = post.get("metrics") or {}
    return {
        "views": raw.get("views"),
        "likes": raw.get("likes"),
        "bookmarks": raw.get("bookmarks"),
        "retweets": raw.get("retweets"),
        "quotes": raw.get("quotes"),
        "replies": raw.get("replies"),
        "snapshot": f"2026-12-12 14:24:37 {TZ_SUFFIX}",
    }


def base_record(post: dict, used_slugs: set[str]) -> dict:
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
        "metrics": metrics_of(post),
        "prelaunch_claim": bool(post.get("prelaunch_claim")),
        "public_prompt_flag": post.get("public_prompt") or "未公開",
        "post_kind": post.get("post_kind"),
        "source": post.get("source"),
        "has_visuals": bool(post.get("has_visuals")),
        "partition_source": post.get("partition"),
    }


def to_gallery(post: dict, used_slugs: set[str]) -> dict:
    summary = post["summary_zh"]
    category = gallery_category(summary)
    record = base_record(post, used_slugs)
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


def to_context(post: dict, used_slugs: set[str], section: str) -> dict:
    record = base_record(post, used_slugs)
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


def to_excluded(post: dict, used_slugs: set[str]) -> dict:
    record = base_record(post, used_slugs)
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("posts")
    parser.add_argument("excluded")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "videos.json")
    args = parser.parse_args()
    data = build(Path(args.posts), Path(args.excluded))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
