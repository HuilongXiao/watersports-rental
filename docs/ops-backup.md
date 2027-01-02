# 异地备份（NAS 主动拉取）

## 架构

NAS 主动通过 `rsync over SSH` 从腾讯云服务器拉取数据（脚本 `scripts/backup-from-cloud.sh`）。
云服务器不开放任何新端口、不反向连接 NAS，因此只需要云服务器 **22 端口可达**（当前已开放）。

拉取内容（落在 NAS 的 `LOCAL_BASE` 下）：
- `data/` —— SQLite 数据库、secrets、logs
- `backups/` —— 云端自身生成的备份
- `snapshots/rental_app-YYYYMMDD.db` —— 每天一份数据库快照，保留最近 30 份

## 一次性配置

1. 云服务器上生成（或复用）一对 SSH 密钥，只用于备份。
2. 把 NAS 的公钥写入云服务器 `~/.ssh/authorized_keys`。建议单独建一个只读用户或加 `command=` 限制；不想改服务器就用 `ubuntu` 账户。
3. NAS 上放好私钥：`chmod 600 ~/.ssh/watersports_backup`。
4. 手动跑一次验证：`./scripts/backup-from-cloud.sh`，确认 `data/`、`snapshots/` 有内容。

## 定时

NAS 上 `crontab -e` 加一行（每天 03:30，日志追加到本地文件）：

```
30 3 * * * /path/to/backup-from-cloud.sh >> /path/to/backup.log 2>&1
```

群晖等不直接给 crontab 的系统：控制面板 → 任务计划 → 新增 → 计划的任务 → 用户定义的脚本，做等价配置（时间 03:30，命令同上）。

## 恢复

1. 从 NAS 的 `snapshots/` 取对应日期：`rental_app-YYYYMMDD.db`。
2. 拷回云服务器 `$CLOUD_BASE/data/rental_app.db`（覆盖前先备份当前库）。
3. 重启容器：`docker restart watersports-rental`。

## 风险说明

当前云端的 `backups/` 与 `data/` 在同一块磁盘上，磁盘损坏会同时失效。本方案解决的只是「异地副本」问题，
不替代云端自身的备份；NAS 与云服务器两端都应保留至少一份可用副本。
