# 更新日志

## 未发布

### 新增

- ZIP 加密提供 AES-128 / AES-192 / AES-256 三档（`--encryption aes128|aes192|aes256`）：显式选择 AES-256 时的布局和尺寸不变，未指定加密时仍不加密。对同一压缩参数下、不涉及 ZIP64 的单文件，三档相对未加密的总开销为 42/46/50 B（含 salt、校验、认证及扩展字段）。
- ZipCrypto 保留为兼容选项：非 `--json` 模式向 stderr 输出弱加密警告，`--json` 模式在 `security_warnings` 数组返回 `zipcrypto_weak`；`formats` 能力 JSON、`--help` 枚举，以及 Windows / macOS / Android 界面的加密选择器同步三档。
- 测试：interop 增加 AES-128 / AES-192 的 7-Zip 独立解密与错误密码拒绝矩阵；bounds_proof 新增 `--target 1` 下限模式加密尺寸差值断言（ZipCrypto +12、AES-128/192/256 +42/46/50，三档等差 4）；doc_constants 同步参数化后的常量锚点。
- 开发工具：`tools/corpus_gen.py` 用固定内容的夹具生成空文件、Unicode 目录、ZIP64、多流和加密等归档边界样本，支持 smoke / standard / full 三档。清单记录实际尺寸、SHA-256 和独立解码结果；`--fresh` 在子目录中生成新一次结果，`--check` 离线复验，缺少解码器时报告未完成并返回非零。加密样本仍使用随机 salt / IV。
- 7z 支持加密文件名（Issue #28）：新增 `--encrypt-header`（仅 7z + AES-256，默认关闭，现有输出不变），把序列化头部用独立 salt/IV 的 AES-256-CBC 加密后写入数据流之后，再以 51 字节明文 EncodedHeader 存根（单 AES coder `{6,F1,7,1}`、CodersUnPackSize = 真实头部长度、CRC32 覆盖明文头部）指向它；无密码时成员名不可见，7-Zip 16.02 与 py7zr 1.1.4 双解码验证通过。长度增量闭式可算：`(align16(H) − H) + 51 + varint(pack_pos) + varint(pack_size) + varint(H)`，`--json` 新增 `header_encryption` 字段，`formats` 能力 JSON 声明 `header_encryption: ["7z"]`；Windows / macOS / Android 界面新增「加密文件名」复选框（仅 7z + AES-256 可见），九语言 README 与预算文档同步。
- 测试：interop 增加头部加密的 7-Zip 独立列举/解压与错误密码拒绝用例；bounds_proof 新增第 9 块头部加密存根逐字段断言（存根布局、pack 位置、对齐长度、长度增量与成员名不泄漏）；doc_constants 同步加密头部常量锚点。
- 7z 支持多层 BZip2 串联：新增 `--layers 1..8`（仅 7z + BZip2，默认 1，现有输出不变），在一个 Folder 里用 BindPair 串联多个 BZip2 coder，每层把内层的完整码流再编码一遍，上限由 5223 倍变为 `5223^k` 倍（1 字节两层最大约 27.4 MB，三层约 142.9 GB，生成前请先 `plan`）。目标比例/体积、`--pure`、AES-256 与加密文件名均可叠加；写入保持流式。`--json` 新增 `layers`，`formats` 声明 `layers: ["7z"]`。7-Zip 与 WinRAR 可直接还原；Windows 自带的 tar（libarchive）打不开串联归档。
- 测试：core 覆盖层数边界、逐层尺寸与跨层目标无断档；interop 增加串联的 7-Zip 还原（含 AES 与加密文件名）；bounds_proof 新增第 10 块。

### 修复

- Windows 在 ZIP、7z 间切换时按加密方式保留选项，不会把 AES-256 切成 AES-128；新格式不支持原方式时清空加密选择及密码。
- Windows CI 使用版本及 SHA-256 固定的 Google Brotli 运行交叉解码，不再依赖 runner 的预装版本。
- 修复 `--encrypt-header` 在数据区长度跨过 varint 宽度边界（约 128 / 16384 字节）时 `size_of()` 多预测 1 字节、生成报 `Internal size check failed` 的问题：存根 pack_pos 统一以 byte 32 为原点（与写入端 `header_start - 32` 一致），interop 增加 80–16384 字节边界扫描回归。
- 修复 Windows 界面新增「加密文件名」复选框时控件 ID 挤占 Preview/Create/Cancel 等稳定 ID（GUI 冒烟测试硬编码 ID）、以及勾选后旧预览未清除的问题。
- 调整 Windows 默认窗口高度，避免启用 7z AES-256 时遮住「打开目录」按钮；GUI 冒烟测试覆盖勾选后清空预览及独立解压。
- 九语言 README 中「文件名仍可见」统一改为「默认可见」，并指向 `--encrypt-header`。

## 0.1.4

### 新增

- 支持 DEFLATE 混合宽度普通块与 15-bit fat block 的规划与编码（Issue #20）：在目标比例仍有误差时，于 9–14 位基础宽度上叠加 15 位最宽表头块，仅在误差严格更小时替换原方案。
- 新增压缩率上下限数学证明文档（中英双语）与可执行验证脚本 `tests/bounds_proof.py`（感谢 @0jiyejia0，PR #22）。
- 新增实现侧位流与容器预算速查表 `docs/BITSTREAM_BUDGET.md` 与常量一致性测试 `tests/doc_constants_check.py`，把文档常量与源码、公式、证明三者绑定防腐烂（感谢 @siquxhe，PR #33）。
- 新增繁体中文 README（感谢 @0w0d，PR #30）。

### 优化

- 三平台 CI 矩阵在 `ctest` 之外接入独立解码器互通、八语言本地化、0.1.1 回归与 Google Brotli 交叉校验，并按平台留存证据（感谢 @siquxhe，PR #32）。
- 补充 ZIP / OPC 输入兼容性回归：DEFLATE 三种块类型、Data Descriptor、ZIP64 组合占位与 Central Directory 顺序独立性（感谢 @takomitkm，PR #26 / #27）。
- 九语言 README 增补网页版下游项目 `Evihcra-web`（@xinaovo，Issue #31）社区致谢。

### 修复

- 修复 `README_ZH_TW.md` 已跟踪但未登记进发行清单，导致 `tools/distribution.py` 报 `.gitignore drift` 且该文件被判为未分类的问题。

### 已知限制

- RAR 编码仍在独立开源研究中，暂不提供 RAR 创建，也不调用外部 WinRAR。
- Windows ARM64 与 Android ARM 架构已完成构建，尚未完成目标真机验收；带数字签名或 ZIP 加密的 Office 文档暂不支持重编码。
- 7z 加密文件名（加密头）尚未实现，见 Issue #28。

## 0.1.3

### 新增

- 支持按目标字节大小规划与生成归档（感谢 @bupt-lxc，PR #18）：支持无单位 / `B`、十进制 `KB`–`TB` 及二进制 `K`/`KiB`–`T`/`TiB`。
- CLI 新增 `--target-size` 与 `--size-tolerance` 参数，并在 `--json` 输出中增加 `target_bytes` / `error_bytes` 字段。
- Windows / macOS / Android 界面新增目标单位切换控件及八语言文案，支持在 `%` 与字节单位间独立保留输入。
- 新增归档修改时间模式支持（Issue #11）：支持保留源文件时间（默认）、当前时间、自定义时间与固定 `1980-01-01`，覆盖 ZIP / Office OPC / 7z / GZIP / TAR、CLI `--mtime` 与三端界面。

### 优化

- 提升 Bloatli 11 级膨胀上限（感谢 @maxinglo，PR #8）：比较窗口与词典引用的最大位开销，并在必要时写出独立流结束标志。
- 八语言 README 增补下游五端原生 UI 移植版 `evihcra-bern`（@MCDFsteve，Issue #15）社区致谢。
- 打包核验新增 Android APK `versionName` 一致性检查，避免发行包混入旧版 APK（Issue #17）。

### 修复

- 修复 Windows 切换 DOCX / XLSX / PPTX 格式时重复追加文件后缀的问题，并统一支持大小写与 TAR 复合后缀替换（Issue #14）。
- 修复 7z 目录元数据格式：去除目录名尾部 `/`，按标准写入 EmptyStream 与目录属性，兼容 `py7zr` 等读取器（感谢 @huiihao，PR #9）。
- 修复旧版 Windows SDK 在 `NOMINMAX` 下的 GDI+ 编译问题，并在 Windows CI 补充 MSVC 原生 GUI 构建检查（感谢 @Tpwalk1145，PR #12）。
- 修复 CLI 参数边界：`--` 后的文件名及选项值不再误触发 `--lang` / `--json`，补齐 `.gzip` 后缀自动识别。
- 修复 Office 重编码容错：拒绝不完整 DEFLATE 哈夫曼树，并校验压缩目录条目的结束位置与 CRC。

### 已知限制

- RAR 编码仍在独立开源研究中，暂不提供 RAR 创建，也不调用外部 WinRAR。
- Windows ARM64 与 Android ARM 架构已完成构建，尚未完成目标真机验收；带数字签名或 ZIP 加密的 Office 文档暂不支持重编码。

## 0.1.2

### 新增

- 新增 BZip2 编码（ZIP Method 12 / 7z `04 02 02` / `bz2` / `tar.bz2`），原始流约 522300%（感谢 @Hansen0223，PR #6）。
- 新增 XZ 多 Stream 4 过滤器链（约 11200%）与 GZIP 多 Member 膨胀（约 31000%）。
- 新增 Bloatli 膨胀编码（`.br` / `.tar.br`，0–11 级、默认 11 级，实测单层约 96156%）与 Linux 桌面打开器（感谢 @Sidler4Hare，PR #7）。
- 启动时自动适配系统语言，未知语言默认英文，已保存偏好优先。

### 优化

- 旧模板可达范围内的目标比例产物与 0.1.1 逐字节一致。
- CLI `--json` 的 `streams` 字段新增 `xz_streams`、`gzip_members` 与 Bloatli 等级信息。

## 0.1.1

### 新增

- 接入原生 macOS AppKit 界面与 Universal 构建工作流（感谢 @mitian233，PR #1）。
- 新增 Android Compose Material 3 + JNI 三架构测试包（Android 7.0+，arm64-v8a / armeabi-v7a / x86_64）。
- 新增 DOCX / XLSX / PPTX 内部 ZIP 流式重编码，保持原文档格式可直接打开。
- 新增日、韩、法、俄、阿、土语言，共八语言支持，阿拉伯语提供 RTL 布局。

### 优化

- Windows GUI 与 CLI 合并为单个 `Evihcra.exe`。
- 改进 DEFLATE 相邻合法码表组合与多文件整体误差回收，提升目标比例精度。
- 明确 33100% 为原始 DEFLATE 流的旧粗上界，并补充极限流分段解码与截断检测。

### 修复

- Android 原子提交改用 `renameat2(RENAME_NOREPLACE)`，适配沙盒禁止硬链接策略且不覆盖既有产物。

## 0.1.0

### 新增

- 发布 C++17 共享核心、Win32 + GDI+ 原生 Windows 界面与 JSON 命令行工具。
- 支持 ZIP、7z（DEFLATE / LZMA2）、gzip、zlib、XZ 及对应 TAR 组合格式，支持 ZIP AES-256 / ZipCrypto 与 7z AES-256 加密。
- 支持分块流式读写与自动 ZIP64，取消默认输入/输出大小、成员数与块数上限。
- 支持中英双语、浅色/深色/跟随系统主题、主题色持久化、单页关于窗口与随包实验文件。
