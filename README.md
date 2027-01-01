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
# 修改 .env 中两个数据库密码
docker compose up -d --build
```

浏览器访问 `http://127.0.0.1:8787`。

开发模式：

```bash
cd frontend && npm install && npm run dev
cd backend && python -m venv .venv
# 激活环境后：pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Windows 如果尚未启用 WSL2 / Hyper-V，也可以先不用 Docker：设置
`ENVIRONMENT=development` 后，API 会在 Redis 不可用时自动使用进程内后台任务，数据保存到 SQLite。
前端仍然运行在 `http://127.0.0.1:5173`，该模式适合本地试用，不建议直接用于公网生产环境。

API：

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

服务器只有 2 核 CPU 时，API 保持 2 workers，搜索 worker 保持 1 个；不要盲目增加进程数。

## 搜索性能策略

查询接口先创建任务并立即返回，不再同步等待全部平台。完整调查在 worker 中执行，前端每秒轮询任务状态。后续可将轮询替换为 SSE。

性能上限主要受第三方搜索源限流影响，因此不承诺首次查询 10000 倍加速。该版本的可验证目标是：已缓存任务毫秒级返回，首屏任务创建小于 200ms，完整报告不阻塞 API 进程，单个数据源超时不影响其他来源。

## 安全与运维

- 不把 `.env`、数据库密码和报告数据提交到 Git。
- `/healthz` 用于容器存活探针，`/readyz` 用于依赖检查。
- MySQL 和 Redis 使用独立持久化卷。
- 生产环境只通过 OpenResty 暴露前端端口，不直接暴露 MySQL、Redis、FastAPI。
- 升级前备份 MySQL 卷，并保留上一版镜像。
