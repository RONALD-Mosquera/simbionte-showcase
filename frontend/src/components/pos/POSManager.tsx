'use client';

/**
 * components/pos/POSManager.tsx
 * ------------------------------
 * Componente principal para la gestión de integraciones POS / TPV.
 *
 * Diseño "Premium Dark":
 *   - Grid de tarjetas oscuras con glassmorphism (bg-black/40, border-white/5).
 *   - Hover effects con glow neón (verde esmeralda / morado eléctrico por proveedor).
 *   - Micro-animaciones CSS para transiciones de estado.
 *   - Loader orbital mientras Celery sincroniza en background.
 *
 * Prevención de Memory Leaks:
 *   - El polling usa clearInterval() en el return del useEffect.
 *   - Las peticiones Fetch usan AbortController para cancelarse al desmontar.
 *
 * Notificaciones:
 *   - Sonner con tono clínico ("Mente Central establecida / rechazó la conexión").
 */

import { useState, useEffect, useCallback, useRef } from 'react';
import { toast } from 'sonner';
import { posApi } from '@/services/api';
import { usePOSStore } from '@/stores/posStore';
import type { POSProvider, POSConnection, POSConnectPayload } from '@/stores/posStore';
import { POSGridSkeleton } from '@/components/ui';

// ---------------------------------------------------------------------------
// Catálogo de proveedores soportados (metadata visual)
// ---------------------------------------------------------------------------

interface ProviderMeta {
  id: POSProvider;
  name: string;
  description: string;
  authType: 'api_key' | 'oauth_token' | 'oauth_redirect';
  glowColor: string;
  borderColor: string;
  badgeColor: string;
  icon: string;
}

const SUPPORTED_PROVIDERS: ProviderMeta[] = [
  {
    id: 'AGORA',
    name: 'Ágora TPV',
    description: 'El TPV líder en hostelería española. API REST con desglose de IVA por línea.',
    authType: 'api_key',
    glowColor: 'rgba(139, 92, 246, 0.4)',
    borderColor: '#8B5CF6',
    badgeColor: '#7C3AED',
    icon: '🏪',
  },
  {
    id: 'REDSYS',
    name: 'Redsys',
    description: 'Red española de medios de pago (Servired). Webhooks firmados HMAC.',
    authType: 'api_key',
    glowColor: 'rgba(239, 68, 68, 0.4)',
    borderColor: '#EF4444',
    badgeColor: '#DC2626',
    icon: '💳',
  },
  {
    id: 'SQUARE',
    name: 'Square',
    description: 'TPV internacional con API completa. Desglose de productos y OAuth2.',
    authType: 'oauth_token',
    glowColor: 'rgba(16, 185, 129, 0.4)',
    borderColor: '#10B981',
    badgeColor: '#059669',
    icon: '◼',
  },
  {
    id: 'LIGHTSPEED',
    name: 'Lightspeed',
    description: 'Suite de gestión para restaurantes. Ideal para operaciones multi-local.',
    authType: 'api_key',
    glowColor: 'rgba(245, 158, 11, 0.4)',
    borderColor: '#F59E0B',
    badgeColor: '#D97706',
    icon: '⚡',
  },
  {
    id: 'POSTER',
    name: 'Poster POS',
    description: 'Sistema en la nube para hostelería. Integración total con inventario y mermas.',
    authType: 'oauth_redirect',
    glowColor: 'rgba(14, 165, 233, 0.4)', // Azul claro (sky-500)
    borderColor: '#0EA5E9',
    badgeColor: '#0284C7',
    icon: '☁️',
  },
];

// ---------------------------------------------------------------------------
// Hook de polling resiliente con cleanup automático
// ---------------------------------------------------------------------------

function usePOSPolling(enabled: boolean) {
  const { updateConnection, getSyncingConnections } = usePOSStore();
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const poll = useCallback(async () => {
    const syncing = getSyncingConnections();
    if (syncing.length === 0) return;

    // Cancelar petición anterior si sigue en vuelo
    abortRef.current?.abort();
    abortRef.current = new AbortController();

    for (const conn of syncing) {
      try {
        const updated = await posApi.getConnectionById(conn.id, abortRef.current.signal);
        updateConnection(conn.id, {
          sync_status: updated.sync_status,
          sync_status_display: updated.sync_status_display,
          last_sync: updated.last_sync,
        });

        if (updated.sync_status === 'COMPLETED') {
          toast.success('Mente Central sincronizada', {
            description: `${updated.provider_display}: histórico descargado correctamente.`,
            duration: 5000,
          });
        } else if (updated.sync_status === 'FAILED') {
          toast.error('Error de Comunicación con la Mente Central', {
            description: `${updated.provider_display}: la sincronización falló. Reintenta más tarde.`,
            duration: 7000,
          });
        }
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        // Errores de red transitorios durante el polling no rompen el loop
      }
    }
  }, [getSyncingConnections, updateConnection]);

  useEffect(() => {
    if (!enabled) return;

    intervalRef.current = setInterval(poll, 3000); // Poll cada 3 segundos

    return () => {
      // CRÍTICO: Limpieza al desmontar para prevenir memory leaks
      if (intervalRef.current) {
        clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
      abortRef.current?.abort();
    };
  }, [enabled, poll]);
}

// ---------------------------------------------------------------------------
// Modal de Conexión de TPV
// ---------------------------------------------------------------------------

interface ConnectModalProps {
  provider: ProviderMeta;
  onClose: () => void;
  onConnect: (payload: POSConnectPayload) => Promise<void>;
  isLoading: boolean;
}

function ConnectModal({ provider, onClose, onConnect, isLoading }: ConnectModalProps) {
  const [apiKey, setApiKey] = useState('');
  const [accessToken, setAccessToken] = useState('');
  const [merchantId, setMerchantId] = useState('');
  const [apiUrl, setApiUrl] = useState('');

  const showApiUrl =
    provider.id === 'AGORA' || provider.id === 'GENERIC' || provider.id === 'LIGHTSPEED';
  const isApiUrlRequired = provider.id === 'AGORA';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedApiUrl = apiUrl.trim();
    if (isApiUrlRequired && !trimmedApiUrl) {
      toast.error('URL obligatoria', {
        description: `Introduce la URL HTTPS de tu servidor ${provider.name}.`,
      });
      return;
    }
    if (trimmedApiUrl && !trimmedApiUrl.startsWith('https://')) {
      toast.error('URL no válida', {
        description: 'La URL del TPV debe comenzar con https://.',
      });
      return;
    }
    await onConnect({
      provider_name: provider.id,
      api_key: apiKey,
      access_token: accessToken,
      merchant_id: merchantId,
      ...(trimmedApiUrl ? { api_url: trimmedApiUrl } : {}),
    });
  };

  return (
    <div
      id={`pos-modal-${provider.id.toLowerCase()}`}
      className="fixed inset-0 z-50 flex items-center justify-center"
      style={{ background: 'rgba(0,0,0,0.8)', backdropFilter: 'blur(8px)' }}
      onClick={onClose}
    >
      <div
        className="relative w-full max-w-md mx-4 rounded-2xl p-5 sm:p-8"
        style={{
          background: 'linear-gradient(135deg, rgba(15,15,20,0.98) 0%, rgba(20,20,30,0.98) 100%)',
          border: `1px solid ${provider.borderColor}40`,
          boxShadow: `0 0 60px ${provider.glowColor}, 0 0 120px ${provider.glowColor}50`,
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header del modal */}
        <div className="flex items-center gap-3 mb-6">
          <span style={{ fontSize: 32 }}>{provider.icon}</span>
          <div>
            <h2 className="text-xl font-bold text-white">Conectar {provider.name}</h2>
            <p className="text-xs text-gray-400 mt-0.5">Integración segura • Tokens cifrados AES-256</p>
          </div>
          <button
            id={`close-modal-${provider.id.toLowerCase()}`}
            onClick={onClose}
            className="ml-auto text-gray-500 hover:text-white transition-colors"
            aria-label="Cerrar modal"
          >
            ✕
          </button>
        </div>

        {/* Descripción del proveedor */}
        <p className="text-sm text-gray-400 mb-6 leading-relaxed">{provider.description}</p>

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Campo de API Key (para todos excepto OAuth puro) */}
          {provider.authType === 'api_key' && (
            <div>
              <label className="block text-xs font-semibold text-gray-300 mb-1.5 uppercase tracking-wider">
                API Key
              </label>
              <input
                id={`input-api-key-${provider.id.toLowerCase()}`}
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={`Introduce tu API Key de ${provider.name}...`}
                className="w-full px-4 py-3 rounded-xl text-sm text-white placeholder-gray-600 outline-none transition-all"
                style={{
                  background: 'rgba(255,255,255,0.05)',
                  border: '1px solid rgba(255,255,255,0.08)',
                }}
                onFocus={(e) => {
                  e.target.style.borderColor = provider.borderColor;
                  e.target.style.boxShadow = `0 0 0 2px ${provider.glowColor}`;
                }}
                onBlur={(e) => {
                  e.target.style.borderColor = 'rgba(255,255,255,0.08)';
                  e.target.style.boxShadow = 'none';
                }}
                autoComplete="new-password"
              />
            </div>
          )}

          {/* URL del servidor TPV (obligatoria para Ágora, opcional para Lightspeed/Genérico) */}
          {showApiUrl && (
            <div>
              <label className="block text-xs font-semibold text-gray-300 mb-1.5 uppercase tracking-wider">
                URL del Servidor / API{' '}
                {isApiUrlRequired ? (
                  <span className="text-purple-400">*</span>
                ) : (
                  <span className="text-gray-500 font-normal normal-case">(opcional)</span>
                )}
              </label>
              <input
                id={`input-api-url-${provider.id.toLowerCase()}`}
                type="url"
                required={isApiUrlRequired}
                value={apiUrl}
                onChange={(e) => setApiUrl(e.target.value)}
                placeholder={
                  provider.id === 'AGORA'
                    ? 'https://cloud.agorapos.com/api/v1/tu_cliente'
                    : 'https://...'
                }
                className="w-full px-4 py-3 rounded-xl text-sm text-white placeholder-gray-600 outline-none transition-all"
                style={{
                  background: 'rgba(255,255,255,0.05)',
                  border: '1px solid rgba(255,255,255,0.08)',
                }}
                onFocus={(e) => {
                  e.target.style.borderColor = provider.borderColor;
                  e.target.style.boxShadow = `0 0 0 2px ${provider.glowColor}`;
                }}
                onBlur={(e) => {
                  e.target.style.borderColor = 'rgba(255,255,255,0.08)';
                  e.target.style.boxShadow = 'none';
                }}
              />
              <p className="text-xs text-gray-600 mt-1">
                Solo se permiten conexiones seguras HTTPS (https://...).
              </p>
            </div>
          )}

          {/* Campo de Access Token OAuth */}
          {provider.authType === 'oauth_token' && (
            <div>
              <label className="block text-xs font-semibold text-gray-300 mb-1.5 uppercase tracking-wider">
                Access Token OAuth2
              </label>
              <input
                id={`input-access-token-${provider.id.toLowerCase()}`}
                type="password"
                value={accessToken}
                onChange={(e) => setAccessToken(e.target.value)}
                placeholder="Introduce tu Access Token..."
                className="w-full px-4 py-3 rounded-xl text-sm text-white placeholder-gray-600 outline-none transition-all"
                style={{
                  background: 'rgba(255,255,255,0.05)',
                  border: '1px solid rgba(255,255,255,0.08)',
                }}
                onFocus={(e) => {
                  e.target.style.borderColor = provider.borderColor;
                  e.target.style.boxShadow = `0 0 0 2px ${provider.glowColor}`;
                }}
                onBlur={(e) => {
                  e.target.style.borderColor = 'rgba(255,255,255,0.08)';
                  e.target.style.boxShadow = 'none';
                }}
                autoComplete="new-password"
              />
            </div>
          )}

          {/* Merchant ID / Terminal ID */}
          <div>
            <label className="block text-xs font-semibold text-gray-300 mb-1.5 uppercase tracking-wider">
              ID de Comercio / Terminal{' '}
              <span className="text-gray-500 font-normal normal-case">(recomendado para webhooks)</span>
            </label>
            <input
              id={`input-merchant-id-${provider.id.toLowerCase()}`}
              type="text"
              value={merchantId}
              onChange={(e) => setMerchantId(e.target.value)}
              placeholder="ej. REST-001, TERM-12345..."
              className="w-full px-4 py-3 rounded-xl text-sm text-white placeholder-gray-600 outline-none transition-all"
              style={{
                background: 'rgba(255,255,255,0.05)',
                border: '1px solid rgba(255,255,255,0.08)',
              }}
              onFocus={(e) => {
                e.target.style.borderColor = provider.borderColor;
                e.target.style.boxShadow = `0 0 0 2px ${provider.glowColor}`;
              }}
              onBlur={(e) => {
                e.target.style.borderColor = 'rgba(255,255,255,0.08)';
                e.target.style.boxShadow = 'none';
              }}
            />
            <p className="text-xs text-gray-600 mt-1">
              ID que tu TPV incluye en cada webhook para identificar tu caja.
            </p>
          </div>

          {/* Aviso de seguridad */}
          <div
            className="rounded-lg px-4 py-3 text-xs text-gray-400 leading-relaxed"
            style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.05)' }}
          >
            🔐 Tus credenciales se cifran con AES-256 antes de guardarse.
            Nunca se almacenan en texto plano. El equipo Simbionte no tiene acceso a ellas.
          </div>

          {/* Botón de acción */}
          <button
            id={`btn-confirm-connect-${provider.id.toLowerCase()}`}
            type="submit"
            disabled={isLoading}
            className="w-full py-3.5 rounded-xl font-semibold text-sm transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
            style={{
              background: isLoading
                ? `${provider.badgeColor}80`
                : `linear-gradient(135deg, ${provider.badgeColor}, ${provider.borderColor})`,
              color: 'white',
              boxShadow: isLoading ? 'none' : `0 0 20px ${provider.glowColor}`,
            }}
          >
            {isLoading ? (
              <span className="flex items-center justify-center gap-2">
                <span className="inline-block w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                Estableciendo conexión...
              </span>
            ) : (
              `Conectar con ${provider.name}`
            )}
          </button>
        </form>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Tarjeta de proveedor POS
// ---------------------------------------------------------------------------

interface ProviderCardProps {
  provider: ProviderMeta;
  connection: POSConnection | undefined;
  isConnecting: boolean;
  onConnect: (p: ProviderMeta) => void;
  onDisconnect: (conn: POSConnection) => void;
}

function ProviderCard({ provider, connection, isConnecting, onConnect, onDisconnect }: ProviderCardProps) {
  const isConnected = !!connection?.is_active;
  const isSyncing = connection?.sync_status === 'SYNCING' || connection?.sync_status === 'PENDING';
  const hasFailed = connection?.sync_status === 'FAILED';

  return (
    <div
      id={`pos-card-${provider.id.toLowerCase()}`}
      className="relative rounded-2xl p-6 cursor-pointer group transition-all duration-300"
      style={{
        background: 'rgba(0, 0, 0, 0.4)',
        border: isConnected
          ? `1px solid ${provider.borderColor}60`
          : '1px solid rgba(255, 255, 255, 0.05)',
        backdropFilter: 'blur(20px)',
      }}
      onMouseEnter={(e) => {
        (e.currentTarget as HTMLDivElement).style.border = `1px solid ${provider.borderColor}60`;
        (e.currentTarget as HTMLDivElement).style.boxShadow = `0 0 30px ${provider.glowColor}, 0 8px 32px rgba(0,0,0,0.4)`;
        (e.currentTarget as HTMLDivElement).style.transform = 'translateY(-2px)';
      }}
      onMouseLeave={(e) => {
        (e.currentTarget as HTMLDivElement).style.border = isConnected
          ? `1px solid ${provider.borderColor}60`
          : '1px solid rgba(255,255,255,0.05)';
        (e.currentTarget as HTMLDivElement).style.boxShadow = isConnected
          ? `0 0 20px ${provider.glowColor}50`
          : 'none';
        (e.currentTarget as HTMLDivElement).style.transform = 'translateY(0)';
      }}
    >
      {/* Badge de estado */}
      {isConnected && (
        <div className="absolute top-4 right-4">
          {isSyncing ? (
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full"
              style={{ background: 'rgba(245,158,11,0.15)', border: '1px solid rgba(245,158,11,0.3)' }}>
              <span className="inline-block w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
              <span className="text-xs text-amber-400 font-medium">Sincronizando</span>
            </div>
          ) : hasFailed ? (
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full"
              style={{ background: 'rgba(239,68,68,0.15)', border: '1px solid rgba(239,68,68,0.3)' }}>
              <span className="text-xs text-red-400 font-medium">⚠ Error</span>
            </div>
          ) : (
            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full"
              style={{ background: 'rgba(16,185,129,0.15)', border: '1px solid rgba(16,185,129,0.3)' }}>
              <span className="inline-block w-2 h-2 rounded-full bg-emerald-400" />
              <span className="text-xs text-emerald-400 font-medium">Activo</span>
            </div>
          )}
        </div>
      )}

      {/* Icono y nombre del proveedor */}
      <div className="flex items-center gap-4 mb-4">
        <div
          className="w-14 h-14 rounded-xl flex items-center justify-center text-2xl"
          style={{
            background: `linear-gradient(135deg, ${provider.badgeColor}20, ${provider.borderColor}10)`,
            border: `1px solid ${provider.borderColor}30`,
          }}
        >
          {provider.icon}
        </div>
        <div>
          <h3 className="text-white font-semibold text-base">{provider.name}</h3>
          <span className="text-xs px-2 py-0.5 rounded-full"
            style={{ background: `${provider.badgeColor}25`, color: provider.borderColor }}>
            {provider.authType === 'oauth_token' || provider.authType === 'oauth_redirect' ? 'OAuth2' : 'API Key'}
          </span>
        </div>
      </div>

      {/* Descripción */}
      <p className="text-sm text-gray-500 leading-relaxed mb-5">{provider.description}</p>

      {/* Datos de última sincronización */}
      {connection?.last_sync && (
        <p className="text-xs text-gray-600 mb-4">
          Última sync: {new Date(connection.last_sync).toLocaleString('es-ES')}
        </p>
      )}

      {/* Loader orbital mientras sincroniza */}
      {isSyncing && (
        <div className="mb-4 p-3 rounded-xl flex items-center gap-3"
          style={{ background: 'rgba(245,158,11,0.08)', border: '1px solid rgba(245,158,11,0.15)' }}>
          <div className="relative w-8 h-8 flex-shrink-0">
            <div className="w-8 h-8 rounded-full border-2 border-amber-900 border-t-amber-400 animate-spin" />
          </div>
          <div>
            <p className="text-xs text-amber-400 font-medium">Descargando histórico...</p>
            <p className="text-xs text-gray-600 mt-0.5">La Mente Central procesa los datos en segundo plano.</p>
          </div>
        </div>
      )}

      {/* Botón de acción */}
      {isConnected ? (
        <button
          id={`btn-disconnect-${provider.id.toLowerCase()}`}
          onClick={() => connection && onDisconnect(connection)}
          className="w-full py-2.5 rounded-xl text-sm font-medium transition-all duration-200"
          style={{
            background: 'rgba(239,68,68,0.08)',
            border: '1px solid rgba(239,68,68,0.2)',
            color: '#EF4444',
          }}
          onMouseEnter={(e) => {
            (e.currentTarget as HTMLButtonElement).style.background = 'rgba(239,68,68,0.15)';
          }}
          onMouseLeave={(e) => {
            (e.currentTarget as HTMLButtonElement).style.background = 'rgba(239,68,68,0.08)';
          }}
        >
          Desconectar
        </button>
      ) : (
        <button
          id={`btn-connect-${provider.id.toLowerCase()}`}
          onClick={() => onConnect(provider)}
          disabled={isConnecting}
          className="w-full py-2.5 rounded-xl text-sm font-semibold transition-all duration-200 disabled:opacity-50"
          style={{
            background: `linear-gradient(135deg, ${provider.badgeColor}20, ${provider.borderColor}15)`,
            border: `1px solid ${provider.borderColor}30`,
            color: provider.borderColor,
          }}
          onMouseEnter={(e) => {
            if (!isConnecting) {
              (e.currentTarget as HTMLButtonElement).style.background = `linear-gradient(135deg, ${provider.badgeColor}35, ${provider.borderColor}25)`;
              (e.currentTarget as HTMLButtonElement).style.boxShadow = `0 0 15px ${provider.glowColor}`;
            }
          }}
          onMouseLeave={(e) => {
            (e.currentTarget as HTMLButtonElement).style.background = `linear-gradient(135deg, ${provider.badgeColor}20, ${provider.borderColor}15)`;
            (e.currentTarget as HTMLButtonElement).style.boxShadow = 'none';
          }}
        >
          {isConnecting ? '...' : 'Conectar'}
        </button>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// POSManager — Componente principal
// ---------------------------------------------------------------------------

export default function POSManager() {
  const { connections, isLoading, setConnections, setLoading, addConnection, removeConnection, getSyncingConnections } =
    usePOSStore();
  const [selectedProvider, setSelectedProvider] = useState<ProviderMeta | null>(null);
  const [connectingProvider, setConnectingProvider] = useState<POSProvider | null>(null);
  const hasSyncing = getSyncingConnections().length > 0;

  // Activar polling solo si hay conexiones sincronizando
  usePOSPolling(hasSyncing);

  // Cargar conexiones al montar
  useEffect(() => {
    let isMounted = true;
    const controller = new AbortController();

    const load = async () => {
      setLoading(true);
      try {
        const data = await posApi.getConnections(controller.signal);
        if (isMounted) setConnections(data);
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        if (isMounted) {
          toast.error('Error al cargar conexiones TPV', {
            description: 'No se pudo sincronizar la lista de puntos de venta.',
          });
        }
      } finally {
        if (isMounted) setLoading(false);
      }
    };

    load();

    return () => {
      isMounted = false;
      controller.abort();
    };
  }, [setConnections, setLoading]);

  // Conectar un TPV
  const handleConnect = useCallback(
    async (payload: POSConnectPayload) => {
      setConnectingProvider(payload.provider_name);
      try {
        const result = await posApi.connect(payload);
        addConnection(result);
        setSelectedProvider(null);
        toast.success('Mente Central: Conexión establecida', {
          description: `${payload.provider_name}: sincronización histórica iniciada en segundo plano.`,
          duration: 6000,
        });
      } catch (err: unknown) {
        const message = err instanceof Error ? err.message : 'Error desconocido';
        toast.error('Error de Comunicación con la Mente Central', {
          description: `${payload.provider_name}: ${message}`,
          duration: 7000,
        });
      } finally {
        setConnectingProvider(null);
      }
    },
    [addConnection]
  );

  // Desconectar un TPV
  const handleDisconnect = useCallback(
    async (connection: POSConnection) => {
      try {
        await posApi.disconnect(connection.id);
        removeConnection(connection.id);
        toast.info('TPV desconectado', {
          description: `${connection.provider_display}: desconectado correctamente. El histórico se conserva.`,
        });
      } catch (err: unknown) {
        const message = err instanceof Error ? err.message : 'Error desconocido';
        toast.error('Error al desconectar', { description: message });
      }
    },
    [removeConnection]
  );

  const handlePosterOAuth = useCallback(async () => {
    setConnectingProvider('POSTER');
    try {
      const res = await posApi.getPosterAuthUrl();
      if (!res?.auth_url || !res.auth_url.startsWith('https://joinposter.com/')) {
        throw new Error('URL de autorización de Poster POS inválida.');
      }
      toast.info('Redirigiendo a Poster POS...');
      window.location.href = res.auth_url;
    } catch (err: unknown) {
      const message =
        err instanceof Error ? err.message : 'No se pudo iniciar la autorización con Poster POS.';
      toast.error('Error de Comunicación con Poster POS', { description: message });
      setConnectingProvider(null);
    }
  }, []);

  return (
    <section
      id="pos-manager"
      className="w-full"
      style={{ fontFamily: "'Inter', 'Outfit', sans-serif" }}
    >
      {/* Header */}
      <div className="mb-8">
        <div className="flex items-center gap-3 mb-2">
          <div
            className="w-10 h-10 rounded-xl flex items-center justify-center"
            style={{ background: 'linear-gradient(135deg, #7C3AED20, #8B5CF620)', border: '1px solid #8B5CF630' }}
          >
            🔌
          </div>
          <div>
            <h1 className="text-2xl font-bold text-white">Integraciones TPV</h1>
            <p className="text-sm text-gray-500 mt-0.5">
              Conecta tu sistema de caja para activar el Motor Prescriptivo y el Escudo Anti-HERMES
            </p>
          </div>
        </div>

        {/* Línea divisora con gradiente */}
        <div
          className="mt-6 h-px"
          style={{ background: 'linear-gradient(90deg, rgba(139,92,246,0.4) 0%, rgba(255,255,255,0.05) 60%, transparent 100%)' }}
        />
      </div>

      {/* Skeleton de carga inicial */}
      {isLoading ? (
        <POSGridSkeleton count={4} />
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {SUPPORTED_PROVIDERS.map((provider) => {
            const connection = connections.find(
              (c) => c.provider_name === provider.id && c.is_active
            );
            return (
              <ProviderCard
                key={provider.id}
                provider={provider}
                connection={connection}
                isConnecting={connectingProvider === provider.id}
                onConnect={(p) => {
                  if (p.authType === 'oauth_redirect') {
                    void handlePosterOAuth();
                  } else {
                    setSelectedProvider(p);
                  }
                }}
                onDisconnect={handleDisconnect}
              />
            );
          })}
        </div>
      )}

      {/* Leyenda informativa */}
      <div
        className="mt-6 p-4 rounded-xl"
        style={{ background: 'rgba(139,92,246,0.05)', border: '1px solid rgba(139,92,246,0.12)' }}
      >
        <p className="text-xs text-gray-500 leading-relaxed">
          <span className="text-purple-400 font-semibold">Motor Anti-HERMES activo:</span>{' '}
          Cada ticket conectado se desglosa por IVA, cantidad y precio unitario. La IA cruza los datos con
          las cuentas bancarias para detectar anomalías fiscales, mermas y fraude interno en tiempo real.
          Los tokens de acceso se cifran con AES-256 y nunca se almacenan en texto plano.
        </p>
      </div>

      {/* Modal de conexión */}
      {selectedProvider && (
        <ConnectModal
          provider={selectedProvider}
          onClose={() => setSelectedProvider(null)}
          onConnect={handleConnect}
          isLoading={connectingProvider === selectedProvider.id}
        />
      )}
    </section>
  );
}
