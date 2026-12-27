# TillWeave 工程协作约定

本文件适用于整个仓库。TillWeave 是面向企业和门店的经营分析与只读调查助手；业务规则由数据、API 及用户权限决定，模型不能替代业务授权或提交人工处置。

## 模块与边界

| 组件 | 阅读入口与约束 |
| --- | --- |
| Java API | `api/src/main/java/io/tillweave/`；事务内明确租户，校验企业、角色、门店访问和可变状态。 |
| 数据库 | `db/migrations/`；不改已应用迁移，新增连续编号，保留旧数据与恢复能力。 |
| Worker | `worker/`；区分原始事件、最新修订与指标版本；退款按成功日计入，时间窗口左闭右开，缺数不是零。 |
| Web | `web/src/features/`；按组织、报表、调查、跟进和数据导入划分，入口及共享契约在 `web/src/`。 |
| Agent | `agent/service.py` 只与模型通信并验证响应；API 校验权限、金额和证据。`agent/evaluation/` 是独立合成验收，不作为运行模块。 |
| 部署 | 根目录 `compose.yaml` 为默认入口；`deploy/compose/database.yaml`、`deploy/compose/agent.yaml` 管理可组合配方，服务专属 Dockerfile 跟随组件。 |

## 验收与运维边界

- `db/test/` 只存 PostgreSQL 测试与夹具。跨服务入口放在 `tests/`，覆盖文件、浏览器夹具和压测客户端分别归入 `compose/`、`fixtures/`、`load/`。数据库备份和隔离恢复共用 `scripts/database.sh`。
- 测试先确认独立项目无同名资源，再注册退出清理。持久化套件在最后一次重建验证完成前必须保留自己的卷。日常卷、预存卷与用户备份不属于测试清理范围。

## 开发与验证

- 修改前检查当前分支、工作区、最新主线与现有 PR；从最新 `origin/main` 建立独立主题分支，保留其他检出及未完成工作。
- 缺陷修复先确认行为和影响范围；修改后检查完整差异、格式、测试与相关文档，提交前执行 `git diff --cached --check`。PR 写清验证结果及未验证项。
- 依据 [CONTRIBUTING.md](CONTRIBUTING.md) 使用隔离的合成数据。数据库、Worker、API 和 Web 对应 `sh tests/integration.sh`、`sh tests/integration.sh worker`、`sh tests/integration.sh api`、`sh tests/integration.sh web`；Web 先按开发文档构建并准备浏览器。
- 整栈与持久化适用 `sh tests/app.sh`、`sh tests/compose.sh`，迁移与恢复适用 `sh tests/recovery.sh`，混合负载适用 `sh tests/load.sh`。保持权限、事务、版本、业务数据及原有测试范围。
- Agent 优先验证离线契约及模拟模型；仅在明确授权的隔离环境、合成资料与合成身份下调用真实模型，区分模拟、缓存、真实结果、失败与降级。不可自动重发付费模型请求。

## 安全与交付

- 不将真实凭据、业务数据、私有日志、备份或本机维护材料提交或纳入构建及发布制品；不要在日常数据库上运行演示、测试、恢复演练或压力任务。
- 保留待处理状态及历史证据；数据升级与恢复以 [恢复手册](docs/recovery.md) 为准，独立验证回退条件，禁止以空库替代已有数据。
- 合并、发布和升级不属于常规开发权限。需要相应授权、适用测试与 CI 通过，并明确精确源码、候选制品的身份、实际依赖、许可与对应材料。不要以仅提交代码、CI 通过或缺少告警代替真实发布验收。
- 对外分发与升级前核对 [README.md](README.md)、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 及实际入口、版本和摘要。保留 [MIT LICENSE](LICENSE) 和第三方原有权利；安全问题通过 [SECURITY.md](SECURITY.md) 说明的渠道处理。
