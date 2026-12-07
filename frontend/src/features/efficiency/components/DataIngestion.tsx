'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Card } from '@/components/ui/card';
import {
  CheckCircle2,
  Clock,
  Download,
  FileSpreadsheet,
  Loader2,
  Save,
  Target,
  UploadCloud,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { useEfficiencyStore } from '@/stores/efficiencyStore';

interface DataIngestionProps {
  onDataProcessed?: () => void;
}

export function DataIngestion({ onDataProcessed }: DataIngestionProps) {
  const config = useEfficiencyStore((state) => state.config);
  const updateConfig = useEfficiencyStore((state) => state.updateConfig);
  const importFile = useEfficiencyStore((state) => state.importFile);
  const isMutating = useEfficiencyStore((state) => state.isMutating);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);
  const [isSuccess, setIsSuccess] = useState(false);
  const [replaceExisting, setReplaceExisting] = useState(false);

  const [apertura, setApertura] = useState('09:00');
  const [cierre, setCierre] = useState('23:00');
  const [targetSalesPerHour, setTargetSalesPerHour] = useState('150');

  useEffect(() => {
    if (!config) return;
    setApertura(config.opening_time);
    setCierre(config.closing_time);
    setTargetSalesPerHour(String(config.target_sales_per_staff_hour));
  }, [config]);

  const handleSaveConfig = async () => {
    const targetNum = Number(targetSalesPerHour);
    if (!Number.isFinite(targetNum) || targetNum < 1) {
      toast.error('El objetivo venta/hora debe ser al menos 1 €.');
      return;
    }
    if (apertura === cierre) {
      toast.error('La hora de apertura y cierre no pueden coincidir.');
      return;
    }
    try {
      await updateConfig({
        opening_time: apertura,
        closing_time: cierre,
        target_sales_per_staff_hour: targetNum,
      });
      toast.success('Parámetros operativos guardados');
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudieron guardar los parámetros.');
    }
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files?.[0]) {
      void processFile(e.dataTransfer.files[0]);
    }
  };

  const processFile = async (file: File) => {
    if (!file.name.match(/\.(csv|xlsx)$/i)) {
      toast.error('Formato no soportado. Sube un archivo .CSV o .XLSX.');
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      toast.error('El archivo supera el límite máximo permitido de 2 MB.');
      return;
    }

    setIsProcessing(true);
    try {
      const importedCount = await importFile(file, replaceExisting);
      setIsSuccess(true);
      toast.success(`Cuadrante importado: ${importedCount} turnos guardados`);
      onDataProcessed?.();
      setTimeout(() => setIsSuccess(false), 3000);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'No se pudo procesar el archivo.');
    } finally {
      setIsProcessing(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  return (
    <Card className="p-4 md:p-6 overflow-hidden relative group">
      <div className="absolute inset-0 bg-gradient-to-br from-indigo-500/5 to-purple-500/5 opacity-50 pointer-events-none" />

      <div className="relative">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-4">
          <div className="flex items-center gap-2 md:gap-3">
            <div className="p-2 bg-indigo-500/20 rounded-lg text-indigo-400 shrink-0">
              <FileSpreadsheet className="w-4 h-4 md:w-5 md:h-5" />
            </div>
            <div>
              <h3 className="text-base md:text-lg font-bold text-white">Ingesta de Horarios</h3>
              <p className="text-xs md:text-sm text-zinc-400 mt-0.5">
                Configura tu franja operativa y sube tu plantilla para optimización inteligente
              </p>
            </div>
          </div>

          <Button
            type="button"
            size="sm"
            onClick={() => void handleSaveConfig()}
            disabled={isMutating}
            className="bg-indigo-600 hover:bg-indigo-500 text-white gap-1.5 self-start sm:self-auto"
          >
            <Save className="w-3.5 h-3.5" />
            Guardar Parámetros
          </Button>
        </div>

        {/* Parámetros de Apertura y Objetivo del Local */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 md:gap-4 mb-4 md:mb-6 p-3 md:p-4 bg-black/20 rounded-xl border border-white/5">
          <div className="space-y-1.5">
            <label className="text-[10px] md:text-xs font-semibold text-zinc-400 uppercase tracking-wider flex items-center gap-1.5">
              <Clock className="w-3.5 h-3.5 text-indigo-400" />
              Hora de Apertura
            </label>
            <Input
              type="time"
              value={apertura}
              onChange={(e) => setApertura(e.target.value)}
              className="bg-zinc-900 border-white/5 text-white focus:ring-indigo-500 rounded-lg h-9 md:h-10 text-sm"
            />
          </div>
          <div className="space-y-1.5">
            <label className="text-[10px] md:text-xs font-semibold text-zinc-400 uppercase tracking-wider flex items-center gap-1.5">
              <Clock className="w-3.5 h-3.5 text-indigo-400" />
              Hora de Cierre
            </label>
            <Input
              type="time"
              value={cierre}
              onChange={(e) => setCierre(e.target.value)}
              className="bg-zinc-900 border-white/5 text-white focus:ring-indigo-500 rounded-lg h-9 md:h-10 text-sm"
            />
          </div>
          <div className="space-y-1.5">
            <label className="text-[10px] md:text-xs font-semibold text-zinc-400 uppercase tracking-wider flex items-center gap-1.5">
              <Target className="w-3.5 h-3.5 text-indigo-400" />
              Objetivo Venta/Hora (€)
            </label>
            <Input
              type="number"
              min={1}
              step="1"
              value={targetSalesPerHour}
              onChange={(e) => setTargetSalesPerHour(e.target.value)}
              className="bg-zinc-900 border-white/5 text-white focus:ring-indigo-500 rounded-lg h-9 md:h-10 text-sm"
            />
          </div>
        </div>

        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) void processFile(file);
          }}
        />

        <div
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          className={cn(
            'relative transition-all duration-300 flex flex-col items-center justify-center gap-4 cursor-pointer rounded-xl',
            'p-8 min-h-[160px] border-2 border-dashed border-white/5 hover:border-indigo-500/50 hover:bg-white/5',
            'max-sm:border-solid max-sm:border max-sm:border-indigo-500/30 max-sm:bg-indigo-500/10 max-sm:p-4 max-sm:min-h-14 max-sm:flex-row max-sm:gap-2',
            isDragging ? 'border-indigo-500 bg-indigo-500/10 scale-[1.01]' : '',
            isSuccess && 'border-green-500/50 bg-green-500/10 max-sm:bg-green-500/20 max-sm:border-green-500/50'
          )}
          onClick={() => {
            if (!isProcessing) fileInputRef.current?.click();
          }}
        >
          {isProcessing ? (
            <div className="flex max-sm:flex-row flex-col items-center gap-3 text-indigo-400">
              <Loader2 className="w-6 h-6 sm:w-10 sm:h-10 animate-spin" />
              <p className="font-medium animate-pulse text-sm sm:text-base">
                Validando e importando turnos...
              </p>
            </div>
          ) : isSuccess ? (
            <div className="flex max-sm:flex-row flex-col items-center gap-3 text-green-400">
              <CheckCircle2 className="w-6 h-6 sm:w-10 sm:h-10" />
              <p className="font-medium text-sm sm:text-base">¡Cuadrante Importado!</p>
            </div>
          ) : (
            <>
              <div className="hidden sm:flex w-12 h-12 rounded-full bg-black/50 border border-white/5 items-center justify-center text-zinc-400 group-hover:text-indigo-400 group-hover:scale-110 transition-all">
                <UploadCloud size={24} />
              </div>
              <div className="sm:hidden text-indigo-400">
                <UploadCloud size={20} />
              </div>

              <div className="text-center sm:text-left">
                <p className="hidden sm:block font-medium text-zinc-300">
                  Arrastra tu archivo aquí o <span className="text-indigo-400">haz clic para explorar</span>
                </p>
                <p className="sm:hidden font-bold text-indigo-400 text-sm">Seleccionar Archivo</p>
                <p className="hidden sm:block text-xs text-zinc-500 mt-1">
                  Soporta .CSV, .XLSX (Máximo 2MB, hasta 200 turnos)
                </p>
              </div>
            </>
          )}
        </div>

        <div className="mt-4 md:mt-5 flex flex-col sm:flex-row items-center justify-between gap-3">
          <label className="inline-flex items-center gap-2 text-xs text-zinc-400 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={replaceExisting}
              onChange={(e) => setReplaceExisting(e.target.checked)}
              className="rounded border-white/20 bg-zinc-900 text-indigo-600 focus:ring-indigo-500"
            />
            Reemplazar turnos existentes al importar
          </label>

          <a
            href="/plantilla_horarios.csv"
            download
            className="inline-flex items-center justify-center rounded-lg border border-neutral-700 bg-transparent hover:bg-neutral-800 text-neutral-300 h-9 md:h-10 px-4 text-xs md:text-sm font-medium gap-2 transition-colors"
          >
            <Download className="w-4 h-4" />
            Descargar Plantilla CSV
          </a>
        </div>
      </div>
    </Card>
  );
}
