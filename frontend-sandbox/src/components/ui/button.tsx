import * as React from "react"
import { cn } from "@/lib/utils"

export interface PropiedadesBoton
  extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'ghost' | 'destructive' | 'outline'
  size?: 'sm' | 'md' | 'lg' | 'icon'
}

const Button = React.forwardRef<HTMLButtonElement, PropiedadesBoton>(
  ({ className, variant = 'primary', size = 'md', ...propiedades }, ref) => {
    return (
      <button
        ref={ref}
        suppressHydrationWarning
        className={cn(
          "inline-flex items-center justify-center rounded-xl font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:pointer-events-none disabled:opacity-50 active:scale-95",
          // Variantes
          variant === 'primary' && "bg-primary text-primary-foreground hover:bg-primary/90 shadow-lg shadow-primary/20",
          variant === 'secondary' && "bg-secondary text-secondary-foreground hover:bg-secondary/80",
          variant === 'destructive' && "bg-destructive text-destructive-foreground hover:bg-destructive/90 shadow-lg shadow-destructive/20",
          variant === 'ghost' && "hover:bg-accent hover:text-accent-foreground",
          variant === 'outline' && "border border-white/10 bg-transparent hover:bg-accent hover:text-accent-foreground",
          // Tamaños
          size === 'sm' && "h-8 px-3 text-xs",
          size === 'md' && "h-10 px-4 py-2",
          size === 'lg' && "h-12 px-8 text-lg",
          size === 'icon' && "h-10 w-10",
          className
        )}
        {...propiedades}
      />
    )
  }
)
Button.displayName = "Boton"

export { Button }
