import { useEffect, useMemo, useState } from 'react';
import { I18nContext, makeT } from './i18n';
import type { Key, Lang } from './i18n';
import { loadDataset } from './data/loader';
import { buildModel } from './data/model';
import type { Model } from './data/model';
import { parseHash } from './state/url';
import { Workspace } from './Workspace';

type Load = { stage: string; share: number } | { error: string } | null;

const STAGE_KEY: Record<string, Key> = {
  meta: 'load.meta',
  patches: 'load.patches',
  sites: 'load.sites',
  edges: 'load.edges',
  graph: 'load.graph',
};

/** Корень: загрузка данных, карта и оболочка интерфейса. */
export default function App() {
  const initial = useMemo(() => parseHash(location.hash), []);
  const [lang, setLang] = useState<Lang>(initial.lang ?? 'ru');
  const i18n = useMemo(() => ({ lang, t: makeT(lang) }), [lang]);
  const [load, setLoad] = useState<Load>({ stage: 'meta', share: 0 });
  const [model, setModel] = useState<Model | null>(null);

  useEffect(() => {
    let alive = true;
    loadDataset((stage, share) => alive && setLoad({ stage, share }))
      .then(async (data) => {
        if (!alive) return;
        setLoad({ stage: 'graph', share: 1 });
        // Даём индикатору отрисоваться перед тяжёлым построением графа.
        await new Promise((r) => setTimeout(r, 30));
        setModel(buildModel(data));
        setLoad(null);
      })
      .catch((e: unknown) => alive && setLoad({ error: e instanceof Error ? e.message : String(e) }));
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang === 'kk' ? 'kk' : 'ru';
  }, [lang]);

  return (
    <I18nContext.Provider value={i18n}>
      {model ? (
        <Workspace model={model} initial={initial} lang={lang} setLang={setLang} />
      ) : (
        <Splash load={load} t={i18n.t} />
      )}
    </I18nContext.Provider>
  );
}

function Splash({ load, t }: { load: Load; t: ReturnType<typeof makeT> }) {
  const error = load && 'error' in load ? load.error : null;
  const share = load && 'share' in load ? load.share : 0;
  const stage = load && 'stage' in load ? STAGE_KEY[load.stage] : undefined;
  return (
    <div className="splash">
      <div className="splash__logo" aria-hidden="true">
        <span className="hex" />
      </div>
      <h1>AraCity</h1>
      <p className="muted">{t('app.tagline')}</p>
      {error ? (
        <p className="warn">
          {t('load.error')}: {error}
        </p>
      ) : (
        <>
          <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(share * 100)}>
            <i style={{ width: `${Math.max(4, share * 100)}%` }} />
          </div>
          <p className="fineprint">{stage ? t(stage) : ''}</p>
        </>
      )}
    </div>
  );
}

