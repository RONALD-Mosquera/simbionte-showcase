"""
finance/urls.py
---------------
"""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    BillingCheckoutSessionView,
    BillingCustomerPortalView,
    BillingUsageView,
    InventoryItemViewSet,
    InvoiceViewSet,
    LaborCostViewSet,
    ManualCashBalanceListCreateView,
    ManualZCloseListCreateView,
    WhatsAppInvoiceUploadView,
)
from .views_banking import (
    BankingConnectionsView,
    BankTransactionListView,
    CreateLinkTokenView,
    ExchangePublicTokenView,
    FinanceMetricsView,
    FiscalConfigView,
    Norma43ImportView,
    SpanishInstitutionsListView,
    SyncTransactionsView,
)
from .views_baseline import (
    AdvisorBaselineLinkListCreateView,
    AdvisorBaselineLinkRevokeView,
    AdvisorPortalImportExcelView,
    AdvisorPortalSessionView,
    AdvisorPortalSubmitView,
    AdvisorPortalTemplateView,
    BaselineDetailUpdateView,
    BaselineImportExcelView,
    BaselineQuickEstimateView,
    BaselineRecalculateView,
    BaselineRecoveryStatusView,
    BaselineSkipView,
    BaselineTemplateDownloadView,
)
from .views_costs import (
    MenuEngineeringView,
    RecipeDetailView,
    WasteLogListCreateView,
)
from .views_efficiency import (
    ApplyShiftOptimizationView,
    EfficiencyConfigUpdateView,
    EfficiencyImportView,
    EfficiencyOverviewView,
    StaffShiftViewSet,
)

router = DefaultRouter()
router.register(r"invoices", InvoiceViewSet, basename="invoice")
router.register(r"inventory", InventoryItemViewSet, basename="inventory")
router.register(r"labor", LaborCostViewSet, basename="labor")
router.register(r"efficiency/shifts", StaffShiftViewSet, basename="efficiency-shift")

urlpatterns = [
    path("efficiency/shifts/<int:pk>/apply-ai/", ApplyShiftOptimizationView.as_view(), name="finance-efficiency-apply-ai"),
    path("efficiency/config/", EfficiencyConfigUpdateView.as_view(), name="finance-efficiency-config"),
    path("efficiency/import/", EfficiencyImportView.as_view(), name="finance-efficiency-import"),
    path("efficiency/", EfficiencyOverviewView.as_view(), name="finance-efficiency-overview"),
    path("invoices/whatsapp-upload/", WhatsAppInvoiceUploadView.as_view(), name="finance-invoices-whatsapp-upload"),
    path("", include(router.urls)),
    path("banking/create-link-token/", CreateLinkTokenView.as_view(), name="plaid-create-link"),
    path("banking/exchange-public-token/", ExchangePublicTokenView.as_view(), name="plaid-exchange"),
    path("banking/sync-transactions/", SyncTransactionsView.as_view(), name="plaid-sync"),
    path("banking/force-sync/", SyncTransactionsView.as_view(), name="plaid-force-sync"),
    path("banking/connections/", BankingConnectionsView.as_view(), name="plaid-connections-list"),
    path("banking/connections/<int:pk>/", BankingConnectionsView.as_view(), name="plaid-connections-detail"),
    path("banking/institutions/", SpanishInstitutionsListView.as_view(), name="banking-institutions"),
    path("banking/import-norma43/", Norma43ImportView.as_view(), name="banking-import-norma43"),
    path("banking/transactions/", BankTransactionListView.as_view(), name="plaid-transactions"),
    path("metrics/", FinanceMetricsView.as_view(), name="finance-metrics"),
    path("fiscal-config/", FiscalConfigView.as_view(), name="finance-fiscal-config"),
    path("baseline/", BaselineDetailUpdateView.as_view(), name="finance-baseline"),
    path("baseline/skip/", BaselineSkipView.as_view(), name="finance-baseline-skip"),
    path("baseline/quick-estimate/", BaselineQuickEstimateView.as_view(), name="finance-baseline-quick-estimate"),
    path("baseline/template/", BaselineTemplateDownloadView.as_view(), name="finance-baseline-template"),
    path("baseline/import-excel/", BaselineImportExcelView.as_view(), name="finance-baseline-import-excel"),
    path("baseline/recalculate/", BaselineRecalculateView.as_view(), name="finance-baseline-recalculate"),
    path("baseline/advisor-links/", AdvisorBaselineLinkListCreateView.as_view(), name="finance-baseline-advisor-links"),
    path("baseline/advisor-links/<uuid:link_id>/", AdvisorBaselineLinkRevokeView.as_view(), name="finance-baseline-advisor-link-detail"),
    path("baseline/advisor-links/<uuid:link_id>/revoke/", AdvisorBaselineLinkRevokeView.as_view(), name="finance-baseline-advisor-link-revoke"),
    path("baseline/advisor-portal/session/", AdvisorPortalSessionView.as_view(), name="finance-baseline-advisor-portal-session"),
    path("baseline/advisor-portal/template/", AdvisorPortalTemplateView.as_view(), name="finance-baseline-advisor-portal-template"),
    path("baseline/advisor-portal/import-excel/", AdvisorPortalImportExcelView.as_view(), name="finance-baseline-advisor-portal-import-excel"),
    path("baseline/advisor-portal/submit/", AdvisorPortalSubmitView.as_view(), name="finance-baseline-advisor-portal-submit"),
    path("baseline/recovery-status/", BaselineRecoveryStatusView.as_view(), name="finance-baseline-recovery-status"),
    path("menu-engineering/", MenuEngineeringView.as_view(), name="finance-menu-engineering"),
    path("menu-engineering/<int:pk>/", RecipeDetailView.as_view(), name="finance-menu-engineering-detail"),
    path("waste-logs/", WasteLogListCreateView.as_view(), name="finance-waste-logs"),
    path("billing/usage/", BillingUsageView.as_view(), name="finance-billing-usage"),
    path("billing/checkout-session/", BillingCheckoutSessionView.as_view(), name="finance-billing-checkout-session"),
    path("billing/customer-portal/", BillingCustomerPortalView.as_view(), name="finance-billing-customer-portal"),
    path("manual-z-closes/", ManualZCloseListCreateView.as_view(), name="finance-manual-z-closes"),
    path("manual-balances/", ManualCashBalanceListCreateView.as_view(), name="finance-manual-balances"),
]
