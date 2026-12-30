# 快速開始

狀態：尚未發行。目前沒有標記或發佈任何版本；唯一一次真實代理執行被截斷且未評分，因此「ARE 能改善代理工作」的說法是 `NOT_RUN`。安裝指令使用本機複本。完整、最新的英文版：[Quickstart](/getting-started/quickstart)。

## 安裝

儲存庫根目錄就是外掛（plugin），技能位於 `skills/rust-engineering/SKILL.md`。

::: code-group

```sh [Claude Code]
claude plugin marketplace add /path/to/clone
claude plugin install agentic-rust-engineering@agentic-rust-engineering
```

```sh [Codex]
# 文件記載本機根目錄可用此指令；Codex 是否接受本儲存庫的 marketplace 項目
# 仍是 UNVERIFIED 與 NOT_RUN。
codex plugin marketplace add /path/to/clone
```

```sh [手動複製（任何讀取 Agent Skills 的代理）]
# 自行把 skills/rust-engineering 複製或建立符號連結到主機的技能目錄。
# Codex 文件記載 .agents/skills（儲存庫）與 $HOME/.agents/skills（使用者）。
# 本專案不會修改你的設定。
```

:::

## 第一次使用

請代理修改 Rust 程式碼，或診斷失敗的 Cargo 建置或測試。技能要求它先探索專案，且除非計數顯示檢查確實執行過，否則不得回報通過。代理是否載入技能，目前沒有量測。

## 選用工具

只用標準函式庫、在本機執行、不連網（Python 3）。請在你信任的 Rust 專案上執行，而不是在本儲存庫（它沒有 `Cargo.toml`）：

```sh
python3 -B -I skills/rust-engineering/scripts/discover_context.py --no-run --manifest-dir /path/to/your/project
cargo metadata --offline --locked --format-version 1 --manifest-path /path/to/your/project/Cargo.toml > metadata.json
python3 -B -I skills/rust-engineering/scripts/impact_scope.py --metadata metadata.json --changed src/lib.rs
```

`--locked` 需要 `Cargo.lock`。所有工具見 [Tools（English）](/tools/)，範例見 [Recipes（English）](/recipes/)，問題排除見 [Troubleshooting（English）](/troubleshooting)。
