> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 市集寄售商品同款归并

市集寄售导览员提交周末市集旧品寄售记录，服务返回同款归并后的曝光牌位。每条建议带有效版本、检索来源和观测状态。冻单寄售和陈列尺寸不足过滤后再做同款归并。

## 本地运行

```sh
export PYTHONPATH=src
python3 -m stallresale demo
python3 -m stallresale demo --dirty
python3 -m unittest
pytest -q
```

`demo --dirty` 使用独立的临时库，先查询登记册，再签发含错误行的增量、变更限制与观测值，最后展示变化前后的结果与拒绝原因。

## 查询与发布

```sh
python3 -m stallresale seed
python3 -m stallresale resale '旧海报' --request-id local-example
python3 -m stallresale versions
python3 -m stallresale serve --seed
```

`--input` 可以读取由 `working_register.json` 的 `query` 对象另存的请求。`load` 接收登记、签发、恢复、词典、限制和观测 JSON。

## 实测报价撤回与牌位重签

```sh
python3 -m stallresale load quote_withdrawal sample_data/quote_withdrawal.json
python3 -m stallresale resale '旧海报' --request-id after-withdrawal
```

撤回单以 `withdrawal_id` 幂等：同一编号原样重试只生效一次，并发的撤回与另一笔有效测价都会落账。撤回后用新的请求编号重查，系统按“代表件实测 → 同款同簇实测按品相校正 → 目录兜底估价（显式标注）”裁定牌位报价依据，新回执的 `quote_basis` 与每条 `display_groups[].quote_basis` 写清采用的依据、证据和品相校正；撤回前已签回执仍可通过 `receipt` 回读当时报价。字段与并发约定见 [接口与运行数据](docs/SPEC.md) 的“实测报价撤回与牌位重签”。

## Compose

```sh
docker compose up --build -d
curl -fsS http://127.0.0.1:18216/healthz
curl -fsS http://127.0.0.1:18216/routes
docker compose exec app python3 -m stallresale demo --dirty
docker compose exec app python3 -m unittest
docker compose down
```

使用 `POST /api/resale` 提交查询，`GET /api/resale/receipt?request_id=…` 回读判断，`POST /api/resale/feedback` 记反馈。变更接口需要 `SEARCH_OPERATOR_KEY`。通过 `SEARCH_READER_KEYS` 配置可读取授权条目的身份。两项均由环境注入。查询与管理的字段字典见 [接口与运行数据](docs/SPEC.md)。
