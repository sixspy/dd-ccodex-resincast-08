# 树脂冷铸 · 开切空桩清单

| 模块文件 | 规则摘要 |
| --- | --- |
| `vacuum_gate_pour` | 真空未达线禁开浇注 |
| `hardness_before_release` | 硬度样未回禁盖脱模合格 |
| `clamp_before_weight` | 模具未合模到位禁记浇注重量 |
| `archive_lock_ratio` | 浇注归档后禁改配比点 |
| `empty_scale_no_estimate` | 称重空读禁用估算树脂顶替 |
| `probe_ok_before_cure_timer` | 温控探头断禁开固化计时 |
| `dual_lane_mold_race` | 同模具双路抢占用 |
| `trial_batch_retail_tag` | 试铸件被库页标成量产合格 |
| `release_dual_stamp` | 出库缺真空加硬度双戳 |
| `wrong_pour_scrap_or_shadow` | 错浇须整模报废或影子隔离择一 |
| `no_prefill_hardness` | 合格未盖前硬度栏禁预填 |
| `pail_recipe_mismatch` | 料桶号绑错配方致错源 |
| `dual_lane_bay_race` | 双路抢固化房位 |
| `pour_return_same_pen` | 浇注重量与余料回称须同笔对齐 |
| `demold_check_next_mold` | 脱模未点检禁开下一模 |

现状：上列规则在 `backend/open_cuts/` 中仅占位注册，主链路已在 `actions_svc` / `qa` / `cure` 中实现部分子集，供后续出题嵌入。

## `trial_batch_retail_tag`（resincast-08）已落地

- 试铸身份口径：`is_trial=1` 或工单备注含「试铸」（黄绳耳标），两边等价。
- 正式「合格待出」只计量产行；试铸在有身份时不得写入（库级触发器 `trg_trial_no_release_insert/update` 兜底）。
- 放行单一入口 `qa.try_mark_release`：未显式宣告量产 → 仅落 `shadow_release_drafts`，工单维持试铸；显式宣告 → 同一事务内清试铸旗、摘试铸备注、改合格待出、清影子草案，CAS 防双赢。
- 验收：`tests/rc_f08_trial_jia.py`、`tests/rc_f08_retail_yi.py`、`tests/rc_f08_tag_race.py`；对打脚本 `scripts/race_rc_f08_trial_duel.py`。