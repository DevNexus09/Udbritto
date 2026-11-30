import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'

// MapLibre finds its worker next to its own module, which Vite's bundling moves.
maplibregl.setWorkerUrl(workerUrl)

export type LatLng = { lat: number; lng: number }

const DHAKA: [number, number] = [90.4125, 23.8103]

// Tap the map or drag the pin. Calls onChange with the pin position.
export function MapPicker({
  value,
  onChange,
}: {
  value: LatLng | null
  onChange: (p: LatLng) => void
}) {
  const { t } = useTranslation()
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<maplibregl.Map | null>(null)
  const marker = useRef<maplibregl.Marker | null>(null)
  const onChangeRef = useRef(onChange)
  useEffect(() => {
    onChangeRef.current = onChange
  })

  useEffect(() => {
    const m = new maplibregl.Map({
      container: box.current!,
      style: 'https://tiles.openfreemap.org/styles/liberty',
      center: DHAKA,
      zoom: 12,
    })
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }))
    m.on('click', (e: maplibregl.MapMouseEvent) =>
      onChangeRef.current({ lat: e.lngLat.lat, lng: e.lngLat.lng }),
    )
    map.current = m
    return () => m.remove()
  }, [])

  useEffect(() => {
    const m = map.current
    if (!m || !value) return
    if (!marker.current) {
      marker.current = new maplibregl.Marker({
        color: '#15803d',
        draggable: true,
      })
        .setLngLat([value.lng, value.lat]) // v6 crashes if added without a position
        .addTo(m)
      marker.current.on('dragend', () => {
        const p = marker.current!.getLngLat()
        onChangeRef.current({ lat: p.lat, lng: p.lng })
      })
    }
    marker.current.setLngLat([value.lng, value.lat])
  }, [value])

  function locate() {
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        const p = { lat: coords.latitude, lng: coords.longitude }
        onChangeRef.current(p)
        map.current?.flyTo({ center: [p.lng, p.lat], zoom: 16 })
      },
      () => undefined, // denied or unavailable: the user can still tap the map
      { enableHighAccuracy: true, timeout: 10000 },
    )
  }

  return (
    <div className="space-y-2">
      <div ref={box} className="h-64 w-full overflow-hidden rounded-xl border border-gray-300" />
      <button
        type="button"
        onClick={locate}
        className="font-medium text-green-700 hover:text-green-900 hover:underline"
      >
        {t('org.useMyLocation')}
      </button>
    </div>
  )
}
