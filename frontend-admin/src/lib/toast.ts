export type AdminToastType = 'success' | 'error' | 'info';

export interface AdminToastMessage {
  id: string;
  type: AdminToastType;
  message: string;
}

type ToastListener = (item: AdminToastMessage) => void;

const listeners = new Set<ToastListener>();

function emitToast(type: AdminToastType, message: string): void {
  const item: AdminToastMessage = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    type,
    message,
  };
  listeners.forEach((listener) => listener(item));
}

export function subscribeAdminToast(listener: ToastListener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export const toast = {
  success: (message: string) => emitToast('success', message),
  error: (message: string) => emitToast('error', message),
  info: (message: string) => emitToast('info', message),
};
