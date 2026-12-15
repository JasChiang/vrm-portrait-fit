# VRM Portrait Fit

從角色設定圖製作 3D 人形，逐步比對臉部、耳顎、髮流和全身比例。這套 Codex skill 也提供 GLB、VRM 和 VRMA 檢查工具。

[技能主文](.agents/skills/vrm-portrait-fit/SKILL.md) · [下載技能 ZIP](share/vrm-portrait-fit.zip?raw=true) · [含專案驗收工具的 ZIP](share/vrm-portrait-workflow.zip?raw=true) · [單檔閱讀版](share/single/vrm-portrait-fit/SKILL.md)

**推薦將 Codex 推理強度設為 High 或以上**，尤其是需要多視角對稿、臉部校正與髮流分析的任務。

**目前範例只展示靜態角色，不包含動作、骨架綁定或表情動畫。** 本頁提供頭部與全身對照圖。技能內的動作檢查工具供另有 VRM、VRMA 檔案時使用。

## 角色範例

兩組範例都使用 GPT-6.3 Astra 和 agy。每張圖左欄為設定圖，右欄為重讀靜態 3D 模型後的渲染結果。兩次角色設計不同，僅供展示工作流程。

### 頭部

| A37 · Medium | A38 · High |
| --- | --- |
| ![A37 頭部對照](examples/A37/pair-face.png) | ![A38 頭部對照](examples/A38/portrait.jpg) |

### 全身

| A37 · Medium | A38 · High |
| --- | --- |
| ![A37 全身對照](examples/A37/pair-body.png) | ![A38 全身對照](examples/A38/full.jpg) |

## 使用方式

1. 在本專案根目錄開啟 Codex，或將技能 ZIP 解壓至目標專案的 `.agents/skills/`，保留 `vrm-portrait-fit/SKILL.md` 和同層資料夾。完整專案流程另見 [AGENTS.md](AGENTS.md)。
2. 選一個符合需求的提示詞。想檢查執行順序時，可在任何範例後加上「逐階段驗收」那段。

## 提示詞範例

### 從文字開始

> 請用 vrm-portrait-fit 設計一位日系 ACG 女性角色，製作全身靜態 GLB。

### 已有角色設定圖

> 請用 vrm-portrait-fit 將附件中的角色做成全身靜態 GLB。以附件為準，保留原有的臉型、髮型與服裝。交付時請附上設定圖與模型的多角度對照。

### 指定生圖與建模工具

依本機可用工具擇一。C++ 和生圖工具都可以在提示詞中指定。

**Codex 內建生圖**

> 請用 vrm-portrait-fit，以 Codex 內建生圖製作一位原創日系角色的主稿和補圖，再用 C++ 建立全身靜態 GLB，附上可重建的原始碼。

**agy 生圖**

> 請用 vrm-portrait-fit，以本機 agy 生成一位原創日系角色的主稿和補圖，再用 C++ 建立全身靜態 GLB，附上可重建的原始碼。

### 逐階段驗收

這段適合需要確認每一步是否執行的工作。提示詞能要求留下紀錄，實際完成度仍要看各階段的圖和量測結果。

> 請依 vrm-portrait-fit 的順序執行，每一階段完成時就保存對照圖、量測結果與判定，列出檔案路徑。未通過就先回修，無法驗證的項目標為待驗。
>
> 1. 建模前，在原稿標出臉部十字、耳下到顎角的內部界線、髮旋、分線及主要髮流。標明被遮住的推估段。
> 2. 無髮初形完成後，固定同一顆頭，投影曲面中線和眼高截面來比較鏡位。分開記錄定鏡點與保留驗收點，確認控制點能帶動可見的耳顎交界。
> 3. 鎖定鏡位後檢查眼神與嘴角，再加上頭髮。逐束核對頭頂到瀏海的走向、眼前留白、後腦厚度和耳朵遮擋。
> 4. 保留首版，重新載入匯出的 GLB，先看無輔助線的原畫與模型。若有回修，用相同鏡位並排原稿、前版和本版。分開報告頭部近景、側面和全身的審查結果。

### 重建技能套件與測試

原始碼位於 [.agents/skills/vrm-portrait-fit](.agents/skills/vrm-portrait-fit)。使用 Python 3.10 以上，測試需 Pillow，影片檢查另需 ffmpeg 和 ffprobe。

```sh
python3 -B tools/package_portrait_skill.py
python3 -B tools/package_portrait_skill.py --check
python3 -B -m unittest discover -s tools
shasum -a 256 -c SHA256SUMS
```

套件更新後，請同步更新校驗值。
