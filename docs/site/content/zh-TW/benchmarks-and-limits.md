# 效能數據與坦白的限制

狀態：尚未發行。本頁說明量測了什麼、能說明與不能說明什麼，以及從未執行過什麼。這裡的量測只代表某個測試樣本在某一台機器上的結果，不代表你的專案，也不代表代理能進步多少。英文原文：[Benchmarks and honest limits](/benchmarks-and-limits)。

| 問題 | 回答 |
|---|---|
| ARE 能改善代理的 Rust 工作嗎？ | `NOT_RUN`。唯一一次真實代理執行被測試框架提前終止，幾乎沒有資訊；單一次執行本來也無法建立比較。 |
| 這些指引能讓建置更快嗎？ | `NOT_VERIFIED`。只有一次計時比較，結論為 INCONCLUSIVE。 |
| 工具能正常運作嗎？ | 由單元測試與測試樣本涵蓋（`static` 與單元測試證據）。這是工具的證據，不是代理的證據。 |
| 有量測系統成本（token、CPU、記憶體、磁碟、時間）嗎？ | 沒有。格式存在，但每個值都是 `not_measured`，而不是零。 |

## 做過的

- **建置計時，一個合成 crate。** 比較一個針對八種型別實例化的泛型函式與非泛型版本，每邊七次冷建置（另有一次捨棄的暖機）。`compare_benchmarks.py` 的結論是 `INCONCLUSIVE`（範圍重疊）。候選版本的中位數較低，但工具從不以中位數判定，所以不宣稱有改善。當時主機同時在做其他工作（16 核心上平均負載約 80）；只有一個 crate、一種 profile、一個目標、只有冷建置。它不能說明增量建置、release 建置、較大的 crate、檔案大小或執行速度。
- **Miri 與模糊測試，一個測試樣本。** 三個單元測試在 Miri 下通過，對一個解碼器做 90 秒模糊測試沒有發現當機。該樣本沒有 `unsafe` 程式碼，所以乾淨的 Miri 結果分量很小；沒有當機的模糊測試也不是正確性證據。
- **靜態檢查。** 結構描述、模式、技能版面與評估案例皆以檔案方式檢查（`static`）。
- **安裝流程。** 只在 Claude Code 與 Codex CLI 各一個版本上、從全新複本安裝過；其他版本、其他作業系統與已發佈的 marketplace 都是 `NOT_VERIFIED`。

## 從未執行的

- 在保留的任務上、以有意義的規模，比較有無技能的代理表現。
- 對機器、上下文視窗與周邊人員成本的任何量測。
- 編譯器輸出量測、效能剖析產物，以及跨專案類型的候選比較。
- 多個代理共用同一台機器時的資源競爭。

結果請使用相同詞彙：PASS、FAIL、EMPTY_SELECTION、NOT_VERIFIED、NOT_RUN 或 ERROR。兩組基準樣本的範圍重疊時，回報 `INCONCLUSIVE` 並保留現有程式碼（見模式 [accept-no-optimization-when-within-spread（English）](/skill/patterns/accept-no-optimization-when-within-spread)）。
