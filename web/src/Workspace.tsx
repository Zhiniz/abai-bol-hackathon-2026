import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fmt, ha, patchesWord, useT } from './i18n';
import type { Lang } from './i18n';
import { loadSuitability } from './data/loader';
import { corridors, placementKey, placementLonLat } from './data/model';
import type { Model, Placement } from './data/model';
import { previewEffect, round3 } from './data/ledger';
import { stabilityOf } from './data/describe';
import { buildHash } from './state/url';
import type { LayerKey, MapView as MapViewState, UrlState } from './state/url';
import { MapView } from './map/MapView';
import type { MapApi } from './map/MapView';
import { useScene } from './hooks/useScene';
import { IndexCounter } from './components/IndexCounter';
import { ThresholdSlider } from './components/ThresholdSlider';
import { CompareChart } from './components/CompareChart';
import { Layers } from './components/Layers';
import type { LayerState } from './components/Layers';
import { SiteCard } from './components/SiteCard';
import { GapCard } from './components/GapCard';
import type { CardInfo } from './components/SiteCard';
import { Onboarding } from './components/Onboarding';
import { InfoModal } from './components/InfoModal';
import type { InfoKind } from './components/InfoModal';
import { exportCsv } from './data/export';
import { runDemo } from './demo';
import type { SuitabilityFile } from './lib/types';
import type { Weighting } from './lib/graph';

const STEP_MS = 650;
const ONB_KEY = 'aracity:onboarded';

const storage = {
  get: (k: string) => {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  },
  set: (k: string, v: string) => {
    try {
      localStorage.setItem(k, v);
    } catch {
      /* приватный режим — не страшно */
    }
  },
};

interface Props {
  model: Model;
  initial: UrlState;
  lang: Lang;
  setLang: (l: Lang) => void;
}

const plusFmt = (v: number) => `${v < 0 ? '−' : '+'}${fmt(Math.abs(v), 3)}`;

export function Workspace({ model: baseModel, initial, lang, setLang }: Props) {
  const { t } = useT();
  const results = baseModel.data.results;
  // Веса индекса: по числу и по площади всегда; «по качеству» — когда пайплайн посчитал для него сценарии.
  const weightings = useMemo<Weighting[]>(() => (results?.scenarios_quality ? ['count', 'area', 'quality'] : ['count', 'area']), [results]);
  const [weighting, setWeighting] = useState<Weighting>(initial.w && weightings.includes(initial.w) ? initial.w : 'count');
  const model = useMemo(() => baseModel.withWeighting(weighting), [baseModel, weighting]);
  const { meta, isDemo } = model.data;
  const [d, setD] = useState(initial.d ?? meta.default_d_m ?? 300);
  const [n, setN] = useState<5 | 10 | 20>(initial.n ?? 10);
  const [optOn, setOptOn] = useState(!!initial.opt);
  const [revealed, setRevealed] = useState(initial.opt ? Infinity : 0);
  const [running, setRunning] = useState(false);
  const [user, setUser] = useState<Placement[]>(initial.user);
  const sitesLoading = !!model.data.sitesLoading;
  const [selected, setSelected] = useState<string | null>(initial.sel ?? null);
  const [whatIf, setWhatIf] = useState(false);
  const [layers, setLayers] = useState<LayerState>(() => ({
    edges: !!initial.layers?.includes('edges'),
    suit: !!initial.layers?.includes('suit'),
    sites: !!initial.layers?.includes('sites'),
  }));
  const [suit, setSuit] = useState<SuitabilityFile | null>(null);
  const [suitAvail, setSuitAvail] = useState<boolean | null>(isDemo ? true : null);
  const [online, setOnline] = useState(true);
  const [onb, setOnb] = useState(() => !initial.demo && !initial.opt && !storage.get(ONB_KEY));
  const [info, setInfo] = useState<InfoKind | null>(null);
  const [sheet, setSheet] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [caption, setCaption] = useState<string | null>(null);
  const [mapView, setMapView] = useState<MapViewState | null>(initial.view ?? null);
  const [mobile, setMobile] = useState(() => matchMedia('(max-width: 760px)').matches);
  const [api, setApi] = useState<MapApi | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const panelRef = useRef<HTMLDivElement>(null);

  const view = useScene(model, d, n, optOn, revealed, user, layers.edges, selected, whatIf);
  const { state, steps, placements, scene, ledger } = view;
  const ev = scene.evaluation;

  useEffect(() => {
    const mq = matchMedia('(max-width: 760px)');
    const on = () => setMobile(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);

  // Есть ли файл пригодности — спрашиваем заголовком, сам файл грузим при включении слоя.
  useEffect(() => {
    if (isDemo) return;
    fetch(`${import.meta.env.BASE_URL}data/suitability.json`, { method: 'HEAD' })
      .then((r) => setSuitAvail(r.ok && !(r.headers.get('content-type') ?? '').includes('text/html')))
      .catch(() => setSuitAvail(false));
  }, [isDemo]);

  useEffect(() => {
    // Файл нужен и для слоя, и для цифр AUC в «Как это работает».
    if (!(layers.suit || info) || suit || suitAvail === false) return;
    let alive = true;
    loadSuitability(isDemo).then((s) => {
      if (!alive) return;
      if (s) setSuit(s);
      else setSuitAvail(false);
    });
    return () => {
      alive = false;
    };
  }, [layers.suit, info, suit, suitAvail, isDemo]);

  // Состояние сцены — в адрес, чтобы можно было отправить ссылку (replaceState не вызывает hashchange).
  const layerKeys = useMemo(() => (Object.keys(layers) as LayerKey[]).filter((k) => layers[k]), [layers]);
  useEffect(() => {
    if (initial.demo) return;
    const hash = buildHash({ d, n, opt: optOn, user, lang, w: weighting, sel: selected, layers: layerKeys, view: mapView });
    if (hash !== location.hash) history.replaceState(null, '', hash);
  }, [d, n, optOn, user, lang, weighting, selected, layerKeys, mapView, initial.demo]);

  const flash = useCallback((msg: string) => {
    setToast(msg);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(null), 3200);
  }, []);

  // Анимация: места появляются по одному шагу.
  useEffect(() => {
    if (!running || !steps) return;
    const id = window.setTimeout(
      () => {
        if (revealed >= steps.length) setRunning(false);
        else setRevealed((r) => r + 1);
      },
      revealed >= steps.length ? 0 : revealed === 0 ? 250 : STEP_MS,
    );
    return () => window.clearTimeout(id);
  }, [running, revealed, steps]);

  const findBest = useCallback(() => {
    setSelected(null);
    setOptOn(true);
    setRevealed(0);
    setRunning(true);
    if (mobile) {
      setSheet(false);
      panelRef.current?.scrollTo({ top: 0 });
    }
  }, [mobile]);

  const reset = useCallback(() => {
    setOptOn(false);
    setRunning(false);
    setRevealed(0);
    setUser([]);
    setSelected(null);
  }, []);

  // Ползунок, N или вес при показанном выборе: пересчитываем без анимации.
  const changeD = useCallback((v: number) => {
    setD(v);
    setRunning(false);
    setRevealed(Infinity);
  }, []);
  const changeN = useCallback(
    (v: 5 | 10 | 20) => {
      setN(v);
      if (optOn) {
        setRunning(false);
        setRevealed(Infinity);
      }
    },
    [optOn],
  );
  const changeWeighting = useCallback((w: Weighting) => {
    setWeighting(w);
    setRunning(false);
    setRevealed(Infinity);
    // Выбор пересчитан под новый вес — открытая карточка места оптимизатора могла устареть.
    setSelected((s) => (s && s.startsWith('s') ? null : s));
  }, []);

  const toggleWhatIf = useCallback(() => {
    if (!whatIf) {
      flash(t('whatif.hint'));
      // На телефоне шторка сворачивается, чтобы карта была видна для клика.
      if (mobile) {
        setSheet(false);
        panelRef.current?.scrollTo({ top: 0 });
      }
    }
    setWhatIf(!whatIf);
  }, [whatIf, flash, t, mobile]);

  const toggleUserSite = useCallback((site: number) => {
    const key = `s${site}`;
    setUser((u) => (u.some((p) => placementKey(p) === key) ? u.filter((p) => placementKey(p) !== key) : [...u, { kind: 'site', site, by: 'user' }]));
    setSelected(key);
  }, []);

  const onMapClick = useCallback(
    (ll: [number, number]) => {
      if (!whatIf) {
        setSelected(null);
        return;
      }
      const p: Placement = { kind: 'custom', lon: Math.round(ll[0] * 1e5) / 1e5, lat: Math.round(ll[1] * 1e5) / 1e5, by: 'user' };
      setUser((u) => [...u, p]);
      setSelected(placementKey(p));
    },
    [whatIf],
  );

  const onSiteClick = useCallback(
    (site: number) => {
      const key = `s${site}`;
      const placedOpt = placements.some((p) => p.by === 'opt' && placementKey(p) === key);
      if (whatIf && !placedOpt) toggleUserSite(site);
      else setSelected(key);
    },
    [whatIf, placements, toggleUserSite],
  );

  const onPlacementClick = useCallback(
    (key: string) => {
      const p = placements.find((q) => placementKey(q) === key);
      if (whatIf && p?.by === 'user') {
        setUser((u) => u.filter((q) => placementKey(q) !== key));
        if (selected === key) setSelected(null);
      } else setSelected(key);
    },
    [whatIf, placements, selected],
  );

  const card = useMemo<CardInfo | null>(() => {
    if (!selected) return null;
    const k = placements.findIndex((p) => placementKey(p) === selected);
    let p: Placement;
    let effect;
    let label: string | undefined;
    let chain: string[] | undefined;
    if (k >= 0) {
      p = placements[k];
      const move = ledger.moves[ledger.moveOf.get(selected) ?? -1];
      if (!move) return null;
      effect = move.effect;
      label = ledger.labelOf.get(selected) || undefined;
      chain = move.keys.length > 1 ? move.labels : undefined;
    } else {
      if (!selected.startsWith('s')) return null;
      const site = Number(selected.slice(1));
      if (!(site >= 0 && site < model.net.nSites)) return null;
      p = { kind: 'site', site, by: 'user' };
      effect = previewEffect(model, state, placements, p);
    }
    const site = p.kind === 'site' ? model.data.sites.features[p.site].properties : null;
    return {
      key: selected,
      site,
      lonLat: placementLonLat(model, p),
      placed: k >= 0,
      removable: k >= 0 && p.by === 'user',
      label,
      chain,
      effect,
      corridors: corridors(model, state, p).map((c) => c.dist),
      stability: stabilityOf(model.data.results, site),
      d,
    };
  }, [selected, placements, model, state, d, ledger]);

  // Открыли карточку — если место под ней, сдвигаем карту.
  // Разрыв, который клумбой не закрыть: ключ g<номер> в списке unbridgeable для текущего порога.
  const gapIdx = selected?.startsWith('g') ? Number(selected.slice(1)) : -1;
  const gap = gapIdx >= 0 ? (view.gaps[gapIdx] ?? null) : null;
  const cardKey = card?.key ?? (gap ? selected : undefined);
  const cardLonLat = card?.lonLat ?? gap?.mid;
  useEffect(() => {
    if (cardKey && cardLonLat && api) api.reveal(cardLonLat, mobile);
  }, [cardKey, api]); // eslint-disable-line react-hooks/exhaustive-deps

  // Бейдж прироста у своих клумб — тот же прирост, что в карточке и CSV.
  const badgeOf = useMemo(() => {
    const out = new Map<string, string>();
    for (const m of ledger.moves) if (m.by === 'user') out.set(m.keys[0], plusFmt(m.effect.gain));
    return out;
  }, [ledger]);

  // Режим #demo: автоматический проигрыш сценария для записи видео.
  const latest = useRef({ placements, state, steps, hot: view.hot, ledger, d });
  useEffect(() => {
    latest.current = { placements, state, steps, hot: view.hot, ledger, d };
  });
  useEffect(() => {
    // Демо стартует, когда карта готова и точки посадки загружены (иначе оптимизатору не из чего выбирать).
    if (!initial.demo || !api || sitesLoading) return;
    return runDemo({
      model,
      api,
      mobile,
      setLayers,
      findBest,
      reset,
      setSelected,
      setWhatIf,
      setUser,
      setSheet,
      setD: changeD,
      setCaption,
      scrollPanel: (to) => {
        const el = panelRef.current;
        if (!el) return;
        const target = to === 'top' ? 0 : ((el.querySelector('.chart') as HTMLElement | null)?.offsetTop ?? 0) - 12;
        el.scrollTo({ top: target, behavior: 'smooth' });
      },
      getState: () => latest.current,
      t,
      lang,
    });
  }, [initial.demo, api, sitesLoading]); // eslint-disable-line react-hooks/exhaustive-deps

  const optSites = steps ? steps.slice(0, revealed).reduce((a, s) => a + s.sites.length, 0) : 0;
  const shownSteps = steps ? steps.slice(0, revealed) : [];
  const chains = shownSteps.filter((s) => s.sites.length > 1).length;
  const padding = mobile ? { left: 24, right: 24, top: 80, bottom: 250 } : { left: 420, right: card ? 440 : 60, top: 60, bottom: 60 };
  const optBase = round3(state.index);
  const optAfter = shownSteps.length ? round3(shownSteps[shownSteps.length - 1].index) : optBase;

  const share = () => {
    navigator.clipboard?.writeText(location.href).then(
      () => flash(t('share.copied')),
      () => flash(location.href),
    );
  };

  return (
    <div className={`app ${isDemo ? 'is-demo' : ''} ${whatIf ? 'is-whatif' : ''} ${initial.demo ? 'is-demo-run' : ''} ${card || gap ? 'has-card' : ''}`}>
      <MapView
        model={baseModel}
        patchClass={view.patchClass}
        edgesGeo={view.edgesGeo}
        linksGeo={view.linksGeo}
        hotGeo={view.hotGeo}
        placements={placements}
        labelOf={ledger.labelOf}
        badgeOf={badgeOf}
        selectedKey={selected}
        showSites={layers.sites || whatIf}
        suitability={suit}
        showSuit={layers.suit}
        whatIf={whatIf}
        lang={lang}
        t={t}
        initialView={initial.view}
        padding={padding}
        onMapClick={onMapClick}
        onSiteClick={onSiteClick}
        onGapClick={(i) => setSelected(`g${i}`)}
        gapsGeo={view.gapsGeo}
        onPlacementClick={onPlacementClick}
        onReady={setApi}
        onBasemap={setOnline}
        onViewChange={setMapView}
      />

      <header className="brand">
        <div className="brand__mark" aria-hidden="true">
          <span className="hex" />
        </div>
        <div className="brand__text">
          <h1>AraCity</h1>
          <p>{t('app.tagline')}</p>
        </div>
        <div className="lang" role="group" aria-label={t('lang.aria')}>
          {(['ru', 'kk'] as const).map((l) => (
            <button key={l} type="button" aria-pressed={lang === l} className={lang === l ? 'is-on' : ''} onClick={() => setLang(l)}>
              {l === 'ru' ? 'РУ' : 'ҚАЗ'}
            </button>
          ))}
        </div>
      </header>

      {isDemo && (
        <div className="demo-badge" title={t('demo.note')}>
          {t('demo.badge')}
        </div>
      )}
      {!online && <div className="offline-note">{t('basemap.offline')}</div>}

      <aside className={`panel ${sheet ? 'is-open' : ''}`} aria-label={t('panel.aria')}>
        <button
          type="button"
          className="panel__handle"
          onClick={() => {
            // Свернули шторку — в выглядывающей части снова счётчик, а не середина панели.
            if (sheet) panelRef.current?.scrollTo({ top: 0 });
            setSheet(!sheet);
          }} aria-label={t(sheet ? 'panel.collapse' : 'panel.expand')} aria-expanded={sheet}>
          <i />
        </button>
        <div className="panel__scroll" ref={panelRef}>
          <IndexCounter
            index={ev.index}
            base={state.index}
            delta={ledger.delta}
            groups={ev.nComp}
            isolated={ev.isolated}
            patches={model.net.nActive}
            weighting={weighting}
            weightings={weightings}
            onWeighting={changeWeighting}
          />

          <section className="opt" data-onb="opt">
            <div className="seg seg--n" role="radiogroup" aria-label={t('opt.nAria')}>
              {([5, 10, 20] as const).map((k) => (
                <button key={k} type="button" role="radio" aria-checked={n === k} className={n === k ? 'is-on' : ''} onClick={() => changeN(k)}>
                  {k}
                </button>
              ))}
            </div>
            <button type="button" className="btn btn--honey btn--big" onClick={findBest} disabled={running || sitesLoading}>
              {sitesLoading ? t('load.sites') : running ? t('opt.running') : t('opt.button', { n })}
            </button>
            {optOn && steps && !running && !sitesLoading && revealed > 0 && (
              <p className="opt__result">
                {steps.length === 0
                  ? t('opt.none')
                  : t('opt.result', { k: optSites, a: fmt(optBase, 3), b: fmt(optAfter, 3), g: plusFmt(optAfter - optBase) })}
                {steps.length > 0 && chains > 0 && (
                  <span className="muted"> {t('opt.chains', { s: shownSteps.length, c: chains, ex: ledger.moves.find((m) => m.keys.length > 1)?.labels.join(', ') ?? '' })}</span>
                )}
                {steps.length > 0 && optSites < n && <span className="muted"> {t('opt.fewer', { k: optSites, n })}</span>}
              </p>
            )}
          </section>

          {view.chart && <CompareChart data={view.chart} />}

          {view.gaps.length > 0 && (
            <section className="gaps">
              <h3 className="section-title">{t('gaps.title')}</h3>
              <p className="fineprint">{t('gaps.sub')}</p>
              <ul className="gaps__list">
                {view.gaps.map((g, i) => (
                  <li key={`${g.pair[0]}-${g.pair[1]}`}>
                    <button
                      type="button"
                      className={`gaps__item ${selected === `g${i}` ? 'is-on' : ''}`}
                      onClick={() => {
                        setSelected(`g${i}`);
                        api?.flyTo(g.mid, 14.5);
                        if (mobile) setSheet(false);
                      }}
                    >
                      <i className="sw sw--gap" aria-hidden="true" />
                      <span>{t('gaps.item', { m: fmt(g.gap_m), n: patchesWord(g.patches, lang), ha: ha(g.area_ha * 10_000) })}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <div data-onb="slider">
            <ThresholdSlider d={d} thresholds={meta.thresholds_m ?? [100, 200, 300, 500, 1000]} onChange={changeD} />
          </div>

          <section className="whatif">
            <button type="button" role="switch" aria-checked={whatIf} className={`toggle ${whatIf ? 'is-on' : ''}`} onClick={toggleWhatIf}>
              <span className="toggle__knob" aria-hidden="true" />
              <span>{t('whatif.toggle')}</span>
            </button>
            <p className="fineprint">{t('whatif.hint')}</p>
            {whatIf && (
              <p className="layer-note">
                <i className="sw sw--hot" /> {view.hot.length ? t('whatif.hot', { k: view.hot.length }) : t('whatif.noHot')}
              </p>
            )}
          </section>

          <Layers
            layers={layers}
            suitAvailable={suitAvail}
            hasPlacements={placements.length > 0}
            hasGaps={view.gaps.length > 0}
            onToggle={(k) => setLayers((l) => ({ ...l, [k]: !l[k] }))}
            onHow={() => setInfo('how')}
          />

          <div className="actions">
            <button
              type="button"
              className="btn btn--ghost"
              onClick={() => exportCsv(model, placements, ledger, state)}
              disabled={!placements.length}
              title={placements.length ? undefined : t('csv.disabled')}
            >
              {t('csv.button')}
            </button>
            <button type="button" className="btn btn--ghost" onClick={share}>
              {t('share.button')}
            </button>
            {(optOn || user.length > 0) && (
              <button type="button" className="btn btn--ghost" onClick={reset}>
                {t('opt.reset')}
              </button>
            )}
          </div>
          {!placements.length && <p className="fineprint">{t('csv.disabled')}</p>}
          <nav className="links">
            <button type="button" className="link" onClick={() => setInfo('how')}>
              {t('how.button')}
            </button>
            <button type="button" className="link" onClick={() => setInfo('data')}>
              {t('data.button')}
            </button>
          </nav>
          {isDemo && <p className="fineprint warn">{t('demo.note')}</p>}
        </div>
      </aside>

      {gap && !card && <GapCard key={selected} gap={gap} d={d} onClose={() => setSelected(null)} />}
      {card && (
        <SiteCard
          key={card.key}
          info={card}
          plants={model.data.plants}
          isDemo={isDemo}
          onAdd={() => card.site && toggleUserSite(card.site.id)}
          onRemove={() => {
            setUser((u) => u.filter((p) => placementKey(p) !== card.key));
            setSelected(null);
          }}
          onClose={() => setSelected(null)}
        />
      )}

      {(whatIf || initial.demo) && (
        <div className={`minicounter ${whatIf ? 'is-whatif' : ''}`} aria-live="polite">
          {whatIf && <span className="minicounter__hint">{t('whatif.on')}</span>}
          <span className="minicounter__value">
            {t('index.short')} <strong>{fmt(ev.index, 3)}</strong>
            {ledger.delta >= 0.001 && <em className="gain"> {plusFmt(ledger.delta)}</em>}
          </span>
        </div>
      )}
      {caption && (
        <div className="caption" role="status" key={caption}>
          {caption}
        </div>
      )}
      {toast && (
        <div className="toast" role="status">
          {toast}
        </div>
      )}
      {onb && (
        <Onboarding
          onClose={() => {
            setOnb(false);
            storage.set(ONB_KEY, '1');
          }}
        />
      )}
      {info && <InfoModal kind={info} meta={meta} isDemo={isDemo} suitability={suit} nActive={model.net.nActive} hasQuality={weightings.includes('quality')} onClose={() => setInfo(null)} />}
    </div>
  );
}
