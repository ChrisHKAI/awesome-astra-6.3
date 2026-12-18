#!/usr/bin/env python3
"""Render README.md from data/videos.json.

Edit the JSON, then run this, then scripts/validate.py.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "videos.json"
README = ROOT / "README.md"
LINKS = ROOT / "data" / "link-check.json"

CATEGORY_ANCHOR = {
    "code": "cat-code",
    "game": "cat-game",
    "av": "cat-av",
    "comparison": "cat-comparison",
}
CATEGORY_ORDER = ("code", "game", "av", "comparison")
SECTION_ORDER = (
    "official",
    "pricing",
    "benchmarks",
    "benchmark-roundup",
    "comparison",
)
OFFICIAL_ID = "2131466959531442389"


def esc(value: str) -> str:
    return html.escape(value, quote=True)


def prompt_cell(item: dict) -> str:
    if item.get("prompt_file"):
        label = "提示詞"
        link = f'<a href="{esc(item["prompt_file"])}">{label}</a>'
        if item.get("prompt_partial"):
            return link + "（部分）"
        return link
    flag = item.get("public_prompt_flag")
    if flag == "公開":
        return "提示詞未收錄（帖文標為公開）"
    if flag == "部分公開":
        return "提示詞未收錄（帖文標為部分公開）"
    if flag == "未取得":
        return "提示詞未取得"
    return "提示詞未公開"


def tech_line(item: dict) -> str:
    parts = list(item.get("tech") or [])
    parts.append("作者自述")
    if item.get("comparison_with"):
        parts.append("對照 " + "／".join(item["comparison_with"]))
    return " · ".join(parts)


def card(item: dict) -> str:
    post = esc(item["post_url"])
    title = esc(item["title"])
    author = esc(item["author"])
    author_url = esc(item["author_url"])
    image = ""
    if item.get("preview_url"):
        preview = esc(item["preview_url"])
        image = f'<a href="{post}"><img src="{preview}" alt="{title}" width="100%"></a><br>'
    subs = [f"<sub>{esc(tech_line(item))}</sub>"]
    subs.extend(f"<sub>{esc(line)}</sub>" for line in item.get("caveats") or [])
    sub_html = "<br>".join(subs)
    return (
        f'<td width="33%" valign="top">'
        f"{image}"
        f'<a href="{post}"><b>{title}</b></a><br>'
        f'<a href="{author_url}">@{author}</a> · {prompt_cell(item)}<br>'
        f"{sub_html}</td>"
    )


def gallery_table(items: list[dict]) -> str:
    if not items:
        return "_這一版這個分類是空的。_"
    rows = []
    for index in range(0, len(items), 3):
        cells = "".join(card(item) for item in items[index : index + 3])
        rows.append(f"<tr>{cells}</tr>")
    return "<table>\n" + "\n".join(rows) + "\n</table>"


def clock(created_at: str) -> str:
    return created_at.replace(" Asia/Hong_Kong(UTC+8)", "")


def order_official(items: list[dict]) -> list[dict]:
    announce = [item for item in items if item["id"] == OFFICIAL_ID]
    from_official = [
        item
        for item in items
        if item.get("partition_source") == "official" and item["id"] != OFFICIAL_ID
    ]
    rest = [item for item in items if item.get("partition_source") != "official"]
    return announce + from_official + rest


def section_table(items: list[dict], section: str) -> str:
    rows = order_official(items) if section == "official" else items
    lines = [
        "| 時間 | 作者 | 原帖 | 說明 |",
        "| --- | --- | --- | --- |",
    ]
    for item in rows:
        summary = item["summary"].replace("|", "／").replace("\n", " ")
        if item.get("prelaunch_claim") and not summary.startswith("官宣前宣稱"):
            summary = "官宣前宣稱（prelaunch）。" + summary
        lines.append(
            "| {time} | [@{author}]({author_url}) | [帖]({post_url}) | {summary} |".format(
                time=clock(item["created_at"]),
                author=item["author"],
                author_url=item["author_url"],
                post_url=item["post_url"],
                summary=summary,
            )
        )
    return "\n".join(lines)


def excluded_block(excluded: list[dict]) -> str:
    lines = [
        "下面這些帖有原帖連結，但**不計入畫面畫廊，也不算脈絡**。",
        "原因沿用這一批快照裡的排除說明。",
        "",
        "| 時間 | 作者 | 原帖 | 原因 |",
        "| --- | --- | --- | --- |",
    ]
    for item in excluded:
        reason = (item.get("exclude_reason") or item["summary"]).replace("|", "／").replace("\n", " ")
        lines.append(
            "| {time} | [@{author}]({author_url}) | [帖]({post_url}) | {reason} |".format(
                time=clock(item["created_at"]),
                author=item["author"],
                author_url=item["author_url"],
                post_url=item["post_url"],
                reason=reason,
            )
        )
    return "\n".join(lines)


def link_line() -> str:
    if not LINKS.exists():
        return "連結檢查：尚未寫入 `data/link-check.json`。"
    data = json.loads(LINKS.read_text(encoding="utf-8"))
    summary = data["summary"]
    return (
        "連結檢查："
        f"ok={summary.get('ok', 0)} "
        f"blocked={summary.get('blocked', 0)} "
        f"dead={summary.get('dead', 0)} "
        f"error={summary.get('error', 0)}"
        f"（{data['checked_at']}）。"
        "新增網址已補查，先前查過的網址沿用原結果。"
        "標成 dead 的原帖仍留在清單裡"
    )


def render(data: dict) -> str:
    meta = data["meta"]
    gallery = data["gallery"]
    context = data["context"]
    labels = meta["category_labels"]
    counts = meta["category_counts"]
    sections = meta["section_labels"]
    section_counts = meta["section_counts"]
    by_cat = {key: [item for item in gallery if item["category"] == key] for key in CATEGORY_ORDER}
    by_section = {
        key: [item for item in context if item["section"] == key] for key in SECTION_ORDER
    }
    sentinel = (
        f"batch={meta['batch']} gallery={meta['gallery_count']} "
        f"context={meta['context_count']} excluded={meta['excluded_count']} "
        f"prompts={meta['prompt_file_count']} prompts_partial={meta['prompt_partial_count']} "
        f"seed={meta['seed_post_count']}"
    )
    toc = "\n".join(
        f"- [{labels[key]}](#{CATEGORY_ANCHOR[key]})（{counts[key]}）" for key in CATEGORY_ORDER
    )
    galleries = []
    for key in CATEGORY_ORDER:
        galleries.append(
            f'<a id="{CATEGORY_ANCHOR[key]}"></a>\n'
            f"## {labels[key]}（{counts[key]}）\n\n"
            f"{gallery_table(by_cat[key])}"
        )
    details = []
    for key in SECTION_ORDER:
        details.append(
            "<details>\n"
            f"<summary>{sections[key]}（{section_counts[key]}，不計入畫廊）</summary>\n\n"
            f"{section_table(by_section[key], key)}\n\n"
            "</details>"
        )
    official_url = meta["official_announce_url"]
    prior_snapshot = meta.get("prior_snapshot_label")
    prior_sentence = ""
    if meta.get("batch") == "ninth_confirmed":
        earliest = meta.get("earliest_snapshot_label")
        third = meta.get("third_snapshot_label")
        fourth = meta.get("fourth_snapshot_label")
        prior_sentence = (
            "首批、第三批、第四批、第五批、第六批、第七批與第八批已在清單裡的條目，id 與內文保留，沒有刪除。"
            f"首批互動數字仍是 {earliest} 的快照，"
            f"第三批新增條目仍是 {third} 的快照，"
            f"第四批新增條目仍是 {fourth} 的快照，"
            "第五批新增條目仍是 2026-12-14 18:45 香港時間 的快照，"
            "第六批新增條目仍是 2026-12-15 18:42 香港時間 的快照，"
            "第七批新增條目仍是 2026-12-16 18:46 香港時間 的快照，"
            f"第八批新增條目仍是上一快照（{prior_snapshot}）。"
        )
    elif meta.get("batch") == "eighth_confirmed":
        earliest = meta.get("earliest_snapshot_label")
        third = meta.get("third_snapshot_label")
        fourth = meta.get("fourth_snapshot_label")
        prior_sentence = (
            "首批、第三批、第四批、第五批、第六批與第七批已在清單裡的條目，id 與內文保留，沒有刪除。"
            f"首批互動數字仍是 {earliest} 的快照，"
            f"第三批新增條目仍是 {third} 的快照，"
            f"第四批新增條目仍是 {fourth} 的快照，"
            "第五批新增條目仍是 2026-12-14 18:45 香港時間 的快照，"
            "第六批新增條目仍是 2026-12-15 18:42 香港時間 的快照，"
            f"第七批新增條目仍是上一快照（{prior_snapshot}）。"
        )
    elif meta.get("batch") == "seventh_confirmed":
        earliest = meta.get("earliest_snapshot_label")
        third = meta.get("third_snapshot_label")
        fourth = meta.get("fourth_snapshot_label")
        prior_sentence = (
            "首批、第三批、第四批、第五批與第六批已在清單裡的條目，id 與內文保留，沒有刪除。"
            f"首批互動數字仍是 {earliest} 的快照，"
            f"第三批新增條目仍是 {third} 的快照，"
            f"第四批新增條目仍是 {fourth} 的快照，"
            "第五批新增條目仍是 2026-12-14 18:45 香港時間 的快照，"
            f"第六批新增條目仍是上一快照（{prior_snapshot}）。"
        )
    elif meta.get("batch") == "sixth_confirmed":
        earliest = meta.get("earliest_snapshot_label")
        third = meta.get("third_snapshot_label")
        fourth = meta.get("fourth_snapshot_label")
        prior_sentence = (
            "首批、第三批、第四批與第五批已在清單裡的條目，id 與內文保留，沒有刪除。"
            f"首批互動數字仍是 {earliest} 的快照，"
            f"第三批新增條目仍是 {third} 的快照，"
            f"第四批新增條目仍是 {fourth} 的快照，"
            f"第五批新增條目仍是上一快照（{prior_snapshot}）。"
        )
    elif meta.get("batch") == "fifth_confirmed":
        earliest = meta.get("earliest_snapshot_label")
        third = meta.get("third_snapshot_label")
        prior_sentence = (
            "首批、第三批與第四批已在清單裡的條目，id 與內文保留，沒有刪除。"
            f"首批互動數字仍是 {earliest} 的快照，"
            f"第三批新增條目仍是 {third} 的快照，"
            f"第四批新增條目仍是上一快照（{prior_snapshot}）。"
        )
    elif meta.get("batch") == "fourth_confirmed":
        earliest = meta.get("earliest_snapshot_label")
        prior_sentence = (
            "首批與第三批已在清單裡的條目，id 與內文保留，沒有刪除。"
            f"首批互動數字仍是 {earliest} 的快照，"
            f"第三批新增條目仍是上一快照（{prior_snapshot}）。"
        )
    elif prior_snapshot:
        prior_sentence = (
            f"首批原本已在畫廊或脈絡的條目，id 與內文保留，互動數字仍是上一快照（{prior_snapshot}），"
            "而且與第三批裡同一條的數字一致。"
        )
    body = f"""# Awesome GPT-6.3 Astra

**整理中。** 這份清單保留首批、第三批、第四批、第五批、第六批、第七批與第八批已確認案例，並補上第九批已確認案例，不是最終全集。之後還會補上尚未確認的案例。

**English.** {meta['gallery_count']} gallery entries, {meta['prompt_file_count']} public prompts, {meta['seed_post_count']} seed posts. This page is still being compiled and is not a final collection. It keeps the first, third, fourth, fifth, sixth, seventh, and eighth confirmed batches and adds the ninth confirmed batch. GPT-6.3 Astra (also called Astra 6.3) was announced on 2026-12-12 03:11:38 HKT (UTC+8) by [@OpenAI]({official_url}). Gallery entries are visual demos whose authors say they made them with GPT-6.3 Astra. The launch post stays under Official, not in the gallery. Nothing here was independently reproduced. A prompt file exists only when the author published wording that can be checked against the post; this batch does not include that wording, so every prompt is null. Comparison labels keep the version the author wrote, including Opus 5.6.

<!-- {sentinel} -->

這份清單收集 **GPT-6.3 Astra**（Astra 6.3）官宣前後的公開帖。畫面畫廊只放**作者自己說用 GPT-6.3 Astra 做出來的畫面**。官方宣傳片、基準整理、轉述和純額度帖，都不算進畫廊。

OpenAI 已在 2026-12-12 03:11:38（香港時間，Asia/Hong_Kong，UTC+8）宣布這個模型。官宣主帖是 [@OpenAI]({official_url})。本庫沒有重跑任何一條。預覽圖是原帖頁的公開縮圖，完整影片不下載、不轉存。縮圖失效時，以原帖為準。這一版**沒有逐張審過預覽幀**，`preview_frame_reviewed` 都是 false。

作者若把提示詞原文貼了出來，且能逐字核對，才會收進 [`prompts/`](prompts/)。第九批快照只標了公開、部分公開、未公開或未取得，沒有附上可逐字核對的原文，所以 prompt 維持 null。畫廊上寫「提示詞未公開」、「提示詞未取得」或「提示詞未收錄」。

- 狀態：整理中。含首批、第三批、第四批、第五批、第六批、第七批、第八批與第九批已確認案例，不是最終全集
- 種子帖：{meta['seed_post_count']}（快照 {meta['snapshot_label']}；視窗 {meta['window']}）
- 畫廊：{meta['gallery_count']}（種子內原帖：{meta['gallery_in_seed_count']}；轉載還原：{meta['gallery_resolved_original_count']}）
- 公開提示詞：{meta['prompt_file_count']}（部分提示詞：{meta['prompt_partial_count']}；其餘畫廊條目的 prompt 為 null）
- 脈絡：{meta['context_count']}（其中官方分區 {meta['source_counts']['official_partition']} 則，其餘來自 context 分區 {meta['source_counts']['context_partition']} 則）。已排除：{meta['excluded_count']}
- 官宣前宣稱：畫廊與脈絡共 {meta['prelaunch_claim_count']} 則，標記維持 prelaunch
- 資料快照：{meta['snapshot_label']}（UTC+8）。{prior_sentence}互動數字不是即時
- {link_line()}

官方帖的摘要寫：Plus／Pro／Business 用量相對 GPT-6.2 提升到 3 倍，API 名稱 `gpt-6.3-astra`，標準定價與 GPT-6.2 Astra 相同。這些是原帖摘要裡的說法，不是本庫復測。作者寫 Opus 5.6 的對照，保留 5.6，不改成 5.5。

## 目錄

{toc}
- [提示詞怎麼用](#how-to-use)
- [脈絡，不計入畫廊](#context)
- [已排除](#excluded)
- [授權與出處](#credits)

{chr(10).join(galleries)}

<a id="how-to-use"></a>
## 提示詞怎麼用

可逐字核對的公開原文：{meta['prompt_file_count']} 份。

這一版沒有 `prompts/` 檔。快照裡標成公開或部分公開的帖，原文仍待核對後再補，不要把標題、縮圖或本庫的說明當成提示詞。

1. 之後若某條有提示詞檔，複製其中的 **Prompt** 區塊。沒有檔的條目就是還沒有收錄全文。
2. 貼到你自己的 ChatGPT、Codex 或程式代理。作者的額度、檔位和 Persistent 模式不一定和你相同。
3. 原作若是 HTML、Three.js 或瀏覽器遊戲，請它交付你能打開的檔，再用瀏覽器看。
4. 做出類似的畫面，不能證明路線、檔位或價格和原帖一樣。本庫沒有重跑。
5. 對照帖上的模型名稱以作者原文為準。寫了 Opus 5.6 就不要改成 Opus 5.5。

<a id="context"></a>
## 脈絡，不計入畫廊

下面 {meta['context_count']} 則有原帖連結，但**不計入畫面畫廊**。官方分區的 {meta['source_counts']['official_partition']} 則都在「官方發布與發布脈絡」，其中包括官宣主帖。這一節其餘帖是對不上額度、基準或對照的發布說明。context 分區再拆成額度、實測與基準、基準整理，以及不進畫廊的對照。

{chr(10).join(details)}

<a id="excluded"></a>
## 已排除

<details>
<summary>已排除（{meta['excluded_count']}，不計入畫廊或脈絡）</summary>

{excluded_block(data["excluded"])}

</details>

<a id="credits"></a>
## 授權與出處

畫面、提示詞和帖文歸原作者。MIT 只涵蓋這份清單自己的整理、結構和 [`scripts/validate.py`](scripts/validate.py)。完整說明在 [LICENSE](LICENSE)。

分區方式（畫廊、原帖連結、提示詞檔、使用步驟、脈絡與排除）沿用同作者的 [awesome-fable-5.2-videos](https://github.com/ChrisHKAI/awesome-fable-5.2-videos) 與 [awesome-6.2-sol-videos](https://github.com/ChrisHKAI/awesome-6.2-sol-videos)。本庫沒有重製網站，也不托管別人的影片。

要改一條或撤下自己的作品，請看 [CONTRIBUTING.md](CONTRIBUTING.md) 並開 issue。

核對方式：這一版 {meta['seed_post_count']} 篇都留了原帖連結。畫廊 {meta['gallery_count']} 則、脈絡 {meta['context_count']} 則、已排除 {meta['excluded_count']} 則，與 `data/videos.json` 的條數一致。沒有下載完整影片。互動數字是 {meta['snapshot_label']} 的快照。清單仍在整理中，之後還會補上尚未確認的案例。
"""
    return body


def main() -> None:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    README.write_text(render(data), encoding="utf-8")
    print(f"wrote {README}")


if __name__ == "__main__":
    main()
