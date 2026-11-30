import { useEffect, useRef, useState } from 'react';
import { AttributionControl, Map as MlMap, Marker, NavigationControl, setWorkerUrl } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import type { GeoJSONSource, StyleSpecification } from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { firstSymbolLayer, labelField, loadBasemap, nameLayers } from './basemap';
import { suitabilityImage } from './suitability';
import { CLS, COLORS } from '../theme';
import type { Model, Placement } from '../data/model';
import { placementKey, placementLonLat } from '../data/model';
import type { LonLat, SuitabilityFile } from '../lib/types';
import type { T } from '../i18n';
import type { MapView as MapViewState } from '../state/url';

// Воркер MapLibre собираем через Vite: путь по умолчанию (рядом с модулем) ломается после сборки.
setWorkerUrl(workerUrl);

export interface MapApi {
  flyTo: (ll: LonLat, zoom?: number) => void;
  /** Вид на город (центр, где большинство пятен). */
  fitAll: () => void;
  /** Показать все точки (например, выбранные места) с отступом под панель. */
  fitPoints: (pts: LonLat[]) => void;
  /** Сдвинуть карту, если точка спрятана под карточкой. */
  reveal: (ll: LonLat, mobile: boolean) => void;
  getView: () => MapViewState;
}

type Geo = GeoJSON.FeatureCollection;
const EMPTY: Geo = { type: 'FeatureCollection', features: [] };

interface Props {
  model: Model;
  patchClass: Uint8Array;
  edgesGeo: Geo | null;
  linksGeo: Geo;
  hotGeo: Geo | null;
  gapsGeo: Geo;
  placements: Placement[];
  /** Подпись места на карте: «3», «3а»; у своих клумб — пусто. */
  labelOf: Map<string, string>;
  /** Бейдж прироста у своих клумб: «+0,012». */
  badgeOf: Map<string, string>;
  selectedKey: string | null;
  showSites: boolean;
  suitability: SuitabilityFile | null;
  showSuit: boolean;
  whatIf: boolean;
  lang: 'ru' | 'kk';
  t: T;
  initialView?: MapViewState;
  padding: { left: number; bottom: number; top: number; right: number };
  onMapClick: (ll: LonLat) => void;
  onSiteClick: (site: number) => void;
  onGapClick: (i: number) => void;
  onPlacementClick: (key: string) => void;
  onReady: (api: MapApi) => void;
  onBasemap: (online: boolean) => void;
  onViewChange: (v: MapViewState) => void;
}

const FLOWER =
  '<svg viewBox="0 0 24 24" aria-hidden="true"><g fill="currentColor"><circle cx="12" cy="6.5" r="3.6"/><circle cx="17.2" cy="10.3" r="3.6"/><circle cx="15.2" cy="16.4" r="3.6"/><circle cx="8.8" cy="16.4" r="3.6"/><circle cx="6.8" cy="10.3" r="3.6"/></g><circle cx="12" cy="12" r="3" fill="#FFF3C9"/></svg>';

/** Обёртку двигает MapLibre (transform), а анимируем внутреннюю кнопку — иначе маркер «прыгает» в угол. */
function bedElement(p: Placement, label: string, t: T): { wrap: HTMLElement; el: HTMLElement; badge: HTMLElement } {
  const wrap = document.createElement('div');
  wrap.className = 'bed-wrap';
  const el = document.createElement('button');
  el.type = 'button';
  el.setAttribute('aria-label', label ? t('map.place', { k: label }) : t('map.bed'));
  wrap.append(el);
  const long = label.length > 1;
  el.className = `bed ${p.by === 'opt' ? 'bed--opt' : 'bed--user'} ${long ? 'bed--long' : ''} bed--pop`;
  if (p.by === 'opt' && label) {
    const span = document.createElement('span');
    span.textContent = label;
    el.append(span);
  } else el.innerHTML = FLOWER;
  const badge = document.createElement('span');
  badge.className = 'bed__badge';
  badge.hidden = true;
  wrap.append(badge);
  el.addEventListener('animationend', () => el.classList.remove('bed--pop'), { once: true });
  return { wrap, el, badge };
}

/** Рамка города: 10–90-й процентиль центров пятен (без нацпарка) — без пустых окраин рамки. */
function cityBounds(model: Model): [[number, number], [number, number]] | null {
  const lons: number[] = [];
  const lats: number[] = [];
  model.data.patches.features.forEach((f, i) => {
    if (f.properties.np || f.properties.np_part) return;
    lons.push(model.centroids[i][0]);
    lats.push(model.centroids[i][1]);
  });
  if (!lons.length) return null;
  lons.sort((a, b) => a - b);
  lats.sort((a, b) => a - b);
  const q = (arr: number[], p: number) => arr[Math.min(arr.length - 1, Math.max(0, Math.round((arr.length - 1) * p)))];
  const lo = lons.length > 50 ? 0.06 : 0;
  return [
    [q(lons, lo), q(lats, lo)],
    [q(lons, 1 - lo), q(lats, 1 - lo)],
  ];
}

export function MapView(props: Props) {
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MlMap | null>(null);
  const [ready, setReady] = useState(false);
  const [style, setStyle] = useState<StyleSpecification | null>(null);
  const prevClass = useRef<Uint8Array | null>(null);
  const markers = useRef(new globalThis.Map<string, MarkerRec>());
  // Обработчики кликов меняются при каждом рендере — держим последние в ref (обновляем в эффекте).
  const handlers = useRef(props);
  useEffect(() => {
    handlers.current = props;
  });
  const { model } = props;
  const modelRef = useRef(model);

  // Инициализация карты — один раз (модель берём из ref: при догрузке точек посадки карта не пересоздаётся).
  useEffect(() => {
    const model = modelRef.current;
    let cancelled = false;
    let map: MlMap | null = null;
    const h = () => handlers.current;
    loadBasemap(h().lang).then(({ style, online }) => {
      if (cancelled || !box.current) return;
      h().onBasemap(online);
      const mobile = matchMedia('(max-width: 760px)').matches;
      const m = new MlMap({
        container: box.current,
        style,
        attributionControl: false,
        dragRotate: false,
        pitchWithRotate: false,
        maxZoom: 18,
        minZoom: 9,
      });
      map = m;
      mapRef.current = m;
      if (import.meta.env.DEV) (window as unknown as { __map: MlMap }).__map = m;
      m.touchZoomRotate.disableRotation();
      m.addControl(
        new AttributionControl({
          // На телефоне — свёрнутая кнопка «i», на десктопе подпись видна целиком.
          compact: mobile,
          customAttribution: online
            ? undefined
            : '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">участники OpenStreetMap</a>, <a href="https://opendatacommons.org/licenses/odbl/" target="_blank" rel="noreferrer">ODbL</a>',
        }),
        'bottom-right',
      );
      m.addControl(new NavigationControl({ showCompass: false }), 'top-right');
      // Если тайлы перестали грузиться — не роняем карту, наши слои остаются.
      m.on('error', () => {});
      m.on('load', () => {
        if (cancelled) return;
        addLayers(m, model, style);
        setStyle(style);
        const v = h().initialView;
        if (v) m.jumpTo({ center: v.center, zoom: v.zoom });
        else fit(m, model, h().padding, false);
        setReady(true);
        h().onReady({
          flyTo: (ll, zoom = 15) => m.flyTo({ center: ll, zoom, padding: h().padding, speed: 1.1 }),
          fitAll: () => fit(m, modelRef.current, h().padding, true),
          fitPoints: (pts) => {
            if (!pts.length) return;
            const lons = pts.map((p) => p[0]);
            const lats = pts.map((p) => p[1]);
            m.setPadding({ top: 0, bottom: 0, left: 0, right: 0 });
            const pad = h().padding;
            m.fitBounds(
              [
                [Math.min(...lons), Math.min(...lats)],
                [Math.max(...lons), Math.max(...lats)],
              ],
              { padding: { ...pad, top: pad.top + 40, bottom: pad.bottom + 60, left: pad.left + 30, right: pad.right + 30 }, maxZoom: 14, duration: 1200 },
            );
          },
          reveal: (ll, isMobile) => {
            // Карта уже летит к месту (flyTo из панели или демо) — не перебиваем полёт.
            if (m.isMoving()) return;
            const p = m.project(ll);
            const { clientWidth: w, clientHeight: hh } = m.getContainer();
            const hidden = isMobile ? p.y > hh * 0.27 || p.y < 130 : p.x > w - 480 || p.x < 410 || p.y < 90 || p.y > hh - 110;
            if (hidden)
              m.easeTo({ center: ll, padding: isMobile ? { top: 130, bottom: hh * 0.72, left: 0, right: 0 } : { left: 410, right: 460, top: 0, bottom: 0 }, duration: 600 });
          },
          getView: () => ({ zoom: m.getZoom(), center: [m.getCenter().lng, m.getCenter().lat] }),
        });
      });
      m.on('zoom', () => spreadChains(m, markers.current));
      m.on('moveend', () => h().onViewChange({ zoom: m.getZoom(), center: [m.getCenter().lng, m.getCenter().lat] }));
      m.on('click', (e) => {
        const pad = 6;
        const box: [[number, number], [number, number]] = [
          [e.point.x - pad, e.point.y - pad],
          [e.point.x + pad, e.point.y + pad],
        ];
        const gap = m.queryRenderedFeatures(box, { layers: ['gaps', 'gaps-mid'] });
        if (gap.length && gap[0].properties) {
          h().onGapClick(Number(gap[0].properties.id));
          return;
        }
        const layers = ['hot', 'sites'].filter((id) => m.getLayer(id) && m.getLayoutProperty(id, 'visibility') !== 'none');
        const hit = layers.length ? m.queryRenderedFeatures(e.point, { layers }) : [];
        if (hit.length && hit[0].properties) h().onSiteClick(Number(hit[0].properties.id));
        else h().onMapClick([e.lngLat.lng, e.lngLat.lat]);
      });
      for (const id of ['sites', 'hot', 'gaps', 'gaps-mid']) {
        m.on('mouseenter', id, () => (m.getCanvas().style.cursor = 'pointer'));
        m.on('mouseleave', id, () => (m.getCanvas().style.cursor = h().whatIf ? 'crosshair' : ''));
      }
    });
    return () => {
      cancelled = true;
      map?.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    modelRef.current = model;
    const map = mapRef.current;
    if (!ready || !map) return;
    (map.getSource('sites') as GeoJSONSource).setData(model.data.sites as unknown as Geo);
  }, [ready, model]);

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
    (map.getSource('hot') as GeoJSONSource).setData(props.hotGeo ?? EMPTY);
    map.setLayoutProperty('hot', 'visibility', props.hotGeo ? 'visible' : 'none');
  }, [ready, props.hotGeo]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    (map.getSource('gaps') as GeoJSONSource).setData(props.gapsGeo);
  }, [ready, props.gapsGeo]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    map.setLayoutProperty('sites', 'visibility', props.showSites ? 'visible' : 'none');
  }, [ready, props.showSites]);

  // Подписи подложки — на языке интерфейса.
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map || !style) return;
    for (const id of nameLayers(style)) if (map.getLayer(id)) map.setLayoutProperty(id, 'text-field', labelField(props.lang));
  }, [ready, style, props.lang]);

  // Пригодность — растровая картинка с плавной интерполяцией между клетками (без видимой сетки).
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    if (props.suitability && !map.getSource('suit')) {
      const img = suitabilityImage(props.suitability, model.origin);
      if (img) {
        map.addSource('suit', {
          type: 'image',
          url: img.url,
          coordinates: img.corners,
        });
        map.addLayer(
          {
            id: 'suit',
            type: 'raster',
            source: 'suit',
            paint: { 'raster-opacity': 0.55, 'raster-resampling': 'linear', 'raster-fade-duration': 0, 'raster-opacity-transition': { duration: 400 } },
          },
          'patches-fill',
        );
        // У картинки нет своей атрибуции — подпись GBIF.org несёт пустой слой, видимый вместе с пригодностью.
        map.addSource('suit-attr', {
          type: 'geojson',
          data: EMPTY,
          attribution: `${handlers.current.t('layers.suit.attr')} <a href="https://www.gbif.org" target="_blank" rel="noreferrer">GBIF.org</a>`,
        });
        map.addLayer({ id: 'suit-attr', type: 'circle', source: 'suit-attr' });
      }
    }
    for (const id of ['suit', 'suit-attr']) if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', props.showSuit ? 'visible' : 'none');
  }, [ready, props.suitability, props.showSuit, model]);

  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    map.getCanvas().style.cursor = props.whatIf ? 'crosshair' : '';
  }, [ready, props.whatIf]);

  // Маркеры клумб: ключ — место и его подпись, поэтому смена номера пересоздаёт маркер.
  useEffect(() => {
    const map = mapRef.current;
    if (!ready || !map) return;
    const want = new globalThis.Map(props.placements.map((p) => [`${placementKey(p)}|${props.labelOf.get(placementKey(p)) ?? ''}|${props.lang}`, p]));
    for (const [id, m] of markers.current) {
      if (!want.has(id)) {
        m.marker.remove();
        markers.current.delete(id);
      }
    }
    for (const [id, p] of want) {
      const key = placementKey(p);
      const label = props.labelOf.get(key) ?? '';
      let m = markers.current.get(id);
      if (!m) {
        const { wrap, el, badge } = bedElement(p, props.labelOf.get(key) ?? '', props.t);
        el.addEventListener('click', (e) => {
          e.stopPropagation();
          handlers.current.onPlacementClick(key);
        });
        const marker = new Marker({ element: wrap }).setLngLat(placementLonLat(model, p)).addTo(map);
        m = { marker, el, badge };
        markers.current.set(id, m);
      }
      m.chain = /^\d+[а-г]$/.test(label) ? label.slice(0, -1) : undefined;
      m.el.classList.toggle('bed--selected', key === props.selectedKey);
      const badge = props.badgeOf.get(key);
      m.badge.hidden = !badge;
      m.badge.textContent = badge ?? '';
    }
    spreadChains(map, markers.current);
  }, [ready, props.placements, props.selectedKey, props.labelOf, props.badgeOf, props.lang, props.t, model]);

  return <div ref={box} className="map" aria-label={props.t('map.aria')} />;
}

interface MarkerRec {
  marker: Marker;
  el: HTMLElement;
  badge: HTMLElement;
  /** Номер хода, если место — часть цепочки. */
  chain?: string;
}

/** Места одной цепочки стоят рядом и на мелком масштабе накрывают друг друга — разводим их подписи в стороны. */
function spreadChains(map: MlMap, markers: globalThis.Map<string, MarkerRec>) {
  const groups = new globalThis.Map<string, MarkerRec[]>();
  for (const m of markers.values()) {
    if (!m.chain) {
      m.marker.setOffset([0, 0]);
      continue;
    }
    const list = groups.get(m.chain);
    if (list) list.push(m);
    else groups.set(m.chain, [m]);
  }
  for (const list of groups.values()) {
    const pts = list.map((m) => map.project(m.marker.getLngLat()));
    let close = false;
    for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) if (pts[i].dist(pts[j]) < 40) close = true;
    if (!close) {
      for (const m of list) m.marker.setOffset([0, 0]);
      continue;
    }
    // Ставим подписи в ряд вокруг середины цепочки: «а, б, в» слева направо.
    const mx = pts.reduce((a, p) => a + p.x, 0) / pts.length;
    const my = pts.reduce((a, p) => a + p.y, 0) / pts.length;
    const order = list.map((m, i) => ({ m, i, label: m.el.textContent ?? '' })).sort((a, b) => a.label.localeCompare(b.label));
    order.forEach(({ m, i }, k) => m.marker.setOffset([mx + (k - (list.length - 1) / 2) * 36 - pts[i].x, my - pts[i].y]));
  }
}

function fit(map: MlMap, model: Model, padding: Props['padding'], animate: boolean) {
  const b = cityBounds(model);
  if (!b) return;
  // flyTo/easeTo с padding меняют постоянный отступ карты — сбрасываем, иначе отступы сложатся.
  map.setPadding({ top: 0, bottom: 0, left: 0, right: 0 });
  map.fitBounds(b, { padding, animate, duration: animate ? 900 : 0 });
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
  map.addSource('hot', { type: 'geojson', data: EMPTY });
  map.addSource('gaps', { type: 'geojson', data: EMPTY });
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
      layout: { 'line-cap': 'round' },
      paint: { 'line-color': COLORS.edge, 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 1, 13, 2, 16, 3.2], 'line-opacity': 0.8 },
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
        // На мелком масштабе контуры крошечных пятен выглядят как кольца — прячем их.
        'line-opacity': ['interpolate', ['linear'], ['zoom'], 11.5, 0, 13, 1],
      },
    },
    before,
  );
  // Ореолы: одиночки видны даже на мелком масштабе, где пятна — точки.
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
        'circle-stroke-opacity': ['match', cls, CLS.iso, 0.9, 0] as never,
        'circle-stroke-opacity-transition': { duration: 500 },
      },
    },
    before,
  );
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
  // «Горячие» места для своей клумбы: чем больше прирост, тем крупнее круг.
  map.addLayer({
    id: 'hot',
    type: 'circle',
    source: 'hot',
    layout: { visibility: 'none' },
    paint: {
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, ['+', 6, ['*', 9, ['get', 'share']]], 14, ['+', 8, ['*', 12, ['get', 'share']]]],
      'circle-color': COLORS.hot,
      'circle-opacity': 0.3,
      'circle-stroke-color': COLORS.hot,
      'circle-stroke-width': 2.2,
      'circle-stroke-opacity': 0.9,
    },
  });
  // Разрывы, которые клумбой не закрыть: красный пунктир через середину разрыва, у выбранного — толще.
  map.addLayer({
    id: 'gaps',
    type: 'line',
    source: 'gaps',
    filter: ['==', ['geometry-type'], 'LineString'],
    layout: { 'line-cap': 'round' },
    paint: {
      'line-color': COLORS.gap,
      'line-width': ['case', ['get', 'sel'], 5, 3.5],
      'line-dasharray': [1.2, 1.4],
    },
  });
  map.addLayer({
    id: 'gaps-mid',
    type: 'circle',
    source: 'gaps',
    filter: ['==', ['geometry-type'], 'Point'],
    paint: {
      'circle-radius': ['case', ['get', 'sel'], 8, 6],
      'circle-color': '#FFF8F2',
      'circle-stroke-color': COLORS.gap,
      'circle-stroke-width': 2.5,
    },
  });
  // Коридоры для пчёл: от клумбы до ближайшего края группы. У выбранного места — толще и с подписью.
  map.addLayer({
    id: 'links-glow',
    type: 'line',
    source: 'links',
    filter: ['==', ['get', 'sel'], true],
    layout: { 'line-cap': 'round' },
    paint: { 'line-color': COLORS.link, 'line-width': 14, 'line-opacity': 0.3, 'line-blur': 5 },
  });
  map.addLayer({
    id: 'links',
    type: 'line',
    source: 'links',
    layout: { 'line-cap': 'round' },
    paint: {
      'line-color': ['match', ['get', 'kind'], 'chain', COLORS.chain, 'pair', COLORS.chain, COLORS.corridor],
      'line-width': ['case', ['get', 'sel'], 5, ['==', ['get', 'kind'], 'chain'], 4, 3],
      'line-dasharray': ['match', ['get', 'kind'], 'pair', ['literal', [1, 1.5]], ['literal', [1, 0]]],
    },
  });
  if (style.glyphs) {
    map.addLayer({
      id: 'gaps-label',
      type: 'symbol',
      source: 'gaps',
      filter: ['==', ['geometry-type'], 'LineString'],
      layout: {
        'symbol-placement': 'line-center',
        'text-field': ['get', 'label'],
        'text-size': 13,
        'text-font': ['Noto Sans Bold'],
        'text-offset': [0, -1],
        'text-allow-overlap': true,
      },
      paint: { 'text-color': '#8E2A14', 'text-halo-color': '#FFF8F2', 'text-halo-width': 2 },
    });
    map.addLayer({
      id: 'links-label',
      type: 'symbol',
      source: 'links',
      filter: ['all', ['==', ['get', 'sel'], true], ['==', ['get', 'kind'], 'corr']],
      layout: {
        'symbol-placement': 'line-center',
        'text-field': ['get', 'label'],
        'text-size': 13,
        'text-font': ['Noto Sans Bold'],
        'text-offset': [0, -0.9],
        'text-allow-overlap': true,
      },
      paint: { 'text-color': '#5A3A00', 'text-halo-color': '#FFF8E6', 'text-halo-width': 2 },
    });
  }
}
