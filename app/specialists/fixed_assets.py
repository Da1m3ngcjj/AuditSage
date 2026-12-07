from __future__ import annotations

import math
import random
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.mcp_client import collect_fixed_asset_data_async
from app.specialists.base import SpecialistContext, SpecialistResult


CENT = Decimal("0.01")
ZERO = Decimal("0")
DEFAULT_TRIVIAL = Decimal("10000.00")
DEFAULT_PERFORMANCE_MATERIALITY = Decimal("322500.00")
SUPPORTED_METHOD = "直线法"
FORMULA_VERSION = "FA-DEP-1"

PHYSICAL_MISSING_KEYWORDS = ("missing", "盘亏", "毁损", "丢失", "报废")


def _dec(value: Any) -> Decimal:
    if value is None or value == "":
        return ZERO
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _fmt(value: Decimal) -> str:
    return format(_money(value), ",.2f")


def _pct(value: Decimal) -> str:
    return f"{format((value * 100).quantize(CENT, rounding=ROUND_HALF_UP), 'f')}%"


def _parse_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _month_start(value: date) -> date:
    return date(value.year, value.month, 1)


def _months_in_service(acquisition: date, disposal: date | None, start: date, end: date) -> int:
    if acquisition > end:
        return 0
    first = max(_month_start(acquisition), _month_start(start))
    last = _month_start(end)
    if disposal is not None and disposal <= end:
        last = min(last, _month_start(disposal) - timedelta(days=1))
    if last < first:
        return 0
    return (last.year - first.year) * 12 + last.month - first.month + 1


def _finding(
    code: str,
    severity: str,
    message: str,
    *,
    asset_ref: str | None = None,
    amount: Decimal | None = None,
    retryable: bool = False,
    evidence_ref: str | None = None,
) -> dict[str, Any]:
    return {
        "source": "rule",
        "code": code,
        "severity": severity,
        "message": message,
        "evidence_ref": evidence_ref,
        "amount": None if amount is None else _money(abs(amount)),
        "retryable": retryable,
        "asset_ref": asset_ref,
    }


class FixedAssetSpecialist:
    name = "fixed_assets"
    area = "固定资产与无形资产"
    retrieval_hint = "固定资产 无形资产 折旧 摊销 直线法 折旧政策 审计证据 审计工作底稿"

    def plan(self, intent: dict[str, Any], engagement: dict[str, Any]) -> list[dict[str, Any]]:
        return [{
            "specialist": self.name,
            "objective": "对固定资产与无形资产执行折旧/摊销测算，并与试算平衡表勾稽",
            "assertions": ["存在性", "计价与分摊", "完整性"],
            "risk_level": "medium",
        }]

    async def execute(self, ctx: SpecialistContext) -> SpecialistResult:
        data = await collect_fixed_asset_data_async(ctx.engagement["id"], ctx.settings.data_dir)
        evaluation = self._evaluate(ctx, data)
        findings = evaluation["findings"]
        samples, sample_plan = self._build_sample(ctx, evaluation["assets"])
        sections = self._sections(ctx, data, evaluation, samples, sample_plan)
        blocking = [item for item in findings if item["severity"] == "blocking"]
        warnings = [item for item in findings if item["severity"] == "warning"]
        failed = bool(data.get("error"))
        if failed:
            error = data.get("error") or {}
            summary = f"固定资产/无形资产数据读取失败：{error.get('code')} {error.get('message')}"
            status = "failed"
        else:
            summary = (
                f"{self.area}测算完成：{len(evaluation['assets'])} 项资产，"
                f"阻断 {len(blocking)} 项、提示 {len(warnings)} 项"
            )
            status = "succeeded"
        result_json = {
            "formula_version": FORMULA_VERSION,
            "assets": evaluation["assets"],
            "categories": evaluation["categories"],
            "tb_checks": evaluation["tb_checks"],
            "exceptions": findings,
            "sample_plan": sample_plan,
            "contracts": evaluation["support"]["contracts"],
            "matched_support": evaluation["support"]["matched"],
        }
        return SpecialistResult(
            status=status,
            summary=summary,
            workpaper_sections=sections,
            findings=findings,
            evidence=self._evidence(data),
            samples=samples,
            metrics={
                "tool_calls": data.get("tool_calls", []),
                "formula_version": FORMULA_VERSION,
                "asset_count": len(evaluation["assets"]),
            },
            result_json=result_json,
        )

    def review(self, ctx: SpecialistContext, result: SpecialistResult) -> list[dict[str, Any]]:
        stored = result.result_json.get("exceptions")
        if isinstance(stored, list):
            return [dict(item) for item in stored]
        return [dict(item) for item in result.findings]

    # ----- evaluation -----

    def _evaluate(self, ctx: SpecialistContext, data: dict[str, Any]) -> dict[str, Any]:
        engagement = ctx.engagement or {}
        trivial = _dec(engagement.get("trivial_threshold")) or DEFAULT_TRIVIAL
        performance = _dec(engagement.get("performance_materiality")) or DEFAULT_PERFORMANCE_MATERIALITY
        period_start = _parse_date(engagement.get("period_start")) or date(2025, 1, 1)
        period_end = _parse_date(engagement.get("period_end")) or date(2025, 12, 31)

        if data.get("error"):
            return {
                "findings": [self._tool_finding(data)],
                "assets": [],
                "categories": [],
                "tb_checks": [],
                "support": {"contracts": 0, "matched": []},
            }

        register_rows = (data.get("register") or {}).get("rows") or []
        policy_rows = (data.get("policy") or {}).get("rows") or []
        tb_rows = (data.get("trial_balance") or {}).get("rows") or []
        contracts = [item for item in (data.get("contracts") or []) if not item.get("error")]
        support_text = "\n".join(str(item.get("text") or "") for item in contracts)

        if not register_rows:
            findings = [
                _finding(
                    "FA_TOOL_ERROR",
                    "blocking",
                    "资产台账为空，无法执行折旧摊销测算",
                    retryable=False,
                    evidence_ref="doc:fixed_asset_register",
                )
            ]
            return {
                "findings": findings,
                "assets": [],
                "categories": [],
                "tb_checks": [],
                "support": {"contracts": len(contracts), "matched": []},
            }

        policy_by_category = {str(row.get("category")): row for row in policy_rows}
        findings: list[dict[str, Any]] = []
        assets: list[dict[str, Any]] = []
        matched_support: list[str] = []

        for row in register_rows:
            computed = self._evaluate_asset(
                row,
                policy_by_category,
                support_text,
                period_start,
                period_end,
                trivial,
                findings,
                matched_support,
            )
            assets.append(computed)

        tb_checks = self._tb_checks(assets, tb_rows, findings)
        self._aggregate_check(assets, performance, findings)

        return {
            "findings": findings,
            "assets": assets,
            "categories": self._category_summary(assets),
            "tb_checks": tb_checks,
            "support": {"contracts": len(contracts), "matched": matched_support},
        }

    def _evaluate_asset(
        self,
        row: dict[str, Any],
        policy_by_category: dict[str, dict[str, Any]],
        support_text: str,
        period_start: date,
        period_end: date,
        trivial: Decimal,
        findings: list[dict[str, Any]],
        matched_support: list[str],
    ) -> dict[str, Any]:
        asset_id = str(row.get("asset_id"))
        name = str(row.get("asset_name") or "")
        category = str(row.get("category") or "")
        method = str(row.get("depreciation_method") or "")
        original = _dec(row.get("original_cost"))
        residual = _dec(row.get("residual_rate"))
        life = int(row.get("useful_life_months") or 0)
        accum_begin = _dec(row.get("accumulated_depreciation_begin"))
        book_current = _dec(row.get("current_depreciation_book"))
        additions = _dec(row.get("current_additions"))
        disposals = _dec(row.get("current_disposals"))
        acquisition = _parse_date(row.get("acquisition_date"))
        disposal = _parse_date(row.get("disposal_date"))
        physical = str(row.get("physical_status") or "")
        flags: list[str] = []
        policy = policy_by_category.get(category)
        policy_life = int(policy.get("useful_life_months") or 0) if policy else None
        policy_residual = _dec(policy.get("residual_rate")) if policy else None

        if acquisition is None:
            findings.append(_finding(
                "FA_DATE_INVALID",
                "blocking",
                f"{asset_id} {name} 购置日期缺失或无效",
                asset_ref=asset_id,
                evidence_ref=f"doc:fixed_asset_register:{asset_id}",
            ))
            flags.append("FA_DATE_INVALID")
        else:
            if acquisition > period_end:
                findings.append(_finding(
                    "FA_DATE_INVALID",
                    "blocking",
                    f"{asset_id} {name} 购置日期 {acquisition.isoformat()} 晚于审计期间末",
                    asset_ref=asset_id,
                    evidence_ref=f"doc:fixed_asset_register:{asset_id}",
                ))
                flags.append("FA_DATE_INVALID")
            if disposal is not None and disposal < acquisition:
                findings.append(_finding(
                    "FA_DATE_INVALID",
                    "blocking",
                    f"{asset_id} {name} 处置日期 {disposal.isoformat()} 早于购置日期",
                    asset_ref=asset_id,
                    evidence_ref=f"doc:fixed_asset_register:{asset_id}",
                ))
                flags.append("FA_DATE_INVALID")
            if disposals > 0 and disposal is not None and disposal > period_end:
                findings.append(_finding(
                    "FA_DATE_INVALID",
                    "blocking",
                    f"{asset_id} {name} 处置日期 {disposal.isoformat()} 晚于审计期间末",
                    asset_ref=asset_id,
                    evidence_ref=f"doc:fixed_asset_register:{asset_id}",
                ))
                flags.append("FA_DATE_INVALID")

        method_supported = method == SUPPORTED_METHOD
        if not method_supported:
            findings.append(_finding(
                "FA_METHOD_UNSUPPORTED",
                "blocking",
                f"{asset_id} {name} 折旧方法为“{method or '未填写'}”，第一包仅支持直线法",
                asset_ref=asset_id,
                evidence_ref=f"doc:fixed_asset_register:{asset_id}",
            ))
            flags.append("FA_METHOD_UNSUPPORTED")

        if policy is None:
            findings.append(_finding(
                "FA_POLICY_MISMATCH",
                "blocking",
                f"{asset_id} {name} 的类别“{category}”在折旧政策中不存在",
                asset_ref=asset_id,
                evidence_ref=f"doc:fixed_asset_policy:{category}",
            ))
            flags.append("FA_POLICY_MISMATCH")
        else:
            issues = []
            if str(policy.get("depreciation_method") or "") != method:
                issues.append(f"方法 {method or '未填写'} 与政策 {policy.get('depreciation_method')} 不一致")
            if policy_life is not None and life != policy_life:
                issues.append(f"使用月数 {life} 与政策 {policy_life} 不一致")
            if policy_residual is not None and residual != policy_residual:
                issues.append(f"残值率 {_pct(residual)} 与政策 {_pct(policy_residual)} 不一致")
            if issues:
                findings.append(_finding(
                    "FA_POLICY_MISMATCH",
                    "blocking",
                    f"{asset_id} {name}：" + "；".join(issues),
                    asset_ref=asset_id,
                    evidence_ref=f"doc:fixed_asset_policy:{category}",
                ))
                flags.append("FA_POLICY_MISMATCH")

        depreciable = _money(original * (Decimal("1") - residual))
        months = 0
        if method_supported and acquisition is not None:
            months = _months_in_service(acquisition, disposal, period_start, period_end)
        raw_current = (
            depreciable * Decimal(months) / Decimal(life)
            if life > 0 and months > 0
            else ZERO
        )
        ceiling = max(depreciable, accum_begin)
        expected_accum_end = _money(min(accum_begin + _money(raw_current), ceiling))
        expected_current = max(_money(expected_accum_end - accum_begin), ZERO)
        expected_nbv = _money(original - expected_accum_end)
        book_nbv_end = _money(original - accum_begin - book_current)
        diff = _money(book_current - expected_current)

        if method_supported:
            if abs(diff) > trivial:
                direction = "少提" if diff < 0 else "多提"
                findings.append(_finding(
                    "FA_RECALC_DIFF",
                    "blocking",
                    f"{asset_id} {name} {direction} {_fmt(abs(diff))}"
                    f"（应提 {_fmt(expected_current)}，实提 {_fmt(book_current)}）",
                    asset_ref=asset_id,
                    amount=diff,
                    evidence_ref=f"doc:fixed_asset_register:{asset_id}",
                ))
                flags.append("FA_RECALC_DIFF")
            elif abs(diff) > CENT:
                findings.append(_finding(
                    "FA_RECALC_DIFF_SMALL",
                    "warning",
                    f"{asset_id} {name} 折旧差异 {_fmt(diff)}，未超过明显微小错报临界值 {_fmt(trivial)}",
                    asset_ref=asset_id,
                    amount=diff,
                    evidence_ref=f"doc:fixed_asset_register:{asset_id}",
                ))
                flags.append("FA_RECALC_DIFF_SMALL")

        if book_nbv_end < -CENT or accum_begin + book_current > depreciable + CENT:
            findings.append(_finding(
                "FA_NEGATIVE_NBV",
                "blocking",
                f"{asset_id} {name} 账面净值 {_fmt(book_nbv_end)} 为负或累计折旧超过可折旧总额 {_fmt(depreciable)}",
                asset_ref=asset_id,
                evidence_ref=f"doc:fixed_asset_register:{asset_id}",
            ))
            flags.append("FA_NEGATIVE_NBV")

        if any(keyword in physical for keyword in PHYSICAL_MISSING_KEYWORDS) and original > trivial:
            findings.append(_finding(
                "FA_PHYSICAL_MISSING",
                "blocking",
                f"{asset_id} {name} 盘点状态为“{physical}”，原值 {_fmt(original)} 超过明显微小错报临界值",
                asset_ref=asset_id,
                amount=original,
                evidence_ref=f"doc:fixed_asset_register:{asset_id}",
            ))
            flags.append("FA_PHYSICAL_MISSING")

        has_support = bool(asset_id in support_text or (name and name in support_text))
        if has_support:
            matched_support.append(asset_id)
        fully_disposed = disposals >= original - CENT and disposal is not None

        if disposals > 0:
            missing = []
            if disposal is None:
                missing.append("处置日期")
            if not has_support:
                missing.append("处置凭证/合同")
            if missing:
                findings.append(_finding(
                    "FA_DISPOSAL_NO_SUPPORT",
                    "warning",
                    f"{asset_id} {name} 本期处置 {_fmt(disposals)}，缺少{'、'.join(missing)}（待补证据）",
                    asset_ref=asset_id,
                    evidence_ref=f"doc:fixed_asset_register:{asset_id}",
                ))
                flags.append("FA_DISPOSAL_NO_SUPPORT")

        if additions > 0 and not has_support:
            findings.append(_finding(
                "FA_ADDITION_NO_SUPPORT",
                "warning",
                f"{asset_id} {name} 本期新增 {_fmt(additions)}，未找到采购合同/发票（待补证据）",
                asset_ref=asset_id,
                evidence_ref=f"doc:fixed_asset_register:{asset_id}",
            ))
            flags.append("FA_ADDITION_NO_SUPPORT")

        residual_value = _money(original * residual)
        fully_depreciated = (
            not fully_disposed
            and life > 0
            and accum_begin + book_current >= depreciable - CENT
            and book_nbv_end <= residual_value + CENT
        )
        if fully_depreciated:
            findings.append(_finding(
                "FA_FULLY_DEPRECIATED",
                "warning",
                f"{asset_id} {name} 已提足折旧（可折旧总额 {_fmt(depreciable)}）仍在用，仅提示",
                asset_ref=asset_id,
                evidence_ref=f"doc:fixed_asset_register:{asset_id}",
            ))
            flags.append("FA_FULLY_DEPRECIATED")

        if "FA_DATE_INVALID" in flags:
            status = "日期异常"
        elif not method_supported:
            status = "方法不支持"
        elif fully_disposed:
            status = "已处置"
        elif "FA_POLICY_MISMATCH" in flags:
            status = "政策不符"
        elif "FA_NEGATIVE_NBV" in flags:
            status = "净值异常"
        elif "FA_RECALC_DIFF" in flags:
            status = "少提" if diff < 0 else "多提"
        elif "FA_RECALC_DIFF_SMALL" in flags:
            status = "小额差异"
        elif fully_depreciated:
            status = "已提足"
        else:
            status = "相符"

        return {
            "asset_id": asset_id,
            "asset_type": str(row.get("asset_type") or ""),
            "asset_name": name,
            "category": category,
            "acquisition_date": acquisition.isoformat() if acquisition else None,
            "disposal_date": disposal.isoformat() if disposal else None,
            "original_cost": original,
            "residual_rate": residual,
            "life_months": life,
            "method": method,
            "accum_begin": accum_begin,
            "book_current": book_current,
            "additions": additions,
            "disposals": disposals,
            "physical_status": physical,
            "policy_method": policy.get("depreciation_method") if policy else None,
            "policy_life": policy_life,
            "policy_residual": policy_residual,
            "months": months,
            "monthly_expected": _money(depreciable / life) if life > 0 else ZERO,
            "expected_current": expected_current,
            "expected_accum_end": expected_accum_end,
            "expected_nbv": expected_nbv,
            "book_nbv_end": book_nbv_end,
            "diff": diff,
            "fully_depreciated": fully_depreciated,
            "status": status,
            "flags": flags,
        }

    def _tb_checks(
        self,
        assets: list[dict[str, Any]],
        tb_rows: list[dict[str, Any]],
        findings: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        tb = {str(row.get("code")): _dec(row.get("balance")) for row in tb_rows}

        def accum(asset: dict[str, Any]) -> Decimal:
            return _money(asset["accum_begin"] + asset["book_current"])

        def disposed(asset: dict[str, Any]) -> bool:
            return asset["disposals"] >= asset["original_cost"] - CENT

        fixed = [item for item in assets if item["asset_type"] == "固定资产"]
        intangible = [item for item in assets if item["asset_type"] == "无形资产"]
        fixed_cost = _money(sum((item["original_cost"] - item["disposals"] for item in fixed), ZERO))
        fixed_accum = _money(sum((accum(item) for item in fixed if not disposed(item)), ZERO))
        intangible_cost = _money(sum((item["original_cost"] - item["disposals"] for item in intangible), ZERO))
        intangible_accum = _money(sum((accum(item) for item in intangible if not disposed(item)), ZERO))

        checks = [
            ("1601", "固定资产原值", fixed_cost),
            ("1602", "累计折旧", fixed_accum),
            ("1701", "无形资产原值", intangible_cost),
            ("1702", "累计摊销", intangible_accum),
        ]
        results = []
        for code, label, ledger in checks:
            tb_value = tb.get(code)
            if tb_value is None:
                findings.append(_finding(
                    "FA_TB_TIE",
                    "blocking",
                    f"试算平衡表缺少科目 {code} {label}",
                    evidence_ref=f"doc:trial_balance:{code}",
                ))
                results.append({"code": code, "label": label, "ledger": ledger, "tb": None, "diff": None, "ok": False})
                continue
            diff = _money(tb_value - ledger)
            ok = abs(diff) <= CENT
            if not ok:
                findings.append(_finding(
                    "FA_TB_TIE",
                    "blocking",
                    f"试算平衡表 {code} {label} {_fmt(tb_value)} 与台账重算 {_fmt(ledger)} 不一致，差额 {_fmt(diff)}",
                    amount=diff,
                    evidence_ref=f"doc:trial_balance:{code}",
                ))
            results.append({
                "code": code,
                "label": label,
                "ledger": ledger,
                "tb": tb_value,
                "diff": diff,
                "ok": ok,
            })
        return results

    def _aggregate_check(
        self,
        assets: list[dict[str, Any]],
        performance: Decimal,
        findings: list[dict[str, Any]],
    ) -> None:
        total = _money(sum((abs(item["diff"]) for item in assets if abs(item["diff"]) > CENT), ZERO))
        if total > performance:
            findings.append(_finding(
                "FA_AGGREGATE_OVER_PM",
                "blocking",
                f"未更正折旧差异合计 {_fmt(total)} 超过实际执行重要性 {_fmt(performance)}",
                amount=total,
                evidence_ref="doc:fixed_asset_register",
            ))

    def _category_summary(self, assets: list[dict[str, Any]]) -> list[dict[str, Any]]:
        groups: dict[tuple[str, str], dict[str, Any]] = {}
        for item in assets:
            key = (item["asset_type"], item["category"])
            group = groups.setdefault(key, {
                "asset_type": item["asset_type"],
                "category": item["category"],
                "count": 0,
                "original_cost": ZERO,
                "accum_begin": ZERO,
                "expected_current": ZERO,
                "book_current": ZERO,
                "diff": ZERO,
                "expected_accum_end": ZERO,
                "expected_nbv": ZERO,
            })
            group["count"] += 1
            for field in (
                "original_cost",
                "accum_begin",
                "expected_current",
                "book_current",
                "diff",
                "expected_accum_end",
                "expected_nbv",
            ):
                group[field] = _money(group[field] + item[field])
        return sorted(groups.values(), key=lambda item: (item["asset_type"], item["category"]))

    # ----- tool error -----

    def _tool_finding(self, data: dict[str, Any]) -> dict[str, Any]:
        error = data.get("error") or {}
        code = str(error.get("code") or "FA_TOOL_ERROR")
        register_issues = ((data.get("register") or {}).get("validation") or {}).get("errors") or []
        issues: list[dict[str, Any]] = []
        for key in ("register", "policy", "trial_balance"):
            validation = (data.get(key) or {}).get("validation") or {}
            issues.extend(validation.get("errors") or [])
        date_columns = {"购置日期", "处置日期", "生效日期", "减少日期", "开始使用日期"}
        if code == "DUPLICATE_KEY" or any(
            str(issue.get("code")) == "DUPLICATE_KEY" for issue in register_issues
        ):
            return _finding(
                "FA_DUPLICATE_ASSET_ID",
                "blocking",
                f"资产台账存在重复资产编号：{error.get('message') or '唯一键重复'}",
                retryable=False,
                evidence_ref="doc:fixed_asset_register",
            )
        if any(
            str(issue.get("code")) in {"INVALID_VALUE", "MISSING_VALUE"}
            and str(issue.get("column")) in date_columns
            for issue in issues
        ):
            return _finding(
                "FA_DATE_INVALID",
                "blocking",
                f"数据日期缺失或格式错误：{error.get('message') or '日期无效'}",
                retryable=False,
                evidence_ref="doc:fixed_asset_register",
            )
        detail = error.get("message") or "MCP 读取或解析失败"
        return _finding(
            "FA_TOOL_ERROR",
            "blocking",
            f"erp_excel 数据读取失败（{code}）：{detail}",
            retryable=True,
            evidence_ref="mcp:erp_excel",
        )

    # ----- sampling -----

    def _build_sample(
        self,
        ctx: SpecialistContext,
        assets: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        population = len(assets)
        seed = f"{ctx.task.get('id')}:{ctx.procedure.get('id')}:fixed_assets"
        target = min(20, max(5, math.ceil(population * 0.1))) if population else 0
        exception_ids = [item["asset_id"] for item in assets if item["flags"]]
        rest = [item["asset_id"] for item in assets if item["asset_id"] not in exception_ids]
        need = max(0, target - len(exception_ids))
        rng = random.Random(seed)
        picked = set(rng.sample(rest, min(need, len(rest)))) if rest else set()
        samples = []
        for item in sorted(assets, key=lambda row: row["asset_id"]):
            asset_id = item["asset_id"]
            if asset_id in exception_ids:
                reason = "例外全选"
            elif asset_id in picked:
                reason = "随机抽样（10%）"
            else:
                continue
            samples.append({
                "item_type": "asset",
                "item_ref": asset_id,
                "amount": item["original_cost"],
                "selected_reason": reason,
            })
        plan = {
            "population_size": population,
            "population_amount": _money(sum((item["original_cost"] for item in assets), ZERO)),
            "method": "全部例外 + 随机 10%（最少 5 项、最多 20 项）",
            "seed": seed,
            "sample_size": len(samples),
        }
        return samples, plan

    # ----- workpaper -----

    def _evidence(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        items = []
        for key, label in (
            ("register", "固定资产及无形资产台账"),
            ("policy", "折旧摊销政策"),
            ("trial_balance", "试算平衡表"),
        ):
            path = (data.get(key) or {}).get("path")
            if path:
                items.append({
                    "kind": "dataset",
                    "source": f"doc:{key}",
                    "file_path": path,
                    "description": label,
                })
        items.append({
            "kind": "tool",
            "source": "mcp:erp_excel",
            "description": "erp_excel 只读 MCP 调用（台账、政策、试算平衡表、合同）",
        })
        return items

    def _sections(
        self,
        ctx: SpecialistContext,
        data: dict[str, Any],
        evaluation: dict[str, Any],
        samples: list[dict[str, Any]],
        sample_plan: dict[str, Any],
    ) -> list[dict[str, Any]]:
        engagement = ctx.engagement or {}
        findings = evaluation["findings"]
        assets = evaluation["assets"]
        blocking = [item for item in findings if item["severity"] == "blocking"]
        warnings = [item for item in findings if item["severity"] == "warning"]
        period_start = engagement.get("period_start") or ""
        period_end = engagement.get("period_end") or ""
        trivial = _dec(engagement.get("trivial_threshold")) or DEFAULT_TRIVIAL
        performance = _dec(engagement.get("performance_materiality")) or DEFAULT_PERFORMANCE_MATERIALITY

        citations = ctx.citations or []
        if citations:
            basis_lines = [
                f"- [{item.get('standard_id')}-{item.get('version')} {item.get('article')}] "
                f"{str(item.get('excerpt') or '')[:80]}"
                for item in citations
            ]
        else:
            basis_lines = ["- 未检索到直接相关准则条文；按本项目折旧摊销测算口径执行，底稿保留程序记录。"]

        info = "\n".join([
            f"程序编号：{ctx.procedure.get('id')}",
            f"专员：{self.name}（{self.area}）",
            f"程序目标：{ctx.procedure.get('objective')}",
            f"审计期间：{period_start} 至 {period_end}",
            f"重要性：整体 {_fmt(_dec(engagement.get('overall_materiality')))}；"
            f"实际执行 {_fmt(performance)}；明显微小 {_fmt(trivial)}",
            f"重要性依据：{engagement.get('materiality_basis') or '未设置'}",
            f"公式版本：{FORMULA_VERSION}（直线法；整月法：购入当月计提、处置当月不提；累计折旧不超过可折旧总额）",
            f"执行次数：第 {ctx.attempt + 1} 次",
        ])

        objective = "\n".join([
            "认定：存在性、计价与分摊、完整性",
            "依据：",
            *basis_lines,
        ])

        fixed_count = sum(1 for item in assets if item["asset_type"] == "固定资产")
        intangible_count = sum(1 for item in assets if item["asset_type"] == "无形资产")
        tb_line = (
            "试算平衡表勾稽：1601 固定资产、1602 累计折旧、1701 无形资产、1702 累计摊销均与台账一致。"
            if evaluation["tb_checks"] and all(item["ok"] for item in evaluation["tb_checks"])
            else "试算平衡表勾稽存在差异，见例外清单。"
        )
        population = "\n".join([
            f"台账资产 {len(assets)} 项：固定资产 {fixed_count} 项、无形资产 {intangible_count} 项。",
            f"原值合计 {_fmt(sum((item['original_cost'] for item in assets), ZERO))}；"
            f"期初累计折旧/摊销合计 {_fmt(sum((item['accum_begin'] for item in assets), ZERO))}；"
            f"本期账面计提合计 {_fmt(sum((item['book_current'] for item in assets), ZERO))}。",
            f"本期新增 {_fmt(sum((item['additions'] for item in assets), ZERO))}；"
            f"本期处置 {_fmt(sum((item['disposals'] for item in assets), ZERO))}。",
            tb_line,
            "说明：本期处置资产原值与累计折旧按全额转出处理，不纳入期末试算平衡表勾稽。",
        ])

        sample_lines = [
            f"方法：{sample_plan.get('method')}；种子 {sample_plan.get('seed')}。",
            f"总体 {sample_plan.get('population_size')} 项，样本 {sample_plan.get('sample_size')} 项。",
        ]
        by_id = {item["asset_id"]: item for item in assets}
        for sample in samples:
            asset = by_id[sample["item_ref"]]
            sample_lines.append(
                f"- {sample['item_ref']}（{sample['selected_reason']}）："
                f"{asset['asset_type']} {asset['category']} 原值 {_fmt(asset['original_cost'])}"
            )

        test_results = "\n".join([
            "一、逐项测试",
            "资产编号 | 类别 | 原值 | 政策年限 | 资产年限 | 应提 | 实提 | 差异 | 状态",
            *[
                f"{item['asset_id']} | {item['category']} | {_fmt(item['original_cost'])} | "
                f"{item['policy_life'] if item['policy_life'] is not None else '无政策'} | "
                f"{item['life_months']} | {_fmt(item['expected_current'])} | {_fmt(item['book_current'])} | "
                f"{_fmt(item['diff'])} | {item['status']}"
                for item in assets
            ],
            "",
            "二、政策符合性测试",
            "类别 | 资产方法 | 政策方法 | 资产年限 | 政策年限 | 资产残值率 | 政策残值率",
            *[
                f"{item['category']} | {item['method']} | {item['policy_method'] or '无政策'} | "
                f"{item['life_months']} | {item['policy_life'] if item['policy_life'] is not None else '无政策'} | "
                f"{_pct(item['residual_rate'])} | {_pct(item['policy_residual']) if item['policy_residual'] is not None else '无政策'}"
                for item in self._policy_rows(assets)
            ],
            "",
            "三、类别汇总",
            "类别 | 项数 | 原值 | 期初累计 | 应提 | 实提 | 差异 | 期末应有累计 | 期末应有净值",
            *[
                f"{item['category']} | {item['count']} | {_fmt(item['original_cost'])} | "
                f"{_fmt(item['accum_begin'])} | {_fmt(item['expected_current'])} | {_fmt(item['book_current'])} | "
                f"{_fmt(item['diff'])} | {_fmt(item['expected_accum_end'])} | {_fmt(item['expected_nbv'])}"
                for item in evaluation["categories"]
            ],
        ])

        if blocking or warnings:
            exception_lines = []
            if blocking:
                exception_lines.append("阻断：")
                exception_lines.extend(
                    f"- {item['code']}：{item['message']}" for item in blocking
                )
            if warnings:
                exception_lines.append("提示：")
                exception_lines.extend(
                    f"- {item['code']}：{item['message']}" for item in warnings
                )
            exceptions = "\n".join(exception_lines)
        else:
            exceptions = "未发现例外。"

        tool_calls = data.get("tool_calls") or []
        tool_ok = sum(1 for item in tool_calls if item.get("status") == "ok")
        evidence_lines = [
            f"数据文件：台账 {self._path(data.get('register'))}；政策 {self._path(data.get('policy'))}；"
            f"试算平衡表 {self._path(data.get('trial_balance'))}。",
            f"工具调用：erp_excel 只读调用 {len(tool_calls)} 次，成功 {tool_ok} 次。",
            f"支持文件：合同/担保文件 {evaluation['support']['contracts']} 份，"
            f"可关联本期新增/处置资产的 {len(evaluation['support']['matched'])} 份。",
        ]
        if blocking or warnings:
            evidence_lines.append("证据引用：" + "；".join(
                sorted({str(item.get("evidence_ref")) for item in findings if item.get("evidence_ref")})
            ))
        evidence = "\n".join(evidence_lines)

        if data.get("error"):
            conclusion = "不通过：数据读取失败，未完成折旧摊销测算，需修复数据后重新执行。"
        elif blocking:
            conclusion = (
                f"不通过：存在 {len(blocking)} 项阻断例外"
                f"（{'、'.join(sorted({item['code'] for item in blocking}))}），需整改后重新执行本程序。"
            )
        else:
            conclusion = (
                f"通过：折旧摊销测算未发现超过明显微小错报临界值 {_fmt(trivial)} 的差异，"
                f"试算平衡表勾稽一致"
                + (f"；另有 {len(warnings)} 项提示事项（新增/处置支持文件待补、已提足资产仍在用等）。" if warnings else "。")
            )

        signoff = "\n".join([
            "编制：fixed_assets 专员（自动执行）",
            "复核：规则复核（自动）",
            "签认：待项目负责人签认（未签认底稿不得作为正式底稿导出）",
        ])

        return [
            {"section_key": "procedure_info", "title": "程序信息", "body": info, "order": 1},
            {"section_key": "objective_basis", "title": "目标依据", "body": objective, "order": 2},
            {"section_key": "population_completeness", "title": "总体完整性", "body": population, "order": 3},
            {"section_key": "sampling", "title": "抽样", "body": "\n".join(sample_lines), "order": 4},
            {"section_key": "test_results", "title": "执行结果", "body": test_results, "order": 5},
            {"section_key": "exceptions", "title": "例外", "body": exceptions, "order": 6},
            {"section_key": "evidence", "title": "证据", "body": evidence, "order": 7},
            {"section_key": "conclusion", "title": "结论", "body": conclusion, "order": 8},
            {"section_key": "signoff", "title": "签认", "body": signoff, "order": 9},
        ]

    def _path(self, payload: dict[str, Any] | None) -> str:
        return str((payload or {}).get("path") or "未提供")

    def _policy_rows(self, assets: list[dict[str, Any]]) -> list[dict[str, Any]]:
        seen: set[str] = set()
        rows = []
        for item in sorted(assets, key=lambda row: row["category"]):
            if item["category"] in seen:
                continue
            seen.add(item["category"])
            rows.append(item)
        return rows


