# M5 原始指针与所有权审查

审查对象是固定基准 `5501b24b427b9893a119c695050ca0d6689be9a9` 的单核 Cortex-M4F 固件和 x86-64 native 端口。逐一核对了 `rust/src` 中 13 个源文件的显式 unsafe 块、原始字段宏、静态初始化、FFI 导出、回调边界，以及 bindgen 在实际目标上生成的联合体和数组访问方法。位置索引列出源文件散列、每个块和导出的行号，并记录了全量 18 个配置的绑定散列及生成的 unsafe 方法体。各目标都只有同样的四处柔性数组和联合体助手。crate 的 `deny(unsafe_op_in_unsafe_fn, static_mut_refs)` 经实际目标编译执行。索引只列位置，以下记录各处依赖的调用契约与实测。[位置索引](../artifacts/m5/unsafe-inventory.json) · [编译入口](../rust/src/lib.rs) · [目标 ABI](../artifacts/m5/abi.json)

## M5 接口

| 审查位置 | 指针、初始化与所有权 | 对应检查 |
|---|---|---|
| mempool 的 init、ext_init、module_init、unregister、info、get | C 控制块和名字在登记期间地址固定。池描述符和扩展前缀具有自然对齐，扩展指针只在标志位成立时转换。全局 STAILQ 在 BSS 中启动，由 module_init 写入自指尾槽。注销尾节点修复前驱槽。名称输出只写至界限内的第一个 NUL。注册、遍历、注销和 clear 依赖调用方串行化。 | GCC 测量普通池、扩展池、信息、回调及队列头。C 断言覆盖不合法参数、零块、长名字、中间和尾节点注销。 |
| mempool 的 rebuild、stride、poison、guard、from、is_sane | 传入缓冲区必须容纳请求的实际块数及步长，每个空闲块均须容得下一个链指针。普通池诊断保护字位于对齐后的有效区后，扩展池不增加这个步长。poison 跳过空闲链指针。成员查询先做整数地址判断，遍历在解引用前检查成员身份。4 字节对齐的基础存储允许使用 32 位诊断字。链指针用 unaligned 读写。 | C 宏计算的字数、字节数与 GCC/Rust 常量对照。C 验证首次地址、步长、成员边界、原始填充值和保护字。两侧 native 的三个诊断进程分别捕获 guard、poison、重复归还。 |
| memblock 的 get、put、put_from_cb | 取得的块可使用包括原链指针在内的整个有效区。空闲头、可用数及低水位在原架构的中断屏蔽下更新，并恢复原屏蔽。归还时先验证保护字，发布空闲节点后不再访问旧负载。扩展回调可拒绝或延后归还，put 原样返回其结果，无 Rust 引用或附加的中断屏蔽跨回调。 | 固定种子的独立 LIFO 模型逐操作核对地址、最低可用数和耗尽；扩展回调在链中段返回 OS_EBUSY，前缀已释放，原中段和尾部仍可重试。 |
| mbuf 的 storage、header、load/store、leading、trailing、get、get_pkthdr、pool_init | 外部给定的块是一个完整分配。间接地址按原分配基址和头大小计算，保留原始指针来源。包头紧邻 mbuf，用户头紧邻包头。buf_len 至少容纳 mbuf，调用方只能读已初始化的负载。4 字节对齐的块在 native 上可能装有 8 字节指针，以原始字段地址配合 read_unaligned/write_unaligned。流经 C 的指针保持原值。 | 实际头文件和 32/64 位目标核对所有字段。C 运算核对 PKTHDR、USRHDR、前后余量及其反向宏。68 字节步长的扩展池覆盖 native 的弱对齐节点。 |
| mqueue 的 init、get、put | 队列描述符自然对齐，尾指针可指向弱对齐包头内部。中断屏蔽保护摘链与入队。恢复屏蔽后投递嵌入事件。消息队列拥有排队包，取出后将同一块交给消费者。 | 两个包 FIFO、末尾回指、普通缓冲区的拒绝返回码、单次事件通知、C 宏还原取出的指针。 |
| mbuf 的 len、off、cmpf、cmpm、copydata、copyinto、append、appendfrom、extend | 遍历使用活的无环链。按 C 原型处理有符号长度、16 位计数及末端偏移。源字节和目标区须符合 C memcpy 的不重叠契约；比较使用最终目标的 C memcmp。extend 交给调用方一段连续的未初始化可写空间。append 允许提交部分写入，copydata 错误前已复制的前缀仍在输出中。 | 字节模型与 C 参考对照。65,537 字节的三块真实链使用 16 位长度字段，两侧读数均回绕为 1；仍可跨界读取字节，释放后可用数恢复为 3。另测零长、跨块覆写、短源、INT_MAX 边界、满池部分成功和连续扩展失败。 |
| mbuf 的 dup、free、free_chain、prepend、prepend_pullup、pullup、adj、trim_front、concat、widen、pack_chains | dup 从对应源节点的池申请独立块。所有释放路径在 put 前取出 next，接受扩展回调。prepend/pullup 失败消耗输入；dup 失败只清理自己的前缀；widen 分配失败清理临时链。concat/pack 转移第二条链的所有权，移动同一块中的字节用可重叠 copy。裁头保留可容纳完整包头的下一个节点，裁尾按原分支归还后缀。 | C 逐操作核对内容、额外用户头、返回码、池余额及失败后的可释放链；两种上游边界实测见下文。 |
| msys 的 register、reset、find、get、get_pkthdr、count、init、sanity 和自测入口 | 注册表自指在 ELF 的初始数据中已经成立。相同容量按登记次序排列。分配只尝试选定池，汇总空闲数是瞬时读数。两个可选系统池以 C 宏的字数和元素对齐静态分配，描述符、名字与 sanity 槽均有静态寿命。初始化仍通过上游 mem_init_mbuf_pool 调用公开的两个 Rust init，再注册。SELFTEST 的访问器返回真实注册表地址，生产映像省略该入口。 | 空配置、一个系统池、两个系统池、阈值不足与恢复、池大小并列、最大可用池回退、所有池耗尽、两次整数收窄、重置后重注册。ELF 比对注册表的来源和复位前的首尾值。 |

各出口的 C 原型通过目标绑定与 Rust 函数指针逐项匹配。Rust 实现没有申请替代块以延长 C 数据的寿命。测试用的拒绝回调、C 字节模型及原版内存测试可直接复查。[内存池](../rust/src/mempool.rs) · [mbuf 与消息队列](../rust/src/mbuf.rs) · [msys](../rust/src/msys.rs) · [共享 C 压力测试](../apps/memory/src/main.c)

### 固定版本的边界

- 跨已有数据覆写并追加时，`os_mbuf_copyinto` 使用原始 offset 加剩余追加量更新包头。基线场景中链长增加 8 字节，包头只增加 4 字节。Rust 保留相同结果。
- `os_mbuf_widen` 在跨块扩宽后拼接的是最后一个为间隙分配的块。保存原有后缀若需再分配一块，成功路径会覆盖通向它的链指针。C 和 Rust 对同一输入均表现为成功、可遍历链短于预期、free_chain 后池余额少一块。测试使用独立池，全部客户端放弃该池后通过 clear 重建。固定版本具有此资源损失风险。
- `os_mempool_init(mp, 0, size, NULL, name)` 的空池可登记并查询，get 返回 NULL。C 的 clear 无条件写第一块的空闲指针，调用 clear 需至少一个可写槽。提供了存储的零块池已在两侧执行测试。空底址的 clear 在 C 中会解引用空指针，候选对此显式触发内核 panic；该调用不在可移植契约内。调用者也须在所有外借块归还之后执行 clear。[固定 mempool](../repos/apache-mynewt-core/kernel/os/src/os_mempool.c) · [固定 mbuf](../repos/apache-mynewt-core/kernel/os/src/os_mbuf.c)

## 已有内核与生成代码复核

| 文件 | 复核的 unsafe 边界 |
|---|---|
| lib.rs、sched.rs、tailq.rs | marker 无指针。panic 用目标专用的 UDF/UD2 终止，不跨 C 展开。调度器的静态头拥有固定的回指，任务/等待对象在移除前保持有效，嵌套临界区保存和恢复原屏蔽。上下文切换不持有 Rust 独占引用。调试模式仅在活动头/节点上更新 trace，摘下的毒化指针不再作为后继遍历。 |
| task.rs | C 提供 TCB、名字、固定且对齐的栈。入口仅写指定栈字数，统计扫描有界，底层架构写初始帧。创建可能在返回前抢占；已登记的 sanity 节点对存储有额外寿命要求。 |
| time.rs、callout.rs | 时间回调在恢复本层屏蔽后执行，调用后重新读取链。时间监听器的当前节点必须活到 foreach 读 next；已记录的上游非头末节点注销尾槽约束继续适用。callout 在投递前摘除，不持有跨派发引用。 |
| wait.rs、sem.rs、mutex.rs | 任务与等待对象的指针只在真实联合体槽中转换，等待链由原中断屏蔽串行化。唤醒/超时后由调度器摘链。检查持锁数、归还、嵌套和继承后再允许调度。 |
| eventq.rs | 静态 BSS 默认队列由 sysinit 建立自指尾槽。事件、队列、poll 数组和 TCB 在等待期间须有效；消费者串行化非阻塞 get。监控开启时回调后可能再次访问新登记事件，回调须保留需要采样的对象。 |
| bindgen 的目标绑定、C/汇编边界 | 生成类型为 repr(C)。生成的柔性数组切片和联合体 as_ref/as_mut 使用引用、from_raw_parts 或 transmute；手写内核不调用这些方法。实际访问只经过 ABI 已核实的字段及原始槽。原 C 临界区、上下文切换、libc 字节比较、SysView 和 sysinit 宏桥接受其原 ABI 契约。压力、自测和仿真覆盖已运行的配置。 |

完整导出归属、调度/IPC/生命周期的既有运行结果与 LLVM/GCC 布局对照随构建归档。实板中断时序和任意外部 C 指针的有效性仍属于单独的验证边界。[工程进度](PROGRESS.md) · [逐目标归属](../artifacts/m5/ownership.json)
