# M7 · nRF52840 DK 上的 NimBLE bleprph 兼容性与性能报告

**结论为部分验证。** 在同一 PCA10056 目标配置下，未修改的上游 bleprph 可以分别与原 C 内核和 Rust 内核链接。Rust 应用载荷增加 **3,744 B（2.76%）**，静态 RAM 减少 **8 B**。两侧在双节点模型上都发出了可连接广播，建立连接、断开后再次建立连接。模型连接在服务发现期间超时。当前机器没有枚举到 PCA10056 调试器、串口或 BLE 控制器，物理链路、持续连接和延迟均无实板读数。硬件验证版尚未达到发布条件。[逐项状态](../artifacts/m7/verification.json) · [设备枚举](../artifacts/m7/hardware.json)

## 比较条件

| 输入 | 两侧共同取值 |
|---|---|
| Mynewt Core | `5501b24b427b9893a119c695050ca0d6689be9a9` |
| Apache NimBLE | `8668ce592e761705611c8efce146e59cd8875acf`。Core 的开发分支依赖 NimBLE 的开发分支，选用不晚于 Core 提交时间的最近一次 NimBLE master 提交并锁 SHA。 |
| 应用 | `@apache-mynewt-nimble/apps/bleprph`，Git 子树 `cf3f6b8d9a0f6058215f8167eed76a0ecc8928de`。四个源文件为 `main.c`、`gatt_svr.c`、`misc.c`、`phy.c`。 |
| 固件 | `nordic_pca10056`、单核 M4F、soft-float。主频配置 64 MHz，HFXO/LFXO，RTC0 提供 32,768 Hz CPU Time，OS tick 为 128 Hz。片上 NimBLE host、controller 与 Nordic PHY 均编入镜像。 |
| 工具 | Newt 1.16.0-dev，ARM GCC 9.2.1，GNU ld 2.34，C `-Os`。Rust 1.86.0 stable、`thumbv7em-none-eabi`、Cargo release、`opt-level="s"`、panic abort。 |
| 日志与布局 | 上游 full console/log/stats，`LOG_LEVEL=0`，UART 115200。主槽从 `0xc000` 开始，应用镜像 1.0.0，两个生产镜像都没有测量任务。 |
| 其他依赖 | MCUboot `725d63c9d5bc1bb572d802e7a768daf504186daf`；TinyCBOR 使用 Core 包声明的 `76d7a29cead0f8c1c72a6b4fb2ecbc8a9885ed89`。nrfx、CMSIS、Mbed TLS 沿用 M6。 |

两侧生成的完整 `syscfg.h` 字节一致，SHA-256 为 `05b3dcd6e9d9cbc573f3532bf2a7a3f4ec29917562a2d79d9a90c85652962aa8`。共比较 76 个包、391 个共同 C/汇编编译配方和共同链接参数。92 个 NimBLE 编译单元逐一去除调试信息后对象完全相同，包括四个应用对象。基线使用原始 C 内核，候选使用 M6 排除清单与 Cargo；链接审计同时核对归档成员及最终地址。[依赖、对象散列和包清单](../artifacts/m7/inputs.json) · [工具版本](../artifacts/m7/tools.json) · [上游应用源码](https://github.com/apache/mynewt-nimble/tree/8668ce592e761705611c8efce146e59cd8875acf/apps/bleprph)

第一次编译发现固定 GCC 的 `stdint.h` 与 newlib 的 `inttypes.h` 配合时缺少 64 位 PRI 宏。两侧仅对 TinyCBOR、sys/config 和 sys/log/full 预包含 newlib 自己的整数类型头，保留格式警告、TinyCBOR 功能和上游源码。独立的 native ATT 测试把 MCUboot bootutil 这一依赖设为固件使用的 `-Os`，该环境的 `-Og` 会对已检查的输出参数报警。[ARM 包级选项](../m7/newlib.overlay.yml) · [原始错误](../artifacts/m7/logs/initial-newlib-format.log) · [native 测试选项](../m7/native-att.overlay.yml)

## 构建、ABI 与代码归属

第一次 Rust 构建触发了原 M6 的 1 MHz 限制。M7 补齐目标 BSP 选择的 RTC0 配置。微秒转 tick 保留上游先截断 Q32 系数再乘输入的顺序，反向换算保留 32 位回绕。延时和相对定时器共用该换算。此配置导出 `os_cputime_usecs_to_ticks` 和 `os_cputime_ticks_to_usecs`，纳秒接口依照上游头文件条件排除。新换算仅处理按值整数，没有增加指针、共享状态或 unsafe 块；原 HAL 定时器仍负责硬件访问。原有 1 MHz 路径、native 配置负测和 M6 回归均通过。[Rust 实现](../rust/src/cputime.rs) · [原始配置阻断日志](../artifacts/m7/logs/initial-cputime-guard.log) · [4,114 个 ARM 输入及摘要](../artifacts/m7/clock.json) · [本次内核回归 59 项](../artifacts/m7/hardening/kernel-regression.json)

生产目标通过 331 项 GCC/绑定/Rust 布局及配置值检查。候选归档包含该配置应有的 186 个核心函数和数据符号，其中 123 个可在最终 ELF 的分配段追溯到 Cargo，63 个由链接器回收。原 C 内核归档含 25 个对象，候选只保留 `HAL_CM4.o` 和 `SVC_Table.o`。BSP、启动、HAL、驱动、libc、NimBLE 及应用继续使用各自原提供方。没有启用全局重复符号抑制。C/Rust 各在新目录再次构建，载荷和最终 MCUboot 镜像均与各自原件逐字节相同。[ABI](../artifacts/m7/abi.json) · [map 与符号判定](../artifacts/m7/ownership.json) · [独立构建哈希](../artifacts/m7/rebuild.json)

## BLE 与应用兼容性

| 层次 | 项目 | 实际结果 |
|---|---|---|
| 双节点 Renode | 引导、服务注册、广播 | 使用同一份 C MCUboot，从地址 0 的复位向量启动。两侧均注册 bleprph 的服务。独立的原版 C blecent 收到 ADV_IND，包内含完整名称 `nimble-bleprph` 和 ANS UUID `0x1811`。 |
| 双节点 Renode | 连接、断开、重连 | 两侧设备和对端日志均记录成功连接、超时断开、重新广播和再次连接。这次观测到的是监督超时。由对端主动发起的正常断开留待实板验证。 |
| 双节点 Renode | 服务发现及后续 GATT | **FAIL**。两侧 blecent 都发起了服务发现，出现 `status=7`（ENOTCONN）和断开原因 520（HCI connection timeout）。该链路未取得成功的读、写、通知。模型日志包含未实现的无线寄存器和 shortcut，失败的根因仍待实板对照。 |
| native 上游自测 | NimBLE Host | **PASS**。两侧 37 个套件、265 个用例逐例一致，覆盖 GAP、ATT/GATT、读写、通知以及安全管理。 |
| native 应用 ATT 测试 | 原版安全服务及 SMP 管理通知 | **PASS**。使用原版 `gatt_svr.c`、真实上游 ATT/GATT 与管理处理器。验证无加密状态时可读单字节、受保护读写被拒、加密状态下 4 字节随机值、非法写长度被拒、单字节写后读回。另通过 CCCD 订阅、Write Without Response 提交 OS echo，在默认事件队列处理后逐字节核对返回的 ATT 通知。测试采用上游模拟 HCI 和连接安全状态。 |
| 同一块物理 PCA10056 | 启动、无线广播、主动断开与重连、配对加密、GATT 读写和通知、持续运行 | **NOT RUN，0 次板测**。没有设备 UART、物理对端 HCI 抓包或持续运行数据。 |

模型中的两个独立 Cortex-M4 各跑一个镜像。程序从公共 bootloader 进入 slot 0，模拟器初始化擦除态 Flash，设置 FICR、NVMC 就绪读值，以及板级复位引脚。每侧记录六秒虚拟时间。广播判定解析对端无线接口实际收到的 PDU；连接和重连分别检查两端 UART。模拟器时间未用于计算性能。独立 native 测试保留各自真实内核归属。[C 侧广播和连接](../artifacts/m7/c-radio.json) · [Rust 侧广播和连接](../artifacts/m7/rust-radio.json) · [C 对端 UART](../artifacts/m7/logs/c-central-uart.log) · [Rust 对端 UART](../artifacts/m7/logs/rust-central-uart.log) · [native 用例和归属](../artifacts/m7/native-ownership.json) · [模型无线介质](https://renode.readthedocs.io/en/latest/networking/wireless.html)

## Flash 与静态 RAM

| 项目（字节） | C Kernel | Rust Kernel | Rust − C |
|---|---:|---:|---:|
| 应用载荷，含向量、代码、常量、初始化数据和段间填充 | 135,656 | 139,400 | **+3,744** |
| 主槽内至载荷末尾，含 32 B 头 | 135,688 | 139,432 | +3,744 |
| 可写入主槽的完整 `.img`，含头和 40 B TLV | 135,728 | 139,472 | +3,744 |
| ELF `.text`（本链接脚本也在其中收纳只读数据） | 133,862 | 137,616 | +3,754 |
| `.data` | 1,212 | 1,204 | −8 |
| `.bss` | 26,312 | 26,312 | 0 |
| **静态 RAM，`.data + .bss`** | **27,524** | **27,516** | **−8** |
| 低地址 SRAM 已分配跨度，含向量重定位、对齐、`.noinit` 和链接器 heap 起始标记 | 28,080 | 28,072 | −8 |
| SRAM 顶端另留的 MSP/中断栈 | 768 | 768 | 0 |

Flash 以 Newt 输出的实际载荷与 MCUboot 头中的长度互验，`.data` 初值计入 Flash 一次，运行地址占用另记到 RAM。两侧均排除公共 bootloader、调试段和 ELF 容器头。Flash 可装载段内容合计分别为 135,686 B 和 139,432 B，C 和 Rust 的段间填充分别为 2 B 和 0 B。低地址 SRAM 跨度里的 4 B heap 标记不代表运行时堆的峰值。[资源明细](../artifacts/m7/footprint.json) · [C 段表](../artifacts/m7/builds/c/bleprph/sections.txt) · [Rust 段表](../artifacts/m7/builds/rust/bleprph/sections.txt)

两侧 idle、main 和 BLE Link Layer 任务栈分别为 256、3,072 和 480 B，总计 3,808 B，已计入静态 RAM。MSYS1 配置为 22 块，每块配置 110 B、对齐后 112 B，后备区为 2,464 B。MSYS2 未启用。另逐对象核对了 13 个静态池后备区，合计 4,000 B，包括 260 B 的 HCI command、288 B 的 event 和 1,152 B 的低优先级 event 后备区。动态建立的 ATT 属性及客户端配置随注册结果分配，运行时峰值仍需采样。[配置和静态池逐项字节数](../artifacts/m7/footprint.json)

## 调度与中断时序

| 物理板指标 | C 样本数 | Rust 样本数 | min / median / p95 / p99 / max |
|---|---:|---:|---|
| 任务切换，低优先级任务允许已挂起的 PendSV 至高优先级任务恢复 | 0 | 0 | 未测 |
| RTC0 中断回调入口至等待事件的高优先级任务恢复 | 0 | 0 | 未测 |
| 空临界区进入与退出的时间 | 0 | 0 | 未测 |
| 任务栈高水位、池当前与最低空闲块数 | 0 | 0 | 未测 |

专用镜像保留 bleprph，另外链接同一 C 测量包。DWT CYCCNT 在读出先前时间后作 32 位无符号差。任务交接从发送方解除中断屏蔽前计时，到接收方从 `os_sem_pend` 返回后采样，含恢复路径；IRQ 指标从 HAL 的 RTC0 回调入口计时，到接收方从 `os_eventq_get` 返回，包含事件投递、异常返回和调度。它们未覆盖外部引脚至异常入口的时间。空临界区和连续两次读取计数器各有独立样本。每次板测预热 32 次、保留 1,024 次，再打印原始周期数与任务/池快照，统计使用最近秩 p95、p99。全固件任意临界区的最长持续时间仍需另行板上跟踪。[测量包](../m7/bench/src/latency.c) · [采样统计](../m7/lab/timing.py)

两份测量镜像在 Renode 中各完成 1,056 次任务交接与 1,056 次 RTC0 回调唤醒。测试断言核对具体 IRQ 号，两侧 UART 都报告 CYCCNT 未运行，未产生时延样本。性能表中的固件大小来自生产镜像。[测量工作负载记录](../artifacts/m7/bench-model.json) · [C 测量 UART](../artifacts/m7/logs/c-bench-uart.log) · [Rust 测量 UART](../artifacts/m7/logs/rust-bench-uart.log)

## 实板复验

1. 使用同一块 PCA10056、同一已核实可引导两份镜像的 MCUboot、同一供电、时钟、串口和 BLE 对端。记下 DK 探针序列号、适配器地址、版本及镜像 SHA-256。在已获准写入的实验板上依次装入 C 和 Rust 的生产镜像，保留相同的配置存储初态。采集双方 UART、BlueZ HCI 抓包及时间戳。
2. 在 Linux BLE 对端运行下列测试两次，每次指定当次镜像、板的当前广播地址及新的输出文件。工具要求发现该设备名和服务、两次连接、主动断开、再次发现、DIS 版本、配对后的随机值读取、写回、真实 SMP echo 通知。第二次连接默认连续 30 分钟每秒验证一次通知。此应用将 bonding 信息留在 RAM，换镜像前应使对端旧 bond 与设备当前状态一致。
3. 使用相同板卡分别运行两份独立测量镜像，复位时均保持相同的广播/对端负载。保留从启动到 `M7 END` 的完整 115200 UART 文件、两份测量镜像 SHA 和板号。对两份捕获运行统计命令。此步骤采集的是**测量镜像**运行时的栈/池数据。生产镜像的峰值可在相同负载后暂停目标，按 `g_os_task_list` 的栈填充和 `g_os_mempool_list` 的 `mp_min_free` 留取快照。
4. 若实板也发生服务发现超时，用相同对端、固件和连接参数逐包对照两侧取得的 ATT 数据和断开原因。完成上述硬件门槛后再评定发布状态。

```sh
python3 -m venv .tools/m7-peer
.tools/m7-peer/bin/pip install -r m7/lab/requirements.txt
mkdir -p "$BOARD_RUN"
# Run once after loading each corresponding production image on the same DK.
variant=c  # use rust on the second run, after loading its image
.tools/m7-peer/bin/python m7/lab/peer.py --board-id "$DK_SERIAL" --adapter hci0 \
    --peer-id "$PEER_ID" --address "$DUT_ADDR" --variant "$variant" \
    --image "artifacts/m7/builds/$variant/bleprph/bleprph.img" --out "$BOARD_RUN/$variant-peer.jsonl"
python3 m7/lab/timing.py --board-id "$DK_SERIAL" --workload advertising \
  --c-image artifacts/m7/bench/builds/c/bleprph/bleprph.img \
  --rust-image artifacts/m7/bench/builds/rust/bleprph/bleprph.img \
  "$BOARD_RUN/c-bench-uart.log" "$BOARD_RUN/rust-bench-uart.log" > "$BOARD_RUN/timing.json"
scripts/m7_verify.py --release --board-evidence "$BOARD_RUN"
```

用各自的 `c-peripheral-uart.log` 和 `rust-peripheral-uart.log` 保存生产镜像的设备端串口，放在同一个 `BOARD_RUN` 目录。发布检查按顺序核对对端发现、两次连接、GATT 读写、echo 通知、主动断开和再次广播，至少完成文中规定的 30 分钟负载。两份测量 UART 必须各有 1,024 个连续样本和栈、池快照。检查器从原始 UART 重算统计并核对采样镜像哈希。板号、对端标识与刷入镜像的对应关系来自实验人员的采集记录。[发布检查](../scripts/m7_release.py) · [本次发布判定](../artifacts/m7/hardening/release-check.json)

公共 C bootloader 大小为 13,996 B，从 Flash 地址 `0x0` 启动。两份生产镜像均以 `0xc000` 为主槽起点。[公共 bootloader 二进制](../artifacts/m7/common-bootloader.bin) · [bootloader 散列](../artifacts/m7/bootloader.json) · [C 生产镜像](../artifacts/m7/builds/c/bleprph/bleprph.img) · [Rust 生产镜像](../artifacts/m7/builds/rust/bleprph/bleprph.img) · [生产镜像散列](../artifacts/m7/rebuild.json)

独立测量镜像包含任务交接和 RTC0 唤醒工作负载。对端脚本每次新建日志，在采集过程中保留已收到的原始通知。[C 测量镜像](../artifacts/m7/bench/builds/c/bleprph/bleprph.img) · [Rust 测量镜像](../artifacts/m7/bench/builds/rust/bleprph/bleprph.img) · [实板对端脚本](../m7/lab/peer.py)
