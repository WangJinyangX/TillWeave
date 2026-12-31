# 部署与可选调查

本手册补充[项目首页](../README.md)的默认快速启动。命令在与目标版本匹配的源码根目录执行；Docker 使用 Linux/amd64 容器、Compose v2.30+，需要 POSIX shell（Windows 可用 Docker Desktop 与 Git Bash）。`VERSION` 是当前源码版本；正式预构建镜像和所有 release 覆盖文件必须来自与其一致的已发布标签，不能混用。

## 启动方式选择

| 方式 | 适用场景 |
| --- | --- |
| [公开正式镜像](#使用预构建镜像) | 正式版本已有完整 Release 附件，优先复用 API、Web、Worker 的固定摘要；数据库仍在本机构建 |
| [源码构建](#从源码构建) | 开发、验证未发布提交或不能获取对应镜像时；从锁定输入构建全部默认服务 |
| [可选 Agent](#可选的只读调查) | 普通应用已经正常启动，确实需要外部模型调查时；不属于默认启用服务 |

当前正式版为 [v1.1.2 Release](https://github.com/WangJinyangX/TillWeave/releases/tag/v1.1.2) · [固定源码包](https://github.com/WangJinyangX/TillWeave/releases/download/v1.1.2/tillweave-source-v1.1.2.zip) · [源材料校验](https://github.com/WangJinyangX/TillWeave/releases/download/v1.1.2/SOURCE-SHA256SUMS) · [正式摘要清单](https://github.com/WangJinyangX/TillWeave/releases/download/v1.1.2/container-manifest.json)。各版本实际验收见[发布验收](release-acceptance.md)。从[正式 Release 入口](https://github.com/WangJinyangX/TillWeave/releases/latest)选择所需版本。运行、开发与恢复的输入分别核实，禁止混用其他版本的镜像或旧编排。

## 准备独立环境

在仓库根目录执行。首次安装选择未使用的 Compose 项目名，避免连接已有卷。通过本机机密管理器向当前 shell 注入四个不同的单行随机值。不要把实际值写进仓库或命令历史。

| 环境变量 | 用途 |
| --- | --- |
| `TW_DB_ADMIN` | PostgreSQL 管理员口令 |
| `TW_DB_MIGRATE` | 迁移角色口令，首次开通平台时还需在终端交互输入 |
| `TW_DB_API`、`TW_DB_WORKER` | API 与 Worker 各自的数据库口令 |
| `TW_WEB_PORT` | 可选，本机网页端口，默认 8080 |

## 使用预构建镜像

在 [GitHub Releases](https://github.com/WangJinyangX/TillWeave/releases) 选择与 `VERSION` 一致的正式标签（例如 `VERSION` 是 `1.1.2`，则对应 `v1.1.2`）。若该版本还没有正式发行或附件尚不可用，请从源码构建。使用同一标签的正式 `tillweave-source-v<版本>.zip`，先按该版 `SOURCE-SHA256SUMS` 校验，再解压源码；从同一个 Release 下载 `compose.release.yml`、`SHA256SUMS` 和 `container-manifest.json`，放到源码根目录。不要将旧附件与新源码混用。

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

## 从源码构建

仓库当前源码使用根目录 `compose.yaml` 作为完整应用默认入口；数据库迁移定义由 `deploy/compose/database.yaml` 共享，可选调查服务位于 `deploy/compose/agent.yaml`。数据库和迁移使用同一由源码中 `deploy/docker/postgres/` 构建的 PostgreSQL 18.7 维护镜像，不由本项目在 GHCR 单独分发。该配方由同一维护者的 [ManuLattice](https://github.com/WangJinyangX/ManuLattice) 数据库构建资源改编。镜像使用 TillWeave 标签，原组件许可文件安装到 `/usr/share/licenses/tillweave-postgres/`。首次构建需能访问固定基础镜像和依赖仓库，明确构建数据库而非复用历史本地镜像。使用新终端或先取消 `TW_IMAGE_FILE`。

POSIX / Git Bash 的默认完整应用命令见[首页快速启动](../README.md#启动完整应用)。

如使用 PowerShell，先清除仅供测试的镜像覆盖，逐步检查原生命令退出码；任何构建失败都不继续启动旧镜像：

```powershell
$env:COMPOSE_PROJECT_NAME = 'tillweave-app-dev'
Remove-Item Env:TW_DB_VERIFIED_REF,Env:TW_IMAGE_FILE -ErrorAction SilentlyContinue
docker compose -f compose.yaml config -q
if ($LASTEXITCODE -ne 0) { throw 'Compose configuration failed' }
docker compose -f compose.yaml build
if ($LASTEXITCODE -ne 0) { throw 'Image build failed; do not start old images' }
docker compose -f compose.yaml up -d --no-build --pull never --wait
if ($LASTEXITCODE -ne 0) { throw 'Compose startup failed' }
```

## 检查启动结果

确认 `migrate` 已正常退出（退出码 0），数据库、API 和 Web 健康，Worker 正在运行。打开 [本机网页](http://127.0.0.1:8080/)，更改端口时同步调整地址。仅网页端口映射到本机回环地址。首次启动没有默认登录账号。

**空库只选一种初始化方式：** [导入合成演示](../README.md#导入空库演示)或下方自行创建平台。普通启动不会自动导入演示或重置用户。

## 自行创建平台和企业

仅在未导入演示的新环境执行一次。确认项目和数据库正确，在受控终端运行以下命令；镜像安装沿用该版本的启动 Compose 参数。按提示输入平台登录名、新口令和迁移角色口令。

```sh
# 源码构建后的初始化
docker compose -f compose.yaml run --rm --no-deps --pull never api --init-platform
# 若使用预构建镜像，改用对应发行覆盖文件（两条命令只选一条）
# docker compose -f compose.yaml -f "$TW_IMAGE_FILE" run --rm --no-deps --pull never api --init-platform
```

按[平台管理接口](reference.md#平台管理)开通企业及首位管理员，再配置组织、授权成员并导入已结束时段的数据。平台身份不自动获得企业业务权限。

## 可选的只读调查

手工下钻不依赖模型。需要核对假设时，可在门店分析中选择「解释这次变化」或「核对我的判断」，也可先选定商品及区间。点击引用可重新校验权限、版本和证据，再查看对应明细。

- Spring Boot API 绑定企业、人员、范围及版本，计算金额，校验必查工具和引用。模型不能直接访问数据库或写入处理结果。
- Python Agent 使用 `gpt-5.4-mini-2026-03-17`，基于脱敏事实调用覆盖、对比、商品贡献、交易和复盘工具。只支持预设问题。调查最多取证六次，限时 30 秒。
- 两期不可比时先显示缺口。已发送的外部请求即使取消或遇到版本变化也可能产生费用。遇到版本冲突时，等补传完成后点击「刷新调查范围」，核对刷新后的门店、商品和时段，再决定是否重新提问。

如需启用，先确认允许向外部模型提供脱敏事实并承担费用。另准备随机内部令牌 `TW_AGENT_TOKEN` 和 `TW_MODEL_KEY_FILE`，后者是仓库及构建上下文之外的受限密钥文件路径。源码构建或预构建镜像二选一，之后查看状态、日志和停止时也带上相同的 Compose 文件组合。

```sh
unset TW_DB_VERIFIED_REF
python -m agent.materials prepare &&
  docker compose -f compose.yaml -f deploy/compose/agent.yaml build &&
  docker compose -f compose.yaml -f deploy/compose/agent.yaml up -d --no-build --pull never --wait
```

源码构建先验证已发布的维护依赖对应源码/NOTICE与 wheel、原 15 个纯 Python wheel，不在构建中使用新的依赖解析或非官方镜像。已发布镜像仅拉取的流程不需执行此准备步骤。


如果已经按上面的预构建方式启动基础应用，下载相同发行版本的 `compose.agent.release.yml`，与同一 `SHA256SUMS` 校验，然后只拉取调查服务镜像并启动同版组合，不重建已取得的应用或数据库：

```sh
export TW_AGENT_IMAGE_FILE=compose.agent.release.yml
grep '  compose\.agent\.release\.yml$' SHA256SUMS | sha256sum -c - &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" -f deploy/compose/agent.yaml -f "$TW_AGENT_IMAGE_FILE" config -q &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" -f deploy/compose/agent.yaml -f "$TW_AGENT_IMAGE_FILE" pull --policy always agent &&
  docker compose -f compose.yaml -f "$TW_IMAGE_FILE" -f deploy/compose/agent.yaml -f "$TW_AGENT_IMAGE_FILE" up -d --no-build --pull never --wait
```

调查服务的健康检查仅检查本地配置。实际模型验收和普通 CI 的模拟响应分开记录，见[调查服务](reference.md#调查服务)与[合成数据模型验收](../CONTRIBUTING.md#合成数据模型验收)。

## 停止、排错与限制

以下命令适用于未启用调查服务的当前源码完整应用。使用正式镜像或可选调查服务时，保留启动时的 Compose 文件组合和项目名。

```sh
docker compose -f compose.yaml logs --tail 50 migrate api worker
docker compose -f compose.yaml stop
```

- **网页打不开**　先查服务状态与端口冲突。迁移失败时保留原卷，先查看迁移日志。分享日志前移除机密和业务数据。
- **没有可比门店**　检查日期、来源、完整交付、上周同段、日历和过期版本。已发布不保证可比较。补传可能使同店其他窗口的调查失效。
- **再次启动或升级**　停止不会删除数据卷。再次启动沿用原项目名、Compose 文件与原数据库口令（或既有受限机密文件），重新执行相应启动命令。修改环境变量不会重设已有角色口令。Worker 观察到 SIGTERM/SIGINT 的停止请求后不再开始下一次领取；已经开始的领取及实际获得的租约沿原流程处理。若运行环境强制终止未完成任务，按[任务租约](reference.md#重算任务)在原租约到期后恢复。升级前先停止写入、验证备份并阅读[恢复手册](recovery.md)。
- **验证边界**　本机验证使用 Docker Desktop 的 Linux amd64 容器和合成数据。窄屏截图来自 Chromium 模拟视口。真人使用效果、真机访问与生产容量仍未验证。
