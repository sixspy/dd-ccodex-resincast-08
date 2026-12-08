"""开切规则：试铸件被库页标成量产合格。"""
from __future__ import annotations

from backend.open_cuts import register
from backend.rules import RuleError


@register("trial_batch_retail_tag")
def enforce_stub(ctx: dict) -> None:
    """校验一次放行意图：试铸身份仍在时不得直接量产合格。

    ctx 约定:
      job: 工单行（含 is_trial / note）
      retail_ok: 是否已显式确认不是试铸
    未确认时只能落影子草案（由 qa.try_mark_release 负责），此处只管拒绝硬升正。
    """
    job = ctx.get("job")
    if job is None:
        raise RuleError("试铸放行校验缺少工单")
    trial = bool(int(job["is_trial"])) or "试铸" in (job["note"] or "")
    if trial and not ctx.get("retail_ok"):
        raise RuleError("试铸件被库页标成量产合格：耳标仍在，仅可落影子量产草案")
    return None


def describe() -> str:
    return "试铸件被库页标成量产合格"
