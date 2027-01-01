# AGENTS.md

## 一、项目是什么
水上器材租赁管理系统：前端 React 18 + TypeScript + Vite + AntD 5，后端 FastAPI + SQLAlchemy + SQLite（金额一律整数分）。
单镜像 all-in-one（`Dockerfile.allinone`，FastAPI 同时托管前端静态文件，容器内监听 8000）。
部署两处：NAS 单容器（`docker-compose.nas.yml`，6688→8000）；腾讯云 `docker-compose.cloud.yml` 的 app + 独立 nginx 项目 `edge`。唯一分支 `main`。

## 二、四条开发规矩
1. 先问再改：需求不明确先问，一次只问最关键的一个问题；不许自行脑补，不许「顺手优化」没被要求的地方。
2. 简单至上：能用 50 行解决的不写 200 行；不为「更优雅」引入新依赖、新抽象、新状态库。
3. 手术式修改：每行改动都能追溯到用户原话；UI 任务只动展示层，不改后端、不改数据流、不改交互行为。
4. 目标可验证：把口头需求翻译成验收条件（打开哪个页面、看到什么、手机版和桌面版分别怎样），写出来再动手。

## 三、动手前必须先回答的三个问题
1. AntD 或项目现成组件能不能直接做？
2. 项目里有没有同类实现可以复用或照抄结构？
3. 必须新写时，最少几个文件？能不能不新增依赖？

这三个答案写在第一句回复里，然后再改代码。

## 四、现有轮子清单（不许重造）
- 网络请求（10 秒超时、GET 重试一次、/api/catalog 30 秒缓存）—— frontend/src/api.ts
- 手机版/桌面版判定 —— frontend/src/layoutMode.tsx（useLayoutMode）
- 全局设置读取与 sessionStorage 缓存 —— frontend/src/contexts/SettingsContext.tsx
- 列表快照与滚动位置恢复 —— frontend/src/utils.ts（saveOrdersSnapshot / readCustomersSnapshot）
- 金额、日期、时长格式化 —— frontend/src/utils.ts（fenToYuan / formatDateTime / formatDurationMinutes）
- 器材类型配色 —— frontend/src/utils.ts（TYPE_COLOR_OPTIONS / typeColorHex）
- 左上角悬浮圆形返回按钮 —— frontend/src/components/FloatingBackButton.tsx
- 设置待完善项（编号/数量）红点 —— frontend/src/settingsIssues.ts
- 未保存改动二次确认 —— frontend/src/unsavedGuard.tsx
- 天气卡片与未来一周预报 —— components/WeatherCard.tsx、components/WeeklyForecast.tsx
- 预订确认书生成 —— frontend/src/bookingLetter.ts
- 表头居中、单行表格、窄屏压缩 —— frontend/src/index.css
- 主框架导航与底部 TabBar —— frontend/src/components/AppLayout.tsx
- 权限校验依赖 —— backend/app/api/auth.py（require_permission / require_admin / require_role）
- Group 隔离 —— services 各模块 `_group_scope` + 请求头 X-Active-Group
- 增量迁移（启动幂等加列）—— backend/app/db/init_db.py 的 `_ADDITIVE_COLUMNS`
- CSV 导出（21 列、三处同格式）—— services/auto_export_service.py、api/reports.py
- 数据库备份与恢复 —— backend/app/services/backup_service.py

## 五、不可违反的硬约束
- 只保留 `main` 分支，不新建任何分支。
- 版本号四处一致（设置页 APP_VERSION、CHANGELOG 最新条、docker-compose.nas.yml、docker-compose.cloud.yml），默认补丁位 +1；升版本必须同时推送附注标签 vX.Y.Z。
- 用户没说「推送」就不提交、不推送、不升版本、不打 tag。
- 本地 Docker Desktop 改动后立即 `docker compose up -d --build` 供测试；云端 nginx 与 edge 项目不参与功能更新。
- 手机版与桌面版规则默认同时生效，差异必须走 `useLayoutMode()`，不得直接判断屏幕宽度。
- 颜色统一走 ConfigProvider token 或 index.css 变量，新增代码不得写死 hex。
- 不新增 UI 库，不引入 Redux 等状态库。
- 不改变现有页面布局结构，新增内容用最小占位，不移动原有字段或列。
- 所有接口必须做权限校验；所有数据查询必须按当前 active Group 隔离。
- 业务日按北京时间（UTC+8）区间过滤，禁止 `func.date(start_at)`。
- 请求必须带 10 秒超时；仅 GET 允许自动重试一次，写操作禁止重试。
- 禁止删除唯一的默认支付方式；支付方式 code 在同一 Group 内唯一。

## 六、这份文件不管什么
像素级 UI 规则 → docs/ui-rules.md
视觉规范 → docs/DESIGN.md
需求拷问模板 → docs/prompts/grill.md
