export function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-green-100 bg-gradient-to-br from-green-50 to-white px-4 py-4 shadow-sm">
      <p className="text-3xl font-semibold tracking-tight text-green-900">{value}</p>
      <p className="text-sm text-gray-700">{label}</p>
      {note && <p className="text-xs text-gray-500">{note}</p>}
    </div>
  )
}
