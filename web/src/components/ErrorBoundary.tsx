import { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';
import type { T } from '../i18n';

interface Props {
  t: T;
  children: ReactNode;
}

/** Если интерфейс упал (например, из-за испорченной ссылки на сцену) — кнопка «Сбросить» вместо белого экрана. */
export class ErrorBoundary extends Component<Props, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const { t } = this.props;
    return (
      <div className="splash" role="alert">
        <h1>AraCity</h1>
        <p className="warn">{t('error.title')}</p>
        <p className="fineprint">{error.message}</p>
        <button
          type="button"
          className="btn btn--honey"
          onClick={() => {
            history.replaceState(null, '', location.pathname + location.search);
            location.reload();
          }}
        >
          {t('error.reset')}
        </button>
      </div>
    );
  }
}
