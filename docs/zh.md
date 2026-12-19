# vermeer — Redmi K70 (SM8550) iOS 26.6.2 移植

在小米 Redmi K70（代号 `vermeer`，高通 SM8550）上，用自建 ARM64e XNU 运行
iOS 26.6.2（23G90）用户态。

本仓库是**可复现的构建**：只放板级配置、补丁集和构建配方。大型输入（IPSW、
DMG、镜像）不入库，脚本接收路径并按 SHA-256 校验。

## 这是什么

| | |
|---|---|
| 设备 | Redmi K70 / `vermeer` / SM8550 |
| 系统供体 | iOS 26.6.2，build `23G90`，`iPhone18,3` |
| XNU | `12377.121.6`（Darwin `25.5.0`），pin `18ff86af` |
| 板级仓库 pin | `2b350fb0ed773978e59f5fceb595ca0edf93648a` |
| 架构 | ARM64e，`ARM_CONFIGS=ARM64`，`MACHINE_CONFIGS=BCM2837` |

内核从源码构建，与 23G90 供体内核缓存预链接。本 SoC 没有苹果 TXM/PPL，
所以自建内核全程使用 NONE 软件后端。

## 当前状态

**M6，用户态门口。** 内核走完 `bsd_init`、挂载根、通过根认证，到达 launchd 的
exec 签名检查并**通过**：

```
PROC: 1 launchd exec process signature accepted
EXIT: 1 init rv=0 ns=0 code=0
```

PID1 随后阻塞：Image4 ignition 在等待 `IOAESAccelerator` 服务，本 SoC 没有该硬件，
`ignition_blob` 的门永不释放。

详见 [`docs/STATUS.md`](docs/STATUS.md)，
各阶段修了什么见 [`docs/milestones.md`](docs/milestones.md)。

## 目录

```
board/                  设备仓库输入
  board.toml            板级描述（archives、components、payload、ADT）
  configs/              vermeer_defconfig：CONFIG_XNU_* 开关
  dts/                  vermeer.dts：硬件设备树
  patches/xnu/          设备侧内核补丁系列

patches/                按修改对象分组的补丁
  upstream/               UniXNU 工具（ipsw.py、shengufs）
  xnu/                    设备侧 XNU 系列
  provider/               软件 AES 提供者
  bindings/               重建的 IOAESAccelerator 地址表
  source-nativeaes.patch    启用软件 AES 提供者 + 守卫扩展
  nativeaes-obs.patch       提供者 start 路径观测
  armdriver-obs.patch       把观测宏传给提供者编译
  prelink-abs-fix.patch     让 N_ABS 绑定保持既定地址（仅记录，未启用）
  integrity-contract.patch  fileset 完整性合同工具
  oskrypt-hooks-off.patch   提供者/消费者宏一致性
  bindings/                 重建的 IOAESAccelerator 地址表

m4-root/                根容器（M3–M4）
  build_candidate.py    从 IPSW 的 DMG 构建 SHNGROOT v2 容器
  finalize_candidate.py 收尾与校验
  write_chunked.sh      分块写入 unixnu 分区
  root-policies.bin     签名的所有者策略包（1152 B）

extra-patches/          观测与 overlay 补丁及其 series-extra
profiles/os/            23G90 的 OS profile
patches/                shengufs DMA 访问宽度修复
.github/workflows/      内核构建工作流
docs/                   状态、里程碑、构建指南
```

## 需要你自备的输入

本仓库不存放大文件。你需要：

1. **恢复固件** `iPhone18,3_26.6.2_23G90_Restore.ipsw`（Apple CDN，地址在 profile 里），
   从中解出 `os.dmg` 与 `systemos.dmg`。
2. **UniXNU checkout**，pin `18ff86af`。
3. **板级仓库**，pin `2b350fb0`（`github.com/qusno1/UniXNU-vermeer`）。
4. **23G90 所有者策略**，用于 trust cache 与根认证。

每个输入在使用前都按 SHA-256 校验，不匹配就停下。

## 构建

内核：

```sh
./unixnu defconfig vermeer_defconfig -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
./unixnu tree        -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
./unixnu build kernel -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
```

根容器（纯主机操作，不碰设备）：

```sh
python3 m4-root/build_candidate.py \
    --os-dmg       /path/to/23G90/os.dmg \
    --systemos-dmg /path/to/23G90/systemos.dmg \
    --unixnu       /path/to/UniXNU \
    --out          ./rebuilt-23G90-v1
```

payload 与启动镜像：

```sh
./unixnu build payload -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3 \
    --unique-chip-id <chip-id> --trust-cache <bundle>
./unixnu bootimg       -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
```

完整步骤见 [`docs/build.md`](docs/build.md)。

## 启动

始终是临时启动，不写分区：

```sh
fastboot boot boot.img
```

屏幕显示带编号的启动检查点，底部是最后阶段标记和 launchd 进程行。蓝色的
`PROC:` / `EXIT:` 表示 launchd 的 exec 签名被接受。


## 参考来源

构建依据、对照对象与不包含的内容见 [`references.md`](references.md)。

## 注意

- **不要刷机。** `fastboot boot` 只把镜像载入内存。
- 已知可用的基线保留着；候选版本不会被自动晋升。
- 同一镜像多次运行到达的检查点可能不同，判据见 `docs/STATUS.md`。

## 许可与出处

UniXNU 基线、板级仓库与提供者源码各有其条款。苹果二进制（IPSW 内容）不在本仓库分发。
