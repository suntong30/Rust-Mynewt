# M6 目标内核与 unsafe 审查

M7 为 PCA10056 的 BLE 控制器配置增加了 RTC0 32,768 Hz 的 C 接口及换算测试。下文保留 M6 当时的支持范围。[M7 配置与实测](M7-REPORT.md)

审查对象为固定提交 `5501b24b427b9893a119c695050ca0d6689be9a9` 的 PCA10056 单核固件。生产目标采用 Thumb-2、ARM EABI soft-float、1 MHz CPU Time 和 PRIMASK。native x86‑64 单独验证 C 接口与运行行为。固件继续使用原版 C 应用、HAL、BSP、驱动和 libc。[配置与工具链](BASELINE.md) · [逐 ELF 归属](../artifacts/m6/ownership.json)

## 实际构建边界

| 输入 | 候选中的责任与核验 |
|---|---|
| `kernel/os/src/*.c` | 该目录下 21 个 C 文件全部排除。原版普通 ARM 配置中 `os_cputime_high.c`、`os_cputime_pwr2.c`、`os_stacktrace.c` 没有导出符号。前两种频率不在本次移植中。专用 ARM 配置显式启用栈回溯，其 ELF 中可以查到 Rust 的 `os_stacktrace`。 |
| `arch/cortex_m4/os_arch_arm.c`、`os_fault.c` | 两个原始 C 对象均被排除。Rust 提供任务初始帧、架构初始化、上下文切换请求、保存/恢复屏蔽状态、系统启动、断言和故障分派。 |
| `arch/cortex_m4/m4/HAL_CM4.s`、`SVC_Table.s` | ARM 内核归档的全部成员。分别实现寄存器现场、异常进出、环境切换，以及上游 SVC 表和计数。两侧比较去调试信息后的对象哈希。 |
| `integration/marker/src/core_platform.c` | 提供 CMSIS 内联寄存器与向量操作、C 可变参数控制台、RTT 控制块复位、SysView idle 与 sysinit 宏。启动跳转保留 GNU ld 对 `os_arch_os_init` 的原有拦截点，启动次序和实际架构实现均在 Rust。 |
| `integration/marker/src/sched_platform.c` | M2–M5 既有的 C 断言、SysView 和 sysinit 宏适配。逐个检查两个适配文件的全部全局定义，以及最终被选中的符号所属成员。 |
| Nordic 平台和运行时 | 上游启动、向量表、RTC1 tick/tickless、TIMER0、watchdog、板级复位、flash、libgcc 和 libc 使用基线的源码及参数。按每个目标列出对象、源文件 SHA-256 和 map 中分配的全局符号。 |
| native | `arch/sim/os_arch.c` 转发到 `kernel/sim`，处理宿主断言。原 `os_arch_stack_frame.s` 与模拟器负责宿主寄存器、信号和非局部跳转。这两个归档成员在 C/Rust 两侧相同，仅用于 native。 |
| 测试包 | 原上游 C 自测、共享 C 测试应用和测试专用链接拦截点独立列入清单。专用固件只在注入计数器回绕、隔离关机动作或采集故障后的现场时接管相应 HAL 调用。正常 TIMER0 路径使用原 HAL。 |

完整来源表保留每个 Newt C/汇编编译单元，包含经链接垃圾回收后没有分配字节的单元。链接器合成边界和绝对汇编常量另见完整 map。归属检查以当前 ELF 命令、实际归档成员、Cargo 原对象字节以及已分配输入节为依据。独立编译的适配对象与基线 `os.c` 具有相同的 GCC ABI 选项和公共包含路径。[残留源文件及对象](../artifacts/m6/residual-sources.json) · [提供方规则](../abi/ownership.json) · [ARM 专用固件 map](../artifacts/m6/builds/rust/core-check/core_test.elf.map)

## 评审后的安全边界

就绪队列排序、32 位 tick 差、内存池计数与块地址判定、包链追加的分块和提交次序均由固件与主机测试共用。三个模块声明 `forbid(unsafe_code)`。就绪队列使用私有的非空游标从 C 链表读取优先级。包链在新块初始化后发布链接，后续分配失败只计入已写前缀。读取外部指针、复制字节和修改链接的适配代码仍需满足原 C 契约。[排序](../rust/src/ordering.rs) · [池](../rust/src/pool.rs) · [包链](../rust/src/packet.rs)

就绪队列插入与内存块摘链使用作用域内的中断屏蔽守卫。进入时保存原掩码，退出时恢复，外层调用者持有的临界区仍然有效。这两个作用域只执行本地记账和链表操作。任务切换、HAL 回调和扩展池回调沿用原有边界。C 提供的 TCB、固定栈、包和内存池的寿命以及 C 别名仍由调用方保证。[临界区](../rust/src/critical.rs) · [宿主 ABI 对照用例](../rust/native/contracts.rs) · [修复后 unsafe 索引](../artifacts/m7/hardening/unsafe-inventory.json)

## 逐模块 ABI 与 unsafe 边界

| 模块 | 指针、同步与边界核对 |
|---|---|
| 初始化与 idle | TCB、主任务及 idle 栈固定于 BSS，大小取自各架构的 `OS_STACK_ALIGN`，分别检查链接后大小、首地址对齐和来源。队尾回指在最终地址初始化。依次建立默认队列、设备表、架构/idle、可选 main、BSP、两个设备阶段，sysinit 再初始化 kernel 阶段和池。SELFTEST 主任务按上游运行默认事件循环。入口函数指针经目标 C ABI 原样传递，回调处没有 Rust 独占引用。idle 在原临界区内计算睡眠/回调/检查截止时间，执行 HAL idle，再恢复原屏蔽。 |
| Sanity | 保留公开 SLIST 头和递归 mutex，启动前单线程访问，运行后在持锁状态调用 C 检查函数。成功时更新时间，失败时按有符号回绕差作严格超时比较。读取回调之后的 next 指针，注册对象须留在原地址且继续存活。 |
| CPU Time | HAL 定时器、回调、参数均由 C 调用方管理。计数器和绝对到期时间按 32 位回绕。1 MHz 纳秒换算保留上游加 999 的无符号溢出和乘 1000 的截断。相对定时器向 HAL 转发绝对截止时间及返回码。原 C 头中的微秒换算仍内联。 |
| 设备 | 驱动拥有对象、名字和上下文。按阶段、优先级稳定插入。初始化回调可设关键错误标志。遍历在回调之后读取链；open/close/suspend/resume 仅在更新标志及引用计数时屏蔽中断。保留 8 位计数、重复挂起和遍历提前停止语义。 |
| heap、错误、字节序 | 堆锁使用原 OS 递归 mutex，实际分配、零尺寸、失败后所有权和释放约定由 libc 决定。错误码使用本目标 C 枚举宽度及系统常量。字节读写对齐要求为 1，24 位操作限于三个字节，重叠 `swap_buf` 依照原循环逐字节执行。 |
| Cortex‑M4 | 初始基本帧 64 字节，包括软件保存的 R4–R11 和硬件帧 R0–R3、R12、LR、PC、xPSR。TCB 偏移 0 保存 SP，初始 R0 偏移 32，异常 PC 偏移 24。类型声明取自固定的私有 C 源，GCC 和 bindgen 独立计算偏移。启动 veneer 不在更换 SP 时保留编译器栈帧，调用 Rust 前按 AAPCS 对齐，再恢复上游临时 PSP 执行 SVC。PRIMASK 的汇编操作包含编译器内存屏障，进入/退出配对，嵌套时保留外层状态。 |
| 故障与栈回溯 | 报错入口首先捕获 LR。汇编依据 EXC_RETURN 选择 MSP/PSP，将保存的 R4–R11 和硬件帧传给 Rust。故障路径阻塞输出、请求 NMI 或复位。开启扫描时只检查 BSP RAM 范围内整个对齐的机器字，最多 1024 字节并受当前任务栈顶约束。汇编读出机器寄存器位模式，允许扫描未使用栈槽和填充字节。C 可变参数格式和参数类型按 ARM 和 native 各自的字长传递。 |

移植代码使用原始指针，跨任务切换、HAL 回调和 sysinit 不持有 Rust 引用或析构锁。启用 `unsafe_op_in_unsafe_fn` 和 `static_mut_refs` 的 deny 检查。位置索引记录手写 Rust、内联汇编和每一份生成绑定的哈希，先前 IPC 和内存边界的逐项审查继续适用。[unsafe 索引](../artifacts/m6/unsafe-inventory.json) · [内存与所有权审查](M5-UNSAFE.md) · [GCC 与 Rust ABI](../artifacts/m6/abi.json)

## 已验证配置与运行限制

- 生产目标为 PCA10056 单核特权线程、PSP、基本异常帧和 soft-float。模型检查 SVC 与 PendSV 向量/优先级、栈对齐、R4–R11 跨 sleep 保存、PRIMASK 嵌套、双 IRQ 抢占、RTC1 tickless 唤醒和 TIMER0 投递。模型从应用 ELF 的向量复位启动。[反汇编](../artifacts/m6/builds/rust/core-check/exceptions.txt) · [运行读数](../artifacts/m6/core-runtime.json)
- 正常使用 1 MHz CPU Time、普通硬件 watchdog、固定栈与启用断言的调试/优化构建。选定的 SysView、RTT、队列跟踪与内存池诊断组合均有单独目标。nRF52 对已经启动的定时器再次配置返回 EINVAL，native HAL 接受再次配置，测试分别保留两侧平台的原始结果。
- 当前没有支持硬浮点/扩展浮点帧、任意非 1 MHz CPU 频率、watchdog monitor、无调度启动、可选 coredump/寄存器恢复/崩溃日志或自定义断言回调。ABI 探针拒绝这些组合。其他 MCU、SMP、32 位 native、分段文本映像、非特权任务、BASEPRI 阈值和关闭断言的组合没有通过本次验收。[构建守卫](../abi/core.h)
- 模型测试在 HAL 复位入口留取读数。EGU2 的未处理 IRQ 经真实异常入口到达复位接口，IPSR 为 38。显式断言请求 NMI 后，两侧在复位接口记录到线程态和掩码 1。该观测无法确认实板 NMI 交付。PCA10056 实板冷启动、FPU 硬件状态、故障控制台、watchdog 与实际芯片复位、低功耗晶振精度、物理中断延迟仍待实板。M7 的 NimBLE 与性能验收另列阶段。[C/Rust 故障记录](../artifacts/m6/core-runtime.json)
