# 发布验收

## v1.1.2

[TillWeave v1.1.2](https://github.com/WangJinyangX/TillWeave/releases/tag/v1.1.2) · [固定源码 e236e56](https://github.com/WangJinyangX/TillWeave/commit/e236e560176bdd0857ad84cd61838480852e6b86) · [安装与校验](deployment.md#使用预构建镜像) · [恢复步骤](recovery.md)

### 交付与运行

| 环节 | 核验结果 |
| --- | --- |
| 源码与许可 | 源码包内 259 个文件逐一对照 Git 内容与模式。[对应源码索引](https://github.com/WangJinyangX/TillWeave/releases/download/v1.1.2/source-materials-index-v1.1.2.json)沿用 v1.1.0 的八份固定第三方材料，核对了原有内容证据、本次摘要、大小及匿名可达性。 |
| 发布 | [发布工作流](https://github.com/WangJinyangX/TillWeave/actions/runs/52074673204) 分发已验收的 Linux/amd64 应用归档。十份附件均已匿名取得并校验，见 [SHA256SUMS](https://github.com/WangJinyangX/TillWeave/releases/download/v1.1.2/SHA256SUMS)。 |
| 镜像 | 匿名拉取 API、Web、Worker、可选 Agent，允许复用缓存层。核对[平台清单与配置](https://github.com/WangJinyangX/TillWeave/releases/download/v1.1.2/container-manifest.json)、有序文件层及实际容器身份。数据库和迁移共用同版源码在本地构建的 PostgreSQL 镜像。 |
| 全新安装 | 从正式附件和镜像启动空库，验证 35 条迁移、重复安装合成案例、两店权限、700 元差额、B 店缺片和重启后的读回。 |
| 旧环境 | 在隔离环境恢复非生产旧库并重放迁移。沿用原数据卷升级，核对 37 张表的行数和内容指纹，应用登录与经营总览在重启后保持一致。 |

### 业务与模型

[工程验证](https://github.com/WangJinyangX/TillWeave/actions/runs/52071300259)涵盖 API、Web、业务栈、测试隔离与演示安装。合成环境验证了重复导入、退款、库存证据、权限隔离、数据库恢复和迁移故障回滚。Worker 正常停机约 2.38 秒，退出码为 0，同容器重启后队列和业务数据一致。

双 Worker 在 10 家门店、90,000 笔合成订单的 600 秒负载中完成 595 项任务。总览、下钻和导出的 p95 分别约为 71、58 和 51 毫秒。负载、停机与恢复使用[前一候选](https://github.com/WangJinyangX/TillWeave/compare/1db918b98ffe34bd9561810148ecc1dcf7b48a28...v1.1.2)，五张最终镜像的有序文件层相同，运行配置仅更新提交标识。合成结果不能预测生产容量。

真实模型只使用隔离合成数据，按场景分段验收。首次退款组遇到上游失败，缺少 HTTP 细节与可计量用量，补验通过。首次取消的组合断言失败，缺失的请求数和用量无法追补。[修正观察时序](https://github.com/WangJinyangX/TillWeave/pull/123)后，最终候选在一次请求后返回 `cancelled`，引用为空。撤权、停用与事实引用另行复验。以上为功能和引用检查，未作人工效果评分。

### 构建与检查范围

[四项 CodeQL 分析](https://github.com/WangJinyangX/TillWeave/actions/runs/52071300086)及五项工程检查通过。Trivy 0.77.0 的源码报告覆盖 98 条依赖记录和七份 Dockerfile 的 189 项配置检查，源码与五张最终运行镜像的现有报告均无发现。

API 用 Maven 3.9.16 与 JDK 21 构建 JAR，交付层使用 Temurin JRE 21。Web 用 Node 24.24.0 生成静态文件，由 nginx 提供服务。PostgreSQL 的下载、编译和运行阶段使用同一固定基础镜像，最终层安装四个 APK、编译得到的 gosu 及许可文件。Worker 和 Agent 各使用单阶段 Python 镜像。

最终构建复用了缓存。基础镜像原始层、Maven 与 Node 构建环境、数据库下载和编译阶段及测试镜像缺少独立安全报告。部分构建插件和开发依赖未列入源码报告，这些工具会影响构建输出，不能从成品检查推断其安全状态。

## 历史发行

[v1.1.1](https://github.com/WangJinyangX/TillWeave/blob/v1.1.2/docs/release-acceptance.md#v111) · [v1.1.0](https://github.com/WangJinyangX/TillWeave/blob/v1.1.2/docs/release-acceptance.md#v110) · [v1.0.0](https://github.com/WangJinyangX/TillWeave/blob/v1.0.0/README.md)
