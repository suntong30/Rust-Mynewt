# M0 基准与工具链

本文件记录 M0/M1 时的产物与目录。M2 至 M6 沿用同一上游 SHA 和工具链。M3 从独立的原 C 构建实测任务、时钟、callout 和 TIMER0 事件顺序。M4 在 `.work/m4/c` 构建同一基准，另用共享 C IPC 程序测量争用下的优先级、超时、所有权交接和中断投递。M5 在 `.work/m5/c` 用同一组 C 宏、确定性数据与固定种子记录内存池、包链和 msys 行为。mbuf 衍生自 FreeBSD，Rust 文件保留原 BSD-3-Clause 版权与许可，工程沿用 Apache-2.0 及上游第三方条款。[mbuf 版权声明](../rust/src/mbuf.rs) · [上游附带许可](../LICENSE) · [当前构建入口](../README.md) · [各阶段进度](PROGRESS.md)

M6 在 `.work/m6/c` 和 `.work/m6/rust` 重新构建同一应用、BSP 与有效 syscfg。新增的 C 回归包检查初始化后的内核、设备、Sanity、1 MHz 定时器和 Cortex-M4 异常。在普通 ARM 配置中，原版 `kernel/os` 有 25 个对象，候选保留 2 个汇编对象。与 M5 共用的 12 个 ARM 基线目标逐个比较载入镜像，SHA-256 全部相同。原始依赖 SHA 和运行工具仍由以下清单锁定。[跨阶段基线镜像散列](../artifacts/m6/baseline-continuity.json) · [本阶段工具与源码哈希](../artifacts/m6/toolchain.json) · [源文件和最终符号](../artifacts/m6/residual-sources.json) · [硬件与配置边界](M6-AUDIT.md)

M7 单独固定 NimBLE 与 TinyCBOR，两个工程视图均使用原 C bleprph 和相同的 PCA10056 BSP 配置。NimBLE 使用 Apache-2.0 并随上游保留 LICENSE/NOTICE，TinyCBOR 使用 MIT；两者以干净 Git checkout 参与构建。管理协议使用固定 Core 中的 mcumgr 包。可选物理 Linux 对端依赖 Bleak（MIT）和 cbor2（MIT）。[M7 输入与提交](../artifacts/m7/inputs.json) · [NimBLE 许可](https://github.com/apache/mynewt-nimble/blob/8668ce592e761705611c8efce146e59cd8875acf/LICENSE) · [TinyCBOR 许可](https://github.com/intel/tinycbor/blob/76d7a29cead0f8c1c72a6b4fb2ecbc8a9885ed89/LICENSE) · [M7 报告](M7-REPORT.md)

可选 WAMR 包只在依赖它的应用中构建。固定版本 `WAMR-2.4.6` 的 SHA 为 `0fa421193212b3fb45c7f59ec53662cc2851fcc7`，CMake 3.16.3 和 Ninja 1.10.0 使用相同的 Mynewt 工具链构建解释器。宿主保持上面指定的 Mynewt Core SHA。[移植及许可证](WAMR.md) · [依赖锁](../dependencies.json)

## 源码身份

选定基准为 Apache Mynewt Core `5501b24b427b9893a119c695050ca0d6689be9a9`，Git tree 为 `28c5ac241fd5bb569fb680178e317bfb20c0d2f8`。BSP 为 `@apache-mynewt-core/hw/bsp/nordic_pca10056`。构建入口校验 Git 顶层目录、origin、HEAD 和工作树状态。审计还核对 syscfg 中的 Core SHA、内核源码的真实路径，以及从实际对象到 Newt 归档成员的内容一致性。[固定源码](https://github.com/apache/mynewt-core/tree/5501b24b427b9893a119c695050ca0d6689be9a9) · [机器可读来源证明](../artifacts/toolchain.json)

| 依赖 | 固定 Git 提交 | 用途和许可 |
|---|---|---|
| Apache Mynewt Core | `5501b24b427b9893a119c695050ca0d6689be9a9` | 内核、HAL、BSP、启动、libc 包。Apache-2.0，包含带独立声明的第三方代码。 |
| Apache Mynewt Blinky 1.15.0 | `f452aa962e5541404e21d41d5887df854e4dd2a8` | 官方模板的整个 `apps/blinky` 包。Core 中的 `apps/rust_blinky` 是单独示例。Apache-2.0。 |
| Apache Newt 1.16.0-dev | `dd1194d9db76b640ce2093281433f03c475e3363` | 构建工具。Apache-2.0。Go 模块由该提交的 go.mod、go.sum 锁定。 |
| Nordic nrfx v4.5.0 | `1b7bedb5c7f379a3ec3ece851796e94d7e5d0b2c` | Nordic SDK 与设备头，BSD-3-Clause，保留文件级声明。 |
| Arm CMSIS_5 5.9.0 | `2b7495b8535bdcb306dac29b9ded4cfb679d7e5c` | CMSIS-Core 头，Apache-2.0。 |
| MCUboot v2.5.0 | `725d63c9d5bc1bb572d802e7a768daf504186daf` | 镜像头包依赖 bootutil 和 flash map 后端。Apache-2.0。此阶段构建应用 ELF。 |
| Mbed TLS v3.6.7 | `068ff080b369adfac81509f9b57b2afabaf82dc5` | 已解析 SDK 的加密库，选用 Apache-2.0。上游同时提供 GPL-2.0-or-later 选项。 |

nrfx、CMSIS 和 Mbed TLS 的版本源自 Core 对应 SDK 包的 `repository.*` 声明。MCUboot 的版本对应 Core 所请求的 `0-latest` 在此次解析时的固定提交。工程只准备这些目标实际使用的仓库。NimBLE 和 mcumgr 没有进入解析或链接。工程通过逐 SHA 拉取和校验准备源码，所有构建脚本均绕开浮动升级入口。[依赖锁](../dependencies.json) · [Newt 工程](../project.yml)

Core 的 LICENSE 收录了 baselibc、klibc、tinyprintf 和 BSD intrusive queue 的声明。Cortex-M4 两个汇编文件保有 Keil/ARM 的 BSD 风格许可。Rust 工具链与核心库使用相应的 MIT/Apache-2.0 许可，bindgen 使用 BSD-3-Clause。工具侧 Go 使用 BSD 风格许可，GNU 工具链适用其 GPL 及相应运行库例外，Universal Ctags 使用 GPL-2.0-or-later，Jansson 使用 MIT。Renode 使用 MIT，下载包保留 `licenses/` 下各组件声明。构建工具的许可证与固件组成分别记录。[Core LICENSE](../LICENSE) · [Apache NOTICE](../NOTICE) · [Rust bindgen 许可](https://github.com/rust-lang/rust-bindgen/blob/v0.71.1/LICENSE)

## 可复现环境

实测主机为 Ubuntu 20.04.6 LTS、x86_64。项目在本地安装稳定版 rustc 1.86.0（`05f9846f893b09a1be1fc8560e33fc3c815cfecb`，LLVM 19.1.7）、Cargo 1.86.0、bindgen-cli 0.71.1 和 Go 1.25.5。Newt 二进制中嵌入工具 Git SHA，go build info 另记同一 revision 和依赖校验和。[工具版本锁](../toolchain.lock.json) · [版本、路径与包清单](../artifacts/toolchain.json)

ARM GCC 为 9.2.1 20191025（Ubuntu `15:9-2019-q4-0ubuntu1`），交叉 GNU ld 为 2.34（`2.34-4ubuntu1+13ubuntu1`）。主机 GCC 为 9.4.0，主机 GCC 实际选择 GNU ld 2.36.1。通过 `gcc -Wl,--version` 分别核验。libclang 为 Ubuntu 10.0.0。Rust、Go、Renode 及索引工具的引导分发由版本、SHA-256 和源码锁约束。[准备脚本](../scripts/setup-tools.py) · [环境检查](../scripts/doctor.py)

Newt 1.15.0 的试构建在 NRF 与 native 都遇到 HAL 的 token-paste 编译错误。该工具把数字 ID 写成 `(0)`。Core 的 `HAL_FLASH_DEV` 要求裸数字，以生成设备名。选定 Newt 含上游提交 `fcd7d41`，生成的 `MYNEWT_VAL_MCU_FLASH_ID` 为 `0`。保留了这次失败和随后通过的完整日志。[Newt 上游修复](https://github.com/apache/mynewt-newt/commit/fcd7d41) · [首次 Blinky 编译日志](../artifacts/logs/newt-1.15-blinky-failure.log)

## 两条构建路径

基线和候选复用只读使用的同一份干净上游源码。各自有独立 Newt 工程根、bin、generated、Cargo 输出和链接 map。官方 C Blinky 从固定模板直接映射。两边的 smoke 包映射到同一个本地 C 源码目录。Newt 的本地工程视图没有独立提交，项目自身按文件 SHA-256 记录检查点，依赖按 Git tree 记录。构建脚本阻止 Git 把外层目录的提交当作本工程版本。[工作区准备](../scripts/common.py) · [本地源码散列](../artifacts/toolchain.json)

| 目标 | 架构与 profile | 实际编译单元 | 内核包对象 |
|---|---|---:|---:|
| blinky | PCA10056，debug | 255 | 25 |
| smoke | PCA10056，debug | 247 | 25 |
| smoke-opt | PCA10056，optimized | 247 | 25 |
| smoke-native | Linux x86-64，debug | 174 | 23 |
| 上游 kernel/os/selftest | Linux x86-64，debug | 218 | 23 |

清单追溯最终链接命令中的归档、对象和 Newt 的 `.list` 响应文件，再读取 GCC 每个对象的 `.o.cmd`。CMSIS 的贡献主要是头文件。Newt 的编译数据库在增量构建时仅列出部分命令。源码清单保留归档中的条件空对象，也标出 map 中实际驻留的符号。[编译清单](../artifacts/compiled-sources.json) · [内核清单](MODULES.md)

## 目标 ABI 与有效配置

PCA10056 GCC 使用 `-mcpu=cortex-m4 -mthumb -mthumb-interwork`，debug 为 `-Og`，optimized 为 `-Os`。生成的 `HARDFLOAT=0`。实际内核对象与最终 ELF 显示 ARMv7E-M、Thumb-2，ELF 标记 EABI5 soft-float。Rust 选择 `thumbv7em-none-eabi`。相同 profile 的 C 与 Rust 候选具有逐字节相同的 syscfg，全部 C/ASM 参数及公共链接参数相同。native 的编译器生成 ELF64 x86-64，目标端口有 `.code64` 分支，在此主机无需 32 位开发库。[具体编译与链接结果](../artifacts/ownership.json) · [板级编译器配置](../repos/apache-mynewt-core/compiler/arm-none-eabi-m4/compiler.yml)

板级 smoke 配置为每秒 128 tick、1 MHz cputime、单核调度开启，MSYS 第一个池 12 块，第二个池关闭。栈切换保护检查、SysView、mempool guard/check/poison 和 eventq monitor 均关闭。native smoke 为每秒 100 tick。每个候选单独生成绑定，覆盖两种目标不同的指针和枚举宽度。debug 的完整配置与布局原始读数保存在构建归档中。[ARM syscfg](../artifacts/builds/c/smoke/syscfg.h) · [ARM ABI](../artifacts/builds/rust/smoke/abi.json) · [native ABI](../artifacts/builds/rust/smoke-native/abi.json)

五个 ARM 目标在一次性新工程目录中分别重新构建，并与主构建的可装载 `.elf.bin` 逐字节比对。含调试路径的 ELF 和带时间戳的 manifest 分别保存。C/Rust 的大小由相同工具记录。它们用于识别构建变化，性能评测在 M7。[重建记录](../artifacts/rebuild.json) · [尺寸与映射摘要](../artifacts/ownership.json)
