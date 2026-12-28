<p align="center"><a href="README.md">简体中文</a> · <b>繁體中文</b> · <a href="README_JA.md">日本語</a> · <a href="README_KO.md">한국어</a> · <a href="README_EN.md">English</a> · <a href="README_FR.md">Français</a> · <a href="README_RU.md">Русский</a> · <a href="README_AR.md">العربية</a> · <a href="README_TR.md">Türkçe</a></p>

<p align="center"><img src="docs/images/icon.png" width="112" height="112" alt="不壓縮包圖示" /></p>

<h1 align="center">不壓縮包 · Evihcra</h1>

<p align="center"><b>把檔案壓縮得更大，且能正常解壓縮。</b><br/>不加入無效資料，使用標準壓縮檔格式。純本機運行，原生 Windows 介面，支援命令列。</p>

## 📥 下載

- GitHub Releases：[v0.1.5](https://github.com/Henglie/Evihcra/releases/tag/v0.1.5)
- Windows x64 / x86 / ARM64、Linux x64 CLI、macOS Universal、Android 測試版；完整版均由 Evihcra 自己編碼，前五份檔案大小約 **10 MiB**。Android 三架構 APK 本身超過 10 MiB，完整檔案約 **24 MiB**；附 `SHA256SUMS.txt`。建置狀態見 [Actions](https://github.com/Henglie/Evihcra/actions/workflows/macos.yml)。
- 百度網盤下載：[https://pan.baidu.com/s/1EH207Hm-uszWzZke2Tq7gg?pwd=0000](https://pan.baidu.com/s/1EH207Hm-uszWzZke2Tq7gg?pwd=0000)
- 夸克網盤下載：[https://pan.quark.cn/s/886145399d4d](https://pan.quark.cn/s/886145399d4d)

<p align="center"><img src="docs/images/main-dark.png" width="96%" alt="不壓縮包深色介面：三個檔案以目標 300% 產生 ZIP" /></p>

## ✨ 它能做什麼

- 將檔案或資料夾壓縮成 **比原始資料更大的壓縮檔**，且一般解壓縮軟體（如：WinRAR、7z、360 解壓、WinZip、好壓、快壓）能夠正常解壓縮出原始檔案。
- 輸入目標比例（例如 `300%`）或目標檔案大小（例如 `10 MiB`），先預估輸出檔大小和實際可達結果，再產生檔案。
- 勾選「最大化」，讓目前的編碼策略盡量達成「低效率」壓縮：DEFLATE 每位元組一個區塊、每個區塊使用 RFC 1951 允許的最寬動態標頭，原始串流約 **28950%**（GZIP 多 Member 串接約 **31000%**）；XZ 每位元組一個帶 SHA-256 驗證的 4 過濾器獨立 Stream，約 **11200%**；7z LZMA2 每位元組一個 LZMA 編碼區塊，約 **1200%**；Bloatli 11 級漸近可達 **96250%**；BZip2 每位元組 6 組骨牌鏈碼表，約 **522300%**（詳見 [壓縮率上下限數學證明](docs/BOUNDS_PROOF.md)）。
- 串流式讀寫與加密，預設不設輸入、輸出大小或區塊數上限；大型 ZIP 自動使用 ZIP64。
- 建立 ZIP、7z、gzip、zlib、XZ，以及目錄用的 TAR 組合格式。
- 使用 ZIP AES-128/192/256、ZipCrypto 或 7z AES-256 加密內容。
- CLI 預估、產生 JSON 輸出和嚴格誤差容許值，便於腳本與 AI 進行呼叫。
- 可以重新編碼 docx / xlsx / pptx 使文件大小增加，組成檔案內容不變，能以原本的文件格式開啟。
- 介面和 CLI 支援中、日、韓、英、法、俄、阿、土八種語言；阿拉伯語提供 RTL 版面。

可以拿來研究編碼額外開銷、製作測試用的壓縮檔樣本、做霍夫曼編碼實驗，也可以只是拖幾個檔案進去，看看它能膨脹成什麼樣子。

檔案是真的會變大，硬碟空間也是真的會被占用。😂

## 🚀 怎麼用

1. 開啟 **Evihcra.exe**。
2. 點「新增檔案」或「新增資料夾」，也可以直接拖曳到視窗中。
3. 在右側選擇格式、目標（支援依 `%` 比例或依 `B` / `KiB` / `MiB` / `GiB` / `KB` / `MB` / `GB` 目標大小）和加密方式。
4. 在底部選擇一個不與其他檔案衝突的檔案名稱。
5. 點 **「预估体积」**，查看原始大小、產物大小和實際比例。
6. 點 **「生成不压缩包」**，完成後可用一般解壓縮軟體解壓縮。

原始檔案不會被修改，也不會覆寫已存在的檔案。按「取消」會停止目前的工作；檔案完整生成後才會被存到指定位置。

## 📐 300% 是多大？

本專案將比例定義為：

**比例 = 最終壓縮檔大小 ÷ 原始檔案總大小 × 100%**

`300%` 就是壓成原始檔案的約三倍大。你沒聽錯，數字越大，反向壓縮的效果越明顯。最終大小包含壓縮檔的目錄資訊、檢查碼、加密等必要的額外資料；空資料夾不計入原始大小。所有原始檔案都是空檔時，比例會顯示為「不適用」。

隨檔案保留的 0.1.0 示範：三個檔案合計 **208,484 位元組**，目標 `300%`，得到 **625,491 位元組**的 ZIP，實際比例 **300.019%**。0.1.1 改進碼表組合與多檔案誤差分配，同樣的輸入可得到 **625,452 位元組，剛好 300%**。兩份產物解壓縮後內容一致。

![三個示範原始檔案與 demo-300.zip 的檔案屬性](docs/images/demo-result.png)

圖中的「打包大小」是壓縮資料本身；這裡的比例依完整 ZIP 檔案計算，包含目錄等必要額外資料。

目標值可能無法精確達到，因為碼長和有效資料區塊數量是離散的。介面會顯示實際結果；需要嚴格限制誤差時，請使用 CLI 的 `--tolerance`，單位為百分點。例如 `--tolerance 0.1` 表示誤差最多 ±0.1 個百分點，超出即在檔案建立前停止建置並報錯。

## 📦 支援的格式

| 格式 | 輸入範圍 | 編碼 | 加密方式 |
|---|---|---|---|
| ZIP | 多檔案、目錄、空檔案與空目錄 | DEFLATE | AES-128/192/256 AE-2 / ZipCrypto |
| 7z | 多檔案、目錄、空檔案與空目錄 | DEFLATE / LZMA2 | 7z AES-256 |
| gzip / zlib | 單一檔案 | DEFLATE | 無 |
| XZ | 單一檔案 | LZMA2 | 無 |
| br / tar.br | 單一檔案 / 多檔案與目錄 | Bloatli（標準 Brotli 串流） | 無 |
| tar.gz / tar.zlib / tar.xz | 多檔案、目錄 | TAR + 對應編碼 | 無 |
| docx / xlsx / pptx | 一個現有的對應 Office 文件 | 內部 ZIP 成員重新編碼，不再外包一層 ZIP | 無 |

- 支援中文檔名。gzip、zlib、XZ 的目錄輸入請選擇對應的 TAR 組合。
- ZIP 密碼目前僅限列印 ASCII 字元，以避免不同解壓縮程式的密碼編碼差異。**中文密碼請選擇 7z AES-256**；加上 `--encrypt-header` 可一併加密檔名（僅 7z AES-256，預設關閉）。
- ZipCrypto 是較弱的舊式相容保護；7z 預設只加密檔案資料，檔名預設可見（加上 `--encrypt-header` 可隱藏）。只有空項目的 7z 無法開啟資料加密。
- RAR 仍在獨立開源研究中，目前沒有建立 RAR 的能力，也不會呼叫外部 WinRAR。
- Office 模式保留 XML、媒體、關聯等所有部件的原始位元組，比例分母是輸入文件的檔案大小。本機 Word / Excel / PowerPoint 16.0 實際開啟通過；WPS 待實機驗收。帶有數位簽章或 ZIP 加密的文件不在目前的重新編碼範圍內。

### Bloatli 等級

Bloatli 是本專案的 C++ 反壓縮編碼器，輸出單一 RFC 7932 Brotli 串流。等級沿用 Google Brotli 的 0–11 範圍和預設值 11。數值越高，編碼器允許的檔案體積膨脹越大。Google Brotli 與 Evihcra 內建的解碼器皆可解壓縮。[Brotli 格式規範](https://www.rfc-editor.org/rfc/rfc7932.html)

| 等級 | 編碼行為 |
|---|---|
| 0 | 將字面值集中寫入緊湊的元區塊，適合最小膨脹。 |
| 1–7 | 依序以輸入串流的 2、4、8、16、32、64、128 倍為目標，取範本可表示的近似值。 |
| 8 | 每位元組一個元區塊，完整描述實際查詢的字面值表和命令表，漸近 627.125 倍。 |
| 9 | 在 8 級的基礎上使用內建字典。186 種位元組可使用字典引用，合適的輸入漸近可達 795 倍。 |
| 10 | 完整描述三張必要的表，任意內容漸近 959.875 倍。 |
| 11 | 完整寫表並使用字典，任意內容保底與 10 級相同，合適的輸入漸近可達 962.5 倍。 |

在無資源限制時，11 級最大化可達到在無填充規則下的精確上界。規則排除可跳過的中繼資料、中間的空元區塊和尾隨資料。每個命令和每次實際複製都必須產生正文，被忽略的複製長度不得攜帶附加位元。額外宣告的碼表和區塊類型必須在該元區塊內參與正文解碼。編碼器會比較視窗與字典引用的總位元數，必要時單獨寫出唯一的串流結束標誌。最大位元組數取決於正文內容及位置。

10–11 級允許完整描述目前元區塊只解析而不查詢的必要表。小檔案、空檔案、無法以字典表示的位元組或區塊數限制，可能使相鄰等級產生相同的大小。目錄的編碼倍率依 TAR 串流計算，CLI 的 `ratio_percent` 一律依原始檔案總大小計算。

```sh
evihcra-cli create data.bin -o data.bin.br -q 8
evihcra-cli test data.bin.br
evihcra-cli decompress data.bin.br -o restored.bin
evihcra-cli create folder -o folder.tar.br --quality=11
evihcra-cli decompress folder.tar.br
tar -xf folder.tar
```

CLI 在沒有明確目標時，依所選等級產生。可搭配 `--target` 與 `--tolerance` 指定目標壓縮百分比，或搭配 `--target-size` 與 `--size-tolerance` 指定目標檔案大小。單獨的 `.br` 只儲存內容，還原的檔名來自去掉 `.br` 的輸入名稱或 `-o`。解碼器會檢查完整串流和結束位置；Brotli 格式本身沒有內容驗證和。Linux 桌面開啟器支援在檔案管理員中點兩下、選擇還原位置，並將儲存好的 TAR 交給系統的壓縮檔管理員。[建置與桌面安裝](CONTRIBUTING.md#bloatli-linux)

## 🖼️ 介面預覽

| 7z 編碼與加密方式 | 關於與版本資訊 |
|---|---|
| ![7z 編碼和 AES-256 設定](docs/images/encryption.png) | ![單頁「關於」：版本、作者、儲存庫和贊助入口](docs/images/about.png) |

<details>
<summary>查看淺色主題和英文介面</summary>

![淺色主題](docs/images/main-light.png)

![英文介面](docs/images/main-en.png)

</details>

「设置」選單集中提供語言、淺色 / 深色 / 跟隨系統、主題色。文件清單支援 `Ctrl+A` 全選和 `Delete` 移除項目，`Tab` / `Shift+Tab` 切換控制項，`Esc` 取消正在執行的工作。

## 🛠️ 執行與建置

Windows 版為原生 C++ 程式，執行時不需要 Python、Qt、WebView、7-Zip 或外部加密 DLL。**GUI 與 CLI 內建在同一個 `Evihcra.exe`**，並靜態連結執行階段程式庫：點兩下開啟介面，加上命令參數則以 CLI 模式運行。

從原始碼建置需要 Visual Studio C++ 工具鏈、Windows SDK、CMake 與 Ninja：

```powershell
./tools/build.ps1 -Arch x64
```

產物：

- 圖形介面和命令列：`build/windows-x64-release/Evihcra.exe`

`-Arch x86`、`-Arch arm64` 可建置其他 Windows 架構。Linux 可建置 CLI。具體步驟和驗證方法見 [開發說明](CONTRIBUTING.md)。

macOS 使用 AppKit 原生 `.app`，Intel / Apple Silicon 共用 Universal 檔案，CLI 位於 `Evihcra.app/Contents/MacOS/Evihcra`。Android 使用 Compose Material 3 + 同一套 C++ 核心，支援 Android 7.0+、arm64-v8a / armeabi-v7a / x86_64；透過系統檔案選擇器匯入和儲存，來源檔案會以串流方式複製到應用程式私有快取後再處理，需預留快取及輸出空間。目前的 APK 為除錯簽署的測試版，實機與正式簽署待驗收。鴻蒙依本版調整後的目標延後。

## ⌨️ 命令列

以下命令在程式所在目錄執行：

```powershell
# 只預估，不建立檔案
.\Evihcra.exe plan "資料" -o "資料.zip" --target 300 --json

# 產生壓縮檔
.\Evihcra.exe create "資料" -o "資料.zip" --target 300

# 比例誤差最多 0.1 個百分點
.\Evihcra.exe create "data.bin" -o "data.gz" --target 300 --tolerance 0.1

# 依目標大小產生壓縮檔（支援無單位/B、KB..TB、K/KiB..T/TiB），誤差上限 0 位元組
.\Evihcra.exe create "資料" -o "資料-10MiB.zip" --target-size 10MiB --size-tolerance 0

# 7z 加密，以互動方式輸入密碼
.\Evihcra.exe create "資料" -o "資料.7z" --encryption aes256 --ask-password

# 在目前編碼範本內最大化
.\Evihcra.exe create "data.bin" -o "maximum.zip" --maximize

# 7z 內串聯兩層 BZip2（體積逐層相乘，先用 plan 查看大小）
.\Evihcra.exe create "data.bin" -o "layers.7z" --codec bzip2 --layers 2 --pure

# 重新編碼 Office 文件，輸出仍是可直接開啟的 DOCX
.\Evihcra.exe create "原文.docx" -o "放大.docx" --target 300
```

`formats` 回傳能夠壓縮成的檔案類型、可壓縮的office文件類型；`--lang zh|ja|ko|en|fr|ru|ar|tr` 切換輸出語言；`--json` 回傳機器可讀的結果，欄位名稱不翻譯。密碼透過 `--ask-password` 或 `--password-stdin` 輸入，沒有命令列明文密碼參數。`--help` 可查看全部選項。在 `cmd.exe` 中互動使用 GUI 子系統程式時，若需等待命令結束，可寫 `start /wait "" Evihcra.exe ...`；腳本和管線可直接呼叫。
 
結束代碼：`0` 成功，`2` 參數或限制條件失敗，`3` 執行錯誤，`130` 已取消。
 
## 🧪 大型檔案與測試檔案

輸入與產物以區塊方式讀寫，不再先將整個檔案載入記憶體，也沒有原型時期的 64 MiB / 256 MiB 大小限制。預設不設人為的輸入/輸出上限、成員數量上限或區塊數上限。需要自行限制工作時，CLI 可指定 `--max-input-mib`、`--max-output-mib`、`--max-blocks`；預設值 `0` 皆表示不限制。

超過 ZIP32 範圍的檔案大小、產物大小、偏移量或成員數量，會自動使用 ZIP64。實際上仍受磁碟可用空間、檔案系統和格式整數範圍限制；寫入失敗或取消時會清除本次的暫存產物，不覆寫既有檔案。

已實測以 4 GiB 以上的輸入產生約 7.5 GiB 的 ZIP64 並獨立解壓縮，以及 65,536 個成員的 ZIP64。資料緩衝區保持固定大小；目錄和檔名等中繼資料仍會隨項目數量增長。

文章裡的三個原始檔案 `notes.txt`、`sample.bin`、`table.csv`，連同實際產生的 [`demo-300.zip`](实验文件/demo-300.zip)，都放在專案內的的 [`实验文件/`](实验文件/) 裡了。可以直接解壓縮比對，也可以把三個原始檔案拖進程式，自己試一次。

## 📋 目前限制

- 「最大化」只針對目前的編碼範本；若有主動設定工作限制則會同時遵守該限制，本專案並未宣稱其為數學上的全域最佳解。多檔案比例或目標大小規劃也不保證是全域最接近的解。
- **33100% 是舊版數學說明對原始 DEFLATE 串流的粗略上界，通常不是「最大化」檔位能夠達到的效果。** 「最大化」的每個 DEFLATE 區塊只裝 1 位元組：286 個字面值/長度碼長和 30 個距離碼長都以 7 位元碼長碼寫出，區塊結束符和字面值各 15 位元，每位元組 2316 位元，原始串流漸近 28950%。在「每個區塊至少承載 1 位元組」的限制下，這已是 RFC 1951 動態區塊的上限；容器開銷另計，小檔案壓縮出的檔案大小比例可以更高。實測 1 位元組、檔名為 `one.bin` 的輸入產生 402 位元組的 ZIP（40200%），Python、Info-ZIP、7-Zip 皆可解壓縮。目標比例在舊範本可達範圍內時，產物與 0.1.1 逐位元組相同；超出時才啟用最寬表頭、LZMA 編碼區塊和多 Block XZ。多 Block XZ 使用 SHA-256 驗證，只支援 CRC 驗證的解碼程式庫（如 Rust 的 lzma-rs 0.3）無法讀取；XZ Index 不能超過 16 GiB，所以 Block 數在約 86 億個之後不再增加。0.1.1 極限串流已通過 1 / 7 / 97 / 65536 位元組分段獨立解碼；實際刪去尾端位元組時皆能識別為未完成。中介軟體仍須循環處理未消耗的輸入，並檢查串流結束、驗證和及實際檔案長度。回報問題的原始檔案和中介軟體資訊尚未取得，故障的根本原因尚未確認。
- 檔案內容、路徑和空資料夾都會完整保留；壓縮檔內的修改時間可保留原值或自行指定（--mtime），但不保留 ACL 等其他檔案的屬性資料。
- Windows x64 / x86 已做執行驗證；Windows GUI 主要在 x64 上驗證。ARM64 已交叉建置，尚未在目標裝置上驗收。Android x86_64 在 Android 13 模擬器上通過 JNI 編碼、獨立解碼和 Unicode 檢查；ARM 架構尚未做實機驗收。macOS 的遠端建置、執行與封裝結果見 Actions；Linux 提供建立用的 CLI 和選用的原生 Qt 6 Bloatli 開啟器。

## 💖 隱私與贊助

檔案和密碼都在本機處理，不上傳、不連網、不收集遙測資料。設定只儲存語言、主題和主題色，密碼不會被保存。

喜歡這個有點離譜的實驗，可以在 **「关于 → 投喂…」** 裡請作者吃頓飯。完全自願，不影響任何功能。QR Code 已嵌入 EXE，單獨複製程式、離線開啟也能顯示。

## 📝 更新紀錄

### 0.1.5

- **新增**：7z AES-256 支援加密檔名，Windows / macOS / Android 介面皆可勾選；CLI 使用 `--encrypt-header`（僅 7z + AES-256，預設關閉）。修正加密標頭跨 varint 邊界時多預估 1 位元組的問題。感謝 [@siquxhe](https://github.com/siquxhe) 貢獻 [PR #35](https://github.com/Henglie/Evihcra/pull/35)。
- **新增**：ZIP 提供 AES-128 / AES-192 / AES-256 三種選擇，CLI 與三端加密選單同步；ZipCrypto 保留為較弱的舊式相容選項，CLI 會顯示安全警告（JSON 為 `security_warnings`）。未選擇加密時仍不加密。
- **新增**：CLI 支援在 7z 內串聯多層 BZip2：`--codec bzip2 --layers N`，`N` 為 `1..8`，預設仍為 1 層。體積逐層相乘，請先用 `plan` 查看；需用 7-Zip 或 WinRAR 解壓縮，libarchive（包括 Windows 內建的 tar）不支援串聯壓縮檔。感謝 [@siquxhe](https://github.com/siquxhe) 貢獻 [PR #39](https://github.com/Henglie/Evihcra/pull/39)。
- **修正**：Windows 切換 ZIP / 7z 時依加密方式保留選擇，不再將 AES-256 切成 AES-128；修正加密檔名控制項 ID、舊預覽未清除及視窗高度遮住按鈕的問題。
- **開發與驗證**：新增 `tools/corpus_gen.py`，以固定內容的測試資料產生可重現的壓縮檔邊界語料，並記錄大小、SHA-256 和獨立解碼結果；加密鹽與 IV 仍隨機。CI 固定 Google Brotli 版本及雜湊，修正跨平台 Brotli 驗證與文件常數錨點漂移。

本版詳細紀錄見 [CHANGELOG.md](CHANGELOG.md)；歷來貢獻致謝見 [開發說明](CONTRIBUTING.md#贡献者与致谢)。


## 🌈 Community

- [Linux.Do](https://linux.do) — 本專案非常認同 LinuxDo 社群！
- 感謝 [@mitian233](https://github.com/mitian233) 貢獻的原生 macOS 介面；[@xinaovo](https://github.com/xinaovo) 提供的 Linux GUI / AppImage 原型正在 [Issue #2](https://github.com/Henglie/Evihcra/issues/2) 中獨立追蹤。
- 下游專案與致謝：感謝 [@MCDFsteve](https://github.com/MCDFsteve) 提供的第三方原生 UI 移植版 [evihcra-bern](https://github.com/MCDFsteve/evihcra-bern)（基於 Rust 宣告式原生 UI 框架 [Bern](https://github.com/AimesSoft/Bern)，透過 FFI 重複使用本專案的 C/C++17 核心，支援 macOS / Windows / Linux / Android / iOS 五端；見 [Issue #15](https://github.com/Henglie/Evihcra/issues/15)）。
- 下游專案與致謝：感謝 [@xinaovo](https://github.com/xinaovo) 提供的網頁版 [Evihcra-web](https://github.com/xinaovo/Evihcra-web)（核心編譯為 WASM 在瀏覽器本機執行，不上傳檔案，單次輸出上限 4 GiB；見 [Issue #31](https://github.com/Henglie/Evihcra/issues/31)）。

## ⭐ Star 趨勢

[![Star History Chart](https://api.star-history.com/svg?repos=Henglie/Evihcra&type=Date)](https://www.star-history.com/#Henglie/Evihcra&Date)

## 📚 文件與授權

- [介紹文章](介绍文章.md) · [開發說明](CONTRIBUTING.md) · [壓縮率上下限數學證明](docs/BOUNDS_PROOF.md)
- 公開儲存庫：https://github.com/Henglie/Evihcra
- 作者：恒烈 / Henglie / EternalBlaze。
- 本專案採用 [Apache License 2.0](LICENSE) 授權；內建開源元件見 [NOTICE](NOTICE)。
- Copyright © 2026 Henglie.
- **新增**：輸出目錄磁碟空間預檢查（Issue #40）：CLI 提供 `--space-check warn|strict|off`（預設 `warn`）。`plan` 只在 JSON 回報空間狀態與 `warnings`，不拒絕；`create` 在已知空間不足時，`warn` 警告後可繼續（Windows 介面彈窗確認），`strict` 拒絕產生，`off` 關閉檢查。查詢失敗或空間未知不阻塞，不預留空間，真實寫入錯誤仍照原樣處理；Android 外部儲存位置（SAF）的可用空間未知。
