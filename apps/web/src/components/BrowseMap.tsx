import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { useEffect, useRef, useState } from 'react'
import type { FeatureCollection, Point } from 'geojson'
import type { BrowseListing } from '../api/client'

maplibregl.setWorkerUrl(workerUrl)

const DHAKA: [number, number] = [90.4125, 23.8103]
const GREEN = '#15803d'

function geojson(listings: BrowseListing[]): FeatureCollection<Point> {
  return {
    type: 'FeatureCollection',
    features: listings.map((l) => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [l.lng, l.lat] }, // already blurred by the API
      properties: { id: l.id },
    })),
  }
}

// Clustered pins at blurred locations. Tapping a pin calls onSelect with the listing id.
export default function BrowseMap({
  listings,
  onSelect,
}: {
  listings: BrowseListing[]
  onSelect: (id: string) => void
}) {
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<maplibregl.Map | null>(null)
  const [ready, setReady] = useState(false) // sources exist only after the style loads
  const onSelectRef = useRef(onSelect)
  useEffect(() => {
    onSelectRef.current = onSelect
  })

  useEffect(() => {
    const m = new maplibregl.Map({
      container: box.current!,
      style: 'https://tiles.openfreemap.org/styles/liberty',
      center: DHAKA,
      zoom: 11,
    })
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }))
    m.on('load', () => {
      m.addSource('listings', {
        type: 'geojson',
        data: geojson([]),
        cluster: true,
        clusterRadius: 40,
      })
      m.addLayer({
        id: 'clusters',
        type: 'circle',
        source: 'listings',
        filter: ['has', 'point_count'],
        paint: { 'circle-color': GREEN, 'circle-radius': 18, 'circle-opacity': 0.85 },
      })
      m.addLayer({
        id: 'cluster-count',
        type: 'symbol',
        source: 'listings',
        filter: ['has', 'point_count'],
        layout: {
          'text-field': ['get', 'point_count_abbreviated'],
          'text-size': 14,
          'text-font': ['Noto Sans Regular'], // the default font stack 404s on OpenFreeMap
        },
        paint: { 'text-color': '#fff' },
      })
      m.addLayer({
        id: 'pins',
        type: 'circle',
        source: 'listings',
        filter: ['!', ['has', 'point_count']],
        paint: {
          'circle-color': GREEN,
          'circle-radius': 9,
          'circle-stroke-width': 2,
          'circle-stroke-color': '#fff',
        },
      })
      m.on('click', 'clusters', async (e) => {
        const f = e.features?.[0]
        if (!f) return
        const src = m.getSource<maplibregl.GeoJSONSource>('listings')!
        const zoom = await src.getClusterExpansionZoom(f.properties.cluster_id as number)
        m.easeTo({ center: (f.geometry as Point).coordinates as [number, number], zoom })
      })
      m.on('click', 'pins', (e) => {
        const id = e.features?.[0]?.properties.id
        if (typeof id === 'string') onSelectRef.current(id)
      })
      for (const layer of ['clusters', 'pins']) {
        m.on('mouseenter', layer, () => (m.getCanvas().style.cursor = 'pointer'))
        m.on('mouseleave', layer, () => (m.getCanvas().style.cursor = ''))
      }
      setReady(true)
    })
    map.current = m
    return () => {
      map.current = null
      m.remove()
    }
  }, [])

  useEffect(() => {
    const m = map.current
    if (!m || !ready) return
    m.getSource<maplibregl.GeoJSONSource>('listings')!.setData(geojson(listings))
    if (listings.length > 0) {
      const b = new maplibregl.LngLatBounds()
      for (const l of listings) b.extend([l.lng, l.lat])
      m.fitBounds(b, { padding: 40, maxZoom: 15, duration: 0 })
    }
  }, [listings, ready])

  return <div ref={box} className="h-80 w-full overflow-hidden rounded-xl border border-gray-300" />
}
