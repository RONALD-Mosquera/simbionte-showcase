import { Line, LineChart, CartesianGrid, XAxis, YAxis, Tooltip, ReferenceArea, ResponsiveContainer } from "recharts"
import { Card } from "@/components/ui/card"

interface CashFlowDataPoint {
  date: string
  balance: number
  [key: string]: unknown
}

interface CashFlowChartProps {
  data?: CashFlowDataPoint[] | unknown[]
  currentBalance?: number
}

export function CashFlowChart({ data, currentBalance }: CashFlowChartProps) {
  const chartData = data && data.length > 0 ? data : []
  const displayBalance =
    currentBalance === undefined || currentBalance === null || chartData.length === 0
      ? "---"
      : `${currentBalance.toLocaleString("es-ES")}€`

  return (
    <Card className="p-4 md:p-6">
      <div className="mb-4 md:mb-6 flex flex-wrap justify-between items-center gap-3">
        <div>
          <h3 className="text-base md:text-lg font-semibold">Proyección de Tesorería</h3>
          <p className="text-xs md:text-sm text-muted-foreground">Histórico a 30 días</p>
        </div>
        <div className="text-right">
          <span className="block text-xl md:text-2xl font-mono font-bold text-emerald-400">
            {displayBalance}
          </span>
          <span className="text-[10px] md:text-xs text-muted-foreground">Saldo Actual</span>
        </div>
      </div>

      <div className="h-[200px] md:h-[300px] w-full min-w-0">
        {chartData.length > 0 ? (
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={chartData} margin={{ top: 5, right: 10, left: 0, bottom: 5 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" vertical={false} />
              <XAxis
                dataKey="date"
                stroke="#888888"
                fontSize={10}
                tickLine={false}
                axisLine={false}
                tickFormatter={(value, index) => (index % 3 === 0 ? value : "")}
              />
              <YAxis
                stroke="#888888"
                fontSize={10}
                tickLine={false}
                axisLine={false}
                tickFormatter={(value) => `${value}€`}
              />
              <Tooltip
                contentStyle={{ backgroundColor: "#1c1c1c", border: "1px solid rgba(255,255,255,0.1)", borderRadius: "8px" }}
                itemStyle={{ color: "#fff" }}
              />

              <ReferenceArea y1={0} y2={-5000} fill="rgba(239, 68, 68, 0.1)" strokeOpacity={0} />

              <Line
                type="monotone"
                dataKey="balance"
                stroke="#7c3aed"
                strokeWidth={3}
                dot={false}
                animationDuration={1500}
              />
            </LineChart>
          </ResponsiveContainer>
        ) : (
          <div className="flex h-full items-center justify-center text-muted-foreground bg-muted/5 rounded-lg border border-dashed border-muted/20 px-4 text-center">
            <p className="text-sm">Conecta tu banco para ver la proyección</p>
          </div>
        )}
      </div>

      {chartData.length > 0 && (
        <div className="mt-4 p-2 md:p-3 bg-indigo-500/10 border border-indigo-500/20 rounded-lg flex items-center gap-2 md:gap-3">
          <span className="text-indigo-400 font-bold text-lg md:text-xl">ℹ️</span>
          <p className="text-xs md:text-sm text-indigo-200">
            Datos basados en tus movimientos bancarios reales.
          </p>
        </div>
      )}
    </Card>
  )
}
