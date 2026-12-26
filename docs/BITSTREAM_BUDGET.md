<p align="center"><b>简体中文</b> · <a href="BOUNDS_PROOF.md">压缩率数学证明</a> · <a href="../README.md">README</a></p>

# Evihcra 位流与容器预算速查表

本文是**实现级**的固定开销速查与防腐烂对照表：把散落在 `src/core/codec.cpp`、`src/core/bloatli.cpp`、`src/core/archive.cpp`、`src/core/crypto.cpp` 中的闭式常量与字节布局汇总成表，并与可执行断言 [`tests/bounds_proof.py`](../tests/bounds_proof.py) 一一对应。

- 数学推导与最优性证明见 [`docs/BOUNDS_PROOF.md`](BOUNDS_PROOF.md)（下文称「证明」，定理编号与其一致）。
- 本文末尾的 `budget-json` 常量块由 [`tests/doc_constants_check.py`](../tests/doc_constants_check.py) 自动校验：公式算术、源码字面量、证明函数三者任一漂移都会让测试失败。
- 基准提交：`eb01bb7`（`VERSION=0.1.3`，upstream/main）。表中 `file:line` 对应该提交；源码改动后请同步更新本表与 JSON 块。

> 单位约定：`b` = bit，`B` = byte（1 B = 8 b）。「块头」指一个编码块/成员自身的表与头开销，不含被编码的原始字节。

---

## 1. 编码引擎每字节 / 每块预算总表

| 引擎 | 预算项 | 数值 | 单位 | 源码位置 | 对应证明 |
|---|---|---:|---|---|---|
| DEFLATE | 最窄动态块 `w=9` 单块头开销（含 BFINAL 与 EOB 码） | **1107** | b/块 | `codec.cpp` `Book`（`book_for(9)`）；`bounds_proof.py:30` | 定理 1 |
| DEFLATE | 窄码表序列 `w=10..15` 块头 | 1111 / 1115 / 1119 / 1379 / 1383 / 1387 | b/块 | `bounds_proof.py:30` | 定理 1 |
| DEFLATE | 最宽 `fat_book()` 块头（74 固定 + 2212 码表描述 + 15 EOB） | **2301** | b/块 | `codec.cpp:53-105`；`bounds_proof.py:52` | 定理 2 |
| DEFLATE | 单字节 fat 块总计（2301 + 15 字面量码） | **2316** | b/B | `bounds_proof.py:52` | 定理 2 |
| GZIP | 单 member 串联上限（10 头 + 2 FHCRC + 290 DEFLATE + 8 尾） | **310** | B/B | `codec.cpp:348-349` | 推论 1 |
| BZip2 | 外框固定开销（4 B `BZh9` + 6 B EOS + 4 B CRC） | **14** | B/流 | `codec.cpp:350` | 定理 3/5 |
| BZip2 | 最小块（`g=2` 张 flat 表，`406+306·g`） | **1018** | b/块 | `codec.cpp:818` | 定理 3 |
| BZip2 | flat 块长公式 | `406 + 306·g` | b/块 | `codec.cpp:818` | 定理 3 |
| BZip2 | domino 块长公式（`g=2..6`） | `420 + 6894·g` | b/块 | `codec.cpp:764,818` | 定理 5 |
| BZip2 | domino `g=6` 最大块（= 5223 B） | **41784** | b/块 | `bounds_proof.py:113` | 定理 5 |
| Bloatli | Level 0 满元块头（`2^24` 字节容量） | **123** | b/块 | 证明 §6；容量常量 `bloatli.cpp:14` | 定理 6 |
| Bloatli | 宽元块（单距离树）`BrWideBits` | **5017** | b/块 | `bloatli.cpp:17` | 定理 7 |
| Bloatli | 全距离树元块 `BrFullTreeBits`（5017−10+2672） | **7679** | b/块 | `bloatli.cpp:21` | 定理 7 |
| Bloatli | 静态词典基块 `BrDictionaryBits`（33+12+3592+2672+30） | **6339** | b/块 | `bloatli.cpp:18` | 定理 7 |
| Bloatli | 词典路径相对宽元块的固定附加 `6339−5017` | **1322** | b/块 | `bloatli.cpp:487` | 定理 7 |
| LZMA2 | 单字节重置 chunk 固定长度（6 头 + 6 range 负载） | **12** | B/chunk | `codec.cpp:343,397-440` | 定理 8 |
| LZMA2 | 单字节流上限（`12·n + 1`，末尾 1 B 结束符） | **12n+1** | B | `codec.cpp:387-389` | 定理 8 |
| XZ | 单字节独立 Stream（12+32+16+32+8+12） | **112** | B/B | `codec.cpp:347` | 定理 9 |

> 渐近比例（消除固定头尾常数后）：DEFLATE 28950%、GZIP 31000%、BZip2 522300%（单层）、Bloatli 95987.5%~96250%、LZMA2 1200%、XZ 11200%，详见证明 §2 总览表。

---

## 2. 固定布局字节分解

### 2.1 GZIP 单 member = 310 B

| 段 | 长度 | 说明 |
|---|---:|---|
| 头（`1f 8b 08 …`） | 10 B | RFC 1952 固定头 |
| `FHCRC` | 2 B | 头校验（`FHC` 标志） |
| DEFLATE fat 块 | 290 B | `ceil(2316/8)=290`（`GzipSoloDeflate`） |
| CRC32 + ISIZE | 8 B | 尾 |
| **合计** | **310 B** | `GzipSoloMember`，`codec.cpp:349` |

### 2.2 XZ 单字节独立 Stream = 112 B

| 段 | 长度 | 说明 |
|---|---:|---|
| Stream Header | 12 B | 魔数 6 + 标志 2 + CRC32 4 |
| Block Header（4 过滤器链） | 32 B | x86/PowerPC/SPARC 三级 BCJ 各带 4 B `start_offset` + LZMA2 + 显式尺寸 + CRC32 |
| 1 字节 LZMA2 数据（含对齐） | 16 B | 12 B chunk + 1 B 结束符 + 3 B 4 字节对齐填充 |
| SHA-256 块校验 | 32 B | 校验类型在流头声明（`0x0a`），每块数据后附 32 B 摘要 |
| Index | 8 B | 单记录索引 |
| Stream Footer | 12 B | CRC32 4 + 反向尺寸 4 + 魔数 2 + 标志 2 |
| **合计** | **112 B** | `XzSoloStream`，`codec.cpp:347` |

### 2.3 LZMA2 单字节 chunk = 12 B（`lzma_chunk()`，`codec.cpp:397`）

| 偏移 | 长度 | 字段 | 取值 |
|---|---:|---|---|
| `out[0]` | 1 B | control | 首块 `0xE0`（重置字典 + 新属性），后续 `0xC0`（仅状态重置） |
| `out[1..3]` | 3 B | 未压缩尺寸−1（小端） | 全 0（=1 字节） |
| `out[4]` | 1 B | 压缩尺寸−1 | `12−7=5`（负载 6 B） |
| `out[5]` | 1 B | LZMA 属性 | `0x5D`（`pb=2, lp=0, lc=3`，`(2·5+0)·9+3=93`） |
| `out[6..11]` | 6 B | range coder 负载 | 9 个等概率比特（`is_match=0` + 8 位字面量）经 5 次移位刷新，恒为 6 B |

存储型 chunk（非 fat）则是 3 B 头 `[type=1/2, size−1 高字节, 低字节]` + 原始数据，见 `write_chunks()`（`codec.cpp:470-473`）。

### 2.4 ZIP 加密开销（`archive.cpp:355-380`、`crypto.cpp:188-243`）

加密开销分两部分：**数据流增量**（`zip_crypt_overhead()`，`archive.cpp:355-363`）与 **AES 扩展字段**（`aes_extra()`，`archive.cpp:664-672`，同时写入 LFH 与 CD）。

| 方案 | 数据流增量 | 构成（salt + 2 B 校验 + 10 B HMAC 标签） | 扩展字段 | 每条目总增量 |
|---|---:|---|---:|---:|
| ZipCrypto | **+12 B** | 12 B 加密头（含 1 B 校验） | 无 | **+12 B** |
| ZIP AES-128 | **+20 B** | 8 B salt（`crypto.cpp:194-196`）+ 2 B 校验（`crypto.cpp:204-205`）+ 10 B 标签（`crypto.cpp:243`） | 11 B ×2 = 22 B | **+42 B** |
| ZIP AES-192 | **+24 B** | 12 B salt + 2 B 校验 + 10 B 标签 | 11 B ×2 = 22 B | **+46 B** |
| ZIP AES-256 | **+28 B** | 16 B salt + 2 B 校验 + 10 B 标签 | 11 B ×2 = 22 B | **+50 B** |

- WinZip AES 密钥长度 = 强度/8（16/24/32 B），salt = 密钥/2（8/12/16 B）；PBKDF2-HMAC-SHA1 1000 轮派生 `2·key + 2` B（AES 密钥 + 等长 HMAC 密钥 + 2 B 校验值，`crypto.cpp:193-205`）。强度字节 1/2/3 由 `zip_aes_strength_id()`（`archive.cpp:365-373`）写入 `0x9901` 字段。
- `0x9901` 字段 11 B = 头 ID 2 + 数据长度 2 + 厂商版本 2 + `AE` 2 + 强度 1 + 真实方法 2；**LFH 与 CD 各写一份**，故每条目额外 22 B。
- 上表「总增量」是相对**同明文、同压缩参数、无加密**且未触发 ZIP64 的单文件 ZIP。用 `--target 300` 时，规划器会按目标尺寸调整承载原始数据的编码，固定开销不会直接表现为归档尺寸差；精确差值由 `tests/bounds_proof.py` 第 8 组在 `--target 1` 下限模式断言（12/42/46/50，三档等差 4）。
- ZipCrypto 为旧式弱加密，仅为兼容旧软件保留：非 `--json` 模式向 stderr 输出 `zipcrypto_warning`，`--json` 模式在 `security_warnings` 数组返回 `"zipcrypto_weak"`（`archive.cpp:1649-1654`）。

### 2.5 7z 容器与加密

- **StartHeader = 32 B**（`make_seven()`，`archive.cpp:1094,1152-1163`）：
  - 前缀 12 B = 6 B 签名 `7z BC AF 27 1C` + 2 B 版本 `00 04` + 4 B 起始头 CRC；
  - 体 20 B = 8 B 下一头部偏移 + 8 B 下一头部长度 + 4 B 头部 CRC。
- **文件数据 AES-256**：外层 AES coder `{6, 0xF1, 7, 1}`（`archive.cpp:573`）+ 内层压缩 coder；salt 8 B + IV 16 B（`crypto.cpp:261`），CBC 模式，密文按 16 B 对齐（`crypt_size()` 对 7z 走 `align64(n,16)`，`archive.cpp:377-378`）。
- **BZip2 串联（`--layers k`，7z + BZip2，`k = 1..8`）**：Folder 依次列出 AES（如有）和 `k` 个 `{4, 2, 2}` coder，最外层在前；BindPair 为 `(i, i−1)`，CodersUnPackSize 同序，最后一项是原文件长度。第 `j` 层最大 `S_j = 5223·S_{j−1} + 14`，每多一层 Folder 多 4 B coder + 2 B BindPair + 1 个变长整数（1–9 B）。见证明推论 2。
- **头部加密（`--encrypt-header`，7z + AES-256）**：`seven_header()`（`archive.cpp:561`）序列化出的真实头部整体经 AES-256-CBC 加密（零填充至 16 B），随后追加明文 EncodedHeader 存根；StartHeader 指向存根，存根用 `pack_pos`/`pack_size` 指回密文，故无密码时 7-Zip 与 py7zr 都读不到文件名。
  - 相对明文头部的总增量 = `align16(H) − H`（0–15 B 填充）+ `51` 固定字节 + 3 个变长整数（`pack_pos`、`pack_size`、`H`，各 1–9 B）；`H` 为真实头部长度。`seven_encoded_header()` / `seven_encrypted_header_size()`（`archive.cpp:678-709`）与 `size_of()`（`archive.cpp:925-931`）共用该公式。
  - 存根固定的 51 B：`0x17`(EncodedHeader) + `0x06`(PackInfo) + `0x09` + `0x00` + `0x07`(UnpackInfo) + `0x0B`(Folder) + `0x00` + `0x0C`(CodersUnPackSize) + `0x0A`(CRC) + `0x01` + CRC 4 B + 两个 `0x00` 结束符 + 两个 `su(1)` + coder 头 `0x24` + 4 B AES ID + `su(26)` + 26 B properties（`{0x53, 0x8F}` + salt 8 + IV 16）。
  - 加密头部与成员数据流各自独立派生 salt/IV、独立做 2^19 轮 SHA-256；头部不加压缩 coder（7-Zip 自身用 LZMA+AES，但格式允许单 AES coder，7-Zip 与 py7zr 均接受）。

### 2.6 TAR 最小封装 = 2048 B

1 字节文件的最小 TAR：512 B 文件头 + 512 B 数据块（按 512 对齐）+ 1024 B 双零尾块 = **2048 B**（`archive.cpp:741-743`）。再经 BZip2 逐字节膨胀即 `2048×5223+14`，见证明 §7。

---

## 3. ZIP 容器字段表（`archive.cpp`）

| 结构 | 固定长度 | 公式 / 说明 | 源码 |
|---|---:|---|---|
| Local File Header（LFH） | **30 B** | `30 + 文件名长度 n + local_extra 长度`，后接压缩数据 | `archive.cpp:713` |
| Central Directory（CD）条目 | **46 B** | `46 + n + central_extra 长度` | `archive.cpp:715` |
| End of Central Directory（EOCD） | **22 B** | 签名 `0x06054b50` | `archive.cpp:718,1011-1017` |
| ZIP64 EOCD Record | **56 B** | 签名 `0x06064b50`；4+8+2+2+4+4+8+8+8+8 | `archive.cpp:995-1003` |
| ZIP64 EOCD Locator | **20 B** | 签名 `0x07064b50`；4+4+8+4 | `archive.cpp:1004-1007` |
| ZIP64 尾部合计 | **98 B** | `56 + 20 + 22`（`layout.large ? 98 : 22`） | `archive.cpp:718` |
| ZIP64 extra（LFH） | **20 B** | 4 B 头（ID 2 + 长度 2）+ 16 B 字段（未压缩 8 + 压缩 8） | `archive.cpp:651-679` |
| ZIP64 extra（CD） | `4 + 8k` B | `k=1..3` 个 8 B 字段（尺寸 / 压缩尺寸 / 偏移，按需出现） | `archive.cpp:681-688` |

**ZIP64 触发条件**（`archive.cpp:673-674,707,717`）：成员数 `≥ 65535`，或任一尺寸/偏移 `≥ 2^32`（`Zip32 = 0xffffffff`）。AES 扩展字段与 ZIP64 extra 可共存于同一 extra 区。

---

## 4. 与可执行验证的对应关系

| 本文数字 | 可执行断言 |
|---|---|
| DEFLATE 1107 / 2301 / 2316、BZip2 3315 / 6893 / 420+6894·6 | `tests/bounds_proof.py::verify_deflate_identities`、`verify_bzip2_domino_optimality` |
| 310 / 112 / 12n+1 / 1018 / 5223·n+14 / 7679 / 7700 等端到端尺寸 | `tests/bounds_proof.py` 13 个 `check_case`（真实生成归档并逐字节比对） |
| 7z 两层 BZip2 串联 `5223·(5223·n+14)+14` 与 Folder 字段 | `tests/bounds_proof.py` 第 10 块 |
| 本文 JSON 常量块 | `tests/doc_constants_check.py`（公式算术 + 源码正则 + 证明函数） |

本地复现：

```sh
# 纯静态：校验本文常量块与源码/公式/证明一致，无需编译
python3 tests/doc_constants_check.py --report evidence/doc-constants.json

# 端到端：需要已编译的 evihcra-cli（CI 构建目录为 build/bloatli）
python3 tests/bounds_proof.py --exe build/bloatli/evihcra-cli --report evidence/bounds.json
```

---

## 5. 机器可读常量块（由测试解析，请勿手改）

> 每个条目 `value` 必须等于 `formula`（若给出）的算术结果，且 `pattern` 必须在 `source` 指向的文件中命中；`proof` 条目直接调用 `bounds_proof.py` 的纯函数。

```budget-json
{
  "version": 1,
  "base_commit": "eb01bb7",
  "entries": [
    {"id": "lzma_chunk_bytes", "value": 12, "unit": "B", "source": "src/core/codec.cpp:343", "pattern": "LzmaChunk = 12", "formula": null, "note": "6 B 头 + 6 B range 负载"},
    {"id": "lzma_properties", "value": 93, "unit": "0x5D", "source": "src/core/codec.cpp:344", "pattern": "LzmaProperties =", "formula": "(2*5+0)*9+3", "note": "pb=2 lp=0 lc=3"},
    {"id": "xz_solo_stream", "value": 112, "unit": "B", "source": "src/core/codec.cpp:347", "pattern": "XzSoloStream = 112", "formula": "12+32+16+32+8+12", "note": "12 hdr + 32 bh + 16 lzma2 + 32 sha256 + 8 idx + 12 ftr"},
    {"id": "gzip_solo_deflate", "value": 290, "unit": "B", "source": "src/core/codec.cpp:348", "pattern": "GzipSoloDeflate = 290", "formula": null, "note": "ceil(2316/8)"},
    {"id": "gzip_solo_member", "value": 310, "unit": "B", "source": "src/core/codec.cpp:349", "pattern": "GzipSoloMember = 310", "formula": "10+2+290+8", "note": "10 hdr + 2 fhcrc + 290 deflate + 8 crc/isize"},
    {"id": "bzip2_framing", "value": 14, "unit": "B", "source": "src/core/codec.cpp:350", "pattern": "Bzip2Framing = 14", "formula": null, "note": "4 BZh9 + 6 EOS + 4 CRC"},
    {"id": "bzip2_domino_base", "value": 420, "unit": "b", "source": "src/core/codec.cpp:818", "pattern": "420u.*6894u.*g", "formula": null, "note": "domino 块基础位长"},
    {"id": "bzip2_domino_per_group", "value": 6894, "unit": "b/g", "source": "src/core/codec.cpp:818", "pattern": "6894u.*g", "formula": null, "note": "每张 domino 码表组"},
    {"id": "bzip2_flat_base", "value": 406, "unit": "b", "source": "src/core/codec.cpp:818", "pattern": "406u.*306u.*g", "formula": null, "note": "flat 块基础位长"},
    {"id": "bzip2_flat_per_group", "value": 306, "unit": "b/g", "source": "src/core/codec.cpp:818", "pattern": "306u.*g", "formula": null, "note": "每张 flat 码表组"},
    {"id": "bzip2_domino_g6_bits", "value": 41784, "unit": "b", "source": "tests/bounds_proof.py:113", "pattern": "420.*6894.*6 == 41784", "formula": "420+6894*6", "note": "g=6 最大块 = 5223 B"},
    {"id": "deflate_fat_overhead", "value": 2301, "unit": "b", "source": "tests/bounds_proof.py:52", "pattern": "fat_overhead == 2301", "formula": "74+2212+15", "note": "fat_book 块头（含 EOB 码）"},
    {"id": "deflate_fat_byte_bits", "value": 2316, "unit": "b/B", "source": "tests/bounds_proof.py:52", "pattern": "fat_overhead.*15 == 2316", "formula": "74+2212+15+15", "note": "2301 块头 + 15 字面量码"},
    {"id": "deflate_lean_w9_overhead", "value": 1107, "unit": "b", "source": "tests/bounds_proof.py:30", "pattern": "9: 1107", "formula": null, "note": "最窄动态块 w=9"},
    {"id": "br_max_block", "value": 16777216, "unit": "B", "source": "src/core/bloatli.cpp:14", "pattern": "BrMaxBlock = 1u", "formula": "1 << 24", "note": "最大紧凑元块容量"},
    {"id": "br_wide_bits", "value": 5017, "unit": "b", "source": "src/core/bloatli.cpp:17", "pattern": "BrWideBits = 5017", "formula": "33+1352+3592+10+30", "note": "33 帧 + 1352 字面量树 + 3592 命令树 + 10 单距离树 + 30 执行码"},
    {"id": "br_dictionary_bits", "value": 6339, "unit": "b", "source": "src/core/bloatli.cpp:18", "pattern": "BrDictionaryBits = 33.*2672.*30", "formula": "33+12+3592+2672+30", "note": "静态词典基块"},
    {"id": "br_full_literal_tree_bits", "value": 1352, "unit": "b", "source": "src/core/bloatli.cpp:19", "pattern": "BrFullLiteralTreeBits = 72", "formula": "72+5*256", "note": "72 头 + 256 个 5 位码长"},
    {"id": "br_full_tree_bits", "value": 7679, "unit": "b", "source": "src/core/bloatli.cpp:21", "pattern": "BrFullTreeBits = BrWideBits - 10", "formula": "5017-10+2672", "note": "全距离树替换 10 位单距离描述"},
    {"id": "br_dictionary_fixed_extra", "value": 1322, "unit": "b", "source": "src/core/bloatli.cpp:487", "pattern": "BrDictionaryBits - BrWideBits", "formula": "6339-5017", "note": "词典引用相对宽元块的固定附加"},
    {"id": "zip_lfh_fixed", "value": 30, "unit": "B", "source": "src/core/archive.cpp:713", "pattern": "30.*m.name.size", "formula": null, "note": "LFH 固定部分，另加文件名与 local_extra"},
    {"id": "zip_cd_fixed", "value": 46, "unit": "B", "source": "src/core/archive.cpp:715", "pattern": "46.*m.name.size", "formula": null, "note": "CD 条目固定部分，另加文件名与 central_extra"},
    {"id": "zip_eocd", "value": 22, "unit": "B", "source": "src/core/archive.cpp:718", "pattern": "layout.large.*98 : 22", "formula": null, "note": "普通 EOCD"},
    {"id": "zip_eocd_zip64_total", "value": 98, "unit": "B", "source": "src/core/archive.cpp:718", "pattern": "layout.large.*98 : 22", "formula": "56+20+22", "note": "ZIP64 尾部 = record + locator + EOCD"},
    {"id": "zip64_eocd_record", "value": 56, "unit": "B", "source": "src/core/archive.cpp:995", "pattern": "0x06064b50", "formula": "4+8+2+2+4+4+8+8+8+8", "note": "ZIP64 EOCD Record 签名 0x06064b50"},
    {"id": "zip64_eocd_locator", "value": 20, "unit": "B", "source": "src/core/archive.cpp:1004", "pattern": "0x07064b50", "formula": "4+4+8+4", "note": "ZIP64 EOCD Locator 签名 0x07064b50"},
    {"id": "zip_crypto_header", "value": 12, "unit": "B", "source": "src/core/archive.cpp:362", "pattern": "return 28;\\s*return 12;", "formula": null, "note": "ZipCrypto 12 B 加密头（zip_crypt_overhead 默认分支）"},
    {"id": "zip_aes128_overhead", "value": 20, "unit": "B", "source": "src/core/archive.cpp:357", "pattern": "return 20;", "formula": "8+2+10", "note": "AES-128 数据流开销：8 salt + 2 校验 + 10 HMAC"},
    {"id": "zip_aes192_overhead", "value": 24, "unit": "B", "source": "src/core/archive.cpp:359", "pattern": "return 24;", "formula": "12+2+10", "note": "AES-192 数据流开销：12 salt + 2 校验 + 10 HMAC"},
    {"id": "zip_aes256_overhead", "value": 28, "unit": "B", "source": "src/core/archive.cpp:361", "pattern": "return 28;", "formula": "16+2+10", "note": "AES-256 数据流开销：16 salt + 2 校验 + 10 HMAC"},
    {"id": "zip_aes_extra_field", "value": 11, "unit": "B", "source": "src/core/archive.cpp:664", "pattern": "0x9901", "formula": "2+2+2+2+1+2", "note": "AES 扩展字段 0x9901，LFH 与 CD 各写一份（每条目 22 B）"},
    {"id": "seven_start_header", "value": 32, "unit": "B", "source": "src/core/archive.cpp:1095", "pattern": "Bytes.32.", "formula": "12+20", "note": "7z StartHeader 占位 32 B"},
    {"id": "seven_start_prefix", "value": 12, "unit": "B", "source": "src/core/archive.cpp:1157", "pattern": "0xbc, 0xaf, 0x27, 0x1c", "formula": "8+4", "note": "6 签名 + 2 版本 + 4 起始头 CRC"},
    {"id": "seven_start_body", "value": 20, "unit": "B", "source": "src/core/archive.cpp:1154", "pattern": "le.start, next_offset, 8.", "formula": "8+8+4", "note": "偏移 + 长度 + 头部 CRC"},
    {"id": "seven_encoded_header_stub", "value": 51, "unit": "B", "source": "src/core/archive.cpp:678", "pattern": "0x17, 0x06", "formula": null, "note": "头部加密的明文存根固定字节；另加 pack_pos/pack_size/H 三个变长整数"},
    {"id": "seven_header_aes_block", "value": 16, "unit": "B", "source": "src/core/archive.cpp:705", "pattern": "align64.header_size, 16.", "formula": null, "note": "加密头部按 AES CBC 16 B 块零填充"},
    {"id": "seven_aes_salt", "value": 8, "unit": "B", "source": "src/core/crypto.cpp:254", "pattern": "salt = random_bytes.8.", "formula": null, "note": "7z AES salt"},
    {"id": "seven_aes_iv", "value": 16, "unit": "B", "source": "src/core/crypto.cpp:254", "pattern": "iv = random_bytes.16.", "formula": null, "note": "7z AES CBC IV"},
    {"id": "zip_aes_salt", "value": 16, "unit": "B", "source": "src/core/crypto.cpp:194", "pattern": "salt_len = key_len / 2", "formula": "32//2", "note": "salt = key_len/2；AES-256 key=32 B 故 salt=16 B（128/192 档为 8/12 B）"},
    {"id": "zip_aes_derived", "value": 66, "unit": "B", "source": "src/core/crypto.cpp:195", "pattern": "derived_len = static_cast<std::uint32_t>\\(2 \\* key_len \\+ 2\\)", "formula": "2*32+2", "note": "PBKDF2 派生长度 = 2*key + 2（AES key + HMAC key + 2 校验）；AES-256 为 66，128/192 为 34/50"},
    {"id": "zip_aes_verify", "value": 2, "unit": "B", "source": "src/core/crypto.cpp:204", "pattern": "keys.data\\[2 \\* key_len\\]", "formula": null, "note": "派生缓冲末 2 B 校验值，偏移 2*key_len 与 +1"},
    {"id": "zip_aes_hmac_tag", "value": 10, "unit": "B", "source": "src/core/crypto.cpp:243", "pattern": "tag, 10", "formula": null, "note": "HMAC-SHA1 截断标签"},
    {"id": "tar_min_archive", "value": 2048, "unit": "B", "source": "src/core/archive.cpp:741", "pattern": "size = 1024", "formula": "1024+512+512", "note": "双零尾块 + 头 + 对齐数据"},
    {"id": "proof_deflate_identities", "value": 1, "unit": "proof", "source": "tests/bounds_proof.py", "pattern": null, "formula": null, "proof": "verify_deflate_identities", "note": "DEFLATE Kraft/开销恒等式"},
    {"id": "proof_bzip2_domino", "value": 1, "unit": "proof", "source": "tests/bounds_proof.py", "pattern": null, "formula": null, "proof": "verify_bzip2_domino_optimality", "note": "BZip2 258 符号 domino 全局最优 DP"}
  ]
}
```
