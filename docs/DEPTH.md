# 市集寄售商品同款归并的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“旧海报”，查找当前有效叫法“纸品寄售”并保留位置。 | lexicon | `src/stallresale/resale_intent/contracts.py` `src/stallresale/resale_intent/phrases.py` `src/stallresale/resale_intent/service.py` | `tests/test_resale_intent.py` |
| M2 目录增量与签发 | 市集寄售校验员隔离坏行，签发或恢复周末市集旧品寄售记录相关名册。 | stage、publish、restore | `src/stallresale/consignment_sheets/contracts.py` `src/stallresale/consignment_sheets/changes.py` `src/stallresale/consignment_sheets/service.py` | `tests/test_consignment_sheets.py` |
| M3 准入和限制 | 冻单寄售和陈列尺寸不足过滤后再做同款归并。窗口与限制版本按请求时刻读取。 | restrictions | `src/stallresale/display_quality/contracts.py` `src/stallresale/display_quality/eligibility.py` `src/stallresale/display_quality/service.py` | `tests/test_display_quality.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | resale | `src/stallresale/item_neighbors/contracts.py` `src/stallresale/item_neighbors/matching.py` `src/stallresale/item_neighbors/service.py` | `tests/test_item_neighbors.py` |
| M5 特征兼容 | 按采样和到达双时点读取成交估计分，并提供明确的目录兜底。 | observations | `src/stallresale/price_history/contracts.py` `src/stallresale/price_history/history.py` `src/stallresale/price_history/service.py` | `tests/test_price_history.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排同款归并后的曝光牌位。 | resale | `src/stallresale/duplicate_slots/contracts.py` `src/stallresale/duplicate_slots/selection.py` `src/stallresale/duplicate_slots/service.py` | `tests/test_duplicate_slots.py` |
| M7 签发和回读 | 生成同款归并后的曝光牌位的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/stallresale/display_labels/contracts.py` `src/stallresale/display_labels/audit.py` `src/stallresale/display_labels/service.py` | `tests/test_display_labels.py` |
| M8 报价撤回与重签裁决 | 实测报价按撤回编号幂等撤回；撤回与测价并发都落账；旧回执保留当时报价；按依据优先级重新签发牌位并写明报价依据。 | quote_withdrawal | `src/stallresale/quote_withdrawals/contracts.py` `src/stallresale/quote_withdrawals/basis.py` `src/stallresale/quote_withdrawals/service.py` `src/stallresale/storage.py` `src/stallresale/duplicate_slots/selection.py` | `tests/test_quote_withdrawal.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/stallresale/resale_intent/service.py` | `tests/test_resale_intent.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/stallresale/display_quality/eligibility.py` | `tests/test_display_quality.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/stallresale/consignment_sheets/service.py` | `tests/test_consignment_sheets.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/stallresale/item_neighbors/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/stallresale/price_history/history.py` | `tests/test_price_history.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/stallresale/item_neighbors/service.py` | `tests/test_item_neighbors.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/stallresale/resale_intent/phrases.py` | `tests/test_resale_intent.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/stallresale/item_neighbors/matching.py` | `tests/test_item_neighbors.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/stallresale/item_neighbors/service.py` | `tests/test_item_neighbors.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/stallresale/display_labels/audit.py` | `tests/test_display_labels.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-55 | 撤回与另一笔有效测价并发提交 | 乐观世代让后到的一笔 409 丢失 | 撤回写入独立台账并以 `BEGIN IMMEDIATE` 串行化，观测版本继续追加，两笔都生效 | `src/stallresale/quote_withdrawals/service.py` `src/stallresale/storage.py` | `tests/test_quote_withdrawal.py::TestQuoteWithdrawalFlow::test_concurrent_withdrawal_and_valid_measurement_both_take_effect` |
| TRAP-56 | 同一撤回编号原样重试（含并发重试） | 重复撤回产生多条记录或重复生效 | 撤回编号主键 + 单据摘要校验，重放返回 `duplicate`，同编号异单 409 | `src/stallresale/quote_withdrawals/service.py` | `tests/test_quote_withdrawal.py::TestQuoteWithdrawalFlow::test_same_withdrawal_number_verbatim_retry_applies_once` |
| TRAP-57 | 撤回后回读已签回执 | 换版校验把历史回执一律拦成 `edition_changed`，当时报价消失 | 回执为不可变快照，撤回台账不进入绑定版本；回读返回签发时的报价与依据 | `src/stallresale/display_labels/audit.py` `src/stallresale/desk.py` | `tests/test_quote_withdrawal.py::TestQuoteWithdrawalFlow::test_signed_receipt_remains_queryable_with_the_then_quote` |
| TRAP-58 | 代表件最后一笔实测被撤回 | 停发牌位使可售同款查不到，或裸用同款价把品相价差带入报价 | 保留牌位，按“代表实测→同簇实测品相校正→目录兜底并标注”裁定，新回执写清 `quote_basis` | `src/stallresale/quote_withdrawals/basis.py` `src/stallresale/duplicate_slots/selection.py` | `tests/test_quote_withdrawal.py::TestQuoteWithdrawalFlow::test_withdrawal_reissues_slot_with_condition_aligned_basis` |
| TRAP-59 | 撤回单生效边界与历史查询 | 未来生效的撤回提前抹掉早期决策的报价 | 撤回按 `effective_at <= 查询时刻` 过滤，观测版本不可变 | `src/stallresale/price_history/service.py` `src/stallresale/storage.py` | `tests/test_quote_withdrawal.py::TestQuoteWithdrawalFlow::test_withdrawal_is_invisible_before_its_effective_time` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
