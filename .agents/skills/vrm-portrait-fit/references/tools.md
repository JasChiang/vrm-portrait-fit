# 選用檢查工具

以下在包含 SKILL.md 的目錄執行，將示例路徑換成自己的檔案路徑。素材盤點與描線工具使用 Python 3 標準函式庫，只讀輸入。分層工具另需 Blender，輸出到新的工作目錄。唯讀任務不執行渲染。

## 頭部控制線與鏡頭比較

下列三支工具只讀 JSON，使用 Python 標準函式庫。示範數字只表示格式，請按本次原圖和量化誤差定標。完整做法見[逐點連動測試](contour-pass.md#逐點連動測試)與[凍結形體比較鏡頭](face-camera.md#凍結形體比較鏡頭)。

### 檢查取樣分工

```sh
python3 -B scripts/contour_plan.py contours.json > curves.json
```

用於有正面、正側與獨立保留角的完整頭型描線。輸入的 `views` 是陣列，每項填唯一的 `name`、數字角度 `angle`（度）、鏡位來源說明 `calibration` 和用途 `use`。取樣視圖用 `fit`，並在同名欄位 `fit` 放各線段。保留視圖用 `holdout`，不填控制線。工具檢查角度是否重複，鏡像、重複裁切和獨立性還須人工確認。

- 取樣圖合計包含正面外緣 `front_edge`、正側前緣 `profile`、耳下至頦底 `jaw`、耳根 `ear_root`。例如一段 `"jaw":{"axis":"x","controls":"後頰與頸的側視交界","points":[[14,22],[18,20],[23,31]]}`。
- 輸入一律是原圖的 [x,y]。依單調方向選 `axis` 為 x 或 y，按獨立軸嚴格遞增排列。若回折，拆成多段，首段保留角色名，其餘加不同後綴。各段分開求切線，共用端點另檢查。額外純觀察線可省略軸，不匯出。輸出依視圖和線名列出 [獨立軸,從屬軸,斜率]，供保形 Hermite 插值。仍須將結果實際接入曲面。局部或缺視圖時手動記錄可驗段落，不虛構保留角。

### 比對雙向擾動

```sh
python3 -B scripts/check_response.py controls.json samples.json > response.json
```

先在 `controls.json` 的 `controls` 陣列登記每個驅動點，欄位如下。保留原稿點位、量測軸及保護區定義供複查。

```json
{"id":"jaw/turn","part":"head","measure":"visible_edge_y_px","min_gain":0.5,"max_gain":1.5,"max_drift":0.2}
```

在建模端逐點從同一基準重建，將讀值放在 `samples.json` 的 `rows` 陣列。每個 id 各一筆正向和負向。以下只示範一個方向。

```json
{"id":"jaw/turn","part":"head","measure":"visible_edge_y_px","step":-1,"before":31,"after":30.1,"moved":42,"drift":0.05}
```

`step` 與讀值按同一正方向計算。增益為 (after − before) / step。若預期反向，先在量測定義中統一符號。`moved` 為目標部件實際移動的頂點數，`drift` 為指定保護區的最大偏移。看不見的輸出以 null 記錄，工具會回報未通過。缺方向、基準不一、目標不動、增益超界或保護區漂移都需查明。結束碼 0 僅表示提供的數據符合事先宣告的條件，2 表示未通過或輸入有誤。工具本身不改模型、不代取頂點。

### 比較候選鏡頭

```sh
python3 -B scripts/compare_cameras.py projections.json > camera-report.json
```

將同一模型在不同候選相機下的實際投影填入 `views`，每個鍵對應一個有紀錄的鏡頭。輸入前統一畫幅、座標原點與像素方向。簡例只顯示一個候選。

```json
{
  "reference":{"ear":[70,98],"nose":[172,91],"chin":[143,154],"pupil":[130,68],"lip":[149,120]},
  "anchors":{"ear":0.5,"nose":1,"chin":1},
  "checks":["pupil","lip"],
  "views":{"turn":{"ear":[80,98],"nose":[182,91],"chin":[153,154],"pupil":[139,71],"lip":[156,119]}}
}
```

`anchors` 是定鏡點與正權重，`checks` 是獨立檢查點。只比較所有候選共同可見的點，缺失則用共同子集另做一組，記錄排除原因。輸出 `raw` 保留原畫框，`framed` 僅用定鏡點求正的等比縮放與平移。每組列出 `scale`、`offset`、投影減原稿的逐點 `delta`、定鏡點加權均方根距離 `anchor_rms` 和檢查點等權均方根距離 `check_rms`。工具不求三維旋轉、不辨認遮擋，也不按檢查點替作者選鏡頭。

## 素材盤點

```sh
python3 scripts/parts_check.py art --new-character
python3 scripts/parts_check.py art --scope head --use portrait face.jpg "正側頭像，用於輪廓" --model model.vrm
```

先看候選和代號，開圖後再用可重複的 `--use 部位 相對圖檔名 用途`。可選 `--scope head` 或 `--scope body`，預設全身。可選 `--model` 讀 GLB 或 VRM 的網格名稱。工具不判定圖像內容、授權或拆件是否合格。

新角色可用 `--new-character` 列出主立繪、分件、表情、色票及底色參考。需要深度和法線時加 `--maps`。例如用 `--use main design.png "使用者原稿，正面定造型"` 記錄主圖。核對同一張圖的多個區域時分項填寫。角色沒有該部件時可用 `--not-applicable props "設計無配件"`，不能略過主立繪。

新角色模式如有缺項回傳 1，參數或檔案錯誤回傳 2。回傳 0 只代表各項有紀錄，仍須檢查原圖、來源及描線。未啟用新角色模式時只列盤點表，不阻擋局部檢查。

## 產生同鏡位檢查板

只適用於能由 Blender 匯入的靜態 GLB。以獨立背景程序執行，先列出網格名稱，確認分組後才輸出。把 blender 換成本機的可執行檔，模型路徑和檢查目錄依需求調整。

```sh
blender -b --factory-startup --python-exit-code 1 -P scripts/head_layers.py -- model.glb --list
blender -b --factory-startup --python-exit-code 1 -P scripts/head_layers.py -- model.glb --views 0 45 90 135 180 45/-18 --size 448 --out review/head
```

- 使用新輸出目錄。每欄為一個水平角，可附加斜線與相機仰角，負值從下往上看。每列從左往右存 PNG，順序為完整外觀、僅保留頭耳頸原材質、同一組網格的灰模、分色圖。藍為頭、橘為耳、綠為頸。若 FFmpeg 在 PATH，另輸出 board.png。settings.json 記錄來源雜湊、分組、鏡位、中心及視窗尺寸。
- 使用 `--head`、`--ear`、`--neck` 傳入網格物件名稱的正規表示式。合併的耳或頸可明確傳入 `--ear ''` 或 `--neck ''`，這些區域會保留所屬網格的分色。眼睛、眉毛是獨立網格時，可用 `--head '^(Head|Face|Eyes|Brow)'` 一起保留。若頭髮、臉和身體全在同一網格，另在工作副本按面或材質分區，記下無法隔離的部分。
- 比較修前修後時，將第一次 settings.json 中的 `center`、`span` 填入下一次的 `--center X Y Z --span S`，使用相同視角和解析度。相機預設角色朝 Blender 的 −Y。此工具保留原法線，使用中性光，驗收最終顏色仍須回到目標播放環境。

## 比較描線偏差

把同一部位、相同畫框、同高度的稿線與前後兩次投影記成 UTF-8 的 contours.csv，左上為原點，x 向右、y 向下，單位為像素。圖像先等比配準。每個鏡位與部位的高度不能重複。內外輪廓、遮擋與可見區分開命名。只量有對應的行，不用零填補缺口。

```csv
view,part,y,guide_x,before_x,after_x
+40,jaw,100,150,146,149
+40,jaw,110,157,162,159
-40,cheek,100,210,211,207
```

```sh
python3 scripts/trace_offsets.py contours.csv
```

每組列出平均水平絕對差、當前最大絕對偏移的高度和帶正負號的偏移。這組示例下顎由 4.50 降至 1.50 px，臉頰由 1.00 增至 3.00 px。回看對應高度，不把水平差直接套到模型深度。工具也能讀既有雙視角專用 JSON 報告，新資料建議採用上列 CSV。

## 核對模型與動作表情

在技能目錄執行。每個模型各跑一次，重複使用 `--require` 只列交付要求的表情。只盤點模型可省略動作。

```sh
python3 scripts/check_motion.py avatar.vrm welcome.vrma walk.vrma --require blink --require aa
```

讀取 VRM 1.0 與 VRMA 的 GLB 容器，輸出 JSON 至標準輸出。核對表情的網格、形狀鍵、索引、權重與材質引用，列出人形骨映射和視線設定。每條表情軌分列未設通道、全零、正權重、鍵值是否變化及首次峰值秒數。`missingExpressions` 是動作有正權重但模型無同名綁定的項目。`unmappedBoneChannels` 列模型未映射的骨軌，須再判斷是否影響姿勢，不自動視為錯誤。

回傳 0 表示指定及啟用的表情均有綁定，1 表示缺少綁定，2 表示無法驗證。僅解讀內嵌非稀疏 FLOAT 表情取樣的 LINEAR 和 STEP 插值。工具不判定形變是否可見、表情是否被覆蓋、視線實際方向或材質變化是否有效，仍須以目標播放器試播。

若動作也有指定表情，執行 `python3 scripts/check_motion.py face.vrm greeting.vrma --require lookUp --require-active happy --require-changing blink`。三種旗標均可重複。第一種只查綁定，後兩種另要求每份動作的每段動畫各自有正權重、至少兩個不同權重。固定正值只符合啟用條件。不同片段需求不同時分批跑。看 `missingRequired`、逐段的 `missingActive` 與 `missingChanging`。任一指定項缺失回傳 1，要求動作卻沒傳檔回傳 2。

## 從真實三角形取截面

```sh
python3 scripts/mesh_sections.py model.vrm --mesh Face --height 1.48 1.44 > sections.json
```

網格名稱與高度換成本作量測值，無名或重名可改用 `--mesh-index 0`。核對 `sha256` 後，依 `sections[].segments[].xz` 逐段畫，避免依輸出順序封圈。`faces` 記錄從 0 起算的 primitive 與三角序號。對照原網格判讀 `openEnds` 是眼孔、接縫或破面。只取網格本地基礎 POSITION，未套用節點、蒙皮與表情，僅合併完全重合的端點。空切、共面或分岔回傳 1，格式錯誤或不支援的壓縮、外接、稀疏資料等回傳 2。回傳 0 仍須目視。
