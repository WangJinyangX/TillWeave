# TillWeave

**多门店净销售为什么下降？从可比门店查到商品、退款和库存记录。**

TillWeave 是面向总部运营、区域经理、门店及数据管理员的经营分析应用。将 CSV 原始交付、质检、销售退款对账、同店分析、经营告警与人工复盘连起来。库存用于核对缺货时段，不提供采购下单或进货管理。数据缺失单独呈现，不把缺数当作零销售；经营计算由数据和业务规则决定，AI 是按需调用的只读调查助手，**普通应用不依赖模型或 API Key**。

[业务示例](#从净销售下降-700-元查到门店证据) · [使用流程](#从数据导入到经营复盘) · [快速启动](#启动完整应用) · [系统架构](#架构与源码入口) · [部署手册](docs/deployment.md) · [发布验收](docs/release-acceptance.md) · [构建阶段核验](docs/build-stage-evidence.md)

## 从净销售下降 700 元查到门店证据

合成场景中，总部有两家授权门店。B 店的支付和商品行各缺一片，两期同店比较都先排除 B 店。A 店本期净销售 **1,260 元**，上周同一时段 **1,960 元**，可比差额 **-700 元**。

![合成经营总览：A 店少 700 元，B 店等待补片](docs/images/demo-overview.png)

| 调查步骤 | 可核对的发现 |
| --- | --- |
| 对账 | A 店支付少了 600 元，成功退款多了 100 元，合计解释净销售差额。招牌饭实付少了 480 元，已包含在支付差额内，不再重复相加。 |
| 下钻 | 招牌饭从上周同期的 30 份降到 6 份，少卖 24 份。缺货前少卖 8 份，缺货期间少卖 14 份，恢复供货后又少卖 2 份。 |
| 核实 | 店长可以直接查看分时销量。启用[只读调查助手](#可选的只读调查)后，选择「核对我的判断」→「全是缺货造成的吗？」，点开引用核对缺货前的 8 份差额。仅凭缺货记录无法解释全部下降。 |
| 处置 | 总部可以分派异常；店长确认、记录措施和生效时间，再查看次日及下周可比时段。前后对比不是措施净收益的因果证明。 |

**门店视角 · 招牌饭的分时证据**

![招牌饭的商品实付、库存与分时销量对照](docs/images/demo-store.png)

两图取自 [v1.0.0 的合成演示实拍](https://github.com/WangJinyangX/TillWeave/tree/v1.0.0/docs/images)，分别展示桌面总览和窄屏门店分析。[v1.1.2 发布验收](docs/release-acceptance.md#v112)在独立环境复核了 700 元差额和 B 店缺片。

## 从数据导入到经营复盘

| 环节 | 用户与结果 |
| --- | --- |
| 数据导入 | 数据管理员上传授权门店的 CSV 交付片段，后台校验摘要、行数及控制金额，缺片明确反馈，补片后可发布或重算。 |
| 经营报告 | 总部运营、分析师或区域经理查看时段总览、同店差额、日报、周月报、区域目标达成及授权 CSV 导出。两期不可比的门店不进入差额合计，数据缺口独立展示。 |
| 证据调查 | 手工下钻核对支付、成功退款、商品贡献、库存与交易；范围、输入修订与指标版本用于复核。需要时在门店分析中开启[可选的只读调查](#可选的只读调查)。 |
| 人工跟进 | 获授权人员接手经营告警、分派、记录措施并复盘，可在跨日工作台及站内通知查看。企业管理员维护门店、营业日历、主来源及成员权限，审计员核对已提交操作。 |

在多店调查中，点开门店或商品的证据可核对该店自己的两期记录。支付、退款与净销售分列；商品行有缺口时，不把其他门店的变化解释成这家店的原因。详见[调查证据与适用限制](docs/reference.md)。

权限依据企业、角色、区域或门店与单项授权共同确定，企业管理员不默认拥有销售查看权。详见[业务规则与接口](docs/reference.md)，包括[上传队列](docs/reference.md#上传任务队列)、[周期报表](docs/reference.md#周期报表)、[指标版本](docs/reference.md#指标版本)及[措施复盘](docs/reference.md#措施复盘)。

## 启动完整应用

**安装正式版** [Releases](https://github.com/WangJinyangX/TillWeave/releases/latest) · [GitHub Packages](https://github.com/WangJinyangX?tab=packages&repo_name=TillWeave)。当前正式发行版 [v1.1.2](https://github.com/WangJinyangX/TillWeave/releases/tag/v1.1.2) 提供[固定源码包](https://github.com/WangJinyangX/TillWeave/releases/download/v1.1.2/tillweave-source-v1.1.2.zip)、[源材料校验](https://github.com/WangJinyangX/TillWeave/releases/download/v1.1.2/SOURCE-SHA256SUMS)及[容器摘要清单](https://github.com/WangJinyangX/TillWeave/releases/download/v1.1.2/container-manifest.json)。版本匹配的预构建镜像、发行覆盖文件及 PostgreSQL 本机构建步骤见[正式镜像安装](docs/deployment.md#使用预构建镜像)。

以下为源码构建的默认快速启动。准备 Docker（Linux 容器）、Compose v2.30+ 和 POSIX shell；Windows 可用 Docker Desktop 与 Git Bash。选定源码版本，以仓库根目录作为工作目录。首次安装必须使用一个未使用的 Compose 项目名，以隔离数据卷和默认网络。

通过机密管理器向 shell 注入四个不同的单行随机口令 `TW_DB_ADMIN`、`TW_DB_MIGRATE`、`TW_DB_API`、`TW_DB_WORKER`。保留原口令，以后使用同一数据卷时不得重新生成；不要把真实值写入仓库、命令历史或日志。[配置说明与 PowerShell 方式](docs/deployment.md#准备独立环境)。

```sh
# 使用没有现有数据卷的项目名，例如 tillweave-demo-dev
export COMPOSE_PROJECT_NAME=tillweave-demo-dev
unset TW_DB_VERIFIED_REF TW_IMAGE_FILE
docker compose -f compose.yaml config -q &&
  docker compose -f compose.yaml build &&
  docker compose -f compose.yaml up -d --no-build --pull never --wait &&
  docker compose -f compose.yaml ps -a
```

确认 DB、API、Web 健康，Worker 正常运行，迁移任务退出 0。访问 [http://127.0.0.1:8080/](http://127.0.0.1:8080/)（如占用可在首次启动前设置 `TW_WEB_PORT`）。默认只有 Web 端口映射到本机回环地址，数据库及可选调查服务不暴露到公网。没有默认登录账号，也不会自动写入业务数据。

### 导入空库演示

仅在独立的空合成环境执行，保留启动时的项目名和数据库配置。使用 16 至 72 位随机英文字母、数字、下划线或短横线设置 `TW_DEMO_PASSWORD`，演示账户共用该口令；**不能在已有业务库调用此脚本**。

```sh
sh demo/install.sh
```

1. 使用 `viewer` 登录甲企业，打开「选择已发布时段」，查全部日期，选 **2026-12-08 · demo · 18:00–20:00**。
2. 查看 A 店支付、退款及招牌饭库存和分时销量，再回总览查看 B 店的数据缺口。补片后才允许恢复对应可比范围。乙企业 A 店本期净销售是 140 元，缺少上周基准，可比门店为 0 家。
3. 使用 `dispatcher` 分派、`captain` 接手；另有 `auditor`、`uploader` 和 `operator` 的授权操作。演示与真实数据不混用，重复安装不重置已完成演示库的账号和业务。

日报核定、目标发布及区域排名不由空库演示预置，可通过[浏览器联调](CONTRIBUTING.md#浏览器联调)在隔离环境使用合成场景验证。

### 自行创建平台和企业

如果不使用演示，按[一次性平台初始化](docs/deployment.md#自行创建平台和企业)建立独立新环境，然后通过[平台管理接口](docs/reference.md#平台管理)开通企业管理员及组织、成员和数据来源。两种初始化方式只能选择一种；平台身份没有自动获得企业业务数据权限。

## 可选的只读调查

人工对账、报表、告警与下钻无需任何模型。开启调查后，Agent 可以在预设问题范围内协助核对「解释这次变化」或「核对我的判断」。API 绑定人员、企业、门店范围、指标版本，负责金额与必查工具/证据检查；模型只接收脱敏事实，不能直连数据库、直接写入处置或替代业务授权。点击引用时重新验证权限与证据版本。

该功能采用独立 Python Agent 及 `gpt-5.4-mini-2026-03-17`；调查最多取证六次，限时 30 秒。数据缺口先确认，已发送请求即使取消也可能产生费用。只有明确允许模型调用及费用的场景才按[可选 Agent 部署](docs/deployment.md#可选的只读调查)配置。真实模型验收和普通 CI 的模拟响应分开记录，不承诺任意输入、模型或生产结果。

## 架构与源码入口

```mermaid
flowchart LR
    user[浏览器] --> web[Vue · Nginx]
    web --> api[Spring Boot API]
    api --> db[(PostgreSQL)]
    worker[Python Worker] -->|领取任务 · 对账发布| db
    migrate[迁移任务] --> db
    api -.->|可选只读调查| agent[Python Agent]
    agent -.->|脱敏事实| model[外部模型]
```

| 模块 | 职责 |
| --- | --- |
| [web](web/) | 登录、组织、数据导入、报表、调查和人工跟进，按 `src/features/` 划分业务工作区 |
| [api](api/) | Java 21 / Spring Boot，权限、查询、报表、调查编排与业务状态复核 |
| [worker](worker/) | Python 3.13，文件质检、事实对账、计算发布与数据库任务租约 |
| [db](db/) | PostgreSQL 18.7，角色、迁移、租户行级约束和隔离回归 |
| [agent](agent/) | 可选模型通信与结构化响应校验，独立 [评测](agent/evaluation/) |
| [compose.yaml](compose.yaml) · [deploy](deploy/) | 默认应用编排、数据库共享配方、可选调查场景；服务专属 Dockerfile 跟随模块 |
| [demo](demo/) · [scripts](scripts/) | 合成演示批次与[数据库备份和恢复](docs/recovery.md) |
| [tests](tests/) | 跨服务、浏览器、双 Worker、迁移恢复与只读调查验收，见[开发指南](CONTRIBUTING.md) |

## 版本、运行与维护

- [正式发布验收](docs/release-acceptance.md)：构建与 CI、源码与四个正式镜像、安全与许可、独立全新安装、合成业务、分段实际模型、数据恢复与限制。发布结果以对应 Tag 和实际附件为准，[VERSION](VERSION) 是源码当前版本。
- [部署与排错](docs/deployment.md)：正式镜像、源码构建、PowerShell、可选 Agent，以及停止与重启。停止不删除数据卷；已有数据务必沿用原项目名、卷及合法机密。不可把独立演示当作真实环境测试。
- [数据库升级与恢复](docs/recovery.md)：升级、独立恢复和回退。历史发布说明在对应 Release，不把旧版本的模型评测和性能结果当作当前实时结果。
- [参与开发](CONTRIBUTING.md) · [安全问题报告](SECURITY.md) · [第三方组件](THIRD_PARTY_NOTICES.md) · [MIT 许可](LICENSE)。
