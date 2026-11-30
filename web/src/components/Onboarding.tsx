import { useEffect, useState } from 'react';
import { useT } from '../i18n';
import type { Key } from '../i18n';

const STEPS = [1, 2, 3] as const;
/** Что подсветить на каждом шаге: элемент с data-onb (шаг 1 — сама карта). */
const TARGET: Record<number, string | null> = { 1: null, 2: 'slider', 3: 'opt' };

/** Три коротких шага при первом входе; закрывается и больше не показывается. */
export function Onboarding({ onClose }: { onClose: () => void }) {
  const { t } = useT();
  const [step, setStep] = useState(0);
  const n = STEPS[step];
  const last = step === STEPS.length - 1;

  useEffect(() => {
    const id = TARGET[n];
    const el = id ? document.querySelector<HTMLElement>(`[data-onb="${id}"]`) : null;
    if (!el) return;
    el.classList.add('onb-target');
    el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    return () => el.classList.remove('onb-target');
  }, [n]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div className="onb" role="dialog" aria-modal="false" aria-labelledby="onb-title">
      <div className="onb__dots" aria-hidden="true">
        {STEPS.map((s, i) => (
          <i key={s} className={i === step ? 'is-on' : ''} />
        ))}
      </div>
      <h2 id="onb-title" className="onb__title">
        {t(`onb.${n}.t` as Key)}
      </h2>
      <p>{t(`onb.${n}.b` as Key)}</p>
      <div className="onb__actions">
        <button type="button" className="link" onClick={onClose}>
          {t('onb.skip')}
        </button>
        <button type="button" className="btn btn--honey" onClick={() => (last ? onClose() : setStep(step + 1))}>
          {last ? t('onb.done') : t('onb.next')}
        </button>
      </div>
    </div>
  );
}
