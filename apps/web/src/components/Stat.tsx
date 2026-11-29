export function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl bg-green-50 px-4 py-3">
      <p className="text-2xl font-semibold text-green-900">{value}</p>
      <p className="text-sm text-gray-700">{label}</p>
      {note && <p className="text-xs text-gray-500">{note}</p>}
    </div>
  )
}
