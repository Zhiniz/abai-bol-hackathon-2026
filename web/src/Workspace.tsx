import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fmt, useT } from './i18n';
import type { Lang } from './i18n';
import { loadSuitability } from './data/loader';
import { placementEffect, placementKey, placementLonLat } from './data/model';
import type { Model, Placement } from './data/model';
import { buildHash } from './state/url';
import type { UrlState } from './state/url';
import { MapView } from './map/MapView';
import type { MapApi } from './map/MapView';
import { useScene } from './hooks/useScene';
import { IndexCounter } from './components/IndexCounter';
import { ThresholdSlider } from './components/ThresholdSlider';
import { CompareChart } from './components/CompareChart';
import { Layers } from './components/Layers';
import type { LayerState } from './components/Layers';
import { SiteCard } from './components/SiteCard';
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

export function Workspace({ model: baseModel, initial, lang, setLang }: Props) {
  const { t } = useT();
  // Вес пятна: по числу (по умолчанию) или по площади. Геометрия общая, меняется только граф.
  const [weighting, setWeighting] = useState<Weighting>(initial.w ?? 'count');
  const model = useMemo(() => baseModel.withWeighting(weighting), [baseModel, weighting]);
  const { meta, isDemo } = model.data;
  const [d, setD] = useState(initial.d ?? meta.default_d_m ?? 300);
  const [n, setN] = useState<5 | 10 | 20>(initial.n ?? 10);
  const [optOn, setOptOn] = useState(!!initial.opt);
  const [revealed, setRevealed] = useState(initial.opt ? Infinity : 0);
  const [running, setRunning] = useState(false);
  const [user, setUser] = useState<Placement[]>(() => initial.user.filter((p) => p.kind !== 'site' || p.site < model.net.nSites));
  const [selected, setSelected] = useState<string | null>(null);
  const [whatIf, setWhatIf] = useState(false);
  const [layers, setLayers] = useState<LayerState>({ edges: false, suit: false, sites: false });
  const [suit, setSuit] = useState<SuitabilityFile | null>(null);
  const [suitAvail, setSuitAvail] = useState<boolean | null>(isDemo ? true : null);
  const [online, setOnline] = useState(true);
  const [onb, setOnb] = useState(() => !initial.demo && !storage.get(ONB_KEY));
  const [info, setInfo] = useState<InfoKind | null>(null);
  const [sheet, setSheet] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [mobile, setMobile] = useState(() => matchMedia('(max-width: 760px)').matches);
  const [api, setApi] = useState<MapApi | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const view = useScene(model, d, n, optOn, revealed, user, layers.edges);
  const { state, steps, placements, scene } = view;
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
    loadSuitability(isDemo).then((s) => (s ? setSuit(s) : setSuitAvail(false)));
  }, [layers.suit, info, suit, suitAvail, isDemo]);

  // Состояние сцены — в адрес, чтобы можно было отправить ссылку.
  useEffect(() => {
    if (initial.demo) return;
    const hash = buildHash({ d, n, opt: optOn, user, lang, w: weighting });
    if (hash !== location.hash) history.replaceState(null, '', hash);
  }, [d, n, optOn, user, lang, weighting, initial.demo]);

  const flash = useCallback((msg: string) => {
    setToast(msg);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(null), 3200);
  }, []);

  // Анимация: места появляются по одному шагу.
  useEffect(() => {
    if (!running || !steps) return;
    if (revealed >= steps.length) {
      setRunning(false);
      return;
    }
    const id = window.setTimeout(() => setRevealed((r) => r + 1), revealed === 0 ? 250 : STEP_MS);
    return () => window.clearTimeout(id);
  }, [running, revealed, steps]);

  const findBest = useCallback(() => {
    setSelected(null);
    setOptOn(true);
    setRevealed(0);
    setRunning(true);
    if (mobile) setSheet(false);
  }, [mobile]);

  const reset = useCallback(() => {
    setOptOn(false);
    setRunning(false);
    setRevealed(0);
    setUser([]);
    setSelected(null);
  }, []);

  // Ползунок или N при показанном выборе: пересчитываем без анимации.
  const changeD = useCallback((v: number) => {
    setD(v);
    setRunning(false);
    setRevealed(Infinity);
  }, []);
  const changeN = useCallback((v: 5 | 10 | 20) => {
    setN(v);
    if (optOn) {
      setRunning(false);
      setRevealed(Infinity);
    }
  }, [optOn]);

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

  // Для выбора оптимизатора «почему здесь» — как на его шаге: какие группы он слил тогда и какой дал прирост.
  const stepEffect = (k: number | undefined) => {
    const s = k ? steps?.[k - 1] : undefined;
    if (!s) return null;
    return { gain: s.gain, sizes: s.groupSizes, joined: s.joined, touchesMain: s.groupSizes[0] >= state.compSize[state.largest] };
  };

  const card = useMemo<CardInfo | null>(() => {
    if (!selected) return null;
    let list = placements;
    let k = placements.findIndex((p) => placementKey(p) === selected);
    let placed = k >= 0;
    if (!placed) {
      if (!selected.startsWith('s')) return null;
      const site = Number(selected.slice(1));
      if (!(site >= 0 && site < model.net.nSites)) return null;
      list = [...placements, { kind: 'site', site, by: 'user' }];
      k = list.length - 1;
      placed = false;
    }
    const p = list[k];
    return {
      key: selected,
      site: p.kind === 'site' ? model.data.sites.features[p.site].properties : null,
      lonLat: placementLonLat(model, p),
      placed,
      removable: placed && p.by === 'user',
      step: view.stepOf.get(selected),
      chainSize: view.chainOf.get(selected),
      effect: stepEffect(view.stepOf.get(selected)) ?? placementEffect(model, state, list, k),
      d,
    };
  }, [selected, placements, model, state, d, view.stepOf, view.chainOf, steps]); // eslint-disable-line react-hooks/exhaustive-deps

  // Открыли карточку — если место под ней, сдвигаем карту.
  useEffect(() => {
    if (card && api) api.reveal(card.lonLat, mobile);
  }, [card?.key, api]); // eslint-disable-line react-hooks/exhaustive-deps

  // Режим #demo: автоматический проигрыш сценария для записи видео.
  useEffect(() => {
    if (!initial.demo || !api) return;
    return runDemo({
      model,
      api,
      setLayers,
      findBest,
      setSelected,
      setWhatIf,
      setUser,
      setSheet,
      getState: () => latest.current,
      t,
    });
  }, [initial.demo, api]); // eslint-disable-line react-hooks/exhaustive-deps
  const latest = useRef({ placements, state, steps });
  useEffect(() => {
    latest.current = { placements, state, steps };
  });

  const optSites = steps ? steps.slice(0, revealed).reduce((a, s) => a + s.sites.length, 0) : 0;
  const lastShown = steps && revealed > 0 ? steps[Math.min(revealed, steps.length) - 1] : null;
  const padding = mobile ? { left: 24, right: 24, top: 80, bottom: 250 } : { left: 420, right: card ? 440 : 60, top: 60, bottom: 60 };

  const share = () => {
    navigator.clipboard?.writeText(location.href).then(
      () => flash(t('share.copied')),
      () => flash(location.href),
    );
  };

  return (
    <div className={`app ${isDemo ? 'is-demo' : ''} ${whatIf ? 'is-whatif' : ''}`}>
      <MapView
        model={baseModel}
        patchClass={view.patchClass}
        edgesGeo={view.edgesGeo}
        linksGeo={view.linksGeo}
        placements={placements}
        stepOf={view.stepOf}
        selectedKey={selected}
        showSites={layers.sites || whatIf}
        suitability={suit}
        showSuit={layers.suit}
        whatIf={whatIf}
        padding={padding}
        onMapClick={onMapClick}
        onSiteClick={onSiteClick}
        onPlacementClick={onPlacementClick}
        onReady={setApi}
        onBasemap={setOnline}
      />

      <header className="brand">
        <div className="brand__mark" aria-hidden="true">
          <span className="hex" />
        </div>
        <div className="brand__text">
          <h1>AraCity</h1>
          <p>{t('app.tagline')}</p>
        </div>
        <div className="lang" role="group" aria-label="Язык">
          {(['ru', 'kk'] as const).map((l) => (
            <button key={l} type="button" className={lang === l ? 'is-on' : ''} onClick={() => setLang(l)}>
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

      <aside className={`panel ${sheet ? 'is-open' : ''}`} aria-label="Панель управления">
        <button type="button" className="panel__handle" onClick={() => setSheet(!sheet)} aria-label="Развернуть панель" aria-expanded={sheet}>
          <i />
        </button>
        <div className="panel__scroll">
          <IndexCounter index={ev.index} base={state.index} groups={ev.nComp} isolated={ev.isolated} patches={model.net.nActive}
            weighting={weighting}
            onWeighting={(w) => {
              setWeighting(w);
              setRunning(false);
              setRevealed(Infinity);
            }}
          />

          <section className="opt">
            <div className="seg seg--n" role="radiogroup" aria-label="N">
              {([5, 10, 20] as const).map((k) => (
                <button key={k} type="button" role="radio" aria-checked={n === k} className={n === k ? 'is-on' : ''} onClick={() => changeN(k)}>
                  {k}
                </button>
              ))}
            </div>
            <button type="button" className="btn btn--honey btn--big" onClick={findBest} disabled={running}>
              {running ? t('opt.running') : t('opt.button', { n })}
            </button>
            {optOn && steps && !running && (
              <p className="opt__result">
                {steps.length === 0
                  ? t('opt.none')
                  : t('opt.result', { k: optSites, a: fmt(state.index, 3), b: fmt(lastShown?.index ?? state.index, 3) })}
              </p>
            )}
          </section>

          {view.chart && <CompareChart data={view.chart} />}

          <ThresholdSlider d={d} thresholds={meta.thresholds_m ?? [100, 200, 300, 500, 1000]} onChange={changeD} />

          <section className="whatif">
            <button type="button" role="switch" aria-checked={whatIf} className={`toggle ${whatIf ? 'is-on' : ''}`} onClick={() => {
              setWhatIf(!whatIf);
              if (!whatIf) flash(t('whatif.hint'));
            }}>
              <span className="toggle__knob" aria-hidden="true" />
              <span>{t('whatif.toggle')}</span>
            </button>
            <p className="fineprint">{t('whatif.hint')}</p>
          </section>

          <Layers layers={layers} suitAvailable={suitAvail} onToggle={(k) => setLayers((l) => ({ ...l, [k]: !l[k] }))} />

          <div className="actions">
            <button type="button" className="btn btn--ghost" onClick={() => exportCsv(model, placements, view.stepOf, state)} disabled={!placements.length}>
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

      {whatIf && <div className="whatif-banner">{t('whatif.on')}</div>}
      {toast && <div className="toast" role="status">{toast}</div>}
      {onb && (
        <Onboarding
          onClose={() => {
            setOnb(false);
            storage.set(ONB_KEY, '1');
          }}
        />
      )}
      {info && <InfoModal kind={info} meta={meta} isDemo={isDemo} suitability={suit} onClose={() => setInfo(null)} />}
    </div>
  );
}
