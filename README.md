# TillWeave

TillWeave 是面向多门店企业的经营分析应用。总部运营可以比较同店净销售，追查交易、商品与库存证据，店长可以接手异常、记录措施并复盘。系统把数据未交齐的门店单独列出，避免将缺数当作零销售。

[本机启动](#启动完整应用) · [第一次体验](#导入空库演示) · [只读调查](#可选的只读调查) · [业务规则与接口](docs/reference.md) · [开发与测试](CONTRIBUTING.md) · [升级与恢复](docs/recovery.md)

## 从净销售下降 700 元查到门店证据

合成场景中，总部能看两家店。B 店的支付和商品行各少一片，两期同店合计都先排除 B 店。A 店本期净销售为 1,260 元，上周同一时段为 1,960 元。

![经营总览显示可比门店 1 家，A 店少 700 元，B 店等待补片](docs/images/demo-overview.png)

1. **先核对收付。** A 店支付少了 600 元，成功退款多了 100 元，合计解释了净销售的 700 元差额。招牌饭实付少了 480 元，这部分已经计入支付差额。
2. **再核对缺货假设。** 招牌饭在缺货时段少卖 14 份，缺货前有货时也少卖 8 份。只看缺货记录无法解释全部差异。
3. **把处理交给门店。** 运营分派异常后，店长可确认、记录措施与生效时间，等次日和下周可比时段发布后再看变化。前后对比不能证明措施带来的净收益。

<details>
<summary>查看窄屏门店分析</summary>

![招牌饭的商品实付、库存与分时销量对照](docs/images/demo-store.png)

</details>

## 按角色使用

| 使用者 | 可以完成的工作 | 规则与接口 |
| --- | --- | --- |
| 总部运营、区域经理、分析师 | 查看时段总览、日报、周月报和区域达成情况，按权限导出快照 | [窗口指标](docs/reference.md#窗口指标) · [周期报表](docs/reference.md#周期报表) |
| 店长和分派人员 | 从跨日工作台或站内通知进入告警，核实、交接、记录措施和复盘 | [人工处理](docs/reference.md#人工核实和处理) · [复盘](docs/reference.md#措施复盘) |
| 数据管理员 | 在授权门店导入 CSV、补片、重算，按权限核定重叠窗口 | [上传](docs/reference.md#上传任务队列) · [日报与核定](docs/reference.md#门店日报) |
| 企业管理员 | 设置区域、门店、主来源、营业日历、商品和成员权限，检查接入缺项 | [组织设置](docs/reference.md#配置组织) · [权限](docs/reference.md#分配成员权限) |
| 审计员 | 核对本企业已提交操作及任务状态 | [操作审计](docs/reference.md#操作审计) |

权限按当前企业、角色、区域或门店以及单项授权共同确定。企业管理员没有默认销售查看权。日目标由获授权的总部运营发布。日报要求明确的统计起始日、营业日历和主来源，缺数据或目标会影响周期结果与排名。

## 启动完整应用

可使用 [GitHub Packages](https://github.com/WangJinyangX?tab=packages&repo_name=TillWeave) 的 Linux/amd64 镜像或从源码构建。两种方式都需要 Docker 的 Linux 容器、Docker Compose v2.30+ 和 POSIX shell。Windows 可使用 Docker Desktop 和 Git Bash。完整栈不要求宿主安装 Java、Node.js 或 Python，默认不调用外部模型。

| 目的 | 入口 |
| --- | --- |
| 只检查空库、迁移和角色隔离 | 按[贡献指南](CONTRIBUTING.md#验证完整应用)先准备并扫描本地 DB 镜像，再在仓库根目录运行 `sh db/test.sh` |
| 自动检查完整应用，结束后停止测试容器 | [运行 `sh db/test-app.sh`](CONTRIBUTING.md#验证完整应用) |
| 自己登录并操作 | 按下方步骤启动，再选择合成演示或自行建账 |

[VERSION](VERSION) 记录这份源码的应用版本，API 构建版本与 Web 包及锁文件同步校验；Worker 与调查服务使用共同源码提交和 OCI 版本标识。正式交付以 [GitHub Releases](https://github.com/WangJinyangX/TillWeave/releases) 中与该版本对应的标签、附件及校验值为准。尚无对应正式发行版时，请使用下方源码构建方式，不要混用其他版本的镜像。

### 准备独立环境

在仓库根目录执行。首次安装选择未使用的 Compose 项目名，避免连接已有卷。通过本机机密管理器向当前 shell 注入四个不同的单行随机值。不要把实际值写进仓库或命令历史。

| 环境变量 | 用途 |
| --- | --- |
| `TW_DB_ADMIN` | PostgreSQL 管理员口令 |
| `TW_DB_MIGRATE` | 迁移角色口令，首次开通平台时还需在终端交互输入 |
| `TW_DB_API`、`TW_DB_WORKER` | API 与 Worker 各自的数据库口令 |
| `TW_WEB_PORT` | 可选，本机网页端口，默认 8080 |

### 使用预构建镜像

在 [GitHub Releases](https://github.com/WangJinyangX/TillWeave/releases) 选择与 `VERSION` 一致的正式标签（例如 `VERSION` 是 `1.1.0`，则对应 `v1.1.0`）。若该版本还没有正式发行或附件尚不可用，请从源码构建。使用同一标签的源码归档，下载该版本的 `compose.release.yml`、`SHA256SUMS` 和 `container-manifest.json`，放到解压后的源码根目录。不要将旧附件与新源码混用。

预构建的四个应用镜像使用发行版本固定的 GHCR 摘要；默认只拉取 API、Web、Worker，可选 Agent 单独拉取。数据库由同版源码中的固定 PostgreSQL 配方在本机显式构建，迁移服务使用同一数据库镜像，不另行从 GHCR 拉取数据库。先从该版 Release 对应的 Git 提交确认完整 40 位提交 SHA，将其导出为环境变量 `TW_DB_SOURCE_REVISION`，并准备上一节所述的四个口令；下面以 Git Bash 或其他 POSIX shell 执行。若校验、拉取、数据库构建或启动失败，不继续执行后续步骤。

```sh
export COMPOSE_PROJECT_NAME=tillweave-app-dev TW_IMAGE_FILE=compose.release.yml
export TW_DB_SOURCE_VERSION="v$(cat VERSION)"
unset TW_DB_VERIFIED_REF
: "${TW_DB_SOURCE_REVISION:?请先导出正式版本的源码提交 SHA}" &&
grep '  compose\.release\.yml$' SHA256SUMS | sha256sum -c - &&
  grep '  container-manifest\.json$' SHA256SUMS | sha256sum -c - &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" config -q &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" pull --policy always api web worker &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" build db &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" up -d --no-build --pull never --wait &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" ps -a
```

保留 `TW_IMAGE_FILE`，空库演示也会使用同版 Worker。按发行附件中的镜像摘要、来源提交和版本核对获取结果。已启用调查服务时另使用同版的 `compose.agent.release.yml`，见[可选的只读调查](#可选的只读调查)。

旧版 [v1.0.0](https://github.com/WangJinyangX/TillWeave/releases/tag/v1.0.0) 属于历史部署布局，请阅读[该标签的 README](https://github.com/WangJinyangX/TillWeave/blob/v1.0.0/README.md)，使用其 Compose 文件和原始附件。旧附件仍包含账号更名前的镜像地址；先按该版校验原件，再以 `ghcr.io/wangjinyangx/` 替换 `ghcr.io/w205614/` 生成本地副本，不改变镜像摘要。不可把旧版 Compose 文件用于新版源码。

### 从源码构建

仓库当前源码使用根目录 `compose.yaml` 作为完整应用默认入口；数据库迁移定义由 `deploy/compose/database.yaml` 共享，可选调查服务位于 `deploy/compose/agent.yaml`。数据库和迁移使用同一由源码中 `deploy/docker/postgres/` 构建的 PostgreSQL 18.7 维护镜像，不由本项目在 GHCR 单独分发。 该配方复用同一维护者的 [ManuLattice](https://github.com/WangJinyangX/ManuLattice) 数据库构建资源；其配方来源标签与原许可文件保留，TillWeave 应用镜像和业务数据独立。首次构建需能访问固定基础镜像和依赖仓库，明确构建数据库而非复用历史本地镜像。使用新终端或先取消 `TW_IMAGE_FILE`。

```sh
export COMPOSE_PROJECT_NAME=tillweave-app-dev
unset TW_DB_VERIFIED_REF
docker compose -f compose.yaml config -q &&
  docker compose -f compose.yaml build &&
  docker compose -f compose.yaml up -d --no-build --pull never --wait &&
  docker compose -f compose.yaml ps -a
```

PowerShell 中同样先清除仅供测试的镜像覆盖，逐步检查原生命令退出码；任何构建失败都不继续启动旧镜像：

```powershell
$env:COMPOSE_PROJECT_NAME = 'tillweave-app-dev'
Remove-Item Env:TW_DB_VERIFIED_REF -ErrorAction SilentlyContinue
docker compose -f compose.yaml config -q
if ($LASTEXITCODE -ne 0) { throw 'Compose configuration failed' }
docker compose -f compose.yaml build
if ($LASTEXITCODE -ne 0) { throw 'Image build failed; do not start old images' }
docker compose -f compose.yaml up -d --no-build --pull never --wait
if ($LASTEXITCODE -ne 0) { throw 'Compose startup failed' }
```

### 检查启动结果

确认 `migrate` 已正常退出（退出码 0），数据库、API 和 Web 健康，Worker 正在运行。打开 [本机网页](http://127.0.0.1:8080/)，更改端口时同步调整地址。仅网页端口映射到本机回环地址。首次启动没有默认登录账号。

**空库只选以下一种初始化方式。** 想直接体验请先导入演示。已经创建平台账号的数据库无法再安装空库演示。

### 导入空库演示

仅在独立合成环境中使用。保留相同的项目名和数据库机密，另提供环境变量 `TW_DEMO_PASSWORD`，使用 16 至 72 位随机英文字母、数字、下划线或短横线。所有演示身份共用该口令。

```sh
sh demo/install.sh
```

1. 用 `viewer` 登录甲企业，点击「选择已发布时段」，查全部日期，选择 **2026-12-08 · demo · 18:00–20:00**。同一天另有退款和更正样例。
2. 查看 A 店的支付、退款和招牌饭分时销量，核对上面的 700 元差额。回到总览查看 B 店缺片，再切换乙企业查看同一天的 `demo` 时段。乙企业 A 店本期净销售为 140 元，由于缺少上周基准，可比门店为 0 家。
3. 需要交接时分别用 `dispatcher` 分派、`captain` 处理。另有 `auditor` 查审计、`uploader` 补传和 `operator` 重算。可操作范围因账号而异。

演示安装提供时段比较所需的合成批次，不预置企业管理员、日目标、主来源和全部专项权限。日报核定、区域排名、目标发布等场景可通过[浏览器联调测试](CONTRIBUTING.md#浏览器联调)验证。自动测试结束后会停止临时服务。

普通启动不会导入演示。安装脚本拒绝已有租户或账号的非演示库。已完成的演示库重复安装不会重置账号或数据。

### 自行创建平台和企业

仅在未导入演示的新环境执行一次。确认项目和数据库正确，在受控终端运行以下命令；镜像安装沿用该版本的启动 Compose 参数。按提示输入平台登录名、新口令和迁移角色口令。

```sh
# 源码构建后的初始化
docker compose -f compose.yaml run --rm --no-deps --pull never api --init-platform
# 若使用预构建镜像，改用对应发行覆盖文件（两条命令只选一条）
# docker compose -f compose.yaml -f "$TW_IMAGE_FILE" run --rm --no-deps --pull never api --init-platform
```

按[平台管理接口](docs/reference.md#平台管理)开通企业及首位管理员，再配置组织、授权成员并导入已结束时段的数据。平台身份不自动获得企业业务权限。

## 可选的只读调查

手工下钻不依赖模型。需要核对假设时，可在门店分析中选择「解释这次变化」或「核对我的判断」，也可先选定商品及区间。点击引用可重新校验权限、版本和证据，再查看对应明细。

- Spring Boot API 绑定企业、人员、范围及版本，计算金额，校验必查工具和引用。模型不能直接访问数据库或写入处理结果。
- Python Agent 使用 `gpt-5.4-mini-2026-03-17`，基于脱敏事实调用覆盖、对比、商品贡献、交易和复盘工具。只支持预设问题。调查最多取证六次，限时 30 秒。
- 两期不可比时先显示缺口。已发送的外部请求即使取消或遇到版本变化也可能产生费用。遇到版本冲突时，等补传完成后点击「刷新调查范围」，核对刷新后的门店、商品和时段，再决定是否重新提问。

如需启用，先确认允许向外部模型提供脱敏事实并承担费用。另准备随机内部令牌 `TW_AGENT_TOKEN` 和 `TW_MODEL_KEY_FILE`，后者是仓库及构建上下文之外的受限密钥文件路径。源码构建或预构建镜像二选一，之后查看状态、日志和停止时也带上相同的 Compose 文件组合。

```sh
unset TW_DB_VERIFIED_REF
docker compose -f compose.yaml -f deploy/compose/agent.yaml build &&
  docker compose -f compose.yaml -f deploy/compose/agent.yaml up -d --no-build --pull never --wait
```

如果已经按上面的预构建方式启动基础应用，下载相同发行版本的 `compose.agent.release.yml`，与同一 `SHA256SUMS` 校验，然后只拉取调查服务镜像并启动同版组合，不重建已取得的应用或数据库：

```sh
export TW_AGENT_IMAGE_FILE=compose.agent.release.yml
grep '  compose\.agent\.release\.yml$' SHA256SUMS | sha256sum -c - &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" -f deploy/compose/agent.yaml -f "$TW_AGENT_IMAGE_FILE" config -q &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" -f deploy/compose/agent.yaml -f "$TW_AGENT_IMAGE_FILE" pull --policy always agent &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" -f deploy/compose/agent.yaml -f "$TW_AGENT_IMAGE_FILE" up -d --no-build --pull never --wait
```

调查服务的健康检查仅检查本地配置。实际模型验收和普通 CI 的模拟响应分开记录，见[调查服务](docs/reference.md#调查服务)与[合成数据模型验收](CONTRIBUTING.md#合成数据模型验收)。

## 架构与源码入口

```mermaid
flowchart LR
    user[浏览器] --> web[Vue 与 Nginx]
    web --> api[Spring Boot API]
    api --> db[(PostgreSQL)]
    worker[Python Worker] --> db
    migrate[迁移任务] --> db
    api -.->|按需调查| agent[Python Agent]
    agent -.->|脱敏事实| model[外部模型]
```

| 目录 | 职责 |
| --- | --- |
| [web](web/) | 登录、企业切换、报表、证据下钻与人工处理；前端按组织、报表、调查、跟进与数据导入划分至 `src/features/` |
| [api](api/) | 会话、权限、查询、调查编排和写入前的版本复核 |
| [worker](worker/) | 文件质检、交付入账、窗口计算、发布和任务领取 |
| [agent](agent/) | 与外部模型通信并验证结构化响应；独立真实模型验收脚本位于 `evaluation/` |
| [db](db/) | 数据库角色、迁移、租户行级策略与隔离测试 |
| [demo](demo/) · [ops](ops/) | 合成批次与空库演示、数据库备份和恢复 |
| [deploy/compose](deploy/compose/) · [compose.yaml](compose.yaml) | 数据库共享定义、可选调查场景和完整应用默认编排 |

## 停止、排错与限制

以下命令适用于未启用调查服务的当前源码完整应用。使用正式镜像或可选调查服务时，保留启动时的 Compose 文件组合和项目名。

```sh
docker compose -f compose.yaml logs --tail 50 migrate api worker
docker compose -f compose.yaml stop
```

- **网页打不开**　先查服务状态与端口冲突。迁移失败时保留原卷，先查看迁移日志。分享日志前移除机密和业务数据。
- **没有可比门店**　检查日期、来源、完整交付、上周同段、日历和过期版本。已发布不保证可比较。补传可能使同店其他窗口的调查失效。
- **再次启动或升级**　停止不会删除数据卷。再次启动沿用原项目名、Compose 文件与数据库口令，重新执行启动命令。修改环境变量不会重设已有角色口令。升级前先停止写入、验证备份并阅读[恢复手册](docs/recovery.md)。
- **验证边界**　本机验证使用 Docker Desktop 的 Linux amd64 容器和合成数据。窄屏截图来自 Chromium 模拟视口。真人使用效果、真机访问与生产容量仍未验证。

## 版本与验收

当前正式版本为 [v1.1.0](https://github.com/WangJinyangX/TillWeave/releases/tag/v1.1.0)。本版完成工程目录、服务部署、源码职责、可复验交付和模型验收的整理。四个应用镜像采用固定摘要，数据库继续由同版源码固定配方在本地构建。

详细的构建与安全检查、公开全新安装、合成业务、真实模型分段结果、旧库恢复和未验证范围，见[发布验收](docs/release-acceptance.md)。

## 开发与参与

[业务规则与接口](docs/reference.md) · [贡献与测试](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [第三方组件](THIRD_PARTY_NOTICES.md) · [MIT 许可](LICENSE)
