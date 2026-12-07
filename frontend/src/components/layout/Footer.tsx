import React from 'react';

export function Footer() {
  return (
    <footer className="py-8 border-t border-white/5 mt-auto text-center px-4 space-y-3">
      <div className="flex flex-wrap items-center justify-center gap-x-5 gap-y-2 text-[11px] text-zinc-500">
        <a
          href="https://www.simbionte.net/terminos/"
          target="_blank"
          rel="noopener noreferrer"
          className="hover:text-zinc-300 transition-colors"
        >
          Términos y Condiciones
        </a>
        <a
          href="https://www.simbionte.net/privacidad/"
          target="_blank"
          rel="noopener noreferrer"
          className="hover:text-zinc-300 transition-colors"
        >
          Política de Privacidad
        </a>
        <a
          href="https://www.simbionte.net/reembolsos/"
          target="_blank"
          rel="noopener noreferrer"
          className="hover:text-zinc-300 transition-colors"
        >
          Reembolso y Cancelación
        </a>
        <a
          href="mailto:info@simbionte.net"
          className="hover:text-zinc-300 transition-colors"
        >
          info@simbionte.net
        </a>
      </div>
      <p className="text-[10px] text-muted-foreground uppercase tracking-widest opacity-50">
        © 2026 Celeste Global Ventures LLC. Todos los derechos reservados.
      </p>
    </footer>
  );
}
