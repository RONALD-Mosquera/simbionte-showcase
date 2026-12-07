"use client"

import { useState, useRef, useEffect, useCallback } from "react"
import { Upload, Camera, FileText, X, Check, ScanLine, AlertTriangle, Calendar, ArrowUpRight, Info, ShieldCheck, Loader2 } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { cn } from "@/lib/utils"
import { ScannedDocument } from "../types"
import type { BillingUsage } from "@/services/apiGateway"
import { useAuthStore } from "@/stores/authStore"
import { computeTrialDayNumber } from "@/components/layout/TrialCalibrationBanner"
import { resolveFeatureFlags } from "@/lib/featureFlags"
import Link from "next/link"
import Image from "next/image"
import { useRouter } from "next/navigation"

const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;
const ALLOWED_UPLOAD_MIME_TYPES = new Set([
  'application/pdf',
  'image/jpeg',
  'image/jpg',
  'image/png',
  'image/webp',
]);
const ALLOWED_UPLOAD_EXTENSIONS = /\.(pdf|jpe?g|png|webp)$/i;

async function compressImageForUpload(file: File): Promise<File> {
  if (!file.type.startsWith('image/') || typeof window === 'undefined') {
    return file;
  }
  return new Promise<File>((resolve) => {
    const objectUrl = URL.createObjectURL(file);
    const img = new window.Image();
    img.onload = () => {
      try {
        const maxWidth = 2000;
        const scale = img.width > maxWidth ? maxWidth / img.width : 1;
        const targetWidth = Math.max(1, Math.round(img.width * scale));
        const targetHeight = Math.max(1, Math.round(img.height * scale));
        const canvas = document.createElement('canvas');
        canvas.width = targetWidth;
        canvas.height = targetHeight;
        const ctx = canvas.getContext('2d');
        if (!ctx) {
          URL.revokeObjectURL(objectUrl);
          resolve(file);
          return;
        }
        ctx.drawImage(img, 0, 0, targetWidth, targetHeight);
        canvas.toBlob(
          (blob) => {
            URL.revokeObjectURL(objectUrl);
            if (!blob) {
              resolve(file);
              return;
            }
            const cleanBase = file.name.replace(/\.[^.]+$/, '') || 'factura';
            const compressed = new File([blob], `${cleanBase}.jpg`, {
              type: 'image/jpeg',
            });
            resolve(compressed.size <= file.size || scale < 1 ? compressed : file);
          },
          'image/jpeg',
          0.82
        );
      } catch {
        URL.revokeObjectURL(objectUrl);
        resolve(file);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      resolve(file);
    };
    img.src = objectUrl;
  });
}

interface DocumentScannerProps {
  onScanComplete: (data: ScannedDocument) => void;
}

export function DocumentScanner({ onScanComplete }: DocumentScannerProps) {
  const router = useRouter()
  const [isDragging, setIsDragging] = useState(false)
  const [currentDoc, setCurrentDoc] = useState<ScannedDocument | null>(null)
  const [paymentStatus, setPaymentStatus] = useState<'PAID' | 'PENDING'>('PAID')
  const [dueDate, setDueDate] = useState<string>('')
  const [backendInvoiceId, setBackendInvoiceId] = useState<string | null>(null)
  const [backendStatus, setBackendStatus] = useState<string | null>(null)
  const [isConfirming, setIsConfirming] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)
  
  const [isCameraOpen, setIsCameraOpen] = useState(false)
  const videoRef = useRef<HTMLVideoElement>(null)
  const streamRef = useRef<MediaStream | null>(null)

  const startCamera = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ 
        video: { facingMode: 'environment' } 
      })
      if (videoRef.current) {
        videoRef.current.srcObject = stream
      }
      streamRef.current = stream
      setIsCameraOpen(true)
    } catch (_err) {
      toast.error("Acceso a cámara denegado", {
        description: "Verifica los permisos de tu navegador para escanear facturas.",
      })
    }
  }

  const stopCamera = () => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(track => track.stop())
      streamRef.current = null
    }
    setIsCameraOpen(false)
  }

  const capturePhoto = () => {
    if (videoRef.current) {
      const canvas = document.createElement('canvas')
      canvas.width = videoRef.current.videoWidth || 1280
      canvas.height = videoRef.current.videoHeight || 720
      const ctx = canvas.getContext('2d')
      if (ctx) {
        ctx.drawImage(videoRef.current, 0, 0, canvas.width, canvas.height)
        canvas.toBlob((blob) => {
          if (blob) {
            const file = new File([blob], "scanned-doc.jpg", { type: "image/jpeg" })
            stopCamera()
            processFile(file)
          }
        }, 'image/jpeg', 0.8)
      }
    }
  }

  const isMountedRef = useRef(true)
  const pollingTimeoutRef = useRef<NodeJS.Timeout | null>(null)
  const previewUrlRef = useRef<string | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [isQuotaExceededError, setIsQuotaExceededError] = useState(false)
  const [duplicateNotice, setDuplicateNotice] = useState<string | null>(null)
  const [billingUsage, setBillingUsage] = useState<BillingUsage | null>(null)
  const user = useAuthStore((state) => state.user)

  const refreshBillingUsage = useCallback(async () => {
    try {
      const { api } = await import("@/services/apiGateway")
      const usage = await api.getBillingUsage()
      if (isMountedRef.current) {
        setBillingUsage(usage)
      }
    } catch {
      // Resiliente ante modo offline o ausencia de sesión
    }
  }, [])

  const revokePreviewUrl = () => {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current)
      previewUrlRef.current = null
    }
  }

  const clearCurrentDoc = () => {
    if (pollingTimeoutRef.current) {
      clearTimeout(pollingTimeoutRef.current)
      pollingTimeoutRef.current = null
    }
    revokePreviewUrl()
    setUploadError(null)
    setIsQuotaExceededError(false)
    setDuplicateNotice(null)
    setBackendInvoiceId(null)
    setBackendStatus(null)
    setPaymentStatus('PAID')
    setDueDate('')
    setIsConfirming(false)
    setCurrentDoc(null)
  }

  useEffect(() => {
    isMountedRef.current = true
    void refreshBillingUsage()
    return () => {
      isMountedRef.current = false
      if (pollingTimeoutRef.current) {
        clearTimeout(pollingTimeoutRef.current)
        pollingTimeoutRef.current = null
      }
      revokePreviewUrl()
      stopCamera()
    }
  }, [refreshBillingUsage])

  const processFile = async (rawFile: File) => {
    const normalizedType = (rawFile.type || '').toLowerCase();
    const isMimeValid =
      ALLOWED_UPLOAD_MIME_TYPES.has(normalizedType) ||
      (!normalizedType && ALLOWED_UPLOAD_EXTENSIONS.test(rawFile.name));
    if (!isMimeValid || !ALLOWED_UPLOAD_EXTENSIONS.test(rawFile.name)) {
      const msg = 'Formato no soportado. Sube un PDF, JPG, PNG o WEBP.';
      setUploadError(msg);
      toast.error(msg);
      return;
    }

    if (rawFile.size > MAX_UPLOAD_BYTES && !normalizedType.startsWith('image/')) {
      const msg = 'El PDF supera el tamaño máximo de 15 MB.';
      setUploadError(msg);
      toast.error(msg);
      return;
    }

    const file = await compressImageForUpload(rawFile);
    if (file.size > MAX_UPLOAD_BYTES) {
      const msg = 'La imagen sigue superando el límite de 15 MB tras comprimirla.';
      setUploadError(msg);
      toast.error(msg);
      return;
    }

    if (pollingTimeoutRef.current) {
      clearTimeout(pollingTimeoutRef.current)
      pollingTimeoutRef.current = null
    }
    revokePreviewUrl()
    setUploadError(null)
    setIsQuotaExceededError(false)
    setDuplicateNotice(null)
    setBackendInvoiceId(null)
    setBackendStatus(null)
    setPaymentStatus('PAID')
    setDueDate('')
    setIsConfirming(false)

    const docId = Math.random().toString(36).substring(7)
    const objectUrl = URL.createObjectURL(file)
    previewUrlRef.current = objectUrl
    const newDoc: ScannedDocument = {
      id: docId,
      file,
      previewUrl: objectUrl, // Optimistic preview
      status: 'scanning'
    }
    
    setCurrentDoc(newDoc)

    try {
      if (!isMountedRef.current) return
      // 1. Scanning State
      setCurrentDoc(prev => prev ? ({ ...prev, status: 'processing' }) : null)

      // 2. Real API Call
      const { api, BillingApiError } = await import("@/services/apiGateway"); // Dynamic import to avoid SSR issues if any
      let result: Awaited<ReturnType<typeof api.uploadInvoice>>;
      try {
        result = await api.uploadInvoice(file);
      } catch (uploadErr: unknown) {
        const errStatus =
          uploadErr instanceof BillingApiError
            ? uploadErr.status
            : typeof uploadErr === 'object' && uploadErr !== null && 'status' in uploadErr
              ? Number((uploadErr as { status?: unknown }).status)
              : undefined
        const errCode =
          uploadErr instanceof BillingApiError
            ? uploadErr.code
            : typeof uploadErr === 'object' && uploadErr !== null && 'code' in uploadErr
              ? String((uploadErr as { code?: unknown }).code || '')
              : undefined

        if (errStatus === 402 || errCode === 'fair_use_exceeded') {
          const msg =
            uploadErr instanceof Error && uploadErr.message
              ? uploadErr.message
              : 'Has alcanzado el límite mensual de documentos OCR de tu plan.'
          toast.error('Cuota mensual de documentos OCR agotada', {
            description: msg,
          })
          if (isMountedRef.current) {
            setIsQuotaExceededError(true)
            setUploadError(msg)
            setCurrentDoc(prev => prev ? ({ ...prev, status: 'error' }) : null)
          }
          void refreshBillingUsage()
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('invoiceUploaded'))
      }
          return
        }
        throw uploadErr
      }

      void refreshBillingUsage()
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('invoiceUploaded'))
      }

      const parsedResult = result as unknown as {
        status: string;
        duplicate?: boolean;
        duplicate_of_id?: string;
        invoice_id?: string;
        existing_status?: string;
        total_amount?: number | string;
        date?: string;
        issue_date?: string;
        supplier?: string;
        supplier_name?: string;
      };

      const isDuplicate = Boolean(parsedResult.duplicate || parsedResult.status === 'duplicate')
      if (isDuplicate) {
        const noticeMsg = 'Documento ya procesado anteriormente — no consume cuota adicional'
        if (isMountedRef.current) {
          setDuplicateNotice(noticeMsg)
        }
        toast.info(noticeMsg)
      }

      const targetInvoiceId = parsedResult.duplicate_of_id || result.invoice_id
      if (isMountedRef.current) {
        setBackendInvoiceId(targetInvoiceId ? String(targetInvoiceId) : null)
        setBackendStatus(parsedResult.existing_status || parsedResult.status || null)
      }

      // Si la respuesta ya viene completada (Mock o síncrono)
      if (parsedResult.status === 'PROCESSED' && parsedResult.total_amount !== undefined) {
        const completedDoc: ScannedDocument = {
          ...newDoc,
          status: 'completed',
          extractedData: {
            type: 'invoice',
            total: Number(parsedResult.total_amount || 0),
            date: parsedResult.date || parsedResult.issue_date || new Date().toISOString().slice(0, 10),
            merchant: parsedResult.supplier || parsedResult.supplier_name || 'Proveedor',
            confidence: 1.0
          }
        }
        if (isMountedRef.current) {
          setBackendStatus('PROCESSED')
          setCurrentDoc(completedDoc)
          onScanComplete(completedDoc)
        }
        return
      }

      // Duplicado sin ID de referencia: finalizar limpiamente sin error
      if (isDuplicate && !targetInvoiceId) {
        revokePreviewUrl()
        if (isMountedRef.current) {
          setCurrentDoc(null)
        }
        return
      }

      // Duplicado ya procesado: consulta única inmediata sin polling ni delay
      if (isDuplicate && targetInvoiceId && parsedResult.existing_status === 'PROCESSED') {
        const statusRes = await api.getInvoiceStatus(String(targetInvoiceId))
        if (!isMountedRef.current) return
        setBackendStatus(statusRes.status)
        if (statusRes.status === 'PROCESSED') {
          const completedDoc: ScannedDocument = {
            ...newDoc,
            status: 'completed',
            extractedData: {
              type: 'invoice',
              total: Number(statusRes.total_amount || 0),
              date: statusRes.date || new Date().toISOString().slice(0, 10),
              merchant: statusRes.supplier || 'Proveedor',
              confidence: (statusRes.ocr_confidence_score || 95) / 100
            }
          }
          setCurrentDoc(completedDoc)
          onScanComplete(completedDoc)
          return
        }
        if (statusRes.status === 'ERROR') {
          setUploadError(statusRes.error || 'El motor OCR no pudo procesar esta factura.')
          setCurrentDoc(prev => prev ? ({ ...prev, status: 'error' }) : null)
          return
        }
      }

      // Si es una tarea asíncrona o duplicado aún en cola (Backend Celery)
      if (targetInvoiceId) {
        const invoiceId = String(targetInvoiceId)
        let attempts = 0
        const maxAttempts = isDuplicate ? 5 : 15 // Recuperación rápida si ya existía

        const pollStatus = async () => {
          if (!isMountedRef.current) return
          attempts++
          try {
            const statusRes = await api.getInvoiceStatus(invoiceId)
            if (!isMountedRef.current) return
            setBackendStatus(statusRes.status)

            if (statusRes.status === 'PROCESSED') {
              const completedDoc: ScannedDocument = {
                ...newDoc,
                status: 'completed',
                extractedData: {
                  type: 'invoice',
                  total: Number(statusRes.total_amount || 0),
                  date: statusRes.date || new Date().toISOString().slice(0, 10),
                  merchant: statusRes.supplier || 'Proveedor',
                  confidence: (statusRes.ocr_confidence_score || 95) / 100
                }
              }
              setCurrentDoc(completedDoc)
              onScanComplete(completedDoc)
              void refreshBillingUsage()
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('invoiceUploaded'))
      }
            } else if (statusRes.status === 'ERROR') {
              setUploadError(statusRes.error || 'El motor OCR no pudo procesar esta factura.')
              setCurrentDoc(prev => prev ? ({ ...prev, status: 'error' }) : null)
            } else if (attempts < maxAttempts) {
              pollingTimeoutRef.current = setTimeout(pollStatus, 2000)
            } else if (isDuplicate) {
              setUploadError('Este documento duplicado aún se encuentra en procesamiento OCR. Consulta el historial en unos instantes.')
              setCurrentDoc(prev => prev ? ({ ...prev, status: 'error' }) : null)
            } else {
              setUploadError('El procesamiento está tardando más de lo esperado. Comprueba el historial en unos instantes.')
              setCurrentDoc(prev => prev ? ({ ...prev, status: 'error' }) : null)
            }
          } catch (pollErr: unknown) {
            if (isMountedRef.current) {
              if (attempts < maxAttempts) {
                pollingTimeoutRef.current = setTimeout(pollStatus, 2000)
              } else {
                const msg = pollErr instanceof Error && pollErr.message
                  ? pollErr.message
                  : 'No pudimos obtener el resultado del procesamiento de la factura.'
                setUploadError(msg)
                setCurrentDoc(prev => prev ? ({ ...prev, status: 'error' }) : null)
              }
            }
          }
        }

        if (isDuplicate) {
          void pollStatus()
        } else {
          pollingTimeoutRef.current = setTimeout(pollStatus, 1500)
        }
      } else {
        if (isMountedRef.current) {
          setUploadError('Respuesta inválida del servidor al registrar la factura.')
          setCurrentDoc(prev => prev ? ({ ...prev, status: 'error' }) : null)
        }
      }

    } catch (error: unknown) {
      if (isMountedRef.current) {
        const msg = error instanceof Error && error.message
          ? error.message
          : 'No pudimos conectar con el servidor. Inténtalo de nuevo.'
        setUploadError(msg)
        setCurrentDoc(prev => prev ? ({ ...prev, status: 'error' }) : null)
      }
    }
  }

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setIsDragging(false)
    if (e.dataTransfer.files?.[0]) {
      processFile(e.dataTransfer.files[0])
    }
  }

  const flags = resolveFeatureFlags(user)
  const isBetaFounder =
    user?.subscription_status === 'BETA_FOUNDER' || billingUsage?.plan === 'BETA_FOUNDER'
  const isOnTrial =
    !isBetaFounder &&
    (user?.subscription_status === 'ON_TRIAL' || billingUsage?.plan === 'PRO_TRIAL')
  const trialDayNumber = computeTrialDayNumber(user?.trial_ends_at)
  const usageLimit =
    billingUsage?.limit ??
    (isBetaFounder ? (user?.beta_monthly_invoice_limit ?? 150) : isOnTrial ? 30 : null)
  const usageUsed = billingUsage?.used ?? user?.restaurant?.current_invoice_count ?? 0
  const usagePct =
    usageLimit && usageLimit > 0
      ? Math.round((usageUsed / usageLimit) * 100)
      : 0
  const showQuotaWarning = Boolean(
    billingUsage &&
    usageLimit &&
    usageLimit > 0 &&
    (billingUsage.is_warning || usageUsed >= usageLimit * 0.8)
  )
  const isQuotaExhausted = Boolean(
    billingUsage?.is_exhausted || (usageLimit !== null && usageLimit > 0 && usageUsed >= usageLimit)
  )

  const isInvoiceImmutable = backendStatus === 'PROCESSED'

  const handleConfirm = async () => {
    if (isConfirming) return
    const shouldAttemptUpdate =
      Boolean(backendInvoiceId) &&
      backendStatus !== 'PROCESSED' &&
      (paymentStatus === 'PENDING' || Boolean(dueDate))

    if (shouldAttemptUpdate && backendInvoiceId) {
      setIsConfirming(true)
      try {
        const { api, BillingApiError } = await import("@/services/apiGateway")
        try {
          await api.updateInvoice(backendInvoiceId, {
            due_date: paymentStatus === 'PENDING' && dueDate ? dueDate : null,
          })
        } catch (err: unknown) {
          if (
            err instanceof BillingApiError &&
            (err.status === 403 || err.code === 'anti_hermes_immutable')
          ) {
            toast.info('Factura consolidada bajo Ley Anti-HERMES; no admite cambios post-OCR.')
          } else {
            toast.warning('No se pudo actualizar el vencimiento, pero la factura quedó registrada.')
          }
        }
      } finally {
        if (isMountedRef.current) {
          setIsConfirming(false)
        }
      }
    }

    router.push('/history')
  }

  return (
    <div className="w-full max-w-md mx-auto space-y-4">
      {isOnTrial && (
        <div className="rounded-xl border border-[#7C3AED]/40 bg-[#09090B]/95 backdrop-blur-md p-3 flex items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-2 text-zinc-200 min-w-0">
            <ShieldCheck className="w-4 h-4 text-[#7C3AED] shrink-0" />
            <span className="font-semibold truncate">
              Despliegue y Auditoría Inicial — Día {trialDayNumber} de 7 ({usageUsed} / {usageLimit ?? 30} docs de calibración)
            </span>
          </div>
          {flags.billingCheckout && (
            <Link
              href="/pricing?cycle=annual&upgrade=1"
              className="shrink-0 text-[11px] font-bold text-[#00FF66] hover:underline"
            >
              Activar
            </Link>
          )}
        </div>
      )}

      {showQuotaWarning && usageLimit && (
        <div
          className={cn(
            "rounded-xl border p-3.5 bg-[#09090B]/95 backdrop-blur-md flex items-start gap-3 text-xs",
            isQuotaExhausted
              ? "border-[#EF4444]/50 text-red-200 shadow-[0_0_20px_rgba(239,68,68,0.12)]"
              : "border-[#7C3AED]/40 text-zinc-200 shadow-[0_0_20px_rgba(124,58,237,0.12)]"
          )}
        >
          <AlertTriangle
            className={cn(
              "w-4 h-4 shrink-0 mt-0.5",
              isQuotaExhausted ? "text-[#EF4444]" : "text-[#7C3AED]"
            )}
          />
          <div className="flex-1 space-y-1">
            <p className="font-semibold text-white">
              Has consumido {usageUsed} / {usageLimit} documentos OCR este mes ({usagePct}%). Fair Use activo.
            </p>
            <p className="text-[11px] text-zinc-400">
              {isQuotaExhausted
                ? isBetaFounder
                  ? "Has alcanzado el cupo mensual de tu Programa Beta Fundadores. Contacta con soporte si necesitas ampliarlo."
                  : "Has alcanzado el límite de documentos de tu plan actual."
                : isBetaFounder
                  ? `Te acercas al cupo mensual de seguridad (${usageLimit} docs/mes) de tu Beta Fundadores.`
                  : isOnTrial
                    ? `Te acercas al límite de ${usageLimit ?? 30} docs de calibración inicial.`
                    : "Te acercas al límite mensual incluido en tu plan CFO PRO."}
            </p>
          </div>
          {isQuotaExhausted && flags.billingCheckout && (
            <Link
              href="/pricing"
              className="shrink-0 inline-flex items-center gap-1 rounded-lg bg-[#EF4444]/20 border border-[#EF4444]/40 px-2.5 py-1 text-[11px] font-bold text-red-200 hover:bg-[#EF4444]/30 transition-colors"
            >
              Ver Planes <ArrowUpRight className="w-3 h-3" />
            </Link>
          )}
        </div>
      )}

      {duplicateNotice && (
        <div className="rounded-xl border border-[#7C3AED]/40 bg-[#09090B]/95 p-3 flex items-center gap-2.5 text-xs text-purple-200">
          <Info className="w-4 h-4 text-[#7C3AED] shrink-0" />
          <span>{duplicateNotice}</span>
        </div>
      )}

      {isCameraOpen ? (
        <Card className="overflow-hidden bg-[#0a0a0a] border-white/5 relative aspect-[3/4] w-full flex flex-col">
          <video 
            ref={videoRef}
            autoPlay 
            playsInline
            className="flex-1 object-cover w-full h-full bg-black relative z-0"
          />
          <div className="absolute bottom-0 left-0 right-0 p-6 bg-gradient-to-t from-black via-black/80 to-transparent flex justify-center items-center gap-6 z-10 pointer-events-auto">
            <Button 
              type="button"
              variant="outline" 
              size="icon"
              className="rounded-full w-12 h-12 bg-white/10 border-white/20 hover:bg-white/20 text-white"
              onClick={(e) => { e.preventDefault(); e.stopPropagation(); stopCamera(); }}
            >
              <X className="w-6 h-6" />
            </Button>
            <Button 
              type="button"
              size="icon"
              className="rounded-full w-16 h-16 bg-white hover:bg-gray-200 shadow-[0_0_15px_rgba(255,255,255,0.5)] flex items-center justify-center p-0"
              onClick={(e) => { e.preventDefault(); e.stopPropagation(); capturePhoto(); }}
            >
              <div className="w-14 h-14 rounded-full border-[3px] border-black" />
            </Button>
          </div>
        </Card>
      ) : !currentDoc ? (
        <Card
          className={cn(
            "relative p-8 border-2 border-dashed transition-all duration-300 flex flex-col items-center justify-center gap-4 cursor-pointer overflow-hidden group",
            isDragging ? "border-primary bg-primary/10" : "border-white/5 hover:border-white/20 bg-white/5"
          )}
          onDragOver={(e) => { e.preventDefault(); setIsDragging(true) }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
          onClick={() => fileInputRef.current?.click()}
        >
          <div className="absolute inset-0 bg-gradient-to-br from-primary/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity" />
          
          <div className="p-4 rounded-full bg-background/50 backdrop-blur-sm shadow-xl group-hover:scale-110 transition-transform duration-300 relative z-10">
            <Upload className="w-8 h-8 text-muted-foreground group-hover:text-primary transition-colors" />
          </div>
          
          <div className="text-center relative z-10">
            <h3 className="font-semibold text-lg">Sube tus facturas</h3>
            <p className="text-sm text-muted-foreground mt-1">Arrastra o haz clic para escanear</p>
          </div>

          <div className="flex gap-2 relative z-10 mt-2">
            <Button 
              variant="outline" 
              size="sm" 
              className="gap-2 bg-background/50 border-white/5 hover:bg-background/80"
              onClick={(e) => {
                e.stopPropagation();
                fileInputRef.current?.click();
              }}
            >
               <FileText className="w-4 h-4" /> Archivo
            </Button>
            <Button 
              variant="outline" 
              size="sm" 
              className="gap-2 bg-background/50 border-white/5 hover:bg-background/80"
              onClick={(e) => {
                e.stopPropagation();
                startCamera();
              }}
            >
               <Camera className="w-4 h-4" /> Cámara
            </Button>
          </div>

          <input 
            type="file" 
            ref={fileInputRef}
            className="hidden" 
            accept="image/*,application/pdf"
            onChange={(e) => e.target.files?.[0] && processFile(e.target.files[0])}
          />
        </Card>
      ) : (
        <Card className="overflow-hidden bg-[#0a0a0a] border-white/5 relative">
          {/* Scanning Overlay HUD */}
          {currentDoc.status !== 'completed' && (
            <div className="absolute inset-0 z-20 bg-black/60 backdrop-blur-[2px] flex flex-col items-center justify-center gap-4">
               <div className="relative">
                 <div className="absolute inset-0 bg-primary/20 blur-xl rounded-full animate-pulse"></div>
                 <ScanLine className="w-16 h-16 text-primary animate-bounce relative z-10" />
               </div>
               <div className="text-center space-y-1">
                 <p className="text-lg font-bold bg-gradient-to-r from-primary to-purple-500 bg-clip-text text-transparent animate-pulse">
                   {currentDoc.status === 'scanning' ? 'Analizando imagen...' : 'Extrayendo datos...'}
                 </p>
                 <p className="text-xs text-muted-foreground font-mono">IA Neural Engine v2.0</p>
               </div>
            </div>
          )}

          {/* Error State */}
          {currentDoc.status === 'error' && (
            <div className="absolute inset-0 z-20 bg-[#09090B]/90 backdrop-blur-sm flex flex-col items-center justify-center p-6 text-center">
               <div className="mb-4 text-[#EF4444] animate-bounce">
                  <AlertTriangle className="w-12 h-12" />
               </div>
               <h3 className="text-xl font-bold text-white mb-2">
                 {isQuotaExceededError ? 'Cuota mensual agotada' : 'Error en la subida'}
               </h3>
               <p className="text-sm text-gray-300 mb-6 max-w-xs">
                 {uploadError || 'No pudimos conectar con el servidor. Inténtalo de nuevo.'}
               </p>
               <div className="flex flex-col sm:flex-row gap-2.5 w-full max-w-xs justify-center">
                 {isQuotaExceededError && flags.billingCheckout && (
                   <Link href="/pricing" className="w-full sm:w-auto">
                     <Button className="w-full bg-[#7C3AED] hover:bg-[#6D28D9] text-white font-bold gap-1.5">
                       Ver Planes <ArrowUpRight className="w-4 h-4" />
                     </Button>
                   </Link>
                 )}
                 <Button 
                   variant="secondary" 
                   onClick={clearCurrentDoc}
                 >
                   {isQuotaExceededError ? 'Cerrar' : 'Intentar de nuevo'}
                 </Button>
               </div>
            </div>
          )}

          {/* Success State */}
          {currentDoc.status === 'completed' && (
             <div className="absolute top-4 right-4 z-20">
                <div className="bg-emerald-500/20 text-emerald-400 p-2 rounded-full ring-2 ring-emerald-500/20 animate-in zoom-in duration-300">
                    <Check className="w-6 h-6" />
                </div>
             </div>
          )}

          <div className="relative aspect-[3/4] w-full bg-white/5">
             <Image src={currentDoc.previewUrl} alt="Preview" fill unoptimized className="object-cover opacity-50" />
             
             {currentDoc.status === 'completed' && currentDoc.extractedData && (
                <div className="absolute bottom-0 left-0 right-0 p-6 bg-gradient-to-t from-black via-black/90 to-transparent pt-20 animate-in slide-in-from-bottom duration-500">
                   <div className="space-y-4">
                      <div>
                        <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">Total Detectado</p>
                        <p className="text-4xl font-bold text-white font-mono">{currentDoc.extractedData.total.toFixed(2)} €</p>
                      </div>
                      
                      <div className="grid grid-cols-2 gap-4 mb-4">
                        <div>
                            <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">Proveedor</p>
                            <p className="font-medium text-white truncate">{currentDoc.extractedData.merchant}</p>
                        </div>
                        <div>
                            <p className="text-xs text-muted-foreground uppercase tracking-wider mb-1">Fecha</p>
                            <p className="font-medium text-white">{currentDoc.extractedData.date}</p>
                        </div>
                      </div>

                      {/* Payment Toggle */}
                      <div className="bg-black/40 p-1 rounded-lg flex border border-white/5 mb-2">
                        <button
                          type="button"
                          disabled={isInvoiceImmutable}
                          onClick={() => setPaymentStatus('PAID')}
                          className={cn(
                            "flex-1 py-1.5 text-xs font-medium rounded-md transition-all",
                            paymentStatus === 'PAID' ? "bg-emerald-500/20 text-emerald-400 border border-emerald-500/20 shadow-sm" : "text-muted-foreground hover:text-white",
                            isInvoiceImmutable && "opacity-60 cursor-not-allowed"
                          )}
                        >
                          Pagada (Gasto)
                        </button>
                        <button
                          type="button"
                          disabled={isInvoiceImmutable}
                          onClick={() => setPaymentStatus('PENDING')}
                          className={cn(
                            "flex-1 py-1.5 text-xs font-medium rounded-md transition-all",
                            paymentStatus === 'PENDING' ? "bg-amber-500/20 text-amber-400 border border-amber-500/20 shadow-sm" : "text-muted-foreground hover:text-white",
                            isInvoiceImmutable && "opacity-60 cursor-not-allowed"
                          )}
                        >
                          Por Pagar
                        </button>
                      </div>

                      {isInvoiceImmutable && (
                        <p className="text-[11px] text-zinc-400 flex items-center gap-1.5">
                          <ShieldCheck className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                          Factura consolidada tras OCR (inmutable por Ley Anti-HERMES).
                        </p>
                      )}

                      {paymentStatus === 'PENDING' && (
                        <div className="mb-4 animate-in fade-in slide-in-from-top-2 duration-300">
                          <label className="text-xs text-amber-400/80 uppercase tracking-wider mb-1.5 flex items-center gap-1">
                            <Calendar className="w-3 h-3" /> Vencimiento Estimado
                          </label>
                          <input 
                            type="date" 
                            disabled={isInvoiceImmutable}
                            value={dueDate}
                            onChange={(e) => setDueDate(e.target.value)}
                            className="w-full bg-[#0a0a0a] border border-amber-500/30 rounded-lg px-3 py-2 text-sm text-white focus:outline-none focus:border-amber-400 transition-colors disabled:opacity-60 disabled:cursor-not-allowed"
                          />
                        </div>
                      )}

                       <div className="flex gap-3 pt-2">
                        <Button 
                            type="button"
                            variant="outline" 
                            className="flex-1 border-white/5 hover:bg-white/10"
                            onClick={clearCurrentDoc}
                            disabled={isConfirming}
                        >
                            <X className="w-4 h-4 mr-2" /> Cancelar
                        </Button>
                        <Button
                          type="button"
                          className="flex-1 bg-primary text-black hover:bg-primary/90"
                          onClick={() => void handleConfirm()}
                          disabled={isConfirming}
                        >
                          {isConfirming ? (
                            <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                          ) : (
                            <Check className="w-4 h-4 mr-2" />
                          )}
                          Confirmar
                        </Button>
                      </div>
                   </div>
                </div>
             )}
          </div>
        </Card>
      )}
    </div>
  )
}
