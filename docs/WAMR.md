# 在 Rust-Mynewt 上运行 WebAssembly

`libs/wamr` 是可选的 Newt 包。一个固件初始化一次 WAMR 引擎，可以加载多个模块，同一模块也可以实例化多次。宿主创建实例时选择工作任务。每个实例保有自己的线性内存和执行环境 `wasm_exec_env_t`，同一任务依次处理队列中的调用。分配到不同任务的实例可由 Mynewt 独立调度。这里的工作任务是单核 MCU 上可抢占的原生任务。[宿主 API](../libs/wamr/include/wamr_mynewt.h) · [运行服务](../libs/wamr/src/service.c)

## 和 FreeRTOS、RT-Thread 的对应关系

WAMR 使用平台抽象层获取当前任务、互斥量、时钟和内存。上游通用 FreeRTOS 代码用 `xTaskCreate` 创建任务，用 FreeRTOS 信号量实现同步。RT-Thread 使用 `rt_thread_create`、`rt_thread_startup` 和 `rt_mutex_take` 等接口。两者均由宿主应用决定何时加载模块、创建实例和调用导出函数。[FreeRTOS 适配](https://github.com/wasm-micro-runtime/wasm-micro-runtime/blob/0fa421193212b3fb45c7f59ec53662cc2851fcc7/core/shared/platform/common/freertos/freertos_thread.c) · [RT-Thread 适配](https://github.com/wasm-micro-runtime/wasm-micro-runtime/blob/0fa421193212b3fb45c7f59ec53662cc2851fcc7/core/shared/platform/rt-thread/rtt_thread.c) · [平台移植指南](https://github.com/wasm-micro-runtime/wasm-micro-runtime/blob/0fa421193212b3fb45c7f59ec53662cc2851fcc7/doc/port_wamr.md)

本端口用相同的 Mynewt C ABI 连接两种内核。工作任务使用 `os_task_init` 和调用方提供的固定栈。`os_eventq_put/get` 派发请求，`os_sem_pend/release` 交回结果，`os_mutex_pend/release` 保护共享分配器与实例注册。原生栈边界取自当前任务的 `t_stackbottom`，单调时钟取自 `os_get_uptime_usec`。平台层和宿主管理代码使用 C，以便原版 Mynewt 与 Rust 候选运行同一个二进制接口。上游解释器、Mynewt 内核、NimBLE 及驱动源文件均沿用各自固定版本。[平台层](../libs/wamr/platform/platform.c) · [Newt 包](../libs/wamr/pkg.yml)

## 构建和复现

在本工程根目录执行。首次使用先运行 `scripts/setup-tools.py` 准备工程工具链。WAMR 构建还需要 CMake 和 Ninja，本次使用 CMake 3.16.3、Ninja 1.10.0。

```sh
scripts/wamr.py
```

完整命令在 C 基线和 Rust 候选上各构建三种目标，运行 native ELF 和 Renode 固件、核对链接来源，并各跑一次上游内核自测。任一软件检查失败会返回非零。选跑某一目标可用 `scripts/wamr.py --variant rust --target wamr-opt`。ELF 和未压缩 map 位于 `.work/m6/<c或rust>/bin/targets/<目标>/app/apps/wamr_test/`。完整运行的记录含 ELF、map、syscfg 的 SHA-256，以及最终 map 命中的归档成员。[测试账本](../artifacts/wamr/verification.json) · [原始日志](../artifacts/wamr/logs) · [归档 map](../artifacts/wamr/maps)

`scripts/wamr.py --clean` 会先清理所选 WAMR 目标的 Newt 构建产物。单项检查的日志在 `.work/wamr-checks/`，正式账本由完整运行生成。

| 目标 | 执行环境与 C 库 | 工作任务 | 实例槽 |
|---|---|---:|---:|
| `wamr-native` | Newt x86-64 native，debug | 2 | 2 |
| `wamr` | PCA10056 Cortex-M4，Renode，debug，baselibc | 2 | 2 |
| `wamr-opt` | 同一 PCA10056 模型，optimized，newlib-nano | 1 | 3 |

Newt 的可选包钩子按 SHA 获取 WAMR，验证 origin、HEAD 及工作树。预构建钩子提供上游公开头文件，预链接钩子使用上游 CMake 源码清单和当前 Newt 对象的编译器、CPU 选项、包含目录及 syscfg，生成独立的 `libwamr_mynewt.a`。ARM 原生调用使用上游 Thumb 汇编和经检查的 soft-float ABI。上游的 `os_mutex_init`、`os_malloc`、`os_realloc` 和 `os_free` 在平台层私有改名，内核的同名符号保留原提供方。测试目标的两个 GNU ld `--wrap` 只用于观察实际的栈边界和两个调用交叠，生产包没有这两个链接选项。[构建钩子](../libs/wamr/build.py) · [解释器配置](../libs/wamr/CMakeLists.txt) · [符号审计](../scripts/wamr.py)

## 从已有 Mynewt 应用调用

1. 在应用 `pkg.yml` 的 `pkg.deps` 列表加入 `libs/wamr`，包含 `wamr_mynewt.h`。首次启动由普通任务在 `sysinit()` 返回后调用 `wamr_mynewt_start()`。为工作任务预留连续、唯一的优先级。
2. 由可信宿主调用 `wasm_runtime_load` 加载可写的 Wasm 二进制缓冲区，检查返回值与错误文本。将 `wasm_module_t`、工作任务编号及策略传给 `wamr_mynewt_open`，检查返回码并保存句柄。`NULL` 策略使用配置上限和空权限集。
3. 通过 `wamr_mynewt_call` 调用导出，输入输出使用 `wasm_val_t`，支持 `i32/i64/f32/f64`，每次最多 32 个参数及 32 个结果。运行错误返回 `WAMR_TRAP` 并注销该实例。参数类型错误和找不到导出可由调用者处理，实例继续可用。
4. 用 `wamr_mynewt_close` 释放正常实例。全部相关实例关闭或因 trap 注销后才可 `wasm_runtime_unload`，随后宿主可回收字节码缓冲区。相同模块可供多个实例共用。宿主须同步模块装载与卸载，保证所有在途请求、参数和结果存储存活到调用返回。槽重用后旧句柄返回 `WAMR_STALE`。[可构建的调用示例](../apps/wamr_test/src/main.c)

调用是同步的。调用任务须允许调度、保持中断开启，并在持有的锁不会阻止工作任务执行时发出请求。ISR 可将事件投递给普通任务，由后者调用服务。工作任务运行到系统复位，宿主回调中重入同步服务返回 `WAMR_CONTEXT`。

| syscfg | 默认值 | 含义 |
|---|---:|---|
| `WAMR_WORKERS` / `WAMR_FIRST_PRIO` | 2 / 150 | 原生工作任务数与起始优先级 |
| `WAMR_MAX_INSTANCES` | 2 | 同时存活的实例槽数，可独立于工作任务数设置 |
| `WAMR_WORKER_STACK_BYTES` | 12,288 B | 每个工作任务的固定原生栈 |
| `WAMR_POOL_BYTES` | 176,128 B | 引擎、模块、实例与解释器栈共用的固定池 |
| `WAMR_STACK_BYTES` | 4,096 B | 每个实例的 Wasm 执行栈 |
| `WAMR_MAX_PAGES` | 1 | 每实例私有线性内存上限，1 页为 65,536 B |
| `WAMR_CALL_BUDGET` | 10,000 | 每次调用导出的解释器指令预算上限 |

增加实例数时要同时考虑共享池容量。单任务三槽测试装入两个各占一页的实例和一个无内存模块，也检查第三个一页实例因池不足返回 `WAMR_INSTANTIATION` 后，空槽仍可用于较小的模块。所有槽占满时返回 `WAMR_CAPACITY`。`max_pages` 和 `instruction_budget` 可按实例调低。[默认配置](../libs/wamr/syscfg.yml) · [三槽目标](../targets/wamr-opt/syscfg.yml)

## 沙盒边界与验证

托管入口只接收已由 WAMR 验证的字节码，每个实例默认无导入权限。宿主显式授予 `WAMR_CAP_UPTIME` 后，该实例可调用 `mynewt.uptime_us() -> i64`。平台核验模块名、函数名、签名及实例凭据。实例化前还检查初始内存和可能自动执行的 start/构造器导出，把用户代码的执行放在设过预算的调用内。范围检查由经典解释器执行。此配置关闭 WASI、guest pthread、共享内存、AOT 和 JIT。可信原生代码可直接调用上游 WAMR API，绕过托管策略。C 解释器、宿主函数和内核 FFI 属于信任边界。指令计数只覆盖解释器执行，模块解析、原生调用和单条指令的耗时仍需独立评估。

- 同一任务交替调用两个来自同一模块的实例，验证其字节、计数和生命周期独立。两个原生客户各完成 100 次请求，得到预期终值 100 和 1,000。双任务目标让第一个实例停在一次真实的宿主调用中，第二个工作任务完成另一实例的导出后，再恢复第一个。单核上的两项执行各自保有独立的上下文。
- 分别触发 `unreachable`、线性内存越界和指令耗尽，验证 trap 文本和失效句柄。一个实例 trap 后，另一实例内的计数仍可继续增长。共用池在所有模块卸载后恢复到起始空闲字节数。授权成功的时钟调用按原生 `i64` ABI 返回，并与 Mynewt 调用前后的 uptime 对照。
- 在 C、Rust 两侧用同一应用和有效 syscfg 执行。native 读取实际进程输出，Renode 从同一份已审计 ELF 的 SRAM 读取完成标记、任务掩码、计数和池峰值。当前没有接入实体 PCA10056，实板启动、时延、功耗以及 WAMR 和 BLE 同时运行均待验证。[固件证据](../artifacts/wamr/verification.json) · [硬件枚举](../artifacts/wamr/hardware.json)

以下是完整测试应用的链接尺寸。Flash 使用 Newt 导出的 `.elf.bin` 字节数，RAM 单列 ELF 中的 `.data` 和 `.bss`。WAMR 池和固定任务栈已在静态段内。模型中的池峰值是应用实际运行时读取的分配器高水位。

| PCA10056 测试目标 | 内核 | Flash 载荷 | `.data` | `.bss` | WAMR 池峰值 |
|---|---|---:|---:|---:|---:|
| `wamr` | C | 109,344 B | 1,576 B | 226,108 B | 145,104 B |
| `wamr` | Rust | 117,744 B | 1,576 B | 226,100 B | 145,104 B |
| `wamr-opt` | C | 96,644 B | 552 B | 213,728 B | 151,184 B |
| `wamr-opt` | Rust | 99,240 B | 552 B | 213,720 B | 151,184 B |

测试模块来自 `apps/wamr_test/guests/*.wat`，仓库含可复现构建用的生成字节。更新 WAT 时，把 WABT 的 `wat2wasm` 放在 `PATH` 后运行 `python3 apps/wamr_test/guests/generate.py`。本次使用 WABT 1.0.13。[WAT 源码和生成脚本](../apps/wamr_test/guests)

WAMR 固定为 `WAMR-2.4.6`，Git 提交 `0fa421193212b3fb45c7f59ec53662cc2851fcc7`，许可为 Apache-2.0 WITH LLVM-exception。分发时须随使用的组件保留相关版权和第三方声明。本工程新增的适配代码使用 Apache-2.0。[依赖锁](../dependencies.json) · [上游 LICENSE](https://github.com/wasm-micro-runtime/wasm-micro-runtime/blob/0fa421193212b3fb45c7f59ec53662cc2851fcc7/LICENSE) · [上游归属声明](https://github.com/wasm-micro-runtime/wasm-micro-runtime/blob/0fa421193212b3fb45c7f59ec53662cc2851fcc7/ATTRIBUTIONS.md)
