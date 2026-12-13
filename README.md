# Blender + RTX PRO 6000 Spot

用 Google Cloud Batch 在一台 G4 Spot 工作机上执行 Blender Python 建模、Cycles OptiX 渲染、逐帧保存和 FFmpeg 合成。默认示例完全由 [Python 代码](demo/scene.py) 生成，不需要下载素材或在本机安装 Blender。

**首次使用先跑离线计划。** 克隆、测试和 plan 不创建云资源。只有明确执行初始化或 submit 才会改动云环境。新电脑只需重新登录并选择项目，不要重复初始化同一个项目。

## 1 · 取得代码

安装 Git 和 Python 3.11+。提交任务另需 [Google Cloud CLI](https://cloud.google.com/sdk/docs/install)。项目仅用 Python 标准库。所有命令从仓库根目录执行。

```sh
git clone https://github.com/tinywall27/blender-g4-spot.git
cd blender-g4-spot
```

已有副本用 git pull --ff-only 更新。跨电脑续渲前先用 git rev-parse HEAD 确认版本相同，保留原工程文件。

### Windows · PowerShell

```powershell
python --version
python -m unittest
python cloud.py plan --region asia-northeast1 --zone b --minutes 25
gcloud auth login
$env:RENDER_PROJECT = Read-Host "Google Cloud project ID"
gcloud projects describe $env:RENDER_PROJECT
```

如使用 Python Launcher，下面命令里的 python 换为 py -3。确认 gcloud.cmd 在 PATH 中。无需在 Windows 安装 Bash，worker.sh 只在云端 Debian 执行。

### macOS · Linux

```bash
python3 --version
python3 -m unittest
python3 cloud.py plan --region asia-northeast1 --zone b --minutes 25
gcloud auth login
export RENDER_PROJECT='替换成你的项目ID'
gcloud projects describe "$RENDER_PROJECT"
```

下文命令在这些平台把 python 换成 python3。项目 ID 使用控制台中的 ID，不能填显示名称。

### iPhone · iPad

在 Safari 普通窗口打开 [Google Cloud Shell](https://shell.cloud.google.com/)，必要时请求桌面网站。用终端执行第 1 步的 clone 命令，然后按 Linux 步骤操作。Cloud Shell 使用当前 Google 登录，按网页提示授权即可，跳过 gcloud auth login。确认 Python 版本。可用 tmux new -s render 启动会话，断线后用 tmux attach -t render 恢复。若终端不兼容，可从 iOS 通过 SSH 连接自己的电脑运行相同命令。

成功后从 Cloud Shell 文件菜单下载作业名对应的 MP4 到“文件”，也可在 [Cloud Storage](https://console.cloud.google.com/storage/browser) 找到对应前缀下的 result.mp4。手机仅用于控制。关闭页面、会话过期或远端终端退出可能中断本地看护，云端任务时限仍由 Batch 执行。参阅 [Cloud Shell 限制](https://docs.cloud.google.com/shell/docs/quotas-limits)。

## 2 · 首次配置和配额

使用已关联结算账号、有默认网络和外网访问能力的独立项目。以下步骤会启用服务、创建账号、授权、创建存储桶。先阅读 [初始化脚本](setup_cloud.py)，核实项目与权限。逐条执行，出现错误先停下查原因。

```sh
python setup_cloud.py apis
python setup_cloud.py identity
python setup_cloud.py roles
python setup_cloud.py bucket --region asia-northeast1
python setup_cloud.py access
python cloud.py quota --region asia-northeast1
```

需有服务启用、创建服务账号、修改项目 IAM 和桶管理权限。专用工作账号 g4-render-worker 只有 Batch 上报、日志写入和专用桶对象读写角色。提交者另需 Batch 作业管理、对该账号的 actAs、桶读写、读配额和日志的权限。账号创建后 IAM 可能需要时间传播。桶名为项目 ID 加 -g4-render-tmp，统一访问、禁止公开、关闭软删除，对象满一天进入异步删除流程。只使用新建的专用临时桶。若初始化中断，检查桶归属、生命周期和权限，切勿直接复用陌生同名桶。

全球 GPU 至少空余 1 张，同时目标区域需要 1 张 PREEMPTIBLE_NVIDIA_RTX_PRO_6000_GPUS 额度。在 [配额控制台](https://console.cloud.google.com/iam-admin/quotas) 按 Compute Engine 服务查找并申请。按需、虚拟工作站和 Spot 额度分开。配额充足仍可能缺货。

## 3 · 先查容量，再估价

```sh
gcloud beta compute advice capacity --project=YOUR_PROJECT_ID --provisioning-model=SPOT --instance-selection-machine-types=g4-standard-48 --target-distribution-shape=ANY --size=1 --zones=asia-northeast1-b
python cloud.py plan --region asia-northeast1 --zone b --minutes 25
```

把 YOUR_PROJECT_ID 换成实际项目 ID。需要 gcloud beta 组件。obtainability 越高越容易获得实例，estimatedUptime 是预计可运行时间，两者都不保证成功。支持东京 b、新加坡 a/b、爱荷华 b/c/f。复刻东京时务必显式指定区域，省略区域默认爱荷华。桶和工作机建议同区。

**价格是历史快照。** 东京示例按每小时 2.11344 美元、25 分钟任务和 5 分钟余量，加小样杂费 0.15 美元，估计 1.207 美元。每次先核验[现价](https://cloud.google.com/products/compute/pricing/accelerator-optimized)，需要时更新 cloud.py 的 SPOT 表。大文件、下载、跨区、日志、税费和释放延迟另算。--approve 只检查估价，脚本单次最大接受 2 美元，无法硬封顶账单。

## 4 · 明确接受费用后再执行

以下命令会上传并创建一个付费作业。仅运行一次。请记下 submit 输出的 r- 开头作业名。plan 的随机后缀不能用来查询实际任务。

```sh
python -u cloud.py submit --region asia-northeast1 --zone b --minutes 25 --approve 1.22
```

保持终端联网，成功会自动下载到当前目录。替换 JOB_ID 后可在另一终端查询。每个新终端都要设置相同的 RENDER_PROJECT。

```sh
python cloud.py status JOB_ID --region asia-northeast1
python cloud.py logs JOB_ID --region asia-northeast1
python cloud.py download JOB_ID --region asia-northeast1
```

如需停止，运行 python cloud.py cancel JOB_ID --region asia-northeast1。会删除作业记录，先留存必要日志。更多内容见 [东京实测、续渲与资源清理](RUNBOOK.md)。

仅同步方法与代码。不要向公开仓库提交任何项目配置、密钥、原始素材、场景文件、日志或成品。即使 Git 忽略了文件，提交渲染时仍可能上传输入目录的内容，请先检查 plan 列表。
