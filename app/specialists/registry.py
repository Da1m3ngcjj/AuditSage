from __future__ import annotations

from app.specialists.bank_confirmation import LegacyBankConfirmationSpecialist
from app.specialists.base import Specialist
from app.specialists.fixed_assets import FixedAssetSpecialist
from app.specialists.placeholders import PendingSpecialist


SPECIALISTS: dict[str, Specialist] = {
    "fixed_assets": FixedAssetSpecialist(),
    "ar_ap_confirmation": PendingSpecialist("ar_ap_confirmation", "应收应付与函证"),
    "bank_reconciliation": PendingSpecialist("bank_reconciliation", "银行日记账与对账单核对"),
    "bank_confirmation": LegacyBankConfirmationSpecialist(),
}
