import logging
import traceback
from django.core.management.base import BaseCommand
from finance.models import BankConnection
from finance.services.plaid_service import sync_transactions_for_connection

logger = logging.getLogger("finance.commands.sync_all_banks")

class Command(BaseCommand):
    help = 'Sincroniza masivamente todas las conexiones bancarias activas (Plaid).'

    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING("=================================================="))
        self.stdout.write(self.style.WARNING(" INICIANDO AUTOMATIZACIÓN NOCTURNA: SYNC BANCARIO "))
        self.stdout.write(self.style.WARNING("=================================================="))

        connections = BankConnection.objects.all()
        total = connections.count()

        if total == 0:
            self.stdout.write(self.style.NOTICE("No hay conexiones bancarias activas para sincronizar."))
            return

        self.stdout.write(f"Total de conexiones detectadas: {total}")

        exitos = 0
        errores = 0

        for i, connection in enumerate(connections, start=1):
            restaurant_name = connection.restaurant.name if connection.restaurant else "Desconocido"
            self.stdout.write(self.style.NOTICE(f"\n[{i}/{total}] Sincronizando banco ID: {connection.id} (Tenant: {restaurant_name})"))

            try:
                # Disparador del motor centralizado
                resultado = sync_transactions_for_connection(connection.id)

                # Extraemos contadores
                raw_added = resultado.get("added", 0)
                raw_modified = resultado.get("modified", 0)
                raw_removed = resultado.get("removed", 0)
                added = raw_added if isinstance(raw_added, int) else (len(raw_added) if isinstance(raw_added, (list, tuple, set, dict)) else 0)
                modified = raw_modified if isinstance(raw_modified, int) else (len(raw_modified) if isinstance(raw_modified, (list, tuple, set, dict)) else 0)
                removed = raw_removed if isinstance(raw_removed, int) else (len(raw_removed) if isinstance(raw_removed, (list, tuple, set, dict)) else 0)

                msg = f"  -> Éxito. Novedades: +{added} añadidos | ~{modified} modificados | -{removed} eliminados"
                self.stdout.write(self.style.SUCCESS(msg))
                exitos += 1

            except Exception as e:
                logger.error("[SyncAllBanks] Error crítico sincronizando conexión id=%s: %s", connection.id, e, exc_info=True)
                self.stdout.write(self.style.ERROR(f"  -> CRITICAL FALLO en la sincronización {connection.id}: {e}"))
                self.stdout.write(self.style.ERROR(traceback.format_exc()))
                errores += 1

        self.stdout.write(self.style.WARNING("\n=================================================="))
        self.stdout.write(self.style.WARNING("             REPORTE FINAL  "))
        self.stdout.write(f" -> Procesados: {total}")
        self.stdout.write(self.style.SUCCESS(f" -> Exitosos: {exitos}"))
        if errores > 0:
            self.stdout.write(self.style.ERROR(f" -> Fallidos: {errores}"))
        self.stdout.write(self.style.WARNING("=================================================="))
