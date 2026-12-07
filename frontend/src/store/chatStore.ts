import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';

export type ChatAvatarState = 'idle' | 'thinking' | 'alert' | 'streaming';

export type ChatCitation = Record<string, unknown> | string;

export interface MissingDataCta {
  label: string;
  route: string;
}

export interface PendingChatPrompt {
  prompt: string;
  domain?: string;
  requestedAt: number;
}

export interface ChatMessage {
  id: string;
  sender: 'user' | 'simbionte';
  role: 'user' | 'ia';
  text: string;
  content: string;
  timestamp: string;
  severity?: 'normal' | 'warning' | 'critical';
  type?: 'text' | 'schedule_proposal' | 'missing_data_cta';
  metadata?: Record<string, unknown>;
  citations?: ChatCitation[];
  data_references?: ChatCitation[];
  abstained?: boolean;
  is_fiscal_auditable?: boolean;
  grounding_violation?: boolean;
  missing_data_cta?: MissingDataCta | null;
  action_type?: string | null;
  provider_used?: string;
  latency_ms?: number;
  simulated?: boolean;
}

export interface AddMessageInput {
  id?: string;
  sender?: 'user' | 'simbionte';
  role?: 'user' | 'ia';
  text?: string;
  content?: string;
  timestamp?: string;
  severity?: 'normal' | 'warning' | 'critical';
  type?: 'text' | 'schedule_proposal' | 'missing_data_cta';
  metadata?: Record<string, unknown>;
  citations?: ChatCitation[];
  data_references?: ChatCitation[];
  abstained?: boolean;
  is_fiscal_auditable?: boolean;
  grounding_violation?: boolean;
  missing_data_cta?: MissingDataCta | null;
  action_type?: string | null;
  provider_used?: string;
  latency_ms?: number;
  simulated?: boolean;
}

export interface ChatStoreState {
  isOpen: boolean;
  avatarState: ChatAvatarState;
  status: ChatAvatarState;
  hasUnreadCriticalAlert: boolean;
  messages: ChatMessage[];
  isTyping: boolean;
  pendingPrompt: PendingChatPrompt | null;
  _hasHydrated: boolean;

  setIsOpen: (open: boolean) => void;
  openChat: () => void;
  closeChat: () => void;
  toggleChat: () => void;
  openWithPrompt: (prompt: string, context?: { domain?: string }) => void;
  consumePendingPrompt: () => PendingChatPrompt | null;

  setAvatarState: (state: ChatAvatarState) => void;
  setAvatarStatus: (status: ChatAvatarState) => void;
  setHasUnreadCriticalAlert: (alert: boolean) => void;

  addMessage: (message: AddMessageInput) => void;
  sendMessage: (message: AddMessageInput) => void;
  clearMessages: () => void;
  clearHistory: () => void;

  setTyping: (isTyping: boolean) => void;
  setHasHydrated: (hydrated: boolean) => void;
}

const WELCOME_TEXT =
  '[DIAGNÓSTICO TÁCTICO]\nCFO IA de Simbionte conectado. Consulta tus facturas OCR, ventas TPV, cuadrantes horarios, tesorería bancaria, escandallos o proyección fiscal Anti-HERMES.\n\n[DIRECTIVA INMEDIATA]\nFormula tu consulta sobre los datos reales registrados en tu cuenta o usa "Consultar al CFO IA" en cualquier módulo.';

const createInitialMessage = (id = 'init-1', text = WELCOME_TEXT): ChatMessage => ({
  id,
  sender: 'simbionte',
  role: 'ia',
  text,
  content: text,
  timestamp: new Date().toISOString(),
  severity: 'normal',
  type: 'text',
});

export const useChatStore = create<ChatStoreState>()(
  persist(
    (set, get) => ({
      isOpen: false,
      avatarState: 'idle',
      status: 'idle',
      hasUnreadCriticalAlert: false,
      messages: [createInitialMessage()],
      isTyping: false,
      pendingPrompt: null,
      _hasHydrated: false,

      setIsOpen: (open: boolean) =>
        set((state) => ({
          isOpen: open,
          hasUnreadCriticalAlert: open ? false : state.hasUnreadCriticalAlert,
        })),

      openChat: () =>
        set({
          isOpen: true,
          hasUnreadCriticalAlert: false,
        }),

      closeChat: () => set({ isOpen: false }),

      toggleChat: () =>
        set((state) => {
          const nextState = !state.isOpen;
          return {
            isOpen: nextState,
            hasUnreadCriticalAlert: nextState ? false : state.hasUnreadCriticalAlert,
          };
        }),

      openWithPrompt: (prompt: string, context?: { domain?: string }) => {
        const cleanPrompt = prompt.trim();
        if (!cleanPrompt) {
          get().openChat();
          return;
        }
        set({
          isOpen: true,
          hasUnreadCriticalAlert: false,
          pendingPrompt: {
            prompt: cleanPrompt,
            domain: context?.domain,
            requestedAt: Date.now(),
          },
        });
      },

      consumePendingPrompt: () => {
        const current = get().pendingPrompt;
        if (current) {
          set({ pendingPrompt: null });
        }
        return current;
      },

      setAvatarState: (avatarState: ChatAvatarState) =>
        set({
          avatarState,
          status: avatarState,
        }),

      setAvatarStatus: (status: ChatAvatarState) =>
        set({
          avatarState: status,
          status,
        }),

      setHasUnreadCriticalAlert: (hasUnreadCriticalAlert: boolean) =>
        set({ hasUnreadCriticalAlert }),

      addMessage: (msg: AddMessageInput) => {
        const sender: 'user' | 'simbionte' =
          msg.sender ?? (msg.role === 'ia' ? 'simbionte' : 'user');
        const role: 'user' | 'ia' =
          msg.role ?? (msg.sender === 'simbionte' ? 'ia' : 'user');
        const resolvedText =
          typeof msg.text === 'string'
            ? msg.text
            : typeof msg.content === 'string'
            ? msg.content
            : '';
        const content = typeof msg.content === 'string' ? msg.content : resolvedText;
        const severity: 'normal' | 'warning' | 'critical' = msg.severity ?? 'normal';

        const newMsg: ChatMessage = {
          id: msg.id || `msg-${Date.now()}-${Math.random().toString(36).substring(2, 7)}`,
          sender,
          role,
          text: resolvedText,
          content,
          timestamp: msg.timestamp || new Date().toISOString(),
          severity,
          type: msg.type || 'text',
          metadata: msg.metadata,
          citations: msg.citations,
          data_references: msg.data_references,
          abstained: msg.abstained,
          is_fiscal_auditable: msg.is_fiscal_auditable,
          grounding_violation: msg.grounding_violation,
          missing_data_cta: msg.missing_data_cta,
          action_type: msg.action_type,
          provider_used: msg.provider_used,
          latency_ms: msg.latency_ms,
          simulated: msg.simulated,
        };

        set((state) => ({
          messages: [...state.messages, newMsg],
          hasUnreadCriticalAlert:
            !state.isOpen && (severity === 'critical' || severity === 'warning')
              ? true
              : state.hasUnreadCriticalAlert,
        }));
      },

      sendMessage: (msg: AddMessageInput) => {
        get().addMessage(msg);
      },

      clearMessages: () => set({ messages: [] }),

      clearHistory: () =>
        set({
          messages: [
            createInitialMessage(
              `init-${Date.now()}`,
              '[DIAGNÓSTICO TÁCTICO]\nHistorial purgado. Terminal del CFO IA lista para nuevas consultas verificadas sobre tu negocio.'
            ),
          ],
          pendingPrompt: null,
          avatarState: 'idle',
          status: 'idle',
          isTyping: false,
        }),

      setTyping: (isTyping: boolean) => set({ isTyping }),

      setHasHydrated: (hydrated: boolean) => set({ _hasHydrated: hydrated }),
    }),
    {
      name: 'simbionte-chat-storage',
      storage: createJSONStorage(() =>
        typeof window !== 'undefined'
          ? window.sessionStorage
          : {
              getItem: () => null,
              setItem: () => null,
              removeItem: () => null,
            }
      ),
      onRehydrateStorage: () => (state) => {
        if (state) {
          state.setHasHydrated(true);
        }
      },
      partialize: (state) => ({
        messages: state.messages.map((m) => ({
          ...m,
          content: typeof m.content === 'string' ? m.content : m.text,
        })),
      }),
    }
  )
);
