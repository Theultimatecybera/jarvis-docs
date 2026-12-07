"""Budget and quota checks (DEPLOYMENT.md section 9, S-23)."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from jarvis.database.repositories import UsageRepository
from jarvis.errors import ErrorCode, JarvisError


class BudgetService:
    def __init__(self, usage_repo: UsageRepository | None = None) -> None:
        self.usage_repo = usage_repo or UsageRepository()

    async def check_within_monthly_budget(
        self,
        session: AsyncSession,
        user_id: UUID,
        *,
        default_monthly_limit: Decimal,
    ) -> bool:
        """Raise QUOTA_EXCEEDED if monthly spend >= monthly_limit; return warn flag."""
        budget = await self.usage_repo.get_budget(session, user_id)
        monthly_limit = budget.monthly_limit if budget is not None else default_monthly_limit
        warn_percent = budget.warn_at_percent if budget is not None else 80
        spent = await self.usage_repo.monthly_spend(session, user_id)

        if monthly_limit <= Decimal("0") or spent >= monthly_limit:
            raise JarvisError(
                ErrorCode.QUOTA_EXCEEDED,
                "Monthly usage budget reached. Update your budget in Settings to continue.",
            )
        percent_used = (spent / monthly_limit) * Decimal("100")
        return percent_used >= Decimal(warn_percent)
