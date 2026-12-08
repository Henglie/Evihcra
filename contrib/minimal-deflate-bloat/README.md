# 最小 DEFLATE 膨胀参考实现

这是一个**单文件、自包含**的参考实现，用最少的代码演示 Evihcra 的核心思路：

> 膨胀来自**极其低效但完全符合 RFC1951 的 DEFLATE 编码**，而不是填充无效数据。

它**不是** Evihcra 的替代品：主项目拥有完整的规划器、ZIP64、TAR、加密、Brotli 与多平台 GUI/CLI；这里只保留"最宽动态 Huffman 表头 + 每字节 15-bit 字面量码"这一条最小路径，便于快速理解原理或做原型验证。

## 特点

- 单个 `bomb.cpp`，除 `zlib` 外零依赖，不依赖 CMake / Gradle / 加密库。
- 产物是**标准 ZIP**（method=8 DEFLATE），`unzip` / `7z` / WinRAR / Python `zipfile` / Java `java.util.zip` 均可直接解压出原文件，**逐字节一致**，不需要任何特定工具。
- 两档预设：Plus ≈ 500%、Max ≈ 10000%，倍率带 ±5% 抖动（大致满足，不精确）。
- 可选 JNI 入口（`-DANDROID` 时编译）与本地 CLI 入口。

## 原理

1. 每个 Huffman 块使用"最宽动态表头"：286 个字面量/长度码长、30 个距离码长、19 个 code-length code 全部按最宽码长写出，块结束符为 15-bit，单个表头约 2301 bit；
2. 每个源字节用一个 15-bit 字面量码编码；
3. 由目标体积反解块数 `k = round((target_bits - D*15) / overhead)`，控制每块装入的字节数以达到目标倍率；
4. 目标体积叠加 ±5% 抖动，因此倍率只是大致达到而非精确值。

## 编译与运行

```sh
# CLI
g++ -O2 -std=c++17 -o bomb bomb.cpp -lz
./bomb <源文件> <输出.zip> 5      # Plus ≈ 500%
./bomb <源文件> <输出.zip> 100    # Max ≈ 10000%

# 标准解压（任何工具均可）
unzip -t <输出.zip>
unzip -o <输出.zip> -d out/
cmp <源文件> out/<源文件名>       # 逐字节一致
```

## 实测

| 档位 | 目标 | 实测倍率 | 备注 |
|---|---|---|---|
| Plus | 500% | 约 483%–522% | ±5% 抖动 |
| Max | 10000% | 约 10400% | 约 100 KB 源，0.01 s |

解压验证：`unzip`、Python `zipfile.testzip()`、Java `jar xf` 三种实现均还原出与原文件逐字节一致的内容。

## 说明

- 本目录为社区参考示例，未改动主项目任何源码、版本或构建配置。
- 是否纳入 `distribution/manifest.json` 的公开白名单，由维护者决定。
