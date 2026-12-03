# 值班操作

市集寄售校验员可在终端用 `PYTHONPATH=src python3 -m stallresale demo --dirty` 复核登记册变更。

1. 查看 `initial` 下的业务结果及其版本。`changes.feed.rejected` 列出应退回的数据行。
2. 使用 `current.binding` 核对新目录、词典、限制和观测世代。`signals.reason` 告知某个建议所用的兜底来源。
3. 使用新的请求编号重试被版本变化拦下的回读。若需要恢复目录内容，先通过 `versions` 取当前世代，再用 `load restore` 提交恢复请求。

`sample_data/working_register.json` 是值班开始时的登记。`sample_data/operational_changes.json` 给出来源重发、冲突条目、过期时段及迟到的观测。运行目录 `state/` 存放 SQLite 持久化数据。启用多进程查询时只共享数据库卷，避免运行中复制 WAL 文件。

## 实测报价撤回与牌位重签

1. 撤回某条实测报价时，用 `sample_data/quote_withdrawal.json` 为模板填写 `withdrawal_id`（当班唯一编号）、`identifier` 与目标观测坐标；坐标不确定时只给 `identifier`，系统撤回该条目最新一笔实测。
2. 经管理入口提交：`PYTHONPATH=src python3 -m stallresale load quote_withdrawal <撤回单>`（HTTP 为 `POST /api/admin/quote_withdrawal`，带 `SEARCH_OPERATOR_KEY`）。同一编号原样重试返回 `duplicate: true` 且只生效一次；同编号换内容会得到 409 `withdrawal_conflict`，需换新编号。
3. 撤回与新测价并发到达时两笔都会落账，无需人工串行。撤回后用**新的 `request_id`** 重新执行 `resale` 查询取得重签回执；旧 `request_id` 的回执仍可 `receipt` 回读，其中是签发当时的报价。
4. 核对新回执顶层 `quote_basis.slots` 与每个 `display_groups[].quote_basis`：`representative_measured` 为代表件实测；`same_style_condition_adjusted` 为同款实测经品相校正，`condition_adjustment.peers` 可对账原始价差；`catalog_fallback` 表示簇内已无有效实测、仅用目录兜底。若出现 `same_style_quotes_cross_condition_grades` 警示，应安排补测代表件报价。
