"""Compatibility entry point for ``stallresale.quote_withdrawal``.

The implementation lives in :mod:`stallresale.quote_withdrawals`; this package
re-exports its public surface so both module naming styles resolve to the same
ledger, contracts and adjudication policy.
"""

from ..quote_withdrawals.contracts import (
    BASIS_CATALOG_FALLBACK,
    BASIS_REPRESENTATIVE_MEASURED,
    BASIS_SAME_STYLE_ADJUSTED,
    BASIS_LABELS,
    POLICY_VERSION,
    QuoteBasis,
    QuoteWithdrawal,
)
from ..quote_withdrawals.basis import adjudicate_cluster, align_peer, attach_basis
from ..quote_withdrawals.service import QuoteWithdrawalService

__all__ = [
    'BASIS_CATALOG_FALLBACK', 'BASIS_REPRESENTATIVE_MEASURED',
    'BASIS_SAME_STYLE_ADJUSTED', 'BASIS_LABELS', 'POLICY_VERSION',
    'QuoteBasis', 'QuoteWithdrawal', 'QuoteWithdrawalService',
    'adjudicate_cluster', 'align_peer', 'attach_basis',
]
