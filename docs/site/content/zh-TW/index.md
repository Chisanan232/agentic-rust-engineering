---
layout: home
hero:
  name: Agentic Rust Engineering
  text: 以證據為本、給程式碼代理使用的 Rust 工程技能
  tagline: 一個可攜的技能，加上幾個選用工具。先探索專案，在限制條件下評估改動；除非計數顯示測試確實執行過，否則不回報檢查通過。
  actions:
    - theme: brand
      text: 快速開始
      link: /zh-TW/getting-started/quickstart
    - theme: alt
      text: 哪些有量測，哪些沒有
      link: /zh-TW/benchmarks-and-limits
features:
  - title: 一個技能，不強制任何工具
    details: 技能是代理會閱讀的 Markdown。工具皆為選用、在本機執行、唯讀的 Python 腳本，只用標準函式庫。
    link: /skill/overview
  - title: 以計數作為證據
    details: 只有觀察到測試實際執行的計數，才算 PASS。零個測試的執行是 EMPTY_SELECTION；無法執行的檢查是 NOT_RUN。
    link: /skill/patterns/verify-empty-test-selection
  - title: 坦白說明限制
    details: 沒有任何結果顯示 ARE 能提升代理的工作品質。限制頁列出做過什麼、結論不明確的是什麼、從未執行的是什麼。
    link: /zh-TW/benchmarks-and-limits
---

::: warning 尚未發行
目前沒有標記或發佈任何版本，安裝指令使用本機複本。文件中任何關於提升代理品質的說法都是 `NOT_RUN`。
:::

::: info 翻譯範圍
本頁、快速開始、限制頁與安全頁已翻譯；其餘頁面（技能、模式、工具、範例）以英文原文為準，側邊欄標示為（English）。翻譯尚待母語讀者審閱（NOT_VERIFIED）。
:::

[English](/)
