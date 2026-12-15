# 角色製作與驗收

角色製作、精修、移植、動作與審查任務，先開啟本檔同層的 [.agents/skills/vrm-portrait-fit/SKILL.md](.agents/skills/vrm-portrait-fit/SKILL.md)。讀完主流程與當關參考，開工紀錄寫明載入路徑、交付範圍及使用的版本。純文件、技能維護與唯讀審查不啟動生圖或建模。使用者指定只測單檔或其他凍結版本時，以指定版本為準，避免混用。

- 把新角色放在獨立工作目錄。每人只從自己的原稿推導形體。全新獨立起稿不讀舊角色或其他實驗的圖、模型與造型程式。可用共用相依套件與通用工具。
- 從文字新作具有頭髮和服裝的全身互動人形，同時交付 GLB、VRM、VRMA、離線 HTML 和轉面招呼影片時，使用[分階段檢查](.agents/skills/vrm-portrait-fit/references/gate.md)。在工具根目錄執行下列命令，將 WORK 換成角色目錄的實際路徑。若本檔在工作目錄的 workflow 子目錄，工具根目錄即該子目錄，WORK 是上一層的絕對路徑。
- 先檢查 Python 3.10 以上且能 import PIL，PATH 有 ffmpeg 和 ffprobe。需要時改用本機已有的相容直譯器。使用 `-B` 避免快取。從第 1 關開始，每關看過當版畫面才封存。未驗收不得沿用為下游定稿。回修時保留前版、更新目視紀錄並重驗下游。
- 先看主稿和乾淨成圖，再看量測。首版直接對主稿，過關不加做替代版。回修才並排原稿、前版、本版，複驗保護區。第 7 關封存前固定匿名代號，保留實際匯出後的眼神近景和髮型轉面。
- 第 8 關依[盲審與報告格式](.agents/skills/vrm-portrait-fit/references/gate.md#先盲看再核對交付物)交給未參與製作的審查者，先獨立看圖再核對交付物，最後才提供作者資料。允許全數退件。眼神、髮型和整體還原度未過，即使動作與播放正常也不可放行。保留判定原文。只用能讀取本地畫面的方式，勿自行外傳。
- 只有通過第 8 關且經 `tools/release.py` 產生的新 ZIP 可標記為本專案正式完整交付。另在乾淨目錄解開，確認預覽、重播、可編輯來源與重建說明可用。無法解包復測就標明待驗。不可自行刪紀錄、改工具或換入口繞過退件。
- 局部、靜態、其他規格依主文做相符的驗收並明列範圍。自主處理可修正的問題，不逐關等待使用者。缺必要能力或授權時，保留已驗證的部分和待修清單。

```sh
python3 -B .agents/skills/vrm-portrait-fit/scripts/check_stage.py WORK --init
python3 -B .agents/skills/vrm-portrait-fit/scripts/check_stage.py WORK --prepare 1
python3 -B .agents/skills/vrm-portrait-fit/scripts/check_stage.py WORK --seal 1 REVIEWED_DIGEST
python3 -B .agents/skills/vrm-portrait-fit/scripts/check_stage.py WORK --check 8
python3 -B tools/release.py WORK --output WORK/Delivery-v1.zip
```

上面省略第 2 至 8 關重複的 prepare、目視及 seal。輸出目錄須存在。交付器適用於支援硬連結的 macOS 或 Linux 檔案系統。交付器只驗證紀錄和檔案，不會發布到網路。
