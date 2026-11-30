import { useEffect, useRef, useState } from 'react';
import maplibregl from 'maplibre-gl';
import type { GeoJSONSource, Map as MlMap, Marker, StyleSpecification } from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { firstSymbolLayer, loadBasemap } from './basemap';
import { CLS, COLORS } from '../theme';
import type { Model, Placement } from '../data/model';
import { placementKey, placementLonLat } from '../data/model';
import type { LonLat, SuitabilityFile } from '../lib/types';

export interface MapApi {
  flyTo: (ll: LonLat, zoom?: number) => void;
  fitAll: () => void;
}

type Geo = GeoJSON.FeatureCollection;
const EMPTY: Geo = { type: 'FeatureCollection', features: [] };

interface Props {
  model: Model;
  patchClass: Uint8Array;
  edgesGeo: Geo | null;
  linksGeo: Geo;
  placements: Placement[];
  stepOf: Map<string, number>;
  selectedKey: string | null;
  showSites: boolean;
  suitability: SuitabilityFile | null;
  showSuit: boolean;
  whatIf: boolean;
  padding: { left: number; bottom: number; top: number; right: number };
  onMapClick: (ll: LonLat) => void;
  onSiteClick: (site: number) => void;
  onPlacementClick: (key: string) => void;
  onReady: (api: MapApi) => void;
  onBasemap: (online: boolean) => void;
}

/** Ячейки пригодности — квадраты cell_m×cell_m вокруг центра. */
function suitabilityGeo(s: SuitabilityFile): Geo {
  const half = s.cell_m / 2;
  const dLat = half / 111_195;
  return {
    type: 'FeatureCollection',
    features: s.cells.map(([lon, lat, score]) => {
      const dLon = half / (111_195 * Math.cos((lat * Math.PI) / 180));
      return {
        type: 'Feature',
        properties: { score },
        geometry: {
          type: 'Polygon',
          coordinates: [[[lon - dLon, lat - dLat], [lon + dLon, lat - dLat], [lon + dLon, lat + dLat], [lon - dLon, lat + dLat], [lon - dLon, lat - dLat]]],
        },
      };
    }),
  };
}

function bedElement(p: Placement, step: number | undefined): HTMLElement {
  const el = document.createElement('button');
  el.type = 'button';
  el.className = `bed ${p.by === 'opt' ? 'bed--opt' : 'bed--user'} bed--pop`;
  if (p.by === 'opt' && step) el.innerHTML = `<span>${step}</span>`;
  else el.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><g fill="currentColor"><circle cx="12" cy="6.5" r="3.6"/><circle cx="17.2" cy="10.3" r="3.6"/><circle cx="15.2" cy="16.4" r="3.6"/><circle cx="8.8" cy="16.4" r="3.6"/><circle cx="6.8" cy="10.3" r="3.6"/></g><circle cx="12" cy="12" r="3" fill="#FFF3C9"/></svg>';
  el.addEventListener('animationend', () => el.classList.remove('bed--pop'), { once: true });
  return el;
}

export function MapView(props: Props) {
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MlMap | null>(null);
  const [ready, setReady] = useState(false);
  const prevClass = useRef<Uint8Array | null>(null);
  const markers = useRef(new Map<string, { marker: Marker; el: HTMLElement }>());
  // Обработчики кликов меняются при каждом рендере — держим последние в ref.
  const handlers = useRef(props);
  handlers.current = props;
  const { model } = props;

  // Инициализация карты — один раз.
  useEffect(() => {
    let cancelled = false;
    let map: MlMap | null = null;
    loadBasemap().then(({ style, online }) => {
      if (cancelled || !box.current) return;
      handlers.current.onBasemap(online);
      map = new maplibregl.Map({
        container: box.current,
        style,
        attributionControl: false,
        dragRotate: false,
        pitchWithRotate: false,
        maxZoom: 18,
        minZoom: 9,
      });
      mapRef.current = map;
      map.touchZoomRotate.disableRotation();
      map.addControl(
        new maplibregl.AttributionControl({
          compact: true,
          customAttribution: online ? undefined : '© участники OpenStreetMap',
        }),
        'bottom-right',
      );
      map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
      // Если тайлы перестали грузиться — не роняем карту, наши слои остаются.
      map.on('error', () => {});
      map.on('load', () => {
        if (cancelled || !map) return;
        addLayers(map, model, style);
        fit(map, model, handlers.current.padding, false);
        setReady(true);
        handlers.current.onReady({
          flyTo: (ll, zoom = 15) => map!.flyTo({ center: ll, zoom, padding: handlers.current.padding, speed: 1.2 }),
          fitAll: () => fit(map!, model, handlers.current.padding, true),
        });
      });
      map.on('click', (e) => {
        const hit = map!.queryRenderedFeatures(e.point, { layers: ['sites'] });
        if (hit.length && hit[0].properties) handlers.current.onSiteClick(Number(hit[0].properties.id));
        else handlers.current.onMapClick([e.lngLat.lng, e.lngLat.lat]);
      });
      map.on('mouseenter', 'sites', () => (map!.getCanvas().style.cursor = 'pointer'));
      map.on('mouseleave', 'sites', () => (map!.getCanvas().style.cursor = ''));
    });
    return () => {
      cancelled = true;
      map?.remove();
      mapRef.current = null;
    };
  }, [model]);

  // Раскраска пятен по группе — через feature-state, без перезаливки геометрии.
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const prev = prevClass.current;
    const cur = props.patchClass;
    for (let i = 0; i < cur.length; i++) {
      if (prev && prev[i] === cur[i]) continue;
      map.setFeatureState({ source: 'patches', id: i }, { cls: cur[i] });
      map.setFeatureState({ source: 'centroids', id: i }, { cls: cur[i] });
    }
    prevClass.current = cur;
  }, [ready, props.patchClass]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    (map.getSource('edges') as GeoJSONSource).setData(props.edgesGeo ?? EMPTY);
  }, [ready, props.edgesGeo]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    (map.getSource('links') as GeoJSONSource).setData(props.linksGeo);
  }, [ready, props.linksGeo]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    map.setLayoutProperty('sites', 'visibility', props.showSites ? 'visible' : 'none');
  }, [ready, props.showSites]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    if (props.suitability && !map.getSource('suit')) {
      map.addSource('suit', { type: 'geojson', data: suitabilityGeo(props.suitability) });
      map.addLayer(
        {
          id: 'suit',
          type: 'fill',
          source: 'suit',
          paint: {
            'fill-color': ['interpolate', ['linear'], ['get', 'score'], 0, '#FBF3DA', 0.35, '#F2CF6B', 0.7, '#D98A2B', 1, '#A6521C'],
            'fill-opacity': ['interpolate', ['linear'], ['get', 'score'], 0, 0.05, 0.2, 0.35, 1, 0.62],
            'fill-opacity-transition': { duration: 400 },
          },
        },
        'patches-fill',
      );
    }
    if (map.getLayer('suit')) map.setLayoutProperty('suit', 'visibility', props.showSuit ? 'visible' : 'none');
  }, [ready, props.suitability, props.showSuit]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    map.getCanvas().style.cursor = props.whatIf ? 'crosshair' : '';
  }, [ready, props.whatIf]);

  // Маркеры клумб: добавляем новые с анимацией, убираем лишние.
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const want = new Map(props.placements.map((p) => [placementKey(p), p]));
    for (const [key, m] of markers.current) {
      if (!want.has(key)) {
        m.marker.remove();
        markers.current.delete(key);
      }
    }
    for (const [key, p] of want) {
      if (markers.current.has(key)) continue;
      const el = bedElement(p, props.stepOf.get(key));
      el.addEventListener('click', (e) => {
        e.stopPropagation();
        handlers.current.onPlacementClick(key);
      });
      const marker = new maplibregl.Marker({ element: el }).setLngLat(placementLonLat(model, p)).addTo(map);
      markers.current.set(key, { marker, el });
    }
    for (const [key, m] of markers.current) m.el.classList.toggle('bed--selected', key === props.selectedKey);
  }, [ready, props.placements, props.selectedKey, props.stepOf, model]);

  return <div ref={box} className="map" aria-label="Карта зелёных зон" />;
}

function fit(map: MlMap, model: Model, padding: Props['padding'], animate: boolean) {
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  model.data.patches.features.forEach((f, i) => {
    if (f.properties.np) return;
    const [lon, lat] = model.centroids[i];
    w = Math.min(w, lon); e = Math.max(e, lon); s = Math.min(s, lat); n = Math.max(n, lat);
  });
  if (!Number.isFinite(w)) return;
  map.fitBounds([[w, s], [e, n]], { padding, animate, duration: animate ? 900 : 0 });
}

function addLayers(map: MlMap, model: Model, style: StyleSpecification) {
  const before = firstSymbolLayer(style);
  const features = model.data.patches.features.map((f) => ({ ...f, id: f.properties.id }));
  map.addSource('patches', { type: 'geojson', data: { type: 'FeatureCollection', features } as Geo, promoteId: 'id' });
  map.addSource('centroids', {
    type: 'geojson',
    promoteId: 'id',
    data: {
      type: 'FeatureCollection',
      features: model.centroids.map((c, i) => ({ type: 'Feature', properties: { id: i }, geometry: { type: 'Point', coordinates: c } })),
    },
  });
  map.addSource('edges', { type: 'geojson', data: EMPTY });
  map.addSource('links', { type: 'geojson', data: EMPTY });
  map.addSource('sites', {
    type: 'geojson',
    data: model.data.sites as unknown as Geo,
  });

  const cls = ['coalesce', ['feature-state', 'cls'], CLS.other];
  const byClass = (main: string, joined: string, other: string, iso: string, np: string) =>
    ['match', cls, CLS.main, main, CLS.joined, joined, CLS.iso, iso, CLS.np, np, other] as never;

  map.addLayer(
    {
      id: 'edges',
      type: 'line',
      source: 'edges',
      paint: { 'line-color': COLORS.edge, 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 0.4, 15, 1.4], 'line-opacity': 0.4 },
    },
    before,
  );
  map.addLayer(
    {
      id: 'patches-fill',
      type: 'fill',
      source: 'patches',
      paint: {
        'fill-color': byClass(COLORS.main, COLORS.joined, COLORS.other, COLORS.iso, COLORS.np),
        'fill-opacity': ['match', cls, CLS.np, 0.45, 0.82] as never,
        'fill-color-transition': { duration: 500 },
      },
    },
    'edges',
  );
  map.addLayer(
    {
      id: 'patches-line',
      type: 'line',
      source: 'patches',
      paint: {
        'line-color': byClass('#1F5636', '#B87508', '#5F8B78', '#A33A22', '#B5BCA9'),
        'line-width': ['interpolate', ['linear'], ['zoom'], 10, 0.3, 15, 1],
      },
    },
    before,
  );
  // Ореолы: одиночки и присоединённые пятна видны даже на мелком масштабе, где пятна — точки.
  map.addLayer(
    {
      id: 'halo',
      type: 'circle',
      source: 'centroids',
      paint: {
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 3.2, 13, 6, 16, 10],
        'circle-color': 'rgba(0,0,0,0)',
        'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 10, 1.2, 15, 2],
        'circle-stroke-color': byClass('rgba(0,0,0,0)', COLORS.joined, 'rgba(0,0,0,0)', COLORS.iso, 'rgba(0,0,0,0)'),
        'circle-stroke-opacity': ['match', cls, CLS.iso, 0.9, CLS.joined, 0.9, 0] as never,
        'circle-stroke-opacity-transition': { duration: 500 },
      },
    },
    before,
  );
  map.addLayer({
    id: 'links-glow',
    type: 'line',
    source: 'links',
    layout: { 'line-cap': 'round' },
    paint: { 'line-color': COLORS.link, 'line-width': 9, 'line-opacity': 0.22, 'line-blur': 4 },
  });
  map.addLayer({
    id: 'links',
    type: 'line',
    source: 'links',
    layout: { 'line-cap': 'round' },
    paint: { 'line-color': ['case', ['get', 'pair'], '#B87508', COLORS.link], 'line-width': 2.4, 'line-dasharray': [1, 1.6] },
  });
  map.addLayer({
    id: 'sites',
    type: 'circle',
    source: 'sites',
    layout: { visibility: 'none' },
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 2, 14, 4.5, 17, 7],
      'circle-color': ['match', ['get', 'kind'], 'lawn', '#8A9A4A', COLORS.site],
      'circle-stroke-color': '#FFFDF6',
      'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 10, 0.5, 15, 1.5],
      'circle-opacity': 0.85,
    },
  });
}
