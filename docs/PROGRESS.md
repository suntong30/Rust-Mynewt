# Rust-Mynewt 工程进度

## 仓库首页与示例复核（2026-12-09）

README 现在列出 Git 管理的目录、Rust 内核入口和示例，并链接到固定提交的 Mynewt 头文件与 BSP。完整命令索引移入构建文档。[仓库首页](../README.md) · [构建与测试命令](BASELINE.md#构建与测试命令)

在独立检出和空的 Newt 输出目录中复核了以下入口，复用了本机的固定源码及工具下载缓存。

| 命令 | 结果 |
| --- | --- |
| `scripts/setup-tools.py`，随后运行 `scripts/run.py rust smoke-native && scripts/run.py rust native-run` | PASS。C 应用输出 `kernel_smoke PASS rust=1 marker=0x81018264 ticks=100`。 |
| `scripts/run.py rust blinky && scripts/emulate.py rust blinky` | PASS。Renode 中三次采样的任务循环计数为 1、2、3，GPIO 输出依次为 `0x2000`、`0`、`0x2000`。 |
| `scripts/wamr.py --variant rust --target wamr-native` | PASS。native 运行与映射检查返回 `rust/wamr-native PASS`。 |
| `scripts/run.py c selftest` 和 `scripts/run.py rust selftest` | PASS。两侧均通过 8 个套件、35 个用例，逐项名称和顺序一致。 |
| `scripts/m7.py c rust` | PASS。两个 `bleprph.img` 的 SHA-256 分别与仓库已归档的对应镜像一致。本次实板 BLE 与时延验证为 NOT RUN。[C 镜像](../artifacts/m7/builds/c/bleprph/bleprph.img) · [Rust 镜像](../artifacts/m7/builds/rust/bleprph/bleprph.img) |

## 可选 WAMR 移植

**软件验证 PASS，实体板 NOT RUN。** WAMR `WAMR-2.4.6` 的经典解释器通过 Mynewt C ABI 在原版 C 和 Rust 内核上运行。一个普通任务可承载多个实例，也可将实例分别绑定到不同工作任务。各目标使用同一份 C 宿主程序、Wasm 输入及有效 syscfg 对照两种内核。[移植与配置](WAMR.md) · [完整结果](../artifacts/wamr/verification.json)

| 配置 | C 和 Rust 运行结果 | 两侧 WAMR 共享池峰值 |
|---|---|---:|
| x86-64 native，2 任务、2 槽 | 两侧 PASS，两个客户各执行 100 次，两个解释器调用可交叠 | 149,376 B |
| nRF52840 Renode，debug，2 任务、2 槽 | 两侧 PASS，调用交叠，真实 Thumb 汇编完成 `i64` 宿主调用 | 145,104 B |
| nRF52840 Renode，optimized，1 任务、3 槽 | 两侧 PASS，三个实例都执行导出。第三个一页模块申请失败后，较小模块可复用该槽 | 151,184 B |

三种配置都验证了模块格式校验、权限授予与拒绝、实例限额、成功及受限的 `memory.grow`、新内存清零、trap 后其他实例存活，以及资源回收。每个测试程序均观测到 3 次预期 trap 和 4 次预期准入拒绝。Rust ARM 构建各核验 331 个内核 ABI 值，native 核验 291 个。映射显示 `invokeNative` 和解释器来自 WAMR 归档，`os_task_init`、`os_sched`、`os_mutex_init`、`os_sem_pend`、`os_eventq_put` 在候选中来自 Rust。[测试源码](../apps/wamr_test/src/main.c) · [最终映射](../artifacts/wamr/maps)

两侧分别通过上游内核自测 8 个套件、35 个用例。另行执行的 Rust 主机测试 8/8 通过。未引用 WAMR 的上游 Blinky 在两侧重新链接后，载荷 SHA-256 各自与 M7 修复版的干净重建记录相同。[C 自测](../artifacts/wamr/logs/c-selftest-runtime.log) · [Rust 自测](../artifacts/wamr/logs/rust-selftest-runtime.log) · [Cargo 日志](../artifacts/wamr/logs/rust-host-test.log) · [C Blinky 对照](../artifacts/wamr/c-blinky.json) · [Rust Blinky 对照](../artifacts/wamr/rust-blinky.json)

### 执行命令

```sh
PATH="$PWD/.tools/wabt/usr/bin:$PATH" python3 apps/wamr_test/guests/generate.py
scripts/wamr.py --clean
scripts/run.py rust host-test --log-dir artifacts/wamr/logs
scripts/run.py c blinky --log-dir artifacts/wamr/logs
scripts/run.py rust blinky --log-dir artifacts/wamr/logs
```

完整验证内部使用 `newt clean <目标>`、`newt -j 6 build <目标>` 和 `newt -j 6 test @apache-mynewt-core/kernel/os`，执行生成的 native ELF，并用 `scripts/emulate.py` 对照已审计的 ARM ELF 哈希运行 Renode。命令、退出码与模型读数在逐项日志中。[命令日志](../artifacts/wamr/logs) · [自动验证入口](../scripts/wamr.py)

新增文件集中在 `libs/wamr/`、`apps/wamr_test/`、`targets/wamr*`、`scripts/wamr.py`、`docs/WAMR.md` 和 `artifacts/wamr/`。`dependencies.json` 固定上游源码，`scripts/common.py` 与 `scripts/check-rebuild.py` 提供工程视图，`scripts/emulate.py` 读取固件结果，`scripts/run.py` 支持单独归档回归日志。README 和基准文档新增入口。[依赖锁](../dependencies.json) · [平台层与构建规则](../libs/wamr) · [Wasm 测试输入](../apps/wamr_test/guests)

实机运行及 WAMR 与 NimBLE 共存尚待验证。当前宿主只向获授权的实例提供 uptime，WASI、guest pthread、共享内存和 AOT/JIT 未启用。经典解释器配置下，固定上游的 `wasm_loader.c` 有一个仅在 fast interpreter 分支使用的局部变量警告。构建保留该警告，只对该文件放宽这一项的报错级别。[构建配置](../libs/wamr/CMakeLists.txt) · [硬件枚举](../artifacts/wamr/hardware.json)

## M7 评审修复

- 固件与 Cargo 共用无 `unsafe` 的调度排序、池记账和包链追加代码。临界区守卫用于就绪入队和内存块摘链，恢复原掩码。C API、TCB 和包头布局、任务切换与回调契约沿用原实现。[边界审查](M6-AUDIT.md#评审后的安全边界)
- `scripts/run.py rust host-test` 从 2 个 marker 扩至 8 个用例。另在一次性副本中分别改变相同优先级的排序、低水位更新和部分写入计数，三种错误均被对应的 Rust 用例检出。[主机与故障注入记录](../artifacts/m7/hardening/host-mutations.log)
- `scripts/check-rust-native.py` 使用相同 Rust 程序和原 Newt native 端口直接调用 C/Rust 两侧的真实导出。两侧各执行 1,024 次任务重排和 81 组包链场景，检查真实队列、实际返回值、剩余块数、释放后的池容量和逐字节内容，摘要都是 `78f76908`。[两侧符号提供方](../artifacts/m7/hardening/rust-native-contracts.json)
- `python3 -m unittest discover -s scripts/tests -p test_m7_release.py -v` 验证严格发布检查。临时构造的解析器测试文件仅用于软件分支覆盖。实际发布状态来自当前固件的独立检查。[测试日志](../artifacts/m7/hardening/release-mode-tests.log) · [发布结果](../artifacts/m7/hardening/release-check.json)
- 本次复验入口为 `scripts/verify.py`、`scripts/m7_verify.py` 和 `scripts/m7_verify.py --release`。59 项内核回归及 22 个 M7 软件步骤通过。严格发布检查退出 1，模型 GATT 失败，两侧实板样本数为 0。实板数据仍待同一块 DK 和物理对端采集。[内核复验与逐项日志](../artifacts/m7/hardening/kernel-regression.json) · [M7 软件账本](../artifacts/m7/verification.json)

## M7 上游 bleprph、板级兼容性与性能

**PARTIAL**。PCA10056 的 C 和 Rust 生产固件、应用 ABI、符号归属、独立重建、native 回归和静态资源比较已完成。两侧的 Renode 连接都在 GATT 服务发现期间超时。没有可访问的 DK 和 BLE 对端，物理兼容性、实际时延、资源峰值及持续运行保持 **NOT RUN**。本阶段停在 M7。[最终兼容性及性能报告](M7-REPORT.md) · [工作流与退出状态](../artifacts/m7/verification.json)

| 验证 | 实际结果 |
|---|---|
| 应用与固件 | **PASS**。同一固定上游应用，76 个包，92 个 NimBLE 对象逐字节比对。C 与 Rust 的生产镜像分别为 135,728 B 和 139,472 B，静态 RAM 分别为 27,524 B 和 27,516 B。两次从空目录重建，各自镜像哈希一致。[输入](../artifacts/m7/inputs.json) · [尺寸](../artifacts/m7/footprint.json) · [重建](../artifacts/m7/rebuild.json) |
| Rust 与 ABI | **PASS**。补齐 RTC0 两个微秒接口，按上游配置排除三个纳秒接口。331 项 ABI/配置检查。186 个目标导出中，123 个直接保留在候选生产 ELF，63 个被回收。候选 `kernel/os` 归档仅含上游两份汇编，两个 RTC 转换均由 Rust 提供。两侧 ARM 实际代码各通过 4,114 个输入。[ABI](../artifacts/m7/abi.json) · [map 及提供方](../artifacts/m7/ownership.json) · [换算](../artifacts/m7/clock.json) |
| native | **PASS**。原版 NimBLE Host 37 套件、265 用例逐例相同。应用专项核对受保护的读写、错误应答以及 SMP 通知内容。加入 Rust native 差分后的内核工作流 59/59 通过。[native 用例和链接证据](../artifacts/m7/native-ownership.json) · [本次内核复验](../artifacts/m7/hardening/kernel-regression.json) |
| 双节点 Renode | **PASS** 范围为公共 C MCUboot 引导、对端收到广播、双方连接、断开和重连。**FAIL** 范围为同一模型链路上的 GATT 服务发现。两侧对端都报 7、断开原因 520，未进入特征读写和通知。[C](../artifacts/m7/c-radio.json) · [Rust](../artifacts/m7/rust-radio.json) |
| 测量 | 独立 C 测量包在两侧各完成 1,056 次任务交接与 RTC0 中断唤醒，模型没有可用的 DWT 周期数。实板样本为 0。已备妥每组 1,024 个样本的专用镜像、UART 统计和 BLE 对端工具。[工作负载](../artifacts/m7/bench-model.json) · [设备盘点](../artifacts/m7/hardware.json) |

实际执行的入口与关键子命令如下。后台进程在完成后写入账本并退出。

```sh
scripts/verify.py
scripts/m7.py c rust
scripts/m7_verify.py --background
newt -j 6 --overlay newlib.overlay.yml build bleprph
newt -j 6 --overlay newlib.overlay.yml create-image bleprph 1.0.0
newt -j 6 test @apache-mynewt-nimble/nimble/host/test
newt -j 6 --overlay native-att.overlay.yml test integration/gatt_test
newt -j 6 --overlay newlib.overlay.yml build boot
newt -j 6 --overlay newlib.overlay.yml --overlay bench.overlay.yml create-image bleprph 1.0.0
```

- 工程与内核修改覆盖 `dependencies.json`、`abi/{core.h,ownership.json}`、`rust/src/cputime.rs`、Rust Newt pre-link hook 以及 `scripts/{bootstrap,abi,audit,check-rebuild,emulate}.py`。原应用、核心 C 头文件、NimBLE、驱动和调度算法沿用原有输入。
- 新增 `m7/` 下的 Newt 工程、bleprph/blecent/boot 目标、包级编译选项、测量包、RTC 探针、应用 ATT 测试和实板工具。新增 `scripts/{m7,m7_verify,m7_compare,m7_clock,m7_radio,nrf_model}.py`，入口在 README，原始证据在 `artifacts/m7/`。基准和历史审计文档标出 RTC 配置范围的变化。[复现命令](../README.md) · [实板验收与未测项](M7-REPORT.md#实板复验)

## M6 目标内核与 Cortex-M4

基准为 `5501b24b427b9893a119c695050ca0d6689be9a9`。主目标是 PCA10056、特权线程、单核、1 MHz CPU Time、ARM soft-float。C 和候选在独立目录构建，所用的公共 C 头、BSP、启动文件、驱动、应用和上游内核自测均来自原有输入。[编译输入与 Git 校验](../artifacts/m6/toolchain.json) · [复现入口](../README.md)

| 项目 | 实测结果 |
|---|---|
| 总流程与重建 | **PASS**。北京时间 2026-12-07 22:10:47 至 22:20:10，`scripts/verify.py` 58/58 通过，退出码 0。独立工程的 28 个 ARM 镜像与相应候选/基线逐字节一致。77 个重建与故障检查记录中，7 次单独恢复旧 C 提供方均被拒绝，另检出了错误的 CPU Time 换算和未支持的 32768 Hz 配置。[总账](../artifacts/m6/verification.json) · [独立重建和负测](../artifacts/m6/rebuild.json) |
| ARM 提供方 | **PASS**。普通配置增加 70 个函数和 7 个公开全局变量，包括 `g_idle_task`、`g_os_main_task`、`g_os_started`、`g_os_idle_ctr`、两个 Sanity 全局和 `os_flags`。累计 171 个函数、16 个全局。专用 ARM 目标另验证 `os_stacktrace`，14 组 ARM ELF 合计证明 188 个 Rust 内核符号。native 上游自测另导出 `get_msys_pool_list`。[各目标的保留和回收符号](../artifacts/m6/ownership.json) |
| 残留 C/ASM | **PASS**。PCA10056 基线内核归档 25 个对象，候选只有 `HAL_CM4.o`、`SVC_Table.o`。native 单独保留 `os_arch.o` 和 `os_arch_stack_frame.o` 作为宿主适配。计数不包括独立的 C 应用、Newt 测试包、C 宏/CMSIS 适配包和板级运行时。对每个候选列出实际 C/汇编文件、对象、源哈希和 map 分配的符号。[完整清单](../artifacts/m6/residual-sources.json) |
| ABI 与 unsafe | **PASS**。21 组 C/Rust 构建配对，单目标 289–350 项 GCC/Clang 绑定与 rustc 常量检查。普通 ARM 的 `os_error_t` 为 1 字节，native 为 4 字节。普通 ARM idle 栈 64 个 32 位字、main 栈 1024 个字，对齐均为 8。ARM 基本帧 64 字节，R0 位于偏移 32。候选与基线的 BSS 固定栈大小、公开数据、向量表及重定位区域均一致。审查覆盖 21 份手写 Rust 源文件和 21 组目标绑定。[ABI](../artifacts/m6/abi.json) · [逐模块审查和不支持配置](M6-AUDIT.md) |
| C 接口与回归 | **PASS**。两侧执行原版 8 套件、35 个用例并逐例比较；调度 17 个事件、任务/时间 29 个事件、IPC 28 个事件均符合基线。四个固定种子的 8192 次池操作和 512 组包链场景在三种内存目标上摘要一致。Blinky、smoke、原栈保护及池破坏检测也有独立日志。[44 条阶段命令](../artifacts/m6/stage.json) · [调度结果](../artifacts/m6/scheduling.json) |
| 新增核心与架构实测 | **PASS**。同一份 C 测试覆盖设备注册次序 3→1→2→4、回调失败与开闭状态，Sanity 递归 check-in、截止相等和超时断言，未对齐/重叠字节访问，libc 重分配、1 MHz 计数器回绕、HAL 错误转发及 TIMER0 取消与交付。Renode 检查八个软件保存寄存器跨 sleep、真实模型 TIMER0 的 IPSR=24、屏蔽解除后高优先级 IRQ 抢占的 1→2→3→4 顺序，以及 EGU2 经默认异常处理到达复位边界的 IPSR=38。[源程序](../apps/core_test/src/main.c) · [读数](../artifacts/m6/core-runtime.json) |
| 硬件 | **NOT RUN**。当前没有可用的 PCA10056。物理上电、NMI、watchdog、芯片复位、RTC 精度、低功耗和外部 IRQ 时序需实板。显式断言请求 NMI 后，C 和 Rust 在模型的复位接口均观测到线程态、PRIMASK=1。这个观测保留为独立限制。[原始 C 记录](../artifacts/m6/logs/c-core-check-assert-renode.log) · [Rust 记录](../artifacts/m6/logs/rust-core-check-assert-renode.log) |

### 构建、文件和命令

```sh
scripts/verify.py
scripts/check-stage.py core
scripts/run.py c selftest
scripts/run.py rust selftest
scripts/run.py rust core-check
scripts/emulate.py rust core-check
scripts/emulate.py rust core-check --fault assert
scripts/audit.py
scripts/residual.py
scripts/unsafe-inventory.py
scripts/check-core.py
scripts/check-rebuild.py
```

- Rust 新增 `init.rs`、`sanity.rs`、`cputime.rs`、`device.rs`、`heap.rs`、`endian.rs`、`cortex_m4.rs` 和 `stacktrace.rs`。调整 `lib.rs`、`Cargo.toml` 的阶段选择，并在 `sched.rs`、`mempool.rs`、`msys.rs` 保留已审计公开函数的实际调用边界。普通目标和条件目标的逐函数清单含来源、调用者和配置。[源码清单](MODULES.md) · [所有权契约](../abi/ownership.json)
- Newt 新增 `variants/rust/core.overlay.yml`、`marker/include/core_platform.h` 和 `marker/src/core_platform.c`，更新候选默认 overlay 和 Cargo hook。新增 `abi/core.h`，更新 `abi/probe.h` 与所有权清单。M5 保留独立 overlay 与构建根。[Newt 选择](../variants/rust/core.overlay.yml) · [架构边界](../rust/src/cortex_m4.rs)
- 测试新增 `apps/core_test/`、`targets/core-check{,-opt,-native}/`、`scripts/check-core.py` 和 `scripts/residual.py`。更新构建、ABI、归属、仿真、重建、阶段验证与清单脚本；另更新 `.gitignore`、README、BASELINE、MODULES、PROGRESS，新增本阶段审查文档。[每个构建输入的 SHA-256](../artifacts/m6/toolchain.json) · [完整命令、退出码与日志位置](../artifacts/m6/verification.json)
- 调试中发现 Rust 优化会内联部分原先跨 C 编译单元的函数，导致原有 map 验收缺少独立符号。保留函数边界后重新审计。C 基线也验证了已启动的 Nordic 定时器拒绝再次配置，native HAL 则接受。测试分别断言两种上游返回值。[早期 map 诊断](../artifacts/m6/logs/first-integration.log) · [优化目标复核](../artifacts/m6/logs/optimized-link-review.log)

定稿后完整重跑 `scripts/check-stage.py core`、`scripts/audit.py`、`scripts/residual.py`、`scripts/unsafe-inventory.py` 与 `scripts/doctor.py`，确认所有 ARM ELF 都包含对齐的启动接口。输入检查点列出相对 M5 新增的 26 个构建输入、更新的 20 个构建输入，以及文档路径。固定上游 Git 工作树保持干净。[定稿回归](../artifacts/m6/logs/final-core-stage.log) · [最终 ELF 审计](../artifacts/m6/logs/final-ownership.log) · [变更文件和输入哈希](../artifacts/m6/changed-inputs.json)

硬件验收的下一步是在 PCA10056 对照两侧的复位原因、异常现场和唤醒时序。NimBLE 集成和性能基准属于 M7。

## M5 内存池、mbuf 和 msys

基准 `5501b24b427b9893a119c695050ca0d6689be9a9`，BSP 为 PCA10056。三个生产模块共增加 45 个 C 函数和一个公开全局变量；另有一个只在 SELFTEST 中导出的注册表访问器。累计为 101 个生产函数和 9 个公开全局变量。[符号清单](../abi/ownership.json) · [固定基准](BASELINE.md)

| 检查点 | Rust 提供方 | 证据 |
|---|---|---|
| mempool | 12 个函数及 `g_os_mempool_list`。初始化、清空、枚举、注销、获取与归还、归属及完整性检查、扩展池回调。 | [源码](../rust/src/mempool.rs) · [单步结果](../artifacts/m5/stages/mempool/stage.json) |
| mbuf | 26 个函数，包括 3 个 mqueue 接口。沿用 C 分配块、相邻包头和用户头、数据游标、链与回调所有权。 | [源码与 BSD 许可](../rust/src/mbuf.rs) · [单步结果](../artifacts/m5/stages/mbuf/stage.json) |
| msys | 7 个生产函数。池注册、选择、分配、计数、复位和启动。按 syscfg 生成两个可选静态 backing 和 sanity 回调。自测另有 `get_msys_pool_list`。 | [源码](../rust/src/msys.rs) · [单步结果](../artifacts/m5/stage.json) |

2026-12-07 北京时间 **21:18:32 至 21:29:51**，在工程根目录执行 `scripts/verify.py`，总流程 **44/44 PASS**，退出码为 0。相同的原版 Blinky、smoke、调度、任务/时间回归和 IPC 程序均通过适用的 native 或 ARM/Renode 检查。两侧 Blinky 的三次采样中计数为 1、2、3，P0.13 翻转两次，idle 栈底四个保护字均完好。[完整命令与退出码](../artifacts/m5/verification.json) · [实际总日志](../artifacts/m5/logs/verify.log) · [调度回归](../artifacts/m5/scheduling.json)

三个模块检查点均为 **PASS**，每步各 44 条命令。原 C 与该步候选都通过原版 8 套件、35 个用例，逐例名称及执行顺序相同。内存套件占 18 个用例，其中 mempool 3 个、mbuf 11 个、msys 4 个。三个检查点均复现 17 个调度事件、29 个生命周期事件、28 个 IPC 事件，以及四个种子的内存摘要。三个内存目标分别完成 245 项布局与配置对照。坏保护字、坏 poison 及重复归还的 6 个独立 native 进程均收到预期的 SIGABRT。[内存池检查点](../artifacts/m5/stages/mempool/stage.json) · [mbuf 检查点](../artifacts/m5/stages/mbuf/stage.json) · [最终检查点](../artifacts/m5/stage.json) · [诊断进程退出码](../artifacts/m5/memory-diagnostics.json)

补入 65,537 字节场景后，另从头执行 `scripts/check-stage.py mempool`。三组共享 C 应用的代码与静态数据均已验明两侧一致。SHA-256 记录于各目标的 `memory_app_sha256`。[内存池复验日志](../artifacts/m5/logs/final-mempool-stage.log) · [两侧测试对象及归属](../artifacts/m5/stages/mempool/ownership.json)

### 复现与运行边界

```sh
scripts/check-stage.py mempool
scripts/check-stage.py mbuf
scripts/check-stage.py msys
scripts/verify.py
```

每步分别执行 `newt -j 6 test @apache-mynewt-core/kernel/os` 并重跑同一 ELF 留下逐用例结果，随后运行共享 C 程序、native 诊断、Renode 和 ABI/链接映射审计。每次压力运行使用 4 个固定种子，逐一核对 8192 步取块/还块决策及 512 组包链场景，另有确定性边界用例。C 独立模型逐步计算应得地址、低水位和字节内容，逐种子最终摘要还要对照当次 C 参考与已归档基准。[种子和基准摘要](../apps/memory/expected-stress.json) · [C 自测](../artifacts/m5/logs/c-selftest-runtime.log) · [候选自测](../artifacts/m5/logs/rust-selftest-runtime.log)

| 配置 | C/Rust 实测布局，单位为字节 | 运行内容 |
|---|---|---|
| ARM `memory` | mempool / ext / mbuf / pkthdr / mbuf_pool / mqueue 为 28 / 36 / 16 / 8 / 12 / 24 | 无启动池，以 C 宏创建、登记并使用测试池。debug 固件在 Renode 启动。 |
| ARM `memory-opt` | 同上，OS_ALIGNMENT 为 4 | 两个系统池、guard、poison、重复归还检测、sanity 阈值。SysView 探针逐条比较 14 次嵌套记录的 ID、顺序、参数和返回值，并转发真实 SEGGER。 |
| native `memory-native` | 48 / 64 / 32 / 16 / 24 / 48；OS_ALIGNMENT 同为 4 | 64 位进程执行双池诊断和种子负载。用 68 字节步长分配的扩展池覆盖非 8 字节对齐的指针字段。 |

另用三个真实池块组成 65,537 字节的包链，C 基线和候选的 16 位链长与包头长度都回绕为 1，跨块读取正确，释放后三块全部归池。原调用方已屏蔽中断时，get、put 及 mqueue 仍保持该屏蔽。针对每个内存测试目标，审计还比较两侧共享 C 测试对象去掉调试信息后的 SHA-256，包括代码、静态存储和重定位。[共享 C 用例](../apps/memory/src/main.c) · [诊断和跟踪探针](../apps/memory/src/trace.c)

上游 core、公开头、原有应用、驱动和汇编沿用原源码。最终 Newt overlay 排除共 10 个旧内核 C 对象。原 `util/mem` 提供的 `mem_init_mbuf_pool` 继续调用现由 Rust 提供的两个初始化接口。SysView、libc 的 strcmp/memcmp、C sanity 列表及 sysinit 失败宏仍各有其原提供方；存储和包链算法都在这三个 Rust 模块中。[最终 overlay](../variants/rust/msys.overlay.yml) · [逐符号归属](../artifacts/m5/ownership.json) · [ARM 内存测试映射](../artifacts/m5/builds/rust/memory-opt/memory.elf.map)

完整 ABI 与链接审计覆盖 18 对 C/Rust 目标。常规、优化及 native 三个共享内存测试 ELF 各自保留全部 46 个 M5 生产符号；优化内存、IPC、生命周期三份 ARM map 合计覆盖累计 110 个生产符号。上游自测 ELF 另定位到 Rust 的 `get_msys_pool_list`。审计核对归档原成员、Newt 编译配方、最终地址及 map，msys 注册表在加载初始数据中满足 `first == NULL, last == &first`。[ABI](../artifacts/m5/abi.json) · [逐目标归属](../artifacts/m5/ownership.json)

独立目录重建 C 和 Rust 各 12 个 ARM 固件，24 个可装载镜像均与各自原件逐字节一致。临时分别改错池低水位、部分 append 的长度记账和同尺寸池的登记顺序，三次均被共享 C 断言捕获（native SIGILL）。恢复后重新得到全部种子摘要，退出码为 0。[重建散列与故障结果](../artifacts/m5/rebuild.json) · [恢复后的实际输出](../artifacts/m5/logs/rebuild-restored-memory-execute.log)

逐次重新启用一个旧 C 模块的反例全部被拒绝。旧 mempool 和 msys 在链接时报强符号重复。旧 mbuf 仍可生成固件，其内核归档实际 16 个成员，审计指出比预期的 15 个多出 `os_mbuf.o` 并以退出码 1 拒绝；此前的旧 semaphore 反例也继续通过。[mempool 链接错误](../artifacts/m5/logs/rebuild-forbidden-c-mempool.log) · [mbuf 审计错误](../artifacts/m5/logs/rebuild-forbidden-c-mbuf.log) · [msys 链接错误](../artifacts/m5/logs/rebuild-forbidden-c-msys.log)

### unsafe 审查与已知边界

复核了手写 crate 的 13 个源文件、136 个显式 unsafe 块、FFI 和静态数据，以及 18 个目标绑定中的数组/联合体访问方法。已逐目标比对，实际生成的 unsafe 函数体均为相同的四处辅助操作。全量 ABI 报告生成后又执行了 `scripts/unsafe-inventory.py` 和 `scripts/doctor.py`，归档的审查索引覆盖 18 个绑定，工具链记录包含 121 个当前构建输入散列。[完整索引复核](../artifacts/m5/logs/final-unsafe-inventory.log) · [输入复核](../artifacts/m5/logs/final-input-check.log)

逐接口核对齐、所有权交接、回调前后有效期、重叠的 memmove 和失败清理。4 字节对齐的池块在 64 位 ABI 上含有较宽指针，候选通过原始字段地址执行未对齐读写。已登记的描述符、队列和外借块必须遵守原 C 寿命与串行化要求。[逐项审查与边界实测](M5-UNSAFE.md) · [代码位置索引](../artifacts/m5/unsafe-inventory.json)

基线和候选均复现了两个影响调用方的旧行为。跨块 `copyinto` 追加后，包头长度可能小于实际链长。`widen` 在特定跨块拼接成功后可能遗失一个后缀块，常规 free_chain 无法归还它。测试保存了精确的长度、返回码与池余额。原版允许建立零块空池，若要求 clear，则 C 仍要写第一个块槽，候选对缺少该槽的调用显式终止。[固定版本边界用例](../apps/memory/src/main.c)

普通应用的 syscfg 可以省略 SELFTEST。最初的新 GCC 探针直接求值该宏导致普通候选构建失败，现按上游预处理条件区分普通和自测绑定，并检查专用符号只出现在自测构建。[初次诊断](../artifacts/m5/logs/initial-absent-selftest-macro.log) · [ABI 探针](../abi/probe.h)

新增三个 Rust 模块、三份累计 overlay、共享 C 内存测试与三个目标、内存诊断和 unsafe 索引脚本。更新 Cargo 清单和构建 hook、sysinit 宏桥、ABI/归属和构建脚本、README 与工程文档。本阶段的构建、原始日志、映射、散列和机器报告位于 `artifacts/m5/`，M4 及更早证据留在历史目录。[复现命令](../README.md) · [源文件及调用方清单](MODULES.md)

对照 M4/M5 的构建输入散列，新增 21 个输入、更新 17 个。构建变动集中在 `rust/{Cargo.toml,src}`、`abi/{probe.h,ownership.json}`、`variants/rust/{*.overlay.yml,marker}`、`apps/memory/`、`targets/memory{,-opt,-native}/`，以及 `scripts/{abi,audit,check-memory-diagnostics,check-rebuild,check-stage,common,emulate,inventory,run,unsafe-inventory,verify}.py`。工程记录另更新 `.gitignore`、README、BASELINE、MODULES、PROGRESS，并新增本阶段 unsafe 审查。可以按路径核对两个阶段的逐文件 SHA-256。[M4 输入](../artifacts/m4/toolchain.json) · [M5 输入](../artifacts/m5/toolchain.json)

实体 PCA10056 未接入。本阶段实板、真实无线流量和长期硬件运行均为 NOT RUN。后续 M6 的独立工作为剩余内核初始化、sanity/idle/cputime 和架构审计。[工具链及 USB 记录](../artifacts/m5/toolchain.json)

## M4 信号量、互斥锁和事件队列（历史检查点）

固定 C 基准为 `5501b24b427b9893a119c695050ca0d6689be9a9`。M4 将 18 个 C 函数迁至 Rust。累计由 Rust 提供 56 个 C 函数和 8 个公开全局变量。默认事件队列是模块私有的固定地址 BSS 对象，通过原有 `os_eventq_dflt_get` 接口访问。原版 Blinky、smoke、调度和生命周期应用、上游内核测试以及 C 公开头文件均继续使用原源码。[接口清单](../abi/ownership.json) · [固定基准和依赖](BASELINE.md)

| 累计检查点 | 本步切换的提供方 | 实现与单步证据 |
|---|---|---|
| 信号量 | `os_sem_init/pend/release`，共用等待链的按优先级插入。互斥锁和事件队列此时由 C 提供。 | [信号量](../rust/src/sem.rs) · [等待链](../rust/src/wait.rs) · [用例与命令](../artifacts/m4/stages/sem/stage.json) · [ABI](../artifacts/m4/stages/sem/abi.json) · [归属](../artifacts/m4/stages/sem/ownership.json) |
| 互斥锁 | `os_mutex_init/pend/release`。事件队列此时由 C 提供。 | [互斥锁](../rust/src/mutex.rs) · [用例与命令](../artifacts/m4/stages/mutex/stage.json) · [ABI](../artifacts/m4/stages/mutex/abi.json) · [归属](../artifacts/m4/stages/mutex/ownership.json) |
| 事件队列 | `os_eventq_init/inited/put/get_no_wait/get/run/loop/task_handler/poll/remove/dflt_get/designate`。最终候选排除全部三个旧 IPC 对象。 | [事件队列](../rust/src/eventq.rs) · [用例与命令](../artifacts/m4/stage.json) · [ABI](../artifacts/m4/stages/eventq/abi.json) · [归属](../artifacts/m4/stages/eventq/ownership.json) |

### 验证结果

2026-12-07 北京时间 20:38:48 至 20:46:32，在工程根目录执行 `scripts/verify.py`，43 项软件检查全部通过，退出码为 0。[实际命令与退出码](../artifacts/m4/verification.json) · [总验证日志](../artifacts/m4/logs/verify.log)

| 检查 | 状态 | 实测 |
|---|---|---|
| 三个模块检查点 | PASS | 各 31 条命令。每步两侧均执行原始 8 个套件、35 个用例，其中信号量 5 个、互斥锁 3 个、事件队列 5 个。用例名称和顺序逐项相同。 |
| C 竞争与唤醒 | PASS | 在 native 和两个 ARM 配置上，三步均复现基线的 28 个 IPC 事件，同时通过原有 17 个调度事件和 29 个生命周期事件。信号量、互斥锁、事件轮询的有限等待分别请求 3、5、3 tick。三个检查点的 C 和 Rust 在这三种配置下实测均为 3、5、3 tick。[最终三组实测值](../artifacts/m4/stage.json) |
| 原有应用回归 | PASS | Renode 中 C 和 Rust Blinky 的计数均依次为 1、2、3，P0.13 电平翻转两次，三次读取的四个 idle 栈底保护字均为 `0xdeadbeef`。原有 smoke 和调度测试也在 native 与 ARM 通过。[C Blinky 采样](../artifacts/m4/logs/workflow/emulate.py-c-blinky.log) · [Rust Blinky 采样](../artifacts/m4/logs/workflow/emulate.py-rust-blinky.log) · [调度回归](../artifacts/m4/scheduling.json) |
| ABI 和最终符号 | PASS | 15 对 C/候选目标核对有效 syscfg、编译参数、架构对象和链接映射。ARM 常规 IPC 目标比较 199 项，启用队列诊断、事件监控、SysView 的优化目标比较 220 项。对应的 `os_sem/os_mutex/os_event/os_eventq` 大小为 8/12/16/16 字节，优化跟踪配置的 `os_eventq` 为 28 字节。三个 IPC 测试 ELF 各自保留全部 18 个 IPC 接口。两份优化 ARM 映射合计定位到全部 64 个已迁移的函数和数据符号。最终候选的默认事件队列私有 BSS 来自同一 Cargo 成员。[布局测量](../artifacts/m4/abi.json) · [逐目标归属](../artifacts/m4/ownership.json) · [生命周期 ARM 映射](../artifacts/m4/builds/rust/lifecycle-opt/lifecycle.elf.map) |
| 干净重建与行为故障注入 | PASS | 在第二个目录重建 C 和 Rust 各 10 个 ARM 固件，20 个可装载镜像与各自原件逐字节相同。临时分别改错同级等待者顺序、互斥锁优先级恢复和多队列取件顺序，C 测试分别在第 6、7、22 个事件后触发断言并收到 SIGILL。恢复源码后再次得到完整的 28 个事件，退出码为 0。[重建散列与故障结果](../artifacts/m4/rebuild.json) · [恢复后的 native 输出](../artifacts/m4/logs/rebuild-restored-ipc-execute.log) |
| 拒绝旧 C 提供方 | PASS | 在临时候选中重新启用 `os_sem.c` 后，GNU 链接器仍能生成固件。归属审计随后以退出码 1 拒绝该固件，精确指出实际 19 个内核归档成员比预期 18 个多出 `os_sem.o`。[编译、链接和审计原始输出](../artifacts/m4/logs/rebuild-forbidden-c-sem.log) |
| 实体 nRF52840 DK | NOT RUN | USB 只枚举到集线器、主控制器及 ITE 设备。实体中断入口、物理唤醒延迟、栈高水位及冷启动待上板测量。 |

原头文件内联的 `os_sem_get_count`、`os_mutex_get_level` 和 `os_eventq_mon_start/stop`，以及 `OS_EVENTQ_INITIALIZER`、`OS_EVENT_QUEUED`，直接操作同一份 C 布局。18 个导出只计入有外部定义的函数。[信号量头文件](https://github.com/apache/mynewt-core/blob/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os/include/os/os_sem.h) · [互斥锁头文件](https://github.com/apache/mynewt-core/blob/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os/include/os/os_mutex.h) · [事件队列头文件](https://github.com/apache/mynewt-core/blob/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os/include/os/os_eventq.h)

### 竞争、唤醒和兼容边界

- **信号量**按当前有效优先级排列等待者，同级 FIFO。释放时直接向队首交接，有等待者时 token 计数保持原值。共享 C 测试先按两个不同优先级争用，再通过真实互斥锁继承和等待超时，使两个任务以相同有效优先级进入同一信号量。它还检验 16 位计数回绕、初始化保留 padding、零等待、定时等待和永久等待。[C 测试与断言](../apps/ipc/src/main.c)
- **互斥锁**记录首次获取时的优先级。持有者重入只增加层数。等待者超时后，原持有者仍保留继承的优先级，直到最后一次释放该锁。测试让中优先级任务保持就绪，检查内层释放后持有者继续执行，最外层恢复优先级、交接持锁数与所有权，高优先级任务先于中优先级任务运行。非所有者释放返回 `OS_BAD_MUTEX`。[固定版本实现](https://github.com/apache/mynewt-core/blob/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os/src/os_mutex.c) · [原始互斥锁测试](https://github.com/apache/mynewt-core/blob/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os/selftest/src/mutex_test.c)
- **事件队列**保留调用方的事件地址、STAILQ 尾部回指和跨队列重复投递抑制。测试在一次 TIMER0 回调中先向第二队列投递两次，再投递第一队列，验证多队列 poll 按数组顺序取件，只清理一次等待状态。另在任务恢复前撤销已投递事件，阻塞的 get 重新入睡，下一次有效投递才在消费任务中运行回调。Renode 固件读到 IPSR 24，native 的回调来自上游 HAL 定时器任务。[基线事件序列](../apps/ipc/expected-trace.json) · [Renode 入口](../scripts/emulate.py)
- **诊断与 FFI**保留启动前返回码、调用方中断屏蔽、队列调试字段、摘链标记和监控回调统计。上游 `em_min` 在原值为零时取样，候选沿用该更新规则。C 探针核对 SysView 信号量初始化、错误释放互斥锁、put 和两种 poll 的入参、返回值及顺序，并转发到真正的 SEGGER 实现。阻塞 API 由任务调用，`os_eventq_get_no_wait` 的并发访问由调用方串行化。调度切换及回调期间只保留原始指针，有监控表时事件须满足回调后的采样寿命。[跟踪探针](../apps/ipc/src/trace.c) · [各模块 ABI 与 unsafe 清单](../README.md)

### 命令、文件与保留范围

```sh
scripts/check-stage.py sem
scripts/check-stage.py mutex
scripts/check-stage.py eventq
scripts/verify.py
```

每步对原 C 和候选分别执行 `newt -j 6 test @apache-mynewt-core/kernel/os`，再运行同一个 native ELF 保存逐用例输出。完整验证还运行宿主单测、原版应用、调度和生命周期回归、Renode、重建与临时副本的故障注入。[原 C 自测输出](../artifacts/m4/logs/c-selftest-runtime.log) · [最终候选自测输出](../artifacts/m4/logs/rust-selftest-runtime.log) · [完整命令和退出码](../artifacts/m4/verification.json)

新增 `rust/src/{sem,mutex,eventq,wait}.rs`、三个 M4 Newt overlay、显式的历史 callout 配置、`apps/ipc/` 和 `targets/ipc{,-opt,-native}/`。更新 Cargo features、构建 hook、ABI 探针与归属规则、`scripts/` 下的验证和清单工具，以及 README、BASELINE、MODULES 和本进度记录。通用候选配置与 eventq 同源，早期混合配置须显式选择。当前产物写入 `artifacts/m4/`，M3 证据保存在原目录。ABI 取当前目标实际编译的 `os.o.cmd`。归属检查拒绝旧 C 对象、配方、归档成员、C 强定义或最终 map 中的旧提供方，并核对 Rust 归档成员字节和默认队列私有 BSS 的地址、大小及归属。[ABI 实现](../scripts/abi.py) · [归属审计](../scripts/audit.py) · [最终 ARM IPC 映射](../artifacts/m4/builds/rust/ipc-opt/ipc.elf.map)

开发中修正了两处问题。bindgen 将 TCB 的匿名联合体表示为有实际底层存储的字段包装类型，现按独立测得的偏移和指针宽度写入原始槽。新增 C 启动探针也改为在 native 信号屏蔽初始化之前仅写入单线程记录，避免在此时进入临界区。[首次编译诊断](../artifacts/m4/logs/initial-sem-bindings.log) · [首次原 C 启动探针诊断](../artifacts/m4/logs/initial-ipc-boot-probe.log)

迁移最后一个 C IPC 调用方后，native 调度回归仍产生原来的 17 个事件，但第一次映射审计发现独立的 `os_sched` 入口被内联并回收。已在这个导出的调度入口保留实际调用边界，再从同一 C 调度程序的 ELF/map 核实提供方。调度算法及其回归断言沿用原实现。[首次映射审计失败](../artifacts/m4/logs/initial-ipc-scheduler-export.log) · [调度入口](../rust/src/sched.rs)

故障注入工程通过符号链接共享同一份已固定的上游源码。第一次审计将解析后的绝对地址与未解析的路径进行字符串比较，误报了 checkout 不一致。修复后，两侧都取真实路径，再结合 Git 根目录、提交、origin 和干净状态验证。用同一个临时工程先通过正常候选审计，再放回旧 `os_sem.c`，GNU ld 能完成链接，归属审计准确指出内核归档多出了 `os_sem.o`。[首次审计失败](../artifacts/m4/logs/initial-rebuild-checkout-path.log) · [故障注入脚本](../scripts/check-rebuild.py)

启动、架构上下文切换、sanity、cputime、HAL、BSP 和内存模块仍由原 C/汇编提供。仅验证此次记录的单核、启用调度的配置。实体 PCA10056 的中断、冷启动与实际延迟待测。下一里程碑为 M5 内存池与网络缓冲区。[剩余模块清单](MODULES.md) · [环境与 USB 枚举](../artifacts/m4/toolchain.json)

## M3 任务、系统时钟与 callout（历史检查点）

固定基准为 `5501b24b427b9893a119c695050ca0d6689be9a9`。依次将三个 C 实现替换为 Rust，新增 **24 个函数和 4 个数据符号**。加上 M2，最终内核归档由 Rust 提供 38 个函数和 8 个全局变量。C 头文件、Blinky、原有 smoke 和调度测试、上游自测、HAL 与架构上下文切换均沿用原实现。[符号清单](../abi/ownership.json) · [最终逐目标归属](../artifacts/m3/ownership.json)

| 累计检查点 | 本步新增的 Rust 提供方 | 独立验收记录 |
|---|---|---|
| 任务 | `os_task_init/remove/count/stacktop_get/info_get/info_get_next`，以及 `g_task_id`、`g_os_task_list`。时间与 callout 此时仍由 C 提供。 | [任务实现](../rust/src/task.rs) · [19 条命令与运行顺序](../artifacts/m3/stages/task/stage.json) · [ABI](../artifacts/m3/stages/task/abi.json) · [链接归属](../artifacts/m3/stages/task/ownership.json) |
| 系统时钟 | `os_time_get/advance/delay/change_listen/change_remove/is_set/ms_to_ticks/ticks_to_ms`，`os_settimeofday`、`os_gettimeofday`、`os_get_uptime`、`os_get_uptime_usec` 和 `g_os_time`。callout 此时仍由 C 提供。 | [时钟实现](../rust/src/time.rs) · [19 条命令与运行顺序](../artifacts/m3/stages/time/stage.json) · [ABI](../artifacts/m3/stages/time/abi.json) · [链接归属](../artifacts/m3/stages/time/ownership.json) |
| Callout | `os_callout_init/stop/reset/tick/wakeup_ticks/remaining_ticks` 和 `g_callout_list`。四个已迁移 C 对象全部从候选构建中排除。 | [Callout 实现](../rust/src/callout.rs) · [19 条命令与运行顺序](../artifacts/m3/stage.json) · [ABI](../artifacts/m3/stages/callout/abi.json) · [链接归属](../artifacts/m3/stages/callout/ownership.json) |

### 实测行为

2026-12-07 北京时间 19:59:45 至 20:06:04，在工程根目录执行 `scripts/verify.py`，43 项软件验证全部通过。加入休眠请求比对后又按 task、time、callout 顺序运行 `scripts/check-stage.py`，20:07:45 完成最后一项。每个检查点均通过 19 条命令，实体板验证为 NOT RUN。[完整命令与退出码](../artifacts/m3/verification.json) · [总验证日志](../artifacts/m3/logs/verify.log) · [逐模块复跑日志](../artifacts/m3/logs/tickless-stage-recheck.log)

| 项目 | 结果与证据 |
|---|---|
| 启动与任务生命周期 | PASS。启动探针在架构初始化入口检查 C 的两个空队列头及尾部回指，并在调度启动前前进 3 tick。C 创建固定栈任务，校验栈底、栈顶、保护图案、统计结构、名字截断、枚举顺序，以及移除自身、无效状态、正在等待或持锁任务的原错误码。正常移除保留累计分配的 ID 计数。另在外层临界区内让两次实际创建穿过 255 → 0 边界，然后恢复计数。 |
| 时钟、转换和监听器 | PASS。128 Hz 的 ARM 和 2000 Hz 的 native 均验证了 UTC 微秒进位、uptime、两种单位转换及溢出时保持输出不变。单独在已屏蔽中断的测试段暂存实际睡眠和定时器队列，用三次非负 `os_time_advance` 跨越符号位和完整的 32 位周期，再恢复队列。监听器同步按登记顺序运行，前值指针保持上游所用的活动基值地址。 |
| Callout | PASS。检查零延迟推至下一 tick、超过 `INT32_MAX` 返回原错误且保留旧定时器、同一截止时间 FIFO、到期事件的停止与重设、回调内部重新安排同刻到期的另一个定时器、队列与直接回调两条分支。SysView 配置转发到真实 SEGGER 实现，并核对任务创建及信息、reset 嵌套 stop 的调用顺序。 |
| 中断唤醒与 tickless idle | PASS（Renode）。低优先级 C main 持续可运行，高优先级任务阻塞在 C 事件队列。TIMER0 三次通过原 HAL 中断回调投递事件，固件读到 IPSR = 24，高优先级任务恢复后才返回 main。另一次休眠实际进入架构 idle 路径，模型读取到 20 tick 请求。native 使用上游 HAL 的 timer 任务投递。两种环境和两种 ARM profile 均复现原 C 的 29 个事件。[C 测试源码](../apps/lifecycle/src/main.c) · [实测顺序](../apps/lifecycle/expected-trace.json) · [候选 ARM 读数](../artifacts/m3/logs/rust-lifecycle-renode.log) |
| 上游与调度回归 | PASS。每个检查点分别执行 C 和候选的 `newt -j 6 test @apache-mynewt-core/kernel/os`，8 个套件、35 个用例及顺序一致，同一阶段还比对了既有 native 调度测试的 17 个事件。[原 C 自测输出](../artifacts/m3/logs/c-selftest-runtime.log) · [最终 Rust 候选自测输出](../artifacts/m3/logs/rust-selftest-runtime.log) |
| ABI 与来源 | PASS。通常每个候选配置比较 191 项大小、对齐、偏移及常量，带 BSD 队列跟踪时为 201 项。ARM 常规配置 `os_task/os_task_info/os_callout/os_timeval` 分别为 80/56/32/16 字节。本次 ARM 为 thumbv7em-none-eabi，native 为 x86-64。四个 M3 数据符号起始于 BSS。原 `os_init` 设置任务和 callout 队列头的尾部回指。全部 28 个 M3 符号在三个生命周期测试 ELF 中均可定位到 Cargo 归档。优化跟踪 ELF 中可定位全部 46 个 M2/M3 符号。[逐目标测量](../artifacts/m3/abi.json) · [最终 ARM map](../artifacts/m3/builds/rust/lifecycle-opt/lifecycle.elf.map) |
| 原有应用与回归 | PASS。C 和 Rust Blinky 的计数都从 1 增至 3，P0.13 连续翻转两次，三次采样时 idle 栈底四个保护字均完好。原有 smoke 在 native 和 ARM 通过，既有调度测试在 native 和三个 ARM 配置通过，两个 Rust 宿主单测通过。[Blinky 读数](../artifacts/m3/logs/workflow/emulate.py-rust-blinky.log) · [调度回归](../artifacts/m3/scheduling.json) |
| 干净重建与故障注入 | PASS。在独立目录重建 C 和 Rust 各 8 个 ARM 固件，全部 16 个可装载镜像与各自原件逐字节一致。临时副本中分别改错 ID 递增、UTC 微秒进位和零延迟 callout，native C 测试三次均按预期触发 SIGILL。恢复后重新得到完整的 29 事件序列，退出码为 0。[各镜像散列与故障结果](../artifacts/m3/rebuild.json) · [恢复后的原始输出](../artifacts/m3/logs/rebuild-restored-lifecycle-execute.log) |
| 实体 nRF52840 DK | NOT RUN。USB 枚举未发现开发板。冷启动、实板中断、实际唤醒延迟、物理时钟与栈高水位待板上测量。本次运行配置均为单核且启用调度。[环境与 USB 记录](../artifacts/m3/toolchain.json) |

三个模块检查点现在都逐配置比较传给 `os_tick_idle` 的请求值。在独立副本里将 Rust 的 `os_time_delay(20)` 入队延时改成 21 tick 后，两个 ARM 配置仍执行了与 C 相同的 29 个事件。Renode 读出的 C 请求为 20、候选为 21，`scripts/check-stage.py time` 按预期以退出码 1 报错。[检查脚本](../scripts/check-stage.py) · [注入的改动、实测值和退出码](../artifacts/m3/logs/tickless-deadline-negative.log)

### FFI 与兼容细节

Rust 保持 C 分配的 TCB、固定栈、监听器、callout 和嵌入事件的地址。任务注册使用原 sanity 模块，架构仍负责构造初始寄存器帧，C `os.c` 继续创建 main/idle。tick 先更新基值，再依次处理 callout、睡眠任务和调度。callout 对每项只在自己的临界区内摘链，恢复原中断屏蔽后投递或回调，每次重新读取队列头。C 的事件队列、IPC、`os_cputime*.c`、BSP 定时器与低层汇编均有独立源对象和 map 归属。[共享 TAILQ 操作](../rust/src/tailq.rs) · [逐模块与调用方清单](MODULES.md)

该 SHA 的时钟监听器在移除**非头的末尾节点**时只摘除前驱的 next，保留指向被摘节点的尾部写入位置。随后追加可能无法从队首遍历到，释放该节点后再追加也会使原指针失效。C 基线和 Rust 测试使用静态节点验证了返回码和可达性。同样，`os_task_remove` 沿用上游契约，移除任务后调用方仍须考虑已注册 sanity 节点的生命期。[时钟实现与基线行为测试](../apps/lifecycle/src/main.c) · [固定版本时钟源码](https://github.com/apache/mynewt-core/blob/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os/src/os_time.c)

ARM 全量审计发现，移除 C callout 后，Blinky、smoke 和调度调试固件通过 Rust core 的 `__aeabi_memset` 间接引用 `memset`。GNU ld 在较晚的 Newlib 归档中选中了实现。候选 ARM 链接现单独声明 `--undefined=memset`，在扫描 Mynewt baselibc 时提取原来的 `memset.o`。自测逐目标核对 `memcpy`、`memset` 和除法辅助符号的实际提供方。[第一次审计失败的原始记录](../artifacts/m3/logs/workflow/initial-memset-provider.log) · [候选链接设置](../variants/rust/marker/pkg.yml)

### 命令与文件

```sh
scripts/check-stage.py task
scripts/check-stage.py time
scripts/check-stage.py callout
scripts/verify.py
```

每个阶段使用独立的候选工程目录。ABI 探针从保留的 `os_sem.o.cmd` 取当前目标的真实 GCC 选项，分别编译 GCC 布局探针和 Rust 断言，检查各导出的函数原型。归属审计检查 C 编译配方、允许的内核/架构对象、各步骤排除的 C 对象、最终 ELF 地址及 map 归档成员，并对比 Cargo 成员字节。普通应用可按需回收没有引用的函数，逐目标报告列出这些符号。[构建与测试入口](../scripts/check-stage.py) · [ABI 探针](../scripts/abi.py) · [归属审计](../scripts/audit.py)

新增 `rust/src/{task,time,callout,tailq}.rs`、`apps/lifecycle/`、`targets/lifecycle{,-opt,-native}/`、两份分步 Newt overlay 和 `scripts/check-stage.py`。更新 crate 入口、Cargo features、共用调度链表操作、跟踪适配、ABI 与归属清单、构建/仿真/重建和验证脚本、README 与三份工程文档。当前阶段证据在 `artifacts/m3/`，旧报告保存在各自的历史目录。后续 M4 的 IPC 实现留待另行启动。

## M2 调度器（历史检查点）

固定基准为 `5501b24b427b9893a119c695050ca0d6689be9a9`。候选的 `os_sched.c` 已由 `no_std` Rust 替换，导出 14 个函数和 4 个可见数据符号。原有 C 任务和时间模块、IPC、HAL 和架构上下文切换继续运行。当前构建和日志位于 `.work/m2/` 和 `artifacts/m2/`。[调度器源码](../rust/src/sched.rs) · [软件验证记录](../artifacts/m2/verification.json)

### 接口、状态与链接归属

| 原 C 接口或状态 | 由 Rust 保持的契约 |
|---|---|
| `os_sched_insert`、`os_sched_resort`、`os_sched_next_task` | 数值较小的优先级在前。插入时越过所有同优先级任务，重新排序等价于摘除并重新插入。非 READY 插入返回目标 C 枚举 `OS_EINVAL`。 |
| `os_sched_sleep`、`os_sched_wakeup`、`os_sched_wakeup_ticks`、`os_sched_os_timer_exp` | 32 位 tick 回绕比较，相同截止时间按原插入顺序，永久等待排在有限等待之后。唤醒时清理对象等待链和 TCB 联合体指针，再返回就绪队列。 |
| `os_sched_remove` | 根据任务状态选择就绪或睡眠队列，设置超时标记，摘除 C 任务注册链中的节点并修正尾部回指。 |
| `os_sched`、`os_sched_suspend`、`os_sched_resume` | 使用架构原有的中断屏蔽保存和恢复，保留调用方临界区。锁计数为文件私有的 8 位环绕计数，最外层 resume 才触发调度，并在调度调用后读取返回值。 |
| `os_sched_get_current_task`、`os_sched_set_current_task`、`os_sched_ctx_sw_hook` | 当前任务指针可由架构直接读写。切换次数及运行时间按原宽度环绕，按 syscfg 选择 OS tick 或硬件 cputime，并执行配置的栈保护字检查。 |
| `g_current_task`、`g_os_last_ctx_sw_time`、`g_os_run_list`、`g_os_sleep_list` | Rust 提供具有 C 布局的固定地址存储。两个队列头在 ELF 初始数据中均为 `first == NULL`、`last == &first`。外部 `g_os_time`、`g_os_task_list` 仍由 C 时间与任务模块提供。 |

每次构建都从该目标的 C 头文件生成 Rust 类型与函数声明。编译期核对 14 个函数签名、任务联合体、队列及其回指、栈布局和配置值。调度器只通过原始指针操作 C 拥有的固定对象，持有中断屏蔽时修改链表，跨架构调用只保存上游规定的标量状态。SysView 使用小型 C 适配函数调用头文件内联接口。可选的 BSD 队列诊断布局保留 `qm_trace` 的文件/行历史，以及摘链时的指针标记。[目标 ABI 报告](../artifacts/m2/abi.json) · [C 边界](../variants/rust/marker/src/sched_platform.c)

候选使用 Newt 的源文件排除规则。审计对比实际编译命令、内核归档成员、全部 C 对象定义、最终 ELF 符号地址、live map 和 Cargo 原始成员字节。四个调度测试目标的最终 ELF 都能直接定位全部 18 项。普通 Blinky 和 smoke 引用其中 15 项，上游 selftest 引用 16 项，其余由链接器按段回收。逐目标报告分别记录保留和回收项。Cortex-M4 和 native 的原架构对象还经过去除调试信息后的逐文件散列对比。[源文件选择](../variants/rust/target.overlay.yml) · [符号规则](../abi/ownership.json) · [逐符号报告](../artifacts/m2/ownership.json) · [ARM debug 实际 map](../artifacts/m2/builds/rust/sched/scheduler_test.elf.map) · [ARM optimized 实际 map](../artifacts/m2/builds/rust/sched-opt/scheduler_test.elf.map)

### 实测与复现

| 项目 | 状态 | 观测 |
|---|---|---|
| 原版上游自测 | PASS | 使用原 `kernel/os/selftest` 源码及断言。C 和 Rust 版分别执行 8 个套件、35 个用例，用例序列一致。 |
| C 创建任务的调度顺序 | PASS | 先在原 C 上记录 17 个事件，再在候选上逐项比较。native、ARM debug、ARM optimized 及开启跟踪的 ARM 配置得到相同序列。 |
| 实际定时唤醒 | PASS（软件环境） | 低优先级 main 保持可运行，高优先级任务经历抢占、信号量永久等待、嵌套锁恢复、定时睡眠及信号量超时。该段通过 native 定时信号或 Renode 的 nRF52840 定时中断推进。 |
| 时间边界与队列 | PASS | 另在调用方已屏蔽中断时暂存其他包的睡眠队列，直接检验相同优先级/截止时间、零/有限/永久超时、0xffffffff 回绕、等待者的头部/中间摘除、移除与重新排序，随后恢复原队列与时钟。 |
| 运行时间、栈和跟踪 | PASS | ARM optimized 核对硬件 cputime 采样区间与栈保护。native 故意损坏最后一个保护字，C 与 Rust 均触发断言并以 SIGABRT 终止。ARM 跟踪配置核对调用真正 SEGGER 接口的 12 次事件及次序，同时检查扩展链表布局与指针标记。 |
| C/Rust ABI 和上下文切换 | PASS | 九组 C/候选目标逐组比较。通常有 157 项编译期检查，开启队列跟踪后为 165 项。ARM 常规配置的 TCB/TAILQ 头为 80/8 字节，跟踪配置为 96/24 字节，native 为 136/16 字节。四个 ARM、两个 native 架构对象的非调试内容分别与基线一致。 |
| 原 Blinky、共享 smoke 及宿主测试 | PASS | C/Rust Blinky 在 Renode 中的任务计数均为 1 → 2 → 3，P0.13 输出均为 0x2000 → 0 → 0x2000。三次采样时两版 idle 栈底的四个保护字均为 0xdeadbeef。ARM debug/optimized smoke 均完成，native 候选实际执行 Rust marker。两项 Rust 主机纯逻辑测试通过。 |
| 干净重建与故障注入 | PASS | 在新目录从头构建 C 和 Rust 各六个 ARM 固件，12 个可装载镜像与各自原件逐字节一致。在临时副本中把就绪队列同优先级比较从 `<=` 改为 `<`，C 调度测试即捕获顺序错误并触发 SIGILL。恢复后，原来的 17 事件全部通过。syscfg、Rust 源码和 ABI 头文件的增量检测也通过。[镜像散列、命令与退出码](../artifacts/m2/rebuild.json) |
| 实体 PCA10056 | NOT RUN | 主机没有连接可用开发板。物理异常入口、板上真实中断延迟、栈高水位及冷启动待实板验证。 |

2026-12-07 在工程根运行 `scripts/verify.py`，40 项软件检查全部通过，实体板另列为 NOT RUN。验证 JSON 记录了每项命令、实际退出码和原始日志。以下命令可分别复现调度测试和自测。[实际命令与退出码](../artifacts/m2/verification.json) · [基线和候选的运行对照](../artifacts/m2/scheduling.json) · [C 自测原始输出](../artifacts/m2/logs/c-selftest-runtime.log) · [Rust 自测原始输出](../artifacts/m2/logs/rust-selftest-runtime.log)

```sh
scripts/run.py c selftest
scripts/run.py rust selftest
scripts/run.py c sched-native && scripts/run.py c sched-run
scripts/run.py rust sched-native && scripts/run.py rust sched-run
scripts/run.py rust sched && scripts/emulate.py rust sched
scripts/run.py rust sched-opt && scripts/emulate.py rust sched-opt
scripts/run.py rust sched-trace && scripts/emulate.py rust sched-trace
scripts/audit.py
scripts/check-scheduling.py
scripts/check-rebuild.py
```

两个 selftest 均执行 `newt -j 6 test @apache-mynewt-core/kernel/os`。此版本 Newt 的 unittest 链接路径跳过普通 pre-link hook。候选仅在这个测试链接点用 GCC 的 `-B` 链接器搜索路径运行同一 Cargo hook，再调用原 GNU ld。Linux 目标的稳定版 libcore 带有展开元数据，native 链接脚本仅对 Rust core 归档移除异常表。ARM 和 native 的 Rust 内核均配置为 panic=abort。[自测链接适配](../variants/rust/marker/selftest-tools/ld) · [实际自测链接参数](../artifacts/m2/builds/rust/selftest/selftest-ld.json)

同一适配器还通过 `newt -j 6 test @apache-mynewt-core/encoding/base64`。它从 Newt 给出的 ELF 输出路径确定测试目标，各测试包在自己的目录生成 map。[第二个包的实际链接与运行日志](../artifacts/m2/logs/rust-selftest-linker-second-package.log)

原版 Blinky 揭示了无优化 Rust 调试构建的栈回归。第 128 个 tick 时，Renode 记录到 SP 为 `0x2000018c`，已越过 256 字节 idle 栈的下界 `0x20000298`。调试构建现采用 `opt-level=1`，并保留调试断言、整数溢出检查和上游栈大小。回归测试同时检验多次唤醒、GPIO 和栈底四个保护字。[故障时的寄存器与栈](../artifacts/m2/logs/rust-blinky-stack-diagnostic.log) · [修复后的 Rust Blinky 读数](../artifacts/m2/logs/workflow/emulate.py-rust-blinky.log) · [Cargo 配置](../rust/Cargo.toml)

开发审计脚本时，`objcopy` 的一次文件输出意外替换了本机的 `/dev/stdout` 符号链接。已核实写入的内容、恢复指向 `/proc/self/fd/1` 的链接，并将审计改为只向临时文件输出二进制数据。九组目标在修复后重新完成审计。[归属审计实现](../scripts/audit.py)

### 文件变更

| 范围 | 新增或更新的文件 |
|---|---|
| Rust 内核、C 边界 | 新增 `rust/src/sched.rs`、`variants/rust/marker/include/sched_platform.h` 和 `variants/rust/marker/src/sched_platform.c`。更新 `rust/src/lib.rs`、`rust/Cargo.toml`、`abi/probe.h`、`abi/ownership.json`。 |
| Newt 和 Cargo | 新增 `variants/{c,rust}/target.overlay.yml`、`variants/rust/marker/native-abort.ld` 和 `variants/rust/marker/selftest-tools/ld`。更新候选 marker 的 `build.py`、`pkg.yml`，将 `targets/unittest` 拆为本地包描述与指向上游的目标配置。 |
| C 调度测试 | 新增 `apps/scheduler_test/{pkg.yml,src/main.c,expected-trace.json}` 和 `targets/{sched,sched-opt,sched-trace,sched-native}/`。[C 调度测试](../apps/scheduler_test/src/main.c) |
| 构建、审计和记录 | 新增 `scripts/check-scheduling.py`。更新 `scripts/{abi,audit,check-rebuild,common,doctor,emulate,inventory,run,verify}.py`、`.gitignore`、`README.md` 和 `docs/{BASELINE,MODULES,PROGRESS}.md`。M2 的构建证明、实际 map 和命令日志写入 `artifacts/m2/`，历史 M0/M1 报告保存在原路径。 |

M3 待启动。计划先在 C 基线上记录任务创建、移除和调用方栈的行为，再逐项移植 `os_task.c`、`os_time.c`、`os_callout.c`。每次切换提供方均复跑本次调度顺序、原版自测和链接归属检查，并补充对应的 tick 回绕与 callout 取消、重置和同时到期测试。[逐模块清单](MODULES.md)

## M0/M1 历史检查点

2026-12-07 的检查点完成了 M0 和 M1 的软件验收。固定基准为 `5501b24b427b9893a119c695050ca0d6689be9a9`。原版 C Blinky 与两套 ARM smoke 都已在 Renode 执行。C → Rust 调用还在 Linux native 端口执行过。已替换的生产内核符号数为 **0**。[逐项命令、退出码和实测读数](../artifacts/verification.json) · [源码及环境证明](../artifacts/toolchain.json)

### 验收记录

| 项目 | 状态 | 验收条件与本次实测 |
|---|---|---|
| M0 源码与构建输入 | PASS | Git 核验了 Core、Blinky、Newt 及四个 SDK/库仓库的 origin、HEAD、tree 和干净工作树。同一目标的两条构建路径解析到同一 Core。 |
| M0 内核清单 | PASS | `kernel/os` 全部 148 个受 Git 管理的文件进入索引，包含 78 个 C 文件、20 个汇编文件、46 个头文件和 4 个 YAML。记录了 21 个顶层 C 模块的迁移归属、条件、符号、数据、调用方、ABI 和测试。 |
| M0 原版 Blinky | PASS | 固定官方应用交叉编译并运行。Renode 的两次采样中，任务循环计数 1 → 2，GPIO P0.13 的端口输出 0x2000 → 0。 |
| M0 共享 C smoke | PASS | PCA10056 debug、optimized 均构建并在模型中取得完成标志 1。Linux native 端口输出 `kernel_smoke PASS rust=0 marker=0x00000000 ticks=100`。同一应用检查重复事件、回调计数和信号量收放。 |
| M0 上游内核自测 | PASS | Newt 在原生 x86-64 执行 `kernel/os/selftest`。再次执行同一 ELF，逐用例输出共 8 套件、35 个通过。mempool 3、mutex 3、sem 5、mbuf 11、msys 4、eventq 5、callout 3、time 1。 |
| M1 Cargo 集成和主机单测 | PASS | Newt pre-link 生成目标绑定，调用固定 stable Cargo 构建 `no_std` 静态库。主机对旋转运算和 tick 参数执行两项 Rust 单测，均通过。 |
| M1 ARM 与 native 执行 | PASS | ARM debug 和 optimized 的 C 测试均读回 `kernel_smoke_passed=1`、`kernel_smoke_marker=0x81018280`，128 tick/s。native 候选退出码 0，marker 为 `0x81018264`，100 tick/s。 |
| M1 ABI、符号和配置比较 | PASS | 三个候选目标分别通过 148 项 GCC/Rust 编译期比较。最终 ELF 的调用指令和 live map 均指向 Cargo 对象。三对 C/Rust 构建的生成配置逐字节一致，所有 C/ASM 编译参数和公共链接参数相同。 |
| 重建与失效检测 | PASS | 五个 ARM 固件在不同路径从头构建，可装载镜像逐字节一致。更改 syscfg 后 C 与 Rust 同步更新。故意更改 Rust 返回值触发 SIGILL，更改探针头文件触发 rustc E0080，恢复后重新运行通过。 |
| PCA10056 实体板 | NOT RUN | 主机 USB 枚举只有集线器、主控制器和 ITE 设备。实体启动、板载 LED、真实中断和时钟、物理上下文切换及 FPU 行为待板上验证。 |

上游 selftest 目标默认不输出 map。审计按 Newt 留下的原始参数重放链接，添加 map 输出并检查重放 ELF 与实际执行的 ELF 逐字节一致。两者的身份及重放命令随产物归档。[35 条用例输出](../artifacts/logs/selftest-runtime.log) · [selftest 映射与身份核验](../artifacts/builds/c/selftest/map-replay.json) · [增量与重建结果](../artifacts/rebuild.json)

### 实际执行的命令

在工程根运行了 `scripts/setup-tools.py` 和 `scripts/verify.py`。准备脚本调用 `scripts/bootstrap.py` 获取或验证固定源码，验证入口依次执行以下命令。所有步骤从脚本选择的 C 或 Rust 工程视图运行。[准备日志](../artifacts/logs/setup-tools.log) · [完整验证日志](../artifacts/logs/verify.log)

```sh
scripts/doctor.py
scripts/run.py c blinky
scripts/run.py c smoke
scripts/run.py c smoke-opt
scripts/run.py c selftest
scripts/run.py c smoke-native
scripts/run.py c native-run
scripts/run.py rust host-test
scripts/run.py rust smoke
scripts/run.py rust smoke-opt
scripts/run.py rust smoke-native
scripts/run.py rust native-run
scripts/audit.py
scripts/inventory.py
scripts/emulate.py c blinky
scripts/emulate.py c smoke
scripts/emulate.py c smoke-opt
scripts/emulate.py rust smoke
scripts/emulate.py rust smoke-opt
scripts/check-rebuild.py
```

例如 Blinky 实际调用 `newt -j 6 build blinky`，上游测试调用 `newt -j 6 test @apache-mynewt-core/kernel/os`。Rust hook 使用 `cargo build --locked --offline`，显式传入清单、目标 triple、目标目录和所选 profile。主机测试使用 `cargo test --locked --offline --manifest-path <工程>/rust/Cargo.toml --lib`。单项目录中的 `.elf.cmd` 和 `compiled.json` 保存编译及链接 argv。[Blinky 构建日志](../artifacts/logs/c-blinky.log) · [上游 Newt 输出](../artifacts/logs/c-selftest.log) · [Rust 构建日志](../artifacts/logs/rust-smoke.log) · [C/ASM 编译清单](../artifacts/compiled-sources.json)

### 固件与 ABI

GNU size 的三列以字节计。Blinky 包含官方示例自己的功能，C/Rust 对比使用同一行目标的共享 smoke 应用。

| 目标 | C text / data / bss | 候选 text / data / bss |
|---|---:|---:|
| 原版 Blinky，PCA10056 debug | 17656 / 612 / 9104 | — |
| smoke，PCA10056 debug | 11136 / 604 / 8936 | 11216 / 604 / 8944 |
| smoke，PCA10056 optimized | 9636 / 604 / 8936 | 9672 / 604 / 8944 |
| smoke，native debug | 66596 / 1696 / 539912 | 66708 / 1696 / 539912 |

本地 `artifacts/builds/` 归档包含板级 ELF、可装载镜像和实际执行的 native 自测 ELF。五个 ARM 镜像的逐字节复建是在同一台已锁定工具链的主机上、不同的新工程目录中完成的。[重建与镜像哈希](../artifacts/rebuild.json) · [原版 Blinky 分段尺寸](../artifacts/builds/c/blinky/size.txt) · [上游自测日志](../artifacts/logs/selftest-runtime.log)

ARM 实际内核对象、Rust 对象和最终 ELF 均使用 ARMv7E-M Thumb-2 与 soft-float 调用约定。BSP 生成 `HARDFLOAT=0`，选择 Rust `thumbv7em-none-eabi`。native 的实测对象为 x86-64 ELF64。每个目标分别从其 GCC 编译参数和生成的 syscfg 构造 C 基准，再以 bindgen 类型和 rustc 常量断言核对大小、对齐、偏移和常量。[三组完整读数](../artifacts/abi.json)

| PCA10056 核验项 | 实测 |
|---|---|
| `os_task` | 大小 80，对齐 4。保存 SP 的偏移为 0，栈底为 4，优先级为 11，运行链表回指为 72。 |
| 栈、队列、IPC、callout | 栈按 8 字节对齐。`os_task_list`、`os_sem`、`os_mutex`、`os_eventq`、`os_callout` 大小依次为 8、8、12、16、32。 |
| 内存和超时 | `os_mempool`、`os_mbuf`、`os_mbuf_pkthdr` 大小为 28、16、8。`os_error_t` 宽度为 1。`OS_TIMEOUT_NEVER` 为 0xffffffff。 |
| PendSV | 最终处理函数执行 `str.w ip,[r1]` 和 `ldr.w ip,[r2]`，与 TCB 第一个字的布局一致。 |

ARM debug 下，`mynewt_main` 的 `0xd988` 执行 `bl 0xe628 <rust_mynewt_marker>`。optimized 的调用为 `0xd682 → 0xe0be`，native 为 `0x7636 → 0xb1a0`。C 调用对象引用强外部符号。Cargo 原始静态库、本 crate 的对象和 Newt 独立归档的对应成员字节一致。各配置保留的外部内核函数/数据分别为 86、84、94 个，归属与各自的 C 基线相同。调度器、任务、时间、IPC、内存管理、启动和架构端口均仍由原有 C/汇编提供。[ELF 与归档归属](../artifacts/ownership.json) · [PendSV 反汇编](../artifacts/builds/rust/smoke/pendsv.txt)

### 文件与清单

| 路径 | 本检查点内容 |
|---|---|
| `project.yml`、`dependencies.json`、`toolchain.lock.json`、`rust-toolchain.toml`、`.gitignore` | Newt 工程、七个 Git 来源、下载校验和、工具版本、本地缓存和产物边界。 |
| `LICENSE`、`NOTICE` | 保留固定 Core 所附的 Apache 许可、归属和第三方声明。 |
| `apps/kernel_smoke/`、`targets/` | 共享 C 集成测试，Blinky、ARM debug/optimized、native 目标，及上游 unittest 目标映射。 |
| `rust/`、`variants/{c,rust}/marker/` | crate 清单、锁文件、标量 C 导出与两项单测，两套 Newt 集成包、标记头文件与 Cargo hook。 |
| `abi/probe.h`、`abi/ownership.json` | 目标 C 头文件入口、剩余 C/汇编白名单、需禁止的 C 定义与 Rust 导出列表。 |
| `scripts/` | 固定源码/工具准备、环境核验、构建、自测、ABI 生成、链接审计、源码与重定位索引、仿真、干净重建及总验证入口。 |
| `README.md`、`docs/{BASELINE,MODULES,PROGRESS}.md` | 复现命令、依赖与配置、逐模块迁移和 unsafe 审查清单、本检查点记录。 |
| `artifacts/*.json`、`artifacts/builds/`、`artifacts/logs/` | 可审阅的机器报告、本地 ELF/bin 与 map、生成的绑定和断言、原始命令输出及失败记录。 |

PCA10056 的内核归档包含全部 21 个顶层 C 源和 4 个架构源，其中 `os_cputime_high.c`、`os_cputime_pwr2.c`、`os_stacktrace.c` 在选定配置下没有可执行实现。索引另列架构、公共头、测试、数据定义、条件宏及内联接口。对象重定位捕获真实的编译期引用，源码词法索引补充其他配置下的使用位置。间接回调的实际目的地取决于运行时注册。[逐模块迁移清单](MODULES.md) · [全部文件](../artifacts/kernel-inventory.json) · [源码引用](../artifacts/kernel-references.json) · [对象重定位](../artifacts/kernel-relocations.json)

### 处理过的问题与剩余限制

- Newt 1.15.0 在 ARM 和 native 构建时把数字 ID 写成 `(0)`，触发 HAL 宏拼接编译错误。已固定包含上游修复的 Newt 1.16.0-dev。核心源码和基准 SHA 保持可核验。[版本与说明](BASELINE.md) · [初次失败输出](../artifacts/logs/newt-1.15-selftest-failure.log)
- 初次直接链接 Cargo 全库时，链接器为 `__aeabi_uldivmod` 选择了 Rust compiler_builtins。集成包现在只发布本 crate 的对象，保留固定链接顺序。审计核对 ARM 链接选择 libgcc 的该归档成员，`memcpy`、`memset` 来自 baselibc，并拒绝全局重复定义豁免。[审计实现](../scripts/audit.py) · [归属规则](../abi/ownership.json)
- Renode 1.16.1 的默认 DK 模型缺少本启动流程需要的 UICR 持久初值，RTC1 模型给出三个比较通道，BSP 使用第四个。脚本为模型设置 PSELRESET 和 NFCPINS，并按芯片头文件补齐 CC 通道后从实际 ELF 向量启动。外设模型仍会报告部分未实现寄存器。实体冷启动、物理 GPIO、IRQ 与时钟的核验仍待接入开发板。[仿真脚本](../scripts/emulate.py) · [初次模型输出](../artifacts/logs/renode-initial.log) · [最终 ARM 候选运行日志](../artifacts/logs/rust-smoke-renode.log)
