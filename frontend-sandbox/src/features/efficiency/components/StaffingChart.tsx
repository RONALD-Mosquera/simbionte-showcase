'use client';

import { Bar, BarChart, CartesianGrid, XAxis, YAxis, Tooltip, Legend, ResponsiveContainer } from "recharts"
import { Card } from "@/components/ui/card"
import { STAFF_METRICS } from "../data"

export function StaffingChart() {
  return (
    <Card className="p-6">
      <div className="mb-6">
        <h3 className="text-lg font-semibold">Eficiencia de Personal (Smart Staffing)</h3>
        <p className="text-sm text-muted-foreground">Comparativa: Personal Programado vs Óptimo según Demanda</p>
      </div>
      
      <div className="h-[300px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={STAFF_METRICS} margin={{ top: 5, right: 30, left: 0, bottom: 5 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.1)" />
            <XAxis dataKey="hour" stroke="#888888" fontSize={12} tickLine={false} axisLine={false} />
            <YAxis stroke="#888888" fontSize={12} tickLine={false} axisLine={false} label={{ value: 'Staff', angle: -90, position: 'insideLeft' }} />
            <Tooltip 
              contentStyle={{ backgroundColor: '#1c1c1c', border: '1px solid rgba(255,255,255,0.1)', borderRadius: '8px' }}
              itemStyle={{ color: '#fff' }}
              cursor={{ fill: 'rgba(255,255,255,0.05)' }}
            />
            <Legend />
            <Bar dataKey="staffScheduled" name="Programado" fill="#8884d8" radius={[4, 4, 0, 0]} />
            <Bar dataKey="staffOptimized" name="Óptimo (IA)" fill="#82ca9d" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="mt-4 grid grid-cols-3 gap-4 text-center">
         <div className="p-3 bg-red-500/10 rounded-lg border border-red-500/20">
            <span className="block text-2xl font-bold text-red-500">16:00</span>
            <span className="text-xs text-muted-foreground">Sobre-dimensionado</span>
         </div>
         <div className="p-3 bg-yellow-500/10 rounded-lg border border-yellow-500/20">
            <span className="block text-2xl font-bold text-yellow-500">14:00</span>
            <span className="text-xs text-muted-foreground">Infra-dimensionado</span>
         </div>
         <div className="p-3 bg-emerald-500/10 rounded-lg border border-emerald-500/20">
            <span className="block text-2xl font-bold text-emerald-500">85%</span>
            <span className="text-xs text-muted-foreground">Eficiencia Global</span>
         </div>
      </div>
    </Card>
  )
}
