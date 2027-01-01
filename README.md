# 企鉴 · 企业风险查询（现代化版本）

这是企鉴的生产化重构版本，面向 1Panel / Docker Compose 部署。

## 技术栈

- 前端：Vue 3、TypeScript、Vite
- API：FastAPI、Pydantic 2、SQLAlchemy 2
- 数据库：MySQL 8.4
- 任务与缓存：Redis 7、RQ
- 反向代理：Nginx（可由 1Panel OpenResty/Caddy 统一接入 HTTPS）
- 搜索适配：`backend/legacy_engine` 中的现有公开数据源模块，通过后台 worker 执行

## 目录

```text
backend/
  app/             FastAPI API、任务模型、搜索 worker
  legacy_engine/   已验证的公开数据源适配器
frontend/          Vue 3 + TypeScript + Vite
infra/             生产部署配置
compose.yaml       API、worker、MySQL、Redis、前端
```

## 本地启动

```bash
cp .env.example .env
# 设置 APP_PASSWORD 和两个数据库密码，生产环境要配 HTTPS
docker compose up -d --build
```

容器监听 `127.0.0.1:8787`，生产模式通过 HTTPS 站点登录。已有 MySQL 库升级前请备份，并执行
`ALTER TABLE search_jobs MODIFY report_json LONGTEXT NULL;`，以容纳大于 64 KiB 的报告。新建库和 SQLite 无需操作。

Windows 本地开发可在仓库根目录运行以下命令，先在本机 .env 中设置 APP_PASSWORD。

```powershell
python -m pip install -r backend/requirements.txt
New-Item -ItemType Directory -Force backend/data
$env:ENVIRONMENT = "development"
$env:DATABASE_URL = "sqlite:///./backend/data/qijian.db"
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
# 在第二个终端从仓库根目录启动前端
npm --prefix frontend ci
npm --prefix frontend run dev -- --host 127.0.0.1
```

Windows 如果尚未启用 WSL2 / Hyper-V，也可以先不用 Docker：设置
`ENVIRONMENT=development` 后，API 直接使用进程内后台任务，数据保存到 SQLite。
前端仍然运行在 `http://127.0.0.1:5173`，该模式适合本地试用，不建议直接用于公网生产环境。

## 模型与报告

登录后进入「AI 服务」，选择预设或填写兼容接口、密钥和模型名，测试连接。自动评估默认开启，旧版配置升级后也会开启，可随时关闭。浏览器按站点和端口隔离保存配置。直连模式由浏览器请求服务商，转发模式经本服务访问公网 HTTPS 接口。

新查询取得首批全称匹配资料或可分析的工商字段时，浏览器会发送本次公开资料进行初评。简报默认先展开「本次评估依据」。资料或覆盖范围变化时会再综合评估一次，联网深查和逐条复核另计，模型请求可能产生费用。初评失败不影响公开检索。切换到完整调查或关闭简报会停止当前浏览器后续补查及模型调用，已完成的基础报告仍可从查询记录打开。

## API

使用 `POST /api/login` 登录并保留会话 Cookie。POST 请求须携带 `X-Qijian: 1` 和 JSON 请求体。

- `GET /healthz`：进程存活检查
- `GET /readyz`：MySQL / Redis 就绪检查
- `POST /api/v2/search/jobs`：创建异步查询任务
- `GET /api/v2/search/jobs/{id}`：查询任务进度和报告

## 1Panel 部署

1. 在服务器创建目录并上传本仓库，或在 1Panel 的 Git 管理中拉取仓库。
2. 复制 `.env.example` 为 `.env`，设置强密码。
3. 在“容器”中选择 Compose 项目，指向仓库根目录的 `compose.yaml`。
4. 启动后将 OpenResty 网站反向代理到 `127.0.0.1:8787`。
5. 在 1Panel 申请 HTTPS 证书，并把站点强制跳转 HTTPS。
6. 观察 `web`、`api`、`worker`、`db`、`redis` 五个服务的健康状态。

登录会话密钥和多轮补查状态保存在 API 进程内，当前部署使用 1 个 API 进程和 1 个搜索 worker。API 重启后需要重新登录。

## 搜索性能策略

首次检索直接展示已返回的资料。工商、股权、司法、平台索引和公开正文分阶段汇总，详情页区分全称命中、别名线索、来源受限和未检出。前端携带上次进度轮询，进度未变时不重复下载报告。

首次查询不从历史报告补数。索引和自动补查设置等待上限，外部站点限流、登录要求及网络延时会影响结果和耗时。数据库中已有的快照可在查询记录中独立查看。

## 安全与运维

- 不把 `.env`、数据库密码和报告数据提交到 Git。
- `/healthz` 用于容器存活探针，`/readyz` 用于依赖检查。
- MySQL 和 Redis 使用独立持久化卷。
- 生产环境只通过 OpenResty 暴露前端端口，不直接暴露 MySQL、Redis、FastAPI。
- 升级前备份 MySQL 卷，并保留上一版镜像。
