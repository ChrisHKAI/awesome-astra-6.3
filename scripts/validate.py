#!/usr/bin/env python3
"""Check data/videos.json, prompts/, README.md, and x.com links.

Default mode is offline: schema, counts, prompt files, and the shape of
every x.com status link. ``--links`` rechecks URLs, fills gallery preview
URLs from the public og:image, and rewrites data/link-check.json.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "videos.json"
README = ROOT / "README.md"
LINKS = ROOT / "data" / "link-check.json"
PROMPTS = ROOT / "prompts"

OFFICIAL_ID = "2131466959531442389"
TZ_SUFFIX = "Asia/Hong_Kong(UTC+8)"
HKT = timezone(timedelta(hours=8))
STATUS_URL = re.compile(r"^https://x\.com/([^/]+)/status/(\d+)$")
WORKERS = 12

REQUIRED_GALLERY = {
    "id",
    "slug",
    "author",
    "author_url",
    "post_url",
    "in_seed",
    "surfaced_via",
    "category",
    "seed_category",
    "title",
    "summary",
    "created_at",
    "attribution",
    "independently_reproduced",
    "comparison_with",
    "tech",
    "prompt",
    "prompt_partial",
    "prompt_note",
    "prompt_file",
    "preview_url",
    "preview_frame_reviewed",
    "media",
    "caveats",
    "text",
    "metrics",
    "prelaunch_claim",
    "public_prompt_flag",
    "partition_source",
}
CATEGORIES = {"code", "game", "av", "comparison"}
SECTIONS = {"official", "pricing", "benchmarks", "benchmark-roundup", "comparison"}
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


def fail(errors: list[str], message: str) -> None:
    errors.append(message)


def load() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def save(data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    DATA.write_text(text + "\n", encoding="utf-8")


def prompt_body(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(r"```text\n(.*)\n```", text, re.S)
    if not match:
        raise ValueError(f"{path} has no ```text fence")
    return match.group(1)


def check_record_url(errors: list[str], item: dict, where: str) -> None:
    author = item["author"]
    post_id = item["id"]
    expected = f"https://x.com/{author}/status/{post_id}"
    post_url = item.get("post_url")
    match = STATUS_URL.match(post_url or "")
    if not match:
        fail(errors, f"{where} {post_id} post_url is not a well-formed x.com status link")
        return
    if match.group(1) != author or match.group(2) != post_id:
        fail(errors, f"{where} {post_id} post_url handle or id mismatch")
    if post_url != expected:
        fail(errors, f"{where} {post_id} post_url {post_url!r} != {expected}")
    if item.get("author_url") != f"https://x.com/{author}":
        fail(errors, f"{where} {post_id} author_url mismatch")
    created = item.get("created_at") or ""
    if not created.endswith(TZ_SUFFIX):
        fail(errors, f"{where} {post_id} timestamp is not {TZ_SUFFIX}")


def check(data: dict) -> list[str]:
    errors: list[str] = []
    meta = data["meta"]
    gallery = data["gallery"]
    context = data["context"]
    excluded = data["excluded"]

    if meta.get("official_release_confirmed") is not True:
        fail(errors, "official_release_confirmed must stay true")
    if meta.get("model_status") != "officially_announced":
        fail(errors, "model_status mismatch")
    if meta.get("model_name") != "GPT-6.3 Astra":
        fail(errors, "model_name mismatch")
    if meta.get("collection_status_zh") != "整理中":
        fail(errors, "collection status must stay 整理中")
    if meta.get("official_post_id") != OFFICIAL_ID:
        fail(errors, "official post id mismatch")
    if meta.get("independently_reproduced") is not False:
        fail(errors, "meta independently_reproduced must stay false")
    if "尚未確認" not in (meta.get("batch_note") or ""):
        fail(errors, "batch note must say unconfirmed cases will be added")

    ids = [item["id"] for item in gallery + context + excluded]
    if len(ids) != len(set(ids)):
        dupes = [i for i, n in Counter(ids).items() if n > 1]
        fail(errors, f"duplicate ids: {dupes[:12]}")
    urls = [item["post_url"] for item in gallery + context + excluded]
    if len(urls) != len(set(urls)):
        fail(errors, "duplicate post urls")
    slugs = [item["slug"] for item in gallery + context + excluded]
    if len(slugs) != len(set(slugs)):
        fail(errors, "duplicate slugs")

    gallery_ids = {item["id"] for item in gallery}
    context_ids = {item["id"] for item in context}
    excluded_ids = {item["id"] for item in excluded}
    if OFFICIAL_ID not in context_ids or OFFICIAL_ID in gallery_ids or OFFICIAL_ID in excluded_ids:
        fail(errors, "official announcement post must sit only in context")
    official_row = next((item for item in context if item["id"] == OFFICIAL_ID), None)
    if official_row and official_row.get("section") != "official":
        fail(errors, "official announcement post section is not official")
    if official_row and official_row.get("author") != "OpenAI":
        fail(errors, "official announcement author is not OpenAI")

    if any(item["partition_source"] == "excluded" for item in gallery + context):
        fail(errors, "an excluded source row is in gallery or context")
    if any(item["partition_source"] != "gallery" for item in gallery):
        fail(errors, "gallery contains a row that was not in the gallery partition")
    official_source = [item for item in context if item["partition_source"] == "official"]
    if len(official_source) != meta["source_counts"]["official_partition"]:
        fail(errors, "official partition was not all placed in context")
    if any(item["section"] != "official" for item in official_source):
        fail(errors, "an official partition row is not in section official")

    # Ninth confirmed snapshot: gallery 7888, context 3302 + official 24, excluded 13759.
    if len(gallery) != meta["gallery_count"] or meta["gallery_count"] != 7888:
        fail(errors, "gallery_count mismatch")
    if len(context) != meta["context_count"] or meta["context_count"] != 3326:
        fail(errors, "context_count mismatch")
    if len(excluded) != meta["excluded_count"] or meta["excluded_count"] != 13759:
        fail(errors, "excluded_count mismatch")
    if len(ids) != meta["seed_post_count"] or meta["seed_post_count"] != 24973:
        fail(errors, "seed_post_count mismatch")
    in_seed = [item for item in gallery if item["in_seed"]]
    resolved = [item for item in gallery if not item["in_seed"]]
    if len(in_seed) != meta["gallery_in_seed_count"] or len(in_seed) != len(gallery):
        fail(errors, "gallery_in_seed_count mismatch")
    if len(resolved) != meta["gallery_resolved_original_count"] or resolved:
        fail(errors, "gallery_resolved_original_count mismatch")
    prelaunch = [item for item in gallery + context if item["prelaunch_claim"] is True]
    if len(prelaunch) != meta["prelaunch_claim_count"] or len(prelaunch) != 22:
        fail(errors, "prelaunch_claim_count mismatch")

    by_cat = Counter(item["category"] for item in gallery)
    for key, label in CATEGORY_LABELS.items():
        if by_cat[key] != meta["category_counts"][key]:
            fail(errors, f"category {key} count mismatch")
        if meta["category_labels"][key] != label:
            fail(errors, f"category label {key} mismatch")
    by_section = Counter(item["section"] for item in context)
    for key, label in SECTION_LABELS.items():
        if by_section[key] != meta["section_counts"][key]:
            fail(errors, f"section {key} count mismatch")
        if meta["section_labels"][key] != label:
            fail(errors, f"section label {key} mismatch")

    prompt_items = [item for item in gallery if item["prompt"] is not None]
    partial = [item for item in prompt_items if item["prompt_partial"]]
    if len(prompt_items) != meta["prompt_file_count"] or prompt_items:
        fail(errors, "prompt_file_count mismatch")
    if len(partial) != meta["prompt_partial_count"]:
        fail(errors, "prompt_partial_count mismatch")

    raw = json.dumps(data, ensure_ascii=False)
    if "skillry" in raw.lower() or "video.twimg.com" in raw:
        fail(errors, "json contains a remake host or a video host url")
    if re.search(r"https?://\S+\.mp4", raw, re.I):
        fail(errors, "json contains a full video file url")

    files_on_disk = sorted(p.name for p in PROMPTS.glob("*.md"))
    expected_files = sorted(
        Path(item["prompt_file"]).name for item in prompt_items if item.get("prompt_file")
    )
    if files_on_disk != expected_files:
        fail(errors, f"prompt files {files_on_disk} != records {expected_files}")

    by_id = {item["id"]: item for item in gallery + context + excluded}
    for spec in meta.get("preserve_strings") or []:
        item = by_id.get(spec["id"])
        needle = spec["needle"]
        if item is None:
            fail(errors, f"preserve id missing {spec['id']}")
            continue
        if needle == "Opus 5.6" and not re.search(r"opus\s*5\.6", item["text"], re.I):
            fail(errors, f"{spec['id']} lost Opus 5.6")
        if needle == "Sonnet 5.6" and not re.search(r"sonnet\s*5\.6", item["text"], re.I):
            fail(errors, f"{spec['id']} lost Sonnet 5.6")
        if re.search(r"opus\s*5\.6", item["text"], re.I) and re.search(
            r"opus\s*5\.5", item["text"], re.I
        ):
            # Both versions may be named in one post. That is fine.
            pass

    for item in gallery:
        missing = REQUIRED_GALLERY - item.keys()
        if missing:
            fail(errors, f"{item.get('id')} missing {sorted(missing)}")
            continue
        check_record_url(errors, item, "gallery")
        if item["category"] not in CATEGORIES:
            fail(errors, f"{item['id']} bad category")
        if item["seed_category"] not in {"畫面演示", "同 prompt 對比"}:
            fail(errors, f"{item['id']} gallery seed category")
        if item["attribution"] != "creator_reported" or item["independently_reproduced"] is not False:
            fail(errors, f"{item['id']} attribution flags are wrong")
        if item["category"] == "comparison" and not item["comparison_with"]:
            fail(errors, f"{item['id']} comparison has no comparison_with")
        if item["prompt"] is not None or item["prompt_file"] is not None or item["prompt_partial"] is not False:
            fail(errors, f"{item['id']} this batch must keep prompt empty")
        if "未公開" in (item["prompt"] or ""):
            fail(errors, f"{item['id']} prompt field contains a placeholder")
        preview = item.get("preview_url")
        if preview is not None:
            if not preview.startswith("https://pbs.twimg.com/"):
                fail(errors, f"{item['id']} preview is not a public twimg url")
            if ".mp4" in preview or "video.twimg.com" in preview:
                fail(errors, f"{item['id']} preview is a video file")
        if item["preview_frame_reviewed"] is not False:
            fail(errors, f"{item['id']} preview frame was not reviewed in this batch")
        if item["text"] != item["summary"]:
            fail(errors, f"{item['id']} text drifted from summary")
        for label in item["comparison_with"]:
            if label == "Opus 5.5" and re.search(r"opus\s*5\.6", item["text"], re.I):
                if "Opus 5.6" not in item["comparison_with"]:
                    fail(errors, f"{item['id']} rewrote Opus 5.6 as Opus 5.5")

    for item in context:
        check_record_url(errors, item, "context")
        if item.get("counts_as_video") is not False:
            fail(errors, f"context {item['id']} counts_as_video")
        if item["section"] not in SECTIONS:
            fail(errors, f"context {item['id']} bad section")
        if item["text"] != item["summary"]:
            fail(errors, f"context {item['id']} text drifted from summary")

    for item in excluded:
        check_record_url(errors, item, "excluded")
        if item.get("counts_as_video") is not False:
            fail(errors, f"excluded {item['id']} counts_as_video")
        if not item.get("exclude_reason"):
            fail(errors, f"excluded {item['id']} missing exclude_reason")

    readme = README.read_text(encoding="utf-8")
    if "skillry" in readme.lower():
        fail(errors, "README mentions the reference remake brand")
    sentinel = (
        f"batch={meta['batch']} gallery={meta['gallery_count']} "
        f"context={meta['context_count']} excluded={meta['excluded_count']} "
        f"prompts={meta['prompt_file_count']} prompts_partial={meta['prompt_partial_count']} "
        f"seed={meta['seed_post_count']}"
    )
    if sentinel not in readme:
        fail(errors, "README count sentinel missing or stale")
    for phrase in (
        "整理中",
        "尚未確認",
        "不是最終全集",
        "首批",
        "第三批",
        "第四批",
        "第五批",
        "第六批",
        "第七批",
        "第八批",
        "第九批",
        f"畫廊：{meta['gallery_count']}",
        f"脈絡：{meta['context_count']}",
        f"已排除：{meta['excluded_count']}",
        f"{meta['gallery_count']} gallery entries",
        f"{meta['seed_post_count']} seed posts",
        "Asia/Hong_Kong",
        "Opus 5.6",
        "prelaunch",
        meta["official_announce_url"],
        "提示詞未公開",
    ):
        if phrase not in readme:
            fail(errors, f"README missing phrase: {phrase}")
    for key, label in CATEGORY_LABELS.items():
        heading = f"## {label}（{meta['category_counts'][key]}）"
        if heading not in readme:
            fail(errors, f"README missing heading {heading}")
    for key, label in SECTION_LABELS.items():
        heading = f"{label}（{meta['section_counts'][key]}，不計入畫廊）"
        if heading not in readme:
            fail(errors, f"README missing section heading {heading}")
    excluded_heading = f"已排除（{meta['excluded_count']}，不計入畫廊或脈絡）"
    if excluded_heading not in readme:
        fail(errors, "README missing excluded heading")
    for item in gallery + context + excluded:
        if item["post_url"] not in readme:
            fail(errors, f"README missing {item['post_url']}")
    readme_full = re.findall(r"https://x\.com/[^/\s)\"']+/status/\d+", readme)
    if set(readme_full) != set(urls):
        missing = sorted(set(urls) - set(readme_full))[:8]
        extra = sorted(set(readme_full) - set(urls))[:8]
        fail(errors, f"README status urls drift missing={missing} extra={extra}")

    if not LINKS.exists():
        fail(errors, "data/link-check.json missing; run python3 scripts/validate.py --links")
    else:
        link_data = json.loads(LINKS.read_text(encoding="utf-8"))
        by_url = {row["url"]: row for row in link_data["results"]}
        if len(link_data["results"]) != len(by_url):
            fail(errors, "link-check.json repeats a url")
        summary = Counter(row["class"] for row in link_data["results"])
        if summary != Counter(link_data["summary"]):
            fail(errors, "link-check summary does not match rows")
        for key in ("ok", "blocked", "dead", "error"):
            if link_data["summary"].get(key, 0) != summary.get(key, 0):
                fail(errors, "link-check summary key mismatch")
        link_line = (
            "連結檢查："
            f"ok={link_data['summary'].get('ok', 0)} "
            f"blocked={link_data['summary'].get('blocked', 0)} "
            f"dead={link_data['summary'].get('dead', 0)} "
            f"error={link_data['summary'].get('error', 0)}"
        )
        if link_line not in readme:
            fail(errors, "README link-check line missing or stale")
        if link_data["summary"].get("error", 0):
            fail(errors, "link check still has error rows; rerun --links")
        for item in gallery + context + excluded:
            row = by_url.get(item["post_url"])
            if not row:
                fail(errors, f"link check missing {item['post_url']}")
            elif row["kind"] != "post":
                fail(errors, f"link check kind mismatch {item['post_url']}")
            elif not STATUS_URL.match(row["url"]):
                fail(errors, f"link check stored a bad status url: {row['url']}")
        for item in gallery:
            preview = item.get("preview_url")
            if not preview:
                continue
            row = by_url.get(preview)
            if not row:
                fail(errors, f"link check missing {preview}")
            elif row["class"] not in {"ok", "blocked"}:
                fail(errors, f"gallery preview {row['class']}: {preview}")
    return errors


def classify_http(status: int, body: str, url: str) -> str:
    if status in {404, 410}:
        return "dead"
    if status in {401, 403, 429}:
        return "blocked"
    if status == 200:
        if "x.com/" in url or "twitter.com/" in url:
            status_id = url.rstrip("/").split("/")[-1]
            if status_id.isdigit() and status_id not in body and url not in body:
                return "blocked"
        return "ok"
    if status >= 500 or status == 0:
        return "error"
    return "blocked"


def fetch(url: str, method: str = "GET", limit: int = 48_000) -> tuple[int, str]:
    req = Request(
        url,
        method=method,
        headers={"User-Agent": "awesome-astra-6.3-validator"},
    )
    try:
        with urlopen(req, timeout=20) as response:
            raw = response.read(limit) if method == "GET" else b""
            return response.status, raw.decode("utf-8", "replace")
    except HTTPError as exc:
        body = ""
        if exc.fp and method == "GET":
            try:
                body = exc.read(20_000).decode("utf-8", "replace")
            except (TimeoutError, OSError):
                body = ""
        return exc.code, body
    except (URLError, TimeoutError, OSError) as exc:
        return 0, str(exc)


def fetch_retry(url: str, method: str = "GET") -> tuple[int, str]:
    status, body = 0, ""
    for attempt in range(4):
        status, body = fetch(url, method)
        if status not in {0, 429} and status < 500:
            return status, body
        time.sleep(0.8 * (attempt + 1))
    return status, body


def preview_from_html(body: str) -> str | None:
    match = re.search(r'property="og:image" content="([^"]+)"', body)
    if not match:
        return None
    url = unescape(match.group(1))
    if "profile_images" in url or not url.startswith("https://pbs.twimg.com/"):
        return None
    if "video.twimg.com" in url or ".mp4" in url.lower():
        return None
    base = url.split("?")[0]
    if base.endswith(".jpg"):
        base = base[: -len(".jpg")]
    return base + "?format=jpg&name=large"


def check_post(item: dict, want_preview: bool) -> tuple[dict, str | None, dict | None]:
    status, body = fetch_retry(item["post_url"], "GET")
    row = {
        "url": item["post_url"],
        "kind": "post",
        "http_status": status,
        "class": classify_http(status, body, item["post_url"]),
    }
    preview_url = None
    preview_row = None
    if want_preview and row["class"] != "dead":
        candidate = preview_from_html(body)
        if candidate:
            pstatus, pbody = fetch_retry(candidate, "HEAD")
            if pstatus in {0, 404, 405, 501}:
                pstatus, pbody = fetch_retry(candidate, "GET")
            pclass = classify_http(pstatus, pbody, candidate)
            preview_row = {
                "url": candidate,
                "kind": "preview",
                "http_status": pstatus,
                "class": pclass,
            }
            if pclass in {"ok", "blocked"}:
                preview_url = candidate
    return row, preview_url, preview_row


def refresh_links(data: dict) -> None:
    jobs = []
    for item in data["gallery"]:
        jobs.append((item, True))
    for item in data["context"] + data["excluded"]:
        jobs.append((item, False))

    results: list[dict | None] = [None] * len(jobs)
    previews: dict[str, str | None] = {}

    def run(index: int, item: dict, want_preview: bool) -> tuple[int, dict, str | None, dict | None]:
        row, preview_url, preview_row = check_post(item, want_preview)
        return index, row, preview_url, preview_row

    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [
            pool.submit(run, index, item, want_preview)
            for index, (item, want_preview) in enumerate(jobs)
        ]
        for future in as_completed(futures):
            index, row, preview_url, preview_row = future.result()
            bucket = [row]
            if preview_row:
                bucket.append(preview_row)
            results[index] = bucket  # type: ignore[call-overload]
            if jobs[index][1]:
                previews[jobs[index][0]["id"]] = preview_url
            done += 1
            if done % 100 == 0 or done == len(jobs):
                print(f"progress {done}/{len(jobs)}", flush=True)

    flat: list[dict] = []
    seen_urls: set[str] = set()
    for bucket in results:
        if not bucket:
            raise SystemExit("link check lost a result")
        for row in bucket:  # type: ignore[union-attr]
            if row["url"] in seen_urls:
                continue
            seen_urls.add(row["url"])
            flat.append(row)

    for item in data["gallery"]:
        item["preview_url"] = previews.get(item["id"])
        item["preview_frame_reviewed"] = False
    save(data)

    summary = dict(Counter(row["class"] for row in flat))
    for key in ("ok", "blocked", "dead", "error"):
        summary.setdefault(key, 0)
    payload = {
        "checked_at": datetime.now(HKT).strftime("%Y-%m-%d %H:%M:%S Asia/Hong_Kong(UTC+8)"),
        "method": (
            "GET x.com status pages (HTML must contain the status id, else blocked); "
            "gallery previews are the post's public og:image on pbs.twimg.com, "
            "requested as JPEG, HEAD then GET when HEAD is 404, 405, 501, or the connection fails; "
            "a dead preview is recorded and not stored on the gallery row; "
            "full video files are not requested"
        ),
        "summary": summary,
        "results": flat,
    }
    LINKS.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", LINKS, summary)
    counts = Counter(row["class"] for row in flat if row["kind"] == "post")
    print("posts", dict(counts))
    preview_counts = Counter(row["class"] for row in flat if row["kind"] == "preview")
    print("previews", dict(preview_counts))


def refresh_missing_links(data: dict) -> None:
    """Check status URLs and stored preview URLs missing from data/link-check.json.

    Previously checked rows stay as they are. A gallery preview that is already
    null stays null: this pass does not read og:image to fill one in.
    A dead status is recorded and the catalog row is kept. A dead preview is
    recorded and cleared off the gallery row. An error is left in place so the
    check can be rerun.
    """
    if not LINKS.exists():
        raise SystemExit("data/link-check.json missing; run python3 scripts/validate.py --links")
    link_data = json.loads(LINKS.read_text(encoding="utf-8"))
    by_url = {row["url"]: row for row in link_data["results"]}

    post_jobs = [
        item
        for item in data["gallery"] + data["context"] + data["excluded"]
        if item["post_url"] not in by_url
    ]
    preview_urls: list[str] = []
    seen_preview: set[str] = set()
    for item in data["gallery"]:
        preview = item.get("preview_url")
        if preview and preview not in by_url and preview not in seen_preview:
            seen_preview.add(preview)
            preview_urls.append(preview)
    print(f"new posts {len(post_jobs)} new previews {len(preview_urls)}", flush=True)

    fresh: list[dict] = []

    def run_post(item: dict) -> dict:
        row, _preview_url, _preview_row = check_post(item, False)
        return row

    def run_preview(url: str) -> dict:
        pstatus, pbody = fetch_retry(url, "HEAD")
        if pstatus in {0, 404, 405, 501}:
            pstatus, pbody = fetch_retry(url, "GET")
        return {
            "url": url,
            "kind": "preview",
            "http_status": pstatus,
            "class": classify_http(pstatus, pbody, url),
        }

    done = 0
    total = len(post_jobs) + len(preview_urls)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [pool.submit(run_post, item) for item in post_jobs]
        futures += [pool.submit(run_preview, url) for url in preview_urls]
        for future in as_completed(futures):
            fresh.append(future.result())
            done += 1
            if done % 50 == 0 or done == total:
                print(f"progress {done}/{total}", flush=True)

    preview_class = {row["url"]: row for row in fresh if row["kind"] == "preview"}
    cleared: list[tuple[str, str, int]] = []
    for item in data["gallery"]:
        preview = item.get("preview_url")
        row = preview_class.get(preview) if preview else None
        if not row or row["class"] != "dead":
            continue
        item["preview_url"] = None
        item["preview_frame_reviewed"] = False
        cleared.append((item["id"], row["class"], row["http_status"]))
    if cleared:
        print(f"cleared dead previews {len(cleared)}", flush=True)
        for item_id, klass, status in cleared[:30]:
            print(f"  cleared {item_id} {klass} {status}", flush=True)
        save(data)

    seen_urls = set(by_url)
    for row in fresh:
        if row["url"] in seen_urls:
            continue
        seen_urls.add(row["url"])
        link_data["results"].append(row)
    summary = dict(Counter(row["class"] for row in link_data["results"]))
    for key in ("ok", "blocked", "dead", "error"):
        summary.setdefault(key, 0)
    link_data["checked_at"] = datetime.now(HKT).strftime("%Y-%m-%d %H:%M:%S Asia/Hong_Kong(UTC+8)")
    previous = link_data.get("method") or ""
    link_data["method"] = (
        previous
        + " Newly added status URLs were checked the same way (GET the status page)."
        + " Gallery preview URLs already stored on new rows were requested directly"
        + " (HEAD, then GET when HEAD is 404, 405, 501, or the connection fails)."
        + " Null preview URLs were left null. Previously checked URLs were kept."
        + " Dead statuses stay in the catalog. A dead preview is recorded and removed from the gallery row."
    )
    link_data["summary"] = summary
    LINKS.write_text(json.dumps(link_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", LINKS, summary)
    print("new posts", dict(Counter(row["class"] for row in fresh if row["kind"] == "post")))
    print("new previews", dict(Counter(row["class"] for row in fresh if row["kind"] == "preview")))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--links",
        action="store_true",
        help="recheck URLs, fill preview URLs, and rewrite data/link-check.json",
    )
    parser.add_argument(
        "--links-missing",
        action="store_true",
        help="check only status URLs missing from data/link-check.json and keep prior rows",
    )
    args = parser.parse_args()
    data = load()
    if args.links:
        refresh_links(data)
        data = load()
    elif args.links_missing:
        refresh_missing_links(data)
        data = load()
    errors = check(data)
    if errors:
        print(f"{len(errors)} error(s):", file=sys.stderr)
        for error in errors[:80]:
            print(f"- {error}", file=sys.stderr)
        if len(errors) > 80:
            print(f"- ... {len(errors) - 80} more", file=sys.stderr)
        return 1
    meta = data["meta"]
    print(
        f"ok gallery={meta['gallery_count']} context={meta['context_count']} "
        f"excluded={meta['excluded_count']} prompts={meta['prompt_file_count']} "
        f"seed={meta['seed_post_count']}"
    )
    print("x.com status links: well-formed and unique")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
