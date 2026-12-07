import * as React from "react"
import { cn } from "@/lib/utils"

const Card = React.forwardRef<
  HTMLDivElement,
  React.HTMLAttributes<HTMLDivElement>
>(({ className, ...propiedades }, ref) => (
  <div
    ref={ref}
    className={cn(
      "rounded-2xl border border-white/5 bg-card/80 backdrop-blur-md text-card-foreground shadow-sm",
      className
    )}
    {...propiedades}
  />
))
Card.displayName = "Tarjeta"

export { Card }
