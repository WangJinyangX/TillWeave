# 第三方组件说明

TillWeave 自有源码按 [MIT](LICENSE) 许可提供。外部包和镜像保留各自的许可。下表用于定位随应用运行的组件及其声明。具体版本请核对对应提交的依赖文件和实际制品。

## 浏览器

[Vue](https://github.com/vuejs/core) 的 reactivity、runtime-core、runtime-dom 和 shared 使用 MIT 许可，版权归 Yuxi (Evan) You 所有。依赖版本见 [package-lock.json](web/package-lock.json)。生产构建使用 [Vite 的许可清单](https://vite.dev/config/build-options#build-license)，把打入浏览器代码的组件名、版本和许可全文写入 `web/dist/licenses.txt`，Web 服务以 `/licenses.txt` 提供该文件。分发静态资源时一并保留。

## Java API

依赖来源见 [pom.xml](api/pom.xml)。打包后可用 `jar tf` 查看 `BOOT-INF/lib/` 下的依赖，并检查各依赖的 `META-INF` 与对应版本 POM 中的许可和声明。

| 组件 | 许可及说明 |
| --- | --- |
| Spring Boot、Spring Framework、Spring Security、Tomcat、Micrometer | Apache-2.0，保留各模块附带的 BSD 等第三方声明 |
| HikariCP、Jackson、SnakeYAML、JSpecify、Commons Logging、Log4j | Apache-2.0 |
| PostgreSQL JDBC | BSD-2-Clause，保留驱动附带的第三方声明 |
| SLF4J、Checker Qual | MIT |
| [Logback](https://logback.qos.ch/license.html) | EPL-2.0 或 LGPL-2.1 |
| Jakarta Annotations API | EPL-2.0 或 GPL-2.0 含 Classpath Exception，详见包内许可 |

## Python

[Worker](worker/requirements.txt) 使用 [Psycopg](https://github.com/psycopg/psycopg) 和 psycopg-binary（LGPL-3.0）。二进制 wheel 另含 libpq 等原生库，核对目标平台 wheel 附带的许可和源码来源。

历史正式 v1.0.0 的 Linux/amd64 Worker 已有对应的 [wheel 来源索引](licenses/worker-wheel-sources.json)：上游构建日志记录了依赖锁中的 wheel 摘要、构建镜像摘要和原生库所属软件包版本；其中 libpq 缓存构建使用的 OpenSSL 版本与最终 wheel 实际捆绑版本不同，不能混同。索引记录六套对应 Alpine 配方及 27 项材料摘要（21 项小文件已核对，六个源码归档尚未下载核对）。这是历史来源证据，不是完整的对应源码分发包，也不证明新候选制品的实际内容。正式分发前仍须核验目标 wheel、原生库、许可全文、实际源码材料及最终镜像。

[只读调查服务](agent/requirements.txt) 使用 FastAPI、Pydantic、AnyIO、h11 等 MIT 组件，Starlette、Uvicorn、HTTPX、HTTPCore、Click、idna 等 BSD-3-Clause 组件，以及 certifi（MPL-2.0）和 typing_extensions（PSF-2.0）。保留各发行包的 `.dist-info` 及许可文件。

## 容器和分发

基础镜像与摘要见各应用 Dockerfile（[API](api/Dockerfile)、[Web](web/Dockerfile)、[Worker](worker/Dockerfile)、[调查服务](agent/Dockerfile)）及 [PostgreSQL 本地构建配方](deploy/docker/postgres/Dockerfile)、[固定公开构建输入](deploy/docker/postgres/inputs.lock.tsv)。[数据库定义](deploy/compose/database.yaml)中的数据库和迁移服务共享一份本地构建镜像；本项目不将其作为第五个 GHCR 应用镜像分发。配方复用同一维护者的 [ManuLattice](https://github.com/WangJinyangX/ManuLattice) 维护资源。TillWeave 的配方使用 `io.tillweave.*` 标签，保留 gosu 上游提交、工具链版本和[原组件许可材料](deploy/docker/postgres/licenses/)。构建工具、操作系统包、JRE、Python、Nginx、PostgreSQL 和 gosu 等组件各有独立的许可和源码来源。

分发镜像前，按目标架构和最终摘要复核软件清单、许可证全文、版权和 NOTICE，以及需要随附或提供的对应源码和获取方式。此处的索引仅描述源码仓库与构建方式。

## 交付过程使用的工具

- 受控报告使用改编自 [CampusEats](https://github.com/WangJinyangX/CampusEats) 的标准 OpenSSL CMS 封存工具（同一版权人和 MIT 许可），本仓使用独立收件证书。部分限定锁文件安装、平台识别和 Node 官方工具校验代码改编自 [CareContinuo](https://github.com/WangJinyangX/CareContinuo)，保留了[原 MIT 许可和作者声明](web/locked-tool/LICENSE-CareContinuo.txt)。这些脚本只支持本仓受审的特定锁和命令，不是通用包管理器。
- 前端构建使用 [Lightning CSS](https://github.com/parcel-bundler/lightningcss)（MPL-2.0）。本仓的[工具源码配方、固定来源和变更说明](docs/build-stage-evidence.md)可还原公共上游源码与维护后的 Cargo.lock。GNU/musl 编译阶段保留上游 LICENSE 与实际锁。它是生成静态 CSS 的构建工具，并非自动随页面分发的 WASM 或服务进程。若分发含二进制的构建制品，须随该制品提供与实际二进制一致的受许可源码、修改、许可证与适用依赖声明；不能仅引用主页。

### Maintained native Agent dependency

The Agent runtime uses the exact musllinux CPython 3.13 build of Pydantic Core
2.50.5+jy10.1 from the repository owner's [dependency-only release](https://github.com/WangJinyangX/ManuLattice/releases/tag/native-pydantic-core-2.50.5-jy10.1), not a PyPI release or a replacement of the original upstream requirements record.
The corresponding-source and NOTICE companion is SHA-256
`be09264a557053e81cbd886d079709dd61cc2c2ab5459ea03d14e8a99c3f8ced`;
the wheel is SHA-256 `900b7c6f3b59766fd2c9920c386d26d93eac8c23815515693c52f9007bac7988`.
Preparation verifies the source-first official asset identity, then the exact wheel;
the original other 15 dependencies remain independently pinned. The dependency companion
contains the maintained source, Cargo lock, attribution roles, applicable GCC/libgcc
corresponding source and notices, rebuild instructions and external native SBOM.
The source build selects and verifies the exact 68 notice/provenance files and places
them in `/usr/share/licenses/tillweave/maintained-pydantic-core/` in the Agent image.
Binary installed identity, runtime ABI, all-stage scan, and application-specific
distribution review remain separate required evidence. This dependency release is
not a TillWeave product release.
