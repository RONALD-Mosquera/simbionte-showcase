import React from 'react';
import Link from 'next/link';

export function Footer() {
  return (
    <footer className="py-8 border-t border-white/5 mt-auto text-center px-4 space-y-4">
      <div className="flex flex-wrap items-center justify-center gap-6 text-xs text-zinc-400">
        <Link href="/terminos" className="hover:text-[#ccff00] transition-colors">
          Términos y Condiciones
        </Link>
        <Link href="/privacidad" className="hover:text-[#ccff00] transition-colors">
          Política de Privacidad
        </Link>
        <Link href="/reembolsos" className="hover:text-[#ccff00] transition-colors">
          Política de Reembolso
        </Link>
      </div>

      <p className="text-[10px] text-zinc-500 max-w-2xl mx-auto leading-relaxed">
        Descargo Regulatorio: Simbionte Sandbox es un entorno de simulación algorítmica y demostración comercial. Los datos proyectados son de naturaleza analítica ilustrativa y no constituyen asesoramiento contable, fiscal o financiero regulado.
      </p>

      <p className="text-[10px] text-zinc-500 uppercase tracking-widest opacity-60">
        © 2026 Celeste Global Ventures LLC. Todos los derechos reservados.
      </p>
    </footer>
  );
}
