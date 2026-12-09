# Rust-Mynewt

Rust-Mynewt 用 `no_std` Rust 实现 Apache Mynewt 的实时内核，面向 Nordic nRF52840 DK（PCA10056，单核 Cortex-M4F）。现有 C 应用仍通过 Mynewt 的接口创建任务、投递事件和分配缓冲区。Rust 实现保留了这些接口的 C ABI、调用方提供的固定栈和原有调度语义。

固件沿用 Mynewt 的板级支持包、C 驱动和 NimBLE 蓝牙协议栈。Newt 构建应用与板级代码，并通过 Cargo 链接 Rust 内核。当前已在 Linux native 和 Renode 上运行，实体开发板验证仍待完成。

[内核源码](rust/src/) · [仓库目录](#仓库目录) · [快速开始](#快速开始) · [运行示例](#运行示例) · [开发文档](#开发文档)

## 仓库目录

```text
Rust-Mynewt/
├── rust/                 Rust 内核 crate
│   ├── Cargo.toml        内核静态库的构建配置
│   ├── src/              调度、任务、时钟、IPC、内存管理和 Cortex-M4 架构代码
│   └── native/           通过 C ABI 对照两种内核的 Rust 测试
├── apps/                 由原版 C 内核和 Rust 内核共用的应用
│   ├── kernel_smoke/     最小 C 应用，检查事件队列和信号量
│   ├── scheduler_test/   任务优先级与调度顺序测试
│   ├── lifecycle/        任务、时钟与定时回调测试
│   ├── ipc/              信号量、互斥锁和中断投递事件测试
│   ├── memory/           内存池与网络缓冲区压力测试
│   ├── core_test/        初始化、设备和架构异常测试
│   └── wamr_test/        WebAssembly 示例，src/ 是 C 宿主，guests/ 是 Wasm 模块源码
├── libs/wamr/            WAMR 的 Mynewt 平台适配、宿主 API 和构建钩子
├── targets/              Newt 目标，将应用与 BSP、编译配置组合
├── variants/             C 和 Rust 内核的选择配置及 Cargo 构建钩子
├── abi/                  C 布局探针和链接符号归属规则
├── m7/                   上游 NimBLE 示例的集成工程和板级测量程序
├── scripts/              工具链准备、构建、模拟运行与测试入口
├── docs/                 构建说明、模块清单、兼容性与安全审查
├── artifacts/            已归档的测试日志、链接映射和测量记录
├── project.yml           Newt 工程入口
├── rust-toolchain.toml    固定的 stable Rust 工具链版本
└── dependencies.json     上游源码提交与工具下载校验值
```

读内核可以从 `os_task_init` 开始，看 C 应用创建的任务如何进入 Rust 调度器的就绪队列。[任务管理](rust/src/task.rs) · [调度器](rust/src/sched.rs)

应用中 `#include "os/mynewt.h"` 引用的公开头文件来自 Apache Mynewt。构建时获取的固定版本位于本地 `repos/apache-mynewt-core/`，头文件在其 `kernel/os/include/os/` 下，开发板的 BSP 在 `hw/bsp/nordic_pca10056/` 下。[上游 C 头文件](https://github.com/apache/mynewt-core/blob/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os/include/os/mynewt.h) · [上游 BSP](https://github.com/apache/mynewt-core/tree/5501b24b427b9893a119c695050ca0d6689be9a9/hw/bsp/nordic_pca10056)

## 快速开始

在 x86-64 Linux 上运行第一个 C 应用，只需主机。项目验证过的环境为 Ubuntu 20.04.6，开始前需准备宿主 GCC、ARM 交叉工具链及 libclang 等系统依赖。脚本会在工程内安装固定版本的 Rust、Newt 和 Renode。[宿主依赖与工具版本](docs/BASELINE.md#可复现环境)

```sh
git clone https://github.com/suntong30/Rust-Mynewt.git
cd Rust-Mynewt
scripts/setup-tools.py
scripts/run.py rust smoke-native
scripts/run.py rust native-run
```

成功时会看到 `kernel_smoke PASS rust=1 marker=0x81018264 ticks=100`。这份 C 应用检查重复投递的事件只入队一次、信号量可获取和释放，并读回 Rust 函数的返回值。[应用源码](apps/kernel_smoke/src/main.c)

## 运行示例

| 示例 | 在仓库根目录执行 | 可以观察到什么 |
| --- | --- | --- |
| [Blinky](https://github.com/apache/mynewt-blinky/tree/f452aa962e5541404e21d41d5887df854e4dd2a8/apps/blinky) | `scripts/run.py rust blinky && scripts/emulate.py rust blinky` | 原版 C Blinky 在 Renode 的 nRF52840 模型中运行，脚本采样 LED 引脚 P0.13 的电平变化。 |
| [WebAssembly 计数器](apps/wamr_test/guests/counter.wat) | `scripts/wamr.py --variant rust --target wamr-native` | C 宿主在 Rust 内核上创建两个 Wasm 实例，每个实例各调用 100 次 `step`，最后的计数分别为 100 和 1000。需要 CMake 和 Ninja。[C 宿主源码](apps/wamr_test/src/main.c) |
| [NimBLE 蓝牙外设](https://github.com/apache/mynewt-nimble/tree/8668ce592e761705611c8efce146e59cd8875acf/apps/bleprph) | `scripts/m7.py c rust` | 用同一份上游 `bleprph` 和板级配置分别构建 C、Rust 内核固件。[镜像与 BLE 验证结果](docs/M7-REPORT.md) |

## 开发文档

- **构建与测试**　运行 `scripts/run.py rust selftest` 执行上游内核自测，使用 `scripts/run.py c selftest` 可在原版 C 内核上对照。完整内核软件验证入口是 `scripts/verify.py`。[构建与测试命令](docs/BASELINE.md#构建与测试命令)
- **内核实现与安全边界**　按源文件查看 Rust 实现、保留的 C 和汇编、测试覆盖及支持配置。调用方负责保证 C 对象和指针有效。[模块清单](docs/MODULES.md) · [架构与 unsafe 审查](docs/M6-AUDIT.md) · [内存与所有权](docs/M5-UNSAFE.md)
- **WebAssembly**　工作任务数和实例数可分别配置。移植文档说明如何从自己的 Mynewt 应用加载模块、设置权限并调用导出函数。[WAMR 使用指南](docs/WAMR.md) · [平台适配源码](libs/wamr/)
- **兼容性与实测**　双节点 Renode 已完成 BLE 广播、连接、断开和重连。两种内核在该模型上都遇到 GATT 服务发现超时，实板 BLE 与中断唤醒延迟仍待测量。[兼容性及性能报告](docs/M7-REPORT.md) · [工程进度](docs/PROGRESS.md)

<details>
<summary>各模块的 C ABI 与 unsafe 检查项</summary>

| 模块 | 检查项 |
| --- | --- |
| 任务、调度、Cortex-M4 | 核对 `os_task` 字段和侵入式队列回指、调用方栈的寿命及对齐、PendSV 保存偏移和中断屏蔽的嵌套恢复。 |
| 时间、callout、CPU Time | 核对 tick 宽度、回绕和永久超时值，以及定时器上下文、回调签名和到期投递顺序。 |
| 信号量、互斥锁、事件队列 | 核对等待链位置、锁所有者、递归和优先级恢复，以及 ISR 投递、唤醒和回调时的对象寿命。 |
| 内存池、mbuf、msys | 核对块对齐和归还、包头与数据偏移、部分分配失败时的所有权、池注册及选择顺序。 |
| 初始化、Sanity、设备及平台接口 | 核对静态对象地址、初始化顺序、回调与错误码，以及堆、字节序、异常帧和栈回溯的访问边界。 |

检查使用目标 C 头文件比对布局，并以最终 ELF 的链接映射核实 Rust 符号的提供方。[ABI 探针](abi/probe.h) · [归属规则](abi/ownership.json) · [审计结果](artifacts/m6/ownership.json)

</details>

## 许可证

Rust-Mynewt 使用 Apache-2.0。随附的第三方代码保留各自的版权和许可声明。[LICENSE](LICENSE) · [NOTICE](NOTICE) · [依赖来源与许可](docs/BASELINE.md#源码身份)
