import * as React from "react"
import { createPortal } from "react-dom"
import { X } from "lucide-react"

interface DialogProps {
  isOpen: boolean
  onClose: () => void
  children: React.ReactNode
  title?: string
}

const Dialog = ({ isOpen, onClose, children, title }: DialogProps) => {
  const [mounted, setMounted] = React.useState(false)

  React.useEffect(() => {
    setMounted(true)
  }, [])

  if (!isOpen || !mounted) return null

  // Portal to body to avoid z-index/fixed position issues with sticky parents
  const content = (
    <div className="fixed inset-0 z-[100] flex items-center justify-center">
      {/* Backdrop */}
      <div 
        className="fixed inset-0 bg-black/80 backdrop-blur-sm transition-opacity" 
        onClick={onClose}
      />
      
      {/* Content */}
      <div className="relative z-[100] grid w-full max-w-lg gap-4 border border-white/10 bg-[#0a0a0a] p-6 shadow-2xl duration-200 sm:rounded-lg animate-in fade-in-0 zoom-in-95 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95">
        <div className="flex flex-col space-y-1.5 text-center sm:text-left">
           <div className="flex items-center justify-between">
              {title && <h2 className="text-lg font-semibold leading-none tracking-tight">{title}</h2>}
              <button 
                onClick={onClose}
                className="rounded-sm opacity-70 ring-offset-background transition-opacity hover:opacity-100 focus:outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2 disabled:pointer-events-none data-[state=open]:bg-accent data-[state=open]:text-muted-foreground"
              >
                <X className="h-4 w-4" />
                <span className="sr-only">Close</span>
              </button>
           </div>
        </div>
        {children}
      </div>
    </div>
  )

  // Safe SSR check
  if (typeof document === 'undefined') return null

  return createPortal(content, document.body)
}

export { Dialog }
