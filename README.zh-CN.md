# 电网极端风险工具包（GERT）

[English](README.md) · **简体中文**

<p align="center"><img src="docs/assets/observatory/hero.svg" alt="第一次观测周期中，ERCOT 官方七日负荷预测及其上方 GERT 的 P50 至 P99 尾部区间，下方是不断增长的哈希链" width="100%"></p>

[![CI](https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-/actions/workflows/ci.yml/badge.svg)](https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-/actions/workflows/ci.yml)
[![Observatory](https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-/actions/workflows/observatory.yml/badge.svg)](https://github.com/DresdenGman/Grid-Extreme-Risk-Toolkit-GERT-/actions/workflows/observatory.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Software DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23982226.svg)](https://doi.org/10.5281/zenodo.23982226)
[![Dataset DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.22975251.svg)](https://doi.org/10.5281/zenodo.22975251)

**电网尾部风险的公开裁判。** ERCOT（德州电网运营方）发布"最可能"的负荷。GERT 在每个小时到来**之前**写下：需求可能超出那条线多远、这对备用裕度意味着什么。之后，它用同一套规则给自己、ERCOT 官方预测、几个简单基线以及任何外部参赛者打分——全部公开，记录在一条谁也无法悄悄修改的哈希链账本上。

| GERT 做什么 | 如何保证诚实 |
| --- | --- |
| 在 **ERCOT 官方七日预测**之上给出校准过的 P50 / P90 / P95 / P99 / P99.9 区间 | 每条预测在目标小时之前写入哈希链账本；迟到的预测由代码直接拒收 |
| 把负荷不确定性转化为**备用裕度风险**：紧张小时的概率、LOLP、期望缺供电量 | 上游原始数据按 SHA-256 存档，任何分数都能用同一份输入复算 |
| 随 ERCOT 自身偏差的漂移在线重新校准（自适应保形推断 ACI） | 校准门控是"置信序列"，每个小时都有效，并在数据出现之前就写进账本 |
| 回放历史寒潮与热浪，并开放**竞技场**给任何预测者 | 样本外与样本内回放分别标注；竞技场参赛者面对同样的门控 |

| 216 小时 | 门控否决 | 0 次独立复测 | 两个 DOI |
| --- | --- | --- | --- |
| 公开历史实验室中记录的 ERCOT 小时数据，下文所有实验室数字都可据此复算 | `ercot-delta-quantile-v1.4` 的 pinball 技能分为 **+0.76 至 +0.84**，但因未通过校准门控被**否决** | 社区记录（2026-09-25 更新）：4 份组织者转交的报告、2 次完整上手、1 次脚本辅助走查、2 项源于反馈的改动。这些不能证明采用度或学习效果 | 软件 DOI [10.5281/zenodo.23982226](https://doi.org/10.5281/zenodo.23982226)（v1.2.0）；数据集 DOI [10.5281/zenodo.22975251](https://doi.org/10.5281/zenodo.22975251)（v1） |

## 从这里开始

| 如果你想… | 去这里 | 用时 |
| --- | --- | --- |
| 看今天的展望：公报、预测区间、裕度概率 | `/observatory` 页面（`npm run dev` 后打开）以及 [RSS](public/observatory/feed.xml) | 1 分钟 |
| 完整理解观测站如何运作 | 下面的图解，以及 [`docs/OBSERVATORY.md`](docs/OBSERVATORY.md) | 约 15 分钟 |
| 提交你自己的预测，和 ERCOT、GERT 同场打分 | [`arena/README.md`](arena/README.md) | 约 30 分钟 |
| 复现历史实验室的计算 | [复现指南](docs/HISTORICAL_LAB.md) | 约 15 分钟 |
| 查看 v1.4 为什么被否决 | [v1.4 决策记录](docs/DECISION_RECORD_ERCOT_v1_4.md) | 约 10 分钟 |

## 八张图看懂 GERT 观测站

第一代 GERT 的故事以一个诚实的结论收尾：一个确有技能的模型被否决，因为 96 个小时不足以证明它是校准的。观测站就是对这个结论的回答——不再押注一个冻结的窗口，而是每 6 小时持续积累前瞻性证据，让证据自己说话。

### 1 · 每 6 小时一个周期

![观测周期：快照、观测、学习、发布预测、充裕度、评分、门控、发布](docs/assets/observatory/cycle.svg)

GitHub Actions 任务（`.github/workflows/observatory.yml`）在 UTC 00:40、06:40、12:40、18:40 运行：

1. **快照**：抓取 ERCOT 公开报告（七日负荷预测 NP3-561-CD、实际负荷 NP6-345-CD、短期充裕度 NP3-763-CD、风电与光伏预测）以及 Open-Meteo 天气集合预报。每份响应 gzip 压缩后按 SHA-256 存档。
2. **观测**：记录实际负荷。评分使用首次发布的值，后续修订另行记录。
3. **学习**：ACI 在每次"未覆盖"后把分位数略微上调，覆盖后略微下调，按提前期分别进行。
4. **发布预测**：覆盖 1 到 168 小时共 15 个提前期——ERCOT 官方、GERT、三个基线、以及竞技场参赛者。
5. **充裕度**：4,000 条相关的蒙特卡洛路径，把负荷区间转化为备用裕度概率。
6. **评分**：pinball 损失、覆盖率、能量分数、变差分数，按提前期分桶。
7. **门控**：用随时有效的置信序列判定（门控规范 2.0）。
8. **发布**：静态 JSON、白话公报、RSS；校验整条哈希链；提交到 `observatory-ledger` 分支，从不碰 `main`。

整个周期不需要任何账号或密钥。第一次真实运行在 2026-12-12，写入 63 条预测、72 条观测和 1 份公报，哈希链校验通过。

### 2 · 先写下，再揭晓

![哈希链：每条记录都带着上一条的哈希，改动任何一条都会让其后所有链接断开](docs/assets/observatory/hash-chain.svg)

过去，"预注册"是一份需要按时提交的文档（v1.5 的记录说明了这会出什么问题）。在观测站里，它是数据结构本身的性质：目标小时已开始的预测会被拒收，每条记录携带上一条的哈希，只要改动一个字节，`python -m observatory.run verify` 就会让 CI 失败。门控规范本身就是账本里的第一条记录。

### 3 · 为什么预测"ERCOT 的误差"而不是负荷本身

![2023 至 2026 年 ERCOT 日前预测误差的月度中位数](docs/assets/observatory/bias-drift.svg)

ERCOT 的负荷预测本身已经很好（2023–2026 年日前平均绝对误差约 750 MW）。没人发布的，是"这个预测可能错多少"的校准说明。所以 GERT 建模的是**残差**（实际 − 官方）：用梯度提升分位数回归，特征包括提前期、小时、星期、月份、官方值和按负荷加权的温度集合预报，另外用广义帕累托分布刻画 P99.9 尾部。

图中的问题是：ERCOT 的偏差会漂移。2025 年大部分时间，它系统性高估了 500–900 MW（中位数）。任何冻结在历史数据上的校准都会过时。这就是在线层存在的原因：

![90 天留出期的每周 P90 覆盖率：冻结模型失效，ACI 维持在目标附近](docs/assets/observatory/aci-coverage.svg)

在最近 90 天的留出数据上，按小时回放、反馈延迟 24 小时，ACI 把每个分位数都拉回了目标（P50 0.493、P90 0.908、P95 0.952、P99 0.991）。这是回顾性示意（[`evidence/observatory_bootstrap.json`](evidence/observatory_bootstrap.json)），不等于通过门控——只有前瞻性账本才能做到这一点。

### 4 · 看裕度，不只看负荷

![下周 ERCOT 可用容量与 GERT 负荷中位数和 P99 的对比](docs/assets/observatory/adequacy.svg)

电网出事是因为供给耗尽，而不只是需求高。GERT 把负荷路径（带 AR(1) 小时相关的高斯 copula）与 ERCOT 短期充裕度报告中的**可用容量**、风光预测误差、非计划停运（含低温停运项）结合起来，得出：任一小时备用裕度低于 2,500 MW 或 3,000 MW 的概率、出现任何缺口的概率、期望缺供电量。供给侧参数目前是明确声明的示意性假设，每份输出都会注明；周期积累的数据档案将用来估计它们。

### 5 · 每小时都能检查的门控

![P90 覆盖率的 95% 置信序列逐步收窄进容差带（模拟）](docs/assets/observatory/confidence-sequence.svg)

v1.4 只在一个固定的 96 小时窗口上评判——在那里，即便是完美校准的模型也只有大约四分之一的概率通过。门控规范 2.0（[`observatory/gate_spec.json`](observatory/gate_spec.json)）改用 12 小时分块上的**下注置信序列**：无论查看多少次都保持有效，所以每个小时都可以读取门控而不会抬高误判率。某个分位数的整个区间落在容差带内即通过，整体落在带外即失败。技能也用同样方式评判，参照物是"官方预测 + 静态残差"。

![校准模型通过各覆盖门控所需天数的中位数](docs/assets/observatory/gate-power.svg)

需要多久，是在没有任何数据之前就模拟好的（[`scripts/gate_v2_power.py`](scripts/gate_v2_power.py)）：校准良好的 P50 约三个月通过，P99 需要大约一年。偏离两倍容差的模型在所有模拟中都失败。这就是项目应该被问责的时间表。

### 6 · 历史推演剧场：当时 GERT 会怎么说？

![Uri 寒潮：2021 年 2 月 ERCOT 日前预测、实际记录负荷与 GERT 区间](docs/assets/observatory/uri-hindcast.svg)

用同一条流水线、只使用发布时刻已有的信息（EIA-930 日前预测与 Open-Meteo 历史预报），回放四个历史案例：2021 年 2 月 Uri 寒潮（样本外）、2024 年 1 月寒潮、2023 年 8 月高温、2023 年 4 月过渡季（样本内，仅作示意）。Uri 是最重要的一课：2021 年 2 月 15 日的某个小时，ERCOT 预测 64,516 MW，实际记录负荷只有 52,185 MW——因为用户正在被拉闸限电。只看负荷的模型会把这一小时记为"高估"，只有裕度视角才能看出它是一次供给失败。

### 7 · 竞技场

![预测者提交到同一个账本，按同样规则排名](docs/assets/observatory/arena.svg)

任何人都可以通过 PR 把一份分位数预测 JSON 放进 [`arena/inbox/`](arena/inbox/)。`arena-check` 工作流校验格式，下一个周期写入账本（拒收已开始的小时），然后与 ERCOT 和 GERT 用同样的观测和门控打分。

[排行榜](arena/README.md#how-you-are-scored)在同一预测时距区间内，将每个参赛模型与固定基准逐小时配对。**各行参与比较的小时可能不同。** 至少有 24 个配对小时才能参与排名。技巧得分为 10% 表示在该模型的配对小时内，其平均分位数损失（pinball loss）比基准低 10%。

### 8 · 页面

![/observatory 页面：状态、公报、预测区间、裕度概率、门控、竞技场与历史推演](docs/assets/observatory/shot-observatory-full.png)

`/observatory` 只读取已发布的 JSON：最近一次周期与链头、七日公报、官方预测与 GERT 区间、按裕度排序的最紧张小时、门控状态、竞技场排行榜和历史推演。展开 **View hourly forecasts** 可逐小时查看 ERCOT 官方负荷预测和 GERT 的 P50、P90、P95、P99、P99.9（单位为 MW）。预测和最紧张小时均以美国中部时间标注每小时的结束时刻。[`public/observatory/`](public/observatory/) 中是第一次真实运行的副本；把 `NEXT_PUBLIC_OBSERVATORY_URL` 指向账本分支即可显示实时数据。

### 尚未完成的部分

- 所有门控目前显示 **UNDECIDED（未决）**，并会持续数月。这是设计使然，不是拖延。
- 供给侧参数（停运规模、风光误差）在用档案数据估计之前仍是假设。
- 当前模型只用日前数据对训练；更长提前期暂靠 ACI，直到账本积累足够自己的数据再重新训练。
- 竞技场还没有外部参赛者。

## 第一代 GERT

历史实验室、v1.4 否决记录、v1.5 仅作证据的记录、产品界面、数学核心、架构与本地开发说明，请见[英文 README 的后半部分](README.md#where-gert-came-from-the-v1-record)。这些内容保持原样。

![2023 年 8 月 9–11 日 ERCOT 实际负荷与假定的 80,000 MW 容量](docs/assets/load-curve.png)

2023 年 8 月，德州用电需求在三天内 21 次越过 80,000 MW 的线。电网不会在平均值上崩溃，而是在尾部。

<table>
<tr>
<td width="50%"><img src="docs/assets/shot-lab.png" alt="历史实验室"></td>
<td width="50%"><img src="docs/assets/shot-monitor.png" alt="实时监控页：模型被标为 REJECTED，不替换任何预测"></td>
</tr>
<tr>
<td><b>历史实验室。</b>选择案例、设定假定容量和统一降负荷比例，导出带来源、假设和校验和的 CSV 与 JSON 报告。</td>
<td><b>实时监控。</b>门控在产品中直接可见：候选模型标为 REJECTED，服务不可用时不会编造预测。</td>
</tr>
</table>

## 本地运行

```bash
./.venv/bin/python -m pytest -q        # 后端测试
npm run test:frontend && npm run build # 前端测试与构建
./.venv/bin/python -m observatory.train --data ledger-data --start 2023-01-01
./.venv/bin/python -m observatory.run cycle --data ledger-data --public ledger-data/public --force-issue
./.venv/bin/python -m observatory.run verify --data ledger-data
```

> GERT 是研究与决策支持软件，不是自主电网控制系统，也不是 ERCOT 的官方通知。

## 许可证

MIT，见 [LICENSE](LICENSE)。
