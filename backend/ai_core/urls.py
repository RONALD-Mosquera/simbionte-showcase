from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    AIEngineHealthView,
    AlertViewSet,
    CFOChatView,
    DashboardKPIView,
    DashboardMetricsView,
    DashboardReportExportView,
    GamificationMetricsView,
)

router = DefaultRouter()
router.register(r'alerts', AlertViewSet, basename='alert')

urlpatterns = [
    path('', include(router.urls)),
    path('kpis/', DashboardKPIView.as_view(), name='dashboard-kpis'),
    path('dashboard/', DashboardMetricsView.as_view(), name='dashboard-metrics'),
    path('export-report/', DashboardReportExportView.as_view(), name='dashboard-export-report'),
    path('gamification/', GamificationMetricsView.as_view(), name='gamification-metrics'),
    path('ai-health/', AIEngineHealthView.as_view(), name='ai-engine-health'),
    path('chat/', CFOChatView.as_view(), name='dashboard-chat'),
]
