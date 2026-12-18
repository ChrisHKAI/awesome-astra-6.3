# 如何補充

這份清單收的是公開帖裡、和 **GPT-6.3 Astra**（也寫作 Astra 6.3）有關的材料。頁面仍在**整理中**：現在收錄首批、第三批、第四批、第五批、第六批、第七批、第八批與第九批已確認案例，不是最終全集。之後還會補上尚未確認的案例。

畫面畫廊只收作者自己說用 GPT-6.3 Astra 做出來、而且看得到畫面的帖。模型已由 OpenAI 在 2026-12-12 03:11:38（香港時間）宣布，官宣主帖是 [@OpenAI](https://x.com/OpenAI/status/2131466959531442389)。本庫沒有重跑任何一條。

## 可以進畫面畫廊的

- 原帖看得到畫面：影片、動圖，或作品本身的圖片，而且是作者自己用 GPT-6.3 Astra 做出來的。
- 作者自己的作品。轉貼別人的影片時，請改記原作者，不要把它算成新的一條。
- 和別的模型的對照可以收，但畫面必須是作者自己跑出來的。`comparison_with` 只寫作者點名的對象。作者若寫 Opus 5.6，就保留 5.6，不要改成 Opus 5.5。標籤來自作者，不是本庫復現。
- 提示詞必須是帖文裡能逐字核對的公開文字。只寫了場景、或說「用了同一個 prompt」卻沒貼原文，`prompt` 維持 `null`，不要補寫，也不要依摘要改寫。
- 只看到一半、或其餘要求在影片或下一則裡，`prompt_partial` 設為 `true`，並在註記寫明缺了什麼。

## 不要進畫面畫廊的

- 官方宣傳片。官宣主帖放在「官方發布」。
- 只是轉用官方宣傳片、合集、剪輯或轉述別人作品的帖。放到 `excluded`，並寫 `exclude_reason`。
- 基準整理，以及把官方評測表重講一遍的帖。放到「實測與基準轉述」或「基準整理」。
- 純價格、額度、速度。放到「額度、速度與價格」。
- 官宣之前就發出的實測或對照，保留 `prelaunch_claim: true`，不要抹掉這個標記。

## 分區

`data/videos.json` 頂層是 `meta`、`gallery`、`context`、`excluded`。

- `gallery` 的 `category`：`code`（代碼場景）、`game`（遊戲與互動）、`av`（影片、地圖與聲音）、`comparison`（對照）。
- `context` 的 `section`：`official`、`pricing`、`benchmarks`、`benchmark-roundup`、`comparison`。
- `excluded` 不進畫廊，也不算脈絡。

## 送出前

1. 在 `data/videos.json` 加上條目。`attribution` 用 `creator_reported`，`independently_reproduced` 維持 `false`。
2. 時間寫 Asia/Hong_Kong（UTC+8）。互動數字註明是哪一次快照。未知的數字留 null，不要補 0，除非原帖就是 0。
3. 有逐字提示詞才新增 `prompts/<slug>.md`。Prompt 區塊用 `text` 圍欄，內容與 JSON 的 `prompt` 逐字相同。
4. 預覽只用可追溯的公開縮圖（`https://pbs.twimg.com/`）。不要把完整影片檔放進倉庫。沒有逐張看過預覽幀時，`preview_frame_reviewed` 維持 `false`。
5. 跑 `python3 scripts/render_readme.py`，再跑 `python3 scripts/validate.py`。它會核對 id、網址、去重、條數、提示詞檔，以及 README 上的數字。要重查連結再加 `--links`。

x.com 連結必須是 `https://x.com/{handle}/status/{id}`，handle 和 id 與條目一致，而且整庫不重複。

創作者要求修改或撤下自己的作品時，請開 issue。本庫會改連結或移除條目，不會主張那些作品的著作權。
