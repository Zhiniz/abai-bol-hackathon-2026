import { useEffect } from 'react';
import { fmt, useT } from '../i18n';
import type { Meta, SuitabilityFile } from '../lib/types';

export type InfoKind = 'how' | 'data';

interface Props {
  kind: InfoKind;
  meta: Meta;
  isDemo: boolean;
  suitability: SuitabilityFile | null;
  onClose: () => void;
}

const date = (s: string | undefined) => {
  if (!s) return '—';
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? s : d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' });
};

// Тексты модалок пока только на русском: это объяснение для жюри и учителей.
export function InfoModal({ kind, meta, isDemo, suitability, onClose }: Props) {
  const { t } = useT();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title" onClick={onClose}>
      <div className="modal__box" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="icon-btn modal__close" onClick={onClose} aria-label={t('close')}>
          ×
        </button>
        {kind === 'how' ? <How /> : <Data meta={meta} isDemo={isDemo} suitability={suitability} />}
      </div>
    </div>
  );
}

function How() {
  return (
    <div className="prose">
      <h2 id="modal-title">Как это работает</h2>
      <ol className="how">
        <li>
          <strong>Зелёные зоны.</strong> Берём из OpenStreetMap парки, сады, скверы, леса, луга, сады-огороды и кладбища. Соприкасающиеся
          участки сливаем в одно «пятно».
        </li>
        <li>
          <strong>Перелёт.</strong> Два пятна связаны, если между их краями меньше, чем пролетает пчела, — это ползунок. Пятна, между
          которыми можно перелететь по цепочке, образуют группу.
        </li>
        <li>
          <strong>Индекс связности</strong> — шанс, что два случайных пятна лежат в одной группе. 1 — вся сеть связана, около 0 — всё
          разорвано. Иле-Алатауский нацпарк в расчёт не входит: он огромный и скрыл бы разрывы внутри города.
        </li>
        <li>
          <strong>Где можно сажать.</strong> Только общественная земля из OpenStreetMap: школьные дворы, детсады, вузы, больницы и газоны.
          Газон можно «улучшить» — засеять цветущим лугом.
        </li>
        <li>
          <strong>Оптимизатор.</strong> Шаг за шагом пробует каждую площадку и каждую цепочку из 2–3 соседних площадок и берёт ту, что
          сильнее всего поднимает индекс. Цепочка нужна, когда разрыв длиннее, чем закрывает одна клумба; её прирост делим на число мест,
          чтобы честно сравнить с одной клумбой.
        </li>
        <li>
          <strong>Проверка.</strong> Сравниваем с тем же числом случайных площадок: если оптимизатор не лучше случайного выбора, он не
          нужен.
        </li>
        <li>
          <strong>Растения.</strong> Для места подбираем набор видов, который вместе цветёт с марта по октябрь без провалов. На эти месяцы
          пришлось 590 из 606 наблюдений пчёл и журчалок в GBIF в нашей рамке (замер 30.11.2026).
        </li>
      </ol>
      <p className="fineprint">Весь расчёт идёт в браузере, сервер не нужен. Код и данные — в репозитории проекта.</p>
    </div>
  );
}

function Data({ meta, isDemo, suitability }: { meta: Meta; isDemo: boolean; suitability: SuitabilityFile | null }) {
  const c = meta.counts ?? {};
  return (
    <div className="prose">
      <h2 id="modal-title">Данные и ограничения</h2>
      {isDemo && <p className="warn">Сейчас показаны синтетические демо-данные: схема для разработки, не Алматы.</p>}
      <h3>Откуда данные</h3>
      <ul>
        <li>
          <strong>OpenStreetMap</strong> — зелёные зоны и площадки. © участники OpenStreetMap, лицензия{' '}
          <a href="https://opendatacommons.org/licenses/odbl/" target="_blank" rel="noreferrer">
            ODbL
          </a>
          . Снимок базы: {date(meta.osm_snapshot)}. Файлы собраны: {date(meta.built_at)}.
        </li>
        <li>
          В расчёте {fmt(c.patches ?? 0)} пятен и {fmt(c.sites ?? 0)} площадок, рамка {meta.bbox.south}–{meta.bbox.north}° с. ш.,{' '}
          {meta.bbox.west}–{meta.bbox.east}° в. д.
        </li>
        <li>
          <strong>GBIF.org</strong> — наблюдения пчёл и журчалок для модели пригодности; у каждой записи своя лицензия.
          {suitability && suitability.model !== 'synthetic' && (
            <>
              {' '}
              Модель: {suitability.model}, AUC на пространственной кросс-валидации {fmt(suitability.auc_cv, 2)} против{' '}
              {fmt(suitability.auc_baseline, 2)} у базовой модели «расстояние до парка» (прогон {date(suitability.run_at)}).
            </>
          )}
        </li>
        <li>
          <strong>Подложка</strong> — OpenFreeMap, OpenMapTiles, © участники OpenStreetMap. Без интернета карта работает без подложки.
        </li>
        <li>
          Дальность перелёта: Gathmann & Tscharntke (2002), Journal of Animal Ecology; Zurbuchen et al. (2010), Biological Conservation.
        </li>
      </ul>
      <h3>Ограничения</h3>
      <ul>
        <li>Расстояние считаем по прямой, без учёта домов и дорог.</li>
        <li>Рамка — прямоугольник вокруг города, а не его граница: в неё попадают окраины и предгорья.</li>
        <li>В графе все пятна равноценны; качество зоны (что там цветёт) не учитываем.</li>
        <li>
          Сады частного сектора в OpenStreetMap, вероятно, не отмечены как зелёные зоны — реальная сеть может быть связнее. В британском
          исследовании именно сады при домах оказались главными местами опылителей в городе (Baldock et al., 2019).
        </li>
        <li>Каждое предложенное место нужно проверить на месте: можно ли там сажать и кто за него отвечает.</li>
        <li>Освещённость участка мы не знаем — набор растений выбирается на месте: солнце, полутень или тень.</li>
        <li>Своя клумба соединяется с площадками по расстоянию до их центра — полигонов площадок в файлах нет.</li>
      </ul>
    </div>
  );
}
