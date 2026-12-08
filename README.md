# Rust-Mynewt

M6 候选在 Nordic nRF52840 DK（PCA10056，soft-float）上由 Rust 提供目标配置的核心内核，包括初始化、idle、Sanity、CPU Time、设备注册与架构相关内核逻辑。ARM 内核包只保留上游两份异常和上下文切换汇编。原 C Blinky、C 应用、BSP、驱动与公开头文件继续使用固定基准。当前运行证据来自 native 与 Renode。[模块清单](docs/MODULES.md) · [M6 审计与配置边界](docs/M6-AUDIT.md) · [工程进度](docs/PROGRESS.md)

上游源码、工具版本、逐模块迁移清单和硬件验证状态都有独立记录。[基准与工具链](docs/BASELINE.md) · [内核迁移清单](docs/MODULES.md)

## WAMR 多实例 WebAssembly

Mynewt 应用可通过 `libs/wamr` 运行 WAMR 2.4.6。工作任务数和实例数可分别配置，同一模块的实例有独立内存和执行上下文。`scripts/wamr.py` 会用同一应用验证 C 与 Rust 内核，覆盖 native、nRF52840 DK 的 Renode 调试及优化固件、模块权限、资源限制和上游内核自测。实板运行待验证。[使用与配置](docs/WAMR.md) · [实际结果](artifacts/wamr/verification.json)

## M7 · nRF52840 DK 与 NimBLE bleprph

原版 C 和 Rust 内核已分别构建同一份上游 bleprph。Rust 应用载荷增加 3,744 B（2.76%），静态 RAM 减少 8 B。双节点 Renode 可广播、连接、断开及重连，服务发现随后超时。native 测试通过了原版安全特征读写与 SMP echo 通知。物理 BLE 兼容性及两项中断/任务时序仍待同一块 PCA10056 实测。[最终兼容性及性能报告](docs/M7-REPORT.md) · [逐项结果](artifacts/m7/verification.json)

首次使用下节的 `scripts/setup-tools.py` 准备工具，然后运行 M7。脚本校验固定依赖、重建两份生产镜像、运行 native 和双节点测试，并生成独立的测量镜像。需要关闭终端时可选用后台入口。

```sh
scripts/m7_verify.py
# 独立后台运行时使用这一条
scripts/m7_verify.py --background
```

仅构建生产镜像可运行 `scripts/m7.py c rust`。后台日志在 `artifacts/m7/logs/background.log`，最终状态在 `artifacts/m7/verification.json`。物理板测试步骤、采样边界及对端命令见报告末节。[C 固件](artifacts/m7/builds/c/bleprph/bleprph.img) · [Rust 固件](artifacts/m7/builds/rust/bleprph/bleprph.img) · [实板复验](docs/M7-REPORT.md#实板复验)

发布流水线使用前台命令 `scripts/m7_verify.py --release --board-evidence "$BOARD_RUN"`。只有同一构建的完整软件账本、模型 GATT 和同板实测都通过才返回 0。常规 `scripts/m7_verify.py` 完成软件流程可返回 0 并记录 `PARTIAL`。`--background` 的父进程退出码只表示启动结果。输入文件名、板号、镜像哈希和 UART 采样格式见实板流程。[发布复验](docs/M7-REPORT.md#实板复验)

| 验证入口 | 覆盖范围 |
|---|---|
| `scripts/run.py rust host-test` | 离线 Cargo 单元测试直接编译生产使用的就绪队列插入、回绕时间差、池计数和分块追加决策。 |
| `scripts/check-rust-native.py` | 用同一份 Rust 测试程序分别链接两个 Newt native 内核，检查任务重排、缓冲区耗尽和释放，核对实际函数的 map 提供方。完整的 `scripts/verify.py` 同时执行这项测试。 |
| `python3 -m unittest discover -s scripts/tests -p test_m7_release.py` | 使用临时测试文件核对发布检查的正反例、并发和资料缺失，不产生实板数据。 |


## 从干净目录复现

在 Linux x86-64 上，从工程根目录运行以下命令。系统需要 Git、Python 3.8 或更高版本、curl、tar、dpkg-deb、GNU ARM Embedded GCC/binutils/newlib、原生 GCC/binutils、glibc 开发头文件和 libclang 10。可复现环境的精确版本列在锁文件中。首次准备下载固定依赖，写入当前工程的 `.tools/` 和 `repos/`。[系统工具版本](toolchain.lock.json) · [源码和下载包锁定](dependencies.json)

```sh
scripts/setup-tools.py
scripts/verify.py
```

验证入口保存每个命令、退出码、运行读数和原始日志位置。查看任一单项可以使用下列命令。ARM 编译成果在 `.work/m6/<c|rust>/bin/targets/<target>/`，归档的 ELF、map、syscfg、size、编译和链接参数在 `artifacts/m6/builds/<c|rust>/<target>/`。[验证结果](artifacts/m6/verification.json) · [完整固件归属](artifacts/m6/ownership.json)

| 工作 | 命令 |
|---|---|
| 仅获取固定源码，再次运行会校验已有 checkout | `scripts/bootstrap.py` |
| 核验 Git、编译器、链接器与配置 | `scripts/doctor.py` |
| 原版 C Blinky | `scripts/run.py c blinky` |
| PCA10056 调试版 smoke | `scripts/run.py c smoke` 和 `scripts/run.py rust smoke` |
| PCA10056 优化版 smoke | `scripts/run.py c smoke-opt` 和 `scripts/run.py rust smoke-opt` |
| 上游 native 内核自测，保存逐用例输出 | `scripts/run.py c selftest` 和 `scripts/run.py rust selftest` |
| 主机 Rust 纯逻辑测试 | `scripts/run.py rust host-test` |
| 构建并执行完整 native smoke | `scripts/run.py c smoke-native && scripts/run.py c native-run`，将两个 `c` 换为 `rust` 可测试候选版 |
| 运行 PCA10056 ELF | `scripts/emulate.py c blinky` 或 `scripts/emulate.py rust smoke`，同一入口支持 C/Rust 的 `smoke-opt` |
| M6 完整软件验证 | `scripts/verify.py`，逐条命令、退出码、日志与硬件状态保存在 `artifacts/m6/verification.json` |
| M6 架构与核心功能 | `scripts/run.py rust core-check && scripts/emulate.py rust core-check`。优化目标为 `core-check-opt`，native 为 `scripts/run.py rust core-check-native && scripts/run.py rust core-run`。将变体换为 `c` 即可对照 |
| M6 回归、残留 C/ASM 与 unsafe | `scripts/check-stage.py core`；在完整构建后依次运行 `scripts/audit.py`、`scripts/residual.py`、`scripts/unsafe-inventory.py`。[模块审查](docs/M6-AUDIT.md) |
| 执行 C 创建的调度任务 | `scripts/run.py rust sched-native && scripts/run.py rust sched-run`。C 基线使用相同命令并将变体设为 `c` |
| ARM 调度任务、栈检查和跟踪 | `scripts/run.py rust sched && scripts/emulate.py rust sched`。同一入口支持 `sched-opt` 的 cputime/栈检查和 `sched-trace` 的 SysView |
| 比较调度顺序、上游套件和损坏栈保护字的结果 | `scripts/check-scheduling.py` |
| 逐模块对照原 C、自测、任务顺序、ABI 和映射 | `scripts/check-stage.py mempool`、`scripts/check-stage.py mbuf`、`scripts/check-stage.py msys` |
| 四个种子的内存压力、包链失败与 C 宏 | `scripts/run.py rust memory-native && scripts/run.py rust memory-run`。ARM 使用 `scripts/run.py rust memory-opt && scripts/emulate.py rust memory-opt`。换为 `c` 运行固定 C 基线 |
| 池诊断和 unsafe 复核 | 构建两侧 `memory-native` 后运行 `scripts/check-memory-diagnostics.py`；完成 ABI 审计后用 `scripts/unsafe-inventory.py` 更新位置索引。[逐模块审查](docs/M5-UNSAFE.md) |
| 运行共享 IPC 竞争测试 | `scripts/run.py rust ipc-native && scripts/run.py rust ipc-run`。ARM 使用 `scripts/run.py rust ipc && scripts/emulate.py rust ipc`，含 SysView、事件监控和队列诊断的配置为 `ipc-opt`。C 基线选择 `c` |
| 真正的模型 TIMER0 中断唤醒 C 任务、时钟回绕和 callout 顺序 | `scripts/run.py rust lifecycle && scripts/emulate.py rust lifecycle`。跟踪配置用 `lifecycle-opt`，native 用 `scripts/run.py rust lifecycle-native && scripts/run.py rust lifecycle-run` |
| 校验归属、ABI、保存产物 | `scripts/audit.py` |
| 按源码和实际构建重新生成清单 | `scripts/inventory.py` |
| 验证干净重建、增量依赖及故障检测 | `scripts/check-rebuild.py` |

## 工程和 ABI 边界

`.work/m6/c` 和 `.work/m6/rust` 分别构建基线及候选。它们共享固定 Git checkout、BSP 和 C 应用。完整候选通过 Newt 排除原始核心 C 提供方。GCC 根据当前平台适配对象的真实参数编译 ABI 探针，取自固定私有源码的异常帧声明进入布局对照。审计将最终 ELF 的地址和 map 输入节对应到 Cargo 成员，逐项核对残留 C/汇编、固定栈和向量表。[构建入口](scripts/run.py) · [最终候选配置](variants/rust/core.overlay.yml) · [ABI 探针](scripts/abi.py)

`scripts/check-stage.py` 为每个累计步骤选择匹配的 Newt 源码清单与 Cargo feature。三个 M5 检查点依次替换内存池、mbuf/mqueue 和 msys。每步都运行同一份上游自测及 C 压力程序，保存独立的布局和链接归属。M6 回归继续运行完整内存压力程序。[内存池检查点](artifacts/m5/stages/mempool/stage.json) · [mbuf 检查点](artifacts/m5/stages/mbuf/stage.json) · [msys 检查点](artifacts/m5/stage.json)

共享 C 内存测试在四个固定种子下每次共执行 8192 步池操作及 512 组包链操作，逐次检查块地址、可用数、低水位和期望字节。测试另覆盖分配中途耗尽、扩展池回调拒绝归还、用户包头、mqueue、并列大小的 msys 池及 sanity 阈值。ARM `memory` 禁用两个启动池；`memory-opt` 启用两个池、保护字、poison、重复归还检查和两个模块的 SysView 事件。native 使用相同的双池诊断配置。[C 压力程序](apps/memory/src/main.c) · [C 基线实测摘要](apps/memory/expected-stress.json)

共享 C IPC 测试使用六个固定栈任务。它检查信号量的直接交接、同优先级 FIFO、互斥锁继承和恢复、递归计数、定时等待与多队列竞争。在 Renode 上，真实固件的 TIMER0 异常处理函数连续投递事件，低优先级 main 保持可运行。native HAL 在定时器任务中投递。两个环境均将事件顺序与固定 C 基线实测序列对照。[C 场景及断言](apps/ipc/src/main.c) · [基线顺序](apps/ipc/expected-trace.json)

Rust 调试构建使用 `opt-level=1`，保留调试断言和整数溢出检查，以适配上游 256 字节的 Cortex-M4 idle 栈。Renode 对基线和候选 Blinky 分别检查连续三次任务计数、P0.13 输出和栈底保护字。优化构建使用 `opt-level="s"`。[Cargo 配置](rust/Cargo.toml) · [Blinky 回归与故障记录](docs/PROGRESS.md)

Newt 的应用 pre-link hook 发布两个独立归档，分别包含 Cargo 生成的内核对象与 Rust core 支持对象。ARM 的除法辅助函数由 libgcc 提供。候选 ARM 链接显式请求 `memset`，使 Rust core 间接使用的这个符号也由 Mynewt baselibc 提供。native 的预编译 Rust core 含用于展开的元数据，链接脚本仅移除该归档的异常表，内核采用 panic=abort。固定 Newt 的 unittest 路径跳过 pre-link，候选自测通过 GNU 链接器前置脚本在 C 对象完成后调用同一 Cargo hook，并把两个归档交给原 GNU ld。实际链接参数随自测保存在 `rust-abi/selftest-ld.json`。[Cargo hook](variants/rust/marker/build.py) · [native 自测链接入口](variants/rust/marker/selftest-tools/ld) · [归属检查](scripts/audit.py)

### 各模块 ABI 与 unsafe 审查入口

| 范围 | 本阶段或后续迁移必须核对的契约 |
|---|---|
| M1 marker、panic | 强符号和 C 原型均为按值的 `uint32_t(uint32_t)`。测试导出不接收指针。panic 配置为 abort，ARM 和 x86 路径分别执行 UDF 和 UD2。 |
| 调度、任务、架构 | `os_task` 两个栈指针、联合体、三类 intrusive link、队列尾部回指、调用方栈和前一中断屏蔽状态。PendSV 的保存偏移须与目标 ELF 对齐。 |
| 已迁移任务 | 调用方拥有 TCB、名字和栈。检查任务登记尾部回指、ID 的 8 位回绕、填充图案和统计输出的有界字符串，检查初始化中可以发生的抢占。 |
| 已迁移时间、callout | 时钟基值更新后恢复原中断屏蔽，再同步通知监听器。回调期间保持 C 对象有效。每次只摘取一个到期 callout，释放本层屏蔽后投递事件或直接回调，并允许回调修改下一项。 |
| 时间、callout、cputime | tick 宽度、回绕、永不超时值、回调签名、事件嵌入位置和计时器上下文。 |
| 信号量 | 16 位 token 和占位字段按头文件布局。等待链位于偏移零，受原中断屏蔽保护，按有效优先级插入，同级 FIFO。TCB 的等待对象由调度器在唤醒或超时时摘除。[信号量](rust/src/sem.rs) · [共用等待链](rust/src/wait.rs) |
| 互斥锁 | 仅首次获得锁增加任务持锁数，递归增加 16 位层数。最后一次释放才恢复该锁保存的优先级，交接新所有者及计数之后允许抢占。跨切换只持有调用方的原始指针。[互斥锁](rust/src/mutex.rs) |
| 事件队列 | 队尾回指必须指向仍有效的指针槽。put 可由 ISR 调用，阻塞 get/poll 属于任务上下文，get_no_wait 的串行访问由调用方负责。run 在消费任务中执行回调，开启监控时须满足回调返回后采样所需的对象寿命。[事件队列](rust/src/eventq.rs) |
| mempool | 调用方提供对齐的 backing；块归还后首字节转为空闲链指针。扩展回调拥有是否归还的决定权。普通池的保护字和扩展池的步长分别核验。 |
| mbuf、mqueue | 区分链、紧邻包头、用户头和数据游标。逐函数核对失败时输入链、已写前缀和新节点的归属；保留原 C 宏、嵌入事件以及队列尾槽。 |
| msys | 固定地址注册表与可选 backing；同容量的登记顺序、最大非空池回退、头长收窄和 sanity 回调均按上游执行。 |
| 初始化、sanity、设备、heap、endian、错误、故障与栈追踪 | 按模块核对静态对象、回调、返回码、机器栈、RAM 范围、寄存器和链接器边界。[M6 逐项记录](docs/M6-AUDIT.md) |

M5 审查记录包括基线 `copyinto` 包头长度与 `widen` 间隙拼接的边界行为。[完整 unsafe 与所有权审查](docs/M5-UNSAFE.md)

逐文件审查表包含每个模块的处置、符号、依赖和测试映射。C 应用、HAL、驱动、汇编、回调及其指针有效性仍属于固件的信任边界。本次测试覆盖所列配置。M7 已运行 NimBLE 应用集成测试，物理中断时序仍待板测。[逐模块 ABI 与测试清单](docs/MODULES.md) · [各配置的 ABI 实测值](artifacts/m6/abi.json) · [Rust 边界实现](rust/src/lib.rs)

工程使用 Apache-2.0，保留 Apache Mynewt 的 LICENSE、NOTICE 及第三方声明。[LICENSE](LICENSE) · [NOTICE](NOTICE) · [依赖许可](docs/BASELINE.md)
