# 市集寄售商品同款归并接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与陈列品类，`width_cm` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。

`at` 是 UTC Unix 秒，可省略。目录、词典和观测取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令和有效期均使用 `[opens, closes)`。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`width_cm`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 cent，在没有可用观测时使用。冻单寄售和陈列尺寸不足过滤后再做同款归并。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。相同编号和版本的相同操作可重试，提交到旧世代会得到 409。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

## 检索与在线特征

主通道采用超额词频相对背景，只统计可见且通过准入的目录。第二候选来源为 `ordered_titles`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `price_cents`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 cent，第 1 版的 yuan 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。在最近一次巡检的同采样分钟内用中位数降低误测影响。

## 实测报价撤回与牌位重签

`POST /api/admin/quote_withdrawal`（同效别名 `quote_withdrawals`、`withdraw_quote`、`withdraw_observation`；CLI 为 `python3 -m stallresale load quote_withdrawal <文件>`）提交一笔撤回单，字段为 `withdrawal_id`（撤回编号，读者无关的幂等键，最长 120）、`identifier`（被撤回报价所属寄售条目）、`effective_at`（省略时取服务时钟；撤回在 `effective_at <= 查询时刻` 后参与裁定）、`reason`，以及可选的 `target` 精确坐标 `sampled, received, schema, origin`（也可平铺在单据顶层）。给出完整坐标时只撤回该唯一观测键；不给坐标时撤回该条目最新一笔实测。目标不存在返回 404 `withdrawal_target_missing`。

撤回记录保存在独立的撤回台账中，观测版本本身保持只增不改：检索按查询时刻过滤已撤回的观测唯一键，因此历史观测版本与已签回执中的当时报价都不被改写。所有管理写入使用 `BEGIN IMMEDIATE` 串行化：撤回与另一笔有效测价并发提交时两笔都落账；同一 `withdrawal_id` 原样重试返回首笔结果并标记 `duplicate: true`，撤回只生效一次；同编号不同单据返回 409 `withdrawal_conflict`。并发的同编号重试同样只有一笔生效。

撤回后用**新的 `request_id`** 重新查询即重新签发牌位。只要同款簇内仍有通过准入的可售货品，牌位不因代表件最后一笔实测被撤回而停发。每块牌位的报价依据按固定优先级裁定，并写入新回执顶层 `quote_basis`（`policy` 与 `slots`）及每个 `display_groups[].quote_basis`：

1. `representative_measured`：代表件自身仍有有效实测，`quote_cents` 为其中位数报价，证据为其采样来源。
2. `same_style_condition_adjusted`：代表件实测已撤回或不可用，但同簇同款成员仍有有效实测；将每笔同款报价按品相对齐到代表件品级 `aligned = raw * (1 + condition_elasticity * (quality_head - quality_peer))`，受 `condition_adjustment_cap` 限幅后取中位数。`condition_adjustment.peers` 保留每笔原始价、品级差与对齐价，`evidence` 列出贡献观测；品级差超过 `condition_band` 时给出 `same_style_quotes_cross_condition_grades` 警示。此时该条目的 `signals` 采用对齐后的裁定报价，`source` 为依据代码。
3. `catalog_fallback`：整簇都没有有效实测时，保留牌位并采用代表件目录 `fallback`（cent），显式标注 `cluster_has_no_live_measurement`，绝不把它表述为实测价。

策略参数位于 `configs/policy.json`：`quote_basis_policy`、`condition_elasticity`（默认 1.0）、`condition_band`（默认 0.12）、`condition_adjustment_cap`（默认 0.5）。

已签回执是不可变快照：撤回发生后 `GET /api/resale/receipt` 仍可按原 `request_id` 读到撤回前签发的回执，其中 `signals` 与 `quote_basis` 保持当时报价与依据；撤回台账不进入回执绑定的目录、词典、限制、观测版本标记，因此不会触发 `edition_changed`。目录、词典、限制或观测的正常换版仍按下文规则使旧回执返回 409。

## 签发与反馈

`display_groups` 是最终列表，`selection` 是给市集寄售导览员的业务摘要。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、限制和观测版本。上游换版后旧回执返回 `edition_changed`，客户端以新请求编号重新查询。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。
