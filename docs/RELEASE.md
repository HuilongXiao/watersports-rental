# 发布清单（RELEASE CHECKLIST）

> 唯一分支 `main`。用户没说「推送」就不升版本、不打 tag、不推送。
> 版本号默认补丁位 +1（例：1.2.15 → 1.2.16），四处必须完全一致。

## 一、改四处版本号
- [ ] `frontend/src/pages/CatalogSettings.tsx` 的 `APP_VERSION`
- [ ] `CHANGELOG.md` 最新一条标题（`## vX.Y.Z`）
- [ ] `docker-compose.nas.yml` 镜像标签 `watersports-rental:X.Y.Z`
- [ ] `docker-compose.cloud.yml` 镜像标签 `watersports-rental:X.Y.Z`

## 二、本地验证
- [ ] 后端测试全绿：`cd backend && ..\.venv\Scripts\python.exe -m pytest -q`
- [ ] 前端构建通过：`cd frontend && npm run build`
- [ ] 版本一致性检查 exit 0：`python scripts/check_version.py`

## 三、知识图谱
- [ ] 重建：`graphify update .`（产物 `graphify-out/` 已被 `.gitignore` 忽略，不提交）

## 四、提交与打标签
- [ ] 提交并推送 `main`
- [ ] 打附注标签并推送：`git tag -a vX.Y.Z -m "vX.Y.Z"` → `git push origin vX.Y.Z`

## 五、腾讯云上线（Portainer）
- [ ] Portainer → Stacks → watersports-rental → **Update the stack**（会重新克隆 GitHub 并构建镜像）
- [ ] 容器起来后打开页面抽查
- nginx 属独立的 `edge` 项目，不参与本次更新，不受影响

## 六、已知风险
- Portainer 拉取 GitHub 偶尔 TLS 超时：失败直接重试即可；**创建**失败不会删除现有容器。
- 但**更新已存在的 Stack** 失败会先删容器，务必在低峰期操作。

## 七、严禁
- [ ] 不手动修改 Portainer 里 nginx（edge）相关配置
- [ ] 不动 `watersports-manager` 这个残留 Stack 记录
