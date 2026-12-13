# 东京单卡复盘与故障排查

## 可复刻的成功条件

2026-12-13 在东京 b 区完成一次 300 帧演示。机器为 g4-standard-48 Spot，单张 NVIDIA RTX PRO 6000 Blackwell Server Edition，48 vCPU，180 GiB 内存，80 GB Hyperdisk Balanced。Batch 只调度一个任务，默认零次任务重试。

1. 先用 advice.capacity 查看单机实时建议。测试时东京 b 和新加坡 a、b 评分均为 0.9，预计运行 600 秒。实际东京作业超过十分钟仍成功。库存与中断时间均会变化。
2. 启动 Debian 12，禁用 G4 的 Batch 自动驱动安装。安装匹配运行中内核的头文件、DKMS 和 NVIDIA 开放内核模块。用 nvidia-driver-pinning-580 固定 R580 分支，小版本仍取决于仓库。显式安装 libnvoptix1。
3. 核对 nvidia-smi、驱动主版本和 libnvoptix.so.1。Blender 4.5.9 LTS Linux 包及 NVIDIA 仓库密钥包在执行前校验 SHA256。升级版本时重新核实官方散列。
4. 用 Blender 自带 bpy 构建场景，四采样、两次反弹。Cycles 显式选择 OptiX 渲染和降噪，保留持久场景数据。日志应出现 GPU OPTIX、RTX PRO 6000 和 DENOISER OPTIX。没有可用设备则失败。
5. 每帧保存 PNG，只允许一个上传子进程与下一帧渲染重叠，上传成功后输出 CHECKPOINT。FFmpeg 用 libx264 编码无声视频，核对帧数再上传。最终状态应为 SUCCEEDED。

## 实测和限制

| 环节 | 本次结果 |
|---|---:|
| 启动 Blender 至场景可用 | 0.333 秒 |
| 300 帧渲染与本地写盘合计 | 29.435 秒 |
| 单帧渲染与写盘中位数 | 0.095 秒 |
| 逐帧上传合计 | 568.706 秒 |
| 调度至成品上传完成 | 约 13 分 27 秒 |
| 从实例创建请求到删除完成 | 818 秒 |
| 按当时标价估算计算费用 | 约 0.48 美元 |

各阶段部分重叠。实测桶位于美国，跨区逐帧上传是主要耗时。公开版初始化默认使用东京桶，以减少跨区流量，未实测同区加速幅度。费用不含网络、存储和税费。简单几何体的结果不能推算复杂模拟或 4K 制作时间。公开版调整了项目选择、账号名、桶名、打包和客户端兼容性，没有重新启动付费作业。

下载后安装 FFmpeg 可进行独立验收，将 FILE.mp4 换成实际文件名。

```sh
ffprobe -v error -count_frames -select_streams v:0 -show_entries stream=width,height,r_frame_rate,nb_read_frames,duration,codec_name FILE.mp4
```

预期为 H.264、1920×1080、30/1、300 帧、10 秒。抽查首尾及中间画面，避免把黑帧或静止帧当作成功。

## 私有工程与恢复

把信任的工程和依赖放在仓库外的独立目录。使用兼容 Blender 4.5 的文件、相对路径和已打包材质。脚本入口负责建立当前场景。云端强制 1080p、30 fps、Cycles，视频素材只作为输入，不自动混音。

```sh
python cloud.py plan --region asia-northeast1 --zone b --folder ../shot --entry main.blend --first 1 --last 10
```

只使用可信脚本。工作进程有专用桶的读写权限。不要在输入目录放其他素材或密钥，检查上传清单。隐藏文件和缓存会跳过，符号链接及非允许格式会被拒绝。大工程要为解压、帧和成品预留工作盘空间。

Spot 中断后先确认原作业已停止。保持项目、桶、源码版本、输入字节、相对路径、帧段、入口和 GPU 参数一致，重新 plan。结尾随机八位之前的前缀相同才会恢复原帧。默认重试 0，--retry 1 允许额外一次尝试，会提高估价。恢复时会下载已有帧并跳过它们。对象生命周期可能使旧帧过期。不要并发写同一前缀。实际被抢占后的端到端恢复尚未验证。

## 常见故障

| 现象 | 处理 |
|---|---|
| SCHEDULED 且无帧 | 查 Batch statusEvents。库存不足可等候，或清理后重新查询容量。不要并行提交相同工程。 |
| RebootRequired 或找不到 reboot | 曾在通用驱动安装器遇到。保留工作脚本中的 Debian 包安装路径，避免在工作脚本内重启。 |
| nvidia.ko 加载失败 | 曾遇到 Batch 默认 R550。检查实际驱动分支、内核头文件和 DKMS 状态，G4 需要 R580 或以上。 |
| 无 OptiX | 检查 libnvoptix1、设备枚举和 Blender 版本。 |
| status 查不到作业 | 核对项目、区域、作业名和终端登录状态。断网后先查原作业。 |
| 自动下载失败 | 先查状态，成功后用 download 补下载，避免再付一次计算费。 |

## 费用与退出

云端 maxRunDuration 限制单次任务运行，包含脚本安装依赖，不含排队。客户端从提交开始计时，按每次任务限时乘以尝试次数，再加 5 分钟请求删除。Ctrl+C 也会尝试取消。断网或进程被强制结束可能使客户端保护失效。不要仅靠关闭窗口停机。

在控制台核对项目或执行下列只读检查，替换 YOUR_PROJECT_ID。只检查本作业关联资源。释放可能延迟，已完成的 Batch 记录可以保留。

```sh
gcloud compute instances list --project=YOUR_PROJECT_ID
gcloud compute instance-groups managed list --project=YOUR_PROJECT_ID
gcloud compute disks list --project=YOUR_PROJECT_ID
```

确认已下载所需文件，临时桶内对象到期后会异步删除且无软删除恢复。完全停用时再核实桶已空、移除专用角色绑定和账号，不要影响其他项目资源。账单以 Google 结算明细为准。

参考 [Batch GPU](https://docs.cloud.google.com/batch/docs/create-run-job-gpus) · [驱动下限](https://docs.cloud.google.com/compute/docs/gpus/install-drivers-gpu) · [NVIDIA 内核模块](https://docs.nvidia.com/datacenter/tesla/driver-installation-guide/610/kernel-modules.html) · [容量建议](https://docs.cloud.google.com/compute/docs/instances/view-vm-availability)
