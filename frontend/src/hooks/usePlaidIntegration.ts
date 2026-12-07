import { useCallback, useEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import type {
    PlaidHandler,
    PlaidLinkOnSuccess,
    PlaidLinkOnSuccessMetadata,
} from "react-plaid-link";
import { useAuthStore } from "@/stores/authStore";
import { api } from "@/services/apiGateway";
import type { BankLinkSessionResponse } from "@/services/api";
import {
    isAuthOrCallbackPath,
    isBankingCallbackPath,
    isUserProOrAdmin,
} from "@/lib/authRouting";
import { resolveFeatureFlags } from "@/lib/featureFlags";
import { toast } from "sonner";

const PLAID_SCRIPT_URL = "https://cdn.plaid.com/link/v2/stable/link-initialize.js";
let plaidScriptPromise: Promise<void> | null = null;

export interface UsePlaidIntegrationOptions {
    autoInit?: boolean;
    provider?: "PLAID";
    onSuccess?: () => void | Promise<void>;
}

export interface ConnectBankOptions {
    provider?: "PLAID";
    institutionId?: string;
    redirectUrl?: string;
}

export function isSafeRedirectUrl(rawUrl: string): boolean {
    try {
        const parsed = new URL(rawUrl);
        if (parsed.username || parsed.password) {
            return false;
        }
        if (parsed.protocol === "https:") return true;
        if (
            typeof window !== "undefined" &&
            parsed.protocol === "http:" &&
            parsed.origin === window.location.origin
        ) {
            return true;
        }
        return false;
    } catch {
        return false;
    }
}

function ensurePlaidScriptLoaded(): Promise<void> {
    if (typeof window === "undefined") {
        return Promise.resolve();
    }
    if (window.Plaid) {
        return Promise.resolve();
    }
    if (plaidScriptPromise) {
        return plaidScriptPromise;
    }

    plaidScriptPromise = new Promise<void>((resolve, reject) => {
        const existingScript = document.querySelector<HTMLScriptElement>(
            `script[src="${PLAID_SCRIPT_URL}"]`
        );

        if (existingScript) {
            if (window.Plaid) {
                resolve();
                return;
            }
            existingScript.addEventListener("load", () => resolve(), { once: true });
            existingScript.addEventListener(
                "error",
                () => {
                    plaidScriptPromise = null;
                    reject(new Error("No se pudo cargar el script de Plaid."));
                },
                { once: true }
            );
            return;
        }

        const script = document.createElement("script");
        script.src = PLAID_SCRIPT_URL;
        script.async = true;
        script.addEventListener("load", () => resolve(), { once: true });
        script.addEventListener(
            "error",
            () => {
                plaidScriptPromise = null;
                reject(new Error("No se pudo cargar el script de Plaid."));
            },
            { once: true }
        );
        document.body.appendChild(script);
    });

    return plaidScriptPromise;
}

export function usePlaidIntegration(options: UsePlaidIntegrationOptions = {}) {
    const { autoInit = true, provider: preferredProvider, onSuccess: onLinkedCallback } = options;
    const pathname = usePathname();
    const router = useRouter();
    const { accessToken, user, isBankConnected, setBankConnected } = useAuthStore();

    const [token, setToken] = useState<string | null>(null);
    const [provider] = useState<"PLAID">(preferredProvider ?? "PLAID");
    const [plaidReady, setPlaidReady] = useState(false);
    const [isConnecting, setIsConnecting] = useState(false);
    const handlerRef = useRef<PlaidHandler | null>(null);
    const pendingPlaidOpenRef = useRef(false);
    const tokenRef = useRef<string | null>(null);
    const plaidReadyRef = useRef(false);

    const targetProvider = preferredProvider ?? "PLAID";
    const { openBanking: isOpenBankingEnabled } = resolveFeatureFlags(user);

    const canInitialize =
        isOpenBankingEnabled &&
        Boolean(accessToken) &&
        !isBankConnected &&
        !isAuthOrCallbackPath(pathname) &&
        !isBankingCallbackPath(pathname) &&
        isUserProOrAdmin(user) &&
        user?.role === "OWNER";

    const handleSessionResponse = useCallback((session: BankLinkSessionResponse, shouldOpen = false) => {
        if (session.provider === "PLAID" && session.link_token) {
            if (
                shouldOpen &&
                handlerRef.current &&
                plaidReadyRef.current &&
                tokenRef.current === session.link_token
            ) {
                handlerRef.current.open();
                return;
            }
            pendingPlaidOpenRef.current = shouldOpen;
            tokenRef.current = session.link_token;
            setToken(session.link_token);
            return;
        }

        if (shouldOpen) {
            throw new Error("El servidor no devolvió una sesión de enlace bancario válida.");
        }
    }, []);

    useEffect(() => {
        if (!autoInit || !canInitialize || targetProvider !== "PLAID") {
            return;
        }

        let isMounted = true;

        async function fetchPlaidToken() {
            try {
                const data = await api.createBankLinkSession({ provider: "PLAID" });
                if (!isMounted) return;
                handleSessionResponse(data, false);
            } catch (err: unknown) {
                if (isMounted) {
                    const description =
                        err instanceof Error ? err.message : "No se pudo inicializar Plaid Link.";
                    toast.error("Error al inicializar sesión segura con Plaid.", { description });
                }
            }
        }

        void fetchPlaidToken();

        return () => {
            isMounted = false;
        };
    }, [autoInit, canInitialize, targetProvider, handleSessionResponse]);

    const onSuccess: PlaidLinkOnSuccess = useCallback(
        async (public_token: string, metadata: PlaidLinkOnSuccessMetadata) => {
            if (!accessToken) {
                toast.error("Sesión expirada. Vuelve a iniciar sesión para completar la vinculación bancaria.");
                return;
            }
            try {
                await api.completeBankCallback({
                    provider: "PLAID",
                    public_token,
                    institution_name: metadata.institution?.name || "Banco Desconocido",
                    institution_id: metadata.institution?.institution_id || "ins_unknown",
                });

                toast.success("Conexión Bancaria Establecida - Protocolo de Encriptación Activo", {
                    description: "Tus datos fluyen por túneles seguros y aislados.",
                    style: {
                        backgroundColor: "#09090b",
                        color: "#00FF66",
                        border: "1px solid rgba(0, 255, 102, 0.25)",
                        boxShadow: "0 0 20px rgba(0, 255, 102, 0.12)",
                    },
                });

                tokenRef.current = null;
                setToken(null);
                setBankConnected(true);
                if (onLinkedCallback) {
                    await onLinkedCallback();
                }
            } catch {
                toast.error("Fallo Criptográfico: No pudimos enlazar tu entidad bancaria.");
            }
        },
        [accessToken, onLinkedCallback, setBankConnected]
    );

    useEffect(() => {
        if (!accessToken || provider !== "PLAID" || !token) {
            return;
        }

        let isMounted = true;

        void ensurePlaidScriptLoaded()
            .then(() => {
                if (!isMounted || !window.Plaid) return;

                if (handlerRef.current) {
                    handlerRef.current.destroy();
                    handlerRef.current = null;
                }

                const handler = window.Plaid.create({
                    token,
                    onSuccess,
                    onExit: (err) => {
                        if (err) {
                            toast.error("Autorización bancaria cancelada o con error", {
                                description:
                                    err.display_message || err.error_message || "Inténtalo de nuevo.",
                            });
                        }
                    },
                    onLoad: () => {
                        if (isMounted) {
                            plaidReadyRef.current = true;
                            setPlaidReady(true);
                            if (pendingPlaidOpenRef.current) {
                                pendingPlaidOpenRef.current = false;
                                handler.open();
                            }
                        }
                    },
                });

                handlerRef.current = handler;
                plaidReadyRef.current = true;
                setPlaidReady(true);
                if (pendingPlaidOpenRef.current) {
                    pendingPlaidOpenRef.current = false;
                    handler.open();
                }
            })
            .catch((err: unknown) => {
                if (isMounted) {
                    const shouldNotify = pendingPlaidOpenRef.current;
                    plaidReadyRef.current = false;
                    setPlaidReady(false);
                    pendingPlaidOpenRef.current = false;
                    if (shouldNotify) {
                        toast.error("No se pudo cargar Plaid Link", {
                            description:
                                err instanceof Error ? err.message : "Comprueba tu conexión.",
                        });
                    }
                }
            });

        return () => {
            isMounted = false;
            plaidReadyRef.current = false;
            setPlaidReady(false);
            if (handlerRef.current) {
                handlerRef.current.destroy();
                handlerRef.current = null;
            }
        };
    }, [accessToken, provider, token, onSuccess]);

    const connectBank = useCallback(
        async (connectOptions: ConnectBankOptions = {}) => {
            if (!isOpenBankingEnabled) {
                toast.info("Conexión bancaria disponible próximamente", {
                    description: "Durante la Beta Cerrada usa el Escáner IA, Cierres Z y Saldos manuales.",
                });
                return;
            }
            const resolvedProvider = connectOptions.provider ?? preferredProvider ?? "PLAID";

            if (handlerRef.current && plaidReadyRef.current) {
                handlerRef.current.open();
                return;
            }

            setIsConnecting(true);
            try {
                const defaultRedirect =
                    typeof window !== "undefined"
                        ? `${window.location.origin}/finance/banking/callback`
                        : undefined;
                const resolvedRedirect = connectOptions.redirectUrl ?? defaultRedirect;
                if (resolvedRedirect && !isSafeRedirectUrl(resolvedRedirect)) {
                    throw new Error(
                        "La URL de retorno bancaria configurada no es segura o no es válida."
                    );
                }
                const session = await api.createBankLinkSession({
                    provider: resolvedProvider,
                    institution_id: connectOptions.institutionId,
                    redirect_url: resolvedRedirect,
                });
                handleSessionResponse(session, true);
            } catch (err: unknown) {
                const message =
                    err instanceof Error ? err.message : "No se pudo iniciar la autorización bancaria.";
                toast.error("Error al iniciar conexión bancaria", {
                    description: message,
                });
                throw err;
            } finally {
                setIsConnecting(false);
            }
        },
        [handleSessionResponse, isOpenBankingEnabled, preferredProvider]
    );

    const openBankLink = useCallback(() => {
        if (!isOpenBankingEnabled) {
            toast.info("Conexión bancaria disponible próximamente");
            return;
        }
        if (handlerRef.current && plaidReady) {
            handlerRef.current.open();
            return;
        }
        if (canInitialize) {
            void connectBank({ provider: "PLAID" }).catch(() => {});
            return;
        }
        router.push("/connect-bank");
    }, [plaidReady, canInitialize, connectBank, isOpenBankingEnabled, router]);

    const ready = canInitialize && plaidReady;

    return {
        open: openBankLink,
        openBankLink,
        ready,
        isBankConnected,
        provider,
        isConnecting,
        connectBank,
    };
}
