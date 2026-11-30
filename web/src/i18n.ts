// Словарь интерфейса. Русский — полный; казахский — частичный, недостающее показываем по-русски.
// Чтобы добавить перевод, допишите ключ в kk.

import { createContext, useContext } from 'react';

export type Lang = 'ru' | 'kk';

const ru = {
  'app.tagline': 'Где посадить цветы, чтобы пчёлы долетели',
  'app.subtitle': 'Карта разрывов в сети зелёных зон Алматы',
  'demo.badge': 'Демо-данные',
  'demo.note': 'Реальные файлы ещё не собраны — показана синтетическая схема. Цифры на ней ничего не говорят об Алматы.',
  'load.meta': 'Загружаем описание данных…',
  'load.patches': 'Загружаем зелёные зоны…',
  'load.sites': 'Загружаем площадки…',
  'load.edges': 'Загружаем связи…',
  'load.graph': 'Строим граф…',
  'load.error': 'Не удалось загрузить данные',
  'index.title': 'Индекс связности (CCP)',
  'index.hint': 'Вероятность, что два случайных пятна зелени связаны цепочкой перелётов.',
  'index.hintArea': 'Вероятность, что два случайных квадратных метра зелени связаны цепочкой перелётов.',
  'index.cite': 'Метрика из экологии ландшафта: Pascual-Hortal & Saura, 2006.',
  'index.weight': 'Вес пятна',
  'index.byCount': 'по числу',
  'index.byArea': 'по площади',
  'index.groups': 'групп',
  'index.isolated': 'одиночных пятен',
  'index.patches': 'пятен',
  'index.noNp': 'без нацпарка',
  'd.title': 'Сколько пролетает пчела',
  'd.unit': 'м',
  'd.small': 'До 300 м',
  'd.small.note': 'половина самок двух видов одиночных пчёл не улетает за кормом дальше 100–225 и 300 м',
  'd.mid': '150–600 м',
  'd.mid.note': 'максимальная дальность полёта за кормом у 16 видов одиночных пчёл',
  'd.far': 'Дальше 600 м',
  'd.far.note': 'максимальная дальность у трёх видов одиночных пчёл — 1100–1400 м; так далеко летают немногие особи',
  'opt.button': 'Найти {n} лучших мест',
  'opt.running': 'Ищем…',
  'opt.reset': 'Очистить',
  'opt.sites': 'мест',
  'opt.none': 'При этом пороге площадки уже ничего не соединяют',
  'opt.result': '{k} мест подняли индекс с {a} до {b}',
  'chart.title': 'Наш выбор против случайного',
  'chart.ours': 'жадный выбор',
  'chart.random': 'случайные площадки рядом с зеленью',
  'chart.band': 'медиана и 10–90% из {runs} попыток',
  'chart.x': 'по горизонтали — число мест (цепочка тратит 2–3)',
  'chart.vs': 'против',
  'chart.sort': 'сортировка: соседние группы по убыванию размера',
  'chart.src.py': 'случайная база — из results.json (пайплайн)',
  'chart.src.web': 'случайная база посчитана в браузере',
  'layers.title': 'Слои',
  'layers.edges': 'Связи между пятнами',
  'layers.suit': 'Пригодность для опылителей',
  'layers.sites': 'Все площадки',
  'layers.suit.none': 'модель ещё не готова',
  'legend.main': 'Основная сеть',
  'legend.joined': 'Присоединено клумбами',
  'legend.other': 'Другие группы',
  'legend.iso': 'Одиночные пятна',
  'legend.np': 'Нацпарк (вне расчёта)',
  'legend.bed': 'Клумба',
  'whatif.toggle': 'Своя клумба',
  'whatif.hint': 'Поставьте клумбу у своей школы: нажмите на карту. Повторный клик — убрать.',
  'whatif.on': 'Режим «своя клумба»: клик по карте ставит клумбу',
  'card.close': 'Закрыть',
  'card.remove': 'Убрать клумбу',
  'card.add': 'Поставить клумбу здесь',
  'card.custom': 'Своя клумба',
  'card.area': 'Площадь участка',
  'card.why': 'Почему здесь',
  'card.joinsMain': 'Присоединяет к основной сети {n}',
  'card.joinsGroups': 'Соединяет группы: {sizes}',
  'card.groupsLine': 'группы до посадки: {sizes}',
  'card.joinsNothing': 'При пороге {d} м эта клумба не соединяет разные группы — рядом одна группа или никого.',
  'card.gain': 'Прирост индекса',
  'card.chainOf': 'Часть цепочки из {k} мест: по одной они разрыв не закрывают',
  'card.step': 'Шаг {k} оптимизатора',
  'card.plants': 'Что посадить',
  'card.plants.none': 'Справочник растений ещё не собран.',
  'card.light.sun': 'Солнце',
  'card.light.partial': 'Полутень',
  'card.light.shade': 'Тень',
  'card.light.note': 'Освещённость участка мы не знаем — выберите на месте.',
  'card.coverage': 'Цветёт видов',
  'card.coverageNeed': 'Набор подобран так, чтобы каждый месяц цвели хотя бы {need} вида.',
  'card.missing': 'В этих условиях набор не закрывает: {months}.',
  'card.toxicHidden': 'Для школ и детсадов ядовитые виды не предлагаем.',
  'card.avoid': 'Не сажать',
  'card.avoid.note': 'Инвазивные и чужеродные виды из списков в источниках — их не сажаем.',
  'card.sources': 'Источники',
  'card.avoid.why': 'чем соблазняет',
  'card.part': 'кусок {part} участка {area} м²',
  'card.toxic': 'ядовит',
  'card.osm': 'Открыть в OpenStreetMap',
  'card.native': 'местный вид',
  'card.noName': 'Без названия',
  'card.noAddress': 'адрес не указан в OSM',
  'csv.button': 'Скачать CSV',
  'how.button': 'Как это работает',
  'data.button': 'Данные и ограничения',
  'onb.next': 'Дальше',
  'onb.done': 'Понятно',
  'onb.skip': 'Пропустить',
  'onb.1.t': 'Пятна — зелёные зоны Алматы',
  'onb.1.b': 'Цвет показывает группу: внутри группы пчела перелетает от пятна к пятну. Красные — одиночки, до них не долететь.',
  'onb.2.t': 'Ползунок — сколько пролетает пчела',
  'onb.2.b': 'Мелким диким пчёлам хватает пары сотен метров — и сеть рассыпается. Подвигайте и посмотрите.',
  'onb.3.t': 'Найдите, где посадить цветы',
  'onb.3.b': 'Кнопка выберет школьные дворы, газоны и другие площадки, которые сильнее всего свяжут сеть. Или поставьте клумбу сами.',
  'month.3': 'мар',
  'month.4': 'апр',
  'month.5': 'май',
  'month.6': 'июн',
  'month.7': 'июл',
  'month.8': 'авг',
  'month.9': 'сен',
  'month.10': 'окт',
  'kind.school': 'Школа',
  'kind.kindergarten': 'Детский сад',
  'kind.university': 'Университет',
  'kind.college': 'Колледж',
  'kind.hospital': 'Больница',
  'kind.clinic': 'Поликлиника',
  'kind.lawn': 'Газон — засеять цветущим лугом',
  'kind.other_public': 'Общественная территория',
  'share.button': 'Ссылка на эту сцену',
  'share.copied': 'Ссылка скопирована',
  'demo.play': 'Демо',
  'basemap.offline': 'Подложка недоступна — карта работает без неё',
  'close': 'Закрыть',
};

export type Key = keyof typeof ru;

const kk: Partial<Record<Key, string>> = {
  'card.joinsMain': 'Негізгі желіге {n} қосады',
  'card.groupsLine': 'отырғызуға дейінгі топтар: {sizes}',
  'card.gain': 'Индекс өсімі',
  'card.step': 'Оңтайландырғыштың {k}-қадамы',
  'card.plants.none': 'Өсімдіктер анықтамалығы әлі жиналмаған.',
  'legend.joined': 'Гүлзарлар қосқан',
  'legend.np': 'Ұлттық саябақ (есептен тыс)',
  'opt.result': '{k} орын: индекс {a} → {b}',
  'app.tagline': 'Аралар ұшып жетуі үшін гүлді қайда отырғызу керек',
  'app.subtitle': 'Алматының жасыл аймақтар желісіндегі үзілістер картасы',
  'demo.badge': 'Демо-деректер',
  'index.title': 'Байланыс индексі (CCP)',
  'index.byCount': 'саны бойынша',
  'index.byArea': 'ауданы бойынша',
  'index.groups': 'топ',
  'index.isolated': 'жалғыз дақ',
  'index.patches': 'дақ',
  'index.noNp': 'ұлттық саябақсыз',
  'd.title': 'Ара қанша ұшады',
  'd.unit': 'м',
  'opt.button': '{n} ең жақсы орынды табу',
  'opt.reset': 'Тазарту',
  'opt.sites': 'орын',
  'chart.title': 'Біздің таңдау мен кездейсоқ таңдау',
  'chart.ours': 'біздің таңдау',
  'chart.x': 'орын саны',
  'layers.title': 'Қабаттар',
  'layers.edges': 'Дақтар арасындағы байланыс',
  'layers.sites': 'Барлық алаңдар',
  'legend.main': 'Негізгі желі',
  'legend.other': 'Басқа топтар',
  'legend.iso': 'Жалғыз дақтар',
  'legend.bed': 'Гүлзар',
  'whatif.toggle': 'Өз гүлзарым',
  'whatif.hint': 'Мектебіңіздің жанына гүлзар қойыңыз: картаны басыңыз. Қайта басу — алып тастау.',
  'card.close': 'Жабу',
  'card.remove': 'Гүлзарды алып тастау',
  'card.add': 'Осында гүлзар қою',
  'card.custom': 'Өз гүлзарым',
  'card.why': 'Неге осында',
  'card.plants': 'Не отырғызу керек',
  'card.light.sun': 'Күн',
  'card.light.partial': 'Жартылай көлеңке',
  'card.light.shade': 'Көлеңке',
  'card.osm': 'OpenStreetMap-та ашу',
  'csv.button': 'CSV жүктеу',
  'how.button': 'Бұл қалай жұмыс істейді',
  'data.button': 'Деректер және шектеулер',
  'onb.next': 'Әрі қарай',
  'onb.done': 'Түсінікті',
  'onb.skip': 'Өткізу',
  'month.3': 'нау',
  'month.4': 'сәу',
  'month.5': 'мам',
  'month.6': 'мау',
  'month.7': 'шіл',
  'month.8': 'там',
  'month.9': 'қыр',
  'month.10': 'қаз',
  'kind.school': 'Мектеп',
  'kind.kindergarten': 'Балабақша',
  'kind.university': 'Университет',
  'kind.college': 'Колледж',
  'kind.hospital': 'Аурухана',
  'kind.clinic': 'Емхана',
  'kind.lawn': 'Көгал — гүлді шалғынға айналдыру',
  'kind.other_public': 'Қоғамдық аумақ',
  'close': 'Жабу',
};

const dicts: Record<Lang, Partial<Record<Key, string>>> = { ru, kk };

export type T = (key: Key, vars?: Record<string, string | number>) => string;

export function makeT(lang: Lang): T {
  return (key, vars) => {
    let s = dicts[lang][key] ?? ru[key] ?? key;
    if (vars) for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, String(v));
    return s;
  };
}

export const I18nContext = createContext<{ lang: Lang; t: T }>({ lang: 'ru', t: makeT('ru') });
export const useT = () => useContext(I18nContext);

/** Число по-русски: десятичная запятая, пробел-разделитель тысяч. */
export function fmt(n: number, digits = 0): string {
  return n.toLocaleString('ru-RU', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function kindLabel(t: T, kind: string): string {
  const key = `kind.${kind}` as Key;
  return key in ru ? t(key) : kind;
}

/** Склонение по числу для русского: 1 пятно, 2 пятна, 5 пятен. */
export function plural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b === 1) return one;
  if (b >= 2 && b <= 4) return few;
  return many;
}

export const patchesWord = (n: number, lang: Lang = 'ru') =>
  lang === 'kk' ? `${fmt(n)} дақ` : `${fmt(n)} ${plural(n, 'пятно', 'пятна', 'пятен')}`;
