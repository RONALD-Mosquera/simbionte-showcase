"""
ai_core/serializers.py
-----------------------
Serializadores para el módulo analítico ai_core.

v1.0: Los modelos financieros (Invoice, LaborCost, BankConnection)
viven y se serializan canónicamente en la app 'finance'.
"""

from rest_framework import serializers
from finance.models import Alert


class AlertSerializer(serializers.ModelSerializer):
    """Serializador para alertas y nudges prescriptivos de IA."""

    class Meta:
        model = Alert
        fields = [
            "id",
            "type",
            "severity",
            "title",
            "description",
            "action_suggestion",
            "is_dismissed",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "type",
            "severity",
            "title",
            "description",
            "action_suggestion",
            "created_at",
        ]


class CFOChatHistoryTurnSerializer(serializers.Serializer):
    """Turno individual del historial conversacional del chat CFO IA."""

    role = serializers.ChoiceField(choices=["user", "assistant"])
    content = serializers.CharField(max_length=1500, allow_blank=False, trim_whitespace=True)

    def validate_content(self, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise serializers.ValidationError("El contenido del turno no puede estar vacío.")
        return stripped


class CFOChatRequestSerializer(serializers.Serializer):
    """Validación estricta de entrada para ``POST /api/v1/dashboard/chat/``."""

    message = serializers.CharField(max_length=1000, allow_blank=False, trim_whitespace=True)
    history = serializers.ListField(
        child=CFOChatHistoryTurnSerializer(),
        max_length=6,
        required=False,
        default=list,
    )

    def validate_message(self, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise serializers.ValidationError("El mensaje no puede estar vacío.")
        return stripped
