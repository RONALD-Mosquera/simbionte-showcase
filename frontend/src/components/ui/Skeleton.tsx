import React from "react";
import { cn } from "@/lib/utils";

export interface SkeletonProps extends React.HTMLAttributes<HTMLDivElement> {
  /**
   * Tipo visual del esqueleto para aplicar formas y proporciones anatómicas estándar:
   * - 'text': Líneas de texto con bordes redondeados suaves.
   * - 'circular': Elementos redondos (avatares, medallas, iconos).
   * - 'rectangular': Tarjetas, cajas de métricas, botones y bloques.
   * - 'chart': Bloque simulador de gráficos con retícula interna sutil para CLS = 0.
   * @default 'rectangular'
   */
  variant?: "text" | "circular" | "rectangular" | "chart";
  /**
   * Activa un barrido de luz (shimmer) sutil mediante gradiente en lugar del pulso plano.
   * @default false
   */
  shimmer?: boolean;
  /**
   * Mensaje descriptivo para lectores de pantalla (WAI-ARIA).
   * @default "Cargando datos..."
   */
  accessibleLabel?: string;
}

/**
 * Componente base Skeleton para la gestión de estados de carga en Simbionte.
 * Diseñado con estética "Premium Dark", compatible con React 19 y Next.js 16 (Server & Client).
 */
export function Skeleton({
  className,
  variant = "rectangular",
  shimmer = false,
  accessibleLabel = "Cargando datos...",
  children,
  ...props
}: SkeletonProps) {
  // Configuración de variantes con tokens Tailwind CSS v4 para Simbionte Dark Theme
  const variantClasses = {
    text: "h-4 w-full rounded-md",
    circular: "rounded-full aspect-square shrink-0",
    rectangular: "rounded-xl",
    chart: "rounded-xl relative overflow-hidden flex flex-col justify-end p-4 gap-2",
  };

  return (
    <div
      role="status"
      aria-busy="true"
      aria-live="polite"
      className={cn(
        // Base estética Simbionte Dark: fondo neutro sutil con borde ultrafino
        "relative overflow-hidden select-none pointer-events-none",
        "bg-white/[0.04] dark:bg-zinc-900/60 border border-white/5",
        // Animación monocromática
        !shimmer && "animate-pulse",
        variantClasses[variant],
        className
      )}
      {...props}
    >
      {/* Efecto Shimmer opcional para pantallas de alta visibilidad */}
      {shimmer && (
        <div
          className="absolute inset-0 -translate-x-full animate-[shimmer_2s_infinite] bg-gradient-to-r from-transparent via-white/[0.05] to-transparent"
          aria-hidden="true"
        />
      )}

      {/* Estructura interna decorativa para la variante 'chart' para simular ejes y barras */}
      {variant === "chart" && (
        <div className="w-full h-full flex items-end justify-between gap-2 pt-8" aria-hidden="true">
          <div className="w-full bg-white/[0.03] rounded-t-sm h-[45%] animate-pulse" />
          <div className="w-full bg-white/[0.03] rounded-t-sm h-[75%] animate-pulse delay-75" />
          <div className="w-full bg-white/[0.03] rounded-t-sm h-[60%] animate-pulse delay-150" />
          <div className="w-full bg-white/[0.03] rounded-t-sm h-[90%] animate-pulse delay-200" />
          <div className="w-full bg-white/[0.03] rounded-t-sm h-[35%] animate-pulse delay-300" />
          <div className="w-full bg-white/[0.03] rounded-t-sm h-[80%] animate-pulse delay-100" />
          <div className="w-full bg-white/[0.03] rounded-t-sm h-[50%] animate-pulse delay-200" />
        </div>
      )}

      {/* Contenido auxiliar si se requiere anidar sub-esqueletos */}
      {children}

      {/* Accesibilidad WAI-ARIA para lectores de pantalla */}
      <span className="sr-only">{accessibleLabel}</span>
    </div>
  );
}

export default Skeleton;
