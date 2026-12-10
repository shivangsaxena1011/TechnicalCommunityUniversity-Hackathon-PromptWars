import { Area, AreaChart, CartesianGrid, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

interface Props {
  trajectory: Array<{
    day: number;
    date: string;
    predicted_stock: number;
    p10_stock: number;
    p90_stock: number;
    daily_demand: number;
  }>;
}

export function TrajectoryChart({ trajectory }: Props) {
  return (
    <div
      role="img"
      aria-label="Inventory depletion trajectory chart with P10 and P90 uncertainty bands"
      className="h-64 w-full"
    >
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={trajectory} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#cbd5e1" opacity={0.4} />
          <XAxis dataKey="date" tick={{ fontSize: 11 }} tickFormatter={(v) => String(v).slice(5)} />
          <YAxis tick={{ fontSize: 11 }} />
          <Tooltip
            contentStyle={{ fontSize: "12px", borderRadius: "8px", border: "1px solid #e2e8f0" }}
          />
          <Area type="monotone" dataKey="p90_stock" stroke="none" fill="#3b82f6" fillOpacity={0.14} name="P90 Upper" />
          <Area type="monotone" dataKey="p10_stock" stroke="#93c5fd" strokeDasharray="3 3" fill="none" name="P10 Lower" />
          <Line type="monotone" dataKey="predicted_stock" stroke="#1d4ed8" strokeWidth={2.5} dot={{ r: 2.5 }} name="Projected Stock" />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
