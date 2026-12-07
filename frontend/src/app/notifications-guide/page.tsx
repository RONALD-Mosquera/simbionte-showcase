'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { ChevronLeft, Share, PlusSquare, Settings, BellRing, Apple, Smartphone } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';

export default function NotificationsGuide() {
  const [activeTab, setActiveTab] = useState<'ios' | 'android'>('ios');

  return (
    <div className="min-h-screen bg-black text-zinc-100 flex flex-col font-sans selection:bg-indigo-500/30">
      
      {/* Header */}
      <header className="sticky top-0 z-40 bg-black/80 backdrop-blur-xl border-b border-white/5 py-4 px-4 flex items-center gap-4">
        <Link href="/">
          <div className="p-2 bg-zinc-900 rounded-full hover:bg-zinc-800 transition-colors">
            <ChevronLeft size={20} className="text-zinc-400" />
          </div>
        </Link>
        <h1 className="font-bold text-lg tracking-tight">Activar Alertas CFO</h1>
      </header>

      {/* Main Content */}
      <main className="flex-1 overflow-y-auto px-4 py-8 mb-20 max-w-lg mx-auto w-full">
        
        <div className="text-center mb-8">
          <div className="w-20 h-20 mx-auto bg-gradient-to-tr from-indigo-500/20 to-purple-500/20 rounded-3xl flex items-center justify-center mb-6 shadow-[0_0_30px_rgba(99,102,241,0.15)] border border-indigo-500/20">
            <BellRing className="w-10 h-10 text-indigo-400" />
          </div>
          <h2 className="text-3xl font-extrabold mb-3 tracking-tight">Recupera el Control</h2>
          <p className="text-zinc-400 text-sm leading-relaxed px-4">
            Para garantizar tu privacidad y seguridad, Safari y Chrome requieren que instales la aplicación antes de habilitar las notificaciones nativas de grado financiero.
          </p>
        </div>

        {/* OS Selector */}
        <div className="flex bg-zinc-900/50 p-1.5 rounded-2xl mb-8 border border-white/5 relative">
           <button 
             onClick={() => setActiveTab('ios')}
             className={`flex-1 py-3 px-4 rounded-xl flex items-center gap-2 justify-center font-semibold text-sm transition-all z-10 ${activeTab === 'ios' ? 'text-white' : 'text-zinc-500 hover:text-zinc-300'}`}
           >
             <Apple size={18} /> iOS / iPhone
           </button>
           <button 
             onClick={() => setActiveTab('android')}
             className={`flex-1 py-3 px-4 rounded-xl flex items-center gap-2 justify-center font-semibold text-sm transition-all z-10 ${activeTab === 'android' ? 'text-white' : 'text-zinc-500 hover:text-zinc-300'}`}
           >
             <Smartphone size={18} /> Android
           </button>
           
           {/* Animated bg */}
           <div className={`absolute top-1.5 bottom-1.5 w-[calc(50%-6px)] bg-zinc-800 shadow-lg rounded-xl transition-all duration-300 ease-spring ${activeTab === 'ios' ? 'left-1.5' : 'left-[calc(50%+3px)]'}`}></div>
        </div>

        {/* Steps Content */}
        <div className="space-y-6">
          {activeTab === 'ios' ? (
             <>
               <StepCard 
                 number={1} 
                 title="Abre el menú Compartir" 
                 desc="Toca el ícono de compartir en la barra de navegación de Safari (en la parte inferior de tu pantalla)."
                 icon={<Share className="w-6 h-6 text-blue-400" />}
               />
               <StepCard 
                 number={2} 
                 title="Añadir a Pantalla de Inicio" 
                 desc="Desliza hacia abajo en el menú y selecciona 'Añadir a Pantalla de Inicio'. Confirma arriba a la derecha."
                 icon={<PlusSquare className="w-6 h-6 text-zinc-300" />}
               />
               <StepCard 
                 number={3} 
                 title="Abre Simbionte y Activa Notificaciones" 
                 desc="Sal de Safari, abre la nueva app Simbionte en tu inicio, y la app te pedirá permiso para enviarte notificaciones."
                 icon={<Settings className="w-6 h-6 text-indigo-400" />}
                 highlight={true}
               />
             </>
          ) : (
             <>
               <StepCard 
                 number={1} 
                 title="Abre el menú de Chrome" 
                 desc="Toca los tres puntos (⋮) en la esquina superior derecha del navegador."
                 icon={<div className="font-bold text-xl text-zinc-300 tracking-[0.2em] -mt-2">...</div>}
               />
               <StepCard 
                 number={2} 
                 title="Instalar Aplicación" 
                 desc="Selecciona 'Instalar Aplicación' o 'Añadir a Pantalla de Inicio' y confirma."
                 icon={<PlusSquare className="w-6 h-6 text-zinc-300" />}
               />
               <StepCard 
                 number={3} 
                 title="Permitir Notificaciones" 
                 desc="Abre Simbionte desde tu pantalla de inicio y acepta el permiso para recibir Alertas Financieras."
                 icon={<BellRing className="w-6 h-6 text-indigo-400" />}
                 highlight={true}
               />
             </>
          )}
        </div>

        <div className="mt-12 text-center">
            <Link href="/">
              <Button className="w-full h-14 bg-white hover:bg-zinc-200 text-black font-bold tracking-wide rounded-2xl shadow-[0_0_20px_rgba(255,255,255,0.15)] flex items-center justify-center gap-2">
                 Entendido, volver al Dashboard
              </Button>
            </Link>
        </div>

      </main>
    </div>
  );
}

interface StepCardProps {
  number: number | string;
  title: string;
  desc: string;
  icon?: React.ReactNode;
  highlight?: boolean;
}

function StepCard({ number, title, desc, icon, highlight = false }: StepCardProps) {
  return (
    <Card className={`p-5 rounded-2xl border ${highlight ? 'bg-indigo-950/20 border-indigo-500/30' : 'bg-zinc-900 border-white/5'} flex gap-4 animate-in slide-in-from-bottom-4 duration-500 pt-5`}>
       <div className="shrink-0 pt-1">
          <div className={`w-8 h-8 rounded-full flex items-center justify-center font-bold text-sm ${highlight ? 'bg-indigo-600 text-white shadow-[0_0_15px_rgba(79,70,229,0.5)]' : 'bg-zinc-800 text-zinc-400'}`}>
            {number}
          </div>
       </div>
       <div className="flex-1">
          <h3 className={`font-bold mb-1 ${highlight ? 'text-indigo-300' : 'text-white'}`}>{title}</h3>
          <p className="text-sm text-zinc-400 leading-relaxed mb-4">{desc}</p>
          
          {/* Synthetic UI Element */}
          <div className="bg-black/50 border border-white/5 rounded-xl p-3 flex items-center justify-center gap-3 w-fit pr-6 ring-1 ring-inset ring-white/5">
             {icon}
             <span className="text-sm font-medium text-zinc-300">{title}</span>
          </div>
       </div>
    </Card>
  )
}
